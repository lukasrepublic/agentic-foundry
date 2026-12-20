"""tests/test_agents_roster_trim.py — feat-foundry-agents-roster-trim (AC-ART-1..14).

The plugins ship five agents: four in `agents/` and `infra-engineer` in `plugins/foundry-infra/`.
`spec-author` became the intake reference `skills/spec-new/references/spec-author.md`; `qa-engineer`
was removed; `framework-engineer` was merged into `app-engineer`. One class per acceptance criterion
(AC-ART-12 lives in tests/test_arch_skills_agents.py::TestStepBlockShape; AC-ART-8 and AC-ART-10 also
in cli/test/retired-agents.test.mjs).
"""
from __future__ import annotations

import fnmatch
import importlib.util
import json
import os
import re
import subprocess
import sys

import pytest

from conftest import REPO_ROOT
import support_agent_hardening as hard
import support_agents_workflow as wf

KEPT_CORE = ("app-engineer", "pr-reviewer", "security-reviewer", "spec-reviewer")
KEPT = KEPT_CORE + ("infra-engineer",)
REMOVED = ("spec-author", "qa-engineer", "framework-engineer")
REFERENCE = "skills/spec-new/references/spec-author.md"
DOCTOR_PATH = os.path.join(REPO_ROOT, "scripts", "foundry-doctor.py")
CATALOGUE = os.path.join(REPO_ROOT, "cli", "retired-artifacts.json")

REMOVED_NAME_RE = re.compile(r"(?<![\w-])(spec-author|qa-engineer|framework-engineer)(?![\w-])")
EXEMPT_EXACT = {
    "CHANGELOG.md", "cli/retired-artifacts.json", REFERENCE,
    "tests/test_agents_roster_trim.py", "cli/test/retired-agents.test.mjs",
    "tests/test_spec_skill_names.py", "scripts/verify-spec-skill-names-migration.py",  # the spec-skill-names checks migration script reads the catalogue (1.28.0)
}
EXEMPT_PREFIXES = ("specs/", "tests/fixtures/", "cli/test/fixtures/")
EXEMPT_GLOBS = ("packs/stack-profiles/*/blueprints/*",)

STEP_OPEN = "<!-- foundry:architecture-skills-step v1 -->"
STEP_CLOSE = "<!-- /foundry:architecture-skills-step v1 -->"

# Pinned from the pre-change tree (release/1.27.0 at d7e3634): the two sections of the removed
# agent file that the reference carries verbatim (AC-ART-2), before the one permitted sentence edit.
PRE_AUTHOR_SECTION = (
    '## Author to the template shape (industry-grounded)\n'
    '\n'
    'Draft to the shape defined by the foundry context kit (`context/feat-spec-template.md`, shipped in the\n'
    'plugin), grounded in industry practice: EARS/ISO-29148/INCOSE, BDD/Specification-by-Example,\n'
    'GitHub Spec Kit / Kiro / OpenSpec / ADR. Concretely:\n'
    '\n'
    '- **Each acceptance criterion is singular and measurable** (one capability; an objective pass/fail test\n'
    '  exists — ISO/IEC/IEEE 29148 "singular"). Tag each as **Requirement** (triggered) or **Invariant**\n'
    '  (always-true), and phrase it in **EARS**:\n'
    '  - Requirement (event): `When <trigger>, the <system> SHALL <response>.`\n'
    '  - Requirement (state): `While <state>, the <system> SHALL <response>.`\n'
    '  - Requirement (unwanted): `If <condition>, then the <system> SHALL <response>.`\n'
    '  - Invariant (ubiquitous): `The <system> SHALL <property that always holds>.`\n'
    '  Avoid negative `shall not` statements (unverifiable). AC-IDs are stable (never renumbered — the delta anchor).\n'
    '- **Include the sections the template declares:** a `## Prior art / industry grounding` (required for any\n'
    '  non-obvious atom; a mechanical atom may state "standard pattern; no research needed"), `## Out of scope /\n'
    '  non-goals`, and `## Clarifications` for uncertainty. Flag genuine gaps with an inline\n'
    '  `[NEEDS CLARIFICATION: <question>]` marker rather than inventing an answer.\n'
    '- **Given-When-Then scenarios are optional** — use them only for disputed/edge-case criteria, kept\n'
    '  declarative; imperative/UI-scripted scenarios are a documented anti-pattern.\n'
)
PRE_SCOPE_SECTION = (
    '## Scope (what you do — and the bound)\n'
    '\n'
    'You **draft and refine specs + acceptance contracts** within the specs tree: write atomic, single-\n'
    'capability specs with stable AC IDs and a delimited `<!-- normative -->` region, and the sibling\n'
    '`acceptance-contract.yaml` with checkpoints that bind to those ACs. You keep specs atomic (split a\n'
    'multi-capability ask), ground best-practice choices in the cited research, and never invent\n'
    'requirements. You do **not** write implementation code, tests, or config, and you do **not** edit gates\n'
    'or machinery.\n'
    '\n'
    '**Bound (load-bearing): you never merge, and you never execute.** You produce a draft\n'
    'spec/contract for the review pass and the Definition of Ready check; those, under operator control, are the only path\n'
    'forward. You do not commit a contract and you do not run any command.\n'
)
OLD_SENTENCE = "You do not commit a contract and you do not run any command."
NEW_SENTENCE = "You do not run any command while you draft."

# Pinned from the pre-change agents/app-engineer.md (AC-ART-4).
PRE_APP_TOOLS = frozenset({"Read", "Grep", "Glob", "Edit", "Write", "Bash"})
PRE_APP_MODEL = "sonnet"
APP_SENTENCES = (
    "Run every `cli:` and `test:` item of the contract's `done_when`, and the active stack profile's "
    "`test_recipe` commands, until they pass.",
    "Keep changes additive where the design allows.",
    "Never weaken a gate, a floor or a test to make a check pass.",
    "Never edit the atom's `acceptance-contract.yaml`.",
    "You never bump a version, tag or publish.",
)

USE = {
    "spec-author": "`/foundry:spec-new` (writes the spec in your session)",
    "qa-engineer": "`foundry:app-engineer` (it runs the contract's tests)",
    "framework-engineer": "`foundry:app-engineer`",
}


def _read(rel):
    with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def _json(*parts):
    with open(os.path.join(REPO_ROOT, *parts), encoding="utf-8") as fh:
        return json.load(fh)


def _load_doctor(tag):
    spec = importlib.util.spec_from_file_location(f"foundry_doctor_roster_{tag}", DOCTOR_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------------------------- AC-ART-1

class TestRoster:
    def test_agents_dir_holds_exactly_the_four_kept_core_files(self):
        names = sorted(n for n in os.listdir(os.path.join(REPO_ROOT, "agents")))
        assert names == sorted(f"{n}.md" for n in KEPT_CORE)

    def test_core_manifest_lists_exactly_the_four(self):
        agents = _json(".claude-plugin", "plugin.json")["agents"]
        assert len(agents) == 4
        assert sorted(agents) == sorted(f"./agents/{n}.md" for n in KEPT_CORE)

    def test_infra_manifest_lists_exactly_infra_engineer(self):
        assert _json("plugins", "foundry-infra", ".claude-plugin", "plugin.json")["agents"] == [
            "./agents/infra-engineer.md"]

    def test_removed_agent_files_absent(self):
        for n in REMOVED:
            assert not os.path.exists(os.path.join(REPO_ROOT, "agents", f"{n}.md")), n


# ------------------------------------------------------------------------------- AC-ART-2

class TestSpecAuthorReference:
    def test_no_frontmatter(self):
        text = _read(REFERENCE)
        assert not text.startswith("---")
        assert not re.search(r"(?m)^(name|description|tools|model):", text)

    def test_the_two_sections_then_the_step_block_then_the_rules_section(self):
        text = _read(REFERENCE)
        assert re.findall(r"(?m)^#+ .*$", text) == [
            "## Author to the template shape (industry-grounded)",
            "## Scope (what you do — and the bound)",
            # feat-foundry-architecture-rules-first: the rules and decisions section follows the step block.
            "## Architecture rules and gap decisions",
        ]
        assert text.count(STEP_OPEN) == 1 and text.count(STEP_CLOSE) == 1
        assert text[text.index(STEP_CLOSE) + len(STEP_CLOSE):].startswith("\n\n## Architecture rules and gap decisions\n")

    def test_sections_verbatim_with_the_one_sentence_edit(self):
        assert PRE_SCOPE_SECTION.count(OLD_SENTENCE) == 1
        expected_scope = PRE_SCOPE_SECTION.replace(OLD_SENTENCE, NEW_SENTENCE)
        text = _read(REFERENCE)
        before_step = text[:text.index(STEP_OPEN)]
        assert before_step == PRE_AUTHOR_SECTION + "\n" + expected_scope + "\n"

    def test_old_sentence_gone_new_sentence_present(self):
        text = _read(REFERENCE)
        assert OLD_SENTENCE not in text
        assert text.count(NEW_SENTENCE) == 1

    def test_step_block_equals_an_agents_block(self):
        def block(t):
            return t[t.index(STEP_OPEN):t.index(STEP_CLOSE) + len(STEP_CLOSE)]
        assert block(_read(REFERENCE)) == block(_read("agents/app-engineer.md"))


# ------------------------------------------------------------------------------- AC-ART-3

class TestIntakeLoadsReference:
    def test_names_the_reference_path(self):
        assert "references/spec-author.md" in _read("skills/spec-new/SKILL.md")

    def test_tells_the_session_to_read_it_before_drafting(self):
        text = _read("skills/spec-new/SKILL.md")
        assert re.search(r"Before you draft\s+a spec, Read the reference `references/spec-author\.md`", text)
        assert os.path.isfile(os.path.join(REPO_ROOT, "skills", "spec-new", "references", "spec-author.md"))

    def test_no_subagent_type(self):
        assert "subagent_type" not in _read("skills/spec-new/SKILL.md")

    def test_no_instruction_to_dispatch_an_author_agent(self):
        text = _read("skills/spec-new/SKILL.md")
        assert not re.search(r"(?i)(dispatch|spawn|delegate)[^.\n]{0,80}(agent|subagent)[^.\n]{0,80}(author|draft|spec)", text)
        assert not re.search(r"(?i)(author|draft)[^.\n]{0,40}(sub)?agent", text)


# ------------------------------------------------------------------------------- AC-ART-4

class TestAppEngineerAbsorbsFramework:
    TEXT = None

    @classmethod
    def _text(cls):
        if cls.TEXT is None:
            cls.TEXT = _read("agents/app-engineer.md")
        return cls.TEXT

    def test_tools_unchanged(self):
        assert hard.parse_tools(self._text()) == PRE_APP_TOOLS

    def test_model_unchanged(self):
        assert wf.parse_model(self._text())[0] == PRE_APP_MODEL

    def test_write_paths_unchanged(self):
        assert "\nwrite-paths: contract:allowed_paths\n" in self._text()

    @pytest.mark.parametrize("n", range(len(APP_SENTENCES)))
    def test_sentence_verbatim(self, n):
        assert APP_SENTENCES[n] in self._text()

    def test_no_tests_write_path_carried_over(self):
        assert "tests/**" not in re.findall(r"(?m)^write-paths: (.*)$", self._text())[0]


# ------------------------------------------------------------------------------- AC-ART-5

class TestDispatchNames:
    def _text(self):
        return _read("skills/dispatch/SKILL.md")

    def test_exactly_two_subagent_type_values(self):
        vals = set(re.findall(r"`(foundry(?:-infra)?:[a-z0-9-]+)`", self._text()))
        agents = {v for v in vals if v.split(":")[1].endswith(("engineer", "reviewer", "author"))}
        assert agents == {"foundry:app-engineer", "foundry-infra:infra-engineer"}

    def test_selection_rule(self):
        text = " ".join(self._text().split())
        assert ("Use `foundry-infra:infra-engineer` for an atom whose checkpoints use an infra surface "
                "(`tofu-plan` or `gitops-diff`), and `foundry:app-engineer` for every other atom") in text

    def test_missing_infra_plugin_still_stops(self):
        text = " ".join(self._text().split())
        assert "`foundry-infra:infra-engineer` is not an available agent type in this session, stop before you start a worker." in text
        assert "Do not start another engineer agent in its place." in text


# ------------------------------------------------------------------------------- AC-ART-6

def _exempt(rel):
    if rel in EXEMPT_EXACT or rel.startswith(EXEMPT_PREFIXES):
        return True
    return any(fnmatch.fnmatch(rel, g) for g in EXEMPT_GLOBS)


def _search(root, files):
    hits, read = [], 0
    for rel in files:
        path = os.path.join(root, rel)
        if os.path.islink(path) or not os.path.isfile(path):
            read += 1  # a tracked link or gitlink: read as nothing, still counted
            continue
        with open(path, "rb") as fh:
            text = fh.read().decode("utf-8", errors="replace")
        read += 1
        for i, line in enumerate(text.split("\n"), 1):
            if REMOVED_NAME_RE.search(line.replace("references/spec-author.md", "")):
                hits.append(f"{rel}:{i}")
    return hits, read


def _tracked():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


class TestNoRemovedNames:
    def test_zero_hits_and_full_coverage(self):
        files = [f for f in _tracked() if not _exempt(f)]
        hits, read = _search(REPO_ROOT, files)
        assert hits == []
        assert read == len(files) and read > 100

    def test_negative_control_planted_name_is_found(self, tmp_path):
        (tmp_path / "doc.md").write_text("dispatch the qa" + "-engineer here\n", encoding="utf-8")
        (tmp_path / "ok.md").write_text("spec" + "-authorized and references/spec-author.md\n", encoding="utf-8")
        hits, read = _search(str(tmp_path), ["doc.md", "ok.md"])
        assert hits == ["doc.md:1"] and read == 2

    def test_exempt_set(self):
        assert _exempt("specs/x.md") and _exempt("packs/stack-profiles/p/blueprints/b/SKILL.md")
        assert not _exempt("docs/architecture.md") and not _exempt("tests/test_agents_workflow.py")


# ------------------------------------------------------------------------------- AC-ART-7

class TestRetiredAgentsCatalogue:
    def _names(self):
        with open(CATALOGUE, encoding="utf-8") as fh:
            return json.load(fh)["retired_agents"]["names"]

    def test_exactly_three_entries_one_per_removed_agent(self):
        names = self._names()
        assert len(names) == 3
        assert sorted(v["name"] for v in names) == sorted(REMOVED)

    def test_removed_in(self):
        assert all(v["removed_in"] == "1.27.0" for v in self._names())

    def test_use_values(self):
        assert {v["name"]: v["use"] for v in self._names()} == USE


# ------------------------------------------------------------------------------- AC-ART-8 (doctor)

class TestDoctorCatalogueReader:
    def test_accepts_the_shipped_file(self):
        doctor = _load_doctor("reader_ok")
        with open(CATALOGUE, encoding="utf-8") as fh:
            names = doctor._read_retired_agents(json.load(fh))
        assert sorted(v["name"] for v in names) == sorted(REMOVED)

    @pytest.mark.parametrize("bad", ["Bad-Name", "-lead", "a b", "x/y", "", "q.*"])
    def test_refuses_a_bad_name(self, bad):
        doctor = _load_doctor("reader_name")
        doc = {"retired_agents": {"names": [{"name": bad, "removed_in": "1.27.0", "use": "x"}]}}
        with pytest.raises(ValueError):
            doctor._read_retired_agents(doc)

    def test_refuses_a_missing_use(self):
        doctor = _load_doctor("reader_use")
        for entry in ({"name": "qa", "removed_in": "1.27.0"}, {"name": "qa", "removed_in": "1.27.0", "use": ""}):
            with pytest.raises(ValueError):
                doctor._read_retired_agents({"retired_agents": {"names": [entry]}})

    def test_absent_key_reads_as_empty(self):
        assert _load_doctor("reader_absent")._read_retired_agents({}) == []


# ------------------------------------------------------------------------------- AC-ART-9

def _run_doctor(doctor, proj, home, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(sys, "argv", ["foundry-doctor.py"])
    code = 0
    try:
        doctor.main()
    except SystemExit as e:
        code = e.code or 0
    cap = capsys.readouterr()
    out = cap.out + cap.err
    lines = [ln for ln in out.splitlines() if "] retired-agent:" in ln]
    verdict = [ln for ln in out.splitlines() if ln in ("DOCTOR-GREEN", "DOCTOR-RED")]
    return code, lines, verdict


def _workspace(tmp_path, name="proj"):
    proj = tmp_path / name
    (proj / ".claude" / "agents").mkdir(parents=True)
    (proj / ".claude" / "foundry-project.json").write_text("{}", encoding="utf-8")
    return proj


class TestRetiredAgentReport:
    def test_each_removed_agent_reported_per_file(self, tmp_path, monkeypatch, capsys):
        doctor = _load_doctor("report_all")
        proj = _workspace(tmp_path)
        (proj / ".claude" / "agents" / "lead.md").write_text(
            "dispatch `foundry:qa" + "-engineer` for tests\n", encoding="utf-8")
        (proj / "NOTES.md").write_text(
            "use foundry:spec" + "-author, then foundry:framework" + "-engineer\n", encoding="utf-8")
        _, lines, _ = _run_doctor(doctor, proj, tmp_path / "home", monkeypatch, capsys)
        assert len(lines) == 3, lines
        joined = "\n".join(lines)
        assert ".claude/agents/lead.md names foundry:qa" + "-engineer" in joined
        assert "NOTES.md names foundry:spec" + "-author" in joined
        assert "NOTES.md names foundry:framework" + "-engineer" in joined
        for line in lines:
            assert "[adv ]" in line
        for n, use in USE.items():
            assert any(f"foundry:{n} " in ln and f"use {use}" in ln for ln in lines), n

    def test_names_that_must_not_match(self, tmp_path, monkeypatch, capsys):
        doctor = _load_doctor("report_none")
        proj = _workspace(tmp_path)
        (proj / "README.md").write_text(
            "/foundry:qa" + "-engineer-notes, foundry-infra:infra-engineer, a bare qa" + "-engineer, "
            "/foundry:spec" + "-author\n", encoding="utf-8")
        _, lines, _ = _run_doctor(doctor, proj, tmp_path / "home", monkeypatch, capsys)
        assert lines == []

    def test_non_printable_characters_removed(self, tmp_path, monkeypatch, capsys):
        doctor = _load_doctor("report_ansi")
        proj = _workspace(tmp_path)
        (proj / ".claude" / "agents" / "x\x1b[31mred\u202e.md").write_text(
            "foundry:qa" + "-engineer\n", encoding="utf-8")
        _, lines, _ = _run_doctor(doctor, proj, tmp_path / "home", monkeypatch, capsys)
        assert len(lines) == 1
        assert "\x1b" not in lines[0] and "\u202e" not in lines[0]
        assert ".claude/agents/xred.md names foundry:qa" + "-engineer" in lines[0]

    def test_file_byte_identical(self, tmp_path, monkeypatch, capsys):
        doctor = _load_doctor("report_bytes")
        proj = _workspace(tmp_path)
        f = proj / ".claude" / "agents" / "lead.md"
        data = b"dispatch `foundry:qa" + b"-engineer` for tests\r\n\xff trailing  \n"
        f.write_bytes(data)
        st = os.stat(f)
        _run_doctor(doctor, proj, tmp_path / "home", monkeypatch, capsys)
        assert f.read_bytes() == data
        assert os.stat(f).st_mtime_ns == st.st_mtime_ns

    def test_exit_status_and_verdict_unchanged(self, tmp_path, monkeypatch, capsys):
        doctor = _load_doctor("report_verdict")
        clean = _workspace(tmp_path, "clean")
        base = _run_doctor(doctor, clean, tmp_path / "home", monkeypatch, capsys)
        dirty = _workspace(tmp_path, "dirty")
        (dirty / ".claude" / "agents" / "lead.md").write_text("foundry:qa" + "-engineer\n", encoding="utf-8")
        hit = _run_doctor(doctor, dirty, tmp_path / "home", monkeypatch, capsys)
        assert base[1] == [] and len(hit[1]) == 1
        assert hit[0] == base[0] and hit[2] == base[2] and len(base[2]) == 1

    def test_reader_raises_gives_scan_failed_line(self, tmp_path, monkeypatch, capsys):
        doctor = _load_doctor("report_raise")
        clean = _workspace(tmp_path, "clean")
        base = _run_doctor(doctor, clean, tmp_path / "home", monkeypatch, capsys)

        def boom(doc):
            raise ValueError("planted")
        monkeypatch.setattr(doctor, "_read_retired_agents", boom)
        dirty = _workspace(tmp_path, "dirty")
        (dirty / ".claude" / "agents" / "lead.md").write_text("foundry:qa" + "-engineer\n", encoding="utf-8")
        hit = _run_doctor(doctor, dirty, tmp_path / "home", monkeypatch, capsys)
        assert len(hit[1]) == 1 and "scan failed" in hit[1][0]
        assert hit[0] == base[0] and hit[2] == base[2]

    def test_session_start_skips_the_scan(self, tmp_path, monkeypatch, capsys):
        doctor = _load_doctor("report_session")
        proj = _workspace(tmp_path)
        (proj / ".claude" / "agents" / "lead.md").write_text("foundry:qa" + "-engineer\n", encoding="utf-8")
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        monkeypatch.setattr(sys, "argv", ["foundry-doctor.py", "--session-start"])
        with pytest.raises(SystemExit):
            doctor.main()
        cap = capsys.readouterr()
        assert "retired-agent:" not in cap.out + cap.err


# ------------------------------------------------------------------------------- 1.27.1: release dirs
# A command deck's files live in `.foundry/releases/<id>/` and dispatch agents; both tools read the
# direct text files of every release that is not completed (mirror of cli/test/retired-agents.test.mjs).

SPEC_AUTHOR = "foundry:spec" + "-author"


def _release(proj, rid, state, files):
    d = proj / ".foundry" / "releases" / rid
    d.mkdir(parents=True)
    if state is not None:
        (d / "release.yaml").write_text(f"id: {rid}\ndescription: x\nstate: {state}\natoms: []\n", encoding="utf-8")
    for name, text in files.items():
        (d / name).write_text(text, encoding="utf-8")
    return d


def _node_agent_refs(proj):
    js = ("import {loadRetiredCatalogue,planRetiredAgents} from './src/retiredArtifacts.mjs';"
          "const p=planRetiredAgents({physicalRoot:process.argv[1],catalogue:loadRetiredCatalogue('.')});"
          "console.log(JSON.stringify({rows:p.rows.map(r=>[r.ref,r.name]),incomplete:p.incomplete}))")
    r = subprocess.run(["node", "--input-type=module", "-e", js, os.path.realpath(proj)],
                       cwd=os.path.join(REPO_ROOT, "cli"), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _node_scan_rels(proj):
    js = ("import {loadRetiredCatalogue,scanReferenceTexts} from './src/retiredArtifacts.mjs';"
          "const c=loadRetiredCatalogue('.');"
          "const s=scanReferenceTexts(process.argv[1],c.reference_scan,{releaseDirs:true});"
          "console.log(JSON.stringify({rels:s.texts.map(([r])=>r),incomplete:s.incomplete}))")
    r = subprocess.run(["node", "--input-type=module", "-e", js, os.path.realpath(proj)],
                       cwd=os.path.join(REPO_ROOT, "cli"), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


class TestReleaseDirScan:
    def test_active_release_reported_by_doctor_and_updater(self, tmp_path, monkeypatch, capsys):
        doctor = _load_doctor("rel_active")
        proj = _workspace(tmp_path)
        _release(proj, "r1", "active", {"tick-extension.md": f"dispatch `{SPEC_AUTHOR}`\n"})
        _, lines, _ = _run_doctor(doctor, proj, tmp_path / "home", monkeypatch, capsys)
        assert len(lines) == 1, lines
        assert f".foundry/releases/r1/tick-extension.md names {SPEC_AUTHOR} " in lines[0]
        node = _node_agent_refs(proj)
        assert node == {"rows": [[".foundry/releases/r1/tick-extension.md", "spec" + "-author"]], "incomplete": None}

    @pytest.mark.parametrize("state", ["completed", '"completed"', "released", "done"])
    def test_completed_release_not_reported(self, tmp_path, monkeypatch, capsys, state):
        doctor = _load_doctor("rel_completed")
        proj = _workspace(tmp_path)
        d = _release(proj, "old", state, {"tick-extension.md": f"{SPEC_AUTHOR}\n"})
        with open(d / "release.yaml", "a", encoding="utf-8") as fh:
            fh.write(f"# {SPEC_AUTHOR}\n")
        _, lines, _ = _run_doctor(doctor, proj, tmp_path / "home", monkeypatch, capsys)
        assert lines == []
        assert _node_agent_refs(proj) == {"rows": [], "incomplete": None}

    def test_symlinked_release_dir_refused(self, tmp_path, monkeypatch, capsys):
        doctor = _load_doctor("rel_symlink")
        proj = _workspace(tmp_path)
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "tick-extension.md").write_text(f"{SPEC_AUTHOR}\n", encoding="utf-8")
        (proj / ".foundry" / "releases").mkdir(parents=True)
        os.symlink(elsewhere, proj / ".foundry" / "releases" / "r1")
        _, lines, _ = _run_doctor(doctor, proj, tmp_path / "home", monkeypatch, capsys)
        assert len(lines) == 1 and "scan failed" in lines[0] and ".foundry/releases/r1" in lines[0], lines
        node = _node_agent_refs(proj)
        assert node["rows"] == [] and ".foundry/releases/r1" in node["incomplete"]

    def test_doctor_and_updater_read_the_same_files(self, tmp_path):
        doctor = _load_doctor("rel_mirror")
        proj = _workspace(tmp_path)
        (proj / "NOTES.md").write_text("x\n", encoding="utf-8")
        d = _release(proj, "r1", "active", {"PROGRAM.md": "x", "tick-appendix.md": "x", "deck.yml": "x",
                                            "notes.txt": "x"})
        (d / "sub").mkdir()
        (d / "sub" / "deep.md").write_text("x", encoding="utf-8")
        _release(proj, "r2", None, {"deck-bootstrap.md": "x"})
        _release(proj, "r3", "planned", {"tick-extension.md": "x"})
        _release(proj, "r4", "completed\r", {"tick-extension.md": "x"})  # a CRLF manifest
        _release(proj, "r9", "completed", {"tick-extension.md": "x"})
        # security review of #410, Risk 2: manifest shapes both readers must decide the same way
        for rid, raw in (("s1", "id: s1\nstate: completed\nstate: active\n"),  # duplicate state: scanned
                         ("s2", "id: s2\rstate: completed\ratoms: []\r"),      # CR-only: completed
                         ("s3", "id: s3\u2028state: completed\n"),             # U+2028 before the key: scanned
                         ("s4", "id: s4\nstate: completed # a\u2028b\n"),      # U+2028 in a comment: completed
                         ("s5", "state: completed\n---\nstate: active\n")):    # second document: scanned
            _release(proj, rid, None, {"tick-extension.md": "x"})
            (proj / ".foundry" / "releases" / rid / "release.yaml").write_bytes(raw.encode("utf-8"))
        (proj / ".foundry" / "releases" / "README.md").write_text("x", encoding="utf-8")
        with open(os.path.join(REPO_ROOT, "cli", "retired-artifacts.json"), encoding="utf-8") as fh:
            rs = json.load(fh)["reference_scan"]
        texts, incomplete = doctor._reference_texts(os.path.realpath(proj), rs, release_dirs=True)
        rels = [rel for rel, _ in texts]
        assert incomplete is None
        assert rels == ["NOTES.md", ".foundry/releases/r1/PROGRAM.md", ".foundry/releases/r1/deck.yml",
                        ".foundry/releases/r1/release.yaml", ".foundry/releases/r1/tick-appendix.md",
                        ".foundry/releases/r2/deck-bootstrap.md", ".foundry/releases/r3/release.yaml",
                        ".foundry/releases/r3/tick-extension.md",
                        ".foundry/releases/s1/release.yaml", ".foundry/releases/s1/tick-extension.md",
                        ".foundry/releases/s3/release.yaml", ".foundry/releases/s3/tick-extension.md",
                        ".foundry/releases/s5/release.yaml", ".foundry/releases/s5/tick-extension.md"]
        assert _node_scan_rels(proj) == {"rels": rels, "incomplete": None}
        # the retired-path staleness check is unchanged: no release dir is read without the flag
        texts, _ = doctor._reference_texts(os.path.realpath(proj), rs)
        assert [rel for rel, _ in texts] == ["NOTES.md"]

    # The same table as cli/test/retired-agents.test.mjs (security review of #410, Risk 2).
    MANIFESTS = [
        ("id: r\nstate: completed\nstate: active\n", False),
        ("id: r\nstate: completed\nstate: completed\n", False),
        ("id: r\rstate: completed\ratoms: []\r", True),
        ("id: r\r\nstate: completed\r\n", True),
        ("id: r\nstate: completed # a\u2028b\n", True),
        ("id: r\u2028state: completed\n", False),
        ("state: completed\u2029\n", False),
        ("id: r\nstate: completed\n---\nstate: active\n", False),
        ("state: completed\n--- # x\n", False),
        ("---\nid: r\nstate: completed\n", True),
    ]

    def test_both_readers_decide_completed_the_same_way(self):
        doctor = _load_doctor("rel_state_parity")
        js = ("import {releaseIsCompleted} from './src/retiredArtifacts.mjs';"
              "console.log(JSON.stringify(JSON.parse(process.argv[1]).map(releaseIsCompleted)))")
        texts = [t for t, _ in self.MANIFESTS]
        r = subprocess.run(["node", "--input-type=module", "-e", js, json.dumps(texts)],
                           cwd=os.path.join(REPO_ROOT, "cli"), capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        expected = [e for _, e in self.MANIFESTS]
        assert [doctor._release_is_completed(t) for t in texts] == expected
        assert json.loads(r.stdout) == expected

    def test_release_dir_verb_named_in_retired_artifacts_line(self, tmp_path):
        doctor = _load_doctor("rel_verb")
        proj = _workspace(tmp_path)
        _release(proj, "r1", "active", {"tick-extension.md": "run /foundry:dev" + "-verify each tick\n"})
        _release(proj, "old", "completed", {"tick-extension.md": "run /foundry:dev" + "-test each tick\n"})
        hits, incomplete = doctor._retired_verb_refs(REPO_ROOT, str(proj))
        assert incomplete is None
        assert [(v, ref) for v, _, ref in hits] == [("/foundry:dev" + "-verify", ".foundry/releases/r1/tick-extension.md")]


# ------------------------------------------------------------------------------- AC-ART-11

class TestRosterPins:
    def test_role_tools(self):
        assert set(wf.ROLE_TOOLS) == set(KEPT)

    def test_role_model(self):
        assert set(wf.ROLE_MODEL) == set(KEPT)

    def test_new_and_canonical_agents(self):
        assert wf.CANONICAL_AGENTS == set(KEPT)
        assert wf.NEW_AGENTS <= set(KEPT)

    def test_write_paths_map(self):
        assert set(hard.WRITE_PATHS_MAP) == set(KEPT)

    def test_core_agents_in_infra_split(self):
        spec = importlib.util.spec_from_file_location(
            "test_foundry_infra_split_pins", os.path.join(REPO_ROOT, "tests", "test_foundry_infra_split.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert sorted(mod.CORE_AGENTS) == sorted(KEPT_CORE)

    def test_hardening_flags_all_true(self):
        res = hard.evaluate_agent_hardening(REPO_ROOT)
        flags = {k: v for k, v in res.items() if k.endswith("_ok")}
        assert flags and all(flags.values()), flags

    def test_persona_model_selection_ok(self):
        res = wf.evaluate_persona_model_selection(REPO_ROOT)
        assert res["ac1"] and res["ac2"], res["detail"]


# ------------------------------------------------------------------------------- AC-ART-13

class TestArchitectureDoc:
    def _text(self):
        return _read("docs/architecture.md")

    def test_intake_runs_in_main_session_with_reference(self):
        rows = [ln for ln in self._text().splitlines() if "`/foundry:spec-new`" in ln and ln.startswith("|")]
        assert rows and all("main session" in r and REFERENCE in r for r in rows)

    def test_no_sentence_saying_intake_routes_to_a_subagent(self):
        for sentence in re.split(r"(?<=[.|\n])", self._text()):
            if "spec-new" in sentence.lower():
                assert not re.search(r"(?i)rout\w*[^.|\n]*subagent", sentence), sentence

    def test_agents_listed_are_exactly_the_five_with_reasons(self):
        listed = {}
        for ln in self._text().splitlines():
            if not ln.startswith("|") or "subagent" not in ln.lower():
                continue
            cells = [c.strip() for c in ln.strip("|").split("|")]
            for name in re.findall(r"`([a-z]+-(?:engineer|reviewer|author))`", cells[1] if len(cells) > 1 else ""):
                listed[name] = cells[2].lower() if len(cells) > 2 else ""
        assert set(listed) == set(KEPT), listed
        for n in ("spec-reviewer", "pr-reviewer", "security-reviewer"):
            assert "independent review, read-only tools" in listed[n], n
        for n in ("app-engineer", "infra-engineer"):
            assert "single writer, isolated worktree" in listed[n], n


# ------------------------------------------------------------------------------- AC-ART-14

def _release_section():
    text = _read("CHANGELOG.md")
    m = re.search(r"(?m)^## v1\.27\.0\b.*$", text)
    assert m, "no ## v1.27.0 section"
    end = re.search(r"(?m)^## v", text[m.end():])
    return text[m.start(): m.end() + (end.start() if end else len(text))]


class TestReleaseNote:
    def test_section_exists_and_is_topmost(self):
        text = _read("CHANGELOG.md")
        # a later release section may sit above it; it must sit above every earlier release
        here = re.search(r"(?m)^## v1\.27\.0\b", text)
        assert here, "no ## v1.27.0 section"
        assert here.start() < re.search(r"(?m)^## v1\.26\.0\b", text).start()

    def test_breaking_heading(self):
        assert re.search(r"(?m)^#+ .*Breaking: removed agents.*$", _release_section())

    @pytest.mark.parametrize("sentence", [
        "The agents `foundry:spec-author`, `foundry:qa-engineer` and `foundry:framework-engineer` are removed.",
        "A call to a removed agent by name no longer reaches a Foundry agent.",
        "Use `foundry:app-engineer` for framework and test work, and `/foundry:spec-new` to write a spec; "
        "`/foundry:doctor` lists the workspace files that still name a removed agent.",
    ])
    def test_sentence_under_heading(self, sentence):
        section = _release_section()
        heading = re.search(r"(?m)^#+ .*Breaking: removed agents.*$", section)
        after = section[heading.end():]
        nxt = re.search(r"(?m)^#+ ", after)
        body = " ".join(after[: nxt.start() if nxt else len(after)].split())
        # The 1.27.0 section is history and keeps the name the skill had then (renamed in 1.28.0).
        historical = sentence.replace("`/foundry:spec-new`", "`/foundry:" + "int" + "ake`")
        assert sentence in body or historical in body
