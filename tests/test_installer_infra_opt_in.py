"""tests/test_installer_infra_opt_in.py -- feat-foundry-onboarding-installer-infra-opt-in (AC-IIO-1..14).

Each behavioural test runs the node suite `cli/test/infra-opt-in.test.mjs` ONCE (session fixture,
TAP reporter) and asserts that the named node test printed `ok <n> - <name>`. A missing test fails
this assertion; a `--test-name-pattern` filter with no match would exit 0, so none is used.
The structural tests (AC-IIO-8, -13, -14, and the static half of -1 and -9) check repository facts.

AC-IIO-14 is a persistent pin, not a merge-base diff: a diff against the merge base goes vacuous
after the merge. The pinned constants below are the current released values. The release PR that
deliberately changes one of them edits the constant here in the same PR (a release tripwire).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "cli"
NODE = shutil.which("node") or "node"
SUITE = "test/infra-opt-in.test.mjs"

PINS = json.loads((CLI / "package.json").read_text(encoding="utf-8"))["foundry"]
INFRA_KEY = "foundry-infra@agentic-foundry"


@pytest.fixture(scope="session")
def tap():
    out = subprocess.run([NODE, "--test", "--test-reporter=tap", SUITE], cwd=CLI,
                         capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stdout[-3000:] + out.stderr[-1000:]
    return out.stdout


def _assert_ok(tap_text: str, prefix: str) -> None:
    """The TAP output holds a top-level `ok <n> - <prefix>...` line. Fails when the test is absent."""
    found = [l for l in tap_text.splitlines() if re.match(r"^ok \d+ - " + re.escape(prefix), l)]
    assert len(found) == 1, f"node test {prefix!r} did not report ok exactly once: {found}"


def test_with_infra_record_negation_flag_and_help(tap):
    _assert_ok(tap, "AC-IIO-1:")
    src = (CLI / "src" / "questions.mjs").read_text(encoding="utf-8")
    assert "id: 'withInfra'" in src and "negationFlag: 'no-infra'" in src
    assert src.index("id: 'existing'") < src.index("id: 'withInfra'") < src.index("id: 'ghAccount'")
    argv = (CLI / "src" / "argv.mjs").read_text(encoding="utf-8")
    assert "no-infra" not in argv, "the negation flag must come from the record, not a literal"


def test_default_yes_only_for_capped_lock_naming_infra_profile(tap):
    _assert_ok(tap, "AC-IIO-2:")


def test_created_settings_enable_infra_after_foundry_else_byte_identical(tap):
    _assert_ok(tap, "AC-IIO-3:")


def test_preview_row_names_infra_key_and_dry_run_writes_nothing(tap):
    _assert_ok(tap, "AC-IIO-4:")


def test_existing_settings_untouched_install_command_printed_exit_2(tap):
    _assert_ok(tap, "AC-IIO-5:")


def test_both_infra_flags_refused_exit_1_nothing_written(tap):
    _assert_ok(tap, "AC-IIO-6:")


def test_handoff_names_trust_install_failure_doctor_and_command(tap):
    _assert_ok(tap, "AC-IIO-7:")


def test_infra_pins_match_packs_and_key_built_from_pins():
    assert PINS["infra_plugin_name"] == "foundry-infra"
    ids = set()
    for d in sorted((ROOT / "packs" / "stack-profiles").iterdir()):
        f = d / "stack-profile.yaml"
        if not f.is_file():
            continue
        doc = yaml.safe_load(f.read_text(encoding="utf-8"))
        if isinstance(doc, dict) and doc.get("infra_binding"):
            ids.add(d.name)
    assert isinstance(PINS["infra_profile_ids"], list)
    assert len(PINS["infra_profile_ids"]) == len(set(PINS["infra_profile_ids"]))
    assert set(PINS["infra_profile_ids"]) == ids
    # the key is built from the pins, never from a literal, in the code that uses it
    for rel in ("run.mjs", "update.mjs", "permissionFloor.mjs", "preview.mjs", "infraOptIn.mjs", "argv.mjs", "answers.mjs"):
        text = (CLI / "src" / rel).read_text(encoding="utf-8")
        code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("//"))
        assert INFRA_KEY not in code, f"{rel} holds a literal {INFRA_KEY}"
    assert "infra_plugin_name" in (CLI / "src" / "infraOptIn.mjs").read_text(encoding="utf-8")
    assert "infra_plugin_name" in (CLI / "src" / "permissionFloor.mjs").read_text(encoding="utf-8")
    assert "infraPluginKey" in (CLI / "src" / "update.mjs").read_text(encoding="utf-8")


def _import_closure(entry: Path) -> set[Path]:
    seen: set[Path] = set()
    todo = [entry]
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        for m in re.finditer(r"from\s+'(\./[^']+)'", f.read_text(encoding="utf-8")):
            todo.append((f.parent / m.group(1)).resolve())
    return seen


def test_create_path_spawns_no_claude_with_infra(tap):
    _assert_ok(tap, "AC-IIO-9:")
    spawned = set()
    for f in _import_closure((CLI / "src" / "run.mjs").resolve()):
        text = f.read_text(encoding="utf-8")
        for m in re.finditer(r"(?<![.\w])(?:execFileSync|execFileCb|execFile|spawnSync|spawn|execSync|exec)\(\s*([^,)]+)", text):
            spawned.add(m.group(1).strip())
        assert "child_process" not in text or f.name in {"run.mjs", "identity.mjs"}, f.name
    assert spawned <= {"'git'", "'gh'"}, spawned
    assert "pluginRefresh.mjs" not in {f.name for f in _import_closure((CLI / "src" / "run.mjs").resolve())}


def test_updater_never_adds_infra_to_any_scope(tap):
    _assert_ok(tap, "AC-IIO-10:")


def test_updater_updates_infra_in_enabled_scope_after_foundry(tap):
    _assert_ok(tap, "AC-IIO-11:")


def test_updater_infra_failure_row_report_and_exit_2(tap):
    _assert_ok(tap, "AC-IIO-12:")


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def test_readmes_document_opt_in_and_update_rule():
    cli = _squash((CLI / "README.md").read_text(encoding="utf-8"))
    for needle in ("`--with-infra`", "`--no-infra`", "/.foundry/stack-profile.lock`", "65,536 bytes",
                   "foundry.infra_profile_ids", "default is **Yes** only when", "In every other case the default is **No**",
                   "`--no-infra=false` is a refusal", "exits `2`"):
        assert needle in cli, needle
    upd = _squash((ROOT / "cli-update" / "README.md").read_text(encoding="utf-8"))
    assert "the updater never adds `foundry-infra`" in upd
    assert "updates `foundry-infra` only in a scope whose settings already enable it" in upd
    assert "`failed` `plugin-update-infra` row" in upd
    assert re.search(r"`failed` `plugin-update-infra` row.*exits `2`", upd)


# AC-IIO-14 pinned values (release tripwire; see the module docstring).
PINNED_CLI_VERSION = "0.29.0"
PINNED_UPDATER_VERSION = "0.10.0"
PINNED_PLUGIN_VERSION = "1.29.0"


def test_versions_and_plugin_manifests_unchanged_vs_merge_base():
    assert json.loads((CLI / "package.json").read_text())["version"] == PINNED_CLI_VERSION
    assert json.loads((ROOT / "cli-update" / "package.json").read_text())["version"] == PINNED_UPDATER_VERSION
    assert PINS["plugin_version"] == PINNED_PLUGIN_VERSION
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
    assert plugin["version"] == PINNED_PLUGIN_VERSION
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    entries = {p["name"]: p for p in market["plugins"]}
    assert set(entries) == {"foundry", "foundry-infra"}
    for p in entries.values():
        assert p["version"] == PINNED_PLUGIN_VERSION and p["source"]["ref"] == f"v{PINNED_PLUGIN_VERSION}"
