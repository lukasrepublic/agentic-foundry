"""infra-verb-rename (feat-foundry-packaging-infra-verb-rename, AC-IVR-1..12).

The `foundry-infra` skills lose their `id-` prefix, the 22 core forwarding stubs are removed, and the 22 old
`/foundry:<name>` verbs are catalogued as retired verbs. One named test per AC. The guard tests for AC-IVR-7,
AC-IVR-8 and AC-IVR-12 assert that nothing changed; each has a mutation meta-test that proves it can fail.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys

import pytest
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
INFRA = os.path.join(REPO, "plugins", "foundry-infra")
INFRA_SKILLS = os.path.join(INFRA, "skills")
CORE_SKILLS = os.path.join(REPO, "skills")

RENAMED = ["apply", "architect", "baseline", "discover", "document", "drift", "impact", "implement", "import",
           "plan", "promote", "review", "rollback", "simulate", "sync", "test", "validate", "verify",
           "sandboxed-apply"]
KEPT = ["data-tier-cutover", "dashboards-as-code", "decommission-gate"]
NEW_NAMES = RENAMED + KEPT
OLD_NAMES = ["id-" + n for n in RENAMED[:18]] + ["infra-sandboxed-apply"] + KEPT
# disable-model-invocation at 03d583e (true for these old names; absent for the others)
DISABLED = {"apply", "promote", "rollback", "sandboxed-apply", "decommission-gate"}
# The 1.27.0 skill consolidation removed three of these skills (review and test were merged into
# /foundry:review and /foundry-infra:validate; sandboxed-apply never ran). The tree checks below read
# the shipped set; the 1.22.0 rename facts (old -> new names) stay as recorded.
REMOVED_IN_1_28 = {"review", "test", "sandboxed-apply"}
SHIPPED = [n for n in NEW_NAMES if n not in REMOVED_IN_1_28]
SHIPPED_RENAMED = [n for n in RENAMED if n not in REMOVED_IN_1_28]
REDIRECT_1_28 = {
    "id-review": "/foundry:review",
    "id-test": "/foundry-infra:validate (plugin foundry-infra@agentic-foundry)",
    "infra-sandboxed-apply": "no replacement: it never ran; /foundry-infra:apply is the apply verb",
}

_FM = re.compile(r"\A---\n(.*?)\n---\n", re.S)


def _fm(path):
    with open(path, encoding="utf-8") as fh:
        m = _FM.match(fh.read())
    assert m, path
    return yaml.safe_load(m.group(1))


def _read(rel):
    with open(os.path.join(REPO, rel), encoding="utf-8") as fh:
        return fh.read()


# ------------------------------------------------------------------------------------------ AC-IVR-1

def test_infra_skills_are_the_22_new_names_with_unchanged_invocation_flags():
    dirs = sorted(d for d in os.listdir(INFRA_SKILLS) if os.path.isdir(os.path.join(INFRA_SKILLS, d)))
    assert dirs == sorted(SHIPPED) and len(dirs) == 19
    for d in dirs:
        fm = _fm(os.path.join(INFRA_SKILLS, d, "SKILL.md"))
        assert fm["name"] == d, d
        if d in DISABLED:
            assert fm.get("disable-model-invocation") is True, d
        else:
            assert "disable-model-invocation" not in fm, d


# ------------------------------------------------------------------------------------------ AC-IVR-2

def _listing_ceiling():
    m = re.search(r"(?m)^INFRA_LISTING_CEILING_CHARS\s*=\s*(\d+)", _read("tests/test_skill_listing_budget.py"))
    assert m
    return int(m.group(1))


def _description_problems(skills):
    """skills: {name: frontmatter}. Return a list of rule violations for the 19 renamed skills."""
    out = []
    for n in RENAMED:
        if n not in skills:
            continue
        desc = skills[n].get("description") or ""
        if desc.split()[:1] != ["Infra"]:
            out.append((n, "first-token"))
        if not re.search(r"pre-merge|post-merge|offline|read-only|DORMANT", desc, re.I):
            out.append((n, "phase-token"))
        if len(desc) > 300:
            out.append((n, "length"))
    if "post-merge" not in (skills["verify"].get("description") or ""):
        out.append(("verify", "post-merge"))
    if "static" not in (skills["validate"].get("description") or ""):
        out.append(("validate", "static"))
    return out


def test_renamed_descriptions_are_infra_first_phase_named_and_within_ceiling():
    skills = {d: _fm(os.path.join(INFRA_SKILLS, d, "SKILL.md")) for d in SHIPPED}
    assert _description_problems(skills) == []
    total = sum(len(fm.get("description") or "") for fm in skills.values()
                if fm.get("disable-model-invocation") is not True)
    ceiling = _listing_ceiling()
    assert ceiling <= 3702, "a ceiling increase needs a separate operator decision"
    assert total <= ceiling, f"infra listing total {total} > ceiling {ceiling}"


def test_meta_description_rule_convicts_a_bad_description():
    skills = {d: {"description": "Infra pre-merge x static post-merge"} for d in NEW_NAMES}
    assert _description_problems(skills) == []
    skills["plan"] = {"description": "Plan an infra change pre-merge"}
    assert ("plan", "first-token") in _description_problems(skills)


# ------------------------------------------------------------------------------------------ AC-IVR-3

def test_core_forwarding_stubs_are_removed():
    names = set(os.listdir(CORE_SKILLS))
    assert not names & set(OLD_NAMES)
    assert not [n for n in names if n.startswith("id-")]


# ------------------------------------------------------------------------------------------ AC-IVR-4

def test_retired_verbs_list_the_22_old_names_with_new_use():
    with open(os.path.join(REPO, "cli", "retired-artifacts.json"), encoding="utf-8") as fh:
        rows = {v["name"]: v for v in json.load(fh)["retired_verbs"]["names"] if v["removed_in"] not in ("1.27.0", "1.28.0")}
    assert len(rows) == 15 + 22 + 3 + 1 + 1 + 1
    new_for = dict(zip(OLD_NAMES, NEW_NAMES))
    for old, new in new_for.items():
        row = rows[old]
        assert row["removed_in"] == "1.22.0", old
        if old in REDIRECT_1_28:
            assert row["use"] == REDIRECT_1_28[old], old
            continue
        assert row["use"].startswith(f"/foundry-infra:{new}"), old
        assert "foundry-infra@agentic-foundry" in row["use"], old
    assert {n for n, r in rows.items() if r["removed_in"] == "1.21.0"} == {
        "index", "report-citation-graph", "learn-capture", "learn-distill", "sd-debug", "sd-discover",
        "sd-document", "sd-plan-tests", "sd-review", "sd-test", "sd-verify", "authorize", "authorize-release",
        "amend", "drift-sweep"}
    # the updater's loader accepts the file
    r = subprocess.run(
        ["node", "--input-type=module", "-e",
         "import {loadRetiredCatalogue} from './src/retiredArtifacts.mjs';"
         "const c=loadRetiredCatalogue('.');console.log(c.retired_verbs.names.length)"],
        cwd=os.path.join(REPO, "cli"), capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == "53", r.stderr  # 43 + 7 from the 1.27.0 consolidation + 3 from the 1.28.0 spec skill names


# ------------------------------------------------------------------------------------------ AC-IVR-5

def _ws(tmp_path, claude_md):
    ws = tmp_path / "ws"
    (ws / ".claude").mkdir(parents=True)
    (ws / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    if claude_md is not None:
        (ws / "CLAUDE.md").write_text(claude_md, encoding="utf-8")
    return ws


def _doctor(ws):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(ws))
    p = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "foundry-doctor.py")],
                       capture_output=True, text=True, env=env, cwd=str(ws))
    lines = [ln for ln in p.stdout.splitlines() if "retired-verb:" in ln]
    return p.returncode, lines


def test_doctor_and_updater_report_old_id_verb_and_never_rewrite(tmp_path):
    """Covers the doctor (scripts/foundry-doctor.py) and the updater (cli planRetiredVerbs) in one test."""
    body = "Run /foundry:id-plan before merge.\n"
    ws = _ws(tmp_path, body)
    base_ws = _ws(tmp_path / "base", None)
    rc, lines = _doctor(ws)
    base_rc, _ = _doctor(base_ws)
    assert len(lines) == 1 and "retired-verb: /foundry:id-plan " in lines[0] and lines[0].endswith("named by CLAUDE.md") and "/foundry-infra:plan" in lines[0], lines
    assert rc == base_rc, "the advisory never changes the doctor exit code"
    assert (ws / "CLAUDE.md").read_text(encoding="utf-8") == body
    # the updater
    js = ("import {loadRetiredCatalogue,planRetiredVerbs,renderRetiredVerbRows} from './src/retiredArtifacts.mjs';"
          "const c=loadRetiredCatalogue('.');"
          "for (const l of renderRetiredVerbRows(planRetiredVerbs({physicalRoot:process.argv[1],catalogue:c}))) console.log(l)")
    r = subprocess.run(["node", "--input-type=module", "-e", js, str(ws)],
                       cwd=os.path.join(REPO, "cli"), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "/foundry:id-plan" in r.stdout and "/foundry-infra:plan" in r.stdout, r.stdout
    assert (ws / "CLAUDE.md").read_text(encoding="utf-8") == body


# ------------------------------------------------------------------------------------------ AC-IVR-6

_LEAVES = "apply|architect|baseline|discover|document|drift|impact|implement|import|plan|promote|review|rollback|simulate|sync|test|validate|verify"
OLD_PATTERN = re.compile(
    r"(?<![\w-])id-(" + _LEAVES + r")(?![\w-])"
    r"|(?<![\w-])infra-sandboxed-apply(?![\w-])"
    r"|(?<![\w-])id-\*"
    r"|/foundry:(data-tier-cutover|dashboards-as-code|decommission-gate)(?![\w-])")
_EXEMPT_PREFIX = ("specs/", "tests/", "cli/test/", "context/migrations/")  # migration playbooks name retired verbs on purpose
# The upgrade guide names retired verbs on purpose, as the CHANGELOG does.
_EXEMPT_FILES = {"CHANGELOG.md", "cli/retired-artifacts.json", "docs/how-to/upgrade-from-the-signing-model.md"}


def _tracked():
    p = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True)
    return [f for f in p.stdout.splitlines() if f and os.path.isfile(os.path.join(REPO, f))]


def _exempt(rel):
    if rel.startswith(_EXEMPT_PREFIX) or rel in _EXEMPT_FILES:
        return True
    return bool(re.fullmatch(r"packs/stack-profiles/[^/]+/stack-profile\.yaml", rel))


def test_no_old_name_reference_outside_exempt_set():
    hits = []
    for rel in _tracked():
        if _exempt(rel):
            continue
        try:
            text = _read(rel)
        except (UnicodeDecodeError, OSError):
            continue
        hits += [f"{rel}: {m.group(0)}" for m in OLD_PATTERN.finditer(text)]
    assert not hits, hits[:15]


# ------------------------------------------------------------------------------------------ AC-IVR-7

LEDGER_SHA256_AT_BASE = "7476ace3b6e316c28112065f7c30d87c1d4d97e0917473f30bb7392604d95ce4"


def _load_profile_module():
    spec = importlib.util.spec_from_file_location("_ivr_stack_profile", os.path.join(REPO, "scripts", "foundry-stack-profile.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _pack_hash_problems(packs_dir):
    sp = _load_profile_module()
    with open(os.path.join(packs_dir, "profile-version-ledger.json"), encoding="utf-8") as fh:
        ledger = json.load(fh)["profiles"]
    problems = []
    for pid in sorted(d for d in os.listdir(packs_dir) if os.path.isdir(os.path.join(packs_dir, d))):
        pack = os.path.join(packs_dir, pid)
        path = os.path.join(pack, "stack-profile.yaml")
        with open(path, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh)
        row = ledger[pid][str(doc["version"])]
        if sp.content_sha256(path) != row["sha256"]:
            problems.append((pid, "sha256"))
        if sp._blueprints_sha256_of(pack) != row.get("blueprints_sha256"):
            problems.append((pid, "blueprints_sha256"))
        if sp._standing_versions_sha256_of(pack, doc) != row.get("standing_versions_sha256"):
            problems.append((pid, "standing_versions_sha256"))
    return problems


def test_pack_hashes_match_ledger_and_stack_profile_yaml_unchanged():
    packs = os.path.join(REPO, "packs", "stack-profiles")
    assert _pack_hash_problems(packs) == []
    with open(os.path.join(packs, "profile-version-ledger.json"), "rb") as fh:
        assert hashlib.sha256(fh.read()).hexdigest() == LEDGER_SHA256_AT_BASE, "the ledger is append-only and was not touched"
    with open(os.path.join(packs, "profile-version-ledger.json"), encoding="utf-8") as fh:
        row = json.load(fh)["profiles"]["aws-eks-karpenter"]["0.5.3"]
    assert row["sha256"] == "1b969e2e6bf71b90962f510311f906b2edb559dc3df4238c7c9a054f5f812209"
    with open(os.path.join(packs, "aws-eks-karpenter", "stack-profile.yaml"), encoding="utf-8") as fh:
        assert yaml.safe_load(fh)["version"] == "0.5.3"


def test_meta_pack_hash_guard_convicts_a_perturbed_ledger_sha(tmp_path):
    dst = tmp_path / "packs"
    shutil.copytree(os.path.join(REPO, "packs", "stack-profiles"), dst)
    assert _pack_hash_problems(str(dst)) == []
    led = dst / "profile-version-ledger.json"
    doc = json.loads(led.read_text(encoding="utf-8"))
    doc["profiles"]["aws-eks-karpenter"]["0.5.3"]["sha256"] = "0" * 64
    led.write_text(json.dumps(doc), encoding="utf-8")
    assert ("aws-eks-karpenter", "sha256") in _pack_hash_problems(str(dst))


# ------------------------------------------------------------------------------------------ AC-IVR-8

FLOOR_DIGEST_AT_BASE = "860d971db3a31ff6632713058793b52ab698df1016a59ebc6750ab15a2aa0b35"  # 68 rules, 34 scripts (1.30.0: the foundry_done_when_check.py CI-only library row; the foundry_ready_pin_check.py CI-only library row; 1.29.0: the foundry_docs_sweep.py candidates and verdict rows; before them 66; 1.28.0: the foundry_release_notes.py notes allow row; before it 65 rules; 1.27.0: the foundry-audit-prepare.py allow row became a library row; 1.28.0: the one-shot migration script is a not-invoked row)


def _floor_digest(path):
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    rules = sorted(e["rule"] for e in d["entries"])
    scripts = sorted(e["script"] for e in d["not_invoked"])
    assert (len(rules), len(scripts)) == (68, 34)
    return hashlib.sha256(json.dumps([rules, scripts]).encode()).hexdigest()


def test_internal_script_names_and_floor_rules_unchanged():
    assert os.path.isfile(os.path.join(INFRA, "scripts", "foundry_id_apply.py"))
    assert os.path.isfile(os.path.join(REPO, "scripts", "foundry_id_alloc.py"))
    assert _floor_digest(os.path.join(REPO, "cli", "permission-floor.json")) == FLOOR_DIGEST_AT_BASE
    with open(os.path.join(REPO, "cli", "permission-floor.json"), "rb") as a, \
            open(os.path.join(REPO, "docs", "permission-floor.json"), "rb") as b:
        assert a.read() == b.read()


def test_meta_floor_guard_convicts_a_changed_rule(tmp_path):
    p = tmp_path / "floor.json"
    shutil.copy(os.path.join(REPO, "cli", "permission-floor.json"), p)
    assert _floor_digest(str(p)) == FLOOR_DIGEST_AT_BASE
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc["entries"][0]["rule"] += "x"
    p.write_text(json.dumps(doc), encoding="utf-8")
    assert _floor_digest(str(p)) != FLOOR_DIGEST_AT_BASE


# ------------------------------------------------------------------------------------------ AC-IVR-9

def _ns_problems():
    infra_ok = set(os.listdir(INFRA_SKILLS))
    core_ok = set(os.listdir(CORE_SKILLS))
    problems = []
    for rel in _tracked():
        if _exempt(rel):
            continue
        try:
            text = _read(rel)
        except (UnicodeDecodeError, OSError):
            continue
        for m in re.finditer(r"/foundry-infra:([a-z][a-z0-9-]*)", text):
            if m.group(1) not in infra_ok and m.group(1) != "infra-engineer":
                problems.append(f"{rel}: {m.group(0)}")
        if rel.startswith("plugins/foundry-infra/") and (rel.endswith("SKILL.md") or "/agents/" in rel):
            for m in re.finditer(r"(?<![\w-])(?<!<!-- )/foundry:([a-z][a-z0-9-]*)", text):
                if m.group(1) not in core_ok:
                    problems.append(f"{rel}: {m.group(0)}")
    return problems


def test_every_namespaced_reference_names_an_existing_skill():
    assert set(os.listdir(INFRA_SKILLS)) == set(SHIPPED), "the referent set is the shipped skill set"
    assert _ns_problems() == []


# ------------------------------------------------------------------------------------------ AC-IVR-10

def test_quick_ref_readme_and_terminology_use_new_names():
    ref = _read("docs/VERBS-QUICK-REF.md")
    readme = _read("README.md")
    sec = re.split(r"(?m)^## ", readme)
    sec = [s for s in sec if s.startswith("Optional plugin: `foundry-infra`")]
    assert len(sec) == 1
    for n in SHIPPED:
        assert f"`/foundry-infra:{n}`" in ref, n
        assert f"`/foundry-infra:{n}`" in sec[0], n
    assert not re.search(r"forwarding stub (names|exists)|is a forwarding stub", sec[0])
    assert "forwarding stubs are removed" not in sec[0] or "no stub" in sec[0]
    term = _read("docs/TERMINOLOGY.md")
    assert "the `id-*` skills become `infra-*`" not in term
    for n in SHIPPED_RENAMED:
        assert f"`{n}`" in term, n
    assert "`foundry-infra` skills" in term


# ------------------------------------------------------------------------------------------ AC-IVR-11

def test_changelog_v1_22_0_has_rename_table_and_stub_removal():
    text = _read("CHANGELOG.md")
    m = re.search(r"(?ms)^## v1\.22\.0\b.*?(?=^## v)", text)
    assert m, "CHANGELOG.md needs a v1.22.0 section"
    sec = m.group(0)
    for old, new in zip(OLD_NAMES[:19], RENAMED):
        assert re.search(r"\|\s*`/foundry-infra:%s`\s*\|\s*`/foundry-infra:%s`\s*\|" % (re.escape(old), re.escape(new)), sec), old
    flat = " ".join(sec.split())
    assert "22 `/foundry:<name>` stub skills" in flat and "forwarding stubs are removed" in flat.replace("The 22 forwarding stubs", "forwarding stubs")
    assert "retired_verbs" in flat
    assert "No stub ships for the `/foundry-infra:id-*` names" in flat
    assert "2.0 release notes" in flat


# ------------------------------------------------------------------------------------------ AC-IVR-12

# Values read at 03d583e (pinned literals; the operator's version-bump commit deletes or updates this test).
PINNED = {
    "core_version": "1.29.0",
    "infra_version": "1.29.0",
    "foundry": {"version": "1.29.0", "ref": "v1.29.0", "sha": "ff10b6bdf86b6541ce8899cb4e9a69e90399ef6e"},
    "foundry-infra": {"version": "1.29.0", "ref": "v1.29.0", "sha": "ff10b6bdf86b6541ce8899cb4e9a69e90399ef6e"},
}


def _pin_problems(root):
    def j(*p):
        with open(os.path.join(root, *p), encoding="utf-8") as fh:
            return json.load(fh)
    out = []
    if j(".claude-plugin", "plugin.json")["version"] != PINNED["core_version"]:
        out.append("core plugin.json version")
    if j("plugins", "foundry-infra", ".claude-plugin", "plugin.json")["version"] != PINNED["infra_version"]:
        out.append("infra plugin.json version")
    entries = {p["name"]: p for p in j(".claude-plugin", "marketplace.json")["plugins"]}
    for name in ("foundry", "foundry-infra"):
        e = entries[name]
        got = {"version": e["version"], "ref": e["source"]["ref"], "sha": e["source"]["sha"]}
        if got != PINNED[name]:
            out.append(f"marketplace {name}")
    return out


def test_versions_and_marketplace_pins_unchanged_vs_merge_base():
    assert _pin_problems(REPO) == []


def test_meta_pin_guard_convicts_a_bumped_version(tmp_path):
    for rel in (".claude-plugin/plugin.json", ".claude-plugin/marketplace.json",
                "plugins/foundry-infra/.claude-plugin/plugin.json"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(os.path.join(REPO, rel), tmp_path / rel)
    assert _pin_problems(str(tmp_path)) == []
    p = tmp_path / ".claude-plugin" / "plugin.json"
    p.write_text(p.read_text(encoding="utf-8").replace("1.29.0", "9.9.9"), encoding="utf-8")
    assert _pin_problems(str(tmp_path)) == ["core plugin.json version"]
