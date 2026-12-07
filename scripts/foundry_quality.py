"""foundry_quality -- deterministic code-quality snapshots (feat-foundry-learning-quality-metrics).

A pure library, imported by `foundry-quality.py`. It runs report recipes at one commit in a temporary
git worktree, reads standard report files (JUnit XML, Cobertura XML, LCOV, SARIF, ESLint JSON), counts
size itself, and appends `quality.snapshot` events to the outcome ledger through
`foundry_outcomes.append_event` only. It also compares snapshots (`delta`, `pr_delta`, `release_delta`)
and lists the unmeasured work (`pending`). No number comes from a model: a value that cannot be
measured is the string `unavailable`.

Trust model. Recipes are trusted input: they come from a stack profile that `resolve_lock` verifies
against the shipped pack hash, or from the repo-local file of the trusted tree (the default branch),
never from the measured commit. Recipe commands still run the measured commit's code, so this is not a
sandbox. Report files are untrusted data: they are read through a symlink-free path with a size cap,
and an XML report with a DOCTYPE or an entity is refused. Report text is never stored.
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from urllib.parse import unquote
from xml.parsers import expat

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import foundry_outcomes as fo  # noqa: E402

LOADER_NAME = "foundry-stack-profile.py"
SOURCE = "foundry-quality"
UNAVAILABLE = "unavailable"

RECIPE_KEYS = ("tests", "coverage", "static", "complexity", "duplication")
FORMATS = {
    "tests": ("junit-xml",),
    "coverage": ("cobertura-xml", "lcov"),
    "static": ("sarif", "eslint-json"),
    "complexity": ("sarif", "eslint-json"),
    "duplication": ("jscpd-json",),
}
REPORT_RE = re.compile(r"^\.foundry/quality/[A-Za-z0-9][A-Za-z0-9._-]*$")
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
RELEASE_ID_RE = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*")
RELEASE_ID_MAX = 64
LOCK_NAME = "capture.lock"
LOCK_BUSY = "a release capture is running"
HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
QUALITY_DIR = ".foundry/quality"
REPORT_CAP = 64 * 1024 * 1024
RECIPES_FILE = ".foundry/quality-reports.yaml"
DEFAULT_TIMEOUT = 1800
GIT_TIMEOUT = 10
SECRET_ENV = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_CONFIG_DIR")

VALUE_KEYS = (
    "tests_passed", "tests_failed", "tests_skipped", "coverage_line_pct", "static_findings",
    "static_errors", "complex_functions", "duplication_pct", "size_files", "size_lines",
    "new_lines_coverable", "new_lines_covered", "new_code_coverage_pct", "new_static_findings",
)
SOURCE_KEYS = ("tests", "coverage", "static", "complexity", "duplication", "size")


class QualityError(Exception):
    """A usage or setup failure. The CLI prints `quality error: <message>` and exits 2."""


# --------------------------------------------------------------------------------------- #
# recipe sets
# --------------------------------------------------------------------------------------- #
def _recipe_reason(key, recipe):
    if not isinstance(recipe, dict):
        return f"{key}: a recipe must be an object"
    allowed = {"command", "report", "format"} | ({"rule"} if key == "complexity" else set())
    required = set(allowed)
    extra = set(recipe) - allowed
    if extra:
        return f"{key}: unknown recipe key {sorted(map(str, extra))[0]}"
    missing = required - set(recipe)
    if missing:
        return f"{key}: recipe lacks {sorted(missing)[0]}"
    for name in ("command", "report", "format") + (("rule",) if key == "complexity" else ()):
        if not isinstance(recipe[name], str):
            return f"{key}: {name} must be a string"
    if not recipe["command"]:
        return f"{key}: command is empty"
    if key == "complexity" and not recipe["rule"]:
        return f"{key}: rule is empty"
    if not REPORT_RE.match(recipe["report"]) or recipe["report"].endswith("\n"):
        return f"{key}: report must match {REPORT_RE.pattern}"
    if recipe["format"] not in FORMATS[key]:
        return f"{key}: format must be one of {', '.join(FORMATS[key])}"
    return None


def recipe_set_reason(obj):
    """Return None when `obj` is a valid recipe set, else the reason (same rules as the schema)."""
    if not isinstance(obj, dict):
        return "a recipe set must be an object"
    for key in obj:
        if key not in RECIPE_KEYS:
            return f"unknown key {str(key)[:40]}"
    for key in RECIPE_KEYS:
        if key not in obj:
            continue
        lst = obj[key]
        if not isinstance(lst, list) or not 1 <= len(lst) <= 5:
            return f"{key}: want a list of 1 to 5 recipes"
        for recipe in lst:
            reason = _recipe_reason(key, recipe)
            if reason:
                return reason
    return None


def parse_recipe_set(text):
    """Return (recipe_set, None) for YAML text that is a valid recipe set, else (None, reason)."""
    try:
        import yaml
        obj = yaml.safe_load(text)
    except Exception as e:  # noqa: BLE001
        return None, f"not valid YAML: {type(e).__name__}"
    reason = recipe_set_reason(obj)
    if reason:
        return None, reason
    return obj, None


def recipes_sha256(recipe_set):
    blob = json.dumps(recipe_set, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _has_recipes(recipe_set):
    return bool(recipe_set) and any(recipe_set.get(k) for k in RECIPE_KEYS)


# --------------------------------------------------------------------------------------- #
# git helpers (no shell)
# --------------------------------------------------------------------------------------- #
def _git(repo_dir, *args, timeout=GIT_TIMEOUT):
    """Run git with an argument list. Returns (returncode, stdout bytes). Never raises."""
    cmd = ["git", "-C", repo_dir] + list(args)
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError):
        return 127, b""
    return r.returncode, r.stdout


def resolve_ref(repo_dir, ref):
    """Resolve `ref` to a 40-hex commit hash, or None."""
    rc, out = _git(repo_dir, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}")
    text = out.decode("utf-8", "replace").strip()
    if rc == 0 and HEX40_RE.match(text):
        return text
    return None


def _merge_base(repo_dir, base, head):
    rc, out = _git(repo_dir, "merge-base", base, head)
    text = out.decode("utf-8", "replace").strip()
    if rc == 0 and HEX40_RE.match(text):
        return text
    return None


def trusted_tree(repo_dir):
    """The ref of the trusted tree: what refs/remotes/origin/HEAD names, else refs/heads/main."""
    rc, out = _git(repo_dir, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    name = out.decode("utf-8", "replace").strip()
    if rc == 0 and name.startswith("refs/") and resolve_ref(repo_dir, name):
        return name
    return "refs/heads/main"


def _repo_from_url(url):
    url = url.strip()
    m = re.match(r"^(?:https://|ssh://)(?:[^/@]*@)?github\.com(?::[0-9]+)?/([^/]+)/([^/]+?)(?:\.git)?/?$", url)
    if not m:
        m = re.match(r"^(?:[^/@:]+@)?github\.com:([^/]+)/([^/]+?)(?:\.git)?/?$", url)
    if not m:
        return None
    repo = f"{m.group(1)}/{m.group(2)}"
    return repo if REPO_RE.match(repo) else None


def repo_slug(repo_dir, repo_arg=None):
    if repo_arg:
        return repo_arg if REPO_RE.match(repo_arg) else None
    rc, out = _git(repo_dir, "remote", "get-url", "origin")
    if rc != 0:
        return None
    slug = _repo_from_url(out.decode("utf-8", "replace"))
    if slug is None:
        # An SSH host alias (`git@<alias>:owner/repo.git`) that ~/.ssh/config maps to GitHub: the
        # shared, alias-aware remote parser of the outcome writers (no process is started).
        try:
            ow = importlib.import_module("foundry_outcome_writers")
            alt = ow.repo_from_remote(repo_dir, github_only=True)
        except Exception:  # noqa: BLE001 -- no slug, the caller asks for --repo
            alt = None
        slug = alt if isinstance(alt, str) and REPO_RE.match(alt) else None
    return slug


# --------------------------------------------------------------------------------------- #
# recipe selection (AC-QMT-13)
# --------------------------------------------------------------------------------------- #
def load_loader():
    """Import the stack-profile loader read-only, the same way foundry-verify.py does."""
    path = os.path.join(HERE, LOADER_NAME)
    if not os.path.isfile(path):
        raise QualityError(f"stack-profile loader absent: {path}")
    spec = importlib.util.spec_from_file_location("foundry_stack_profile", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def select_recipes(repo_dir, err=None):
    """Return (recipe_set | None, profile_id | None). Order: the first locked profile that declares
    `quality_reports`; else the repo-local file of the trusted tree; else nothing. The measured
    commit is never read here."""
    err = err or sys.stderr
    try:
        sp = load_loader()
        lock = sp.read_lock(repo_dir)
        if lock is not None:
            for doc in sp.resolve_lock(repo_dir):
                rs = doc.get("quality_reports")
                if rs and recipe_set_reason(rs) is None and _has_recipes(rs):
                    return rs, str(doc.get("id"))
    except Exception as e:  # noqa: BLE001 -- a broken lock gives a reason, then the next source
        print(f"quality: stack profile not used: {str(e)[:200]}", file=err)
    tree = trusted_tree(repo_dir)
    commit = resolve_ref(repo_dir, tree)
    if commit:
        rc, out = _git(repo_dir, "show", f"{commit}:{RECIPES_FILE}")
        if rc == 0:
            if len(out) > 1024 * 1024:
                print("quality: repo-local recipe file is too large", file=err)
            else:
                rs, reason = parse_recipe_set(out.decode("utf-8", "replace"))
                if rs is None:
                    print(f"quality: repo-local recipe file invalid: {reason}", file=err)
                elif _has_recipes(rs):
                    return rs, "repo-local"
    return None, None


# --------------------------------------------------------------------------------------- #
# report reading
# --------------------------------------------------------------------------------------- #
class _Refuse(Exception):
    pass


def _read_report(checkout, report):
    """Return the bytes of one report, or None when any safety check fails."""
    parts = report.split("/")
    path = checkout
    try:
        for part in parts:
            path = os.path.join(path, part)
            st = os.lstat(path)
            if stat.S_ISLNK(st.st_mode):
                return None
        if not stat.S_ISREG(st.st_mode) or st.st_size > REPORT_CAP:
            return None
        qreal = os.path.realpath(os.path.join(checkout, QUALITY_DIR))
        real = os.path.realpath(path)
        if os.path.commonpath([qreal, real]) != qreal or real == qreal:
            return None
        flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
        fd = os.open(path, flags)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            chunks, total = [], 0
            while True:
                b = os.read(fd, 1 << 20)
                if not b:
                    break
                total += len(b)
                if total > REPORT_CAP:
                    return None
                chunks.append(b)
        finally:
            os.close(fd)
        return b"".join(chunks)
    except (OSError, ValueError):
        return None


def _refuse(*_a, **_k):
    raise _Refuse("doctype or entity")


def _parse_xml(raw):
    """Parse XML bytes. Refuse a DOCTYPE or an entity declaration first. Raises on any problem."""
    p = expat.ParserCreate()
    p.StartDoctypeDeclHandler = _refuse
    p.EntityDeclHandler = _refuse
    p.Parse(raw, True)
    return ET.fromstring(raw)


def _child_tags(el):
    return {c.tag for c in el}


def _parse_junit(raw):
    root = _parse_xml(raw)
    passed = failed = skipped = 0
    for case in root.iter("testcase"):
        tags = _child_tags(case)
        if "failure" in tags or "error" in tags:
            failed += 1
        elif "skipped" in tags:
            skipped += 1
        else:
            passed += 1
    if passed + failed + skipped == 0:
        raise _Refuse("no testcase")
    return {"passed": passed, "failed": failed, "skipped": skipped}


def _int(text):
    if not re.fullmatch(r"[0-9]{1,15}", text.strip()):
        raise _Refuse("not an integer")
    return int(text)


def _cobertura_files(root):
    """Yield (filename, [(line, hits)]) per class and the source directories."""
    sources = [(s.text or "").strip() for s in root.iter("source") if (s.text or "").strip()]
    files = []
    for cls in root.iter("class"):
        lines = []
        for ln in cls.iter("line"):
            try:
                lines.append((int(ln.get("number")), int(float(ln.get("hits", "0")))))
            except (TypeError, ValueError):
                continue
        files.append((cls.get("filename") or "", lines))
    return sources, files


def _parse_cobertura(raw):
    root = _parse_xml(raw)
    covered = _int(root.get("lines-covered", ""))
    valid = _int(root.get("lines-valid", ""))
    if valid <= 0:
        raise _Refuse("no valid lines")
    sources, files = _cobertura_files(root)
    return {"covered": covered, "valid": valid, "sources": sources, "files": files}


def _parse_lcov(raw):
    text = raw.decode("utf-8", "replace")
    covered = valid = 0
    files, cur = [], None
    for line in text.splitlines():
        if line.startswith("SF:"):
            cur = (line[3:], [])
            files.append(cur)
        elif line.startswith("DA:") and cur is not None:
            bits = line[3:].split(",")
            try:
                cur[1].append((int(bits[0]), int(float(bits[1]))))
            except (ValueError, IndexError):
                continue
        elif line.startswith("LH:"):
            covered += _int(line[3:])
        elif line.startswith("LF:"):
            valid += _int(line[3:])
    if valid <= 0:
        raise _Refuse("no valid lines")
    return {"covered": covered, "valid": valid, "sources": [], "files": files}


def _parse_sarif(raw):
    doc = json.loads(raw.decode("utf-8"))
    runs = doc.get("runs") if isinstance(doc, dict) else None
    if not isinstance(runs, list):
        raise _Refuse("no runs")
    results = []
    for run in runs:
        res = run.get("results", []) if isinstance(run, dict) else None
        if not isinstance(res, list):
            raise _Refuse("bad results")
        for r in res:
            if not isinstance(r, dict):
                raise _Refuse("bad result")
            loc = None
            try:
                ploc = r["locations"][0]["physicalLocation"]
                loc = (ploc["artifactLocation"]["uri"], int(ploc["region"]["startLine"]))
            except (KeyError, IndexError, TypeError, ValueError):
                loc = None
            results.append({"rule": r.get("ruleId"), "loc": loc, "error": None})
    return results


def _parse_eslint(raw):
    doc = json.loads(raw.decode("utf-8"))
    if not isinstance(doc, list):
        raise _Refuse("not a list")
    out, entries = [], []
    for ent in doc:
        if not isinstance(ent, dict) or not isinstance(ent.get("messages", []), list):
            raise _Refuse("bad entry")
        path = ent.get("filePath")
        entries.append(path if isinstance(path, str) else "")
        for m in ent.get("messages", []):
            if not isinstance(m, dict):
                raise _Refuse("bad message")
            line = m.get("line")
            loc = (path, line) if isinstance(path, str) and isinstance(line, int) else None
            out.append({"rule": m.get("ruleId"), "loc": loc, "error": m.get("severity") == 2})
    return out, entries


def _parse_jscpd(raw):
    """Parse a jscpd JSON report. Raise ValueError when `statistics.total` lacks the two counts."""
    obj = json.loads(raw)
    total = obj["statistics"]["total"]
    dup, lines = total["duplicatedLines"], total["lines"]
    for n in (dup, lines):
        if type(n) is not int or n < 0 or n >= 10 ** 15:
            raise ValueError("jscpd count is not a non-negative integer below 10**15")
    if dup > lines:
        raise ValueError("jscpd duplicated lines exceed total lines")
    return {"duplicated": dup, "lines": lines}


def _read_and_parse(checkout, recipe):
    """Return the parsed report, or None when it is unreadable."""
    try:
        raw = _read_report(checkout, recipe["report"])
        if raw is None:
            return None
        fmt = recipe["format"]
        if fmt == "junit-xml":
            return _parse_junit(raw)
        if fmt == "cobertura-xml":
            return _parse_cobertura(raw)
        if fmt == "lcov":
            return _parse_lcov(raw)
        if fmt == "sarif":
            res = _parse_sarif(raw)
            return {"results": res, "entries": [r["loc"][0] for r in res if r["loc"]]}
        if fmt == "eslint-json":
            res, entries = _parse_eslint(raw)
            return {"results": res, "entries": entries}
        if fmt == "jscpd-json":
            return _parse_jscpd(raw)
    except Exception:  # noqa: BLE001 -- any malformed report is unreadable, never a guess
        return None
    return None


# --------------------------------------------------------------------------------------- #
# path mapping and added lines
# --------------------------------------------------------------------------------------- #
def map_path(raw, base, checkout_real, tracked):
    """Map a report path to a tracked path of the checkout, or None."""
    try:
        s = raw
        if s.startswith("file://"):
            s = s[len("file://"):]
            i = s.find("/")
            s = s[i:] if i >= 0 else ""
        s = unquote(s)
        if not s or "\x00" in s:
            return None
        real = os.path.realpath(os.path.join(base, s))
    except (ValueError, OSError):
        return None
    prefix = checkout_real + "/"
    if not real.startswith(prefix):
        return None
    rel = real[len(prefix):]
    return rel if rel in tracked else None


_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_C_ESC = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def _unquote_c(s):
    """Decode a git C-style quoted path (without the surrounding quotes)."""
    out = bytearray()
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            if nxt in "01234567":
                j = i + 1
                while j < len(s) and j < i + 4 and s[j] in "01234567":
                    j += 1
                out.append(int(s[i + 1:j], 8) & 255)
                i = j
                continue
            if nxt in _C_ESC:
                out.append(_C_ESC[nxt])
                i += 2
                continue
        out += ch.encode("utf-8", "surrogateescape")
        i += 1
    return out.decode("utf-8", "surrogateescape")


def parse_added_lines(diff_text):
    """Return {path: set(line numbers)} of the added lines of a `git diff -U0` text."""
    added = {}
    cur = None
    rem_old = rem_new = 0
    for line in diff_text.split("\n"):
        if rem_old > 0 or rem_new > 0:
            if line.startswith("-"):
                rem_old -= 1
                continue
            if line.startswith("+"):
                rem_new -= 1
                continue
            if line.startswith("\\"):
                continue
            rem_old = rem_new = 0
        if line.startswith("diff --git "):
            cur = None
        elif line.startswith("+++ "):
            name = line[4:]
            if name.endswith("\t"):
                name = name[:-1]
            if name == "/dev/null":
                cur = None
            else:
                if name.startswith('"') and name.endswith('"') and len(name) >= 2:
                    name = _unquote_c(name[1:-1])
                cur = name[2:] if name.startswith("b/") else name
        elif line.startswith("@@"):
            m = _HUNK_RE.match(line)
            if not m:
                continue
            old_n = int(m.group(2)) if m.group(2) is not None else 1
            start = int(m.group(3))
            new_n = int(m.group(4)) if m.group(4) is not None else 1
            rem_old, rem_new = old_n, new_n
            if cur is not None and new_n > 0:
                added.setdefault(cur, set()).update(range(start, start + new_n))
    return added


# --------------------------------------------------------------------------------------- #
# running recipes
# --------------------------------------------------------------------------------------- #
def recipe_env(checkout):
    """The recipe environment: the GitHub token variables and GH_CONFIG_DIR removed, CLAUDE_PROJECT_DIR
    set to the checkout. This is not a sandbox: recipes run the measured commit's code as the user, so
    other credentials of the user (a default gh config, git credential helpers, SSH agent, ~/.npmrc,
    cloud profiles) stay reachable."""
    env = {k: v for k, v in os.environ.items() if k not in SECRET_ENV}
    env["CLAUDE_PROJECT_DIR"] = checkout
    return env


def _run_command(command, cwd, env, timeout):
    """Run one recipe command through /bin/sh. Returns "timeout" or "ran". This is the only place
    that starts a shell."""
    try:
        proc = subprocess.Popen(["/bin/sh", "-c", command], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
    except OSError:
        return "ran"
    result = "ran"
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        result = "timeout"
    finally:
        # Always end the whole group: background children of a recipe must not outlive the checkout.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.wait(timeout=30)
        except Exception:  # noqa: BLE001
            pass
    return result


def _distinct_commands(recipe_set):
    seen = []
    for key in RECIPE_KEYS:
        for r in recipe_set.get(key) or []:
            if r["command"] not in seen:
                seen.append(r["command"])
    return seen


def _fresh_quality_dir(checkout):
    """Delete and re-create <checkout>/.foundry/quality. Return False when a path is unsafe."""
    foundry = os.path.join(checkout, ".foundry")
    quality = os.path.join(foundry, "quality")
    try:
        if os.path.lexists(foundry):
            st = os.lstat(foundry)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                return False
        if os.path.lexists(quality):
            st = os.lstat(quality)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                return False
        if os.path.lexists(foundry) is False:
            os.mkdir(foundry)
        if os.path.lexists(quality):
            shutil.rmtree(quality)
        os.mkdir(quality)
    except OSError:
        return False
    return True


def _tracked_paths(checkout):
    rc, out = _git(checkout, "ls-files", "-z")
    if rc != 0:
        return []
    return [p.decode("utf-8", "surrogateescape") for p in out.split(b"\x00") if p]


def compute_size(checkout, tracked):
    files = lines = 0
    for rel in tracked:
        path = os.path.join(checkout, rel)
        try:
            st = os.lstat(path)
            if not stat.S_ISREG(st.st_mode):
                continue
            with open(path, "rb") as fh:
                head = fh.read(8192)
                if b"\x00" in head:
                    continue
                n = sum(1 for ln in head.split(b"\n")[:-1] if ln.strip())
                tail = head.split(b"\n")[-1]
                while True:
                    chunk = fh.read(1 << 20)
                    if not chunk:
                        break
                    pieces = (tail + chunk).split(b"\n")
                    n += sum(1 for ln in pieces[:-1] if ln.strip())
                    tail = pieces[-1]
                if tail.strip():
                    n += 1
        except OSError:
            continue
        files += 1
        lines += n
    return files, lines


# --------------------------------------------------------------------------------------- #
# measuring one commit
# --------------------------------------------------------------------------------------- #
def _pct(num, den):
    return round(num / den * 100, 2)


def _source_values(recipe_set, parsed, statuses):
    """Return the values of the four recipe sources (strings `unavailable` for a non-ok source)."""
    v = {k: UNAVAILABLE for k in VALUE_KEYS}
    if statuses["tests"] == "ok":
        reps = parsed["tests"]
        v["tests_passed"] = sum(r["passed"] for r in reps)
        v["tests_failed"] = sum(r["failed"] for r in reps)
        v["tests_skipped"] = sum(r["skipped"] for r in reps)
    if statuses["coverage"] == "ok":
        reps = parsed["coverage"]
        v["coverage_line_pct"] = _pct(sum(r["covered"] for r in reps), sum(r["valid"] for r in reps))
    if statuses["static"] == "ok":
        results = [x for rep in parsed["static"] for x in rep["results"]]
        v["static_findings"] = len(results)
        if all(r["format"] == "eslint-json" for r in recipe_set["static"]):
            v["static_errors"] = sum(1 for x in results if x["error"])
    if statuses["complexity"] == "ok":
        n = 0
        for recipe, rep in zip(recipe_set["complexity"], parsed["complexity"]):
            n += sum(1 for x in rep["results"] if x["rule"] == recipe["rule"])
        v["complex_functions"] = n
    if statuses.get("duplication") == "ok":
        reps = parsed["duplication"]
        lines = sum(r["lines"] for r in reps)
        v["duplication_pct"] = _pct(sum(r["duplicated"] for r in reps), lines) if lines else 0.0
    return v


def _new_code_values(checkout, checkout_real, tracked_set, recipe_set, parsed, statuses, base_commit, head):
    """The four new-code values of a pr-head snapshot."""
    out = {k: UNAVAILABLE for k in ("new_lines_coverable", "new_lines_covered", "new_code_coverage_pct",
                                    "new_static_findings")}
    rc, diff = _git(checkout, "diff", "-U0", "-M", "--no-color", "--no-ext-diff", "--no-textconv", base_commit, head, timeout=120)
    if rc != 0:
        return out
    added = parse_added_lines(diff.decode("utf-8", "surrogateescape"))
    if statuses["coverage"] == "ok":
        cov, usable = {}, True
        for rep in parsed["coverage"]:
            if rep["files"]:
                mapped_any = False
                for fname, lines in rep["files"]:
                    p = None
                    for b in (rep["sources"] or [checkout]):
                        p = map_path(fname, b, checkout_real, tracked_set)
                        if p:
                            break
                    if p is None:
                        continue
                    mapped_any = True
                    entry = cov.setdefault(p, {})
                    for ln, hits in lines:
                        entry[ln] = max(entry.get(ln, 0), hits)
                if not mapped_any:
                    usable = False
        if usable:
            coverable = covered = 0
            for p, lines in added.items():
                entry = cov.get(p)
                if not entry:
                    continue
                for ln in lines:
                    if ln in entry:
                        coverable += 1
                        if entry[ln] > 0:
                            covered += 1
            out["new_lines_coverable"] = coverable
            out["new_lines_covered"] = covered
            if coverable > 0:
                out["new_code_coverage_pct"] = _pct(covered, coverable)
    if statuses["static"] == "ok":
        usable, count = True, 0
        for rep in parsed["static"]:
            if rep["entries"] and not any(map_path(e, checkout, checkout_real, tracked_set) for e in rep["entries"]
                                          if e):
                usable = False
                break
            for res in rep["results"]:
                if not res["loc"]:
                    continue
                p = map_path(res["loc"][0], checkout, checkout_real, tracked_set)
                if p and res["loc"][1] in added.get(p, ()):
                    count += 1
        if usable:
            out["new_static_findings"] = count
    return out


def measure_commit(repo_dir, commit, scope, base_commit, recipe_set, timeout):
    """Measure one commit in a temporary worktree. Return (values, sources). The worktree and its
    temporary directory are removed in a finally block."""
    tmp = tempfile.mkdtemp(prefix="foundry-quality-")
    checkout = tmp
    added = False
    try:
        rc, _ = _git(repo_dir, "-c", "core.hooksPath=/dev/null", "worktree", "add", "--detach", "--quiet",
                     checkout, commit, timeout=300)
        if rc != 0:
            raise QualityError("git worktree add failed")
        added = True
        checkout_real = os.path.realpath(checkout)
        tracked = _tracked_paths(checkout)
        tracked_set = set(tracked)
        size_files, size_lines = compute_size(checkout, tracked)
        have = _has_recipes(recipe_set)
        parsed = {}
        statuses = {k: "no-profile" for k in RECIPE_KEYS}
        timed_out = set()
        if have:
            usable_dir = _fresh_quality_dir(checkout)
            if usable_dir:
                env = recipe_env(checkout)
                for command in _distinct_commands(recipe_set):
                    if _run_command(command, checkout, env, timeout) == "timeout":
                        timed_out.add(command)
            for key in RECIPE_KEYS:
                recipes = recipe_set.get(key)
                if not recipes:
                    statuses[key] = "no-recipe"
                    continue
                reps = [(_read_and_parse(checkout, r) if usable_dir else None) for r in recipes]
                parsed[key] = reps
                if any(r["command"] in timed_out for r in recipes):
                    statuses[key] = "timeout"
                elif any(rep is None for rep in reps):
                    statuses[key] = "report-unreadable"
                else:
                    statuses[key] = "ok"
        values = _source_values(recipe_set or {}, parsed, statuses) if have else {k: UNAVAILABLE for k in VALUE_KEYS}
        if scope == "pr-head" and have:
            values.update(_new_code_values(checkout, checkout_real, tracked_set, recipe_set, parsed, statuses,
                                           base_commit, commit))
        values["size_files"] = size_files
        values["size_lines"] = size_lines
        sources = dict(statuses)
        sources["size"] = "ok"
        return values, sources
    finally:
        if added:
            _git(repo_dir, "worktree", "remove", "--force", checkout, timeout=120)
        shutil.rmtree(tmp, ignore_errors=True)
        _git(repo_dir, "worktree", "prune", timeout=60)


# --------------------------------------------------------------------------------------- #
# capture
# --------------------------------------------------------------------------------------- #
def _find_existing(repo, commit, scope, base_commit, sha, label=None):
    events, _ = fo.read_events(None, ["quality.snapshot"])
    found = None
    for ev in events:
        d = ev["data"]
        if (ev["provenance"].get("repo") == repo and d.get("commit") == commit and d.get("scope") == scope
                and d.get("base_commit") == base_commit and d.get("recipes_sha256") == sha
                and (label is None or ev["provenance"].get("release") == label)):
            found = ev
    return found


def validate_capture_args(scope, base, version, pr, timeout, release_id=None):
    """Raise QualityError for an invalid argument. Return (pr int | None, timeout int)."""
    if scope not in ("pr", "release"):
        raise QualityError("--scope must be pr or release")
    if scope == "pr" and not base:
        raise QualityError("--scope pr needs --base")
    if scope == "release" and (version is None) == (release_id is None):
        raise QualityError("--scope release needs exactly one of --version and --release-id")
    if scope == "pr" and release_id is not None:
        raise QualityError("--release-id needs --scope release")
    if version is not None and not VERSION_RE.match(version):
        raise QualityError("--version must look like 1.2.3")
    if release_id is not None and (len(release_id) > RELEASE_ID_MAX
                                   or not RELEASE_ID_RE.fullmatch(release_id)):
        raise QualityError("--release-id must be lowercase letters, digits, '.' and '-' "
                           f"(at most {RELEASE_ID_MAX} characters)")
    pr_n = None
    if pr is not None:
        if not re.fullmatch(r"[0-9]{1,9}", str(pr)) or int(pr) < 1:
            raise QualityError("--pr must be a positive integer")
        pr_n = int(pr)
    try:
        t = int(timeout)
    except (TypeError, ValueError):
        raise QualityError("--timeout must be a positive integer")
    if t < 1:
        raise QualityError("--timeout must be a positive integer")
    return pr_n, t


def _retro():
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    return importlib.import_module("foundry_retro")


def retro_repos(project_dir=None):
    """The retro's repo set (the resolver of foundry_retro, shared). QualityError when it cannot resolve."""
    r = _retro()
    try:
        return r.resolve_repos(project_dir=project_dir)
    except r.RetroError as e:
        raise QualityError(f"cannot resolve the retro repo set: {e}")


def release_closed_ts(release_id, project_dir=None):
    """The `ts` of the first ok `release-closed` event of the release id, or None."""
    events, _ = fo.read_events(project_dir, ["release.verify"])
    for ev in events:
        d = ev["data"]
        if d.get("check") == "release-closed" and d.get("ok") is True and d.get("version") == release_id:
            return ev["ts"]
    return None


def release_commit(repo_dir, release_id, err):
    """The first-parent commit of the trusted ref at the close time of the release. QualityError if none."""
    ts = release_closed_ts(release_id)
    ref = trusted_tree(repo_dir)
    if not ts:
        raise QualityError(f"no release-closed event for release id {release_id} (ref {ref})")
    rc, out = _git(repo_dir, "rev-list", "-1", "--first-parent", f"--before={ts}", "--end-of-options", ref)
    text = out.decode("utf-8", "replace").strip()
    if rc != 0 or not HEX40_RE.match(text):
        raise QualityError(f"no commit on {ref} at or before {ts} for release id {release_id}")
    print(f"quality: release id {release_id}: ref {ref}, commit {text}", file=err)
    return text


def _proc_start(pid):
    """The start time of a process from /proc/<pid>/stat field 22 (Linux), else None."""
    try:
        with open(f"/proc/{int(pid)}/stat", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        return text[text.rindex(")") + 2:].split()[19]
    except (OSError, ValueError, IndexError):
        return None


def _pid_alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OverflowError):
        return True
    except (OSError, ValueError):
        return False
    return True


def _lock_is_live(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            data = json.loads(os.read(fd, 4096).decode("utf-8", "replace"))
        finally:
            os.close(fd)
        pid, start = data["pid"], data.get("start")
        if not isinstance(pid, int) or isinstance(pid, bool) or pid < 1:
            return False
    except (OSError, ValueError, KeyError, TypeError):
        return False
    if not _pid_alive(pid):
        return False
    now = _proc_start(pid)
    if start is not None and now is not None:
        return str(start) == str(now)
    return True


def _lock_body():
    return json.dumps({"pid": os.getpid(), "start": _proc_start(os.getpid())}).encode()


def _publish_lock(qdir, path):
    """Write the lock body to a private temp file (O_CREAT | O_EXCL | O_NOFOLLOW), then `os.link` it to
    `path`: the lock appears whole or not at all, never empty. FileExistsError when it is held."""
    tmp = os.path.join(qdir, f".{LOCK_NAME}.{os.getpid()}.{os.urandom(4).hex()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        try:
            os.write(fd, _lock_body())
        finally:
            os.close(fd)
        os.link(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _ledger_dir_usable(root):
    """True when `<root>/.foundry` is a writable directory, or is absent under a writable root: the
    ledger itself can be written. Only then does a lock failure fail closed."""
    ldir = os.path.join(root, ".foundry")
    if os.path.lexists(ldir):
        return os.path.isdir(ldir) and not os.path.islink(ldir) and os.access(ldir, os.W_OK)
    return os.access(root, os.W_OK)


def acquire_capture_lock():
    """Take `<ledger root>/.foundry/quality/capture.lock`. Return its path, or None only when the ledger
    root itself is not writable (the snapshot write fails there too). QualityError when a live capture
    holds it, the directory is a symlink, or the lock cannot be made in a writable ledger."""
    root = fo.ledger_root()
    for d in (os.path.join(root, ".foundry"), os.path.join(root, QUALITY_DIR)):
        if os.path.islink(d):
            raise QualityError("the quality directory is a symlink")
    qdir = os.path.join(root, QUALITY_DIR)
    try:
        os.makedirs(qdir, exist_ok=True)
    except OSError:
        if not _ledger_dir_usable(root):
            return None         # an unwritable ledger fails open, as the snapshot write does
        raise QualityError("quality: cannot create the capture lock")
    if os.path.islink(qdir) or os.path.islink(os.path.join(root, ".foundry")):
        raise QualityError("the quality directory is a symlink")
    path = os.path.join(qdir, LOCK_NAME)
    for attempt in (0, 1):
        try:
            _publish_lock(qdir, path)
            return path
        except FileExistsError:
            if attempt or _lock_is_live(path):
                raise QualityError(LOCK_BUSY)
            # A stale lock: move it aside atomically. Only one capture wins the rename; the loser
            # finds the path gone or replaced and retries the link once.
            aside = os.path.join(qdir, f".{LOCK_NAME}.stale.{os.getpid()}.{os.urandom(4).hex()}")
            try:
                os.rename(path, aside)
            except FileNotFoundError:
                continue
            except OSError:
                raise QualityError(LOCK_BUSY)
            if _lock_is_live(aside):        # another capture published between our check and rename
                try:
                    os.rename(aside, path)
                except OSError:
                    pass
                raise QualityError(LOCK_BUSY)
            try:
                os.unlink(aside)
            except OSError:
                pass
            continue
        except OSError:
            if not _ledger_dir_usable(root):
                return None
            raise QualityError("quality: cannot create the capture lock")
    raise QualityError(LOCK_BUSY)


def release_capture_lock(path):
    """Remove the lock only when it is still this process's lock."""
    if not path:
        return
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            data = os.read(fd, 4096)
        finally:
            os.close(fd)
        if json.loads(data.decode("utf-8", "replace")).get("pid") != os.getpid():
            return
        os.unlink(path)
    except (OSError, ValueError, AttributeError):
        pass


def capture(scope, commit, base=None, version=None, pr=None, repo=None, repo_dir=None,
            timeout=DEFAULT_TIMEOUT, out=None, err=None, release_id=None):
    """Capture one snapshot (release) or two (pr). Return the exit code; raise QualityError for a
    usage or setup failure before any recipe runs."""
    out = out or sys.stdout
    err = err or sys.stderr
    pr_n, tmo = validate_capture_args(scope, base, version, pr, timeout, release_id)
    repo_dir = os.path.realpath(repo_dir or os.getcwd())
    slug = repo_slug(repo_dir, repo)
    if not slug:
        raise QualityError("cannot name the repository: pass --repo owner/repo")
    if release_id is not None:
        repos = retro_repos()
        if slug not in repos:
            raise QualityError(f"repository {slug} is not in the retro repo set: {', '.join(sorted(repos))}")
        if commit is None:
            commit = release_commit(repo_dir, release_id, err)
    elif commit is None:
        raise QualityError("--commit is required")
    head = resolve_ref(repo_dir, commit)
    if not head:
        raise QualityError("--commit does not resolve to a commit")
    plan = []
    if scope == "pr":
        b = resolve_ref(repo_dir, base)
        if not b:
            raise QualityError("--base does not resolve to a commit")
        m = _merge_base(repo_dir, b, head)
        if not m:
            raise QualityError("no merge base")
        plan = [("pr-base", m, m), ("pr-head", head, m)]
    else:
        plan = [("release", head, None)]
    _git(repo_dir, "worktree", "prune", timeout=60)
    recipe_set, profile_id = select_recipes(repo_dir, err)
    sha = recipes_sha256(recipe_set) if _has_recipes(recipe_set) else None
    if not _has_recipes(recipe_set):
        recipe_set, profile_id = None, None
    label = (release_id if release_id is not None else f"v{version}") if scope == "release" else None
    for snap_scope, snap_commit, base_commit in plan:
        existing = _find_existing(slug, snap_commit, snap_scope, base_commit, sha, label)
        if existing:
            print(f"{snap_scope}\t{existing['event_id']}", file=out)
            continue
        lock = acquire_capture_lock() if snap_scope == "release" else None
        try:
            if lock:
                existing = _find_existing(slug, snap_commit, snap_scope, base_commit, sha, label)
                if existing:
                    print(f"{snap_scope}\t{existing['event_id']}", file=out)
                    continue
            values, sources = measure_commit(repo_dir, snap_commit, snap_scope, base_commit,
                                             recipe_set, tmo)
            event_id = _write_snapshot(slug, snap_scope, snap_commit, base_commit, profile_id, sha,
                                       values, sources, version, release_id, pr_n)
        finally:
            if lock:
                release_capture_lock(lock)
        print(f"{snap_scope}\t{event_id}", file=out)
    return 0


def _write_snapshot(slug, snap_scope, snap_commit, base_commit, profile_id, sha, values, sources,
                    version, release_id, pr_n):
    data = {"commit": snap_commit, "scope": snap_scope, "base_commit": base_commit,
            "profile_id": profile_id, "recipes_sha256": sha, "values": values, "sources": sources}
    prov = {"repo": slug, "commit": snap_commit}
    if snap_scope == "release":
        prov["release"] = release_id if release_id is not None else f"v{version}"
    if pr_n is not None:
        data["pr"] = pr_n
        prov["pr_url"] = f"https://github.com/{slug}/pull/{pr_n}"
    event, _reason = fo.append_event("quality.snapshot", data, prov, source=SOURCE, project_dir=None)
    return event["event_id"] if event else "write-failed"


# --------------------------------------------------------------------------------------- #
# deltas and pending (read-only)
# --------------------------------------------------------------------------------------- #
def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def delta(to_values, from_values):
    out = {}
    for k in sorted(set(to_values) | set(from_values)):
        a, b = to_values.get(k, UNAVAILABLE), from_values.get(k, UNAVAILABLE)
        out[k] = round(a - b, 2) if _num(a) and _num(b) else UNAVAILABLE
    return out


def _last(events, pred):
    hit = None
    for ev in events:
        if pred(ev):
            hit = ev
    return hit


def _compare(to_ev, from_ev):
    to_sha, from_sha = to_ev["data"].get("recipes_sha256"), from_ev["data"].get("recipes_sha256")
    changed = to_sha is None or from_sha is None or to_sha != from_sha
    tv, fv = to_ev["data"].get("values", {}), from_ev["data"].get("values", {})
    values = ({k: UNAVAILABLE for k in sorted(set(tv) | set(fv))} if changed else delta(tv, fv))
    return {"from": from_ev["event_id"], "to": to_ev["event_id"], "recipes_changed": changed,
            "values": values}


def _merged_head(events, repo, pr):
    ev = _last(events, lambda e: e["type"] == "merge.result" and e["data"].get("status") == "merged"
               and e["data"].get("repo") == repo and e["data"].get("pr") == pr)
    return ev["data"].get("head") if ev else None


def _snapshot(events, repo, scope, commit):
    return _last(events, lambda e: e["type"] == "quality.snapshot" and e["data"].get("scope") == scope
                 and e["provenance"].get("repo") == repo and e["data"].get("commit") == commit)


def pr_delta(repo, pr, project_dir=None):
    events, _ = fo.read_events(project_dir, ["merge.result", "quality.snapshot"])
    head = _merged_head(events, repo, pr)
    if not head:
        return None
    to_ev = _snapshot(events, repo, "pr-head", head)
    if not to_ev or not to_ev["data"].get("base_commit"):
        return None
    from_ev = _snapshot(events, repo, "pr-base", to_ev["data"]["base_commit"])
    if not from_ev:
        return None
    return _compare(to_ev, from_ev)


def _vkey(version):
    return tuple(int(x) for x in version.split("."))


def _tagged_versions(events):
    vs = {e["data"]["version"] for e in events if e["type"] == "release.verify"
          and e["data"].get("check") == "tag-pin" and e["data"].get("ok") is True}
    return sorted(vs, key=_vkey)


def previous_release(events, version):
    lower = [v for v in _tagged_versions(events) if _vkey(v) < _vkey(version)]
    return lower[-1] if lower else None


def release_delta(project_dir, version, prev_version=None):
    events, _ = fo.read_events(project_dir, ["quality.snapshot", "release.verify"])
    prev = prev_version or previous_release(events, version)
    if not prev:
        return None

    def rel(v, repo=None):
        return _last(events, lambda e: e["type"] == "quality.snapshot" and e["data"].get("scope") == "release"
                     and e["provenance"].get("release") == f"v{v}"
                     and (repo is None or e["provenance"].get("repo") == repo))

    to_ev = rel(version)
    if not to_ev:
        return None
    from_ev = rel(prev, to_ev["provenance"].get("repo"))
    if not from_ev:
        return None
    result = _compare(to_ev, from_ev)
    result["version"] = version
    result["prev_version"] = prev
    return result


def pending(project_dir=None):
    events, _ = fo.read_events(project_dir, ["merge.result", "quality.snapshot", "release.verify"])
    last_idx = {}
    for i, ev in enumerate(events):
        if ev["type"] == "merge.result" and ev["data"].get("status") == "merged":
            last_idx[(ev["data"].get("repo"), ev["data"].get("pr"))] = i
    prs = []
    for (repo, pr), i in sorted(last_idx.items(), key=lambda kv: kv[1]):
        d = events[i]["data"]
        head = d.get("head")
        if not head:
            continue
        snap = _snapshot(events, repo, "pr-head", head)
        gap = snap is None
        if snap is not None:
            bc = snap["data"].get("base_commit")
            gap = not bc or _snapshot(events, repo, "pr-base", bc) is None
        if gap:
            prs.append({"repo": repo, "pr": pr, "head": head, "merge_commit": d.get("merge_commit")})
    releases = _pending_releases(project_dir)
    return {"prs": prs, "releases": releases}


def _pending_releases(project_dir=None):
    """Releases of the retro's window source with no release snapshot from a repo of the retro set.
    Oldest first by release event `ts`. Each entry: {version, kind}."""
    r = _retro()
    try:
        events, _ = fo.read_events(project_dir)
        repos = r.resolve_repos(project_dir=project_dir)
        source = r.choose_source(events, r.configured_source(project_dir))
    except r.RetroError as e:
        raise QualityError(f"cannot resolve the retro window source: {e}")
    ledger = r._Ledger(events, repos, source=source)
    kind = "version" if source == "tag-pin" else "release-id"
    measured = {e["provenance"].get("release") for e in events if e["type"] == "quality.snapshot"
                and e["data"].get("scope") == "release" and e["provenance"].get("repo") in repos}
    order = sorted(ledger.versions, key=lambda v: (ledger.tag[v], v))
    valid = VERSION_RE if kind == "version" else RELEASE_ID_RE
    return [{"version": v, "kind": kind} for v in order
            if isinstance(v, str) and valid.fullmatch(v) and len(v) <= 64
            and ledger.release_label(v) not in measured]
