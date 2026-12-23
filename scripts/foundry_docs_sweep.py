#!/usr/bin/env python3
"""foundry_docs_sweep.py -- find every doc a release may have made stale, and bind a verdict to each.

Charter: specs/features/foundry/release-eng/release-docs-sweep (AC-RDS-1..7).

`candidates` lists each markdown doc (plugin tree and companion repos) whose text names something the
release changed. `verdict` records, for one listed doc, "updated" or "not-affected" with a reason, in
`docs/releases/v<version>-docs-sweep.json`. The `docs-sweep` item of `foundry-cut-release.py` calls
`check()`, which proves that each listed doc has a verdict that the repository state supports. The
script lists; a fresh-context reviewer and the session decide. The check cannot prove a
`not-affected` verdict is right; that coverage is a practice (CLAUDE.md "Delivery sign-off"), not a control.

Reads: git objects only, through `_GIT_BASE` (and `--no-ext-diff --no-textconv` for diff and log).
No network call. The only write is the sweep file in the `verdict` command (temp file, then rename).
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import string
import sys
import tempfile
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

PLUGIN = "plugin"
SWEEP_DIR = "docs/releases"
REASON_MAX = 280
VERDICTS = ("updated", "not-affected")
STOP_TOKENS = frozenset({
    "README.md", "SKILL.md", "CHANGELOG.md", "__init__.py", "conftest.py",
    "--tree", "--version", "--project-dir", "--next",
})
_EXCLUDED_PREFIXES = ("specs/", "tests/", "docs/releases/")
_RO = ["--no-ext-diff", "--no-textconv"]
_SOURCE_DIRS = ("skills/", "agents/", "scripts/", "hooks/", "workflows/")
_TOKEN_DIRS = ("scripts/", "hooks/", "workflows/")
_STRIP = "".join(c for c in string.punctuation if c not in "-/")
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_MAX_LISTED = 10
_LOCAL_PATH_RE = re.compile(r"(?<![\w.-])/+[^\s/]|~[^\s/]*/|\$HOME\b|\$\{HOME\}|\b[A-Za-z]:[\\/]")
_BAD_CATEGORIES = ("Cc", "Cf", "Co", "Cs", "Cn", "Zl", "Zp")


class SweepError(Exception):
    """A usage or state problem the caller can fix; printed as one line."""


_cut_mod = None


def _cut():
    """The sibling foundry-cut-release.py (by path), loaded once: its safe-git helpers are the only ones used."""
    global _cut_mod
    if _cut_mod is None:
        spec = importlib.util.spec_from_file_location("foundry_cut_release_for_docs_sweep",
                                                       os.path.join(HERE, "foundry-cut-release.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _cut_mod = mod
    return _cut_mod


def bind(cut_namespace):
    """Use the caller's own copy of the cut-release helpers, so an `ObserveError` raised here is the class its
    caller catches. `foundry-cut-release.py` calls this with its own globals before each check."""
    global _cut_mod
    _cut_mod = cut_namespace


def sweep_path(version):
    return f"{SWEEP_DIR}/v{version}-docs-sweep.json"


# --- reasons ------------------------------------------------------------------------------------ #
def reason_problem(reason):
    """None when the reason is acceptable, else a short text. Used by `verdict` and by the check."""
    if not isinstance(reason, str) or not reason.strip():
        return "the reason is empty"
    if len(reason) > REASON_MAX:
        return f"the reason is longer than {REASON_MAX} characters"
    if any(unicodedata.category(c) == "Cc" for c in reason):
        return "the reason holds a control character"
    if any(unicodedata.category(c) in _BAD_CATEGORIES for c in reason):
        return "the reason holds a Unicode format character or a private-use, unassigned or separator character"
    if _LOCAL_PATH_RE.search(reason):
        return "the reason holds an absolute local path"
    try:
        import foundry_security_review as sec
        findings = sec.scan_text(reason, "reason")
    except Exception:  # noqa: BLE001 -- a scan that cannot run is not a clean scan
        return "the secret scan could not run on the reason"
    if findings:
        return "the reason is flagged by the secret scan"
    return None


# --- tokens ------------------------------------------------------------------------------------- #
_FENCE_RE = re.compile(r"(?ms)^[ \t]*(```|~~~).*?(?:^[ \t]*\1[^\n]*$|\Z)")
_SPAN_RE = re.compile(r"`([^`\n]+)`")


def changelog_tokens(section):
    """AC-RDS-1 (a): pieces of inline backticked spans, outside fenced blocks."""
    text = _FENCE_RE.sub("", section)
    out = set()
    for span in _SPAN_RE.findall(text):
        for piece in span.split():
            piece = piece.strip(_STRIP)
            if len(piece) >= 4 and any(c in piece for c in "-_./"):
                out.add(piece)
    return out


def diff_tokens(paths):
    """AC-RDS-1 (b): tokens that name the files a diff touched."""
    out = set()
    for p in paths:
        m = re.fullmatch(r"skills/([^/]+)/SKILL\.md", p)
        if m:
            out.add("/foundry:" + m.group(1))
            continue
        m = re.fullmatch(r"agents/([^/]+)\.md", p)
        if m:
            out.add("foundry:" + m.group(1))
            continue
        if p.startswith(_TOKEN_DIRS):
            out.add(p.rsplit("/", 1)[-1])
    return out


# --- reading repositories ----------------------------------------------------------------------- #
def _regular_files(directory, commit):
    """{path: blob id} for every regular file (mode 100644 or 100755) at a commit."""
    cut = _cut()
    rc, out = cut._sgit(directory, "ls-tree", "-r", "-z", "--full-tree", commit)
    if rc != 0:
        raise cut.ObserveError(f"git ls-tree {cut._clean(commit, 12)}", "exited non-zero")
    files = {}
    for rec in out.split("\0"):
        if not rec:
            continue
        meta, _tab, path = rec.partition("\t")
        parts = meta.split()
        if len(parts) == 3 and parts[1] == "blob" and parts[0] in cut._REGULAR_MODES:
            files[path] = parts[2]
    return files


def _read_blobs(directory, blob_ids):
    """{blob id: text} through one `git cat-file --batch` call."""
    cut = _cut()
    ids = sorted(set(blob_ids))
    if not ids:
        return {}
    rc, raw, _err = cut._run([*cut._GIT_BASE, "-C", directory, "cat-file", "--batch"],
                             input=("\n".join(ids) + "\n").encode("ascii"), binary=True)
    if rc != 0:
        raise cut.ObserveError("git cat-file --batch", "exited non-zero")
    return dict(cut._parse_batch(raw, ids))


def _changed_files(tree, prev, ref):
    """[(status, path)] for the diff from the previous tag to ref; renames count as a remove and an add."""
    cut = _cut()
    rc, out = cut._sgit(tree, "diff", "--name-status", "--no-renames", "-z", *_RO, prev, ref, "--")
    if rc != 0:
        raise cut.ObserveError("git diff", "exited non-zero")
    parts = [p for p in out.split("\0")]
    if parts and parts[-1] == "":
        parts.pop()
    return [(parts[i], parts[i + 1]) for i in range(0, len(parts) - 1, 2)]


def _plugin_excluded(path):
    return path == "CHANGELOG.md" or path.startswith(_EXCLUDED_PREFIXES) or "node_modules/" in path


def companions(project_dir):
    """([{name, rdir, branch}], [problem]) for the configured `release.docs_repos`."""
    cut = _cut()
    repos = cut.project_release_config(project_dir).get("docs_repos") or []
    out, problems, seen = [], [], set()
    for r in repos:
        name = r.get("name") if isinstance(r, dict) else None
        root = r.get("root") if isinstance(r, dict) else None
        if not (isinstance(name, str) and cut._NAME_RE.fullmatch(name)) or name == PLUGIN or name in seen:
            problems.append("a docs_repos entry has no valid unique name")
            continue
        seen.add(name)
        rdir, branch, problem = cut.docs_repo_root(project_dir, name, root)
        if problem:
            problems.append(problem)
            continue
        out.append({"name": name, "rdir": rdir, "branch": branch})
    return sorted(out, key=lambda c: c["name"]), problems


# --- the candidate list ------------------------------------------------------------------------- #
def build(tree, ref, version, project_dir, commits=None):
    """The candidate list at plugin `ref`. `commits` ({name: sha}) pins companion repos to recorded commits;
    without it each companion is read at refs/remotes/origin/<default branch>. Returns a dict with the
    printable keys plus `changed` (set of paths in the diff) and `prev` (the previous tag)."""
    cut = _cut()
    if not cut._VERSION_RE.fullmatch(version or ""):
        raise SweepError("--version must be X.Y.Z")
    prev = cut._previous_tag(tree, version)
    if prev is None:
        raise SweepError(f"no previous tag below v{version}; the sweep needs a previous release to diff against")
    plugin_commit = cut._commit_of(tree, ref)
    if plugin_commit is None:
        raise SweepError(f"{cut._clean(ref, 40)} is not a commit in the plugin tree")
    comps, problems = companions(project_dir)
    if problems:
        raise SweepError("; ".join(problems))
    roots = [{"name": PLUGIN, "commit": plugin_commit}]
    for c in comps:
        if commits is not None:
            commit = commits.get(c["name"])
        else:
            commit = cut._commit_of(c["rdir"], f"refs/remotes/origin/{c['branch']}")
        if not commit:
            raise SweepError(f"{c['name']}: refs/remotes/origin/{c['branch']} does not exist; fetch the repo first")
        roots.append({"name": c["name"], "commit": commit})

    section = cut.changelog_section_at(tree, plugin_commit, version)
    changes = _changed_files(tree, prev, plugin_commit)
    changed = {p for _s, p in changes}
    tokens = changelog_tokens(section) | diff_tokens(changed)
    tokens -= STOP_TOKENS
    tokens -= {version, f"v{version}"}

    plugin_files = _regular_files(tree, plugin_commit)
    sources = []
    for status, path in sorted(set(changes), key=lambda sp: sp[1]):
        if path == "CHANGELOG.md" or path.startswith(_SOURCE_DIRS):
            blob = None if status == "D" else plugin_files.get(path)
            sources.append({"path": path, "blob": blob})

    candidates = []
    sets = [(PLUGIN, tree, plugin_commit, plugin_files, True)]
    for c, root in zip(comps, roots[1:]):
        sets.append((c["name"], c["rdir"], root["commit"], _regular_files(c["rdir"], root["commit"]), False))
    for name, directory, commit, files, is_plugin in sets:
        paths = [p for p in files if p.endswith(".md") and not (is_plugin and _plugin_excluded(p))]
        texts = _read_blobs(directory, [files[p] for p in paths])
        for p in paths:
            text = texts.get(files[p], "")
            hit = sorted(t for t in tokens if t in text)
            if hit:
                candidates.append({"doc": f"{name}:{p}", "blob": files[p], "tokens": hit})
    candidates.sort(key=lambda c: c["doc"])

    hash_roots = [{"name": PLUGIN}] + [dict(r) for r in roots[1:]]
    digest = hashlib.sha256(json.dumps({"roots": hash_roots, "candidates": candidates, "sources": sources},
                                       sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return {"version": version, "roots": roots, "token_count": len(tokens), "candidates": candidates,
            "sources": sources, "candidates_sha256": digest, "changed": changed, "prev": prev}


def _public(result):
    return {k: v for k, v in result.items() if k not in ("changed", "prev")}


# --- the verdict command ------------------------------------------------------------------------ #
def _target(tree, version):
    real_tree = os.path.realpath(tree)
    parent = os.path.join(tree, "docs", "releases")
    target = os.path.join(parent, f"v{version}-docs-sweep.json")
    if (os.path.realpath(parent) != os.path.join(real_tree, "docs", "releases")
            or any(os.path.islink(p) for p in (os.path.join(tree, "docs"), parent, target))):
        raise SweepError(f"{SWEEP_DIR} or the sweep file resolves through a symbolic link; refusing to write")
    return parent, target


def record_verdict(tree, version, project_dir, doc, verdict, reason, reset=False):
    cut = _cut()
    if not cut._VERSION_RE.fullmatch(version or ""):
        raise SweepError("--version must be X.Y.Z")
    if verdict not in VERDICTS:
        raise SweepError(f"--verdict must be one of: {', '.join(VERDICTS)}")
    problem = reason_problem(reason)
    if problem:
        raise SweepError(problem)
    res = build(tree, "HEAD", version, project_dir)
    if doc not in {c["doc"] for c in res["candidates"]}:
        raise SweepError(f"{cut._clean(doc, 120)} is not a candidate; run `candidates` and use a listed doc")
    parent, target = _target(tree, version)
    entries = []
    if os.path.exists(target) and not reset:
        try:
            with open(target, encoding="utf-8") as fh:
                old = json.load(fh)
            entries = [e for e in old["entries"]]
            if not all(isinstance(e, dict) and isinstance(e.get("doc"), str) for e in entries):
                raise ValueError("entries")
        except (OSError, ValueError, KeyError, TypeError):
            raise SweepError(f"{sweep_path(version)} does not parse; pass --reset to start it again")
        stale = [e for e in entries if e.get("candidates_sha256") != res["candidates_sha256"]]
        if stale:
            raise SweepError(f"{len(stale)} recorded verdict(s) were made against different docs or sources; "
                             f"pass --reset to drop every entry and record them again")
    entries = [e for e in entries if e["doc"] != doc]
    entries.append({"doc": doc, "verdict": verdict, "reason": reason,
                    "candidates_sha256": res["candidates_sha256"]})
    entries.sort(key=lambda e: e["doc"])
    body = {"version": version, "roots": res["roots"], "candidates_sha256": res["candidates_sha256"],
            "entries": entries}
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=parent, prefix=".docs-sweep-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(body, indent=2) + "\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    return target


# --- the check ---------------------------------------------------------------------------------- #
def _listed(items):
    items = [str(i) for i in items]
    shown = ", ".join(items[:_MAX_LISTED])
    return shown + (f" and {len(items) - _MAX_LISTED} more" if len(items) > _MAX_LISTED else "")


def check(tree, ref, version, project_dir):
    """(ok, detail) for the `docs-sweep` item at plugin `ref`. `ok` is a boolean (never the string FAIL)."""
    cut = _cut()
    clean = lambda v, n=120: cut._clean(v, n)  # noqa: E731
    if not cut._VERSION_RE.fullmatch(version or ""):
        return False, "the version is not X.Y.Z"
    prev = cut._previous_tag(tree, version)
    if prev is None:
        return False, "no previous tag, so the docs sweep cannot be checked"
    path = sweep_path(version)
    kind, text = cut._blob(tree, ref, path)
    if kind == "missing":
        # No candidate doc names anything the release changed: nothing needs a verdict, so no file is required.
        try:
            res = build(tree, ref, version, project_dir)
            if res["token_count"] > 0 and not res["candidates"]:
                read = ", ".join(f"{r['name']}@{r['commit'][:12]}" for r in res["roots"] if r.get("commit") and r["name"] != "plugin")
                return True, ("0 candidate docs; no sweep file is needed"
                              + (f" (companions read at {read}; fetch them first)" if read else ""))
        except SweepError:
            pass
    if kind != "ok":
        return False, f"{path} is {'not a regular file' if kind == 'notfile' else 'missing'} at {clean(ref, 12)}; " \
                      f"record a verdict for each candidate doc with foundry_docs_sweep.py verdict"
    try:
        doc = json.loads(text)
        roots, entries = doc["roots"], doc["entries"]
        recorded = {r["name"]: r["commit"] for r in roots}
        if not (isinstance(entries, list) and len(recorded) == len(roots) and doc.get("version") == version
                and all(isinstance(e, dict) for e in entries) and isinstance(doc.get("candidates_sha256"), str)
                and all(isinstance(k, str) and isinstance(c, str) for k, c in recorded.items())):
            raise ValueError("shape")
    except (ValueError, KeyError, TypeError):
        return False, f"{path} does not parse as a sweep file for v{version}"

    fails = []
    comps, problems = companions(project_dir)
    fails.extend(problems)
    if set(recorded) != {PLUGIN} | {c["name"] for c in comps}:
        fails.append("the repos named in the sweep file do not match release.docs_repos")
    commits = {}
    for c in comps:
        sha = recorded.get(c["name"])
        if not (isinstance(sha, str) and _SHA_RE.fullmatch(sha) and cut._commit_of(c["rdir"], sha)):
            fails.append(f"{c['name']}: the recorded commit is not a commit of that repo")
            continue
        rc, _out = cut._sgit(c["rdir"], "merge-base", "--is-ancestor", sha, f"refs/remotes/origin/{c['branch']}")
        if rc != 0:
            fails.append(f"{c['name']}: the recorded commit is not an ancestor of refs/remotes/origin/{c['branch']}")
            continue
        commits[c["name"]] = sha
    if fails or len(commits) != len(comps):
        return False, "; ".join(fails)

    try:
        res = build(tree, ref, version, project_dir, commits=commits)
    except SweepError as e:
        return False, clean(e, 300)
    if res["token_count"] == 0 and res["changed"]:
        fails.append("the token set is empty while the release diff is not")
    cand = {c["doc"] for c in res["candidates"]}
    seen, dupes = set(), set()
    since = None
    for e in entries:
        name = e.get("doc")
        if not isinstance(name, str):
            fails.append("an entry has no doc name")
            continue
        label = clean(name)
        if name in seen:
            dupes.add(label)
        seen.add(name)
        if name not in cand:
            fails.append(f"entry names a doc that is not a candidate: {label}")
            continue
        if e.get("candidates_sha256") != res["candidates_sha256"]:
            fails.append(f"stale verdict (docs or sources changed since it was recorded): {label}")
        if e.get("verdict") not in VERDICTS:
            fails.append(f"verdict is not one of {', '.join(VERDICTS)}: {label}")
            continue
        problem = reason_problem(e.get("reason"))
        if problem:
            fails.append(f"{problem}: {label}")
        if e["verdict"] == "updated":
            root, _sep, rel = name.partition(":")
            if root == PLUGIN:
                if rel not in res["changed"]:
                    fails.append(f"verdict updated, but the doc did not change since {prev}: {label}")
            else:
                comp = next((c for c in comps if c["name"] == root), None)
                if comp is None:
                    continue
                if since is None:
                    since = cut._commit_date(tree, prev)
                rc, out = cut._sgit(comp["rdir"], "log", "-n", "1", "--format=%H", *_RO,
                                    f"--since={since}", commits[root], "--", rel)
                if rc != 0:
                    raise cut.ObserveError("git log in a companion repo", "exited non-zero")
                if not out.strip():
                    fails.append(f"verdict updated, but the doc has no commit since {prev}: {label}")
    if dupes:
        fails.append(f"more than one entry for: {_listed(sorted(dupes))}")
    missing = sorted(cand - seen)
    if missing:
        fails.append(f"{len(missing)} candidate doc(s) have no verdict: {_listed(clean(m) for m in missing)}")
    if fails:
        return False, "; ".join(fails)
    return True, f"{len(cand)} candidate doc(s), each with a verdict the repository supports"


# --- CLI ---------------------------------------------------------------------------------------- #
def _parser():
    ap = argparse.ArgumentParser(description="List the docs a release may have made stale, and record a "
                                             "verdict for each (charter release-docs-sweep).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("candidates", "verdict"):
        p = sub.add_parser(name)
        p.add_argument("--tree", required=True, help="the agentic-foundry checkout")
        p.add_argument("--version", required=True, help="the release version, X.Y.Z")
        p.add_argument("--project-dir", required=True, help="the workspace holding .claude/foundry-project.json")
        if name == "verdict":
            p.add_argument("--doc", required=True, help="<root name>:<path>, as listed by `candidates`")
            p.add_argument("--verdict", required=True, choices=VERDICTS)
            p.add_argument("--reason", required=True, help="why, in at most 280 characters; write it yourself")
            p.add_argument("--reset", action="store_true", help="drop every recorded entry first")
    return ap


def main(argv=None):
    args = _parser().parse_args(argv)
    tree, project = os.path.abspath(args.tree), os.path.abspath(args.project_dir)
    try:
        if args.cmd == "candidates":
            print(json.dumps(_public(build(tree, "HEAD", args.version, project)), indent=2))
        else:
            target = record_verdict(tree, args.version, project, args.doc, args.verdict, args.reason, args.reset)
            print(f"recorded {args.verdict} for {args.doc} in {os.path.relpath(target, tree)}")
        return 0
    except SweepError as e:
        print(f"docs-sweep error: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 -- ObserveError and I/O errors: one line, non-zero
        print(f"docs-sweep error: {type(e).__name__}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
