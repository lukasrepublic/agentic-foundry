"""tests/test_foundry_infra_split.py — feat-foundry-packaging-infra-plugin-split (AC-FIS-1..14).

The core `foundry` plugin and the optional `foundry-infra` plugin ship from one repository. These
tests pin the split: the manifests, the marketplace entries, the moved skills / agent / scripts, the
byte-identical hook copy, the namespace edit, the forwarding stubs, the doctor coverage and advisory,
the release tooling, the migration text and the dispatch stop rule.

Every test asserts on PARSED structure (JSON fields, `ast` imports, frontmatter keys, argv decisions),
never on a substring of joined text where a structure exists.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys

import pytest
import yaml

from conftest import REPO_ROOT

INFRA = os.path.join(REPO_ROOT, "plugins", "foundry-infra")
INSTALL_CMD = "claude plugin install foundry-infra@agentic-foundry"

MOVED_SKILLS = [
    "id-apply", "id-architect", "id-baseline", "id-discover", "id-document", "id-drift", "id-impact",
    "id-implement", "id-import", "id-plan", "id-promote", "id-review", "id-rollback", "id-simulate",
    "id-sync", "id-test", "id-validate", "id-verify", "infra-sandboxed-apply", "data-tier-cutover",
    "dashboards-as-code", "decommission-gate",
]
MOVED_SCRIPTS = [
    "foundry-decommission.py", "foundry-dashboard-fidelity.py", "foundry_realization.py",
    "foundry_plan_model.py", "foundry_id_apply.py",
]
STAY_SCRIPTS = ["foundry_id_alloc.py", "foundry_sandbox_signature.py"]
CORE_AGENTS = [
    "pr-reviewer", "security-reviewer", "app-engineer", "framework-engineer", "qa-engineer",
    "spec-author", "spec-reviewer",
]
STUB_REMOVAL_RELEASE = "v1.22.0"


def _json(*parts):
    with open(os.path.join(REPO_ROOT, *parts), encoding="utf-8") as f:
        return json.load(f)


def _frontmatter(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert text.startswith("---\n"), f"{path}: no frontmatter"
    end = text.index("\n---", 3)
    return yaml.safe_load(text[4:end]), text[end + 4:]


def _git(*args, cwd=REPO_ROOT):
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout.strip()


def _load(relpath, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(REPO_ROOT, relpath))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------------- AC-FIS-1

def test_infra_manifest_name_version_dependency_skills_agents():
    doc = _json("plugins", "foundry-infra", ".claude-plugin", "plugin.json")
    core = _json(".claude-plugin", "plugin.json")
    assert doc["name"] == "foundry-infra"
    assert doc["version"] == core["version"]
    assert doc["dependencies"] == ["foundry"]
    assert doc["skills"] == "./skills/"
    assert "./agents/infra-engineer.md" in doc["agents"]
    assert os.path.isfile(os.path.join(INFRA, "agents", "infra-engineer.md"))


# ---------------------------------------------------------------------------------- AC-FIS-2

def test_marketplace_two_entries_git_subdir_same_pins():
    m = _json(".claude-plugin", "marketplace.json")
    names = [p["name"] for p in m["plugins"]]
    assert names == ["foundry", "foundry-infra"]
    core, infra = m["plugins"]
    src = infra["source"]
    assert src["source"] == "git-subdir"
    assert src["url"] == "lukasrepublic/agentic-foundry"
    assert src["path"] == "plugins/foundry-infra"
    assert src["ref"] == core["source"]["ref"]
    assert src["sha"] == core["source"]["sha"]
    assert infra["version"] == core["version"]


# ---------------------------------------------------------------------------------- AC-FIS-3

def test_22_skills_and_infra_engineer_moved():
    """The 22 skill directories exist under plugins/foundry-infra/skills/ and nowhere else as full skills."""
    assert len(MOVED_SKILLS) == 22
    have = sorted(d for d in os.listdir(os.path.join(INFRA, "skills"))
                  if os.path.isfile(os.path.join(INFRA, "skills", d, "SKILL.md")))
    assert have == sorted(MOVED_SKILLS)
    for name in MOVED_SKILLS:
        fm, _ = _frontmatter(os.path.join(INFRA, "skills", name, "SKILL.md"))
        assert fm["name"] == name
        fm_core, body_core = _frontmatter(os.path.join(REPO_ROOT, "skills", name, "SKILL.md"))
        assert fm_core["disable-model-invocation"] is True, f"{name}: the core copy must be a stub"


def test_infra_engineer_agent_exists_only_in_the_infra_plugin():
    assert os.path.isfile(os.path.join(INFRA, "agents", "infra-engineer.md"))
    assert not os.path.exists(os.path.join(REPO_ROOT, "agents", "infra-engineer.md"))


def test_core_manifest_agent_roster_is_exactly_the_seven_others():
    core = _json(".claude-plugin", "plugin.json")
    assert sorted(core["agents"]) == sorted(f"./agents/{a}.md" for a in CORE_AGENTS)
    for rel in core["agents"]:
        assert os.path.isfile(os.path.join(REPO_ROOT, rel)), rel


_NS = re.compile(r"/foundry:(%s)(?![A-Za-z0-9_-])" % "|".join(MOVED_SKILLS))


def _namespace_edit(text):
    text = _NS.sub(r"/foundry-infra:\1", text)
    text = re.sub(r"(?<![-\w])foundry:infra-engineer", "foundry-infra:infra-engineer", text)
    # AC-FIS-5: a reference to a core skill or agent (or to the skill itself) uses the namespace, not a file path
    text = text.replace("skills/doctor/SKILL.md", "/foundry:doctor")
    text = text.replace("agents/pr-reviewer.md", "foundry:pr-reviewer")
    text = text.replace("agents/security-reviewer.md", "foundry:security-reviewer")
    return text.replace("skills/id-promote/SKILL.md", "/foundry-infra:id-promote")


def _base_commit():
    """The merge base this atom was built from: the integration branch when present, else main. (The atom
    moves the files as they stand on the integration branch, whose descriptions differ from main's.)"""
    for ref in ("origin/release/1.21.0", "origin/main"):
        rc, base = _git("merge-base", "HEAD", ref)
        if rc == 0 and base:
            return base
    return None


def test_moved_skill_content_unchanged_except_namespace_edits():
    """Atom-scoped: compares against the merge base. After the atom lands, the old path holds the stub and
    the comparison has nothing to check (the stub-removal follow-up deletes this test)."""
    base = _base_commit()
    if base is None:
        pytest.skip("no merge base with the integration branch or origin/main in this checkout")
    checked = 0
    for name in MOVED_SKILLS:
        rc, old = _git("show", f"{base}:skills/{name}/SKILL.md")
        if rc != 0 or "has moved" in old[:400] and old.count("\n") < 20:
            continue
        with open(os.path.join(INFRA, "skills", name, "SKILL.md"), encoding="utf-8") as f:
            new = f.read()
        assert new.strip() == _namespace_edit(old).strip(), f"{name}: content changed beyond the namespace edit"
        checked += 1
    if checked == 0:
        pytest.skip("atom already merged into the merge base; nothing to compare")


# ---------------------------------------------------------------------------------- AC-FIS-4

def test_infra_scripts_moved_and_floor_rows_repointed():
    for n in MOVED_SCRIPTS:
        assert os.path.isfile(os.path.join(INFRA, "scripts", n)), n
        assert not os.path.exists(os.path.join(REPO_ROOT, "scripts", n)), f"{n} must exist only in the infra plugin"
    for n in STAY_SCRIPTS:
        assert os.path.isfile(os.path.join(REPO_ROOT, "scripts", n)), n
        assert not os.path.exists(os.path.join(INFRA, "scripts", n)), n
    for rel in ("cli/permission-floor.json", "docs/permission-floor.json"):
        doc = _json(*rel.split("/"))
        seen = 0
        for entry in doc["entries"]:
            named = [n for n in MOVED_SCRIPTS if f"scripts/{n}" in entry["rule"]]
            if named:
                seen += 1
                assert "/foundry-infra/*/scripts/" in entry["rule"], f"{rel}: {entry['rule']}"
                assert "/foundry/*/scripts/" not in entry["rule"], f"{rel}: {entry['rule']}"
        assert seen >= 3, f"{rel}: expected the moved-script rows, saw {seen}"
        for row in doc["not_invoked"]:
            if row["script"] in MOVED_SCRIPTS:
                assert "foundry-infra" in row["rationale"], f"{rel}: {row['script']}"
        alloc = next(r for r in doc["not_invoked"] if r["script"] == "foundry_id_alloc.py")
        assert "env-hygiene" in alloc["rationale"], "the alloc rationale must name the core env-hygiene skill"


def test_permission_floor_copies_stay_byte_identical():
    with open(os.path.join(REPO_ROOT, "cli", "permission-floor.json"), "rb") as a, \
            open(os.path.join(REPO_ROOT, "docs", "permission-floor.json"), "rb") as b:
        assert a.read() == b.read()


# ---------------------------------------------------------------------------------- AC-FIS-5

_SCRIPT_REF = re.compile(r"(?<![\w/.-])scripts/([A-Za-z0-9_.-]+\.(?:py|sh|json))")
_PROSE_ONLY = {("id-plan", "foundry-stack-profile.py"), ("infra-sandboxed-apply", "foundry_walk_evidence.py")}


def _infra_prose_files():
    out = [(n, os.path.join(INFRA, "skills", n, "SKILL.md")) for n in MOVED_SKILLS]
    out.append(("infra-engineer", os.path.join(INFRA, "agents", "infra-engineer.md")))
    return out


def test_infra_script_paths_resolve_inside_plugin():
    for owner, path in _infra_prose_files():
        with open(path, encoding="utf-8") as f:
            text = f.read()
        for base in _SCRIPT_REF.findall(text):
            if (owner, base) in _PROSE_ONLY:
                continue
            assert os.path.isfile(os.path.join(INFRA, "scripts", base)), f"{owner}: scripts/{base} not in the plugin"


def test_infra_script_imports_stay_inside_plugin_or_stdlib_or_yaml():
    sdir = os.path.join(INFRA, "scripts")
    local = {os.path.splitext(f)[0].replace("-", "_") for f in os.listdir(sdir) if f.endswith(".py")}
    local |= {os.path.splitext(f)[0] for f in os.listdir(sdir) if f.endswith(".py")}
    for f in sorted(os.listdir(sdir)):
        if not f.endswith(".py"):
            continue
        with open(os.path.join(sdir, f), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for node in ast.walk(tree):  # ast.walk includes imports inside functions
            mods = []
            if isinstance(node, ast.Import):
                mods = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                mods = [node.module.split(".")[0]]
            for m in mods:
                assert m in sys.stdlib_module_names or m == "yaml" or m in local, f"{f}: imports {m!r}"


def _write_registry(root, operators):
    os.makedirs(os.path.join(root, ".claude"), exist_ok=True)
    with open(os.path.join(root, ".claude", "foundry-operators.json"), "w") as f:
        json.dump({"operators": operators}, f)


def test_decommission_registry_reader_matches_core_authz(tmp_path):
    decom = _load("plugins/foundry-infra/scripts/foundry-decommission.py", "_fis_decom")
    authz = _load("scripts/foundry_authz.py", "_fis_authz")
    # same operators for a populated registry
    good = tmp_path / "good"
    _write_registry(str(good), {"op_a": {"name": "A"}, "op_b": {}})
    assert decom.load_operators(str(good)) == authz.load_operators(str(good))
    # refuses a missing file, as the core reader does
    missing = tmp_path / "missing"
    missing.mkdir()
    with pytest.raises(authz.AuthzError):
        authz.load_operators(str(missing))
    with pytest.raises(decom.DecomError):
        decom.load_operators(str(missing))
    # refuses an empty operators map and a non-mapping, as the core reader does
    for i, bad in enumerate(({}, [], None, "x")):
        root = tmp_path / f"bad{i}"
        _write_registry(str(root), bad)
        with pytest.raises(authz.AuthzError):
            authz.load_operators(str(root))
        with pytest.raises(decom.DecomError):
            decom.load_operators(str(root))
    # honours CLAUDE_PROJECT_DIR like the core reader
    old = os.environ.get("CLAUDE_PROJECT_DIR")
    os.environ["CLAUDE_PROJECT_DIR"] = str(good)
    try:
        assert decom.load_operators() == authz.load_operators()
    finally:
        if old is None:
            del os.environ["CLAUDE_PROJECT_DIR"]
        else:
            os.environ["CLAUDE_PROJECT_DIR"] = old


def _hook_commands(doc):
    cmds = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "command" and isinstance(v, str):
                    cmds.append(v)
                else:
                    walk(v)
        elif isinstance(o, list):
            for x in o:
                walk(x)
    walk(doc)
    return cmds


def test_infra_hook_commands_and_manifest_paths_resolve_inside_plugin():
    hooks = _json("plugins", "foundry-infra", "hooks", "hooks.json")
    cmds = _hook_commands(hooks)
    assert cmds, "the infra plugin registers at least one hook"
    root = os.path.realpath(INFRA)
    for c in cmds:
        first = c.split()[0].strip('"')
        first = first.replace("${CLAUDE_PLUGIN_ROOT}", root).replace('"', "")
        real = os.path.realpath(first)
        assert real.startswith(root + os.sep), c
        assert os.path.isfile(real), c
    manifest = _json("plugins", "foundry-infra", ".claude-plugin", "plugin.json")
    paths = [manifest["skills"]] + list(manifest["agents"])
    for p in paths:
        real = os.path.realpath(os.path.join(INFRA, p))
        assert real.startswith(root + os.sep) and os.path.exists(real), p


def test_infra_prose_names_core_skills_and_agents_by_namespace_not_path():
    """A reference to a core skill or agent uses `/foundry:<skill>` or `foundry:<agent>`, never a file path."""
    core_skill_path = re.compile(r"(?<![\w/.-])skills/[a-z0-9-]+/SKILL\.md")
    core_agent_path = re.compile(r"(?<![\w/.-])agents/(%s)\.md" % "|".join(CORE_AGENTS))
    for owner, path in _infra_prose_files():
        with open(path, encoding="utf-8") as f:
            text = f.read()
        assert not core_skill_path.search(text), f"{owner}: names a core skill by file path"
        assert not core_agent_path.search(text), f"{owner}: names a core agent by file path"


def test_infra_script_paths_and_imports_resolve_inside_plugin():
    """AC-FIS-5 locator: runs every argument-free sub-check, so it is red on a tree with no infra plugin."""
    assert os.path.isdir(os.path.join(INFRA, "scripts"))
    test_infra_script_paths_resolve_inside_plugin()
    test_infra_script_imports_stay_inside_plugin_or_stdlib_or_yaml()
    test_infra_hook_commands_and_manifest_paths_resolve_inside_plugin()
    test_infra_prose_names_core_skills_and_agents_by_namespace_not_path()


# ---------------------------------------------------------------------------------- AC-FIS-6

CORE_HOOK = os.path.join(REPO_ROOT, "hooks", "foundry-plugin-scripts-allow.py")
INFRA_HOOK = os.path.join(INFRA, "hooks", "foundry-plugin-scripts-allow.py")


def test_scripts_allow_copy_is_byte_identical():
    with open(CORE_HOOK, "rb") as a, open(INFRA_HOOK, "rb") as b:
        assert a.read() == b.read()
    assert os.access(INFRA_HOOK, os.X_OK)


def test_scripts_allow_copy_registered_as_pretooluse_bash():
    hooks = _json("plugins", "foundry-infra", "hooks", "hooks.json")
    regs = [g for g in hooks["hooks"]["PreToolUse"]
            if g["matcher"] == "Bash"
            and any(h["command"].endswith("/hooks/foundry-plugin-scripts-allow.py") for h in g["hooks"])]
    assert len(regs) == 1


def _decide(root, command, env_root=True):
    e = dict(os.environ)
    e.pop("CLAUDE_PLUGIN_ROOT", None)
    if env_root:
        e["CLAUDE_PLUGIN_ROOT"] = root
    hook = os.path.join(root, "hooks", "foundry-plugin-scripts-allow.py")
    p = subprocess.run([sys.executable, hook], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
                       capture_output=True, text=True, env=e, timeout=30)
    assert p.returncode == 0, p.stderr
    if not p.stdout.strip():
        return None
    return json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"]


@pytest.fixture()
def infra_cache_root(tmp_path):
    root = tmp_path / "home" / ".claude" / "plugins" / "cache" / "agentic-foundry" / "foundry-infra" / "1.0.0"
    (root / "hooks").mkdir(parents=True)
    (root / "scripts").mkdir()
    shutil.copy(INFRA_HOOK, root / "hooks" / "foundry-plugin-scripts-allow.py")
    for n in MOVED_SCRIPTS:
        (root / "scripts" / n).write_text("print('x')\n")
    other = tmp_path / "elsewhere" / "scripts"
    other.mkdir(parents=True)
    (other / "foundry_plan_model.py").write_text("print('x')\n")
    return {"root": str(root), "other": str(other)}


@pytest.mark.parametrize("env_root", [True, False])
def test_scripts_allow_copy_allows_a_plain_infra_script_call(infra_cache_root, env_root):
    r = infra_cache_root["root"]
    # env_root=False proves the copy resolves its root from its own file location
    assert _decide(r, f"python3 {r}/scripts/foundry-dashboard-fidelity.py --selftest", env_root) == "allow"
    assert _decide(r, f"{r}/scripts/foundry_plan_model.py", env_root) == "allow"


def test_scripts_allow_copy_gives_no_decision_for_decommission(infra_cache_root):
    r = infra_cache_root["root"]
    assert _decide(r, f"python3 {r}/scripts/foundry-decommission.py gate-check --register /tmp/r.yaml") is None


def test_scripts_allow_copy_gives_no_decision_outside_the_infra_root(infra_cache_root):
    r = infra_cache_root["root"]
    assert _decide(r, f"python3 {infra_cache_root['other']}/foundry_plan_model.py") is None
    assert _decide(r, f"python3 {r}/scripts/foundry_plan_model.py; rm x") is None


# ---------------------------------------------------------------------------------- AC-FIS-7

_SKIP_PREFIXES = ("specs/", ".git/")


def _tracked_files():
    rc, out = _git("ls-files")
    assert rc == 0
    return [p for p in out.splitlines() if p and os.path.isfile(os.path.join(REPO_ROOT, p))]


def test_no_old_namespace_reference_outside_stubs_and_changelog():
    stubs = {f"skills/{n}/SKILL.md" for n in MOVED_SKILLS}
    old = re.compile(r"(?<![-\w])/foundry:(%s)(?![A-Za-z0-9_-])|(?<![-\w])foundry:infra-engineer" % "|".join(MOVED_SKILLS))
    hits = []
    for rel in _tracked_files():
        if rel in stubs or rel == "CHANGELOG.md" or rel.startswith(_SKIP_PREFIXES):
            continue
        # this file names the old form on purpose
        if rel == "tests/test_foundry_infra_split.py":
            continue
        try:
            with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as f:
                text = f.read()
        except (UnicodeDecodeError, OSError):
            continue
        for m in old.finditer(text):
            hits.append(f"{rel}: {m.group(0)}")
    # the README migration section and the migration note name the OLD verb on purpose
    hits = [h for h in hits if not h.startswith("README.md:") and not h.startswith("docs/migration")]
    assert not hits, hits[:10]


def test_dispatch_and_verbs_quick_ref_use_the_new_namespace():
    with open(os.path.join(REPO_ROOT, "skills", "dispatch", "SKILL.md"), encoding="utf-8") as f:
        dispatch = f.read()
    assert "foundry-infra:infra-engineer" in dispatch
    with open(os.path.join(REPO_ROOT, "docs", "VERBS-QUICK-REF.md"), encoding="utf-8") as f:
        ref = f.read()
    for n in MOVED_SKILLS:
        assert f"`/foundry-infra:{n}`" in ref, n


# ---------------------------------------------------------------------------------- AC-FIS-8

def test_forwarding_stubs_disabled_and_name_new_verb():
    for n in MOVED_SKILLS:
        path = os.path.join(REPO_ROOT, "skills", n, "SKILL.md")
        fm, body = _frontmatter(path)
        assert fm["disable-model-invocation"] is True, n
        assert fm["name"] == n
        lines = [ln for ln in body.strip("\n").splitlines()]
        assert len(lines) <= 12, f"{n}: stub body has {len(lines)} lines"
        text = "\n".join(lines)
        assert f"/foundry-infra:{n}" in text, n
        assert INSTALL_CMD in text, n
        assert STUB_REMOVAL_RELEASE in text, n


# ---------------------------------------------------------------------------------- AC-FIS-9

def _doctor():
    return _load("scripts/foundry-doctor.py", "_fis_doctor")


def _tree_with_infra(tmp_path):
    root = tmp_path / "tree"
    for rel in (".claude-plugin", "hooks", "skills/a", "plugins/foundry-infra/.claude-plugin",
                "plugins/foundry-infra/hooks", "plugins/foundry-infra/skills/b"):
        (root / rel).mkdir(parents=True, exist_ok=True)
    (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "foundry", "version": "1.0.0"}))
    (root / "hooks" / "hooks.json").write_text(json.dumps({"hooks": {}}))
    (root / "skills" / "a" / "SKILL.md").write_text("---\nname: a\ndescription: d\n---\nbody\n")
    ip = root / "plugins" / "foundry-infra"
    (ip / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "foundry-infra", "version": "1.0.0"}))
    (ip / "hooks" / "hooks.json").write_text(json.dumps({"hooks": {}}))
    (ip / "skills" / "b" / "SKILL.md").write_text("---\nname: b\ndescription: d\n---\nbody\n")
    return root


def test_doctor_checks_cover_infra_tree(tmp_path):
    doc = _doctor()
    root = _tree_with_infra(tmp_path)
    ip = root / "plugins" / "foundry-infra"
    for fn in (doc.check_manifest, doc.check_hooks, doc.check_skills_frontmatter):
        ok, detail = fn(str(root))
        assert ok is True, detail
    # a failure in the infra manifest fails the manifest check and names the foundry-infra path
    (ip / ".claude-plugin" / "plugin.json").write_text("{not json")
    ok, detail = doc.check_manifest(str(root))
    assert ok is False and "foundry-infra" in detail
    (ip / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "foundry-infra"}))
    ok, detail = doc.check_manifest(str(root))
    assert ok is False and "foundry-infra" in detail
    # a missing hook script in the infra hooks.json fails the hooks check
    (ip / "hooks" / "hooks.json").write_text(json.dumps(
        {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "\"${CLAUDE_PLUGIN_ROOT}\"/hooks/nope.py"}]}]}}))
    ok, detail = doc.check_hooks(str(root))
    assert ok is False and "foundry-infra" in detail
    # broken infra skill frontmatter fails the frontmatter check
    (ip / "skills" / "b" / "SKILL.md").write_text("no frontmatter\n")
    ok, detail = doc.check_skills_frontmatter(str(root))
    assert ok is False and "foundry-infra" in detail
    # a tree without plugins/foundry-infra is unaffected
    shutil.rmtree(ip)
    for fn in (doc.check_manifest, doc.check_hooks, doc.check_skills_frontmatter):
        assert fn(str(root))[0] is True


# ---------------------------------------------------------------------------------- AC-FIS-10

def _advisory_project(tmp_path, with_lock, enabled):
    proj = tmp_path / "proj"
    (proj / ".foundry").mkdir(parents=True)
    (proj / ".claude").mkdir()
    if with_lock:
        (proj / ".foundry" / "stack-profile.lock").write_text(json.dumps({"profiles": [{"id": with_lock}]}))
    if enabled:
        (proj / ".claude" / "settings.json").write_text(json.dumps({"enabledPlugins": {"foundry-infra@agentic-foundry": True}}))
    return str(proj)


@pytest.fixture()
def clean_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    return home


def test_doctor_infra_plugin_advisory_never_changes_exit(tmp_path, clean_home):
    doc = _doctor()
    # an infra-binding profile locked, no scope enables foundry-infra -> advisory naming the install command
    proj = _advisory_project(tmp_path, "aws-eks-karpenter", enabled=False)
    ok, detail = doc.check_infra_plugin(REPO_ROOT, proj)
    assert ok is doc.ADVISORY and INSTALL_CMD in detail
    # enabled in a settings scope -> no advisory
    proj2 = _advisory_project(tmp_path / "b", "aws-eks-karpenter", enabled=True)
    ok, _ = doc.check_infra_plugin(REPO_ROOT, proj2)
    assert ok is True
    # enabled in the user scope -> no advisory
    (clean_home / ".claude").mkdir()
    (clean_home / ".claude" / "settings.json").write_text(json.dumps({"enabledPlugins": {"foundry-infra@agentic-foundry": True}}))
    ok, _ = doc.check_infra_plugin(REPO_ROOT, proj)
    assert ok is True
    (clean_home / ".claude" / "settings.json").unlink()
    # an app profile, or no lock: not needed
    proj3 = _advisory_project(tmp_path / "c", "node-web", enabled=False)
    assert doc.check_infra_plugin(REPO_ROOT, proj3)[0] is True
    proj4 = _advisory_project(tmp_path / "d", None, enabled=False)
    assert doc.check_infra_plugin(REPO_ROOT, proj4)[0] is True
    # the doctor's own exit code: run it as a process; the advisory row never makes it RED
    e = dict(os.environ, HOME=str(clean_home), CLAUDE_PROJECT_DIR=proj, CLAUDE_PLUGIN_ROOT=REPO_ROOT)
    p = subprocess.run([sys.executable, os.path.join(REPO_ROOT, "scripts", "foundry-doctor.py")],
                       capture_output=True, text=True, env=e, timeout=120)
    rows = [ln for ln in p.stdout.splitlines() if "infra-plugin:" in ln]
    assert len(rows) == 1 and rows[0].lstrip().startswith("[adv ]") and INSTALL_CMD in rows[0], p.stdout
    # the exit code equals the exit code of the same run with foundry-infra enabled (advisory-only difference)
    proj_on = _advisory_project(tmp_path / "e", "aws-eks-karpenter", enabled=True)
    e2 = dict(e, CLAUDE_PROJECT_DIR=proj_on)
    p2 = subprocess.run([sys.executable, os.path.join(REPO_ROOT, "scripts", "foundry-doctor.py")],
                        capture_output=True, text=True, env=e2, timeout=120)
    assert p.returncode == p2.returncode


# ---------------------------------------------------------------------------------- AC-FIS-11

def _release_tree(tmp_path, *, infra=None, infra_plugin_version="1.0.0", with_infra_dir=True):
    root = tmp_path / "rel"
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "foundry", "version": "1.0.0"}))
    core = {"name": "foundry", "version": "1.0.0",
            "source": {"source": "github", "repo": "o/r", "ref": "v1.0.0", "sha": "a" * 40}}
    plugins = [core]
    if infra is not None:
        entry = {"name": "foundry-infra", "version": "1.0.0",
                 "source": {"source": "git-subdir", "url": "o/r", "path": "plugins/foundry-infra",
                            "ref": "v1.0.0", "sha": "a" * 40}}
        for k, v in infra.items():
            if k == "version":
                entry["version"] = v
            else:
                entry["source"][k] = v
        plugins.append(entry)
    (root / ".claude-plugin" / "marketplace.json").write_text(json.dumps({"plugins": plugins}))
    if with_infra_dir:
        (root / "plugins" / "foundry-infra" / ".claude-plugin").mkdir(parents=True)
        (root / "plugins" / "foundry-infra" / ".claude-plugin" / "plugin.json").write_text(
            json.dumps({"name": "foundry-infra", "version": infra_plugin_version}))
    (root / "CHANGELOG.md").write_text("# Changelog\n\n## v1.0.0\n\n- first\n")
    return str(root)


def _cut():
    return _load("scripts/foundry-cut-release.py", "_fis_cut")


@pytest.mark.parametrize("field,kw", [
    ("version", {"version": "0.9.0"}),
    ("source.ref", {"ref": "v0.9.0"}),
    ("source.sha", {"sha": "b" * 40}),
])
def test_cut_release_preflight_refuses_divergent_infra_entry_and_names_field(tmp_path, field, kw):
    cut = _cut()
    tree = _release_tree(tmp_path, infra=kw)
    checks = cut.preflight(tree, "1.0.0", suite_runner=lambda t: (True, "stub"))
    row = [c for c in checks if c[0].startswith("foundry-infra pins agree")]
    assert len(row) == 1 and row[0][1] is False and field in row[0][2], checks


def test_cut_release_preflight_refuses_infra_plugin_json_version_drift(tmp_path):
    cut = _cut()
    tree = _release_tree(tmp_path, infra={}, infra_plugin_version="0.9.0")
    checks = cut.preflight(tree, "1.0.0", suite_runner=lambda t: (True, "stub"))
    row = [c for c in checks if c[0].startswith("foundry-infra pins agree")]
    assert row[0][1] is False and "plugins/foundry-infra plugin.json version" in row[0][2]


def test_cut_release_preflight_accepts_agreeing_infra_entry(tmp_path):
    cut = _cut()
    ok, detail = cut.infra_pin_divergence(_release_tree(tmp_path, infra={}))
    assert ok, detail


def test_cut_release_preflight_without_infra_keeps_the_single_plugin_checks(tmp_path):
    cut = _cut()
    tree = _release_tree(tmp_path, infra=None, with_infra_dir=False)
    checks = cut.preflight(tree, "1.0.0", suite_runner=lambda t: (True, "stub"))
    assert not [c for c in checks if c[0].startswith("foundry-infra")]


def test_cut_release_publish_plan_repins_both_entries_in_one_commit(tmp_path):
    cut = _cut()
    tree = _release_tree(tmp_path, infra={})
    plan = cut.publish_plan(tree, "1.0.0")
    edit = [s for s in plan if s.startswith("# edit .claude-plugin/marketplace.json")]
    assert len(edit) == 1 and "plugins[foundry-infra]" in edit[0] and "plugins[foundry]" in edit[0]
    commits = [s for s in plan if " commit -m " in s and ".claude-plugin/marketplace.json" in s]
    assert len(commits) == 1, "both entries land in ONE commit (the one path-scoped re-pin commit)"
    plan_single = cut.publish_plan(_release_tree(tmp_path / "s", infra=None, with_infra_dir=False), "1.0.0")
    edit_single = [s for s in plan_single if s.startswith("# edit .claude-plugin/marketplace.json")]
    assert "foundry-infra" not in edit_single[0]


def _git_repo_with(tmp_path, tree):
    for a in (["init", "-q", "-b", "main"], ["config", "user.email", "t@example.invalid"], ["config", "user.name", "t"],
              ["add", "-A"], ["commit", "-qm", "x"]):
        assert _git(*a, cwd=tree)[0] == 0
    return tree


@pytest.mark.parametrize("field,kw", [("version", {"version": "0.9.0"}), ("source.ref", {"ref": "v0.9.0"}),
                                      ("source.sha", {"sha": "b" * 40})])
def test_main_catalogue_refuses_divergent_infra_entry_and_names_field(tmp_path, field, kw):
    mcc = _load("scripts/foundry_main_catalogue.py", "_fis_mcc")
    tree = _git_repo_with(tmp_path, _release_tree(tmp_path, infra=kw))
    ok, detail = mcc.main_catalogue_coherence(tree)
    assert not ok and field in detail and "foundry-infra" in detail, detail


def test_main_catalogue_refuses_infra_plugin_json_version_drift(tmp_path):
    mcc = _load("scripts/foundry_main_catalogue.py", "_fis_mcc2")
    tree = _git_repo_with(tmp_path, _release_tree(tmp_path, infra={}, infra_plugin_version="0.9.0"))
    ok, detail = mcc.main_catalogue_coherence(tree)
    assert not ok and "plugin.json" in detail and "foundry-infra" in detail, detail


def test_main_catalogue_still_selects_the_foundry_entry_with_two_entries(tmp_path):
    mcc = _load("scripts/foundry_main_catalogue.py", "_fis_mcc3")
    m = _json(".claude-plugin", "marketplace.json")
    assert mcc.select_plugin_entry(m)["name"] == "foundry"
    cut = _cut()
    assert cut.select_plugin_entry(m)["name"] == "foundry"


def test_release_acceptance_validates_and_tags_the_infra_subtree(tmp_path, monkeypatch):
    acc = _load("scripts/foundry-release-acceptance.py", "_fis_acc")
    tree = _release_tree(tmp_path, infra={})
    calls = []

    class R:
        returncode, stdout, stderr = 0, "ok", ""

    monkeypatch.setattr(acc.shutil, "which", lambda n: "/usr/bin/claude")
    monkeypatch.setattr(acc, "_run", lambda cmd, **kw: (calls.append(cmd), R())[1])
    checks = acc._check_validators(tree)
    for sub in ("validate", "tag"):
        targets = [c[3] for c in calls if c[:3] == ["claude", "plugin", sub]]
        assert tree in targets and os.path.join(tree, "plugins", "foundry-infra") in targets, (sub, targets)
    assert any(c[2] == "validate" and "--strict" in c for c in calls)
    assert any(c[2] == "tag" and "--dry-run" in c for c in calls)
    assert all(c["ok"] for c in checks) and len(checks) == 4


def test_release_acceptance_checks_infra_hook_scripts_are_executable(tmp_path):
    acc = _load("scripts/foundry-release-acceptance.py", "_fis_acc2")
    tree = _release_tree(tmp_path, infra={})
    (tmp_path / "rel" / "hooks").mkdir()
    (tmp_path / "rel" / "hooks" / "hooks.json").write_text(json.dumps({"hooks": {}}))
    hdir = tmp_path / "rel" / "plugins" / "foundry-infra" / "hooks"
    hdir.mkdir()
    (hdir / "hooks.json").write_text(json.dumps(
        {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "\"${CLAUDE_PLUGIN_ROOT}\"/hooks/h.py"}]}]}}))
    script = hdir / "h.py"
    script.write_text("#!/usr/bin/env python3\n")
    script.chmod(0o644)
    bad = [c for c in acc._check_hooks_executable(tree) if not c["ok"]]
    assert bad and "plugins/foundry-infra/hooks/h.py" in bad[0]["name"], bad
    script.chmod(0o755)
    assert all(c["ok"] for c in acc._check_hooks_executable(tree))


def test_shipped_infra_hook_scripts_are_executable():
    """The real plugins/foundry-infra subtree: every hook script is present and executable."""
    acc = _load("scripts/foundry-release-acceptance.py", "_fis_acc3")
    rels = acc._hook_script_paths(REPO_ROOT, os.path.join("plugins", "foundry-infra"))
    assert rels == [os.path.join("plugins", "foundry-infra", "hooks", "foundry-plugin-scripts-allow.py")]
    for rel in rels:
        assert os.access(os.path.join(REPO_ROOT, rel), os.X_OK), rel


def test_release_tooling_refuses_divergent_infra_pins():
    """AC-FIS-11 locator: the release tooling knows the infra entry, and the real tree agrees with itself.
    Each refusal and each plan/acceptance part has its own named test above."""
    cut = _cut()
    assert callable(cut.infra_pin_divergence)
    ok, detail = cut.infra_pin_divergence(REPO_ROOT)
    assert ok, detail
    assert cut.infra_in_tree(REPO_ROOT) is True
    mcc = _load("scripts/foundry_main_catalogue.py", "_fis_mcc_loc")
    assert callable(mcc.main_catalogue_coherence)
    acc = _load("scripts/foundry-release-acceptance.py", "_fis_acc_loc")
    assert acc.INFRA_SUBDIR == os.path.join("plugins", "foundry-infra")


# ---------------------------------------------------------------------------------- AC-FIS-12

def _readme_section():
    with open(os.path.join(REPO_ROOT, "README.md"), encoding="utf-8") as f:
        text = f.read()
    sections = re.split(r"(?m)^## ", text)
    hits = [s for s in sections if s.startswith("Optional plugin: `foundry-infra`")]
    assert len(hits) == 1, "README.md needs exactly one section on the optional foundry-infra plugin"
    return hits[0]


def test_readme_section_names_install_command_namespace_change_and_all_22_verbs():
    sec = _readme_section()
    assert INSTALL_CMD in sec
    assert "/foundry:<name>" in sec and "/foundry-infra:<name>" in sec
    for n in MOVED_SKILLS:
        assert f"`/foundry-infra:{n}`" in sec, n


def test_readme_migration_names_stub_removal_release_and_stale_allow_rule_path():
    sec = _readme_section()
    assert STUB_REMOVAL_RELEASE in sec
    # R8: an adopter allow rule with the old script path is stale; the note gives the new path
    assert "cache/*/foundry/*/scripts/foundry-decommission.py" in sec
    assert "cache/*/foundry-infra/*/scripts/foundry-decommission.py" in sec
    assert "stale" in sec
    # review:#349 R1: the note must NOT tell adopters to allow the shell-running decommission script.
    assert "Do not add a new allow rule" in sec
    assert "Replace `foundry/*` with `foundry-infra/*`" not in sec


MUTATING_INFRA_VERBS = ["id-apply", "id-promote", "id-rollback", "infra-sandboxed-apply", "decommission-gate"]


def test_mutating_infra_verbs_stay_operator_typed():
    """Standing (review:#349 R3): the five mutating infra verbs keep disable-model-invocation at their new path."""
    for name in MUTATING_INFRA_VERBS:
        fm, _ = _frontmatter(os.path.join(INFRA, "skills", name, "SKILL.md"))
        assert fm.get("disable-model-invocation") is True, name


def test_meta_mutating_verb_check_convicts_a_model_invocable_skill(tmp_path):
    p = tmp_path / "SKILL.md"
    p.write_text("---\nname: id-apply\ndescription: x\n---\nbody\n", encoding="utf-8")
    fm, _ = _frontmatter(str(p))
    assert fm.get("disable-model-invocation") is not True


def test_changelog_gets_no_release_section_from_this_atom():
    """The deck adds the `## v1.21.0` section at release; the CHANGELOG text sits in the PR body."""
    base = _base_commit()
    if base is None:
        pytest.skip("no merge base in this checkout")
    rc, old = _git("show", f"{base}:CHANGELOG.md")
    with open(os.path.join(REPO_ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
        new = f.read()
    assert rc == 0
    heads = lambda t: re.findall(r"(?m)^## v[\d.]+", t)  # noqa: E731
    assert heads(new) == heads(old)


# ---------------------------------------------------------------------------------- AC-FIS-13

def test_core_version_and_foundry_pins_unchanged_vs_merge_base():
    base = _base_commit()
    if base is None:
        pytest.skip("no merge base in this checkout")
    rc, old_plugin = _git("show", f"{base}:.claude-plugin/plugin.json")
    rc2, old_mkt = _git("show", f"{base}:.claude-plugin/marketplace.json")
    if rc != 0 or rc2 != 0:
        pytest.skip("manifests not readable at the merge base")
    old_core = json.loads(old_plugin)["version"]
    old_entry = next(p for p in json.loads(old_mkt)["plugins"] if p["name"] == "foundry")
    new_entry = next(p for p in _json(".claude-plugin", "marketplace.json")["plugins"] if p["name"] == "foundry")
    assert _json(".claude-plugin", "plugin.json")["version"] == old_core
    assert new_entry["version"] == old_entry["version"]
    assert new_entry["source"]["ref"] == old_entry["source"]["ref"]
    assert new_entry["source"]["sha"] == old_entry["source"]["sha"]


# ---------------------------------------------------------------------------------- AC-FIS-14

def test_dispatch_stops_and_names_install_when_infra_agent_missing():
    with open(os.path.join(REPO_ROOT, "skills", "dispatch", "SKILL.md"), encoding="utf-8") as f:
        text = f.read()
    flat = " ".join(text.split())
    rule = re.search(r"\*\*Infra engineer needs `foundry-infra`\.\*\*(.*?)(?=\n   - `isolation)", text, re.S)
    assert rule, "dispatch must carry the infra-engineer stop rule"
    body = " ".join(rule.group(1).split())
    assert "foundry-infra:infra-engineer" in body and "not an available agent type" in body
    assert "STOP before you start a worker" in body
    assert INSTALL_CMD in body
    assert "Do NOT start another engineer agent in its place" in body
    assert flat.count(INSTALL_CMD) >= 1
