"""feat-foundry-learning-legacy-removal (AC-LLR-1..14): the session-learnings, harvest and distill machinery is gone.

One named test per acceptance criterion, except AC-LLR-11, whose test is in cli/test/retired-artifacts.test.mjs.
Regression guards (sub-assertions that also pass before the change): the Bash-group order check of AC-LLR-2,
the IMPL_SCHEMA `required` check of AC-LLR-4, the `learn-capture` `removed_in` check of AC-LLR-8, the
no-removed-verb case of AC-LLR-12 and the `--selftest` check of AC-LLR-13.
"""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DOCTOR = os.path.join(REPO, "scripts", "foundry-doctor.py")

TARGET_VERSION = "1.24.0"

REMOVED_TOKENS = re.compile(
    r"foundry-session-learnings|foundry-harvest-learnings|foundry-learnings-lib|foundry-learn-capture|"
    r"foundry-distill|retro-capture|session-learnings|session-markers|DISTILL_REPORT|"
    r"FOUNDRY_SESSION_LEARNINGS|capture-return|worker-learnings|\.agent/learnings\.jsonl")

_P = '"${CLAUDE_PLUGIN_ROOT}"/'
# The baseline hook set on main at build time, minus the four learning commands.
# A later atom that changes hooks/hooks.json updates this constant in the same PR.
EXPECTED_HOOKS = {
    ("PreToolUse", "Bash", _P + "hooks/foundry-git-discipline.sh --protected main"),
    ("PreToolUse", "Bash", _P + "hooks/foundry-cloud-cli-exec-guard.sh"),
    ("PreToolUse", "Bash", _P + "hooks/foundry-plugin-scripts-allow.py"),
    ("PreToolUse", "Bash", _P + "hooks/foundry-foreground-wait-warn.py"),
    ("PreToolUse", "Edit|Write|MultiEdit|NotebookEdit", _P + "hooks/foundry-cwd-enforce.sh"),
    ("SessionStart", None, _P + "scripts/foundry-doctor.py --heal"),
    ("SessionStart", None, _P + "scripts/foundry-doctor.py --session-start"),
    ("SessionStart", None, _P + "scripts/foundry-native-todo-discipline.py --session-start"),
    ("SessionStart", "startup|resume|clear|compact", _P + "hooks/foundry-compact-reinject.sh"),
    ("SessionEnd", None, _P + "hooks/foundry-env-reap.sh"),
    ("WorktreeCreate", None, _P + "hooks/foundry-worktree-create.sh"),
    ("WorktreeRemove", None, _P + "hooks/foundry-worktree-remove.sh"),
    ("TaskCreated", None, _P + "hooks/foundry-task-created.py"),
    ("TaskCompleted", None, _P + "hooks/foundry-task-completed.py"),
    ("TeammateIdle", None, _P + "hooks/foundry-teammate-idle.py"),
}


def _read(rel):
    with open(os.path.join(REPO, rel), encoding="utf-8") as fh:
        return fh.read()


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def test_legacy_learning_files_removed():
    gone = ["hooks/foundry-session-learnings.sh", "hooks/foundry-harvest-learnings.sh",
            "hooks/foundry-learnings-lib.sh", "bin/foundry-learn-capture", "scripts/foundry-distill.py",
            "skills/retro-capture", "tests/test_learnings.py"]
    present = [p for p in gone if os.path.lexists(os.path.join(REPO, p))]
    assert not present, present
    tree = ast.parse(_read("tests/test_hooks_guards.py"))
    bad = [n.name for n in ast.walk(tree)
           if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and "harvest" in n.name]
    assert not bad, bad


def test_hooks_json_has_no_learning_hooks_and_no_empty_lists():
    doc = json.loads(_read("hooks/hooks.json"))
    triples = set()
    for event, groups in doc["hooks"].items():
        assert groups, f"empty event array: {event}"
        for g in groups:
            assert g["hooks"], f"empty hooks list in {event}"
            for h in g["hooks"]:
                triples.add((event, g.get("matcher"), h["command"]))
                assert not REMOVED_TOKENS.search(h["command"]), h["command"]
    assert triples == EXPECTED_HOOKS, (triples ^ EXPECTED_HOOKS)
    bash = [g for g in doc["hooks"]["PreToolUse"] if g.get("matcher") == "Bash"]
    assert len(bash) == 1
    cmds = [h["command"] for h in bash[0]["hooks"]]
    idx = [next(i for i, c in enumerate(cmds) if name in c)
           for name in ("foundry-git-discipline.sh", "foundry-cloud-cli-exec-guard.sh",
                        "foundry-plugin-scripts-allow.py")]
    assert idx == sorted(idx) and len(set(idx)) == 3, idx


def test_retro_verb_present_without_legacy_references():
    text = _read("skills/retro/SKILL.md")
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert m, "no frontmatter"
    name = next((ln.split(":", 1)[1].strip().strip("\"'") for ln in m.group(1).splitlines()
                 if ln.startswith("name:")), None)
    assert name == "retro"
    hit = REMOVED_TOKENS.search(text)
    assert not hit, hit and hit.group(0)


def _impl_schema_required(js):
    start = js.index("const IMPL_SCHEMA")
    seg = js[start:]
    m = re.search(r"required:\s*\[([^\]]*)\]", seg)
    assert m
    return re.findall(r"'([^']*)'", m.group(1))


def test_worker_return_has_no_learnings_field():
    dispatch = _read("skills/dispatch/SKILL.md")
    assert not re.search(r"\blearnings\b", dispatch)
    assert "learning records" not in dispatch
    assert "retro buffer" not in dispatch
    js = _read("workflows/release-wave.js")
    assert not re.search(r"\blearnings\b", js)
    assert _impl_schema_required(js) == ["branch", "files_touched", "status"]


def _rule_values(doc):
    for d in _walk(doc):
        for k in ("rule", "script"):
            if isinstance(d.get(k), str):
                yield d[k]


def test_permission_floor_has_no_distill_row():
    floor = json.loads(_read("cli/permission-floor.json"))
    assert not [v for v in _rule_values(floor) if "foundry-distill.py" in v]
    with open(os.path.join(REPO, "cli", "permission-floor.json"), "rb") as a, \
            open(os.path.join(REPO, "docs", "permission-floor.json"), "rb") as b:
        assert a.read() == b.read()
    corpus = json.loads(_read("tests/fixtures/floor-drift-corpus.json"))
    bad = [v for v in _rule_values(corpus) if "foundry-distill.py" in v]
    assert not bad, bad


def test_help_catalogue_has_no_retro_capture():
    spec = importlib.util.spec_from_file_location("foundry_index_mod", os.path.join(REPO, "scripts", "foundry-index.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["foundry_index_mod"] = mod
    spec.loader.exec_module(mod)
    assert "retro-capture" not in mod._SDLC_MAP
    assert mod.sdlc_step("retro") == "learn"


_EXCLUDED = re.compile(r"^(CHANGELOG\.md|docs/how-to/upgrade-from-the-signing-model\.md|context/migrations/|cli/retired-artifacts\.json|tests/|cli/test/|cli-update/test/|plugins/[^/]*/tests/)")


def _scan(root, files):
    hits = []
    for rel in files:
        if _EXCLUDED.match(rel):
            continue
        path = os.path.join(root, rel)
        if not os.path.isfile(path) or os.path.islink(path):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        except UnicodeDecodeError:
            continue
        for n, line in enumerate(lines, 1):
            for m in REMOVED_TOKENS.finditer(line):
                hits.append(f"{rel}:{n}: {m.group(0)}")
    return hits


def _ls_files(root):
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def test_no_shipped_file_names_legacy_learning_machinery(tmp_path):
    files = _ls_files(REPO)
    hits = _scan(REPO, files)
    assert not hits, "\n".join(hits)
    # meta: the scan is not vacuous. A copy of one shipped file with one added line gives exactly one hit.
    rel = "docs/architecture.md"
    dst = tmp_path / rel
    dst.parent.mkdir(parents=True)
    shutil.copy(os.path.join(REPO, rel), dst)
    with open(dst, "a", encoding="utf-8") as fh:
        fh.write("\nSee /foundry:retro-capture for details.\n")
    got = _scan(str(tmp_path), [rel])
    assert len(got) == 1 and got[0].endswith(": retro-capture"), got


def _catalogue():
    return json.loads(_read("cli/retired-artifacts.json"))


def test_retired_verbs_name_retro_capture():
    assert re.search(r"^## v" + re.escape(TARGET_VERSION), _read("CHANGELOG.md"), re.M)
    names = _catalogue()["retired_verbs"]["names"]
    rc = [e for e in names if e["name"] == "retro-capture"]
    assert len(rc) == 1
    assert rc[0]["removed_in"] == TARGET_VERSION and rc[0]["use"] == "/foundry:retro"
    lc = [e for e in names if e["name"] == "learn-capture"]
    assert len(lc) == 1 and lc[0]["use"] == "/foundry:retro"
    assert lc[0]["removed_in"] == "1.21.0"  # regression guard
    assert not [e for e in names if "/foundry:retro-capture" in e["use"]]


def test_retired_entries_name_learning_dirs():
    entries = _catalogue()["entries"]
    for path in (".foundry/session-learnings", ".foundry/session-markers"):
        rows = [e for e in entries if e["path"] == path]
        assert len(rows) == 1, path
        assert rows[0]["kind"] == "dir"
        assert rows[0]["retired_in"] == TARGET_VERSION
        assert rows[0]["reason"].strip()
    old = [e for e in entries if e["path"] == ".claude/session-learnings"]
    assert len(old) == 1
    assert not re.search(r"\.foundry/session-learnings", old[0]["reason"])


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    (ws / ".claude").mkdir(parents=True)
    (ws / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    return ws


def _doctor_out(ws):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(ws))
    return subprocess.run([sys.executable, DOCTOR], capture_output=True, text=True, env=env, cwd=str(ws)).stdout


def _digests(ws):
    out = {}
    for dp, _dn, fns in os.walk(ws):
        for fn in fns:
            p = os.path.join(dp, fn)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, ws)] = hashlib.sha256(fh.read()).hexdigest()
    return out


def test_doctor_reports_learning_dirs_as_advisory(tmp_path):
    ws = _workspace(tmp_path)
    for d in ("session-learnings", "session-markers"):
        (ws / ".foundry" / d).mkdir(parents=True)
        (ws / ".foundry" / d / "record.jsonl").write_text('{"a": 1}\n', encoding="utf-8")
    before = _digests(ws)
    out = _doctor_out(ws)
    lines = [ln for ln in out.splitlines() if "retired-artifacts:" in ln]
    assert len(lines) == 1, out
    assert "[adv ]" in lines[0]
    assert ".foundry/session-learnings" in lines[0] and ".foundry/session-markers" in lines[0], lines[0]
    assert _digests(ws) == before


def test_doctor_names_retro_capture_as_removed_verb(tmp_path):
    ws = _workspace(tmp_path)
    (ws / "CLAUDE.md").write_text("Run /foundry:retro-capture after each session.\n", encoding="utf-8")
    lines = [ln for ln in _doctor_out(ws).splitlines() if "retired-verb:" in ln]
    assert len(lines) == 1, lines
    assert "CLAUDE.md" in lines[0] and "retro-capture" in lines[0] and "/foundry:retro" in lines[0]
    (ws / "CLAUDE.md").write_text("Run /foundry:retro after each release.\n", encoding="utf-8")
    assert not [ln for ln in _doctor_out(ws).splitlines() if "retired-verb:" in ln]  # regression guard


def _git(*args, cwd):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false", *args],
                   cwd=cwd, check=True, capture_output=True)


def test_work_isolation_cleanup_without_harvest(tmp_path):
    hook = os.path.join(REPO, "hooks", "foundry-work-isolation.sh")
    wtbin = os.path.join(REPO, "scripts", "foundry-wt")
    ws = tmp_path / "ws"
    (ws / ".claude").mkdir(parents=True)
    (ws / ".foundry").mkdir()
    app = ws / "app"
    app.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=app, check=True)
    _git("commit", "-q", "--allow-empty", "-m", "init", cwd=app)
    (ws / ".claude" / "foundry-project.json").write_text(
        '{ "schema_version":1, "repos": { "app": { "path": "app" } } }\n', encoding="utf-8")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(ws))
    claim = subprocess.run([wtbin, "claim", "app", "t-merged", "--as=platform-engineer"], env=env,
                           capture_output=True, text=True)
    wt = ws / ".worktrees" / "app" / "platform-engineer" / "t-merged"
    assert wt.is_dir(), claim.stdout + claim.stderr
    (wt / ".agent").mkdir()
    (wt / ".agent" / "learnings.jsonl").write_text('{"k": "v"}\n', encoding="utf-8")
    _git("add", "-A", cwd=wt)
    _git("commit", "-q", "-m", "sidecar", cwd=wt)
    _git("merge", "-q", "--ff-only", "platform-engineer/t-merged", cwd=app)
    p = subprocess.run(["bash", hook, "cleanup", "app", "platform-engineer/t-merged"], env=env,
                       capture_output=True, text=True)
    assert not wt.exists(), p.stdout + p.stderr
    branches = subprocess.run(["git", "branch", "--list", "platform-engineer/t-merged"], cwd=app,
                              capture_output=True, text=True).stdout
    assert branches.strip() == "", branches
    assert not (ws / ".foundry" / "session-learnings").exists()
    st = subprocess.run(["bash", hook, "--selftest"], capture_output=True, text=True)
    assert "FOUNDRY-WORK-ISOLATION-SELFTEST-GREEN" in st.stdout, st.stdout + st.stderr


def test_teardown_prose_has_no_harvest_or_learnings():
    for rel in ("skills/work-isolation/SKILL.md", "context/branch-discipline.md", "hooks/foundry-work-isolation.sh"):
        text = _read(rel)
        assert not re.search(r"\blearnings\b", text), rel
        assert not re.search(r"harvest", text, re.I), rel
