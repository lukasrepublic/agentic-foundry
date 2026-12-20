#!/usr/bin/env python3
"""One-shot migration checks for feat-foundry-spec-skill-names (AC-SSN-4, AC-SSN-11, AC-SSN-12).

The permanent tests (`tests/test_spec_skill_names.py`) read only the working tree. The checks here
compare the build with an older commit, so they run ONCE on the build PR head and their full output is
pasted into the build PR body as the contract evidence:

    python3 scripts/verify-spec-skill-names-migration.py --pre-change <sha> --baseline <sha>

`--selftest` plants one fault per check in a temporary repository and shows that each check then prints
FAIL. This file is not collected by pytest and no CI workflow runs it. It retires when the 1.28.0
release PR merges into `main`, and may be deleted then (AC-SSN-14).

Checks (a check prints `PASS <name>` or `FAIL <name>: <reason>`):
  sentinel, file-list, bytes, descriptions, catalogue, eval-cases, test-count   (7 checks: AC-SSN-4)
  eval-tables (AC-SSN-11), eval-floor (AC-SSN-12)
`--skip-eval` prints `SKIP eval-tables` and `SKIP eval-floor` (the billed routing eval is not run yet).
Exit status 0 only when the seven checks pass and each eval check passed or was skipped by that flag.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

REVERSE = {"spec-new": "intake", "spec-extract": "extract-spec", "spec-grounding": "grounding-conformance"}
NEW_NAMES = tuple(REVERSE)
OLD_NAMES = tuple(REVERSE.values())
NEW_CASES = ["sn1", "sn2", "sn3", "snN", "se1", "se2", "se3", "seN", "sg1", "sg2", "sg3", "sgN"]
NEW_GROUPS = {"sn": "spec-new", "se": "spec-extract", "sg": "spec-grounding"}
PLAIN_ADDED = {
    "tests/test_spec_skill_names.py", "tests/spec_skill_names_prose_allowlist.txt",
    "cli/test/retired-verbs-spec-names.test.mjs", "scripts/verify-spec-skill-names-migration.py",
}
ADDED_GLOBS = ["cli/test/fixtures/spec-skill-names/*"] + [f"evals/routing/{c}/*" for c in NEW_CASES]
FREE_TEXT_GLOBS = ["CHANGELOG.md", "cli/retired-artifacts.json", "evals/*", "docs/TERMINOLOGY.md", "tests/*"]
REPORTER_FILES = {"scripts/foundry-doctor.py", "cli/src/retiredArtifacts.mjs"}
SPEC_NEW_SKILL = "skills/spec-new/SKILL.md"
PERMISSION_FLOOR_FILES = {"cli/permission-floor.json", "docs/permission-floor.json"}
NOT_INVOKED_ENTRY = re.compile(
    rb',\n    \{\n      "script": "verify-spec-skill-names-migration\.py",\n      "rationale": "[^"\n]*"\n    \}')
EXPECT_CASES = {"should": 51, "near": 17}
README = "evals/README.md"
GROUPS_ORDER = ["v", "iv", "iy", "sr", "di", "rf", "rc", "do", "he", "au", "dv", "dr", "ir", "it", "sn", "se", "sg"]


class RunState:
    """Where to read the pre-change tree, the baseline tree and the built tree (all via git)."""

    def __init__(self, repo, pre, baseline, head="HEAD", expect=None):
        self.repo, self.pre, self.baseline, self.head = repo, pre, baseline, head
        self.expect = expect or EXPECT_CASES
        self._cache = {}

    def git(self, *args, text=True, check=True):
        r = subprocess.run(["git", *args], cwd=self.repo, capture_output=True, check=False)
        if check and r.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)}: {r.stderr.decode('utf-8', 'replace').strip()}")
        return r.stdout.decode("utf-8", "replace") if text else r.stdout

    def has_commit(self, sha):
        return subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=self.repo,
                              capture_output=True, check=False).returncode == 0

    def files(self, rev):
        key = ("files", rev)
        if key not in self._cache:
            out = self.git("ls-tree", "-r", "-z", "--name-only", rev, text=False).decode("utf-8", "replace")
            self._cache[key] = sorted(p for p in out.split("\0") if p)
        return self._cache[key]

    def read(self, rev, path):
        return self.git("show", f"{rev}:{path}", text=False)


def reverse_bytes(b):
    for new, old in REVERSE.items():
        b = b.replace(new.encode(), old.encode())
    return b


def reverse_text(s):
    for new, old in REVERSE.items():
        s = s.replace(new, old)
    return s


def match_any(path, globs):
    return any(fnmatch.fnmatchcase(path, g) for g in globs)


def is_added(path):
    return path in PLAIN_ADDED or match_any(path, ADDED_GLOBS)


def is_free_text(path):
    if match_any(path, ["tests/fixtures/*"]):
        return False
    return match_any(path, FREE_TEXT_GLOBS)


# ----------------------------------------------------------------------------------------- checks

def check_sentinel(c):
    bad = []
    for p in c.files(c.pre):
        data = c.read(c.pre, p)
        for n in NEW_NAMES:
            if n.encode() in data:
                bad.append(f"{p} holds {n}")
    return (not bad, "; ".join(bad[:5]) or f"{len(c.files(c.pre))} pre-change files hold no new name")


def check_file_list(c):
    built = [p for p in c.files(c.head) if not is_added(p)]
    mapped = sorted(reverse_text(p) for p in built)
    pre = c.files(c.pre)
    if mapped == pre:
        return True, f"{len(pre)} files"
    extra = sorted(set(mapped) - set(pre))[:5]
    missing = sorted(set(pre) - set(mapped))[:5]
    return False, f"extra {extra}; missing {missing}"


def _description_line(data):
    m = re.search(rb"(?m)^description:.*$", data)
    return m.group(0) if m else b""


def check_bytes(c):
    pre_files = set(c.files(c.pre))
    bad, n = [], 0
    for p in c.files(c.head):
        if is_added(p) or is_free_text(p) or p in REPORTER_FILES:
            continue
        old_path = reverse_text(p)
        if old_path not in pre_files:
            continue  # reported by file-list
        built = c.read(c.head, p)
        if p in PERMISSION_FLOOR_FILES:
            # The repo's own closed-world test (tests/test_permission_floor_map.py) needs every
            # scripts/*.py tiered or listed in `not_invoked`. This script is listed there; that one
            # added entry is the only allowed difference besides the name substitution.
            built = NOT_INVOKED_ENTRY.sub(b"", built)
        built = reverse_bytes(built)
        pre = c.read(c.pre, old_path)
        if p == SPEC_NEW_SKILL:
            built = built.replace(_description_line(built), b"", 1)
            pre = pre.replace(_description_line(pre), b"", 1)
        n += 1
        if built != pre:
            bad.append(p)
    return (not bad, f"differs after the reverse map: {bad[:5]}" if bad else f"{n} files equal")


def check_descriptions(c):
    for new in ("spec-extract", "spec-grounding"):
        old = REVERSE[new]
        built = reverse_bytes(_description_line(c.read(c.head, f"skills/{new}/SKILL.md")))
        pre = _description_line(c.read(c.pre, f"skills/{old}/SKILL.md"))
        if not pre or built != pre:
            return False, f"{new}: description differs from the pre-change {old} description"
    return True, "spec-extract and spec-grounding"


def _catalogue_hashes(doc):
    def h(x):
        return hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()
    keys = ["reference_scan", "entries"] + sorted(k for k in doc if k.startswith("retired_"))
    return {k: h(doc.get(k)) for k in keys}


def check_catalogue(c):
    pre = json.loads(c.read(c.pre, "cli/retired-artifacts.json"))
    built = json.loads(c.read(c.head, "cli/retired-artifacts.json"))
    names = built["retired_verbs"]["names"]
    added = [v for v in names if "namespace" not in v and v.get("name") in OLD_NAMES and v.get("removed_in") == "1.28.0"]
    if sorted(v["name"] for v in added) != sorted(OLD_NAMES):
        return False, "the three new retired_verbs entries are not exactly present"
    built["retired_verbs"]["names"] = [v for v in names if v not in added]
    for a in built["retired_agents"]["names"]:
        if a.get("name") == "spec-author":
            pre_use = next((p["use"] for p in pre["retired_agents"]["names"] if p.get("name") == "spec-author"), None)
            a["use"] = pre_use
    if set(k for k in built if k.startswith("retired_")) != set(k for k in pre if k.startswith("retired_")):
        return False, "the retired_* keys differ"
    hp, hb = _catalogue_hashes(pre), _catalogue_hashes(built)
    bad = [k for k in hp if hp[k] != hb.get(k)]
    return (not bad, f"hash differs for {bad}" if bad else f"{len(hp)} keys hash equal")


def _case_kind_counts(c, rev):
    should = near = 0
    for p in c.files(rev):
        m = re.fullmatch(r"evals/routing/([^/]+)/prompt\.md", p)
        if not m:
            continue
        head = c.read(rev, p).decode("utf-8", "replace").split("\n---", 1)[0]
        tags = re.search(r"(?m)^tags:\s*\[(.*)\]", head)
        t = tags.group(1) if tags else ""
        should += "should-trigger" in t
        near += "near-miss" in t
    return should, near


def check_eval_cases(c):
    built_files = set(c.files(c.head))
    bad = []
    for p in c.files(c.pre):
        if not p.startswith("evals/routing/"):
            continue
        bp = next((b for b in built_files if reverse_text(b) == p and b.startswith("evals/routing/")), None)
        if bp is None:
            bad.append(f"{p}: missing")
        elif reverse_bytes(c.read(c.head, bp)) != c.read(c.pre, p):
            bad.append(f"{p}: differs")
    should, near = _case_kind_counts(c, c.head)
    if (should, near) != (c.expect["should"], c.expect["near"]):
        bad.append(f"suite holds {should} should-trigger and {near} near-miss cases")
    return (not bad, "; ".join(bad[:5]) or f"{should} should-trigger and {near} near-miss cases")


def _py_counts(root, files):
    if not files:
        return {}
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *files],
                       cwd=root, capture_output=True, text=True, check=False)
    counts = {}
    for ln in r.stdout.split("\n"):
        m = re.match(r"^([^\s:]+\.py)::", ln)
        if m:
            counts[m.group(1)] = counts.get(m.group(1), 0) + 1
    if not counts:
        raise RuntimeError("pytest collected no test (is pytest installed for this python?): "
                           + (r.stdout + r.stderr).strip()[-200:])
    return counts


def _mjs_count(data):
    return len(re.findall(rb"(?<![\w.])(?:test|it)\(", data))


def _is_test_file(p):
    return (fnmatch.fnmatchcase(p, "tests/*") and re.fullmatch(r"test_[^/]*\.py", p.rsplit("/", 1)[-1])
            and not p.startswith("tests/fixtures/")) or \
        (p.startswith("cli/test/") and p.endswith(".test.mjs"))


def check_test_count(c, repo_for_built=None):
    pre_tests = [p for p in c.files(c.pre) if _is_test_file(p)]
    tmp = tempfile.mkdtemp(prefix="ssn-pre-")
    try:
        # extract both trees so pytest imports each tree's own modules
        dirs = {}
        for label, rev in (("pre", c.pre), ("built", c.head)):
            d = os.path.join(tmp, label)
            os.makedirs(d)
            archive = c.git("archive", rev, text=False)
            subprocess.run(["tar", "-x", "-C", d], input=archive, check=True)
            dirs[label] = d
        py_pre = [p for p in pre_tests if p.endswith(".py")]
        built_map = {p: reverse_text(p) for p in c.files(c.head)}
        built_of = {}
        for b, o in built_map.items():
            built_of[o] = b
        cnt_pre = _py_counts(dirs["pre"], py_pre)
        py_built = [built_of[p] for p in py_pre if p in built_of]
        cnt_built = _py_counts(dirs["built"], py_built)
        bad = []
        for p in pre_tests:
            b = built_of.get(p)
            if b is None:
                bad.append(f"{p}: missing")
                continue
            if p.endswith(".py"):
                a_n, b_n = cnt_pre.get(p, 0), cnt_built.get(b, 0)
            else:
                a_n, b_n = _mjs_count(c.read(c.pre, p)), _mjs_count(c.read(c.head, b))
            if b_n < a_n:
                bad.append(f"{p}: {b_n} < {a_n}")
        return (not bad, "; ".join(bad[:5]) or f"{len(pre_tests)} test files, none holds fewer tests")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------------- eval tables

HEADING = re.compile(
    r"^### Spec skill names, (baseline|built) \(date (\d{4}-\d{2}-\d{2}); commit ([0-9a-f]{40}); root (/\S+); "
    r"CLI (\S+); model (\S+); run (\S+); runs 3\)\s*$")
ROW = re.compile(r"^\|\s*`(\w+)`\s*\|[^|]*\|\s*(\d+)/(\d+)\s*\|\s*(\d+)/(\d+)\s*\|\s*$")
TOTAL = re.compile(r"^\|\s*\*\*Total\*\*\s*\|[^|]*\|\s*\*\*(\d+)/(\d+)\*\*\s*\|\s*\*\*(\d+)/(\d+)\*\*\s*\|\s*$")


def _parse_tables(readme):
    tables, cur = {}, None
    for ln in readme.split("\n"):
        if ln.startswith("### "):
            m = HEADING.match(ln)
            cur = None
            if ln.startswith("### Spec skill names,"):
                if not m:
                    return None, f"a heading is not an eval table heading: {ln[:100]}"
                cur = {"side": m.group(1), "date": m.group(2), "commit": m.group(3), "root": m.group(4),
                       "cli": m.group(5), "model": m.group(6), "run": m.group(7), "rows": {}, "total": None}
                if cur["side"] in tables:
                    return None, f"two tables with the side {cur['side']}"
                tables[cur["side"]] = cur
            continue
        if cur is None:
            continue
        m = ROW.match(ln)
        if m:
            cur["rows"][m.group(1)] = tuple(int(x) for x in m.groups()[1:])
            continue
        m = TOTAL.match(ln)
        if m:
            cur["total"] = tuple(int(x) for x in m.groups())
    return tables, None


def _keeps_lines(pre, built):
    it = iter(built.split("\n"))
    return all(any(line == b for b in it) for line in pre.rstrip("\n").split("\n"))


def check_eval_tables(c):
    pre_readme = c.read(c.pre, README).decode("utf-8", "replace")
    built_readme = c.read(c.head, README).decode("utf-8", "replace")
    if not _keeps_lines(pre_readme, built_readme):
        return False, f"{README} does not keep its pre-change lines"
    tables, err = _parse_tables(built_readme)
    if err:
        return False, err
    if set(tables) != {"baseline", "built"}:
        return False, f"{README} holds the tables {sorted(tables)}; it needs one baseline and one built table"
    b, t = tables["baseline"], tables["built"]
    for k in ("date", "cli", "model"):
        if b[k] != t[k]:
            return False, f"the two tables differ in {k}"
    if b["commit"] == t["commit"] or b["root"] == t["root"]:
        return False, "the two tables must have different commits and roots"
    if subprocess.run(["git", "merge-base", "--is-ancestor", b["commit"], t["commit"]], cwd=c.repo,
                      capture_output=True, check=False).returncode != 0:
        return False, "the baseline commit is not an ancestor of the built commit"
    if b["commit"] != c.baseline:
        return False, "the baseline table commit is not the --baseline commit"
    diff = c.git("diff", "--name-only", c.pre, b["commit"]).split("\n")
    diff = sorted(p for p in diff if p)
    want = sorted([f"evals/routing/{case}/{rest}" for case in NEW_CASES for rest in ("prompt.md",)] +
                  [p for p in diff if re.fullmatch(r"evals/routing/(?:%s)/graders/[^/]+" % "|".join(NEW_CASES), p)] +
                  ["skills/intake/SKILL.md"])
    if diff != sorted(set(want)) or len([p for p in diff if p.startswith("evals/routing/")]) != 24:
        return False, f"the baseline diff is not the 24 eval files and skills/intake/SKILL.md: {diff[:6]}"
    built_desc = _description_line(c.read(c.head, SPEC_NEW_SKILL))
    base_desc = _description_line(c.read(b["commit"], "skills/intake/SKILL.md"))
    if reverse_bytes(built_desc) != base_desc or not base_desc:
        return False, "the baseline intake description is not the built spec-new description after the reverse map"
    for side, tb in tables.items():
        if sorted(tb["rows"]) != sorted(GROUPS_ORDER) or len(tb["rows"]) != 17:
            return False, f"the {side} table does not hold one row for each of the 17 groups"
        for g, (s_ok, s_n, n_ok, n_n) in tb["rows"].items():
            if (s_n, n_n) != (9, 3) or s_ok > 9 or n_ok > 3:
                return False, f"{side} table, group {g}: a row must read x/9 and y/3"
        s_tot = sum(r[0] for r in tb["rows"].values())
        n_tot = sum(r[2] for r in tb["rows"].values())
        if tb["total"] != (s_tot, 153, n_tot, 51):
            return False, f"the {side} table total is {tb['total']}, the rows sum to ({s_tot}, 153, {n_tot}, 51)"
    return True, f"baseline {b['run']} and built {t['run']}"


def check_eval_floor(c):
    tables, err = _parse_tables(c.read(c.head, README).decode("utf-8", "replace"))
    if err or not tables or set(tables) != {"baseline", "built"}:
        return False, err or "the two tables are missing (run eval-tables first)"
    b, t = tables["baseline"]["rows"], tables["built"]["rows"]
    tot = lambda rows, i: sum(r[i] for r in rows.values())  # noqa: E731
    fails = []
    if tot(t, 0) < tot(b, 0):
        fails.append("should-trigger total fell")
    if tot(t, 2) < tot(b, 2):
        fails.append("near-miss total fell")
    for g in list(NEW_GROUPS) + ["sr", "au"]:
        if t[g][0] < b[g][0]:
            fails.append(f"group {g} should-trigger fell")
    for g in NEW_GROUPS:
        for side, rows in (("baseline", b), ("built", t)):
            if rows[g][0] < 6:
                fails.append(f"group {g} {side} is below 6 of 9")
    for side, rows in (("baseline", b), ("built", t)):
        if tot(rows, 0) < 1:
            fails.append(f"{side} total is 0")
    return (not fails, "; ".join(fails) or "built is at least baseline; each new group is at least 6/9")


CHECKS = [("sentinel", check_sentinel), ("file-list", check_file_list), ("bytes", check_bytes),
          ("descriptions", check_descriptions), ("catalogue", check_catalogue),
          ("eval-cases", check_eval_cases), ("test-count", check_test_count)]
EVAL_CHECKS = [("eval-tables", check_eval_tables), ("eval-floor", check_eval_floor)]


def run_checks(c, skip_eval=False, out=print):
    core = 0
    for name, fn in CHECKS:
        try:
            ok, why = fn(c)
        except Exception as e:  # noqa: BLE001
            ok, why = False, f"{type(e).__name__}: {e}"
        out(f"{'PASS' if ok else 'FAIL'} {name}" + ("" if ok else f": {why}"))
        if ok and why:
            out(f"     ({why})")
        core += ok
    evals_ok = True
    for name, fn in EVAL_CHECKS:
        if skip_eval:
            out(f"SKIP {name}: the billed routing eval is not run yet (owed before the release PR)")
            continue
        try:
            ok, why = fn(c)
        except Exception as e:  # noqa: BLE001
            ok, why = False, f"{type(e).__name__}: {e}"
        out(f"{'PASS' if ok else 'FAIL'} {name}" + ("" if ok else f": {why}"))
        evals_ok &= ok
    if core == len(CHECKS):
        out(f"MIGRATION PASS {core}/{len(CHECKS)}")
    else:
        out(f"MIGRATION FAIL {core}/{len(CHECKS)}")
    return core == len(CHECKS) and evals_ok


# ---------------------------------------------------------------------------------------- selftest

_SKILL = "---\nname: {n}\ndescription: '{d}'\n---\n\n# /foundry:{n}\n"
_CASE = "---\nname: routing-{c}\ntags: [routing, {k}, foundry-{s}]\n---\n\nrequest {c}\n"


def _cat(use="/foundry:intake", verbs=True):
    names = [{"name": "index", "removed_in": "1.21.0", "use": "/foundry:help"}]
    if verbs:
        names += [{"name": o, "removed_in": "1.28.0", "use": f"/foundry:{n}"} for o, n in zip(OLD_NAMES, NEW_NAMES)]
    return {"reference_scan": {"files": ["a"]}, "entries": [{"path": "x"}],
            "retired_verbs": {"names": names},
            "retired_agents": {"names": [{"name": "spec-author", "removed_in": "1.27.0", "use": use}]}}


def _table(side, commit, root, rows, total=None, date="2026-12-20"):
    out = [f"### Spec skill names, {side} (date {date}; commit {commit}; root {root}; CLI 2.1.352; "
           f"model claude-opus-5-5; run run-{side}; runs 3)", "", "| Group | Skill | Should-trigger | Near-miss |", "|---|---|---|---|"]
    for g in GROUPS_ORDER:
        out.append(f"| `{g}` | `foundry:x` | {rows[g]}/9 | 3/3 |")
    s = sum(rows.values()) if total is None else total
    out.append(f"| **Total** | | **{s}/153** | **51/51** |")
    return "\n".join(out) + "\n"


def _build_selftest_repo(root):
    def w(rel, text):
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)

    def sh(*a):
        subprocess.run(["git", *a], cwd=root, check=True, capture_output=True)

    sh("init", "-q", "-b", "main")
    sh("config", "user.email", "t@example.invalid")
    sh("config", "user.name", "t")
    for o in OLD_NAMES:
        w(f"skills/{o}/SKILL.md", _SKILL.format(n=o, d=f"desc of {o}"))
    w("docs/a.md", "run /foundry:intake and /foundry:extract-spec\n")
    w("docs/TERMINOLOGY.md", "intake stays\n")
    w("cli/retired-artifacts.json", json.dumps(_cat(verbs=False), indent=1))
    w("cli/src/retiredArtifacts.mjs", "// reporter\n")
    w("scripts/foundry-doctor.py", "# reporter\n")
    w("tests/test_a.py", "def test_one():\n    pass\n\n\ndef test_two():\n    pass\n")
    w("cli/test/a.test.mjs", "test('a', () => {});\ntest('b', () => {});\n")
    w("evals/README.md", "# Plugin evals\n\n### Old table\n\n| x |\n")
    w("evals/routing/au1/prompt.md", _CASE.format(c="au1", k="should-trigger", s="spec-review"))
    w("evals/routing/auN/prompt.md", _CASE.format(c="auN", k="near-miss", s="intake"))
    w("evals/routing/auN/graders/does-not-fire-foundry-intake.md", "---\ntype: tool_used\ninput_match: foundry:intake\n---\n")
    sh("add", "-A")
    sh("commit", "-q", "-m", "pre")
    pre = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    # baseline: the 24 eval files and the intake description
    for cs in NEW_CASES:
        grp = NEW_GROUPS[cs[:2]]
        w(f"evals/routing/{cs}/prompt.md", _CASE.format(c=cs, k="near-miss" if cs.endswith("N") else "should-trigger", s=REVERSE[grp]))
        w(f"evals/routing/{cs}/graders/g.md", "---\ntype: tool_used\n---\n")
    w("skills/intake/SKILL.md", _SKILL.format(n="intake", d="desc of intake, charter or Epic"))
    sh("add", "-A")
    sh("commit", "-q", "-m", "baseline")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    # built: rename
    for new, old in REVERSE.items():
        sh("mv", f"skills/{old}", f"skills/{new}")
    for p in ("skills/spec-new/SKILL.md", "skills/spec-extract/SKILL.md", "skills/spec-grounding/SKILL.md"):
        s = open(os.path.join(root, p), encoding="utf-8").read()
        s = s.replace("name: intake", "name: spec-new").replace("name: extract-spec", "name: spec-extract") \
             .replace("name: grounding-conformance", "name: spec-grounding") \
             .replace("/foundry:intake", "/foundry:spec-new").replace("/foundry:extract-spec", "/foundry:spec-extract") \
             .replace("/foundry:grounding-conformance", "/foundry:spec-grounding").replace("desc of intake", "desc of spec-new")
        w(p, s)
    w("docs/a.md", "run /foundry:spec-new and /foundry:spec-extract\n")
    w("cli/retired-artifacts.json", json.dumps(_cat(use="/foundry:spec-new"), indent=1))
    w("evals/routing/auN/prompt.md", _CASE.format(c="auN", k="near-miss", s="spec-new"))
    sh("mv", "evals/routing/auN/graders/does-not-fire-foundry-intake.md", "evals/routing/auN/graders/does-not-fire-foundry-spec-new.md")
    w("evals/routing/auN/graders/does-not-fire-foundry-spec-new.md", "---\ntype: tool_used\ninput_match: foundry:spec-new\n---\n")
    for cs in NEW_CASES:
        grp = NEW_GROUPS[cs[:2]]
        w(f"evals/routing/{cs}/prompt.md", _CASE.format(c=cs, k="near-miss" if cs.endswith("N") else "should-trigger", s=grp))
    for p in ("tests/test_spec_skill_names.py", "tests/spec_skill_names_prose_allowlist.txt",
              "cli/test/retired-verbs-spec-names.test.mjs", "scripts/verify-spec-skill-names-migration.py",
              "cli/test/fixtures/spec-skill-names/expected.json"):
        w(p, "# added\n")
    sh("add", "-A")
    sh("commit", "-q", "-m", "built")
    built = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    return pre, base, built


def _selftest_state(root, pre, base, head="HEAD", expect=None):
    return RunState(root, pre, base, head, expect or {"should": 10, "near": 4})


def selftest():
    failures = []

    def expect_fail(label, fn, mutate):
        tmp = tempfile.mkdtemp(prefix="ssn-self-")
        try:
            pre, base, built = _build_selftest_repo(tmp)
            mutate(tmp)
            subprocess.run(["git", "add", "-A"], cwd=tmp, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-q", "-m", "fault", "--allow-empty"], cwd=tmp, check=True, capture_output=True)
            ok, why = fn(_selftest_state(tmp, pre, base))
            print(f"{'ok  ' if not ok else 'MISS'} fault for {label}: check printed {'FAIL' if not ok else 'PASS'}"
                  + (f" ({why[:70]})" if not ok else ""))
            if ok:
                failures.append(label)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def edit(rel, fn):
        def m(root):
            p = os.path.join(root, rel)
            with open(p, encoding="utf-8") as fh:
                s = fh.read()
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(fn(s))
        return m

    # the clean synthetic build must pass every core check
    tmp = tempfile.mkdtemp(prefix="ssn-self-")
    try:
        pre, base, built = _build_selftest_repo(tmp)
        c = _selftest_state(tmp, pre, base)
        for name, fn in CHECKS:
            ok, why = fn(c)
            print(f"{'ok  ' if ok else 'MISS'} clean build: {name}" + ("" if ok else f" FAIL ({why})"))
            if not ok:
                failures.append(f"clean:{name}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # one planted fault per check
    def sentinel_fault(root):
        with open(os.path.join(root, "docs/TERMINOLOGY.md"), "w", encoding="utf-8") as fh:
            fh.write("the new name spec-new in a pre-change file\n")
    tmp = tempfile.mkdtemp(prefix="ssn-self-")
    try:
        pre, base, built = _build_selftest_repo(tmp)
        c = _selftest_state(tmp, pre, base)
        c.pre = base  # the "pre-change" tree is made to hold a new name
        sentinel_fault(tmp)
        subprocess.run(["git", "add", "-A"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=tmp, check=True, capture_output=True)
        c.pre = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp, capture_output=True, text=True, check=True).stdout.strip()
        ok, _why = check_sentinel(c)
        print(f"{'ok  ' if not ok else 'MISS'} fault for sentinel: check printed {'FAIL' if not ok else 'PASS'}")
        if ok:
            failures.append("sentinel")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    expect_fail("file-list", check_file_list, lambda r: open(os.path.join(r, "stray.txt"), "w").write("x"))
    expect_fail("bytes", check_bytes, edit("skills/spec-extract/SKILL.md", lambda s: s + "extra line\n"))
    expect_fail("descriptions", check_descriptions,
                edit("skills/spec-grounding/SKILL.md", lambda s: s.replace("desc of", "other desc of")))
    expect_fail("catalogue", check_catalogue,
                edit("cli/retired-artifacts.json", lambda s: s.replace('"x"', '"y"')))
    expect_fail("eval-cases", check_eval_cases,
                edit("evals/routing/au1/prompt.md", lambda s: s.replace("request au1", "request changed")))
    expect_fail("test-count", check_test_count,
                edit("tests/test_a.py", lambda s: s.replace("def test_two():\n    pass\n", "")))

    # eval tables and floor, on a synthetic README that cites the synthetic commits
    good = {g: 5 for g in GROUPS_ORDER}
    good.update({"sn": 7, "se": 7, "sg": 7})

    def with_tables(b_rows, t_rows, t_total=None):
        tmp = tempfile.mkdtemp(prefix="ssn-self-")
        pre, base, built = _build_selftest_repo(tmp)
        with open(os.path.join(tmp, README), "w", encoding="utf-8") as fh:
            fh.write("# Plugin evals\n\n### Old table\n\n| x |\n\n" + _table("baseline", base, "/root/base", b_rows)
                     + "\n" + _table("built", built, "/root/built", t_rows, t_total))
        subprocess.run(["git", "add", "-A"], cwd=tmp, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", "tables"], cwd=tmp, check=True, capture_output=True)
        return tmp, _selftest_state(tmp, pre, base)

    def expect(label, fn, b_rows, t_rows, want_ok, t_total=None):
        tmp, c = with_tables(b_rows, t_rows, t_total)
        try:
            ok, why = fn(c)
            good_run = ok == want_ok
            kind = "control" if want_ok else "fault"
            print(f"{'ok  ' if good_run else 'MISS'} {kind} for {label}: check printed {'PASS' if ok else 'FAIL'}"
                  + ("" if ok else f" ({why[:70]})"))
            if not good_run:
                failures.append(f"{kind}:{label}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    expect("eval-tables (good tables)", check_eval_tables, good, good, True)
    expect("eval-tables (total does not sum)", check_eval_tables, good, good, False, t_total=999)
    expect("eval-floor (good tables)", check_eval_floor, good, good, True)
    expect("eval-floor (built below baseline)", check_eval_floor, good, {**good, "sn": 6}, False)
    expect("eval-floor (new group below 6 of 9)", check_eval_floor, {**good, "se": 5}, {**good, "se": 5}, False)
    if failures:
        print(f"SELFTEST FAIL: {failures}")
        return False
    print("SELFTEST PASS: every planted fault printed FAIL")
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pre-change", help="full SHA of the release/1.28.0 commit the build branches from")
    ap.add_argument("--baseline", help="full SHA of the baseline commit (old names, new spec-new description)")
    ap.add_argument("--head", default="HEAD", help="the build PR head (default HEAD)")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--skip-eval", action="store_true", help="do not check the eval tables and floor (eval not run yet)")
    a = ap.parse_args()
    if a.selftest:
        return 0 if selftest() else 1
    if not (a.pre_change and a.baseline):
        ap.error("--pre-change and --baseline are required")
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    c = RunState(repo, a.pre_change, a.baseline, a.head)
    for label, sha in (("pre-change", a.pre_change), ("baseline", a.baseline), ("head", a.head)):
        if not c.has_commit(sha):
            print(f"FAIL {label}: commit {sha} not found")
            return 1
    return 0 if run_checks(c, skip_eval=a.skip_eval) else 1


if __name__ == "__main__":
    sys.exit(main())
