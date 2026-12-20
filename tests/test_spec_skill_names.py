"""feat-foundry-spec-skill-names (AC-SSN-1..3, 5..10, 13, 14): the spec skills share the `spec-` prefix.

The renamed skills are `intake` -> `spec-new`, `extract-spec` -> `spec-extract` and `grounding-conformance`
-> `spec-grounding`. One test class per acceptance criterion. These are the permanent tests: they read only
the working tree, never an older commit. The one-shot checks that compare with an older commit are in
`scripts/verify-spec-skill-names-migration.py`. AC-SSN-9 is tested in
`cli/test/retired-verbs-spec-names.test.mjs`; both reporter tests read the fixture
`cli/test/fixtures/spec-skill-names/`.
"""
from __future__ import annotations

import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SKILLS = os.path.join(REPO, "skills")
CATALOGUE = os.path.join(REPO, "cli", "retired-artifacts.json")
FIXTURE = os.path.join(REPO, "cli", "test", "fixtures", "spec-skill-names")
ALLOWLIST = os.path.join(HERE, "spec_skill_names_prose_allowlist.txt")
MIGRATION_SCRIPT = os.path.join(REPO, "scripts", "verify-spec-skill-names-migration.py")

RENAME = {"intake": "spec-new", "extract-spec": "spec-extract", "grounding-conformance": "spec-grounding"}
OLD = "(intake|extract-spec|grounding-conformance)"
OLD_NAME_PATTERNS = [
    re.compile(r"(?<![\w-])foundry:" + OLD + r"(?![\w-])"),
    re.compile(r"skills/" + OLD + r"(?![\w-])"),
    re.compile(r"(?<![\w./-])/" + OLD + r"(?![\w-])"),
    re.compile(r"[`\"']" + OLD + r"[`\"']"),
    re.compile(r"(?m)^\s*name:\s*[\"']?" + OLD + r"[\"']?\s*$"),
]
BARE_TOKEN = re.compile(r"(?<![\w-])(extract-spec|grounding-conformance)(?![\w-])")
SCRIPT_TOKENS = ("foundry_grounding_conformance", "foundry-grounding-conformance")
BARE_TOKEN_EXEMPT = {"CHANGELOG.md", "cli/retired-artifacts.json", "docs/TERMINOLOGY.md"}
EXEMPT_GLOBS = [
    "CHANGELOG.md", "specs/**", "tests/fixtures/**", "cli/test/fixtures/**", "cli/retired-artifacts.json",
    "context/migrations/**", "evals/README.md",
    "tests/test_spec_skill_names.py", "tests/spec_skill_names_prose_allowlist.txt",
    "cli/test/retired-verbs-spec-names.test.mjs", "scripts/verify-spec-skill-names-migration.py",
]


def _read(rel):
    with open(os.path.join(REPO, rel), encoding="utf-8") as fh:
        return fh.read()


def _frontmatter(rel):
    import yaml
    m = re.match(r"^---\n(.*?)\n---\n", _read(rel), re.S)
    assert m, f"{rel}: no frontmatter"
    return yaml.safe_load(m.group(1))


def _tracked():
    r = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=False)
    if r.returncode != 0:
        pytest.skip("not a git checkout")
    return [p for p in r.stdout.decode("utf-8", "replace").split("\0") if p]


def _exempt(rel):
    return any(fnmatch.fnmatchcase(rel, g) for g in EXEMPT_GLOBS)


def _decode(path):
    with open(path, "rb") as fh:
        return fh.read().decode("utf-8", errors="replace")


def _load_allowlist():
    entries = set()
    with open(ALLOWLIST, encoding="utf-8") as fh:
        for raw in fh.read().split("\n"):
            if not raw or raw.startswith("#"):
                continue
            path, _, line = raw.partition("\t")
            entries.add((path, line))
    return entries


def _old_name_hits(rel, text, allow):
    """Lines of `text` that hold an old-name pattern match and are not on the prose allow-list. The
    allow-list excuses a line only when the matches are `intake` alone."""
    hits = []
    for line in text.split("\n"):
        found = [m for rx in OLD_NAME_PATTERNS for m in rx.finditer(line)]
        if not found:
            continue
        if (rel, line) in allow and all(m.group(1) == "intake" for m in found):
            continue
        hits.append(line)
    # the YAML name pattern is multi-line anchored; run it on the whole text as well
    for m in OLD_NAME_PATTERNS[4].finditer(text):
        if m.group(0).strip() not in [h.strip() for h in hits] and not (
                (rel, m.group(0).strip("\n")) in allow and m.group(1) == "intake"):
            hits.append(m.group(0))
    return hits


def _search_read_count():
    """Run the old-name search over every tracked file outside the exempt set; return how many files it read."""
    allow, read = _load_allowlist(), 0
    for rel in _tracked():
        if _exempt(rel):
            continue
        text = _decode(os.path.join(REPO, rel))
        read += 1
        _old_name_hits(rel, text, allow)
        _bare_token_hits(rel, text)
    return read


def _bare_token_hits(rel, text):
    if rel in BARE_TOKEN_EXEMPT:
        return []
    for tok in SCRIPT_TOKENS:
        text = text.replace(tok, "")
    return [m.group(0) for m in BARE_TOKEN.finditer(text)]


# ------------------------------------------------------------------------------------------ AC-SSN-1

class TestSkillSet:
    def test_the_four_spec_skills_exist(self):
        for name in ("spec-new", "spec-extract", "spec-grounding", "spec-review"):
            assert os.path.isfile(os.path.join(SKILLS, name, "SKILL.md")), name

    def test_no_directory_is_named_after_an_old_name(self):
        for old in RENAME:
            assert not os.path.exists(os.path.join(SKILLS, old)), old


# ------------------------------------------------------------------------------------------ AC-SSN-2

class TestFrontmatterNames:
    @pytest.mark.parametrize("new", sorted(RENAME.values()))
    def test_name_equals_directory(self, new):
        assert _frontmatter(f"skills/{new}/SKILL.md")["name"] == new


# ------------------------------------------------------------------------------------------ AC-SSN-3

class TestSpecNewDescription:
    def _description(self):
        return _frontmatter("skills/spec-new/SKILL.md")["description"]

    def test_holds_spec_charter_and_epic(self):
        d = self._description()
        for word in ("spec", "charter", "Epic"):
            assert word in d, word

    def test_holds_the_trigger_phrases(self):
        d = self._description()
        for phrase in ("add to the backlog", "new Story", "new Epic"):
            assert phrase in d, phrase

    def test_is_at_most_1024_characters(self):
        assert len(self._description()) <= 1024


# ------------------------------------------------------------------------------------------ AC-SSN-5

class TestNoOldNames:
    def test_no_old_name_outside_the_exempt_set(self):
        allow = _load_allowlist()
        bad = []
        for rel in _tracked():
            if _exempt(rel):
                continue
            for line in _old_name_hits(rel, _decode(os.path.join(REPO, rel)), allow):
                bad.append(f"{rel}: {line.strip()[:120]}")
        assert not bad, "old skill names remain:\n" + "\n".join(bad)

    def test_no_bare_token_outside_the_exempt_set(self):
        bad = []
        for rel in _tracked():
            if _exempt(rel):
                continue
            for hit in _bare_token_hits(rel, _decode(os.path.join(REPO, rel))):
                bad.append(f"{rel}: {hit}")
        assert not bad, "bare old skill names remain:\n" + "\n".join(bad)

    def test_every_allowlist_line_still_occurs_and_names_only_intake(self):
        for rel, line in sorted(_load_allowlist()):
            assert line, f"empty allow-list line for {rel}"
            assert not _exempt(rel), f"{rel} is exempt: no allow-list entry needed"
            assert line in _decode(os.path.join(REPO, rel)).split("\n"), f"stale allow-list entry: {rel}: {line}"
            for rx in OLD_NAME_PATTERNS:
                for m in rx.finditer(line):
                    assert m.group(1) == "intake", f"the allow-list excuses only `intake`: {rel}: {line}"

    def test_each_pattern_finds_a_planted_match(self, tmp_path):
        planted = {
            "foundry-command": "run /foundry:intake now",
            "skills-path": "see skills/extract-spec/SKILL.md",
            "slash-command": "type /grounding-conformance here",
            "quoted-name": "the `intake` skill",
            "yaml-name": "name: intake",
        }
        for i, (label, text) in enumerate(planted.items()):
            path = tmp_path / f"{label}.txt"
            path.write_text(text + "\n", encoding="utf-8")
            assert OLD_NAME_PATTERNS[i].search(_decode(str(path))), label
            assert _old_name_hits(label, _decode(str(path)), set()), label
        bare = tmp_path / "bare.txt"
        bare.write_text("use extract-spec and grounding-conformance\n", encoding="utf-8")
        assert len(_bare_token_hits("bare.txt", _decode(str(bare)))) == 2
        assert not _bare_token_hits("s.txt", "scripts/foundry_grounding_conformance.py foundry-grounding-conformance")

    def test_the_search_reads_every_tracked_file_outside_the_exempt_set(self):
        # The count the search read comes from the search itself; the expected count comes from a
        # separate `git ls-files` call that is split and filtered on its own.
        read = _search_read_count()
        listed = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True).stdout
        paths = [p.decode("utf-8", "replace") for p in listed.split(b"\0") if p]
        independent = sum(1 for p in paths if not _exempt(p))
        assert independent > 100
        assert read == independent


# ------------------------------------------------------------------------------------------ AC-SSN-6

class TestHelpIndex:
    @pytest.fixture(scope="class")
    @classmethod
    def index(cls):
        r = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "foundry-index.py")],
                           cwd=REPO, capture_output=True, text=True, check=False)
        assert r.returncode == 0, r.stderr
        return r.stdout

    @staticmethod
    def _section(out, heading):
        lines, on = [], False
        for ln in out.split("\n"):
            if ln.startswith("### "):
                on = ln.strip() == f"### {heading}"
                continue
            if on:
                lines.append(ln)
        return "\n".join(lines)

    def test_commands_sit_under_specify_and_verify(self, index):
        specify, verify = self._section(index, "specify"), self._section(index, "verify")
        assert "/foundry:spec-new" in specify and "/foundry:spec-extract" in specify
        assert "/foundry:spec-grounding" in verify

    def test_output_holds_no_old_name(self, index):
        assert not [m.group(0) for rx in OLD_NAME_PATTERNS for m in rx.finditer(index)]


# ------------------------------------------------------------------------------------------ AC-SSN-7

class TestRetiredCatalogue:
    @pytest.fixture(scope="class")
    @classmethod
    def doc(cls):
        with open(CATALOGUE, encoding="utf-8") as fh:
            return json.load(fh)

    def test_three_retired_verb_rows(self, doc):
        by_name = {v["name"]: v for v in doc["retired_verbs"]["names"] if "namespace" not in v}
        for old, new in RENAME.items():
            row = by_name[old]
            assert row["removed_in"] == "1.28.0" and row["use"] == f"/foundry:{new}", old

    def test_spec_author_points_to_spec_new(self, doc):
        row = next(a for a in doc["retired_agents"]["names"] if a["name"] == "spec-author")
        assert row["use"] == "`/foundry:spec-new` (writes the spec in your session)"

    def test_no_use_value_matches_an_old_name_pattern(self, doc):
        uses = [v["use"] for v in doc["retired_verbs"]["names"]] + [a["use"] for a in doc["retired_agents"]["names"]]
        for use in uses:
            for rx in OLD_NAME_PATTERNS:
                assert not rx.search(use), use


# ------------------------------------------------------------------------------------------ AC-SSN-8

def _fixture_expected():
    with open(os.path.join(FIXTURE, "expected.json"), encoding="utf-8") as fh:
        return json.load(fh)


def _seed_green(proj):
    """What a workspace needs to read DOCTOR-GREEN in this repo: the operator registry and the project file."""
    claude = os.path.join(proj, ".claude")
    os.makedirs(claude, exist_ok=True)
    with open(os.path.join(claude, "foundry-operators.json"), "w", encoding="utf-8") as fh:
        json.dump({"operators": {"op_example": {"name": "", "github": "", "added_at": ""}}}, fh)
    with open(os.path.join(claude, "foundry-project.json"), "w", encoding="utf-8") as fh:
        fh.write("{}")


def _run_doctor(proj, tmp_path):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR")}
    env.update({"HOME": str(home), "CLAUDE_PROJECT_DIR": str(proj)})
    r = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "foundry-doctor.py")], cwd=str(proj),
                       env=env, capture_output=True, text=True, check=False)
    return r.returncode, r.stdout + r.stderr


_ROW = re.compile(r"^  \[adv \] retired-verb: (/\S+) — removed in v(\S+); use (\S+) — named by (.*)$")


def _verb_rows(out):
    rows = {}
    for ln in out.split("\n"):
        if "] retired-verb:" not in ln:
            continue
        m = _ROW.match(ln)
        assert m, f"row is not in the doctor row format: {ln!r}"
        tail = re.match(r"^(.*?)(?: \+(\d+) more)?$", m.group(4))
        rows[m.group(1)] = {"removed_in": m.group(2), "use": m.group(3),
                            "files": tail.group(1).split(", "), "more": int(tail.group(2) or 0)}
    return rows


def _tree_digest(root):
    out = {}
    for base, _dirs, files in os.walk(root):
        for f in files:
            p = os.path.join(base, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = hashlib.sha256(fh.read()).hexdigest()
    return out


class TestDoctorReport:
    @pytest.fixture(scope="class")
    @classmethod
    def runs(cls, tmp_path_factory):
        tmp = tmp_path_factory.mktemp("doctor")
        src = os.path.join(FIXTURE, "workspace")
        before = _tree_digest(src)
        # control first: the same workspace with the old commands replaced by the new ones
        control = tmp / "control"
        shutil.copytree(src, control)
        for base, _d, files in os.walk(control):
            for f in files:
                p = os.path.join(base, f)
                with open(p, encoding="utf-8") as fh:
                    text = fh.read()
                for old, new in RENAME.items():
                    text = text.replace(f"/foundry:{old}", f"/foundry:{new}")
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(text)
        _seed_green(control)
        out = {"control": _run_doctor(control, tmp)}
        # the fixture copy: the fixture itself is never written, and a copy is checked against it
        fixture = tmp / "fixture"
        shutil.copytree(src, fixture)
        _seed_green(fixture)
        out["fixture"] = _run_doctor(fixture, tmp)
        out["fixture_after"] = {k: v for k, v in _tree_digest(str(fixture)).items() if k in before}
        out["before"] = before
        out["source_after"] = _tree_digest(src)
        return out

    def test_control_workspace_is_green(self, runs):
        code, out = runs["control"]
        assert "DOCTOR-GREEN" in out.split("\n") and code == 0, out
        assert not _verb_rows(out)

    def test_one_row_per_old_command_with_every_expected_file(self, runs):
        exp = _fixture_expected()
        rows = _verb_rows(runs["fixture"][1])
        assert sorted(rows) == sorted(exp["new_commands"])
        for old, new in exp["new_commands"].items():
            assert rows[old]["use"] == new and rows[old]["removed_in"] == "1.28.0"
            want = sorted(f for f, c in exp["pairs"] if c == old)
            assert sorted(rows[old]["files"]) == want and rows[old]["more"] == 0, old

    def test_no_row_for_spec_review_new_names_or_settings_residual(self, runs):
        rows = _verb_rows(runs["fixture"][1])
        for c in _fixture_expected()["no_row"]:
            assert c not in rows, c
        assert all(not f.endswith("settings.json") and not f.startswith("notes/")
                   for r in rows.values() for f in r["files"])

    def test_fixture_files_are_byte_identical_and_verdict_is_green(self, runs):
        assert runs["fixture_after"] == runs["before"] and runs["source_after"] == runs["before"]
        code, out = runs["fixture"]
        assert "DOCTOR-GREEN" in out.split("\n") and code == 0, out

    def test_edge_cases(self, tmp_path):
        for i, edge in enumerate(_fixture_expected()["edge_cases"]):
            proj = tmp_path / f"edge{i}"
            proj.mkdir()
            (proj / "CLAUDE.md").write_text(edge["text"] + "\n", encoding="utf-8")
            _seed_green(str(proj))
            _code, out = _run_doctor(proj, tmp_path)
            assert sorted(_verb_rows(out)) == sorted(edge["rows"]), edge["text"]

    def test_row_lists_five_files_then_plus_n_more(self, tmp_path):
        proj = tmp_path / "cap"
        shutil.copytree(os.path.join(FIXTURE, "workspace"), proj)
        _seed_green(str(proj))
        for i in range(7):
            (proj / f"extra{i}.md").write_text("see /foundry:intake\n", encoding="utf-8")
        _code, out = _run_doctor(proj, tmp_path)
        row = _verb_rows(out)["/foundry:intake"]
        assert len(row["files"]) == 5 and row["more"] == 4


# ------------------------------------------------------------------------------------------ AC-SSN-10

ROUTING = os.path.join(REPO, "evals", "routing")
NEW_GROUP_REQUESTS = {
    "sn1": "we should rate-limit the public API, get it into the backlog properly",
    "sn2": "here's the PRD for bulk export, turn it into something we can build",
    "sn3": "small change: the logout button should say Sign out. write it up so it can go through",
    "snN": "do our older acceptance contracts still match the live system?",
    "se1": "the billing module has no spec at all, work out what it actually guarantees and write that down",
    "se2": "reverse-engineer what the legacy importer does before we touch it",
    "se3": "we inherited this repo, capture its current behaviour as specs",
    "seN": "new Story: admins can download the audit log as CSV",
    "sg1": "how many of our frozen specs are still tied to the real system?",
    "sg2": "list the contracts that still need a grounding block backfilled",
    "sg3": "sweep the spec corpus and tell me which ones have gone stale against the schema",
    "sgN": "read through the draft spec I just wrote and tell me if the criteria are testable",
}
TARGET = {"sn": "spec-new", "se": "spec-extract", "sg": "spec-grounding"}


def _case_parts(case):
    import yaml
    d = os.path.join(ROUTING, case)
    with open(os.path.join(d, "prompt.md"), encoding="utf-8") as fh:
        text = fh.read()
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    assert m, case
    graders = []
    gdir = os.path.join(d, "graders")
    for name in sorted(os.listdir(gdir)):
        with open(os.path.join(gdir, name), encoding="utf-8") as fh:
            gm = re.match(r"^---\n(.*?)\n---\n", fh.read(), re.S)
        graders.append(yaml.safe_load(gm.group(1)))
    return yaml.safe_load(m.group(1)), m.group(2).strip("\n"), graders


def _has_grader(graders, skill, kind):
    for g in graders:
        if g.get("type") == "tool_used" and g.get("tool") == "Skill" \
                and re.search(g.get("input_match", ""), f"foundry:{skill}") \
                and not re.search(g.get("input_match", ""), f"foundry:{skill}-x"):
            if kind == "require" and g.get("min") == 1 and "max" not in g:
                return True
            if kind == "forbid" and g.get("min") == 0 and g.get("max") == 0:
                return True
    return False


class TestEvalCases:
    def test_new_groups_exist_with_the_fixed_request_text(self):
        for case, text in NEW_GROUP_REQUESTS.items():
            _fm, body, _g = _case_parts(case)
            assert body == text, case

    def test_should_trigger_cases_require_their_skill(self):
        for case in NEW_GROUP_REQUESTS:
            if case.endswith("N"):
                continue
            _fm, _b, graders = _case_parts(case)
            assert _has_grader(graders, TARGET[case[:2]], "require"), case

    def test_near_miss_cases_forbid_their_skill(self):
        for case in ("snN", "seN", "sgN"):
            _fm, _b, graders = _case_parts(case)
            assert _has_grader(graders, TARGET[case[:2]], "forbid"), case

    def test_auN_forbids_spec_new_and_srN_names_it(self):
        fm, _b, graders = _case_parts("auN")
        assert _has_grader(graders, "spec-new", "forbid")
        assert "spec-new" in fm["description"] and "spec-new" in " ".join(fm["tags"])
        assert "foundry:spec-new" in _case_parts("srN")[0]["description"]


# ------------------------------------------------------------------------------------------ AC-SSN-13

class TestReleaseNote:
    @pytest.fixture(scope="class")
    @classmethod
    def section(cls):
        text = _read("CHANGELOG.md")
        m = re.search(r"(?ms)^## v1\.28\.0\b.*?(?=^## v|\Z)", text)
        assert m, "no `## v1.28.0` section"
        return m.group(0)

    def _breaking(self, section):
        m = re.search(r"(?ms)^#{2,4} [^\n]*Breaking: renamed skills[^\n]*\n(.*?)(?=^#{2,4} |\Z)", section)
        assert m, "no heading with `Breaking: renamed skills`"
        return m.group(1)

    def test_heading_and_table_with_one_row_per_rename(self, section):
        body = self._breaking(section)
        for old, new in RENAME.items():
            assert re.search(rf"(?m)^\|\s*`/foundry:{re.escape(old)}`\s*\|\s*`/foundry:{re.escape(new)}`\s*\|", body), old

    def test_old_names_no_longer_run_sentence(self, section):
        assert ("An old skill name no longer runs; `/foundry:doctor` lists the workspace files that still "
                "name one as `/foundry:<name>`.") in self._breaking(section)

    def test_spec_new_also_writes_charters_and_epics(self, section):
        assert re.search(r"`/foundry:spec-new` also writes charters and Epics", self._breaking(section))

    def test_permission_string_sentence(self, section):
        body = self._breaking(section)
        sentence = next((s for s in re.split(r"(?<=\.)\s+", body) if "Skill(foundry:intake)" in s), "")
        assert "search" in sentence.lower() and "settings" in sentence and "doctor does not report" in sentence


# ------------------------------------------------------------------------------------------ AC-SSN-14

class TestPermanentTestsReadNoHistory:
    FORBIDDEN = (("git", "show"), ("git", "ls-tree"))

    def _permanent_tests(self):
        files = [os.path.join(HERE, "test_spec_skill_names.py"),
                 os.path.join(REPO, "cli", "test", "retired-verbs-spec-names.test.mjs")]
        return [f for f in files if os.path.isfile(f)]

    def test_no_history_read_and_no_commit_sha(self):
        sha = re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{40}(?![0-9a-fA-F])")
        for f in self._permanent_tests():
            text = _decode(f)
            for a, b in self.FORBIDDEN:
                assert f"{a} {b}" not in text, f"{f} reads history ({a} {b})"
            assert not sha.search(text), f"{f} holds a 40-character hexadecimal SHA"

    def test_migration_script_is_placed_so_nothing_runs_it(self):
        if not os.path.exists(MIGRATION_SCRIPT):
            return  # retired after the 1.28.0 release: absent passes
        rel = os.path.relpath(MIGRATION_SCRIPT, REPO)
        assert not rel.startswith("tests" + os.sep)
        name = os.path.basename(MIGRATION_SCRIPT)
        assert not (fnmatch.fnmatch(name, "test_*.py") or fnmatch.fnmatch(name, "*_test.py"))
        gh = os.path.join(REPO, ".github")
        for base, _d, files in os.walk(gh):
            for f in files:
                assert name not in _decode(os.path.join(base, f)), f"{f} names the migration script"
