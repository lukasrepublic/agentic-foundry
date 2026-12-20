"""tests/test_single_lane.py -- feat-foundry-process-single-lane (AC-SLN-1..14).

Foundry has one delivery process. The three session modes, the stage mode and the commands that set
them are gone. The fork policy is the `fork_policy` key of `.claude/foundry-project.json`.

Spec: specs/features/foundry/process/single-lane/feat-foundry-process-single-lane.md (workspace repo).

Style rules of this file:
- Markdown checks parse the document into headings and the body of each section. A check names the
  section it reads. A substring search over the whole file is never the assertion.
- Each structural check is a function that returns named facts. The test asserts each fact on its own
  line. A meta-test feeds the same function a document with one section removed and shows that a
  fact turns false, so the check can fail.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from conftest import REPO_ROOT, load_module

NODE = shutil.which("node") or "node"
CLI_DIR = os.path.join(REPO_ROOT, "cli")
SESSION_ID = "12345678-1234-1234-1234-123456789abc"
REMOVED_SKILLS = ("mode", "mode-autonomous", "mode-interactive")


def _read(rel):
    with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def _json(rel):
    with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as fh:
        return json.load(fh)


# ------------------------------------------------------------------------------ markdown parsing
def parse_sections(text):
    """Parse markdown into [(level, heading, body)]. A `#` line inside a fenced block is not a heading.
    The body of a section runs to the next heading of the same or a higher level."""
    heads = []  # (line_index, level, title)
    lines = text.split("\n")
    fenced = False
    for i, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        m = re.match(r"^(#{1,6})\s+(.*?)\s*$", line)
        if m:
            heads.append((i, len(m.group(1)), m.group(2)))
    out = []
    for n, (i, level, title) in enumerate(heads):
        end = len(lines)
        for j, lvl, _t in heads[n + 1:]:
            if lvl <= level:
                end = j
                break
        out.append((level, title, "\n".join(lines[i + 1:end])))
    return out


def section_body(text, title):
    """The body of the one section whose heading is exactly `title`, or None."""
    hits = [body for _lvl, t, body in parse_sections(text) if t == title]
    return hits[0] if len(hits) == 1 else None


def remove_section(text, title):
    """`text` without the heading line `## <title>` and its body (for the meta-tests)."""
    lines = text.split("\n")
    start = next(i for i, ln in enumerate(lines) if re.match(r"^#{1,6}\s+" + re.escape(title) + r"\s*$", ln))
    level = len(re.match(r"^(#+)", lines[start]).group(1))
    end = len(lines)
    for j in range(start + 1, len(lines)):
        m = re.match(r"^(#{1,6})\s+", lines[j])
        if m and len(m.group(1)) <= level:
            end = j
            break
    return "\n".join(lines[:start] + lines[end:])


def flat(body):
    return re.sub(r"\s+", " ", body or "")


def bold_terms(body):
    return set(re.findall(r"^\s*-\s+\*\*([A-Za-z-]+)\*\*", body or "", re.M))


# ------------------------------------------------------------------------------ AC-SLN-1
def test_mode_skills_and_session_mode_script_removed_and_not_in_help():
    for name in REMOVED_SKILLS:
        assert not os.path.isdir(os.path.join(REPO_ROOT, "skills", name)), f"skills/{name} exists"
    assert not os.path.exists(os.path.join(REPO_ROOT, "scripts", "foundry_session_mode.py"))
    proc = subprocess.run([sys.executable, os.path.join(REPO_ROOT, "scripts", "foundry-index.py"), "--json"],
                          capture_output=True, text=True, cwd=REPO_ROOT)
    assert proc.returncode == 0, proc.stderr
    catalogue_names = {row["name"] for row in json.loads(proc.stdout)["skills"]}
    for name in REMOVED_SKILLS:
        assert name not in catalogue_names, f"the help catalogue names {name}"
    sdlc_keys = set(load_module("scripts/foundry-index.py", "foundry_index_sl")._SDLC_MAP)
    for name in REMOVED_SKILLS:
        assert name not in sdlc_keys, f"the SDLC map holds {name}"


# ------------------------------------------------------------------------------ AC-SLN-2
def _retired_rows():
    return {v["name"]: v for v in _json("cli/retired-artifacts.json")["retired_verbs"]["names"]}


def test_retired_verbs_list_the_three_mode_commands_and_changelog_names_them():
    rows = _retired_rows()
    for name in REMOVED_SKILLS:
        assert name in rows, f"retired_verbs has no entry {name}"
    assert rows["mode"]["removed_in"] == "1.23.0"
    assert rows["mode-autonomous"]["removed_in"] == "1.23.0"
    assert rows["mode-interactive"]["removed_in"] == "1.23.0"
    assert "fork_policy" in rows["mode"]["use"]
    assert ".claude/foundry-project.json" in rows["mode"]["use"]
    assert rows["mode-autonomous"]["use"].startswith("/foundry:command-deck")
    assert "/foundry:dispatch" in rows["mode-interactive"]["use"]
    assert len([n for n in rows if n not in REMOVED_SKILLS and n not in ("citation-graph", "retro-capture", "coherence-check") and rows[n]["removed_in"] not in ("1.27.0", "1.28.0")]) == 37, "the 37 earlier entries changed in number"
    assert all(rows[n]["removed_in"] in ("1.21.0", "1.22.0") for n in rows if n not in REMOVED_SKILLS and n not in ("citation-graph", "retro-capture", "coherence-check") and rows[n]["removed_in"] not in ("1.27.0", "1.28.0"))
    proc = subprocess.run(
        [NODE, "--input-type=module", "-e",
         "import {loadRetiredCatalogue} from './src/retiredArtifacts.mjs';"
         "console.log(loadRetiredCatalogue('.').retired_verbs.names.length)"],
        cwd=CLI_DIR, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    # 43 entries at this Story; the 1.27.0 skill consolidation added seven; 1.28.0 added three
    assert proc.stdout.strip() == "53", "loadRetiredCatalogue did not accept the file"


def test_retired_verbs_keep_the_37_earlier_entries_unchanged():
    # The 37 entries at the pre-change commit: 15 removed in 1.21.0 and 22 in 1.22.0, each with its `use`.
    rows = _retired_rows()
    earlier = {n: r for n, r in rows.items() if n not in REMOVED_SKILLS and n not in ("citation-graph", "retro-capture", "coherence-check") and rows[n]["removed_in"] not in ("1.27.0", "1.28.0")}
    assert len(earlier) == 37
    assert {r["removed_in"] for r in earlier.values()} == {"1.21.0", "1.22.0"}
    for n, r in earlier.items():
        assert set(r) == {"name", "removed_in", "use"}, n
        assert r["use"].strip(), n


def test_changelog_v1_23_0_names_the_removed_commands():
    sections = {t: b for _l, t, b in parse_sections(_read("CHANGELOG.md")) if t.startswith("v1.23.0")}
    if not sections:
        pytest.skip("the v1.23.0 CHANGELOG section is written by a later atom (the operator release step)")
    body = flat(next(iter(sections.values())))
    for needle in ("/foundry:mode", "/foundry:mode-autonomous", "/foundry:mode-interactive", "stage mode",
                   "fork_policy"):
        assert needle in body, needle


# ------------------------------------------------------------------------------ AC-SLN-3
def _doctor(ws):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(ws))
    p = subprocess.run([sys.executable, os.path.join(REPO_ROOT, "scripts", "foundry-doctor.py")],
                       capture_output=True, text=True, env=env, cwd=str(ws))
    return p.returncode, [ln for ln in p.stdout.splitlines() if "retired-verb:" in ln]


def _workspace(root, claude_md):
    (root / ".claude").mkdir(parents=True)
    (root / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    if claude_md is not None:
        (root / "CLAUDE.md").write_text(claude_md, encoding="utf-8")
    return root


def test_doctor_and_updater_report_mode_verbs_and_never_rewrite(tmp_path):
    body = "Drive it with /foundry:mode-autonomous. Set the posture with /foundry:mode.\n"
    ws = _workspace(tmp_path / "ws", body)
    base = _workspace(tmp_path / "base", None)
    rc, lines = _doctor(ws)
    base_rc, _ = _doctor(base)
    assert len(lines) == 2, lines  # one retired-verb row per old command
    auto = [ln for ln in lines if "retired-verb: /foundry:mode-autonomous " in ln]
    plain = [ln for ln in lines if "retired-verb: /foundry:mode " in ln]
    assert len(auto) == 1 and auto[0].endswith("named by CLAUDE.md") and "/foundry:command-deck" in auto[0]
    assert len(plain) == 1 and plain[0].endswith("named by CLAUDE.md") and "fork_policy" in plain[0]
    assert rc == base_rc, "the advisory changed the doctor exit code"
    assert (ws / "CLAUDE.md").read_text(encoding="utf-8") == body
    js = ("import {loadRetiredCatalogue,planRetiredVerbs} from './src/retiredArtifacts.mjs';"
          "const c=loadRetiredCatalogue('.');"
          "console.log(JSON.stringify(planRetiredVerbs({physicalRoot:process.argv[1],catalogue:c}).rows))")
    r = subprocess.run([NODE, "--input-type=module", "-e", js, str(ws)], cwd=CLI_DIR,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    rows = {row["name"]: row for row in json.loads(r.stdout)}
    assert set(rows) == {"mode", "mode-autonomous"}
    assert rows["mode-autonomous"]["use"].startswith("/foundry:command-deck")
    assert (ws / "CLAUDE.md").read_text(encoding="utf-8") == body


# ------------------------------------------------------------------------------ AC-SLN-4
def _project(tmp_path, content):
    (tmp_path / ".claude").mkdir(exist_ok=True)
    (tmp_path / ".claude" / "foundry-project.json").write_text(content, encoding="utf-8")
    return str(tmp_path)


def _fork_policy_module():
    return load_module("scripts/foundry_fork_policy.py", "foundry_fork_policy_sl")


def test_fork_policy_resolves_from_project_file_and_fails_to_park(tmp_path, capfd):
    fp = _fork_policy_module()
    assert fp.resolve(str(tmp_path)) == "park", "absent file"
    assert fp.resolve(_project(tmp_path, json.dumps({"fork_policy": "two-way-auto"}))) == "two-way-auto"
    assert fp.resolve(_project(tmp_path, json.dumps({"fork_policy": "park"}))) == "park"
    assert fp.resolve(_project(tmp_path, "{not json")) == "park", "unreadable"
    assert fp.resolve(_project(tmp_path, json.dumps(["fork_policy"]))) == "park", "not a JSON object"
    assert fp.resolve(_project(tmp_path, json.dumps({"schema_version": 1}))) == "park", "no key"
    capfd.readouterr()
    assert fp.resolve(_project(tmp_path, json.dumps({"fork_policy": "two-way"}))) == "park"
    err = capfd.readouterr().err
    warn_lines = [ln for ln in err.splitlines() if ln.strip()]
    assert len(warn_lines) == 1, err
    assert "two-way" in warn_lines[0]
    assert fp.resolve(_project(tmp_path, json.dumps({"fork_policy": {"x": 1}}))) == "park", "non-string value"
    script = os.path.join(REPO_ROOT, "scripts", "foundry_fork_policy.py")
    cli = subprocess.run([sys.executable, script, "resolve", "--root", _project(
        tmp_path, json.dumps({"fork_policy": "two-way-auto"}))], capture_output=True, text=True)
    assert cli.returncode == 0 and cli.stdout.strip() == "two-way-auto", cli.stderr
    before = (tmp_path / ".claude" / "foundry-project.json").read_bytes()
    for writer in ("set", "set-fork-policy"):
        bad = subprocess.run([sys.executable, script, writer, "park", "--root", str(tmp_path)],
                             capture_output=True, text=True)
        assert bad.returncode != 0, f"the CLI accepted the subcommand {writer}"
    assert (tmp_path / ".claude" / "foundry-project.json").read_bytes() == before
    helped = subprocess.run([sys.executable, script, "--help"], capture_output=True, text=True).stdout
    assert "{resolve,record-auto-answer}" in helped, helped


# ------------------------------------------------------------------------------ AC-SLN-5
def _record(root, *, session_id=SESSION_ID, env_sid=None, question="q", chosen="a"):
    script = os.path.join(REPO_ROOT, "scripts", "foundry_fork_policy.py")
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
    if env_sid:
        env["CLAUDE_CODE_SESSION_ID"] = env_sid
    args = [sys.executable, script, "record-auto-answer", "--root", str(root), "--question", question,
            "--chosen", chosen, "--options", '["a","b"]', "--rationale", "reversible: a default value"]
    if session_id:
        args += ["--session-id", session_id]
    return subprocess.run(args, capture_output=True, text=True, env=env)


def test_record_auto_answer_appends_one_line_and_rejects_without_session_id(tmp_path):
    log = tmp_path / ".foundry" / "auto-answers.jsonl"
    log.parent.mkdir(parents=True)
    earlier = b'{"chosen": "x"}\n{"chosen": "y"}\n'
    log.write_bytes(earlier)
    ok = _record(tmp_path)
    assert ok.returncode == 0, ok.stderr
    after = log.read_bytes()
    assert after.startswith(earlier), "an earlier line changed"
    new_lines = after[len(earlier):].decode().splitlines()
    assert len(new_lines) == 1, new_lines
    rec = json.loads(new_lines[0])
    assert set(rec) == {"ts", "session_id", "question", "options", "chosen", "reversibility_rationale"}
    assert rec["session_id"] == SESSION_ID and rec["options"] == ["a", "b"] and rec["chosen"] == "a"
    env_ok = _record(tmp_path, session_id=None, env_sid=SESSION_ID, chosen="b")
    assert env_ok.returncode == 0, env_ok.stderr
    assert len(log.read_bytes().decode().splitlines()) == 4
    snapshot = log.read_bytes()
    none = _record(tmp_path, session_id=None)
    assert none.returncode == 1, none.stdout + none.stderr
    assert log.read_bytes() == snapshot, "a rejected call appended"
    bad = _record(tmp_path, session_id="not-a-uuid")
    assert bad.returncode == 1
    assert log.read_bytes() == snapshot
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    assert _record(fresh, session_id=None).returncode == 1
    assert not (fresh / ".foundry" / "auto-answers.jsonl").exists(), "a rejected call created the log"


# ------------------------------------------------------------------------------ AC-SLN-6
def test_project_schema_declares_fork_policy_and_floor_row_replaced():
    prop = _json("schema/foundry-project.schema.json")["properties"]["fork_policy"]
    assert prop["enum"] == ["park", "two-way-auto"]
    assert prop["default"] == "park"
    cli_floor = _json("cli/permission-floor.json")
    rows = cli_floor["entries"] if "entries" in cli_floor else cli_floor["rows"]
    allow_rules = [r["rule"] for r in rows if r["tier"] == "allow"]
    assert any("scripts/foundry_fork_policy.py" in rule for rule in allow_rules)
    assert not any("foundry_session_mode.py" in r["rule"] for r in rows)
    assert _read("docs/permission-floor.json") == _read("cli/permission-floor.json")


# ------------------------------------------------------------------------------ AC-SLN-7
DECK = "skills/command-deck/SKILL.md"
TICK = "skills/command-deck/tick-prompt.template.md"


def deck_facts(text):
    merge = section_body(text, "Merge authority")
    fork = section_body(text, "Fork policy")
    wave = section_body(text, "Implementing a wave")
    m, f, w = flat(merge), flat(fork), flat(wave)
    return {
        "heading Merge authority": merge is not None,
        "heading Fork policy": fork is not None,
        "heading Implementing a wave": wave is not None,
        "merge names may_land": "may_land" in m,
        "merge names /foundry:merge-when-green": "/foundry:merge-when-green" in m,
        "merge names --admin": "--admin" in m,
        "fork names foundry_fork_policy.py resolve": "foundry_fork_policy.py" in f and " resolve" in f,
        "fork names record-auto-answer": "record-auto-answer" in f,
        "fork names .foundry/auto-answers.jsonl": ".foundry/auto-answers.jsonl" in f,
        "fork lists the four always-park classes":
            {"security", "authorization-adjacent", "irreversible", "unknown"} <= bold_terms(fork),
        "fork applies only in a command-deck tick": bool(re.search(r"applies only in a command-deck tick", f)),
        "fork names each auto-answer in the tick report":
            bool(re.search(r"line for each auto-answer the tick made", f)),
        "fork report names the resolved policy and its source":
            bool(re.search(r"names the resolved fork policy and its source", f))
            and ".claude/foundry-project.json" in f and "`park` default" in f,
        "wave names ready_set": "ready_set" in w,
        "wave names is_idle": "is_idle" in w,
        "wave names wake_seconds": "wake_seconds" in w,
        "wave names foundry-release-wave": "foundry-release-wave" in w,
        "wave names foundry-capability-preflight.py": "foundry-capability-preflight.py" in w,
        "wave names .foundry/permissions.yaml": ".foundry/permissions.yaml" in w,
        "wave names .foundry/evidence/": ".foundry/evidence/" in w,
    }


def test_command_deck_carries_merge_authority_fork_policy_and_wave_sections():
    text = _read(DECK)
    facts = deck_facts(text)
    assert facts["heading Merge authority"]
    assert facts["heading Fork policy"]
    assert facts["heading Implementing a wave"]
    assert facts["merge names may_land"]
    assert facts["merge names /foundry:merge-when-green"]
    assert facts["merge names --admin"]
    assert facts["fork names foundry_fork_policy.py resolve"]
    assert facts["fork names record-auto-answer"]
    assert facts["fork names .foundry/auto-answers.jsonl"]
    assert facts["fork lists the four always-park classes"]
    assert facts["fork applies only in a command-deck tick"]
    assert facts["fork names each auto-answer in the tick report"]
    assert facts["fork report names the resolved policy and its source"]
    assert facts["wave names ready_set"]
    assert facts["wave names is_idle"]
    assert facts["wave names wake_seconds"]
    assert facts["wave names foundry-release-wave"]
    assert facts["wave names foundry-capability-preflight.py"]
    assert facts["wave names .foundry/permissions.yaml"]
    assert facts["wave names .foundry/evidence/"]
    for banned in ("RESTORED", "WITHDRAWN", "2026-08-13"):
        assert banned not in text, banned
    tick = _read(TICK)
    assert "foundry_fork_policy.py" in tick and " resolve" in tick
    assert "skills/command-deck/SKILL.md" in tick


@pytest.mark.parametrize("title", ["Merge authority", "Fork policy", "Implementing a wave"])
def test_meta_deck_check_fails_when_a_section_is_removed(title):
    full = deck_facts(_read(DECK))
    assert all(full.values()), [k for k, v in full.items() if not v]
    broken = deck_facts(remove_section(_read(DECK), title))
    assert not all(broken.values()), f"removing '## {title}' left every fact true"
    assert not broken[f"heading {title}"]


def test_meta_a_substring_in_the_wrong_section_does_not_satisfy_the_check():
    # `may_land` named only inside the fork section must not count for the merge section.
    text = remove_section(_read(DECK), "Merge authority")
    text += "\n## Merge authority\n\nThe operator merges.\n"
    facts = deck_facts(text)
    assert facts["heading Merge authority"] and "may_land" in text
    assert not facts["merge names may_land"]


# ------------------------------------------------------------------------------ AC-SLN-8
def dispatch_facts(text):
    body = section_body(text, "Implement in the main session")
    b = flat(body)
    return {
        "heading": body is not None,
        "names foundry_authz.is_ready": "foundry_authz.is_ready" in b,
        "names the live-seam walk": "live-seam walk" in b,
        "names UI walk stays authoritative": "UI walk stays authoritative" in b,
        "names native /goal set to done_when": bool(re.search(r"/goal.{0,40}done_when", b)),
        "cites the merge-authority section of the deck skill":
            "Merge authority" in b and "skills/command-deck/SKILL.md" in b,
    }


def test_dispatch_carries_implement_in_main_session_section():
    facts = dispatch_facts(_read("skills/dispatch/SKILL.md"))
    assert facts["heading"]
    assert facts["names foundry_authz.is_ready"]
    assert facts["names the live-seam walk"]
    assert facts["names UI walk stays authoritative"]
    assert facts["names native /goal set to done_when"]
    assert facts["cites the merge-authority section of the deck skill"]


def test_meta_dispatch_check_fails_when_the_section_is_removed():
    text = _read("skills/dispatch/SKILL.md")
    assert all(dispatch_facts(text).values())
    broken = dispatch_facts(remove_section(text, "Implement in the main session"))
    assert not broken["heading"] and not all(broken.values())


# ------------------------------------------------------------------------------ AC-SLN-9
def _statusline(tmp_path, with_state):
    project = tmp_path / "proj"
    (project / ".claude").mkdir(parents=True)
    (project / ".foundry" / "session-mode").mkdir(parents=True)
    sid = "sess-single-lane"
    if with_state:
        (project / ".claude" / "foundry-project.json").write_text(
            json.dumps({"schema_version": 1, "fork_policy": "two-way-auto"}), encoding="utf-8")
        for mode in ("noninteractive", "interactive", "factory"):
            (project / ".foundry" / "session-mode" / f"{sid}-{mode}.json").write_text("{}", encoding="utf-8")
        (project / ".foundry" / "session-mode" / f"{sid}.json").write_text(
            json.dumps({"session_id": sid, "mode": "noninteractive", "fork_policy": "two-way-auto"}),
            encoding="utf-8")
    payload = json.dumps({"session_id": sid, "workspace": {"current_dir": str(project)},
                          "context_window": {"remaining_percentage": 90}})
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(project), CLAUDE_PLUGIN_ROOT=REPO_ROOT)
    p = subprocess.run(["bash", os.path.join(REPO_ROOT, "scripts", "foundry-statusline.sh")],
                       input=payload, capture_output=True, text=True, env=env, timeout=30)
    return p


def test_statusline_prints_no_mode_or_fork_policy(tmp_path):
    forbidden = ("factory", "noninteractive", "interactive", "+auto", "two-way-auto", "⚙️", "⚡", "⏸")
    for with_state in (False, True):
        p = _statusline(tmp_path / str(with_state), with_state)
        assert p.returncode == 0
        assert "tok " in p.stdout, "the line did not render"
        for token in forbidden:
            assert token not in p.stdout, f"{token!r} in {p.stdout!r} (state={with_state})"
    script = _read("scripts/foundry-statusline.sh")
    assert "foundry_session_mode" not in script
    assert "foundry_fork_policy" not in script


# ------------------------------------------------------------------------------ AC-SLN-10
def _reinject(project, cwd=None):
    payload = {"source": "compact", "session_id": "single-lane-session"}
    if cwd:
        payload["cwd"] = str(cwd)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(project), CLAUDE_PLUGIN_ROOT=REPO_ROOT)
    return subprocess.run(["bash", os.path.join(REPO_ROOT, "hooks", "foundry-compact-reinject.sh")],
                          input=json.dumps(payload), capture_output=True, text=True, env=env, timeout=60)


def _release(project, rid):
    d = project / ".foundry" / "releases" / rid
    d.mkdir(parents=True)
    (d / "release.yaml").write_text(
        f"id: {rid}\ndescription: single-lane fixture\nstate: active\natoms:\n"
        "  - id: atom-one\n    spec_ref: specs/features/foundry/f/feat-f.md\n"
        "    contract_ref: specs/features/foundry/f/acceptance-contract.yaml\n    depends_on: []\n",
        encoding="utf-8")


def test_compact_reinject_emits_no_posture_line(tmp_path):
    with_release = tmp_path / "with-release"
    with_release.mkdir()
    _release(with_release, "sl-release")
    p = _reinject(with_release)
    assert p.returncode == 0, p.stderr
    lines = p.stdout.splitlines()
    assert "release: sl-release" in lines, p.stdout
    assert not [ln for ln in lines if ln.startswith("posture:")], p.stdout
    empty = tmp_path / "empty"
    empty.mkdir()
    q = _reinject(empty)
    assert q.returncode == 0, q.stderr
    assert q.stdout == "", q.stdout
    marker = tmp_path / "wt" / ".agent"
    marker.mkdir(parents=True)
    (marker / "assignment.json").write_text(json.dumps({"contract_ref": "specs/x/acceptance-contract.yaml"}),
                                            encoding="utf-8")
    r = _reinject(empty, cwd=tmp_path / "wt")
    assert r.returncode == 0, r.stderr
    assert "active-atom-contract: specs/x/acceptance-contract.yaml" in r.stdout.splitlines()
    assert not [ln for ln in r.stdout.splitlines() if ln.startswith("posture:")]


# ------------------------------------------------------------------------------ AC-SLN-11
REMOVED_TERM_PATTERNS = (
    r"/foundry:mode(?![\w-])",
    r"(?<![\w-])mode-(?:autonomous|interactive)(?![\w-])",
    r"foundry_session_mode",
    r"(?i:(?<![\w-])noninteractive(?![\w-]))",
    r"(?i:(?<![\w-])(?:factory|interactive)[ -](?:mode|posture)s?\b)",
    r"(?i:session[ -]posture)",
    r"(?i:stage[ _-]?mode)",
    r"(?i:default lane)",
    r"(?i:charter[ -]lane[^.\n]{0,60}\bdefault\b)",
)
REMOVED_TERM_RX = re.compile("|".join(REMOVED_TERM_PATTERNS))
EXEMPT_PREFIXES = ("specs/", "tests/", "cli/test/", "test/", ".github/", "context/migrations/")  # migration playbooks name removed terms on purpose
EXEMPT_FILES = ("CHANGELOG.md", "cli/retired-artifacts.json", "docs/how-to/upgrade-from-the-signing-model.md")  # the upgrade guide names removed terms on purpose


def _removed_term_hits(root):
    tracked = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True)
    hits = []
    for rel in tracked.stdout.splitlines():
        if not rel or rel in EXEMPT_FILES or rel.startswith(EXEMPT_PREFIXES):
            continue
        path = os.path.join(root, rel)
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError):
            continue
        for m in REMOVED_TERM_RX.finditer(text):
            hits.append((rel, text.count("\n", 0, m.start()) + 1, m.group(0)))
    return hits


def test_no_removed_term_outside_exempt_set():
    hits = _removed_term_hits(REPO_ROOT)
    assert hits == [], f"{len(hits)} removed-term matches, first 10: {hits[:10]}"


def test_meta_removed_term_search_finds_a_planted_term(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "doc.md").write_text("Use /foundry:mode-autonomous here.\n", encoding="utf-8")
    (tmp_path / "ok.md").write_text("Use /foundry:command-deck here. A mode-less line.\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    assert [h[0] for h in _removed_term_hits(str(tmp_path))] == ["doc.md"]


# ------------------------------------------------------------------------------ AC-SLN-12
def _installer(tmp_path, extra):
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    target = tmp_path / "ws"
    env = dict(os.environ, HOME=str(home))
    env.pop("GH_TOKEN", None)
    env.pop("GITHUB_TOKEN", None)
    p = subprocess.run([NODE, os.path.join(CLI_DIR, "bin", "create-agentic-workspace.mjs"),
                        "--dir", str(target), "--yes", *extra],
                       capture_output=True, text=True, env=env, timeout=60)
    return p, target


def test_installer_has_no_stage_mode(tmp_path):
    p, target = _installer(tmp_path / "a", [])
    assert p.returncode == 0, p.stdout + p.stderr
    claude_md = (target / "CLAUDE.md").read_text(encoding="utf-8")
    headings = [t for _l, t, _b in parse_sections(claude_md)]
    assert not [h for h in headings if h.lower().startswith("stage mode")], headings
    assert "{{STAGE_MODE}}" not in claude_md
    ids = subprocess.run(
        [NODE, "--input-type=module", "-e",
         "import {QUESTION_TABLE} from './src/questions.mjs';"
         "console.log(JSON.stringify(QUESTION_TABLE.map((r)=>r.id)))"],
        cwd=CLI_DIR, capture_output=True, text=True)
    assert ids.returncode == 0, ids.stderr
    assert "stageMode" not in json.loads(ids.stdout)
    refused, target2 = _installer(tmp_path / "b", ["--stage-mode", "lean"])
    assert refused.returncode == 1, refused.stdout + refused.stderr
    assert "--stage-mode" in refused.stdout + refused.stderr
    assert not target2.exists(), "a refused run wrote files"


# ------------------------------------------------------------------------------ AC-SLN-13
def intake_facts(text):
    body = section_body(text, "Spec size")
    b = flat(body)
    return {
        "heading": body is not None,
        "names context/charter-template.md": "context/charter-template.md" in b,
        "names auth": bool(re.search(r"\bauth\b", b)),
        "names secrets": "secrets" in b,
        "names custody": "custody" in b,
        "names production mutation": "production mutation" in b,
        "names cross-repo pin": "cross-repo pin" in b,
        "names mandatory_review": "mandatory_review" in b,
        "both sizes pass spec-review and commit before build":
            bool(re.search(r"Both sizes pass `/foundry:spec-review` and are committed before build", b))
            and "Definition of Ready" in b,
    }


def constitution_facts(text):
    body = section_body(text, "V. One process")
    b = flat(body)
    order = ["Definition of Ready", "build", "merge floor", "certify", "operator sign-off"]
    positions = [b.find(t) for t in order]
    return {
        "heading ## V. One process": any(
            lvl == 2 and t == "V. One process" for lvl, t, _b in parse_sections(text)),
        "names the five steps in order": all(p >= 0 for p in positions) and positions == sorted(positions),
        "no 'mode name>' placeholder": "mode name>" not in text,
        "no 'Zero spec process'": "Zero spec process" not in text,
    }


def charter_facts(text):
    return {
        "names /foundry:spec-review": "/foundry:spec-review" in text,
        "no posture": "posture" not in text.lower(),
        "no **Mode:** field": "**Mode:**" not in text,
    }


def test_intake_spec_size_constitution_one_process_and_charter_template():
    intake = intake_facts(_read("skills/spec-new/SKILL.md"))
    assert intake["heading"]
    assert intake["names context/charter-template.md"]
    assert intake["names auth"]
    assert intake["names secrets"]
    assert intake["names custody"]
    assert intake["names production mutation"]
    assert intake["names cross-repo pin"]
    assert intake["names mandatory_review"]
    assert intake["both sizes pass spec-review and commit before build"]
    const = constitution_facts(_read("context/constitution-template.md"))
    assert const["heading ## V. One process"]
    assert const["names the five steps in order"]
    assert const["no 'mode name>' placeholder"]
    assert const["no 'Zero spec process'"]
    charter = charter_facts(_read("context/charter-template.md"))
    assert charter["names /foundry:spec-review"]
    assert charter["no posture"]
    assert charter["no **Mode:** field"]


def test_meta_intake_and_constitution_checks_fail_when_a_section_is_removed():
    intake = _read("skills/spec-new/SKILL.md")
    assert all(intake_facts(intake).values())
    broken = intake_facts(remove_section(intake, "Spec size"))
    assert not broken["heading"] and not all(broken.values())
    const = _read("context/constitution-template.md")
    assert all(constitution_facts(const).values())
    broken_c = constitution_facts(remove_section(const, "V. One process"))
    assert not broken_c["heading ## V. One process"] and not broken_c["names the five steps in order"]
    swapped = const.replace("build, then the merge floor", "the merge floor, then build")
    assert swapped != const and not constitution_facts(swapped)["names the five steps in order"]


# ------------------------------------------------------------------------------ AC-SLN-14
# Pinned literals. The operator's version-bump commit updates or deletes this test in the same commit.
PINNED = {
    "plugin": "1.28.0",
    "infra": "1.28.0",
    "cli": "0.28.0",
    "ref": "v1.28.0",
    "sha": "e87673bac6e90ebd06307cf7f95e7fee3d5eba32",
}
MANIFESTS = (".claude-plugin/plugin.json", "plugins/foundry-infra/.claude-plugin/plugin.json",
             "cli/package.json", ".claude-plugin/marketplace.json")


def version_violations(root):
    def load(rel):
        with open(os.path.join(root, rel), encoding="utf-8") as fh:
            return json.load(fh)

    bad = []
    if load(MANIFESTS[0])["version"] != PINNED["plugin"]:
        bad.append("plugin version")
    if load(MANIFESTS[1])["version"] != PINNED["infra"]:
        bad.append("foundry-infra version")
    if load(MANIFESTS[2])["version"] != PINNED["cli"]:
        bad.append("cli version")
    plugins = load(MANIFESTS[3])["plugins"]
    if len(plugins) != 2:
        bad.append("marketplace entry count")
    for entry in plugins:
        if entry["version"] != PINNED["plugin"]:
            bad.append(f"{entry['name']} marketplace version")
        if entry["source"]["ref"] != PINNED["ref"]:
            bad.append(f"{entry['name']} marketplace ref")
        if entry["source"]["sha"] != PINNED["sha"]:
            bad.append(f"{entry['name']} marketplace sha")
    return bad


def test_versions_and_marketplace_pins_unchanged():
    assert version_violations(REPO_ROOT) == []


@pytest.mark.parametrize("mutation", ["plugin", "infra", "cli", "market-version", "market-ref", "market-sha"])
def test_meta_version_guard_fails_on_a_perturbed_copy(tmp_path, mutation):
    for rel in MANIFESTS:
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(os.path.join(REPO_ROOT, rel), dst)
    assert version_violations(str(tmp_path)) == [], "the untouched copy must pass"

    def patch(rel, fn):
        p = tmp_path / rel
        doc = json.loads(p.read_text(encoding="utf-8"))
        fn(doc)
        p.write_text(json.dumps(doc), encoding="utf-8")

    if mutation == "plugin":
        patch(MANIFESTS[0], lambda d: d.update(version="9.9.9"))
    elif mutation == "infra":
        patch(MANIFESTS[1], lambda d: d.update(version="9.9.9"))
    elif mutation == "cli":
        patch(MANIFESTS[2], lambda d: d.update(version="9.9.9"))
    elif mutation == "market-version":
        patch(MANIFESTS[3], lambda d: d["plugins"][0].update(version="9.9.9"))
    elif mutation == "market-ref":
        patch(MANIFESTS[3], lambda d: d["plugins"][1]["source"].update(ref="v9.9.9"))
    else:
        patch(MANIFESTS[3], lambda d: d["plugins"][0]["source"].update(sha="0" * 40))
    assert version_violations(str(tmp_path)) != [], f"the guard did not catch '{mutation}'"
