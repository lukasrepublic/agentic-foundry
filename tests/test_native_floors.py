"""Native floors: a Claude Code version floor and fail-closed guard hooks.

Spec: specs/features/foundry/native-replacement/adopt-native-floors/feat-foundry-adopt-native-floors.md
(AC-ANF-1 .. AC-ANF-13). The tests assert on computed results: parsed JSON, the exit codes and the
wall times of the real guard scripts, and the text of the shipped docs.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

import pytest
import yaml

from conftest import REPO_ROOT, load_module

PLUGIN_JSON = os.path.join(REPO_ROOT, ".claude-plugin", "plugin.json")
HOOKS_JSON = os.path.join(REPO_ROOT, "hooks", "hooks.json")
HOOKS_DIR = os.path.join(REPO_ROOT, "hooks")

fc = load_module("scripts/foundry_contract.py", "foundry_contract")


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def canon_sha(obj) -> str:
    """sha256 of the canonical parsed form: sorted keys, no spaces, ASCII."""
    text = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_sha(path) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def vtuple(s: str):
    return tuple(int(x) for x in s.split("."))


# ------------------------------------------------------------------ pinned facts

# The feature table of the spec (Design 1). A row's minimum is None when no minimum is documented
# above 2.1.33. Keys are (kind, name).
FEATURE_TABLE = {
    ("event", "TeammateIdle"): "2.1.33",
    ("event", "TaskCompleted"): "2.1.33",
    ("event", "WorktreeCreate"): "2.1.50",
    ("event", "WorktreeRemove"): "2.1.50",
    ("event", "TaskCreated"): "2.1.84",
    ("event", "PreToolUse"): None,
    ("event", "SessionStart"): None,
    ("event", "SessionEnd"): None,
    ("hook_field", "onFailure"): "2.1.295",
    ("hook_field", "type"): None,
    ("hook_field", "command"): None,
    ("hook_field", "timeout"): None,
    ("group_key", "matcher"): None,
    ("group_key", "hooks"): None,
    ("hooks_file_key", "//"): None,
    ("hooks_file_key", "hooks"): None,
    ("manifest_key", "engines"): "2.1.323",
    ("manifest_key", "name"): None,
    ("manifest_key", "displayName"): None,
    ("manifest_key", "version"): None,
    ("manifest_key", "description"): None,
    ("manifest_key", "author"): None,
    ("manifest_key", "homepage"): None,
    ("manifest_key", "repository"): None,
    ("manifest_key", "license"): None,
    ("manifest_key", "keywords"): None,
    ("manifest_key", "skills"): None,
    ("manifest_key", "agents"): None,
}

FLOOR = "2.1.323"

# sha256 of the canonical parsed form of the 1.29.0 manifest (before `engines`).
PLUGIN_JSON_BASE_SHA = "8ce5a88d086f8f40e416e99f3ec964f5f00cb750e06e68e9efb6dbbe51c33b06"
# sha256 of the canonical parsed form of the 1.29.0 hooks.json, without the top-level "//" text.
HOOKS_JSON_BASE_SHA = "51d0dba11e5758cbec025fe2ac910008b968d33af669440b2180893a4a8c9882"
GIT_DISCIPLINE_SHA_1_29_0 = "66072f2713662f8070f0dcbbdb226b2c7285128c5d4113cc22ef4544902ab234"

# Every file under hooks/ other than hooks.json: pinned bytes (sha256) of the 1.29.0 tag.
HOOK_FILE_SHA = {
    "foundry-cloud-cli-exec-guard.sh": "fe32b22ecc7f5f71554dc8792eb0961a5563fbe025ff63ffb2496f23df2be307",
    "foundry-compact-reinject.sh": "c80846defc8af1294388ee27d6580daa940550b37d65a668702c0ccd6ea02219",
    "foundry-cwd-enforce.sh": "d68bb313978b95977acae8e1e1475789ea86266205cacd66192ea534652e8275",
    "foundry-env-reap.sh": "94926ea6a5cc6f4c0e5fe503f6d5fc0c09a3e64572b76d1cd075ccd0685872af",
    "foundry-foreground-wait-warn.py": "7e1a8d3db7e2adb6891042dd928258fdffb86636664d326246cbf80142a7e0ae",
    "foundry-git-discipline.sh": GIT_DISCIPLINE_SHA_1_29_0,
    "foundry-plugin-scripts-allow.py": "4fa635d624f764ea194ca3f639a5ebb3833bc981a67206bcb2c99fde1c5ba047",
    "foundry-task-completed.py": "13ae8d9eedbe69e3f9d1a409f2b19724df0c2ec5edabdf2b146203058273ab08",
    "foundry-task-created.py": "497b6fc766d214d0b328bf17dbcc7c02d9d9e3adfea0b66db8f546675af15376",
    "foundry-teammate-idle.py": "8f1129bf87a19f324228a4c31dbc1df6bda2f7fb718b06fa1fbab0269467b609",
    "foundry-work-isolation.sh": "4c64e7356cc024fa11e818a5e7166e8ab40eb417e7b9ca1d8276513566aa61ba",
    "foundry-worktree-create.sh": "18a5aee24355cdec4852cc398b2192062773be6c22be4271d4c3bd45d4a540ae",
    "foundry-worktree-remove.sh": "e7fe50dd1285429e28f547b46a8ecff119f95c6a26855a4aebf3f49363a08468",
}

# The class table (Design 2). Key: the command with the plugin-root prefix removed.
# Value: (event, class, expected onFailure or None for unset).
GUARD, ADVISORY_CONTINUE, UNSET = "guard", "advisory-continue", "unset"
CLASS_TABLE = {
    "hooks/foundry-git-discipline.sh --protected main": ("PreToolUse", GUARD, "block"),
    "hooks/foundry-cloud-cli-exec-guard.sh": ("PreToolUse", GUARD, "block"),
    "hooks/foundry-cwd-enforce.sh": ("PreToolUse", GUARD, "block"),
    "hooks/foundry-task-created.py": ("TaskCreated", GUARD, "block"),
    "hooks/foundry-plugin-scripts-allow.py": ("PreToolUse", ADVISORY_CONTINUE, "continue"),
    "hooks/foundry-foreground-wait-warn.py": ("PreToolUse", ADVISORY_CONTINUE, "continue"),
    "scripts/foundry-doctor.py --heal": ("SessionStart", UNSET, None),
    "scripts/foundry-doctor.py --session-start": ("SessionStart", UNSET, None),
    "scripts/foundry-native-todo-discipline.py --session-start": ("SessionStart", UNSET, None),
    "hooks/foundry-compact-reinject.sh": ("SessionStart", UNSET, None),
    "hooks/foundry-env-reap.sh": ("SessionEnd", UNSET, None),
    "hooks/foundry-worktree-create.sh": ("WorktreeCreate", UNSET, None),
    "hooks/foundry-worktree-remove.sh": ("WorktreeRemove", UNSET, None),
    "hooks/foundry-task-completed.py": ("TaskCompleted", UNSET, None),
    "hooks/foundry-teammate-idle.py": ("TeammateIdle", UNSET, None),
}
GUARD_KEYS = [k for k, v in CLASS_TABLE.items() if v[1] == GUARD]
GUARD_IDS = {k: k.split("/")[1].split(" ")[0] for k in GUARD_KEYS}
ADVISORY_KEYS = [k for k, v in CLASS_TABLE.items() if v[1] == ADVISORY_CONTINUE]


def command_key(command: str) -> str:
    """The command with the quoted ${CLAUDE_PLUGIN_ROOT} prefix removed."""
    return command.replace('"${CLAUDE_PLUGIN_ROOT}"/', "", 1)


def hook_objects(cfg):
    """Yield (event, group, hook object) for every hook of a parsed hooks.json."""
    for event, groups in cfg["hooks"].items():
        for group in groups:
            for obj in group["hooks"]:
                yield event, group, obj


def hook_by_key(cfg, key):
    found = [(e, g, o) for e, g, o in hook_objects(cfg) if command_key(o["command"]) == key]
    assert len(found) == 1, f"expected one hook object for {key!r}, found {len(found)}"
    return found[0]


# ------------------------------------------------------------------ AC-ANF-1, AC-ANF-2 helpers

RANGE_SHAPE = re.compile(r"^(?:>=|>|<=|<|\^|~|=)?\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")


def engines_problem(manifest) -> "str | None":
    """Return a reason when the engines block breaks AC-ANF-1, else None."""
    eng = manifest.get("engines")
    if not isinstance(eng, dict):
        return "engines missing or not an object"
    if set(eng) != {"claude-code"}:
        return f"engines keys are {sorted(eng)}, not exactly ['claude-code']"
    val = eng["claude-code"]
    if not isinstance(val, str) or not RANGE_SHAPE.match(val):
        return f"engines.claude-code {val!r} is not a semver range"
    if val != ">=" + FLOOR:
        return f"engines.claude-code is {val!r}, the pinned floor is '>={FLOOR}'"
    return None


def range_floor(rng: str):
    """Lowest admitted version of a lower-bound-only range, else None (an upper bound or other shape)."""
    m = re.match(r"^>=(\d+\.\d+\.\d+)$", rng)
    return vtuple(m.group(1)) if m else None


def table_max(table):
    return max(vtuple(v) for v in table.values() if v)


def uncovered_features(manifest, hooks_cfg, table):
    """Every event, field and key the two files use that has no row in the table."""
    used = set()
    for k in manifest:
        used.add(("manifest_key", k))
    for k in hooks_cfg:
        used.add(("hooks_file_key", k))
    for event, group, obj in hook_objects(hooks_cfg):
        used.add(("event", event))
        for k in group:
            used.add(("group_key", k))
        for k in obj:
            used.add(("hook_field", k))
    return sorted(used - set(table))


class TestEnginesShape:
    def test_engines_is_the_pinned_floor(self):
        assert engines_problem(_load(PLUGIN_JSON)) is None

    def test_value_has_semver_range_shape(self):
        val = _load(PLUGIN_JSON)["engines"]["claude-code"]
        assert RANGE_SHAPE.match(val), val

    @pytest.mark.parametrize("bad", ["latest", ">=2.1", ">=2.1.x", "", ">=2.1.323 <3", 2.1])
    def test_control_malformed_value_is_refused(self, bad):
        m = {"engines": {"claude-code": bad}}
        assert engines_problem(m) is not None

    def test_control_second_key_and_missing_key_are_refused(self):
        assert engines_problem({"engines": {"claude-code": ">=" + FLOOR, "node": ">=20"}}) is not None
        assert engines_problem({"engines": {"vscode": ">=" + FLOOR}}) is not None
        assert engines_problem({}) is not None
        assert engines_problem({"engines": {"claude-code": ">=2.1.300"}}) is not None


class TestFloorCoversFeatures:
    def test_lowest_admitted_version_is_the_highest_table_row(self):
        rng = _load(PLUGIN_JSON)["engines"]["claude-code"]
        lowest = range_floor(rng)
        assert lowest is not None, f"{rng!r} is not a lower-bound-only range (no upper bound allowed)"
        assert lowest == table_max(FEATURE_TABLE) == vtuple(FLOOR)

    def test_every_event_field_and_key_in_use_has_a_row(self):
        missing = uncovered_features(_load(PLUGIN_JSON), _load(HOOKS_JSON), FEATURE_TABLE)
        assert missing == [], f"no feature-table row for {missing}"

    def test_control_row_above_the_floor_fails(self):
        table = dict(FEATURE_TABLE)
        table[("event", "TaskCreated")] = "2.1.400"
        assert table_max(table) != range_floor(_load(PLUGIN_JSON)["engines"]["claude-code"])

    def test_control_unknown_key_without_row_is_reported(self):
        m = dict(_load(PLUGIN_JSON))
        m["brandNewKey"] = 1
        assert ("manifest_key", "brandNewKey") in uncovered_features(m, _load(HOOKS_JSON), FEATURE_TABLE)

    def test_control_range_with_upper_bound_is_refused(self):
        assert range_floor(">=2.1.323 <3.0.0") is None
        assert range_floor("<3.0.0") is None


class TestManifestOtherwiseUnchanged:
    def test_equal_to_base_apart_from_engines(self):
        m = _load(PLUGIN_JSON)
        assert "engines" in m
        m.pop("engines")
        assert canon_sha(m) == PLUGIN_JSON_BASE_SHA

    def test_one_valid_json_object(self):
        with open(PLUGIN_JSON, encoding="utf-8") as fh:
            text = fh.read()
        obj = json.loads(text)
        assert isinstance(obj, dict)
        # json.loads accepts one document only; trailing text would have raised.
        assert text.strip().endswith("}")


# ------------------------------------------------------------------ AC-ANF-4

def _claude_version():
    exe = shutil.which("claude")
    if not exe:
        return None, None
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=60).stdout
    except Exception:
        return exe, None
    m = re.search(r"(\d+\.\d+\.\d+)", out)
    return exe, (vtuple(m.group(1)) if m else None)


class TestPluginValidateStrict:
    def test_claude_plugin_validate_strict_is_clean(self):
        exe, ver = _claude_version()
        if exe is None:
            pytest.skip("claude binary absent: AC-ANF-4 is checked on a machine that has it")
        if ver is None or ver < vtuple(FLOOR):
            pytest.skip(f"claude binary older than {FLOOR} ({ver}): cannot check the engines key")
        p = subprocess.run([exe, "plugin", "validate", "--strict", REPO_ROOT],
                           capture_output=True, text=True, timeout=300)
        out = p.stdout + p.stderr
        assert p.returncode == 0, out
        assert "Validation passed" in out, out
        # The only warning the validator prints on the 1.29.0 base too is ICON_MISSING, from its plugin
        # directory catalog subset ("do not change the result"); it is about the listing icon, not the
        # manifest or hooks.json. Any other warning code, any failure mark or an unrecognized key fails.
        assert "\u2718" not in out and "Unrecognized" not in out, out
        codes = set(re.findall(r"\(([A-Z][A-Z_]+)\)", out))
        assert codes <= {"ICON_MISSING"}, f"validator warning codes: {sorted(codes)}\n{out}"


# ------------------------------------------------------------------ AC-ANF-5, 6, 7

def guard_problem(cfg, key):
    """Reason the hook object for `key` is not a fail-closed guard with a 30 second timeout, else None."""
    try:
        _e, _g, obj = hook_by_key(cfg, key)
    except AssertionError as exc:
        return str(exc)
    if obj.get("onFailure") != "block":
        return "onFailure is not 'block' on the hook object"
    if obj.get("timeout") != 30 or type(obj.get("timeout")) is not int:
        return "timeout is not the integer 30 on the hook object"
    return None


class TestGuardsFailClosed:
    @pytest.mark.parametrize("key", GUARD_KEYS)
    def test_guard_hook_object_sets_onfailure_block(self, key):
        assert guard_problem(_load(HOOKS_JSON), key) is None

    def test_control_object_without_the_key_fails(self):
        cfg = _load(HOOKS_JSON)
        _e, _g, obj = hook_by_key(cfg, GUARD_KEYS[0])
        obj.pop("onFailure", None)
        assert guard_problem(cfg, GUARD_KEYS[0]) is not None

    def test_control_key_on_the_matcher_group_does_not_pass(self):
        cfg = _load(HOOKS_JSON)
        key = GUARD_KEYS[0]
        _e, group, obj = hook_by_key(cfg, key)
        obj.pop("onFailure", None)
        group["onFailure"] = "block"
        assert guard_problem(cfg, key) is not None

    def test_every_guard_is_in_a_pinned_event(self):
        cfg = _load(HOOKS_JSON)
        for key in GUARD_KEYS:
            assert hook_by_key(cfg, key)[0] == CLASS_TABLE[key][0]


class TestGuardTimeouts:
    @pytest.mark.parametrize("key", GUARD_KEYS)
    def test_guard_timeout_is_integer_30(self, key):
        _e, _g, obj = hook_by_key(_load(HOOKS_JSON), key)
        assert obj.get("timeout") == 30
        assert type(obj["timeout"]) is int

    @pytest.mark.parametrize("key", GUARD_KEYS)
    def test_slowest_of_five_runs_per_fixture_is_at_most_10_seconds(self, key, guard_cases):
        slowest = 0.0
        for case in guard_cases[GUARD_IDS[key]].values():
            for _ in range(5):
                t0 = time.monotonic()
                run_case(case)
                slowest = max(slowest, time.monotonic() - t0)
        assert slowest <= 10.0, f"{key}: slowest run {slowest:.2f}s"

    def test_control_timeout_other_than_30_is_seen(self):
        cfg = _load(HOOKS_JSON)
        _e, _g, obj = hook_by_key(cfg, GUARD_KEYS[0])
        obj["timeout"] = 600
        assert guard_problem(cfg, GUARD_KEYS[0]) is not None


class TestAdvisoryStaysOpen:
    @pytest.mark.parametrize("key", ADVISORY_KEYS)
    def test_advisory_hook_sets_continue(self, key):
        _e, _g, obj = hook_by_key(_load(HOOKS_JSON), key)
        assert obj.get("onFailure") == "continue"

    def test_no_other_hook_sets_onfailure(self):
        for _e, _g, obj in hook_objects(_load(HOOKS_JSON)):
            key = command_key(obj["command"])
            expected = CLASS_TABLE[key][2]
            assert obj.get("onFailure") == expected, key

    def test_every_hook_is_in_the_pinned_class_table(self):
        cfg = _load(HOOKS_JSON)
        keys = [command_key(o["command"]) for _e, _g, o in hook_objects(cfg)]
        assert sorted(keys) == sorted(CLASS_TABLE), "a hook was added, removed or renamed without a class decision"
        for e, _g, o in hook_objects(cfg):
            assert CLASS_TABLE[command_key(o["command"])][0] == e

    def test_task_completed_and_teammate_idle_get_no_key(self):
        cfg = _load(HOOKS_JSON)
        for key in ("hooks/foundry-task-completed.py", "hooks/foundry-teammate-idle.py"):
            assert "onFailure" not in hook_by_key(cfg, key)[2]


# ------------------------------------------------------------------ AC-ANF-8

def stripped_of_new_keys(cfg):
    """hooks.json without the top-level "//" text, the onFailure keys and the guard timeouts."""
    cfg = json.loads(json.dumps(cfg))
    cfg.pop("//", None)
    for _e, _g, obj in hook_objects(cfg):
        key = command_key(obj["command"])
        cls = CLASS_TABLE[key][1]
        if cls in (GUARD, ADVISORY_CONTINUE):
            obj.pop("onFailure", None)
        if cls == GUARD:
            obj.pop("timeout", None)
    return cfg


class TestNothingElseChanged:
    def test_hooks_json_equals_the_1_29_0_baseline_apart_from_the_new_keys(self):
        assert canon_sha(stripped_of_new_keys(_load(HOOKS_JSON))) == HOOKS_JSON_BASE_SHA

    def test_foreground_wait_warn_keeps_timeout_5(self):
        assert hook_by_key(_load(HOOKS_JSON), "hooks/foundry-foreground-wait-warn.py")[2]["timeout"] == 5

    def test_only_the_guards_and_foreground_warn_have_a_timeout(self):
        for _e, _g, obj in hook_objects(_load(HOOKS_JSON)):
            key = command_key(obj["command"])
            if key in GUARD_KEYS or key == "hooks/foundry-foreground-wait-warn.py":
                assert "timeout" in obj
            else:
                assert "timeout" not in obj, key

    def test_control_a_removed_hook_changes_the_hash(self):
        cfg = _load(HOOKS_JSON)
        cfg["hooks"]["TeammateIdle"] = []
        assert canon_sha(stripped_of_new_keys(cfg)) != HOOKS_JSON_BASE_SHA

    def test_hooks_dir_has_no_new_or_missing_file(self):
        names = sorted(n for n in os.listdir(HOOKS_DIR) if n != "hooks.json")
        assert names == sorted(HOOK_FILE_SHA)

    @pytest.mark.parametrize("name", sorted(HOOK_FILE_SHA))
    def test_hook_file_is_byte_identical_to_1_29_0(self, name):
        assert file_sha(os.path.join(HOOKS_DIR, name)) == HOOK_FILE_SHA[name]


# ------------------------------------------------------------------ AC-ANF-9, 10: run the real guards

class Case:
    def __init__(self, argv, stdin, cwd, env=None):
        self.argv, self.stdin, self.cwd, self.env = argv, stdin, cwd, env or {}


def run_case(case):
    env = dict(os.environ)
    env.pop("CLAUDE_PROJECT_DIR", None)
    env.update(case.env)
    return subprocess.run(case.argv, input=case.stdin, capture_output=True, text=True,
                          cwd=case.cwd, env=env, timeout=60)


def _git(cwd, *args):
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r


def _init_repo(path, branch="main"):
    os.makedirs(path, exist_ok=True)
    _git(path, "init", "-q", "-b", branch)
    _git(path, "config", "user.email", "native-floors@example.com")
    _git(path, "config", "user.name", "Native Floors Test")
    with open(os.path.join(path, "README.md"), "w", encoding="utf-8") as fh:
        fh.write("fixture\n")
    _git(path, "add", "README.md")
    _git(path, "commit", "-q", "-m", "init")


def _ready_atom(project, release, atom, ac="AC-NF-1"):
    spec_dir = os.path.join(project, ".foundry", "releases", release, "specs", atom)
    os.makedirs(spec_dir, exist_ok=True)
    spec = os.path.join(spec_dir, "feat-fixture.md")
    with open(spec, "w", encoding="utf-8") as fh:
        fh.write("# Fixture\n\n<!-- normative -->\n"
                 f"- **{ac}** (Requirement): the fixture behaves.\n<!-- /normative -->\n")
    contract = os.path.join(spec_dir, "acceptance-contract.yaml")
    doc = {"spec_ref": os.path.relpath(spec, project), "spec_sha256": fc.spec_sha256(spec),
           "scope": {"allowed_paths": ["dummy/**"]},
           "checkpoints": [{"ac_id": ac, "surface": "file:dummy.md", "locator": "x",
                            "expect": {"op": "matches", "value": "x", "baseline": "pre-change"}}]}
    with open(contract, "w", encoding="utf-8") as fh:
        yaml.safe_dump(doc, fh, sort_keys=False)
    return os.path.relpath(spec, project), os.path.relpath(contract, project), spec, contract


def _write_release(project, release, atoms):
    d = os.path.join(project, ".foundry", "releases", release)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "release.yaml"), "w", encoding="utf-8") as fh:
        yaml.safe_dump({"id": release, "description": "fixture", "state": "active", "atoms": atoms}, fh,
                       sort_keys=False)


def _bash_payload(cmd, cwd):
    return json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                       "tool_input": {"command": cmd}, "cwd": cwd})


def _edit_payload(path, cwd):
    return json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Edit",
                       "tool_input": {"file_path": path, "old_string": "a", "new_string": "b"}, "cwd": cwd})


def _hook(name):
    return os.path.join(HOOKS_DIR, name)


GD, CC, CW, TC = ("foundry-git-discipline.sh", "foundry-cloud-cli-exec-guard.sh",
                  "foundry-cwd-enforce.sh", "foundry-task-created.py")

BENIGN_IDS = {
    GD: ["read-only", "git-status", "feature-push", "force-with-lease", "outside-repo"],
    CC: ["read-only", "git-status"],
    CW: ["main-checkout-edit", "own-worktree-edit"],
    TC: ["non-atom-subject", "ready-atom"],
}
REFUSED_IDS = {
    GD: ["force-push-main", "admin-merge"],
    CC: ["guarded-cli-with-wrapper"],
    CW: ["write-into-other-checkout"],
    TC: ["atom-not-ready"],
}


@pytest.fixture(scope="module")
def guard_cases(tmp_path_factory):
    root = str(tmp_path_factory.mktemp("native-floors"))
    cases = {GD: {}, CC: {}, CW: {}, TC: {}}

    # git-discipline
    repo = os.path.join(root, "gd-repo")
    _init_repo(repo)
    _git(repo, "checkout", "-q", "-b", "feature/x")
    nogit = os.path.join(root, "not-a-repo")
    os.makedirs(nogit)
    gd = ["bash", _hook(GD), "--protected", "main"]
    for cid, cmd, cwd in [
        ("read-only", "ls -la", repo),
        ("git-status", "git status", repo),
        ("feature-push", "git push origin feature/x", repo),
        ("force-with-lease", "git push --force-with-lease origin feature/x", repo),
        ("outside-repo", "git status", nogit),
        ("force-push-main", "git push --force origin main", repo),
        ("admin-merge", "gh pr merge 5 --admin", repo),
    ]:
        cases[GD][cid] = Case(gd, _bash_payload(cmd, cwd), cwd)

    # cloud-cli exec guard: no wrapper for the benign two; a wrapper for the refused one
    bare = os.path.join(root, "cc-bare")
    os.makedirs(bare)
    wired = os.path.join(root, "cc-wired")
    os.makedirs(os.path.join(wired, ".claude"))
    with open(os.path.join(wired, ".claude", "foundry-project.json"), "w", encoding="utf-8") as fh:
        json.dump({"cloud_cli_exec_guard": {"wrapper": "/opt/guarded-wrapper",
                                            "guarded_tools": ["kubectl", "aws"]}}, fh)
    cc = ["bash", _hook(CC)]
    cases[CC]["read-only"] = Case(cc, _bash_payload("ls -la", bare), bare, {"CLAUDE_PROJECT_DIR": bare})
    cases[CC]["git-status"] = Case(cc, _bash_payload("git status", bare), bare, {"CLAUDE_PROJECT_DIR": bare})
    cases[CC]["guarded-cli-with-wrapper"] = Case(
        cc, _bash_payload("kubectl get pods", wired), wired, {"CLAUDE_PROJECT_DIR": wired})

    # cwd-enforce: a main checkout and a linked worktree of the same repository
    main = os.path.join(root, "cw-main")
    _init_repo(main)
    wt = os.path.join(root, "cw-wt")
    _git(main, "worktree", "add", "-q", "-b", "work/x", wt)
    cw = ["bash", _hook(CW)]
    cases[CW]["main-checkout-edit"] = Case(cw, _edit_payload(os.path.join(main, "README.md"), main), main)
    cases[CW]["own-worktree-edit"] = Case(cw, _edit_payload(os.path.join(wt, "README.md"), wt), wt)
    cases[CW]["write-into-other-checkout"] = Case(cw, _edit_payload(os.path.join(main, "README.md"), wt), wt)

    # task-created
    proj = os.path.join(root, "tc-project")
    _init_repo(proj)
    spec_ref, contract_ref, spec, contract = _ready_atom(proj, "rel1", "ready-atom")
    _ready_atom(proj, "rel1", "draft-atom", "AC-NF-2")  # written, never committed
    _git(proj, "add", spec, contract)
    _git(proj, "commit", "-q", "-m", "ready")
    d_spec = os.path.join(".foundry", "releases", "rel1", "specs", "draft-atom")
    _write_release(proj, "rel1", [
        {"id": "ready-atom", "spec_ref": spec_ref, "contract_ref": contract_ref, "depends_on": []},
        {"id": "draft-atom", "spec_ref": os.path.join(d_spec, "feat-fixture.md"),
         "contract_ref": os.path.join(d_spec, "acceptance-contract.yaml"), "depends_on": []},
    ])
    _git(proj, "add", ".foundry/releases/rel1/release.yaml")
    _git(proj, "commit", "-q", "-m", "release")
    tc = [sys.executable, _hook(TC)]
    for cid, subject in [("non-atom-subject", "write the docs"), ("ready-atom", "atom:rel1/ready-atom"),
                         ("atom-not-ready", "atom:rel1/draft-atom")]:
        cases[TC][cid] = Case(tc, json.dumps({"hook_event_name": "TaskCreated", "task_subject": subject,
                                              "cwd": proj}), proj)
    return cases


def assert_not_a_block_decision(stdout):
    text = stdout.strip()
    if not text:
        return
    obj = json.loads(text)
    assert isinstance(obj, dict), "stdout must be one JSON object"
    hso = obj.get("hookSpecificOutput") or {}
    assert hso.get("permissionDecision") not in ("deny", "ask"), obj
    assert obj.get("decision") != "block", obj


BENIGN = [(g, c) for g, ids in BENIGN_IDS.items() for c in ids]
REFUSED = [(g, c) for g, ids in REFUSED_IDS.items() for c in ids]


class TestGuardsAdmitBenign:
    @pytest.mark.parametrize("guard,cid", BENIGN, ids=[f"{g}:{c}" for g, c in BENIGN])
    def test_benign_payload_exits_0_with_clean_stdout(self, guard, cid, guard_cases):
        p = run_case(guard_cases[guard][cid])
        assert p.returncode == 0, (p.stdout, p.stderr)
        assert_not_a_block_decision(p.stdout)

    def test_the_benign_lists_hold_eleven_payloads(self):
        assert len(BENIGN) == 11

    def test_control_a_block_decision_is_detected(self):
        with pytest.raises(AssertionError):
            assert_not_a_block_decision(json.dumps(
                {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny"}}))
        with pytest.raises(json.JSONDecodeError):
            assert_not_a_block_decision("not json")


class TestGuardsRefuseBad:
    @pytest.mark.parametrize("guard,cid", REFUSED, ids=[f"{g}:{c}" for g, c in REFUSED])
    def test_refused_payload_exits_2(self, guard, cid, guard_cases):
        p = run_case(guard_cases[guard][cid])
        assert p.returncode == 2, (p.returncode, p.stdout, p.stderr)

    def test_the_refused_lists_hold_five_payloads(self):
        assert len(REFUSED) == 5


# ------------------------------------------------------------------ AC-ANF-11

MGD_TEST = os.path.join(REPO_ROOT, "tests", "test_managed_git_deny.py")


def _mgd_pin(rel):
    with open(MGD_TEST, encoding="utf-8") as fh:
        text = fh.read()
    m = re.search(r'"%s":\s*"([0-9a-f]{64})"' % re.escape(rel), text)
    assert m, f"no pin for {rel} in tests/test_managed_git_deny.py"
    return m.group(1)


@pytest.mark.skipif(not os.path.exists(MGD_TEST), reason="tests/test_managed_git_deny.py is absent from the branch")
class TestManagedDenyPinFollows:
    def test_hooks_json_pin_equals_the_post_change_hash(self):
        assert _mgd_pin("hooks/hooks.json") == file_sha(HOOKS_JSON)

    def test_git_discipline_pin_equals_the_1_29_0_hash(self):
        assert _mgd_pin("hooks/foundry-git-discipline.sh") == GIT_DISCIPLINE_SHA_1_29_0


# ------------------------------------------------------------------ AC-ANF-12, 13

def _flat(path):
    with open(os.path.join(REPO_ROOT, path), encoding="utf-8") as fh:
        return re.sub(r"\s+", " ", fh.read().replace("`", "").replace("*", ""))


HOWTO = "docs/how-to/guard-hook-fail-closed.md"


class TestHowTo:
    def test_exists_and_is_linked_from_docs_readme(self):
        assert os.path.exists(os.path.join(REPO_ROOT, HOWTO))
        assert "how-to/guard-hook-fail-closed.md" in _flat("docs/README.md")

    def test_item_1_class_table(self):
        t = _flat(HOWTO)
        for script in ("foundry-git-discipline.sh", "foundry-cloud-cli-exec-guard.sh",
                       "foundry-cwd-enforce.sh", "foundry-task-created.py"):
            assert script in t
        assert 'onFailure "block"' in t or 'onFailure: "block"' in t or "onFailure block" in t
        for advisory in ("foundry-plugin-scripts-allow.py", "foundry-foreground-wait-warn.py"):
            assert advisory in t
        assert "fail open" in t.lower() or "fail-open" in t.lower()

    def test_item_2_both_failure_messages(self):
        t = _flat(HOWTO)
        assert 'failed; blocking because onFailure is "block"' in t
        assert "timed out" in t

    def test_item_3_operator_break_glass_steps(self):
        t = _flat(HOWTO)
        assert "claude plugin disable foundry@agentic-foundry" in t
        assert '--settings \'{"disableAllHooks": true}\'' in t
        assert "terminal outside the session" in t

    def test_item_4_agent_must_not_lift_a_block_and_practice_wording(self):
        t = _flat(HOWTO).lower()
        assert "agent must not" in t
        assert "a practice, not a control" in t
        assert "managed deny rules" in t

    def test_item_5_windows_without_git_bash(self):
        t = _flat(HOWTO)
        assert "Git Bash" in t
        assert "CLAUDE_CODE_GIT_BASH_PATH" in t
        assert "Git for Windows" in t

    def test_item_6_process_level_failures_only(self):
        t = _flat(HOWTO).lower()
        assert "process-level failures only" in t
        assert "exit-0 paths" in t


NOTICE = {
    "floor": "Claude Code 2.1.323 or later",
    "reject": "Claude Code 2.0.15 to 2.1.75 reject the plugin manifest and do not load the plugin",
    "no-enforce": "Claude Code 2.1.76 to 2.1.322 load the plugin without enforcing the floor",
    "not-closed": "On Claude Code below 2.1.295 the guard hooks are not fail-closed",
}


class TestAdopterNotice:
    @pytest.mark.parametrize("path", ["README.md", "CHANGELOG.md"])
    @pytest.mark.parametrize("name", sorted(NOTICE))
    def test_statement_is_present(self, path, name):
        assert NOTICE[name] in _flat(path)
