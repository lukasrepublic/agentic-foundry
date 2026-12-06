#!/usr/bin/env python3
"""foundry-migrations -- the read-only selector for the migration playbooks.

A playbook is a Markdown file `context/migrations/<id>.md` with a YAML front matter
(`id`, `title`, `applies_below`, `markers`, `exclude`). `/foundry:post-upgrade` runs the selector
and follows each selected playbook. This script only reads: it never writes, never follows a
symlinked file, and never runs a command other than `git rev-parse` and `git ls-files`.

  foundry-migrations.py list [--project-dir <dir>] [--report <path>] [--force] [--json]

Output: one line `<id><TAB><reason>` per applicable playbook, sorted by (applies_below, id).
A playbook applies when its id is not in `migrations_applied` of `<dir>/.claude/foundry-project.json`
(unless --force) and either
  (a) the upgrade report's from_plugin_version < applies_below <= to_plugin_version
      (reason `version <from> -> <to>`), or
  (b) a marker matches a git-tracked file of `<dir>` that no `exclude` entry covers, or a file in the
      project's memory directory (reason `markers: <n> file(s)`).
Markers are Python `re` patterns, matched case-insensitively, with `^`/`$` at line borders.
Exit 0 on success. Exit 2, with the reason on stderr, for a git failure or timeout, a `<dir>` that is
not a git work tree, or an invalid playbook front matter.
"""
import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

PLAYBOOK_DIR = os.path.join(os.path.dirname(HERE), "context", "migrations")
MAX_BYTES = 2 * 1024 * 1024
GIT_TIMEOUT = 30
MAX_FILES_LISTED = 20
FRONT_KEYS = {"id", "title", "applies_below", "markers", "exclude"}
BACKUP_DIRNAME = ".migration-backup"
VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z][0-9A-Za-z.-]*))?$")


class SelectorError(Exception):
    """A condition that exits 2."""


def parse_version(value):
    """Return a sortable key for X.Y.Z[-pre], or None when value is not such a string."""
    if not isinstance(value, str):
        return None
    m = VERSION_RE.match(value.strip())
    if not m:
        return None
    core = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    pre = m.group(4)
    if pre is None:
        return core, (1,)  # a release sorts after any of its pre-releases
    parts = []
    for ident in pre.split("."):
        parts.append((0, int(ident), "") if ident.isdigit() else (1, 0, ident))
    return core, (0, tuple(parts))


def _fail(msg):
    raise SelectorError(msg)


def load_playbooks(directory=PLAYBOOK_DIR):
    import foundry_yaml_load
    import yaml

    if not os.path.isdir(directory):
        return []
    books = []
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".md"):
            continue
        path = os.path.join(directory, name)
        stem = name[:-3]
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError) as exc:
            _fail(f"playbook {name}: unreadable ({exc})")
        m = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
        if not m:
            _fail(f"playbook {name}: no YAML front matter")
        try:
            fm = foundry_yaml_load.safe_load(m.group(1))
        except yaml.YAMLError as exc:
            _fail(f"playbook {name}: front matter is not valid YAML ({exc.__class__.__name__})")
        if not isinstance(fm, dict) or set(fm) != FRONT_KEYS:
            _fail(f"playbook {name}: front matter keys must be exactly {sorted(FRONT_KEYS)}")
        if fm["id"] != stem:
            _fail(f"playbook {name}: id {fm['id']!r} must equal the file stem {stem!r}")
        if not isinstance(fm["title"], str) or not fm["title"].strip():
            _fail(f"playbook {name}: title must be a non-empty string")
        below = parse_version(fm["applies_below"])
        if below is None:
            _fail(f"playbook {name}: applies_below must be X.Y.Z")
        marks = fm["markers"]
        if not isinstance(marks, list) or not marks or not all(isinstance(p, str) and p for p in marks):
            _fail(f"playbook {name}: markers must be a non-empty list of patterns")
        compiled = []
        for p in marks:
            try:
                compiled.append(re.compile(p, re.IGNORECASE | re.MULTILINE))
            except re.error as exc:
                _fail(f"playbook {name}: marker {p!r} does not compile ({exc})")
        excl = fm["exclude"]
        if not isinstance(excl, list) or not all(isinstance(e, str) and e for e in excl):
            _fail(f"playbook {name}: exclude must be a list of path prefixes or file paths")
        books.append({"id": fm["id"], "title": fm["title"], "applies_below": fm["applies_below"],
                      "below_key": below, "markers": compiled, "exclude": excl})
    books.sort(key=lambda b: (b["below_key"], b["id"]))
    return books


def memory_dir_for(project_dir):
    cfg = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    real = os.path.realpath(project_dir)
    slugs = [re.sub(r"[^A-Za-z0-9]", "-", real), real.replace("/", "-")]
    for slug in slugs:
        cand = os.path.join(cfg, "projects", slug, "memory")
        if os.path.isdir(cand):
            return cand
    return None


def _git(project_dir, args):
    try:
        res = subprocess.run(["git", "-C", project_dir] + args, capture_output=True,
                             timeout=GIT_TIMEOUT, check=False,
                             env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    except subprocess.TimeoutExpired:
        _fail(f"git {args[0]} timed out after {GIT_TIMEOUT} seconds")
    except OSError as exc:
        _fail(f"git could not run ({exc.__class__.__name__})")
    return res


def tracked_files(project_dir):
    res = _git(project_dir, ["rev-parse", "--is-inside-work-tree"])
    if res.returncode != 0 or res.stdout.strip() != b"true":
        _fail(f"{project_dir} is not a git work tree")
    res = _git(project_dir, ["-c", "core.quotepath=off", "ls-files", "-z"])
    if res.returncode != 0:
        _fail("git ls-files failed")
    out = []
    for raw in res.stdout.split(b"\0"):
        if raw:
            out.append(raw.decode("utf-8", "surrogateescape"))
    return out


def excluded(rel, excl):
    for e in excl:
        if e.endswith("/"):
            if rel.startswith(e):
                return True
        elif rel == e:
            return True
    return False


def read_text(path):
    """Return (text, status): status is ok | skip | gone."""
    try:
        st = os.lstat(path)
    except OSError:
        return None, "gone"
    import stat as _stat
    if _stat.S_ISLNK(st.st_mode):
        return None, "skip"
    if not _stat.S_ISREG(st.st_mode):
        return None, "gone"
    if st.st_size > MAX_BYTES:
        return None, "skip"
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return None, "skip"
        return raw.decode("utf-8"), "ok"
    except (OSError, UnicodeDecodeError):
        return None, "skip"


def memory_files(mem):
    out = []
    for root, dirs, files in os.walk(mem, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d != BACKUP_DIRNAME)
        for f in sorted(files):
            out.append(os.path.join(root, f))
    return out


def load_applied(project_dir):
    path = os.path.join(project_dir, ".claude", "foundry-project.json")
    text, status = read_text(path)
    if status != "ok":
        return set()
    try:
        doc = json.loads(text)
    except ValueError:
        return set()
    applied = doc.get("migrations_applied") if isinstance(doc, dict) else None
    return {a for a in applied if isinstance(a, str)} if isinstance(applied, list) else set()


def load_versions(report_path):
    """Return (from, to) strings or (None, None); a symlinked or missing report is no report."""
    text, status = read_text(report_path)
    if status != "ok":
        return None, None
    try:
        doc = json.loads(text)
    except ValueError:
        return None, None
    if not isinstance(doc, dict):
        return None, None
    return doc.get("from_plugin_version"), doc.get("to_plugin_version")


def select(project_dir, report_path, force=False, books=None, warn=None):
    """Return {memory_dir, skipped, playbooks:[{id, reason, files}]}."""
    warn = warn or (lambda m: print(m, file=sys.stderr))
    books = load_playbooks() if books is None else books
    tracked = tracked_files(project_dir)  # exit 2 on a non-git directory, even with no playbook
    mem = memory_dir_for(project_dir)
    applied = set() if force else load_applied(project_dir)
    pending = [b for b in books if b["id"] not in applied]
    frm, to = load_versions(report_path)
    fk, tk = parse_version(frm), parse_version(to)
    versions_ok = fk is not None and tk is not None
    if pending and not versions_ok:
        warn("warning: the upgrade report has no usable from/to plugin version; "
             "the version trigger is off")
    results = {}
    need_scan = []
    for b in pending:
        if versions_ok and fk < b["below_key"] <= tk:
            results[b["id"]] = {"id": b["id"], "reason": f"version {frm} -> {to}", "files": []}
        else:
            need_scan.append(b)
    skipped = 0
    hits = {b["id"]: [] for b in need_scan}
    if need_scan:
        targets = [(rel, os.path.join(project_dir, rel)) for rel in tracked]
        if mem:
            targets += [(p, p) for p in memory_files(mem)]
        mem_set = {p for _, p in targets[len(tracked):]}
        for rel, path in targets:
            is_mem = path in mem_set and rel == path
            active = [b for b in need_scan if is_mem or not excluded(rel, b["exclude"])]
            if not active:
                continue
            text, status = read_text(path)
            if status == "skip":
                skipped += 1
                continue
            if status != "ok":
                continue
            for b in active:
                if any(p.search(text) for p in b["markers"]):
                    hits[b["id"]].append(rel)
        for b in need_scan:
            files = hits[b["id"]]
            if files:
                results[b["id"]] = {"id": b["id"], "reason": f"markers: {len(files)} file(s)",
                                    "files": files[:MAX_FILES_LISTED]}
    if skipped:
        warn(f"skipped: {skipped}")
    ordered = [results[b["id"]] for b in books if b["id"] in results]
    return {"memory_dir": mem, "skipped": skipped, "playbooks": ordered}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Select the migration playbooks that apply (read-only).")
    sub = ap.add_subparsers(dest="verb", required=True)
    sp = sub.add_parser("list", help="print the applicable playbooks")
    sp.add_argument("--project-dir", default=os.getcwd())
    sp.add_argument("--report", default=None)
    sp.add_argument("--force", action="store_true", help="ignore migrations_applied")
    sp.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    project_dir = args.project_dir
    report = args.report or os.path.join(project_dir, ".foundry", "upgrade-report.json")
    try:
        out = select(project_dir, report, force=args.force)
    except SelectorError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 -- any unexpected failure is a refusal, never a clean "no playbook"
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        for p in out["playbooks"]:
            print(f"{p['id']}\t{p['reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
