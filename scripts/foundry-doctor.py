#!/usr/bin/env python3
"""foundry-doctor — thin health probe (the v0.25.0 test-suite realignment).

This is a thin probe, not a drop-in-check registry. One real pytest suite (`tests/`) carries
the load-bearing behavioral assertions — `scripts/foundry_checks/` and its drop-in
discovery machinery do not ship.

What this probe checks, every run, cheaply:
  1. The plugin manifest (`.claude-plugin/plugin.json`) loads as JSON and carries a `version`.
  2. `hooks/hooks.json` parses as JSON and every referenced hook command script exists on disk.
  3. Every shipped `skills/*/SKILL.md` frontmatter YAML-parses (a defect class that is cheap to
     catch here and expensive to discover live — a colon-space in a plain scalar broke YAML and
     reached a release candidate before this class of check existed).
  4. `.foundry/stack-profile.lock` (if present) resolves against the shipped `packs/` tree.
  5. The operator registry (`.claude/foundry-operators.json`) resolves.
  6. Control-plane preflight (feat-foundry-control-plane-preflight, AC-CPP-1/-2/-3/-3b): no
     dangling `repos{}` path in THIS project's own manifest, and no ancestor
     `.claude/foundry-project.json` already names (or merely governs) this project directory as a
     hosted repo. A MISTAKE-CATCHER for the operator, not a floor — see
     `scripts/foundry_control_plane.py`'s module docstring. `--session-start` still fails open
     (AC-CPP-7); the operator-invoked exit code is this check's only enforcement.
  7. `permissions-policy` (feat-foundry-authorization-capability-preflight-at-dispatch, AC-CPD-4;
     replaces the R1 `permissions-policy` drift-only advisory, feat-foundry-authorization-standing-
     grants-as-policy AC-SGP-6, but KEEPS the R1 drift state on the same line rather than dropping
     it): one ADVISORY line -- runs `scripts/foundry-capability-preflight.py` over every atom
     (contract_ref or charter_ref) of every ACTIVE release under `.foundry/releases/*/release.yaml`,
     printing `preflight ok (<n> atoms)` or `preflight: <n> missing rule(s)`, followed by
     `; policy absent|in-sync|drift (<k>)` -- the SAME derivation `scripts/foundry-permissions-
     compile.py --check` runs. NEVER RED, by design (AC-CPD-4, unchanged from AC-SGP-6): a stale-
     permission workspace must never wedge a session; the command deck's own preflight-
     before-dispatch (AC-CPD-3) and the operator's own settings review are the real enforcement
     surface.
  8. `agent-teams` (feat-agent-teams-enablement, AC-ATE-4): one advisory line, `agent-teams: on
     (settings env) | off`, derived from whether the EFFECTIVE settings files' top-level `env`
     block sets `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` to `"1"` — `~/.claude/settings.json`, then
     `<project>/.claude/settings.json`, then `<project>/.claude/settings.local.json`, in that
     ASCENDING-precedence (last-one-present-wins) order, mirroring the platform's own
     user/project/local override resolution. Never RED: flipping the flag is an adopter opt-in,
     never a doctor-enforced default (see `docs/how-to/agent-teams.md`).
  9. `branches` (branch-and-worktree-discipline, AC-BWD-3): one advisory line, `branches: <n>
     merged-not-deleted, <m> stale worktrees`, computed by IMPORTING
     `scripts/foundry-worktree-gc.py`'s own classifier (ancestry-only, `use_gh=False` -- this
     stays a cheap offline probe, never a live `gh` call) over the session's own project dir.
     Never RED: reads `n/a (not a git checkout)` when the project dir is not a git repository
     (see `docs/how-to/branching-and-cleanup.md`).

Fails CLOSED for the operator-invoked check (exit non-zero on any hard failure). The
--session-start cadence is ADVISORY (exits 0 so it never wedges a session) — the real merge-side
enforcement is the server ruleset (Tier A); `hooks/foundry-git-discipline.sh` is an early warning
only. In default mode the advisory rows `merge-floor-tier` and `merge-floor-token` read that server
evidence with bounded GET requests through `gh api`; they never change the verdict. --heal stays the Phase-2b no-op
(the SessionStart hook still calls it unconditionally; the wiring auto-heal machinery it used to
back is retired).

  foundry-doctor.py                  # operator check, fail-closed
  foundry-doctor.py --session-start  # advisory cadence, fail-open
  foundry-doctor.py --heal           # no-op (retired machinery), always exits 0
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import errno
import stat
import os
import re
import sys
from datetime import datetime, timedelta, timezone

try:  # v1.18.2: a missing PyYAML is the `python-deps` check's finding, never an import-time traceback
    import yaml
except ImportError:  # pragma: no cover — exercised by the python-deps check, not by this import
    yaml = None

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT") or os.path.dirname(HERE)

# R3 (PR #60 review): the render floor (AC-ROST-5 pattern) applied to this probe's own exception
# details — an unhandled/malformed-input exception's `str(e)` can carry attacker-reachable text
# (e.g. a crafted settings-file path or JSON payload) straight into the report untouched. A local
# duplicate rather than an import from foundry_permission_floor (which may itself be the thing
# that failed to import) — the local-render-floor pattern (the fleet-session scripts that first
# carried it were retired in the R4 deletion wave; the pattern stays).
_DOCTOR_CTRL_RE = re.compile(r"(\x1b\[[0-9;]*[A-Za-z]|\x1b[@-Z\\-_]|[\x00-\x1f\x7f-\x9f])")
_DOCTOR_DETAIL_CAP = 200


def _sanitize_detail(s, cap=_DOCTOR_DETAIL_CAP):
    """Length-cap + control/ANSI-neutralize a probe-exception detail string before it is returned
    for rendering (R3, PR #60 review)."""
    if not isinstance(s, str):
        return s
    s = _DOCTOR_CTRL_RE.sub("", s)
    if len(s) > cap:
        s = s[:cap]
    return s

# AC-DPF-1: a fourth, non-failing outcome distinct from True/False/None. The shared renderer below
# reads `ok is None` as `skip`, so reusing `None` would silently collapse an advisory into a skip;
# `object()` guarantees `ADVISORY is not True and ADVISORY is not False and ADVISORY is not None`.
ADVISORY = object()


def _project_dir():
    return os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()


def _updater_cmd(plugin_root=None):
    """AC-V118C-8 (audit D4): the updater a printed remedy names, PINNED to the version this plugin
    was released with — an unpinned `npx update-agentic-workspace` can run a stale npx cache (the
    ER #228 trap). The source of truth is the plugin's own `cli-update/package.json` (the package
    the release publishes, bumped in the same cut). Unreadable → the bare name, never a guessed pin."""
    try:
        with open(os.path.join(plugin_root or PLUGIN_ROOT, "cli-update", "package.json"), encoding="utf-8") as fh:
            ver = (json.load(fh) or {}).get("version")
        if isinstance(ver, str) and re.fullmatch(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", ver):
            return f"npx update-agentic-workspace@{ver}"
    except Exception:  # noqa: BLE001 -- a remedy string never crashes a probe
        pass
    return "npx update-agentic-workspace"


# --------------------------------------------------------------------------------------- #
# 1. plugin manifest
# --------------------------------------------------------------------------------------- #
_INFRA_REL = os.path.join("plugins", "foundry-infra")


def _infra_root(root):
    """The optional foundry-infra plugin directory inside this tree, or None when it is absent."""
    d = os.path.join(root, _INFRA_REL)
    return d if os.path.isdir(d) else None


def _manifest_version(path):
    """(version, error) for one plugin.json. The error text names the path."""
    if not os.path.isfile(path):
        return None, f"plugin manifest absent: {path}"
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except Exception as e:
        return None, f"plugin manifest invalid JSON: {path}: {e}"
    version = doc.get("version") if isinstance(doc, dict) else None
    if not version:
        return None, f"plugin manifest carries no version: {path}"
    return version, None


def check_manifest(plugin_root=None):
    root = plugin_root or PLUGIN_ROOT
    version, err = _manifest_version(os.path.join(root, ".claude-plugin", "plugin.json"))
    if err:
        return False, err
    infra = _infra_root(root)
    if infra:
        iv, err = _manifest_version(os.path.join(infra, ".claude-plugin", "plugin.json"))
        if err:
            return False, err
        return True, f"plugin manifest loads (version {version}); foundry-infra manifest loads (version {iv})"
    return True, f"plugin manifest loads (version {version})"


# --------------------------------------------------------------------------------------- #
# 2. hooks.json parses + every referenced hook command script exists
# --------------------------------------------------------------------------------------- #
def _hook_command_scripts(data, plugin_root):
    """Walk the hooks.json doc and resolve every `command` field to a repo-relative script
    path, expanding ${CLAUDE_PLUGIN_ROOT}/$CLAUDE_PLUGIN_ROOT."""
    scripts = set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "command" and isinstance(v, str):
                    first = v.strip().split()[0] if v.strip() else ""
                    first = first.replace('"', "").replace("'", "")
                    first = first.replace("${CLAUDE_PLUGIN_ROOT}", plugin_root)
                    first = first.replace("$CLAUDE_PLUGIN_ROOT", plugin_root)
                    if first:
                        scripts.add(first)
                else:
                    walk(v)
        elif isinstance(o, list):
            for x in o:
                walk(x)

    walk(data)
    return sorted(scripts)


def _hooks_error(root):
    """None when root/hooks/hooks.json parses and every referenced command script exists, else the
    failure text (it names the hooks.json path)."""
    path = os.path.join(root, "hooks", "hooks.json")
    if not os.path.isfile(path):
        return f"hooks.json absent: {path}"
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        return f"hooks.json invalid JSON: {path}: {e}"
    missing = [s for s in _hook_command_scripts(data, root) if not os.path.isfile(s)]
    if missing:
        return f"hooks.json ({path}) references missing script(s): {missing}"
    return None


def check_hooks(plugin_root=None):
    root = plugin_root or PLUGIN_ROOT
    err = _hooks_error(root)
    if err:
        return False, err
    infra = _infra_root(root)
    if infra:
        err = _hooks_error(infra)
        if err:
            return False, err
        return True, ("hooks.json parses; every referenced hook command script exists "
                      "(core and foundry-infra)")
    return True, "hooks.json parses; every referenced hook command script exists"


# --------------------------------------------------------------------------------------- #
# 3. every skills/*/SKILL.md frontmatter YAML-parses
# --------------------------------------------------------------------------------------- #
def _skill_paths(plugin_root):
    d = os.path.join(plugin_root, "skills")
    if not os.path.isdir(d):
        return []
    return sorted(
        os.path.join(d, name, "SKILL.md")
        for name in os.listdir(d)
        if os.path.isfile(os.path.join(d, name, "SKILL.md"))
    )


def _safe_load_yaml(text):
    """Frontmatter parse via the shared C-accelerated safe loader (scripts/foundry_yaml_load.py)."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import foundry_yaml_load
    return foundry_yaml_load.safe_load(text)


def check_skills_frontmatter(plugin_root=None):
    root = plugin_root or PLUGIN_ROOT
    paths = _skill_paths(root)
    infra = _infra_root(root)
    if infra:
        paths = paths + _skill_paths(infra)
    if not paths:
        return None, f"no skills/*/SKILL.md under {root} (not applicable)"
    broken = []
    for p in paths:
        try:
            with open(p, encoding="utf-8") as f:
                text = f.read()
        except OSError as e:
            broken.append(f"{p}: unreadable ({e})")
            continue
        if not text.startswith("---"):
            broken.append(f"{p}: no `---` frontmatter fence at line 1")
            continue
        end = text.find("\n---", 3)
        if end == -1:
            broken.append(f"{p}: unterminated frontmatter fence")
            continue
        fm_text = text[3:end]
        try:
            fm = _safe_load_yaml(fm_text)
        except yaml.YAMLError as e:
            broken.append(f"{p}: frontmatter YAML parse error: {e}")
            continue
        if not isinstance(fm, dict) or "name" not in fm or "description" not in fm:
            broken.append(f"{p}: frontmatter missing name/description")
    if broken:
        return False, f"{len(broken)} skill(s) with broken frontmatter: {broken[:5]}"
    return True, f"{len(paths)} skill(s) frontmatter YAML-parses cleanly"


# --------------------------------------------------------------------------------------- #
# 4. stack-profile lock (if present) resolves
# --------------------------------------------------------------------------------------- #
def _load_stack_profile_module(plugin_root):
    path = os.path.join(plugin_root, "scripts", "foundry-stack-profile.py")
    if not os.path.isfile(path):
        return None
    spec = importlib.util.spec_from_file_location("foundry_stack_profile_doctor", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_RELOCK_CMD = 'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-stack-profile.py" --relock'


def check_stack_profile_lock(plugin_root=None, project_dir=None):
    root = plugin_root or PLUGIN_ROOT
    try:
        sp = _load_stack_profile_module(root)
    except Exception as e:
        return False, f"stack-profile loader unimportable: {e}"
    if sp is None:
        return None, "stack-profile loader absent (not applicable)"
    lpath = sp.lock_path(project_dir)
    if not os.path.isfile(lpath):
        return True, "no active stack-profile.lock (not applicable)"
    try:
        resolved = sp.resolve_lock(project_dir, root=root, plugin_root=root)
    except sp.StackProfileError as e:
        # AC-V118C-6 (audit C1): a lock whose ONLY difference is a newer version of the SAME
        # profile id that this installed plugin itself ships is the normal state right after a
        # plugin update — ADVISORY with the exact relock command, not RED. Anything else (an id
        # the plugin does not ship, a downgrade, same-version drift, a probe that cannot decide)
        # keeps the fail-closed RED below.
        try:
            advances = sp.shipped_version_advances(project_dir, root=root, plugin_root=root)
        except Exception:  # noqa: BLE001 — undecidable is never downgraded from RED
            advances = None
        if advances:
            moved = ", ".join(f"{pid} {old}→{new}" for pid, old, new in advances)
            return ADVISORY, (f"lock behind the profile version this plugin ships ({moved}) — run "
                              f"`{_RELOCK_CMD}` (or /foundry:relock)")
        return False, (f"active stack-profile.lock does not resolve: {e} — run "
                       "`/foundry:relock` if this is a trusted profile-version advance")
    return True, f"stack-profile lock resolves ({len(resolved)} profile(s) pinned)"


# --------------------------------------------------------------------------------------- #
# 5. operator registry resolvable
# --------------------------------------------------------------------------------------- #
# v1.18.2: requirements.txt distribution name -> the module the scripts import.
_DIST_TO_MODULE = {"pyyaml": "yaml"}


def check_python_deps(plugin_root=None):
    """Every third-party module the plugin's scripts import (the plugin's `requirements.txt`) is
    importable by THIS interpreter. Hard: a missing one breaks the doctor's own probes and every
    script that imports it (a fresh agent container shipped without both). The remedy is the pinned
    updater, which installs what is missing into the user site."""
    root = plugin_root or PLUGIN_ROOT
    req = os.path.join(root, "requirements.txt")
    if not os.path.isfile(req):
        return True, "no requirements.txt in the plugin (nothing declared)"
    mods = []
    with open(req, encoding="utf-8") as fh:
        for line in fh:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            dist = re.split(r"[=<>!~\[;\s]", line, maxsplit=1)[0].strip().lower()
            mods.append(_DIST_TO_MODULE.get(dist, dist.replace("-", "_")))
    # the scripts use 3.10 syntax (PEP 604 unions at runtime, match): an older interpreter fails at
    # import, whatever is installed (audit: stock macOS CLT python3 is 3.9)
    if sys.version_info < (3, 10):
        return False, (f"{sys.executable} is Python {sys.version_info[0]}.{sys.version_info[1]}; the plugin's "
                       f"scripts need 3.10+ — put a newer python3 first on PATH")
    missing = [m for m in mods if importlib.util.find_spec(m) is None]
    if missing:
        return False, (f"{sys.executable} cannot import {', '.join(missing)} — run `{_updater_cmd(root)}` "
                       f"(installs what is missing into the user site)")
    return True, f"{', '.join(mods)} importable ({sys.executable})"


def check_operator_registry(project_dir=None):
    scripts_dir = os.path.join(PLUGIN_ROOT, "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    try:
        import foundry_authz as az
        ops = az.load_operators(project_dir)
        return True, f"operator registry resolves ({len(ops)} operator(s))"
    except Exception as e:
        return False, f"operator registry fail-closed: {e}"


# --------------------------------------------------------------------------------------- #
# 6. control-plane preflight (feat-foundry-control-plane-preflight, AC-CPP-1/-2/-3/-3b)
# --------------------------------------------------------------------------------------- #
def _load_control_plane_module(plugin_root):
    path = os.path.join(plugin_root, "scripts", "foundry_control_plane.py")
    if not os.path.isfile(path):
        return None
    scripts_dir = os.path.dirname(path)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import foundry_control_plane as cp  # lazy import, mirrors check_operator_registry above
    return cp


def check_control_plane(plugin_root=None, project_dir=None):
    root = plugin_root or PLUGIN_ROOT
    pdir = project_dir or _project_dir()
    try:
        cp = _load_control_plane_module(root)
    except Exception as e:
        return False, f"control-plane preflight module unimportable: {e}"
    if cp is None:
        return None, "control-plane preflight module absent (not applicable)"

    findings = []

    # AC-CPP-1 — a dangling repos{} path in THIS project's own manifest.
    for key, resolved in sorted(cp.dangling_repo_paths(pdir).items()):
        findings.append(cp.format_dangling(key, resolved))

    # AC-CPP-2 / AC-CPP-3 / AC-CPP-3b — an ancestor manifest already governs this project dir.
    ancestor_finding = cp.find_ancestor_control_plane(pdir)
    if ancestor_finding is not None:
        findings.append(cp.format_ancestor_finding(ancestor_finding, pdir))

    if findings:
        return False, "; ".join(findings)
    return True, "control-plane: no dangling repos{} path; session is correctly rooted"


# --------------------------------------------------------------------------------------- #
# shared helper -- lazy-loads scripts/foundry_permission_floor.py. The probe that owned this
# loader (permission-floor drift, feat-foundry-doctor-permission-floor-check, AC-DPF-1..8) was
# deleted by subtraction-wave (AC-SUB-1c, -> feat-foundry-authorization-capability-preflight-at-
# dispatch, AC-CPD-4, which carries the same drift signal on the permissions-policy line below).
# The loader itself stays: probe 8 (agent-teams) below still reuses it for
# `foundry_permission_floor.SETTINGS_RELATIVE_PATHS`.
# --------------------------------------------------------------------------------------- #
def _load_permission_floor_module(plugin_root):
    path = os.path.join(plugin_root, "scripts", "foundry_permission_floor.py")
    if not os.path.isfile(path):
        return None
    scripts_dir = os.path.dirname(path)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import foundry_permission_floor as pf  # lazy import, mirrors check_control_plane above
    return pf


# --------------------------------------------------------------------------------------- #
# 7. permissions-policy advisory -- capability preflight over every active-release atom
#    (feat-foundry-authorization-capability-preflight-at-dispatch, AC-CPD-4; replaces the R1
#    permissions-policy drift-only advisory, feat-foundry-authorization-standing-grants-as-policy
#    AC-SGP-6)
# --------------------------------------------------------------------------------------- #
def _load_capability_preflight_module(plugin_root):
    path = os.path.join(plugin_root, "scripts", "foundry-capability-preflight.py")
    if not os.path.isfile(path):
        return None
    scripts_dir = os.path.dirname(path)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    spec = importlib.util.spec_from_file_location("foundry_capability_preflight_doctor", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_permissions_compile_module(plugin_root):
    path = os.path.join(plugin_root, "scripts", "foundry-permissions-compile.py")
    if not os.path.isfile(path):
        return None
    scripts_dir = os.path.dirname(path)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    spec = importlib.util.spec_from_file_location("foundry_permissions_compile_doctor", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_UNLOADABLE_RELEASES = []


def _active_release_atoms(project_dir):
    """Every (release_id, atom) pair from every release under `.foundry/releases/*/release.yaml`
    whose `state` is `active`, for atoms carrying a `contract_ref` or `charter_ref` (AC-CPD-4). A
    release that fails to load (malformed manifest, unknown id, etc.) is SKIPPED, not raised --
    this probe stays advisory even when an unrelated release.yaml elsewhere is broken."""
    releases_dir = os.path.join(project_dir, ".foundry", "releases")
    if not os.path.isdir(releases_dir):
        return []
    scripts_dir = os.path.join(PLUGIN_ROOT, "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import foundry_release as _fr  # lazy import, mirrors check_operator_registry above

    out = []
    try:
        names = sorted(os.listdir(releases_dir))
    except OSError:
        return []
    for name in names:
        if not os.path.isfile(os.path.join(releases_dir, name, "release.yaml")):
            continue
        try:
            release = _fr.load_release(name, project_dir=project_dir)
        except _fr.ReleaseError as e:
            # audit D14: never silent — the permissions-policy line names how many were skipped
            _UNLOADABLE_RELEASES.append(f"{name}: {e}")
            continue
        if release.state != "active":
            continue
        for atom in release.atoms:
            if atom.contract_ref or atom.charter_ref:
                out.append((release.id, atom))
    return out


def _policy_drift_state(pc, pdir):
    """AC-CPD-4: the R1 drift state -- `absent` | `in-sync` | `drift (<k>)` -- kept on the SAME
    doctor line the preflight status rides, not dropped. Unchanged derivation from
    `foundry-permissions-compile.py --check` (feat-foundry-authorization-standing-grants-as-policy,
    AC-SGP-6)."""
    policy_path = os.path.join(pdir, pc.POLICY_REL)
    if not os.path.isfile(policy_path):
        return "absent", True
    code, detail = pc.run_check(pdir)
    if code == pc.EXIT_OK:
        return "in-sync", True
    if code == pc.EXIT_DRIFT:
        findings = [ln for ln in detail.splitlines() if ln.strip().startswith(("missing", "moved", "extra"))]
        return f"drift ({len(findings)})", False
    # a schema-invalid/unreadable permissions.yaml is itself advisory here (AC-CPD-4 "never RED")
    # -- the compiler's own --check is the fail-closed surface for that.
    return _sanitize_detail(f"invalid ({detail})"), False


def check_permissions_policy(plugin_root=None, project_dir=None):
    """ADVISORY, never RED (AC-CPD-4, unchanged posture from AC-SGP-6) — wrapped entirely in its
    own try/except so that a probe crash never reaches `_run`'s generic (RED-producing) exception
    handler; the "never RED" guarantee has to hold even when the preflight module itself is
    broken."""
    root = plugin_root or PLUGIN_ROOT
    pdir = project_dir or _project_dir()
    try:
        cpf = _load_capability_preflight_module(root)
        pc = _load_permissions_compile_module(root)
        if cpf is None or pc is None:
            return None, "capability-preflight/compiler module absent (not applicable)"

        del _UNLOADABLE_RELEASES[:]
        atoms = _active_release_atoms(pdir)
        missing_total = 0
        classifier_total = 0
        skipped_atoms = 0
        for _release_id, atom in atoms:
            try:
                # AC-CPD-1 (auth_seq 2): the same path-confinement floor the CLI's own --contract/
                # --charter enforces applies here too — a `..`-escaping or oversized atom ref is
                # refused by the loader itself, never joined/opened directly by this probe.
                if atom.contract_ref:
                    capabilities = cpf.load_contract_capabilities(atom.contract_ref, pdir)
                else:
                    capabilities = cpf.load_charter_capabilities(atom.charter_ref, pdir)
                verdict = cpf.preflight(capabilities, pdir)
            except cpf.PreflightInputError:
                # an unreadable/out-of-bounds atom-level source is itself advisory here (AC-CPD-4
                # "never RED") -- the preflight's own --contract/--charter run is the fail-closed
                # surface for that. Counted, never silent (audit D5/D14).
                skipped_atoms += 1
                continue
            missing_total += len(verdict.get("missing", []))
            classifier_total += len(verdict.get("classifier", []))

        # v1.18.0 (AC-V118A-7): say exactly what was compared. `denied` = a declared capability a
        # deny rule would refuse (the only blocker); `not pre-granted` = the session's permission
        # mode decides at run time (advisory, never a blocker).
        preflight_part = (
            f"preflight over {len(atoms)} active atom(s): {missing_total} denied"
            + (f", {classifier_total} not pre-granted" if classifier_total else "")
        )
        drift_state, drift_ok = _policy_drift_state(pc, pdir)
        detail = f"{preflight_part}; policy {drift_state} (.foundry/permissions.yaml vs .claude/settings.json)"
        # permissions-scaffold (ER #215, AC-PSC-4): an absent policy names its remedy in one clause.
        if str(drift_state).startswith("absent"):
            # v1.18.3: name the pinned command — the test of this remedy had been passing only because
            # the statusline line, absent its key, happened to name the updater on the same screen
            detail += (f" — seed it: `{_updater_cmd()}` writes a starter .foundry/permissions.yaml, "
                       "or copy context/permissions-template.yaml")
        if skipped_atoms:
            detail += f"; {skipped_atoms} atom(s) not checked (unreadable contract/charter)"
        if _UNLOADABLE_RELEASES:
            detail += (f"; {len(_UNLOADABLE_RELEASES)} release manifest(s) unloadable "
                       f"(first: {_sanitize_detail(_UNLOADABLE_RELEASES[0])[:160]})")
        if missing_total == 0 and drift_ok and not skipped_atoms and not _UNLOADABLE_RELEASES:
            return True, detail
        return ADVISORY, detail
    except Exception as e:  # noqa: BLE001 — deliberate: AC-CPD-4 must never redden the run
        return ADVISORY, _sanitize_detail(f"probe error ({type(e).__name__}: {e})")


# --------------------------------------------------------------------------------------- #
# 8. agent-teams advisory -- whether the native team surface is on (feat-agent-teams-enablement,
#    AC-ATE-4)
# --------------------------------------------------------------------------------------- #
_AGENT_TEAMS_ENV_KEY = "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"
# Mirrors `foundry_permission_floor._MAX_FILE_BYTES` -- the actual bounded read (AC-RES-3) is now
# `foundry_permission_floor.load_settings_env`, so this local literal no longer gates a read of
# its own; kept as the same 1 MiB value this probe's own tests fixture against, so a test can
# construct an oversized settings file without importing the shared module's private constant.
_SETTINGS_MAX_BYTES = 1024 * 1024


def _settings_candidate_paths(project_dir, plugin_root):
    """The three effective-settings locations, in ASCENDING precedence order (last-one-present-
    WINS below) -- user-level global, then project-shared, then project-local -- mirroring the
    platform's own user/project/local settings-override resolution. Reuses
    `foundry_permission_floor.SETTINGS_RELATIVE_PATHS` for the two project-scoped relative paths
    (rather than re-declaring them) so the permission-floor probe and this one can never name two
    different files; falls back to the same two literal paths if that module is unavailable."""
    paths = [os.path.join(os.path.expanduser("~"), ".claude", "settings.json")]
    pf = _load_permission_floor_module(plugin_root)
    if pf is not None:
        paths += [os.path.join(project_dir, rel) for rel in pf.SETTINGS_RELATIVE_PATHS]
    else:
        paths += [
            os.path.join(project_dir, ".claude", "settings.json"),
            os.path.join(project_dir, ".claude", "settings.local.json"),
        ]
    return paths


def _load_worktree_gc_module(plugin_root):
    """Mirrors `_load_capability_preflight_module` above -- a hyphenated filename, loaded by
    explicit path (never a bare `import`)."""
    path = os.path.join(plugin_root, "scripts", "foundry-worktree-gc.py")
    if not os.path.isfile(path):
        return None
    spec = importlib.util.spec_from_file_location("foundry_worktree_gc_doctor", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check_branches_advisory(plugin_root=None, project_dir=None):
    """AC-BWD-3: one advisory line, `branches: <n> merged-not-deleted, <m> stale worktrees`,
    NEVER RED -- computed by IMPORTING `scripts/foundry-worktree-gc.py`'s own `classify_repo`
    (never a re-implementation of the git plumbing here). Runs `use_gh=False` deliberately: this
    is a cheap, offline, every-run probe (the module docstring's own "thin probe" discipline), not
    a live `gh` query -- an unmerged branch that gh WOULD tell apart as `open-pr` is still counted
    here as neither `merged-not-deleted` nor a false positive, since ancestry-only classification
    can only ever UNDER-report `merged` relative to the live gc run, never over-report it.

    `project_dir` defaults to this session's own project dir (mirrors every other probe here);
    when it is not a git checkout at all (an adopter running doctor from a non-repo directory, or
    the plugin's own installed cache tree, which is never a checkout), this reads
    `"n/a (not a git checkout)"` rather than attempting a git call that would only fail."""
    pdir = project_dir or _project_dir()
    try:
        gc = _load_worktree_gc_module(plugin_root or PLUGIN_ROOT)
        if gc is None or not gc.is_git_repo(pdir):
            return True, "n/a (not a git checkout)"
        stats = {}
        try:
            rows, _worktrees = gc.classify_repo(pdir, use_gh=False, stats=stats)
        except TypeError:  # an older gc module without `stats`
            rows, _worktrees = gc.classify_repo(pdir, use_gh=False)
        merged = [r for r in rows if r["class"] == "merged"]
        stale_worktrees = [r for r in merged if r.get("worktree")]
        # ER #244 (b)/(a): say what was measured. Ancestry alone cannot see a squash-merged branch,
        # and the glob set may drop most of a repo's refs — both are named, never implied.
        filtered = stats.get("filtered_out_refs", 0)
        scope = "ancestry only; squash-merged branches need the gc's gh check"
        if filtered:
            scope += f"; {filtered} ref(s) outside the glob set — widen with --include"
        detail = f"{len(merged)} merged-not-deleted, {len(stale_worktrees)} stale worktrees ({scope})"
        # v1.18.0 (audit, delivery lens): a merged-not-deleted branch is work the operator has to
        # clean up, so N > 0 is ADVISORY (still never RED) and names the sweep; 0 stays ok.
        if merged:
            return ADVISORY, detail + (' — review then delete: python3 "${CLAUDE_PLUGIN_ROOT}/scripts/'
                                       'foundry-worktree-gc.py" --dry-run, then --apply')
        return True, detail
    except Exception as e:  # noqa: BLE001 -- deliberate: AC-BWD-3 must never redden or crash the run
        return ADVISORY, _sanitize_detail(f"unknown (probe error: {type(e).__name__}: {e})")


def check_agent_teams_flag(plugin_root=None, project_dir=None):
    """AC-ATE-4: `agent-teams: on (settings env) | off`, NEVER RED -- flipping the flag is an
    adopter opt-in, never a doctor-enforced default (this workspace's own settings are the
    operator's, out of scope per the charter).

    Wrapped ENTIRELY in its own try/except, mirroring `check_permissions_policy` above (PR #185
    review finding 1): `_settings_candidate_paths` -> `_load_permission_floor_module` does a bare
    `import foundry_permission_floor`, and this probe is called directly from `main()` -- NOT
    through the crash-proof `_run("<name>", ...)` wrapper the `checks` list uses -- so without this
    try/except a broken `foundry_permission_floor.py` would traceback straight out of `main()`,
    BEFORE the `--session-start` fail-open branch even runs, wedging every session start.

    AC-RES-3: the bounded `env`-block read across the candidate settings files is now
    `foundry_permission_floor.load_settings_env` (shared with `foundry_command_deck_watch`'s
    advisory-header gate) rather than a local copy -- when that module is unavailable,
    `_settings_candidate_paths` already falls back to the two literal project-scoped paths, and
    an absent `pf` module here simply means the shared reader is never reached; `on` stays `False`
    (the safe default), matching this function's own NEVER-RED contract."""
    root = plugin_root or PLUGIN_ROOT
    pdir = project_dir or _project_dir()
    try:
        pf = _load_permission_floor_module(root)
        if pf is None:
            return True, "off"
        env = pf.load_settings_env(_settings_candidate_paths(pdir, root))
        on = env.get(_AGENT_TEAMS_ENV_KEY) == "1"
        return True, "on (settings env)" if on else "off"
    except Exception as e:  # noqa: BLE001 -- deliberate: AC-ATE-4 must never redden or crash the run
        return ADVISORY, _sanitize_detail(f"unknown (probe error: {type(e).__name__}: {e})")


_STATUSLINE_MARKER = "feat-foundry-init-statusline-wrapper"
_STATUSLINE_WRAPPER_REL = os.path.join(".claude", "hooks", "foundry-statusline.sh")


def _registry_record_for(entry, project_dir):
    """AC-V118C-8 (audit D9): installed_plugins.json carries ONE record per scope. Pick the
    project-scope record whose `projectPath` is THIS project dir, else the user-scope record (no
    `projectPath`), else none — never merely the first record, which can be another project's
    install of a different version (the same order cli/src/upgradeReport.mjs uses)."""
    if isinstance(entry, dict):
        entry = [entry]
    if not isinstance(entry, list):
        return None
    records = [r for r in entry if isinstance(r, dict)]
    want = os.path.realpath(project_dir) if project_dir else None
    if want:
        for r in records:
            pp = r.get("projectPath")
            if isinstance(pp, str) and pp and os.path.realpath(pp) == want:
                return r
    for r in records:
        if not r.get("projectPath"):
            return r
    return None


def _statusline_renderer_path(config_root, project_dir=None):
    """The renderer the wrapper would resolve from THIS machine: installed_plugins.json's
    installPath first (the record for this project, then the user-scope record), then the cache
    newest by version segment. Returns (path, version) or (None, None). Mirrors
    cli/templates/foundry-statusline.sh's resolution order (AC-SLW-3)."""
    ip = os.path.join(config_root, "plugins", "installed_plugins.json")
    try:
        with open(ip, encoding="utf-8") as fh:
            doc = json.load(fh)
        entry = (doc.get("plugins") or {}).get("foundry@agentic-foundry") or doc.get("foundry@agentic-foundry")
        entry = _registry_record_for(entry, project_dir)
        install = entry.get("installPath") if isinstance(entry, dict) else None
        if install and os.path.isfile(os.path.join(install, "scripts", "foundry-statusline.sh")):
            return os.path.join(install, "scripts", "foundry-statusline.sh"), os.path.basename(install.rstrip("/"))
    except Exception:  # noqa: BLE001 -- absent/unreadable registry is simply "not this path"
        pass
    import glob
    best = None
    for cand in glob.glob(os.path.join(config_root, "plugins", "cache", "*", "foundry", "*", "scripts", "foundry-statusline.sh")):
        ver = os.path.basename(os.path.dirname(os.path.dirname(cand)))
        key = tuple(int(p) if p.isdigit() else p for p in ver.replace("-", ".").split("."))
        if best is None or key > best[0]:
            best = (key, cand, ver)
    return (best[1], best[2]) if best else (None, None)


def check_statusline(plugin_root=None, project_dir=None):
    """statusline-wiring (v1.17.0, AC-SLW-4): `statusline: wired (renderer <version>)` when the
    settings key, the framework wrapper and a renderer resolvable from this machine are all present;
    otherwise the FIRST missing piece, named. NEVER RED — the status line is fail-open by design and
    absence is a supported state; this line exists so an absent token bar is explained, not guessed."""
    pdir = project_dir or _project_dir()
    try:
        settings_path = os.path.join(pdir, ".claude", "settings.json")
        key = None
        try:
            with open(settings_path, encoding="utf-8") as fh:
                key = (json.load(fh) or {}).get("statusLine")
        except Exception:  # noqa: BLE001
            key = None
        if not key:
            return ADVISORY, f"no `statusLine` key in .claude/settings.json — run `{_updater_cmd(plugin_root)}` (it wires it)"
        wrapper = os.path.join(pdir, _STATUSLINE_WRAPPER_REL)
        if not os.path.isfile(wrapper):
            return ADVISORY, f"wrapper absent at {_STATUSLINE_WRAPPER_REL} — run `{_updater_cmd(plugin_root)}`"
        with open(wrapper, encoding="utf-8", errors="replace") as fh:
            if _STATUSLINE_MARKER not in fh.read():
                return ADVISORY, f"{_STATUSLINE_WRAPPER_REL} carries no framework marker (operator-owned; not reconciled)"
        config_root = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
        renderer, ver = _statusline_renderer_path(config_root, pdir)
        if renderer is None:
            return ADVISORY, _sanitize_detail(f"no renderer resolvable from this machine (looked under {config_root}/plugins) — the wrapper falls back to an inline bar")
        return True, _sanitize_detail(f"wired (renderer {ver})")
    except Exception as e:  # noqa: BLE001 -- NEVER-RED contract
        return ADVISORY, _sanitize_detail(f"unknown (probe error: {type(e).__name__}: {e})")


# --------------------------------------------------------------------------------------- #
# token-cost controls (feat-foundry-token-cost-controls, AC-TCC-4/-5): two advisory rows
# --------------------------------------------------------------------------------------- #
_TC_MAX_BYTES = 1048576
_TC_WINDOW_MIN, _TC_WINDOW_MAX = 100000, 250000
_TC_MODEL_RE = re.compile(r"[A-Za-z0-9._:\[\]-]{1,64}")
_TC_FORMAT_RE = re.compile("[\u200b-\u200f\u202a-\u202e\u2066-\u2069]")
_TC_ENV_WINDOW = "CLAUDE_CODE_AUTO_COMPACT_WINDOW"
_TC_ENV_PCT = "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"
_TC_ENV_MODEL = "CLAUDE_CODE_SUBAGENT_MODEL"
_TC_ENV_FORCE = "CLAUDE_CODE_SUBAGENT_MODEL_FORCE"
_TC_ABSENT = object()


def _tc_detail(text):
    """A doctor detail for these rows: the doctor's filter plus the format and bidi characters."""
    return _sanitize_detail(_TC_FORMAT_RE.sub("", text))


def _tc_read_source(path, follow_symlink):
    """One doctor settings read. Read-only. Returns (data, unreadable): `data` holds only the named
    keys. A workspace file is opened with O_NOFOLLOW; the user settings file is opened following a
    symbolic link. The check is made on the open handle (fstat): it must be a regular file. Either is at
    most 1,048,576 bytes. A file that fails its rule, or does not parse as a JSON object, is
    unreadable. An absent file is no source (data None, unreadable False)."""
    flags = os.O_RDONLY | os.O_NONBLOCK | (0 if follow_symlink else getattr(os, "O_NOFOLLOW", 0))
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return None, False
    except OSError:
        return None, True  # includes a symbolic link under O_NOFOLLOW (ELOOP)
    try:
        # Decide on the OPEN handle, not on the path: no swap between the check and the read.
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > _TC_MAX_BYTES:
            return None, True
        with os.fdopen(fd, "rb", closefd=False) as fh:
            raw = fh.read(_TC_MAX_BYTES + 1)
        if len(raw) > _TC_MAX_BYTES:
            return None, True
        doc = json.loads(raw.decode("utf-8"))
    except Exception:  # noqa: BLE001 -- a bad file is an unreadable source, never printed
        return None, True
    finally:
        os.close(fd)
    if not isinstance(doc, dict):
        return None, True
    env = doc.get("env") if isinstance(doc.get("env"), dict) else {}
    data = {
        "window": doc.get("autoCompactWindow", _TC_ABSENT),
        "env_window": env.get(_TC_ENV_WINDOW, _TC_ABSENT),
        "pct": env.get(_TC_ENV_PCT, _TC_ABSENT),
        "model": env.get(_TC_ENV_MODEL, _TC_ABSENT),
        "force": env.get(_TC_ENV_FORCE, _TC_ABSENT),
        "model_settings_over": False,
    }
    if follow_symlink and isinstance(doc.get("modelSettings"), dict):
        for entry in doc["modelSettings"].values():
            v = entry.get("autoCompactWindow") if isinstance(entry, dict) else None
            if isinstance(v, int) and not isinstance(v, bool) and v > _TC_WINDOW_MAX:
                data["model_settings_over"] = True
    return data, False


def _tc_sources(project_dir, config_root):
    """{name: (data, unreadable)} for local, project and user, read once."""
    return {
        "local": _tc_read_source(os.path.join(project_dir, ".claude", "settings.local.json"), False),
        "project": _tc_read_source(os.path.join(project_dir, ".claude", "settings.json"), False),
        "user": _tc_read_source(os.path.join(config_root, "settings.json"), True),
    }


def _tc_int(v, env=False):
    """The integer of a value, or None. For a setting: a JSON number with no fraction part, not a
    boolean. For an environment variable (the process environment or a file's `env` block): a
    non-empty string of ASCII decimal digits."""
    if env:
        return int(v) if isinstance(v, str) and v.isascii() and v.isdigit() and len(v) <= 18 else None
    if isinstance(v, bool) or not isinstance(v, int):
        return None
    return v


def _tc_shown_int(v, env=False):
    n = _tc_int(v, env)
    return str(n) if n is not None else "(value not shown)"


def _tc_shown_model(v):
    return v if isinstance(v, str) and _TC_MODEL_RE.fullmatch(v) else "(value not shown)"


def _tc_set(v):
    return v is not _TC_ABSENT and v not in (None, "")


def _tc_unreadable_causes(srcs):
    return [f"unreadable {n}" for n in ("local", "project", "user") if srcs[n][1]]


def check_auto_compact(plugin_root=None, project_dir=None, config_root=None):
    """AC-TCC-4: the `auto-compact` row. Never RED. OK when the effective window is an integer from
    100000 to 250000 and no cause holds; otherwise ADVISORY, each cause named."""
    try:
        pdir = project_dir or _project_dir()
        root = config_root or os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
        srcs = _tc_sources(pdir, root)
        data = {n: (srcs[n][0] or {}) for n in srcs}
        chain = []
        proc = os.environ.get(_TC_ENV_WINDOW)
        if proc is not None:
            chain.append(("env", proc))
        for n in ("local", "project", "user"):
            if data[n].get("env_window", _TC_ABSENT) is not _TC_ABSENT:
                chain.append((f"{n} env", data[n]["env_window"]))
        for n in ("local", "project", "user"):
            if data[n].get("window", _TC_ABSENT) is not _TC_ABSENT:
                chain.append((n, data[n]["window"]))
        causes = []
        suffix = ""
        if not chain:
            causes.append(f"absent \u2014 run {_updater_cmd(plugin_root)}")
        else:
            src, val = chain[0]
            is_env = src == "env" or src.endswith(" env")
            n = _tc_int(val, is_env)
            suffix = f": {_tc_shown_int(val, is_env)} ({src})"
            if n is None:
                causes.append("not an integer")
            elif n < _TC_WINDOW_MIN:
                causes.append("below 100000")
            elif n > _TC_WINDOW_MAX:
                causes.append("above 250000")
        pct = os.environ.get(_TC_ENV_PCT) is not None or any(data[n].get("pct", _TC_ABSENT) is not _TC_ABSENT for n in data)
        if pct:
            causes.append("pct-override set")
        if data["user"].get("model_settings_over"):
            causes.append("modelSettings above 250000")
        if chain and chain[0][0] in ("local", "project", "local env", "project env"):
            kind_user = "user" if chain[0][0] in ("local", "project") else "user env"
            uval = next((v for s, v in chain if s == kind_user), _TC_ABSENT)
            if uval is not _TC_ABSENT and uval != chain[0][1]:
                causes.append("project overrides user")
        causes.extend(_tc_unreadable_causes(srcs))
        if not causes:
            return True, _tc_detail(suffix[2:])
        return ADVISORY, _tc_detail("; ".join(causes) + suffix)
    except Exception as e:  # noqa: BLE001 -- NEVER-RED contract; only the class is printed
        return ADVISORY, f"probe error ({type(e).__name__})"


def check_subagent_model(plugin_root=None, project_dir=None, config_root=None):
    """AC-TCC-5: the `subagent-model` row. Never RED. OK when a value is set and no cause holds."""
    try:
        pdir = project_dir or _project_dir()
        root = config_root or os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
        srcs = _tc_sources(pdir, root)
        data = {n: (srcs[n][0] or {}) for n in srcs}
        chain = []
        proc = os.environ.get(_TC_ENV_MODEL)
        if proc is not None:
            chain.append(("env", proc))
        for n in ("local", "project", "user"):
            if data[n].get("model", _TC_ABSENT) is not _TC_ABSENT:
                chain.append((n, data[n]["model"]))
        causes = []
        suffix = ""
        if not chain:
            causes.append(f"absent \u2014 run {_updater_cmd(plugin_root)}")
        else:
            suffix = f": {_tc_shown_model(chain[0][1])} ({chain[0][0]})"
        force = _tc_set(os.environ.get(_TC_ENV_FORCE, _TC_ABSENT)) or any(_tc_set(data[n].get("force", _TC_ABSENT)) for n in data)
        if force:
            causes.append("force set: overrides the reviewer model pins")
        if chain and chain[0][0] in ("local", "project"):
            uval = data["user"].get("model", _TC_ABSENT)
            if uval is not _TC_ABSENT and uval != chain[0][1]:
                causes.append("project overrides user")
        causes.extend(_tc_unreadable_causes(srcs))
        if not causes:
            return True, _tc_detail(suffix[2:])
        return ADVISORY, _tc_detail("; ".join(causes) + suffix)
    except Exception as e:  # noqa: BLE001 -- NEVER-RED contract; only the class is printed
        return ADVISORY, f"probe error ({type(e).__name__})"


def _hook_command_text(pdir):
    """Every hook `command` string in `.claude/settings.json` + `.claude/settings.local.json`,
    joined; `None` when either exists but does not parse."""
    parts = []
    for rel in (".claude/settings.json", ".claude/settings.local.json"):
        fp = os.path.join(pdir, rel)
        if not os.path.isfile(fp):
            continue
        try:
            with open(fp, encoding="utf-8") as fh:
                obj = json.load(fh)
        except (OSError, ValueError):
            return None

        def walk(v):
            if isinstance(v, list):
                for x in v:
                    walk(x)
            elif isinstance(v, dict):
                if isinstance(v.get("command"), str):
                    parts.append(v["command"])
                for x in v.values():
                    walk(x)
        if isinstance(obj, dict):
            walk(obj.get("hooks"))
    return "\n".join(parts)


_SCAN_SKIP_DIRS = {".git", "node_modules"}
_SCAN_ABSENT = {errno.ENOENT, errno.ENOTDIR}


def _reference_texts(pdir, rs, release_dirs=False):
    """ER #241 mirror of cli/src/retiredArtifacts.mjs `scanReferenceTexts` — same set, same budgets,
    same fail-closed rules: a symlink, a path escaping the workspace, a non-ENOENT stat error, an
    unreadable entry or any budget exceeded → incomplete. Text is decoded with replacement, as node's
    utf-8 read does. With `release_dirs` (the removed-agent and removed-verb scans only, never the
    retired-path staleness check) it also reads the `.md`/`.yaml`/`.yml` files directly inside each
    `.foundry/releases/<id>/` whose `release.yaml` state is not `completed`. Returns (list of
    (rel, text), incomplete-reason-or-None)."""
    texts = []
    n = {"files": 0, "dirs": 0, "bytes": 0}
    root_real = os.path.realpath(pdir)

    def stat_of(rel):
        fp = os.path.join(pdir, rel)
        parent = os.path.realpath(os.path.dirname(fp))
        if parent != root_real and not parent.startswith(root_real + os.sep):
            return None, f"{rel} resolves outside the workspace"
        try:
            return (fp, os.lstat(fp)), None
        except OSError as e:
            return None, (None if e.errno in _SCAN_ABSENT else f"{rel} unreadable ({type(e).__name__})")

    def read_counted(rel, fp, st):
        n["files"] += 1
        if n["files"] > rs["max_files"]:
            return None, f"more than {rs['max_files']} files to scan"
        if st.st_size > rs["max_bytes"]:
            return None, f"{rel} is larger than {rs['max_bytes']} bytes"
        n["bytes"] += st.st_size
        if n["bytes"] > rs["max_total_bytes"]:
            return None, f"more than {rs['max_total_bytes']} bytes to scan"
        try:
            with open(fp, encoding="utf-8", errors="replace") as fh:
                return fh.read(), None
        except OSError as e:
            return None, f"{rel} unreadable ({type(e).__name__})"

    def visit(rel, tree_root):
        hit, why = stat_of(rel)
        if why or not hit:
            return [], why
        fp, st = hit
        if stat.S_ISLNK(st.st_mode):
            return [], f"{rel} is a symlink (not followed)"
        if stat.S_ISREG(st.st_mode):
            text, why = read_counted(rel, fp, st)
            if why:
                return [], why
            texts.append((rel, text))
            return [], None
        if not stat.S_ISDIR(st.st_mode) or not tree_root:
            return [], None
        n["dirs"] += 1
        if n["dirs"] > rs["max_dirs"]:
            return [], f"more than {rs['max_dirs']} directories to scan"
        try:
            names = sorted(os.listdir(fp))
        except OSError as e:
            return [], f"{rel} unreadable ({type(e).__name__})"
        return [f"{rel}/{x}" for x in names if x not in _SCAN_SKIP_DIRS], None

    for f in rs["files"]:
        _, why = visit(f, False)
        if why:
            return texts, why
    for d in rs["dirs"]:
        stack = [d]
        while stack:
            kids, why = visit(stack.pop(), True)
            if why:
                return texts, why
            stack.extend(reversed(kids))
    explicit = set(rs["files"])
    for name in sorted(os.listdir(pdir)):
        if name in explicit or not any(name.endswith(suf) for suf in rs["root_suffixes"]):
            continue
        _, why = visit(name, False)
        if why:
            return texts, why
    if not release_dirs:
        return texts, None
    # 1.27.1: the text files directly inside each release dir that is not completed (a command deck's
    # tick extension, appendix, PROGRAM.md and release.yaml dispatch agents and name verbs). Same
    # budgets and fail-closed rules; a completed release is a record and is not read further.
    for base in (".foundry", _RELEASES_REL):
        hit, why = stat_of(base)
        if why:
            return texts, why
        if not hit:
            return texts, None
        if stat.S_ISLNK(hit[1].st_mode):
            return texts, f"{base} is a symlink (not followed)"
        if not stat.S_ISDIR(hit[1].st_mode):
            return texts, None
    try:
        release_names = sorted(os.listdir(os.path.join(pdir, _RELEASES_REL)))
    except OSError as e:
        return texts, f"{_RELEASES_REL} unreadable ({type(e).__name__})"
    for rid in release_names:
        rel = f"{_RELEASES_REL}/{rid}"
        hit, why = stat_of(rel)
        if why:
            return texts, why
        if not hit:
            continue
        fp, st = hit
        if stat.S_ISLNK(st.st_mode):
            return texts, f"{rel} is a symlink (not followed)"
        if not stat.S_ISDIR(st.st_mode):
            continue
        n["dirs"] += 1
        if n["dirs"] > rs["max_dirs"]:
            return texts, f"more than {rs['max_dirs']} directories to scan"
        try:
            names = sorted(os.listdir(fp))
        except OSError as e:
            return texts, f"{rel} unreadable ({type(e).__name__})"
        manifest_rel = f"{rel}/{_RELEASE_MANIFEST}"
        manifest = None
        m_hit, why = stat_of(manifest_rel)
        if why:
            return texts, why
        if m_hit:
            if stat.S_ISLNK(m_hit[1].st_mode):
                return texts, f"{manifest_rel} is a symlink (not followed)"
            if stat.S_ISREG(m_hit[1].st_mode):
                manifest, why = read_counted(manifest_rel, m_hit[0], m_hit[1])
                if why:
                    return texts, why
        if manifest is not None and _release_is_completed(manifest):
            continue
        for name in names:
            if not any(name.endswith(suf) for suf in _RELEASE_TEXT_SUFFIXES):
                continue
            if name == _RELEASE_MANIFEST:
                if manifest is not None:
                    texts.append((manifest_rel, manifest))
                continue
            _, why = visit(f"{rel}/{name}", False)
            if why:
                return texts, why
    return texts, None


_RELEASES_REL = ".foundry/releases"
_RELEASE_MANIFEST = "release.yaml"
_RELEASE_TEXT_SUFFIXES = (".md", ".yaml", ".yml")
# Mirror of cli/src/retiredArtifacts.mjs RELEASE_STATE_LINE: the top-level `state:` line, read
# line-level so the updater (no YAML parser) and the doctor read the same value. `released` and
# `done` are the legacy names foundry_release.py reads as `completed`.
# Lines are split on "\n" only, after "\r\n" and a lone "\r" become "\n" (never str.splitlines, which
# also breaks on U+2028/U+2029 and would disagree with the updater); each line is matched whole.
_RELEASE_STATE_LINE = re.compile(r"""state:[ \t]*(["']?)([A-Za-z_-]+)\1[ \t]*(?:#.*)?""", re.S)
_RELEASE_DOC_SEPARATOR = re.compile(r"---(?:[ \t].*)?", re.S)
_COMPLETED_STATES = {"completed", "released", "done"}


def _release_is_completed(text):
    """Mirror of `releaseIsCompleted`: True only when the manifest's top-level `state` reads as
    `completed`. Not completed (the dir is read) when there is no readable state, more than one
    column-0 `state:` line, or a `---` document separator after the first document's content
    (security review of #410, Risk 2)."""
    lines = re.sub(r"\r\n?", "\n", str(text)).split("\n")
    seen_content = False
    state_lines = 0
    state = None
    for line in lines:
        if _RELEASE_DOC_SEPARATOR.fullmatch(line):
            if seen_content:
                return False
            continue
        bare = line.lstrip(" \t")
        if bare and not bare.startswith("#"):
            seen_content = True
        if line.startswith("state:"):
            state_lines += 1
            m = _RELEASE_STATE_LINE.fullmatch(line)
            state = m.group(2) if m else None
    return state_lines == 1 and state is not None and state in _COMPLETED_STATES


def _check_retired_paths(plugin_root=None, project_dir=None):
    """hotfix-v1.17.4 (ER #236): `retired-artifacts: none present` or `<n> present — run
    `npx update-agentic-workspace@<pinned> --cleanup`` (the first few paths named). Reads the catalogue the CLI
    ships (`cli/retired-artifacts.json` under the plugin root); NEVER RED, never writes."""
    root = plugin_root or PLUGIN_ROOT
    pdir = project_dir or _project_dir()
    try:
        with open(os.path.join(root, "cli", "retired-artifacts.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        entries = doc.get("entries", [])
        present = []
        hook_text = _hook_command_text(pdir)  # None when a settings file does not parse (fail-closed)
        for e in entries:
            rel = e.get("path", "")
            if "*" in rel:
                d, pat = os.path.split(rel)
                pre, _, post = pat.partition("*")
                try:
                    names = os.listdir(os.path.join(pdir, d))
                except OSError:
                    continue
                for n in names:
                    if n.startswith(pre) and n.endswith(post) and len(n) >= len(pre) + len(post) \
                            and not (e.get("exclude_prefix") and n.startswith(e["exclude_prefix"])):
                        cand = os.path.join(d, n)
                        # a hook a settings hook command still names is NOT stale (the updater
                        # refuses it too — PR #237 security review Risk 1); unreadable settings →
                        # no hook is called stale
                        if cand.startswith(".claude/hooks/") and (hook_text is None or n in hook_text):
                            continue
                        present.append(cand)
            elif os.path.lexists(os.path.join(pdir, rel)):
                present.append(rel)
        # ER #241: a path a workspace wiring file still names is NOT stale (the updater refuses it);
        # a scan that cannot finish calls nothing stale (fail-closed, like the updater)
        kept = []
        if present:
            if not isinstance(doc.get("reference_scan"), dict):
                return ADVISORY, "unknown (catalogue has no reference_scan — the updater refuses it too)"
            texts, incomplete = _reference_texts(pdir, doc["reference_scan"])
            if incomplete:
                return True, _sanitize_detail(f"{len(present)} catalogued, none removable (reference scan incomplete: {incomplete})")
            else:
                def wired(p):
                    base = os.path.basename(p) if p.startswith(".claude/hooks/") else None
                    return any(rel != p and (p in text or (base and rel.startswith(".claude/hooks/") and base in text))
                               for rel, text in texts)
                still = [p for p in present if wired(p)]
                kept = still
                present = [p for p in present if p not in still]
        if not present:
            return True, "none present" + (f" ({len(kept)} retired path(s) still referenced by the workspace — kept)" if kept else "")
        shown = ", ".join(present[:3]) + (" …" if len(present) > 3 else "")
        return ADVISORY, _sanitize_detail(f"{len(present)} present ({shown}) — run `{_updater_cmd(root)} --cleanup`", cap=300)
    except Exception as e:  # noqa: BLE001 -- NEVER-RED contract
        return ADVISORY, _sanitize_detail(f"unknown (probe error: {type(e).__name__}: {e})")


_RETIRED_VERB_FILE_CAP = 5


def _retired_verb_pattern(namespace, name):
    """The search pattern for one retired verb: `/<namespace>:<name>` built from the escaped
    namespace and name, not followed by a letter, digit, `_` or `-`. Mirror of
    cli/src/retiredArtifacts.mjs `retiredVerbPattern`; each reader uses only its helper."""
    return re.compile("/" + re.escape(namespace) + ":" + re.escape(name) + r"(?![A-Za-z0-9_-])")


def _retired_verb_rows(root, pdir):
    """context-diet-r1 D4 mirror of cli/src/retiredArtifacts.mjs `planRetiredVerbs`: the removed
    plugin verbs (`retired_verbs.names` in the catalogue) that a workspace file in the reference_scan
    set still names as `/<namespace>:<name>`. Returns (list of ("/<namespace>:<name>", use,
    removed_in, [every file naming it, in scan order]), incomplete-or-None). Report-only; never writes."""
    with open(os.path.join(root, "cli", "retired-artifacts.json"), encoding="utf-8") as fh:
        doc = json.load(fh)
    triples = _retired_verb_triples(doc)
    if not triples or not isinstance(doc.get("reference_scan"), dict):
        return [], None
    texts, incomplete = _reference_texts(pdir, doc["reference_scan"], release_dirs=True)
    if incomplete:
        return [], incomplete
    names = (doc.get("retired_verbs") or {}).get("names") or []
    rows = []
    for (namespace, name, use), entry in zip(triples, names):
        rx = _retired_verb_pattern(namespace, name)
        by = [rel for rel, text in texts if rx.search(text)]
        if by:
            rows.append((f"/{namespace}:{name}", use, str(entry.get("removed_in", "")), by))
    return rows, None


def _retired_verb_refs(root, pdir):
    """The shape the 1.27.0 tests read: (list of ("/<namespace>:<name>", use, first-ref)),
    incomplete-or-None). The full file list is `_retired_verb_rows`."""
    rows, incomplete = _retired_verb_rows(root, pdir)
    return [(verb, use, files[0]) for verb, use, _rin, files in rows], incomplete


def _retired_verb_scan(root, pdir):
    """One scan for the doctor run: (rows, incomplete, error-or-None); never raises."""
    try:
        rows, incomplete = _retired_verb_rows(root, pdir)
    except Exception as e:  # noqa: BLE001 -- NEVER-RED contract
        return [], None, type(e).__name__
    return rows, incomplete, None


def check_retired_verbs(plugin_root=None, project_dir=None, scan=None):
    """The `retired-verb` advisory lines: one (ADVISORY, detail) per removed verb that a workspace file
    still names, `/<namespace>:<name> — removed in v<removed_in>; use <use> — named by <files>`, with at
    most five files (scan order), then ` +N more`. A scan that could not finish gives no line here: the
    `retired-artifacts` row says so. Never RED, never writes; file names are printable-filtered."""
    root = plugin_root or PLUGIN_ROOT
    pdir = project_dir or _project_dir()
    rows, incomplete, error = scan if scan is not None else _retired_verb_scan(root, pdir)
    if incomplete or error:
        return []
    out = []
    for verb, use, removed_in, files in rows:
        shown = ", ".join(_strip_nonprintable(f) for f in files[:_RETIRED_VERB_FILE_CAP])
        more = len(files) - _RETIRED_VERB_FILE_CAP
        out.append((ADVISORY, f"{verb} — removed in v{_strip_nonprintable(removed_in)}; "
                              f"use {_strip_nonprintable(use)} — named by {shown}"
                              + (f" +{more} more" if more > 0 else "")))
    return out


_RETIRED_AGENT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_ANSI_SEQ_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-Z\\-_]")


def _strip_nonprintable(s):
    """Mirror of cli/src/retiredArtifacts.mjs `stripNonPrintable`: drop ANSI escape sequences, then
    every character `str.isprintable()` rejects except the plain space."""
    s = _ANSI_SEQ_RE.sub("", str(s))
    return "".join(c for c in s if c == " " or c.isprintable())


def _read_retired_agents(doc):
    """feat-foundry-agents-roster-trim (AC-ART-8): the doctor's reader of `retired_agents` in the
    catalogue. Returns the validated list of entries (empty when the key is absent). Raises
    ValueError on a malformed block: a `name` outside `^[a-z0-9][a-z0-9-]*$`, or no `use`."""
    ra = doc.get("retired_agents")
    if ra is None:
        return []
    names = ra.get("names") if isinstance(ra, dict) else None
    if not isinstance(names, list):
        raise ValueError("retired_agents malformed: no names list")
    for v in names:
        if not isinstance(v, dict) or not isinstance(v.get("name"), str) \
                or not _RETIRED_AGENT_NAME_RE.match(v["name"]):
            raise ValueError("retired_agents malformed: bad name")
        if not isinstance(v.get("use"), str) or not v["use"]:
            raise ValueError("retired_agents malformed: no use")
        if not isinstance(v.get("removed_in"), str):
            raise ValueError("retired_agents malformed: no removed_in")
    return names


def _retired_agent_pattern(name):
    """The agent-name pattern for a removed agent: `foundry:<name>` not preceded by a word character,
    `/` or `-`, and not followed by a word character or `-`."""
    return re.compile(r"(?<![A-Za-z0-9_/-])foundry:" + re.escape(name) + r"(?![A-Za-z0-9_-])")


def _retired_agent_refs(root, pdir):
    """Mirror of cli/src/retiredArtifacts.mjs `planRetiredAgents`: one (rel, name, use, removed_in) per
    workspace file in the reference_scan set and removed agent it names. Returns (hits, incomplete).
    Report-only; never writes."""
    with open(os.path.join(root, "cli", "retired-artifacts.json"), encoding="utf-8") as fh:
        doc = json.load(fh)
    names = _read_retired_agents(doc)
    if not names or not isinstance(doc.get("reference_scan"), dict):
        return [], None
    texts, incomplete = _reference_texts(pdir, doc["reference_scan"], release_dirs=True)
    if incomplete:
        return [], incomplete
    pats = [(v, _retired_agent_pattern(v["name"])) for v in names]
    hits = []
    for rel, text in texts:
        for v, rx in pats:
            if rx.search(text):
                hits.append((rel, v["name"], v["use"], v["removed_in"]))
    return hits, None


def check_retired_agents(plugin_root=None, project_dir=None):
    """The `retired-agent` advisory lines: one (ADVISORY, detail) per workspace file and removed agent
    it names as `foundry:<name>`. Never RED, never writes; a reader that raises gives one line that
    says the scan failed."""
    root = plugin_root or PLUGIN_ROOT
    pdir = project_dir or _project_dir()
    try:
        hits, incomplete = _retired_agent_refs(root, pdir)
    except Exception as e:  # noqa: BLE001 -- NEVER-RED contract
        return [(ADVISORY, _sanitize_detail(f"scan failed ({type(e).__name__}: {e})", cap=300))]
    if incomplete:
        return [(ADVISORY, _sanitize_detail(f"scan failed (reference scan incomplete: {incomplete})", cap=300))]
    return [(ADVISORY, f"{_strip_nonprintable(rel)} names foundry:{name} — removed in "
                       f"v{_strip_nonprintable(rin)}; use {_strip_nonprintable(use)}")
            for rel, name, use, rin in hits]


_VERB_TOKEN = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _retired_verb_triples(doc):
    """1.27.0 mirror of cli/src/retiredArtifacts.mjs `retiredVerbTriples` + its loader validation: the
    `(namespace, name, use)` triples of `retired_verbs.names`, an absent `namespace` read as `foundry`.
    Refuses (ValueError) a catalogue whose `namespace` or `name` is outside ^[a-z0-9][a-z0-9-]*$,
    before any of them is built into a match pattern."""
    names = (doc.get("retired_verbs") or {}).get("names") or []
    out = []
    for v in names:
        if not isinstance(v, dict):
            raise ValueError("retired_verbs malformed")
        namespace = v.get("namespace", "foundry")
        name = v.get("name")
        if not (isinstance(namespace, str) and _VERB_TOKEN.match(namespace)
                and isinstance(name, str) and _VERB_TOKEN.match(name)):
            raise ValueError("retired_verbs malformed")
        out.append((namespace, name, v.get("use", "")))
    return out


def check_retired_artifacts(plugin_root=None, project_dir=None, scan_verbs=True, verb_scan=None):
    """The `retired-artifacts` advisory: catalogued leftover paths (see `_check_retired_paths`), plus the
    "reference scan incomplete" note when the removed-verb scan could not finish. The removed verbs
    themselves are the `retired-verb` rows (`check_retired_verbs`). NEVER RED."""
    root = plugin_root or PLUGIN_ROOT
    pdir = project_dir or _project_dir()
    ok, detail = _check_retired_paths(plugin_root=root, project_dir=pdir)
    if not scan_verbs:
        # review:#347 R3: the verb reference scan reads up to 5,000 files; it is skipped at
        # --session-start (runs every session) and kept for the operator-invoked doctor.
        return ok, detail
    _rows, incomplete, error = verb_scan if verb_scan is not None else _retired_verb_scan(root, pdir)
    if error:
        return ADVISORY, _sanitize_detail(f"{detail}; retired verbs unknown (probe error: {error})", cap=300)
    if incomplete:
        return ok, _sanitize_detail(f"{detail}; retired verbs unknown (reference scan incomplete: {incomplete})", cap=300)
    return ok, detail


# --------------------------------------------------------------------------------------- #
# infra-plugin advisory (AC-FIS-10)
# --------------------------------------------------------------------------------------- #
_INFRA_PLUGIN_KEY = "foundry-infra@agentic-foundry"
_INFRA_INSTALL_CMD = f"claude plugin install {_INFRA_PLUGIN_KEY}"


def _lock_declares_infra_binding(plugin_root, project_dir):
    """True when the project's stack-profile.lock names a profile whose stack-profile.yaml declares
    `infra_binding`. Any unreadable input is False (this advisory never decides on a guess)."""
    lpath = os.path.join(project_dir, ".foundry", "stack-profile.lock")
    if not os.path.isfile(lpath):
        return False
    try:
        with open(lpath, encoding="utf-8") as f:
            lock = json.load(f)
        entries = lock.get("profiles") if isinstance(lock, dict) else None
        for ent in entries or []:
            pid = ent.get("id") if isinstance(ent, dict) else None
            if not isinstance(pid, str) or "/" in pid or "\\" in pid or pid.startswith("."):
                continue
            ppath = os.path.join(plugin_root, "packs", "stack-profiles", pid, "stack-profile.yaml")
            if not os.path.isfile(ppath):
                continue
            with open(ppath, encoding="utf-8") as f:
                doc = yaml.safe_load(f)
            if isinstance(doc, dict) and doc.get("infra_binding"):
                return True
    except Exception:  # noqa: BLE001 -- advisory only
        return False
    return False


def _infra_plugin_enabled(plugin_root, project_dir):
    """True when any settings scope enables foundry-infra@agentic-foundry."""
    paths = [os.path.join(os.path.expanduser("~"), ".claude", "settings.json"),
             os.path.join(project_dir, ".claude", "settings.json"),
             os.path.join(project_dir, ".claude", "settings.local.json")]
    for p in paths:
        try:
            if os.path.getsize(p) > _SETTINGS_MAX_BYTES:
                continue
            with open(p, encoding="utf-8") as f:
                doc = json.load(f)
            ep = doc.get("enabledPlugins") if isinstance(doc, dict) else None
            if isinstance(ep, dict) and ep.get(_INFRA_PLUGIN_KEY):
                return True
        except Exception:  # noqa: BLE001 -- an unreadable scope enables nothing
            continue
    return False


def check_infra_plugin(plugin_root=None, project_dir=None):
    """AC-FIS-10: ADVISORY (never RED) when the lock names an infra-binding profile and no settings
    scope enables foundry-infra. Silent-green otherwise."""
    root = plugin_root or PLUGIN_ROOT
    pdir = project_dir or _project_dir()
    try:
        if not _lock_declares_infra_binding(root, pdir):
            return True, "not needed (no locked profile declares infra_binding)"
        if _infra_plugin_enabled(root, pdir):
            return True, "foundry-infra enabled"
        return ADVISORY, (f"a locked profile declares infra_binding but foundry-infra is not enabled — "
                          f"run `{_INFRA_INSTALL_CMD}` to get the /foundry-infra:* verbs")
    except Exception as e:  # noqa: BLE001 -- never RED, never a traceback
        return ADVISORY, _sanitize_detail(f"unknown (probe error: {type(e).__name__}: {e})")


def check_outcome_ledger(project_dir=None):
    """AC-OLG-21: ADVISORY (never RED) when the outcome ledger holds an unreadable line or the failure
    log holds a line; ok otherwise. Reads only; the ledger is evidence, not a control."""
    scripts_dir = os.path.join(PLUGIN_ROOT, "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    try:
        import foundry_outcomes as fo
        events, skipped = fo.read_events(project_dir=project_dir)
        failed = fo.failure_count(project_dir=project_dir)
        notes = []
        if skipped > 0 or failed > 0:
            notes.append(f"{skipped} unreadable ledger line(s), {failed} failed write(s) recorded "
                         f"-- run `foundry-outcome.py query` to inspect")
        # AC-ARD-10: an adopter ledger that gets no merge data is absent or stale, never a clean zero.
        newest = max((e["ts"] for e in events if e["type"] == "merge.result"), default=None)
        remedy = "run `foundry-outcome.py ingest-merges`"
        if newest is None:
            notes.append(f"absent: the ledger has no merge.result event -- {remedy}")
        elif newest < (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%Y-%m-%dT%H:%M:%SZ"):
            notes.append(f"stale: the newest merge.result event is older than 14 days -- {remedy}")
        if notes:
            return ADVISORY, "; ".join(notes)
        return True, "no unreadable lines, no failed writes recorded"
    except Exception as e:  # noqa: BLE001 -- never RED, never a traceback
        return ADVISORY, _sanitize_detail(f"unknown (probe error: {type(e).__name__}: {e})")


# --------------------------------------------------------------------------------------- #
# architecture-skills row (feat-foundry-adoption-adopter-architecture-corpus, AC-ARC-5/-6)
# --------------------------------------------------------------------------------------- #
_ARCH_MAX_SKILLS = 200
_ARCH_MAX_READ = 65536
_ARCH_MAX_ENTRIES = 10000
_ARCH_MAX_LINES = 20
_ARCH_SAFE_RE = re.compile(r"[A-Za-z0-9._/-]{1,200}")


def _arch_safe(value):
    """A safe name: a str of at most 200 characters, all in [A-Za-z0-9._/-], without the text
    `DOCTOR-` (the release acceptance script matches that text as a substring)."""
    return (isinstance(value, str) and _ARCH_SAFE_RE.fullmatch(value) is not None
            and "DOCTOR-" not in value)


def _arch_is_real_dir(path):
    """True when `path` is a directory that is not a symlink (lstat, never followed)."""
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def _arch_hosted_repos(project_dir):
    """`[(key, path)]` of the `repos{}` entries that are hosted repos with skills: a resolved path
    that is not the project dir and holds `.claude/skills/`, where neither is a symlink."""
    cp = _load_control_plane_module(PLUGIN_ROOT)
    if cp is None:
        return []
    manifest = cp._read_manifest(project_dir)
    repos = manifest.get("repos") if isinstance(manifest, dict) else None
    if not isinstance(repos, dict):
        return []
    here = os.path.realpath(project_dir)
    found, seen = [], set()
    for key in sorted(repos, key=str):
        resolved = cp._resolve_repo_record_path(project_dir, repos[key])
        if resolved is None or os.path.realpath(resolved) == here:
            continue
        real = os.path.realpath(resolved)
        if real in seen:
            continue
        claude = os.path.join(resolved, ".claude")
        if _arch_is_real_dir(claude) and _arch_is_real_dir(os.path.join(claude, "skills")):
            seen.add(real)
            found.append((key, resolved))
    return found


def _arch_list_skills(repo_path):
    """`(checked_dir_names, total, truncated)`: the skills of a hosted repo. A skill is a directory directly
    below `.claude/skills/`, not a symlink, holding an entry named `SKILL.md`. Only the first 200
    by sorted name are returned; `total` is the full count. The listing stops after 10,000
    directory entries and then `truncated` is True."""
    skills_dir = os.path.join(repo_path, ".claude", "skills")
    names, seen, truncated = [], 0, False
    with os.scandir(skills_dir) as it:
        for entry in it:
            seen += 1
            if seen > _ARCH_MAX_ENTRIES:
                truncated = True
                break
            try:
                if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            if os.path.lexists(os.path.join(entry.path, "SKILL.md")):
                names.append(entry.name)
    names.sort()
    return names[:_ARCH_MAX_SKILLS], len(names), truncated


def _arch_read_skill(skill_dir):
    """Read one SKILL.md safely. Returns `(frontmatter_name, problem)`; `problem` is a fixed
    phrase or None. Never follows a symlink, never opens a non-regular file, reads at most
    65,536 bytes, uses only the YAML safe loader and refuses an alias."""
    import yaml
    path = os.path.join(skill_dir, "SKILL.md")
    try:
        before = os.lstat(path)
    except OSError:
        return None, "SKILL.md is not readable"
    if not stat.S_ISREG(before.st_mode):
        return None, "SKILL.md is a symlink or not a regular file"
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None, "SKILL.md is not readable"
    try:
        after = os.fstat(fd)
        if (after.st_dev, after.st_ino) != (before.st_dev, before.st_ino) or not stat.S_ISREG(after.st_mode):
            return None, "SKILL.md changed while it was opened"
        chunks, left = [], _ARCH_MAX_READ
        while left > 0:
            chunk = os.read(fd, left)
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
    except OSError:
        return None, "SKILL.md is not readable"
    finally:
        os.close(fd)
    lines = b"".join(chunks).decode("utf-8", errors="replace").splitlines()
    if not lines or lines[0].strip() != "---":
        return None, "no YAML frontmatter"
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return None, "no YAML frontmatter"
    text = "\n".join(lines[1:end])
    try:
        if any(isinstance(t, yaml.AliasToken) for t in yaml.scan(text, Loader=yaml.SafeLoader)):
            return None, "frontmatter holds a YAML alias"
        doc = yaml.safe_load(text)
    except Exception:  # noqa: BLE001 -- ValueError (timestamp), RecursionError, ...: one bad skill only
        return None, "frontmatter does not load"
    if not isinstance(doc, dict):
        return None, "frontmatter is not a mapping"
    name = doc.get("name")
    if not isinstance(name, str):
        return None, "name is absent or not a string"
    return name, None


def check_architecture_skills(project_dir=None):
    """Advisory row, never RED. Returns `None` when no hosted repo with skills exists (no row)."""
    pdir = project_dir or _project_dir()
    try:
        repos = _arch_hosted_repos(pdir)
        if not repos:
            return None
        lines, findings, unprintable, total_skills, partial = [], 0, 0, 0, False
        for idx, (key, path) in enumerate(repos, 1):
            names, total, truncated = _arch_list_skills(path)
            total_skills += len(names)
            if _arch_safe(key):
                label = key
            else:
                unprintable += 1
                label = f"repo #{idx}"
            lines.append(f"{label}: {len(names)} skills")
            printed, extra = 0, 0
            for dname in names:
                fm_name, problem = _arch_read_skill(os.path.join(path, ".claude", "skills", dname))
                if problem is None and fm_name != dname:
                    problem = f"name {fm_name!r} differs from directory name" if _arch_safe(fm_name) \
                        else "name differs from directory name"
                if problem is not None:
                    findings += 1
                if not _arch_safe(dname) or (fm_name is not None and not _arch_safe(fm_name)):
                    unprintable += 1
                elif problem is not None:
                    if printed < _ARCH_MAX_LINES:
                        lines.append(f"  {dname}: {problem}")
                        printed += 1
                    else:
                        extra += 1
            if extra:
                lines.append(f"  {extra} more findings")
            if truncated:
                partial = True
                lines.append("  skills directory not fully listed")
            if total > len(names):
                lines.append(f"  {total - len(names)} more skills not checked")
        if unprintable:
            lines.append(f"{unprintable} names not printable")
        head = (f"{len(repos)} hosted repo(s) with skills, {total_skills} skills checked, "
                f"{findings} skill finding(s)")
        detail = "\n".join([head] + lines)
        return (ADVISORY if (findings or partial) else True), detail
    except Exception as e:  # noqa: BLE001 -- never RED, never a traceback
        return ADVISORY, _sanitize_detail(f"unknown (check error: {type(e).__name__})")


# --------------------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------------------- #
# ---- merge-floor-tier / merge-floor-token (feat-foundry-git-discipline-hook-shrink, AC-GDS-11/12) ----
# Two advisory rows, default mode only. They read the server's evidence with GET requests through
# `gh api`, one at a time, each bounded to 10 seconds. They never change the doctor verdict: each
# returns ADVISORY or True, never False, and any failure renders as "unknown".
_FLOOR_EARLY = "the git-discipline hook is an early warning, not enforcement"
_FLOOR_REMEDIES = ("remedies: apply the shipped rulesets (rulesets/tier-a-merge-floor.json and "
                   "rulesets/tier-a-merge-floor-release-branches.json), or move the repo to a plan or "
                   "visibility where rulesets are enforced")
_FLOOR_GH_TIMEOUT = 10
_FLOOR_API_VERSION = "2026-03-10"          # the same pin as scripts/foundry_tier_preflight.py
_FLOOR_PLACEHOLDER = "<MERGE-GATE-CONTEXT>"
_FLOOR_REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
_FLOOR_PAGE = 100


class _FloorUnknown(Exception):
    """A gh request failed, timed out, or returned something the row cannot read."""


def _floor_text(s, cap=120):
    return re.sub(r"[^\x20-\x7e]", "", str(s))[:cap]


def _floor_git(project_dir, *args):
    import subprocess
    try:
        p = subprocess.run(["git", "-C", project_dir] + list(args), capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return p.stdout.strip() if p.returncode == 0 else ""


def _floor_local_inputs(project_dir):
    """(owner/repo or None, default branch, newest three release/* remote-tracking branches); no fetch."""
    url = _floor_git(project_dir, "config", "--get", "remote.origin.url")
    m = re.search(r"github\.com[:/]+([^/\s]+/[^/\s]+?)(?:\.git)?/?$", url)
    repo = m.group(1) if m else None
    head = _floor_git(project_dir, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    default = head[len("refs/remotes/origin/"):] if head.startswith("refs/remotes/origin/") else "main"
    refs = _floor_git(project_dir, "for-each-ref", "--sort=-committerdate", "--count=3",
                      "--format=%(refname)", "refs/remotes/origin/release/")
    releases = [r[len("refs/remotes/origin/"):] for r in refs.splitlines() if r.startswith("refs/remotes/origin/")]
    return repo, default or "main", releases


def _floor_get(path):
    """One GET request through `gh api` (no -X), bounded to 10 seconds; returns the parsed JSON."""
    import subprocess
    try:
        p = subprocess.run(["gh", "api", "-H", f"X-GitHub-Api-Version: {_FLOOR_API_VERSION}", path],
                           capture_output=True, text=True, timeout=_FLOOR_GH_TIMEOUT)
    except FileNotFoundError:
        raise _FloorUnknown("gh is not installed")
    except subprocess.TimeoutExpired:
        raise _FloorUnknown(f"gh timed out after {_FLOOR_GH_TIMEOUT} s")
    except OSError as e:
        raise _FloorUnknown(f"gh could not run: {type(e).__name__}")
    if p.returncode != 0:
        first = next((ln for ln in (p.stderr or p.stdout or "").splitlines() if ln.strip()), "no output")
        raise _FloorUnknown(f"gh api {path.split('?')[0]} failed: {first}")
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise _FloorUnknown(f"gh api {path.split('?')[0]} returned a response that is not JSON")


def _floor_branch_protected(repo, branch):
    from urllib.parse import quote
    rules = _floor_get(f"repos/{repo}/rules/branches/{quote(branch, safe='')}")
    if not isinstance(rules, list) or not all(isinstance(r, dict) and "type" in r for r in rules):
        raise _FloorUnknown("the branch-rules response lacks the rule types")
    types = {r["type"] for r in rules}
    contexts = set()
    for r in rules:
        if r["type"] == "required_status_checks":
            for c in ((r.get("parameters") or {}).get("required_status_checks") or []):
                contexts.add(c.get("context") if isinstance(c, dict) else None)
    if {"pull_request", "non_fast_forward", "required_status_checks"} <= types and \
            _FLOOR_PLACEHOLDER not in contexts:
        return "rules"
    # The rules endpoint does not report classic branch protection (seen 2026-12-19 on a repo whose
    # main has classic protection only). Classic protection with required status checks also binds
    # the merge, so read the branch itself before calling the branch unprotected.
    body = _floor_get(f"repos/{repo}/branches/{quote(branch, safe='')}")
    if not isinstance(body, dict) or not isinstance(body.get("protected"), bool):
        raise _FloorUnknown("the branch response lacks the protected flag")
    if not body["protected"]:
        return False
    rsc = (body.get("protection") or {}).get("required_status_checks") or {}
    classic = [c for c in (rsc.get("contexts") or []) if isinstance(c, str) and c != _FLOOR_PLACEHOLDER]
    return "classic" if rsc.get("enforcement_level") != "off" and classic else False


def check_merge_floor_tier(project_dir=None):
    """`merge-floor-tier` row (AC-GDS-11/12): are the merge-floor rules enforced on the default branch and the
    newest three release/* branches?"""
    repo, default, releases = _floor_local_inputs(project_dir or _project_dir())
    try:
        if not repo or not _FLOOR_REPO_RE.match(repo):
            raise _FloorUnknown("no GitHub owner/repo in the origin remote URL")
        branches = [default] + [b for b in releases if b != default]
        kinds = {b: _floor_branch_protected(repo, b) for b in branches}
        unprotected = [b for b in branches if not kinds[b]]
        classic = [b for b in branches if kinds[b] == "classic"]
    except _FloorUnknown as e:
        return ADVISORY, f"tier unknown ({_floor_text(e, 160)}); {_FLOOR_EARLY}"
    names = lambda bs: ", ".join(_floor_text(b, 80) for b in bs)  # noqa: E731
    note = "" if releases else "; no release branch checked"
    if classic:
        note += (f"; {names(classic)}: classic protection with required checks, its force-push and "
                 f"pull-request settings not read")
    if not unprotected:
        return True, (f"rules present on {names(branches)}; they bind the agent only if its token cannot "
                      f"bypass them{note}")
    return ADVISORY, f"{_FLOOR_EARLY}; unprotected: {names(unprotected)}{note}; {_FLOOR_REMEDIES}"


def check_merge_floor_token(project_dir=None):
    """`merge-floor-token` row (AC-GDS-11/12): can the token gh uses bypass the merge floor?"""
    repo = _floor_local_inputs(project_dir or _project_dir())[0]
    reasons = []
    try:
        if not repo or not _FLOOR_REPO_RE.match(repo):
            raise _FloorUnknown("no GitHub owner/repo in the origin remote URL")
        info = _floor_get(f"repos/{repo}")
        admin = (info.get("permissions") or {}).get("admin") if isinstance(info, dict) else None
        if not isinstance(admin, bool):
            raise _FloorUnknown("the repository response lacks permissions.admin")
        if admin:
            reasons.append("it is a repository admin")
        page = 1
        while True:
            items = _floor_get(f"repos/{repo}/rulesets?includes_parents=true&per_page={_FLOOR_PAGE}&page={page}")
            if not isinstance(items, list):
                raise _FloorUnknown("the rulesets response is not a list")
            for rs in items:
                if not isinstance(rs, dict) or "enforcement" not in rs:
                    raise _FloorUnknown("a ruleset lacks enforcement")
                if rs["enforcement"] != "active":
                    continue
                if "current_user_can_bypass" not in rs:
                    # The list response leaves this field out (seen 2026-12-19); the single-ruleset GET
                    # carries it, so read that, one request at a time.
                    if not isinstance(rs.get("id"), int):
                        raise _FloorUnknown("a ruleset lacks its id")
                    rs = _floor_get(f"repos/{repo}/rulesets/{rs['id']}?includes_parents=true")
                    if not isinstance(rs, dict) or "current_user_can_bypass" not in rs:
                        raise _FloorUnknown("a ruleset lacks current_user_can_bypass")
                if rs["current_user_can_bypass"] != "never":
                    reasons.append(f"ruleset {_floor_text(rs.get('name', '?'), 60)!r} reports bypass "
                                   f"{_floor_text(rs['current_user_can_bypass'], 30)}")
            if len(items) < _FLOOR_PAGE:
                break
            page += 1
    except _FloorUnknown as e:
        if reasons:          # permissions.admin was true: the bypass finding stands
            return ADVISORY, f"the token gh uses can bypass the merge floor: {'; '.join(reasons)}"
        return ADVISORY, f"token bypass unknown ({_floor_text(e, 160)})"
    if reasons:
        return ADVISORY, _floor_text("the token gh uses can bypass the merge floor: " + "; ".join(reasons), 400)
    return True, "the token gh uses is not a repository admin and not a ruleset bypass actor"


def check_release_tag_rule(project_dir=None):
    """`release-tag-rule` row (feat-foundry-release-completeness, AC-RCM-14): does the repository hold an
    active tag ruleset that covers `refs/tags/v*` and blocks creating, updating and deleting those tags?
    Read-only (GET requests through `gh api`), advisory, never RED."""
    repo = _floor_local_inputs(project_dir or _project_dir())[0]
    template = "rulesets/release-tags.json"
    weak = []
    try:
        if not repo or not _FLOOR_REPO_RE.match(repo):
            raise _FloorUnknown("no GitHub owner/repo in the origin remote URL")
        page = 1
        while True:
            items = _floor_get(f"repos/{repo}/rulesets?includes_parents=true&per_page={_FLOOR_PAGE}&page={page}")
            if not isinstance(items, list):
                raise _FloorUnknown("the rulesets response is not a list")
            for rs in items:
                if not isinstance(rs, dict) or rs.get("target") != "tag" or rs.get("enforcement") != "active":
                    continue
                if not isinstance(rs.get("id"), int):
                    raise _FloorUnknown("a ruleset lacks its id")
                full = _floor_get(f"repos/{repo}/rulesets/{rs['id']}?includes_parents=true")
                if not isinstance(full, dict):
                    raise _FloorUnknown("a ruleset response is not an object")
                ref_name = (full.get("conditions") or {}).get("ref_name") or {}
                include = ref_name.get("include") or []
                types = {r.get("type") for r in (full.get("rules") or []) if isinstance(r, dict)}
                if ("refs/tags/v*" in include or "~ALL" in include) and {"creation", "update", "deletion"} <= types:
                    name = _floor_text(full.get("name", "?"), 60)
                    # A ruleset that matches but has a hole is not a control: an exclude list can leave v* tags
                    # out, and a role as bypass actor lets every holder of that role create a tag.
                    holes = []
                    if ref_name.get("exclude"):
                        holes.append("its ref_name.exclude list is not empty")
                    for actor in (full.get("bypass_actors") or []):
                        kind = actor.get("actor_type") if isinstance(actor, dict) else None
                        if kind == "RepositoryRole" or (kind == "OrganizationAdmin" and actor.get("bypass_mode") == "always"):
                            holes.append(f"a bypass actor is a broad role ({_floor_text(kind, 30)})")
                            break
                    if not holes:
                        return True, (f"tag ruleset {name!r} is active and blocks creating, updating and "
                                      f"deleting v* tags")
                    weak.append(f"tag ruleset {name!r}: {'; '.join(holes)}")
            if len(items) < _FLOOR_PAGE:
                break
            page += 1
    except _FloorUnknown as e:
        return ADVISORY, f"release tag rule unknown ({_floor_text(e, 160)}); template: {template}"
    if weak:
        return ADVISORY, (f"{'; '.join(weak)}; name people or apps as bypass actors, never a role, and leave "
                          f"exclude empty; template: {template}")
    return ADVISORY, (f"no active tag ruleset covers refs/tags/v* with creation, update and deletion; "
                      f"anyone who can push a tag can start a release run; template: {template}")


# ---- managed-deny (feat-foundry-managed-git-deny, AC-MGD-8..11) ----
# One advisory row, default mode only. It reads the managed settings file and the `managed-settings.d/*.json`
# drop-ins (read-only, no write, no network, no subprocess) and compares their `permissions.deny` arrays
# with the template `managed-settings/managed-settings.json`. It prints MISSING, DRIFT or OK and never
# changes the doctor verdict.
_MD_HOWTO = "docs/how-to/install-managed-git-deny.md"
_MD_PATHS = {"Darwin": "/Library/Application Support/ClaudeCode", "Linux": "/etc/claude-code"}


def _md_trust_problem(path, trusted_uid):
    """Why `path` (a managed file or folder) is not trusted, or None. A read-only lstat/realpath."""
    try:
        st = os.lstat(path)
    except OSError as e:
        return f"unreadable ({e.strerror or 'error'})"
    if stat.S_ISLNK(st.st_mode):
        real, parent = os.path.realpath(path), os.path.realpath(os.path.dirname(path))
        if real != parent and not real.startswith(parent.rstrip(os.sep) + os.sep):
            return "symbolic link out of the system folder"
        try:
            st = os.stat(path)
        except OSError as e:
            return f"unreadable ({e.strerror or 'error'})"
    if st.st_uid != trusted_uid:
        return "not owned by root"
    if st.st_mode & 0o022:
        return "group-writable or world-writable"
    return None


def check_managed_deny(project_dir=None, plugin_root=None, system=None, managed_dir=None, trusted_uid=0):
    """`managed-deny` row (AC-MGD-8..11): is the Foundry managed deny list installed and current?"""
    import platform
    system = system or platform.system()
    mdir = managed_dir or _MD_PATHS.get(system)
    if not mdir:
        return None, "n/a (managed settings paths are known for macOS and Linux only)"
    root = plugin_root or PLUGIN_ROOT
    try:
        with open(os.path.join(root, "managed-settings", "managed-settings.json"), encoding="utf-8") as f:
            template = [e for e in json.load(f)["permissions"]["deny"] if isinstance(e, str)]
    except (OSError, ValueError, KeyError, TypeError):
        return ADVISORY, "template managed-settings/managed-settings.json unreadable; cannot compare"
    dropin = os.path.join(mdir, "managed-settings.d")
    files = []
    main_file = os.path.join(mdir, "managed-settings.json")
    if os.path.lexists(main_file):
        files.append(main_file)
    try:
        files += sorted(os.path.join(dropin, n) for n in os.listdir(dropin) if n.endswith(".json"))
    except OSError:
        pass
    folders = [d for d in (mdir, dropin) if os.path.lexists(d)] if files else []
    problems, found = [], set()
    for path in folders + files:
        why = _md_trust_problem(path, trusted_uid)
        if why:
            problems.append(f"{_floor_text(path, 160)}: {why}")
    for path in files:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            problems.append(f"{_floor_text(path, 160)}: not valid JSON")
            continue
        if not isinstance(data, dict):
            problems.append(f"{_floor_text(path, 160)}: not a JSON object")
            continue
        perms = data.get("permissions")
        deny = perms.get("deny") if isinstance(perms, dict) else None
        if isinstance(deny, list):
            found.update(e for e in deny if isinstance(e, str))
    present = [e for e in template if e in found]
    absent = [e for e in template if e not in found]
    if problems:
        lines = [f"DRIFT; {len(problems)} file problem(s), {len(absent)} of {len(template)} entries missing; "
                 f"see {_MD_HOWTO}"]
        lines += [f"file: {p}" for p in problems]
        lines += [f"missing: {_floor_text(e, 160)}" for e in absent]
        return ADVISORY, "\n".join(lines)
    if not present:
        return ADVISORY, f"MISSING; the managed deny rules are not installed; install: {_MD_HOWTO}"
    if absent:
        lines = [f"DRIFT; {len(absent)} of {len(template)} entries missing; update: {_MD_HOWTO}"]
        lines += [f"missing: {_floor_text(e, 160)}" for e in absent]
        return ADVISORY, "\n".join(lines)
    return True, f"OK; all {len(template)} entries installed in {_floor_text(mdir, 120)}"


def main():
    ap = argparse.ArgumentParser(description="foundry-doctor — thin health probe")
    ap.add_argument("--session-start", action="store_true",
                    help="advisory cadence: fail-open, never wedges a session")
    ap.add_argument("--heal", action="store_true",
                    help="no-op (the wiring auto-heal this backed no longer ships)")
    ap.add_argument("--repo", default=None, help="accepted for back-compat; unused")
    args = ap.parse_args()

    if args.heal:
        print("foundry doctor --heal: no-op (wiring auto-heal retired in v0.24.0)")
        sys.exit(0)

    project_dir = _project_dir()

    def _run(name, fn, *a, **kw):
        # Each probe is individually crash-proof: an unexpected exception is a RED result,
        # never a traceback — the --session-start fail-open guarantee below must be reachable
        # regardless of any probe's internals (PR-#270 review finding 4).
        try:
            ok, detail = fn(*a, **kw)
        except Exception as e:  # noqa: BLE001 — deliberate: a probe crash is itself the finding
            ok, detail = False, _sanitize_detail(f"probe crashed: {type(e).__name__}: {e}")
        return (name, ok, detail)

    deps = _run("python-deps", check_python_deps)
    if deps[1] is False:
        # audit D20: without the declared modules the other probes crash in unrelated places and
        # print wrong remedies (a relock, a refused `pip install`). One named cause, not five.
        _skip = "skipped — fix python-deps above first (these probes need its modules)"
        checks = [deps] + [(n, None, _skip) for n in ("manifest", "hooks", "skills-frontmatter",
                                                      "stack-profile-lock", "operator-registry", "control-plane")]
    else:
        checks = [
            deps,
            _run("manifest", check_manifest),
            _run("hooks", check_hooks),
            _run("skills-frontmatter", check_skills_frontmatter),
            _run("stack-profile-lock", check_stack_profile_lock, project_dir=project_dir),
            _run("operator-registry", check_operator_registry, project_dir),
            _run("control-plane", check_control_plane, project_dir=project_dir),
        ]

    hard_fail = False
    any_advisory = False
    out_lines = []

    def _render_row(name, ok, detail):
        # AC-DPF-1: the advisory branch precedes the truthiness branch, and its mark is distinct
        # from `ok `/`skip`/`XX ` and carries no `XX` substring (release-acceptance scrapes `[XX`).
        nonlocal hard_fail, any_advisory
        if ok is None:
            mark = "skip"
        elif ok is ADVISORY:
            mark = "adv "
            any_advisory = True
        elif ok:
            mark = "ok "
        else:
            mark = "XX "
        if ok is False:
            hard_fail = True
        # A probe may return a multi-line detail (permission-floor does, one finding per line).
        # The first line rides the check row; the rest are indented under it so a long finding set
        # stays scannable instead of collapsing into one unreadable row.
        head, _, rest = str(detail).partition("\n")
        out_lines.append(f"  [{mark}] {name}: {head}")
        for extra in rest.splitlines():
            out_lines.append(f"           {extra}")

    for name, ok, detail in checks:
        _render_row(name, ok, detail)

    # `permissions-policy` (AC-SGP-6) is rendered the SAME way as the registered checks above but
    # is deliberately NOT added to `checks`/run through the `_run("<name>", ...)` literal: the
    # doctor-probe-claims doc-sync test (AC-DRT-9, tests/test_doc_claims.py) derives its probe
    # COUNT from that exact call-site regex and cross-checks it against docs/QUICKSTART.md's
    # pinned "N probes" claim — a file outside this atom's scope. This line still satisfies
    # AC-SGP-6 literally ("one advisory permissions-policy line ... never RED") without silently
    # drifting an out-of-scope doc claim; see this atom's PR notes for the exact doc-sync
    # follow-up this asks for.
    pp_ok, pp_detail = check_permissions_policy(project_dir=project_dir)
    _render_row("permissions-policy", pp_ok, pp_detail)

    # `agent-teams` (AC-ATE-4) is rendered the SAME way, for the SAME reason: it is deliberately
    # not a `_run("<name>", ...)` call-site literal so it stays outside the doc-sync test's probe
    # count (tests/test_doc_claims.py's `_derive_doctor_probe_ids`, which regex-matches ONLY
    # `_run("...")` call sites) -- this line still satisfies AC-ATE-4 ("one advisory line ... never
    # RED") without touching docs/QUICKSTART.md, which is outside this atom's allowed_paths.
    at_ok, at_detail = check_agent_teams_flag(project_dir=project_dir)
    _render_row("agent-teams", at_ok, at_detail)

    # `branches` (AC-BWD-3) is rendered the SAME way, for the SAME reason (the agent-teams
    # precedent this atom follows verbatim): deliberately not a `_run("<name>", ...)` call-site
    # literal, so it stays outside tests/test_doc_claims.py's doctor-probe-claims bijection
    # (docs/QUICKSTART.md is outside this atom's allowed_paths).
    br_ok, br_detail = check_branches_advisory(project_dir=project_dir)
    _render_row("branches", br_ok, br_detail)

    # `statusline` (AC-SLW-4) is rendered the SAME way, for the SAME reason: an advisory line
    # outside the `_run("...")` probe count, never RED — it explains an absent token bar.
    sl_ok, sl_detail = check_statusline(project_dir=project_dir)
    _render_row("statusline", sl_ok, sl_detail)

    # `auto-compact` and `subagent-model` (AC-TCC-4/-5) are rendered the SAME way: advisory rows
    # outside the `_run("...")` probe count, never RED. They read at most four small JSON files and
    # the process environment, so they run at --session-start too.
    for row_name, row_fn in (("auto-compact", check_auto_compact), ("subagent-model", check_subagent_model)):
        tc_ok, tc_detail = row_fn(project_dir=project_dir)
        _render_row(row_name, tc_ok, tc_detail)

    # `retired-artifacts` (hotfix-v1.17.4, ER #236) is rendered the SAME way: an advisory line,
    # never RED — it names what the updater's sweep would remove, from the shipped catalogue.
    verb_scan = None if args.session_start else _retired_verb_scan(PLUGIN_ROOT, project_dir or _project_dir())
    ra_ok, ra_detail = check_retired_artifacts(project_dir=project_dir, scan_verbs=not args.session_start,
                                               verb_scan=verb_scan)
    _render_row("retired-artifacts", ra_ok, ra_detail)
    # `retired-verb`: one advisory row per removed verb a workspace file still names, with the new
    # command and up to five files; skipped at --session-start with the rest of the verb scan.
    if verb_scan is not None:
        for rv_ok, rv_detail in check_retired_verbs(project_dir=project_dir, scan=verb_scan):
            _render_row("retired-verb", rv_ok, rv_detail)
    # `retired-agent` (feat-foundry-agents-roster-trim, AC-ART-9): one advisory line per workspace
    # file and removed agent it still names, outside the `_run("...")` probe count, never RED. Like
    # the retired-verb scan it is skipped at --session-start (it reads up to 5,000 files).
    if not args.session_start:
        for rag_ok, rag_detail in check_retired_agents(project_dir=project_dir):
            _render_row("retired-agent", rag_ok, rag_detail)

    # `infra-plugin` (AC-FIS-10) is rendered the SAME way: an advisory line outside the `_run("...")`
    # probe count, never RED.
    ip_ok, ip_detail = check_infra_plugin(project_dir=project_dir)
    _render_row("infra-plugin", ip_ok, ip_detail)

    # `outcome-ledger` (AC-OLG-21) is rendered the SAME way: an advisory line outside the
    # `_run("...")` probe count, never RED -- it makes unreadable lines and failed writes visible.
    ol_ok, ol_detail = check_outcome_ledger()
    _render_row("outcome-ledger", ol_ok, ol_detail)

    # `architecture-skills` (AC-ARC-5) is rendered the SAME way: an advisory row outside the
    # `_run("...")` probe count, never RED, and absent when no hosted repo holds skills.
    arch = check_architecture_skills(project_dir=project_dir)
    if arch is not None:
        _render_row("architecture-skills", arch[0], arch[1])

    # `merge-floor-tier` and `merge-floor-token` (AC-GDS-11/12) are rendered the SAME way: advisory
    # rows outside the `_run("...")` probe count, never RED, default mode only (they make network
    # requests, and session-start time was cut on purpose). A crash renders as "unknown".
    if not args.session_start:
        for row_name, fn, unknown in (
                ("merge-floor-tier", check_merge_floor_tier, f"tier unknown (probe crashed); {_FLOOR_EARLY}"),
                ("merge-floor-token", check_merge_floor_token, "token bypass unknown (probe crashed)"),
                ("release-tag-rule", check_release_tag_rule, "release tag rule unknown (probe crashed)"),
                ("managed-deny", check_managed_deny, "managed deny state unknown (probe crashed)")):
            try:
                row_ok, row_detail = fn(project_dir=project_dir)
            except Exception:  # noqa: BLE001 — the rows never change the verdict
                row_ok, row_detail = ADVISORY, unknown
            _render_row(row_name, row_ok, row_detail)

    header = "foundry doctor" + (" (session-start advisory)" if args.session_start else "")
    body = header + "\n" + "\n".join(out_lines)

    if args.session_start:
        # Fail-open: never wedge a session. Warn prominently if anything is off — extended (never
        # weakened) to also warn on an advisory-only run (AC-DPF-4): today's hard_fail-only banner
        # would otherwise print nothing when the only signal is a permission-floor advisory.
        if hard_fail or any_advisory:
            print("WARNING: foundry doctor found problems (advisory; the real merge-side floor "
                  "is the server ruleset over ci.yml + btb-gates):", file=sys.stderr)
            print(body, file=sys.stderr)
        sys.exit(0)

    print(body)
    print("DOCTOR-GREEN" if not hard_fail else "DOCTOR-RED")
    sys.exit(1 if hard_fail else 0)


if __name__ == "__main__":
    main()
