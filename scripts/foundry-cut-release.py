#!/usr/bin/env python3
"""foundry-cut-release.py — the cut-release micro-workflow's thin enforcing seam (feat-foundry-cut-release).

The FIRST foundry micro-workflow's DETERMINISTIC-SEAM exit gate: verify the ordered cut preconditions →
REFUSE to emit any publish plan unless the EXISTING acceptance gate
(foundry-release-acceptance.run_acceptance) returns `pass` → emit the gotcha-correct publish plan
(annotated tag → re-pin marketplace source.sha to the TAG COMMIT → push main+tag, no force) as DATA.

It reimplements NO gate logic (it calls the existing acceptance verdict), adds NO new floor (the
orthogonal floors — front-authorization, the native merge floor (hooks/foundry-git-discipline.sh plus
the btb-gates checks), the acceptance HARD-STOP — already fired upstream), and NEVER runs `git tag` /
`git push` / any tree mutation. The operator executes the emitted
plan. No version inference (the operator picks the version); no release-time signing (a typed, dormant
seam gated to the first public release, per staged-security-threat-model).
"""
import argparse
import importlib.util
import json
import os
import subprocess
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# --- feat-foundry-verify-tag-ssh-alias-resolution: the resolve timeout is a NAMED module constant,
# mirroring the timeout=30 tag_pin_coherence's own git() helper already uses, and is passed to
# subprocess.run BY REFERENCE (never as an inline literal) so a test can monkeypatch it small
# without mocking the subprocess call itself.
SSH_RESOLVE_TIMEOUT_SECONDS = 30

# a host component that does not match this is NEVER handed to `ssh` -- the check falls back to
# the strict comparison instead. Removes option-injection shapes (a leading `-`) by construction.
_HOST_CHARSET_RE = re.compile(r"^[A-Za-z0-9._-]+$")

# The GitHub SSH endpoints, per GitHub's own documentation ("Using SSH over the HTTPS port",
# docs.github.com, verified 2026-08-04). `ssh.github.com` is not a third-party mirror or a user
# convention — it is GitHub's official SSH host on port 443, and the doc's RECOMMENDED ~/.ssh/config
# is literally `Host github.com / Hostname ssh.github.com / Port 443`, which is what an operator
# behind a firewall that blocks port 22 will have.
#
# feat-foundry-verify-tag-ssh-alias-resolution taught this check to resolve host ALIASES through
# `ssh -G`, then compared the result to the single literal "github.com" — so it resolved the alias
# correctly and rejected the answer, convicting a perfectly coherent release whose operator follows
# GitHub's documented setup. Found by dogfooding the atom on the very next release cut (v1.2.0).
#
# Deliberately a CLOSED two-element set, not a suffix match: `endswith(".github.com")` would admit
# any attacker-controlled `evil.github.com`-shaped host if DNS or ssh config were ever hostile, and
# the whole point of this check is to confirm the pin was verified against the repo an install would
# actually fetch from.
_GITHUB_SSH_HOSTS = frozenset({"github.com", "ssh.github.com"})


class CutReleaseError(Exception):
    pass


def _url_triple(origin):
    """Decompose an origin URL into (transport, host, path), or None if it decomposes into neither
    recognized shape.

    scp-like ([user@]host:path, i.e. no '://') => transport 'ssh'. url-like
    (<scheme>://[user@]host[:port]/path) => transport <scheme>, LOWERCASED (so 'SSH://' and 'ssh://'
    are the same transport). `path` has any trailing '.git' removed in both shapes.
    """
    if "://" in origin:
        scheme, _, rest = origin.partition("://")
        if not scheme or "/" not in rest:
            return None
        hostport, _, path = rest.partition("/")
        if "@" in hostport:
            hostport = hostport.rsplit("@", 1)[1]
        host = hostport.split(":", 1)[0]
        if not host or not path:
            return None
        path = path[:-4] if path.endswith(".git") else path
        return (scheme.lower(), host, path)
    if ":" in origin:
        userhost, _, path = origin.partition(":")
        host = userhost.rsplit("@", 1)[1] if "@" in userhost else userhost
        if not host or not path:
            return None
        path = path[:-4] if path.endswith(".git") else path
        return ("ssh", host, path)
    return None


def _real_ssh_resolve(host):
    """(rc, stdout) for `ssh -G host` -- the real, unmocked resolver. rc=-1 means ssh could not be
    RUN at all, mirroring tag_pin_coherence's own git() helper convention (never conflated with a
    clean non-zero exit). `timeout=` is bound BY REFERENCE to SSH_RESOLVE_TIMEOUT_SECONDS, evaluated
    at call time, so a test can monkeypatch the module constant small without mocking subprocess.run.
    argv is a list, never a shell string -- `host` is repository-controlled data (from `git remote
    get-url origin`) and is passed as a single argv element."""
    try:
        r = subprocess.run(["ssh", "-G", host], capture_output=True, text=True,
                           timeout=SSH_RESOLVE_TIMEOUT_SECONDS)
    except Exception:
        return -1, ""
    return r.returncode, (r.stdout or "")


def _resolve_ssh_host(host, resolver):
    """The resolved host (lowercased) for an ssh-shaped `host`, or None on ANY resolver failure:
    the resolver raised, could not run (rc=-1), exited non-zero, its stdout carries no line whose
    first whitespace-delimited token is exactly 'hostname', or that line's value is empty or
    whitespace-only. `resolver` is `(host) -> (rc, stdout)`, mirroring tag_pin_coherence's git()
    helper -- None selects the real `ssh -G` implementation."""
    fn = resolver if resolver is not None else _real_ssh_resolve
    try:
        rc, stdout = fn(host)
    except Exception:
        return None
    if rc != 0:
        return None
    for line in (stdout or "").splitlines():
        parts = line.split(None, 1)
        if parts and parts[0] == "hostname":
            value = parts[1].strip() if len(parts) > 1 else ""
            return value.lower() if value else None
    return None


def _load_acceptance():
    """Load the sibling foundry-release-acceptance.py (hyphenated filename → by path) for run_acceptance.
    Read-only reuse of the EXISTING gate — this module never modifies it."""
    path = os.path.join(HERE, "foundry-release-acceptance.py")
    if not os.path.isfile(path):
        raise CutReleaseError("foundry-release-acceptance.py absent — cannot reach the acceptance gate")
    spec = importlib.util.spec_from_file_location("foundry_release_acceptance", path)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception as e:                    # fail-closed: an unimportable gate is never a silent pass
        raise CutReleaseError(f"acceptance gate unimportable: {e}")
    return mod


def run_acceptance(*, tree, project_dir=None):
    """Default acceptance_fn: a thin indirection to the EXISTING artifact-sha-bound acceptance gate."""
    return _load_acceptance().run_acceptance(tree=tree, project_dir=project_dir)


def _plugin_dir(tree):
    return os.path.join(tree, ".claude-plugin")


def select_plugin_entry(mdoc):
    """The marketplace.json plugins[] entry for 'foundry' — BY NAME, never by index.

    Shared by read_versions and tag_pin_coherence so the gate cannot end up validating a different
    plugin's pin than the one the cut is bumping. Indexing [0] happens to be right only while the
    manifest stays single-plugin; the moment a second plugin is listed first, an index-based gate
    silently grades the wrong entry and calls an incoherent release coherent."""
    plugs = mdoc.get("plugins")
    if not isinstance(plugs, list) or not plugs:
        raise CutReleaseError("marketplace.json has no plugins[] list")
    named = [p for p in plugs if isinstance(p, dict) and p.get("name") == "foundry"]
    if named:
        return named[0]
    if len(plugs) == 1 and isinstance(plugs[0], dict):
        return plugs[0]                       # single-plugin manifest → unambiguous
    raise CutReleaseError("marketplace.json has no plugins[] entry named 'foundry'")


def select_infra_entry(mdoc):
    """The marketplace.json plugins[] entry named 'foundry-infra', or None when the manifest has none
    (feat-foundry-packaging-infra-plugin-split, AC-FIS-11)."""
    plugs = mdoc.get("plugins") if isinstance(mdoc, dict) else None
    for p in plugs if isinstance(plugs, list) else []:
        if isinstance(p, dict) and p.get("name") == "foundry-infra":
            return p
    return None


def infra_pin_divergence(tree):
    """(ok, detail) for AC-FIS-11. When the tree ships plugins/foundry-infra, the 'foundry-infra' entry MUST
    equal the 'foundry' entry in version, source.ref and source.sha, and plugins/foundry-infra's plugin.json
    version MUST equal the core plugin.json version. A divergence refuses and names the field. A tree with no
    foundry-infra entry and no plugins/foundry-infra directory is not applicable (ok)."""
    mj = os.path.join(_plugin_dir(tree), "marketplace.json")
    ipj = os.path.join(tree, "plugins", "foundry-infra", ".claude-plugin", "plugin.json")
    try:
        with open(mj, encoding="utf-8") as f:
            mdoc = json.load(f)
        infra = select_infra_entry(mdoc)
        core = select_plugin_entry(mdoc)
    except (OSError, ValueError, CutReleaseError) as e:
        return False, f"cannot read the marketplace manifest: {e}"
    if infra is None and not os.path.isfile(ipj):
        return True, "no foundry-infra plugin in this tree (not applicable)"
    problems = []
    if infra is None:
        problems.append("marketplace.json has no plugins[] entry named 'foundry-infra' "
                        "but plugins/foundry-infra exists")
    else:
        csrc = core.get("source") if isinstance(core.get("source"), dict) else {}
        isrc = infra.get("source") if isinstance(infra.get("source"), dict) else {}
        for field, c, i in (("version", core.get("version"), infra.get("version")),
                            ("source.ref", csrc.get("ref"), isrc.get("ref")),
                            ("source.sha", csrc.get("sha"), isrc.get("sha"))):
            if c != i:
                problems.append(f"foundry-infra {field}={i!r} differs from foundry {field}={c!r}")
    try:
        with open(os.path.join(_plugin_dir(tree), "plugin.json"), encoding="utf-8") as f:
            core_v = json.load(f).get("version")
        with open(ipj, encoding="utf-8") as f:
            infra_v = json.load(f).get("version")
        if core_v != infra_v:
            problems.append(f"plugins/foundry-infra plugin.json version={infra_v!r} differs from "
                            f"core plugin.json version={core_v!r}")
    except (OSError, ValueError, AttributeError) as e:
        problems.append(f"cannot read a plugin.json for the foundry-infra version check: {e}")
    if problems:
        return False, "; ".join(problems)
    return True, "foundry-infra version, ref and sha agree with foundry"


def infra_in_tree(tree):
    """True when the tree ships the optional foundry-infra plugin (a manifest file or a marketplace entry)."""
    if os.path.isfile(os.path.join(tree, "plugins", "foundry-infra", ".claude-plugin", "plugin.json")):
        return True
    try:
        with open(os.path.join(_plugin_dir(tree), "marketplace.json"), encoding="utf-8") as f:
            return select_infra_entry(json.load(f)) is not None
    except (OSError, ValueError):
        return False


def read_versions(tree):
    """{plugin, marketplace, marketplace_ref, marketplace_sha} from .claude-plugin/{plugin,marketplace}.json
    (the plugins[] entry named 'foundry'). Raises CutReleaseError on absent/malformed manifests."""
    pj = os.path.join(_plugin_dir(tree), "plugin.json")
    mj = os.path.join(_plugin_dir(tree), "marketplace.json")
    for p in (pj, mj):
        if not os.path.isfile(p):
            raise CutReleaseError(f"manifest absent: {os.path.relpath(p, tree)}")
    try:
        with open(pj, encoding="utf-8") as f:
            pdoc = json.load(f)
        with open(mj, encoding="utf-8") as f:
            mdoc = json.load(f)
    except (ValueError, OSError) as e:
        raise CutReleaseError(f"manifest unreadable: {e}")
    if not isinstance(pdoc, dict) or not isinstance(mdoc, dict):
        raise CutReleaseError("a manifest is not a JSON object")
    entry = select_plugin_entry(mdoc)
    src = entry.get("source")
    if not isinstance(src, dict):
        src = {}
    return {"plugin": pdoc.get("version"), "marketplace": entry.get("version"),
            "marketplace_ref": src.get("ref"), "marketplace_sha": src.get("sha"),
            "repo": src.get("repo")}


def changelog_section(tree, version):
    """The TEXT of the release's `## v<version>` CHANGELOG section — from its heading line up to (but not
    including) the next top-level `## ` heading, or end-of-file. '' when the section is absent. The trace
    source for the ER-reconciliation backstop (ER #134): the release manifest already authored on every cut."""
    path = os.path.join(tree, "CHANGELOG.md")
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8") as f:
        body = f.read()
    # the section finder lives in ONE place, the notes helper (feat-foundry-release-completeness, AC-RCM-4)
    return _rn.changelog_section_text(body, version)


def traced_ers(section_text):
    """Sorted, de-duplicated ER issue numbers cited in a CHANGELOG section. CONVICT-ONLY on the explicit
    `ER #<digits>` marker (see convict-exonerate-asymmetry): the CHANGELOG references the ER (`ER #159`) and
    its implementing PR (`(#166)`, `PR #94`) in the SAME `#NNN` namespace — matching a bare `#NNN` would
    enumerate PRs and risk a `gh issue close` against a pull request. An unmarked number is not an ER."""
    return sorted({int(n) for n in re.findall(r"\bER #(\d+)", section_text or "")})


def changelog_has_section(tree, version):
    """True iff CHANGELOG.md has a `## v<version>` heading (the cut requires the section to exist)."""
    path = os.path.join(tree, "CHANGELOG.md")
    if not os.path.isfile(path):
        return False
    with open(path, encoding="utf-8") as f:
        body = f.read()
    # tail lookahead (not \b) so a 0.7.0 request does NOT false-match `## v0.7.0.1` / `## v0.7.0-rc1`.
    return re.search(rf"(?m)^##\s+v{re.escape(version)}(?=[\s—]|$)", body) is not None


SUITE_CHECK_LABEL = "candidate tree test suite passes"
_SUITE_TIMEOUT_S = 1800


def suite_check(tree, *, runner=None):
    """AC-RSG-1/2: run the CANDIDATE tree's OWN suite and REFUSE on failure. -> (check, ok, detail).

    WHY THIS EXISTS. v0.27.0 shipped with a stale install pin: both manifests were bumped, but
    DEFAULT_MARKETPLACE_REF and the documented install lines still named the previous version, so an adopter
    who installed it and ran bootstrap got the OLD release. The four metadata preconditions above all passed
    and `run_acceptance` (validate --strict + plugin tag --dry-run + DOCTOR-GREEN) contains no pytest, so
    READY was returned TRUTHFULLY while the tree was failing its own suite. The pins are asserted only by
    tests/test_bootstrap_install_pin.py. The gate could not see the thing that broke.

    WHY THE SUITE AND NOT A PIN CHECK. A "is DEFAULT_MARKETPLACE_REF == target?" precondition would catch that
    one defect and would have to enumerate every version-bearing binding to stay correct (there are already
    three). This is the outcome-level control: it asserts all three today and the fourth the day someone
    writes that test, with no change here.

    FAIL-CLOSED. Anything that prevents a real verdict -- pytest absent, no tests/, a usage/internal error,
    nothing collected -- REFUSES, and names its cause distinctly from a test failure. `runner` is injected
    only so the selftest stays hermetic.
    """
    tests_dir = os.path.join(tree, "tests")
    if not os.path.isdir(tests_dir):
        return (SUITE_CHECK_LABEL, False,
                "no tests/ directory in the candidate tree -- cannot verify (fail-closed)")
    if runner is None:
        import subprocess

        def runner(t):
            # The verdict must be a function of the TREE, not of the operator's shell. A stray
            # PYTEST_ADDOPTS="--deselect tests/test_bootstrap_install_pin.py" left over from debugging would
            # otherwise deselect the very test this gate exists to enforce and return rc 0 — reproducing the
            # v0.27.0 incident THROUGH the gate, with no visible signal. PYTHONSAFEPATH stops a candidate
            # tree's own top-level pytest.py from shadowing the real one on sys.path[0].
            env = {k: v for k, v in os.environ.items()
                   if k not in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTHONPATH", "PYTEST_DISABLE_PLUGIN_AUTOLOAD")}
            env["PYTHONSAFEPATH"] = "1"
            p = subprocess.run([sys.executable, "-m", "pytest", "tests/", "-q", "-p", "no:cacheprovider"],
                               cwd=t, capture_output=True, text=True, timeout=_SUITE_TIMEOUT_S, env=env)
            return p.returncode, p.stdout, p.stderr
    try:
        rc, out, err = runner(tree)
    except Exception as e:                                     # noqa: BLE001 -- any failure to RUN refuses
        return (SUITE_CHECK_LABEL, False,
                f"could not run the suite: {type(e).__name__}: {e} (fail-closed)")
    if "No module named pytest" in (err or ""):
        return (SUITE_CHECK_LABEL, False, "pytest not importable -- cannot verify (fail-closed)")
    if rc == 0:
        return (SUITE_CHECK_LABEL, True, _suite_tail(out) or "suite passed")
    if rc == 5:
        return (SUITE_CHECK_LABEL, False, "no tests collected -- cannot verify (fail-closed)")
    if rc != 1:
        return (SUITE_CHECK_LABEL, False,
                f"suite could not complete (pytest exit {rc}) -- cannot verify (fail-closed)")
    return (SUITE_CHECK_LABEL, False, "TESTS FAILED -- " + (_failing_summary(out) or _suite_tail(out)
                                                            or "see the suite output"))


def _suite_tail(out):
    lines = [ln.strip() for ln in (out or "").splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def _failing_summary(out):
    """Surface the suite's OWN failing-test names, so the operator can act without re-running by hand.

    Each name is truncated: pytest's -q `FAILED` line appends the short assertion reason, which can carry
    the compared VALUES (an assertion over a token would land verbatim in a verdict an operator might paste
    into an issue). The node id is what makes the failure actionable; the diff is not."""
    names = [ln.strip()[:120] for ln in (out or "").splitlines() if ln.strip().startswith("FAILED")]
    if not names:
        return ""
    shown = "; ".join(names[:5])
    return shown + (f" (+{len(names) - 5} more)" if len(names) > 5 else "")


def tag_pin_coherence(tree, version, *, resolver=None):
    """(ok, detail) for AC-TPC-1/-2/-4/-5: when tag vTARGET already exists, the marketplace.json
    reachable AT THAT TAG must pin a COMMIT (never an annotated-tag object) that is inside the
    released history and whose plugin.json version is TARGET.

    Adopters install by ref, so the tag's own tree is what a `marketplace add <repo>#vX.Y.Z`
    resolves. The old plan tagged BEFORE re-pinning, so the tag served the PREVIOUS release's sha
    and an install by ref delivered the previous version's code. That shipped twice (v1.0.0 and
    v1.0.1) before being caught. Absent tag => not applicable (a first cut cannot be coherent yet;
    the re-pin has not happened).

    `resolver` (feat-foundry-verify-tag-ssh-alias-resolution) is an OPTIONAL keyword-only injection
    seam for the source.repo cross-check's ssh-host resolution -- `(host) -> (rc, stdout)`, mirroring
    the shipped `acceptance_fn` / `er_state_fn` / `suite_runner` convention. Defaults to the real
    `ssh -G` resolver. `main()`'s `--verify-tag` branch passes NO resolver argument, mirroring the
    existing never-inject guard on the `cut_release` CLI path.
    """
    tag = f"v{version}"

    def git(*a):
        """(rc, stdout). rc=-1 means the command could not be RUN at all — never conflated with a
        clean non-zero exit, because 'I could not check' must not read as 'I checked and it is
        absent'. Mirrors suite_check's any-failure-to-RUN-refuses convention."""
        try:
            r = subprocess.run(["git", "-C", tree, *a],
                               capture_output=True, text=True, timeout=30)
        except Exception:
            return -1, ""
        return r.returncode, (r.stdout or "").strip()

    # --- FAIL CLOSED WHEN THE CHECK CANNOT RUN. `git rev-parse --verify refs/tags/X` exits non-zero
    # for "not a git repository", "dubious ownership" (safe.directory — routine in CI containers and
    # any checkout owned by another uid), a corrupt object store and permission errors, all
    # indistinguishably from "the tag is absent". Probing --git-dir first separates them, so a
    # tree the gate cannot inspect REFUSES instead of reporting not-applicable and sailing to READY.
    rc, _ = git("rev-parse", "--git-dir")
    if rc != 0:
        return False, (f"cannot verify the install pin: {tree} is not a readable git repository "
                       f"(git rev-parse --git-dir {'could not run' if rc < 0 else f'exited {rc}'}). "
                       f"The coherence gate refuses rather than reporting not-applicable.")

    rc, _ = git("rev-parse", "--verify", f"refs/tags/{tag}")
    if rc != 0:
        return True, (f"tag {tag} does not exist yet (first cut — not applicable; the emitted plan's "
                      f"order is what carries AC-TPC-3 here, and `--verify-tag` re-checks after tagging)")
    rc, blob = git("show", f"{tag}:.claude-plugin/marketplace.json")
    if rc != 0:
        return False, f"tag {tag} carries no .claude-plugin/marketplace.json"
    try:
        src = select_plugin_entry(json.loads(blob)).get("source") or {}
        sha, ref, repo = src.get("sha", ""), src.get("ref", ""), src.get("repo", "")
    except Exception as e:
        return False, f"marketplace.json at {tag} is unreadable: {type(e).__name__}: {e}"
    if ref != tag:
        return False, f"source.ref at {tag} is {ref!r}, expected {tag!r}"

    # --- source.sha MUST be a full 40-hex object name. git resolves arbitrary revision expressions,
    # so without this an unvalidated value like "main", "HEAD" or "v1.0.0^{commit}" types as a commit
    # and passes every check below — and a BRANCH NAME is a MUTABLE pin, which destroys the exact
    # immutable-artifact property AC-TPC-1 asserts. An abbreviation can also be ambiguous in a larger
    # clone than the one that cut the release.
    if not re.fullmatch(r"[0-9a-f]{40}", sha or ""):
        return False, (f"source.sha at {tag} is {sha!r} — not a full 40-character lowercase hex "
                       f"commit id. A ref name or abbreviation is a MUTABLE pin: what an adopter "
                       f"resolves would change as the ref moves.")

    rc, kind = git("cat-file", "-t", sha)
    if rc != 0:
        return False, f"source.sha {sha[:12]}… at {tag} does not resolve in this repo"
    if kind != "commit":
        return False, (f"source.sha at {tag} names a {kind} object, not a commit — use "
                       f"`git rev-parse {tag}^{{commit}}`")

    rc, tagc = git("rev-parse", f"{tag}^{{commit}}")
    if rc != 0:
        return False, f"cannot resolve the commit for tag {tag}"
    rc, parent = git("rev-parse", f"{tag}^{{commit}}~1")
    parent = parent if rc == 0 else ""

    # --- The pin must be the TAG COMMIT ITSELF or its FIRST PARENT — not merely an ancestor.
    # `merge-base --is-ancestor` admits every commit reachable from the tag, which after any merge is
    # every commit of every branch ever merged in. Since the version bump lands at the START of
    # release work, several ancestors carry the target version, so an ancestor-plus-version check
    # would admit a pin naming the version-bump commit and silently omit everything that landed
    # after it — the same "adopter receives the wrong code" outcome, displaced by a few commits.
    # The plan's own shape is exactly two: R2 (tag == pinning commit) or R (its parent).
    if sha not in (tagc, parent):
        rc, anc = git("merge-base", "--is-ancestor", sha, f"{tag}^{{commit}}")
        where = "an ancestor of, but not adjacent to," if anc == 0 and rc == 0 else "NOT in"
        return False, (f"source.sha {sha[:12]}… at {tag} is {where} the released history. The pin "
                       f"MUST name the tag commit ({tagc[:12]}…) or its first parent "
                       f"({parent[:12] + '…' if parent else 'none'}) — the plan's R2/R shape. A pin "
                       f"reaching further back omits everything committed after it.")

    # --- both the PINNED commit and the TAG commit must carry the target version. The pinned commit
    # is what a sha-resolving client installs; the tag commit is what a ref-resolving (or
    # ref-falling-back) client installs. Checking only the former leaves the ref path unasserted.
    for label, commit in (("pinned commit", sha), ("tag commit", tagc)):
        rc, pj = git("show", f"{commit}:.claude-plugin/plugin.json")
        if rc != 0:
            return False, f"the {label} {commit[:12]}… has no .claude-plugin/plugin.json"
        try:
            found = json.loads(pj).get("version")
        except Exception:
            return False, f"plugin.json at the {label} {commit[:12]}… is unreadable"
        if found != version:
            return False, (f"INCOHERENT INSTALL PIN: installing #{tag} resolves the {label} "
                           f"{commit[:12]}…, whose plugin.json says version {found!r} — but this "
                           f"release is {version!r} (tag commit {tagc[:12]}…). An adopter "
                           f"installing by ref would receive {found!r}, not {version!r}. Re-pin "
                           f"BEFORE tagging, then place the tag on the re-pin commit.")

    # --- source.repo cross-check. The gate resolves the sha against the LOCAL repo, which is only
    # meaningful if the local repo IS source.repo. Refuse on a definite mismatch; when origin is
    # unresolvable say so in the detail rather than implying the check ran.
    #
    # feat-foundry-verify-tag-ssh-alias-resolution: for an ssh-shaped origin (transport "ssh" AND a
    # host passing the charset gate) whose `ssh -G` resolution SUCCEEDS, equivalence is (resolved
    # host, owner/repo path) instead of the literal three-prefix strip -- an ssh-config host alias
    # (`git@personal-github:owner/repo`) now resolves through the SAME tool that resolves it for
    # `git` itself. EVERY resolver failure -- ssh absent, non-zero exit, timeout, no `hostname` line,
    # an empty-valued `hostname`, a charset-violating host (never handed to ssh at all), or a
    # non-ssh / undecomposable origin -- falls back to the STRICT comparison below, byte-identical to
    # what ships on main today. There is exactly one non-fallback answer (the resolved-host path);
    # the strict comparison is retained only as its fallback, never applied in parallel.
    rc, origin = git("remote", "get-url", "origin")
    note = ""
    if rc == 0 and origin and repo:
        norm_origin = origin.rstrip("/")
        triple = _url_triple(norm_origin)
        ssh_shaped = bool(triple) and triple[0] == "ssh" and _HOST_CHARSET_RE.fullmatch(triple[1] or "")
        resolved_host = _resolve_ssh_host(triple[1], resolver) if ssh_shaped else None
        if resolved_host is not None:
            # AC-VTA-2: an ssh-shaped origin whose resolution succeeded -- resolved host + path only.
            path = triple[2]
            if not (resolved_host.lower() in _GITHUB_SSH_HOSTS and path.lower() == str(repo).lower()):
                return False, (f"source.repo at {tag} is {repo!r} but the resolved ssh origin (host "
                               f"{resolved_host!r}, path {path!r}) does not match. The pin was "
                               f"verified against THIS repo's objects; an install by ref would fetch "
                               f"from {repo!r}, which was not checked.")
        else:
            # AC-VTA-3: no URL triple, a non-ssh transport, or ANY resolver failure -- fall back to
            # the STRICT comparison, unchanged from main.
            norm = norm_origin
            for pre in ("git@github.com:", "https://github.com/", "ssh://git@github.com/"):
                if norm.startswith(pre):
                    norm = norm[len(pre):]
            norm = norm[:-4] if norm.endswith(".git") else norm
            if norm.lower() != str(repo).lower():
                return False, (f"source.repo at {tag} is {repo!r} but origin resolves to {norm!r}. The "
                               f"pin was verified against THIS repo's objects; an install by ref would "
                               f"fetch from {repo!r}, which was not checked.")
    elif repo:
        note = f"; source.repo {repo!r} NOT cross-checked (no resolvable origin remote)"
    return True, (f"install pin at {tag} resolves {sha[:12]}… (version {version}, "
                  f"{'tag commit' if sha == tagc else 'tag parent'}) — coherent{note}")


def published_tag_coherence(tree, version, *, ls_remote=None):
    """(ok, detail) — the NON-HERMETIC, POST-PUSH check: the tag an adopter fetches must be the tag
    this release verified.

    `tag_pin_coherence` proves the pin is coherent inside the LOCAL object store. That check — and
    the whole pytest suite — is structurally blind to one thing: whether the tag exists UPSTREAM at
    all, and whether upstream's tag resolves to the commit the local one does. Nothing hermetic can
    see it, because the answer lives on a remote.

    That blindness has published twice in one day. The F3 zero-history reset deleted the `v0.26.x`
    tags upstream while every local check stayed green, so every copy-pasted install line resolved a
    dead ref for every stranger. A second instance followed the same day. Both were found by a human
    reading the published artifact, which is not a control.

    WHY COMPARING REFS IS ENOUGH TO PROVE THE PINNED SHA EXISTS UPSTREAM. `ls-remote` lists refs; it
    cannot test an arbitrary object. But `tag_pin_coherence` has already established that `source.sha`
    is the tag commit or its FIRST PARENT (AC-TPC-5's adjacency check — never merely an ancestor). So
    if upstream's peeled tag resolves to the same commit as the local tag, the pinned sha is that
    commit or its parent, both necessarily reachable from upstream's tag, hence present upstream. The
    ref comparison covers the sha transitively. This derivation is the reason the check is sound, so
    it is stated rather than left for a reader to reconstruct — and it is why this function REFUSES
    when `tag_pin_coherence` has not been run and passed (below): without adjacency the derivation
    does not hold.

    ORDERING. This CANNOT run at `--verify-tag` time. The plan's step order is tag -> verify-tag ->
    push, so at verify-tag the tag is deliberately local-only and an upstream probe would fail every
    correct release. It is a separate step AFTER both pushes, which is the first moment the property
    is real.

    `ls_remote` is an OPTIONAL keyword-only injection seam -- `(tree, tag) -> (rc, stdout)` --
    mirroring the shipped `resolver` / `acceptance_fn` / `er_state_fn` / `suite_runner` convention.
    `main()`'s `--verify-published` branch passes NO argument, mirroring the existing never-inject
    guard on the CLI path.
    """
    tag = f"v{version}"

    def git(*a):
        """(rc, stdout). rc=-1 means the command could not be RUN at all — never conflated with a
        clean non-zero exit, for the same reason tag_pin_coherence's helper separates them."""
        try:
            r = subprocess.run(["git", "-C", tree, *a],
                               capture_output=True, text=True, timeout=30)
        except Exception:
            return -1, ""
        return r.returncode, (r.stdout or "").strip()

    # --- the local pin must ALREADY be coherent. This check's soundness rests on AC-TPC-5 adjacency
    # (see the docstring derivation); running it against an unverified local pin would compare two
    # refs and report a green that proves nothing about the sha. Fail closed, and name the order.
    ok, detail = tag_pin_coherence(tree, version)
    if not ok:
        return False, (f"refusing the upstream check: the LOCAL pin is not coherent, so comparing "
                       f"refs would prove nothing about source.sha — {detail}")

    rc, local = git("rev-parse", f"{tag}^{{commit}}")
    if rc != 0 or not local:
        return False, (f"tag {tag} does not resolve locally, so there is nothing to compare "
                       f"upstream against. Tag first, then push, then re-run this check.")

    # --- the probe. `refs/tags/X^{}` is the PEELED commit of an annotated tag; a lightweight tag
    # emits no peeled line, so both refspecs are requested and the peeled one preferred when present.
    if ls_remote is None:
        rc, out = git("ls-remote", "origin", f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}")
    else:
        rc, out = ls_remote(tree, tag)

    # --- A NETWORK FAILURE IS NOT A PASS. The entire point of this check is that it leaves the
    # hermetic world, so "I could not reach the remote" must never render as "the remote is fine".
    # It refuses, exactly as tag_pin_coherence refuses an unreadable git dir.
    if rc != 0:
        return False, (f"cannot verify the published tag: `git ls-remote origin refs/tags/{tag}` "
                       f"{'could not run' if rc < 0 else f'exited {rc}'}. This check is non-hermetic "
                       f"by design; an unreachable remote is REFUSED, never reported as coherent.")

    peeled, plain = "", ""
    for line in (out or "").splitlines():
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        obj, ref = parts[0].strip(), parts[1].strip()
        if ref == f"refs/tags/{tag}^{{}}":
            peeled = obj
        elif ref == f"refs/tags/{tag}":
            plain = obj
    upstream = peeled or plain

    # --- THE F3 CLASS. The tag resolves locally and the pin is coherent, but the ref an adopter
    # would fetch is simply not there. Every published install line is dead and nothing local says so.
    if not upstream:
        return False, (f"PUBLISHED TAG MISSING: {tag} resolves locally to {local[:12]}… and its pin "
                       f"is coherent, but `ls-remote origin` lists no refs/tags/{tag}. Every "
                       f"published `#{tag}` install line resolves a dead ref. Push the tag "
                       f"(`git push origin {tag}`), then re-run.")

    if upstream != local:
        return False, (f"PUBLISHED TAG DIVERGED: {tag} resolves upstream to {upstream[:12]}… but "
                       f"locally to {local[:12]}…. An adopter installing `#{tag}` receives the "
                       f"upstream commit, which is NOT the one this release verified. Do not "
                       f"reconcile by force-pushing the tag — determine which is correct first.")

    return True, (f"published tag {tag} resolves upstream to {upstream[:12]}…, matching the verified "
                  f"local tag; source.sha is that commit or its first parent, so the pin resolves "
                  f"from a clean clone")


def worktree_clean(tree):
    """(ok, detail) — the candidate tree has no uncommitted tracked changes.

    Load-bearing because of the AC-TPC-3 reorder: the tag now lands on R2, a commit made AFTER the
    acceptance verdict. Any modification sitting here at cut time would be committed into R2 by the
    plan's re-pin step and published under the release tag having never been seen by the suite or
    the acceptance gate. Fails CLOSED when git cannot be run, same as tag_pin_coherence."""
    try:
        r = subprocess.run(["git", "-C", tree, "status", "--porcelain"],
                           capture_output=True, text=True, timeout=30)
    except Exception as e:
        return False, f"cannot check the working tree: {type(e).__name__}: {e}"
    if r.returncode != 0:
        return False, f"cannot check the working tree: git status exited {r.returncode}"
    dirty = [ln for ln in (r.stdout or "").splitlines() if ln.strip()]
    if dirty:
        return False, ("uncommitted changes present — the re-pin commit (R2) would sweep them into "
                       f"the release tag ungated: {'; '.join(dirty[:5])}"
                       f"{f' (+{len(dirty) - 5} more)' if len(dirty) > 5 else ''}")
    return True, "clean"


def _safe_in(value, collection):
    """`value in collection`, but never raises. Security-review FIX 4: `plugins[].version` is read
    straight out of a JSON manifest with no schema validation upstream of preflight(); if it is a
    JSON object or array (malformed, but valid JSON) it is UNHASHABLE, and a bare `in` against the
    `allowed_mp_versions` set raises an unhandled TypeError -- main() catches only
    CutReleaseError, so this would traceback instead of a NAMED refusal. An unhashable value simply
    reads as 'not a member' here, which the existing check already turns into a named, detailed
    refusal (the `!r`-formatted value is printed). Fails closed either way: this guards a crash
    into a refusal, never a refusal into a pass."""
    try:
        return value in collection
    except TypeError:
        return False


def _semver_tuple(s):
    """(major, minor, patch) ints from a 'X.Y.Z' string, or None when unparseable. Never raises --
    an absent/malformed version must read as 'cannot compare', not crash the preflight."""
    try:
        parts = tuple(int(p) for p in (s or "").split("."))
    except (TypeError, ValueError):
        return None
    return parts if len(parts) == 3 else None


def _changelog_versions(tree):
    """Every `## vX.Y.Z` version CHANGELOG.md's own headings name, in the candidate tree, as
    (version_tuple, version_string) pairs. Grounds 'the immediately-preceding release' in the
    project's own recorded history rather than a semver-arithmetic guess -- a guess cannot know
    whether the prior cut bumped patch, minor or major."""
    path = os.path.join(tree, "CHANGELOG.md")
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        body = f.read()
    out = []
    for m in re.finditer(r"(?m)^##\s+v(\d+\.\d+\.\d+)(?=[\s—]|$)", body):
        t = _semver_tuple(m.group(1))
        if t is not None:
            out.append((t, m.group(1)))
    return out


def _immediately_preceding_release(tree, version):
    """The highest CHANGELOG-recorded version STRICTLY LESS than `version`, read from the candidate
    tree, or None when there is none (e.g. the very first release). By the time preflight runs, R
    already carries the just-authored `## vTARGET` CHANGELOG section (step 1 of the runbook), so
    this naturally excludes it and returns the release cut immediately before it."""
    target_t = _semver_tuple(version)
    if target_t is None:
        return None
    candidates = [(t, s) for t, s in _changelog_versions(tree) if t < target_t]
    if not candidates:
        return None
    return max(candidates)[1]


def preflight(tree, version, *, suite_runner=None, project_dir=None):
    """The ordered cut preconditions as [(check, ok, detail)]. ok iff plugin==target ∧
    marketplace.json names EITHER target OR the immediately-preceding CHANGELOG-recorded release
    (feat-foundry-install-line-unpinning, AC-ILU-11/13: its version/ref bump is DEFERRED to the
    re-pin commit R2, so a release commit R may deliberately leave marketplace.json at the PREVIOUS
    release -- never an arbitrary one) ∧ marketplace.json's own source.ref names its own advertised
    version ∧ CHANGELOG has the `## v<version>` section ∧ the candidate tree's suite passes.
    DOCTOR-GREEN is the acceptance gate's job and is NOT re-checked here (no reimplemented gate logic).

    ORDERING IS LOAD-BEARING (AC-RSG-3): the four cheap metadata checks are evaluated FIRST and, if any
    fails, this returns WITHOUT running the suite -- a typo'd version still refuses in milliseconds instead
    of paying two-to-three minutes to be told what a string compare already knew.

    NOTE on the two marketplace.json check LABELS below (feat-foundry-install-line-unpinning,
    AC-ILU-13): the label strings are UNCHANGED from before this atom -- they are a frozen expected
    list in the sibling atom feat-foundry-cut-release-reconcile's fixture
    (tests/fixtures/release/cut-release-reconcile-sweep.yaml, AC-CRRC-6), which is out of THIS
    atom's allowed_paths and denied here. Only the underlying boolean condition changed (strict
    equality -> target-or-immediately-preceding-release), which that fixture does not inspect. The
    "(bump BOTH manifests)" label wording is now stale prose the deferred sequencing has outgrown;
    reconciling it needs a coordinated edit across both atoms' frozen fixtures and is out of this
    atom's scope -- flagged for the operator/a follow-up ER rather than silently worked around. Both
    checks' DETAIL text (the third tuple element, not frozen by that fixture) no longer instructs
    "bump BOTH manifests" -- see below.
    """
    v = read_versions(tree)
    tag = f"v{version}"
    cl_present = changelog_has_section(tree, version)
    preceding = _immediately_preceding_release(tree, version)
    allowed_mp_versions = {ver for ver in (version, preceding) if ver is not None}
    mp_version_ok = _safe_in(v["marketplace"], allowed_mp_versions)
    mp_ref_self_consistent = (
        v["marketplace"] is not None and v["marketplace_ref"] == f"v{v['marketplace']}"
    )
    cheap = [
        ("plugin.json version == target",
         v["plugin"] == version, f"plugin.json={v['plugin']!r} target={version!r}"),
        ("marketplace.json version == target (bump BOTH manifests)",
         mp_version_ok,
         f"marketplace.json={v['marketplace']!r} target={version!r} allowed={sorted(allowed_mp_versions)!r} "
         f"-- the immediately-preceding CHANGELOG-recorded release is TOLERATED (the bump may be "
         f"deferred to the re-pin commit R2); any OTHER version, ahead or further behind, refuses"),
        ("marketplace source.ref == vTARGET",
         mp_ref_self_consistent,
         f"source.ref={v['marketplace_ref']!r} marketplace.json version={v['marketplace']!r} -- "
         f"must name marketplace.json's OWN advertised version, target or the tolerated preceding one"),
        ("CHANGELOG.md has the ## vTARGET section",
         cl_present, f"## {tag} section: present={cl_present}"),
        # AC-TPC-9: the tree must be CLEAN. The reorder creates R2 (and places the tag on it) after
        # the acceptance verdict, so anything left modified here would be swept into the release
        # tag without ever having been gated. Checked cheaply, before the suite.
        ("working tree is clean (R2 is created after the gate runs)",) + worktree_clean(tree),
        # AC-TPC-2: what an adopter installing by ref actually resolves. Not applicable until the
        # tag exists, so a first cut passes and a RE-run convicts an incoherent one.
        ("install pin at vTARGET resolves this release",) + tag_pin_coherence(tree, version),
    ]
    # AC-FIS-11: the two-plugin pin agreement. Added only when the tree ships foundry-infra, so a
    # single-plugin tree keeps the frozen check list above byte-for-byte.
    if infra_in_tree(tree):
        cheap.append(("foundry-infra pins agree with foundry (version, ref, sha)",) + infra_pin_divergence(tree))
    # feat-foundry-release-completeness (AC-RCM-9/10): the docs checks run at HEAD while no tag exists, and
    # the cut refuses while one is FAIL. Added only when the caller names a project dir, so a caller
    # that does not (the frozen fixtures) keeps the check list above byte-for-byte.
    if project_dir is not None:
        try:
            cheap.append(("docs-impact: every change entry has a docs line and its cited docs changed",)
                         + check_docs_impact(tree, "HEAD", version, project_dir))
            cheap.append(("readme-surface: README.md is cited when the surface set changed",)
                         + check_readme_surface(tree, "HEAD", version))
            cheap.append(("retired-names: no scanned doc names a removed verb or agent",)
                         + check_retired_names(tree, "HEAD"))
            cheap.append(("docs-sweep: every doc that names a changed thing has a verdict",)
                         + check_docs_sweep(tree, "HEAD", version, project_dir))
        except ObserveError as e:
            cheap.append(("docs checks could not run", False, _clean(e)))
    if not all(c[1] for c in cheap):
        return cheap
    return cheap + [suite_check(tree, runner=suite_runner)]


def publish_plan(tree, version):
    """The ordered publish plan as DATA (command strings) — NEVER executed.

    ORDER IS LOAD-BEARING (feat-foundry-tag-pin-coherence, AC-TPC-3): RE-PIN FIRST, THEN TAG.
    Adopters install by ref, which resolves marketplace.json AT THE TAG. The previous order tagged
    the release commit and re-pinned afterwards, so the tag's own tree still carried the PREVIOUS
    release's sha and `marketplace add <repo>#vX.Y.Z` delivered the PREVIOUS version's code. That
    shipped twice (v1.0.0, v1.0.1) and was hand-corrected both times by moving the tag.

    A commit cannot contain its own hash, so the pin necessarily names the CONTENT commit (R) while
    the tag sits on the PINNING commit (R2). Both are inside the released history, which is exactly
    what the gate's adjacency check (AC-TPC-5) asserts.

    THE RE-PIN COMMIT IS PATH-SCOPED, AND THE TAG IS RE-VERIFIED BEFORE ANY PUSH. Reordering moves
    the tag off R (the commit the acceptance gate inspected) and onto R2, which is created AFTER the
    verdict. A bare `commit -am` would sweep every modified tracked file into R2 and publish it under
    the release tag having never been gated. Committing ONLY the manifest keeps R2's delta to the one
    line the reorder exists for, and the `--verify-tag` step re-runs the machine check against the
    tag that actually now exists — which is the ONLY point at which the coherence gate is not
    structurally a no-op.

    THE PLAN ENDS WITH A NON-HERMETIC CHECK, AFTER THE PUSHES. Everything above — and the whole
    pytest suite — reasons about the LOCAL object store, so none of it can see "the tag is not
    upstream" or "upstream's tag resolves elsewhere". That blind spot published twice in one day
    when the F3 zero-history reset deleted the tags upstream while every local check stayed green.
    `--verify-published` closes it, and it CANNOT be folded into `--verify-tag`: at that point the
    tag is deliberately local-only, so an upstream probe would refuse every correct release.
    """
    tag = f"v{version}"
    return [
        f"git -C {tree} status --porcelain                         # MUST be empty: R2 is created after the gate ran",
        f"CONTENT=$(git -C {tree} rev-parse HEAD)                  # the release commit (R) — the code being shipped",
        "# edit .claude-plugin/marketplace.json: set plugins[foundry].version = "
        f"{version}, source.sha = $CONTENT, and source.ref = {tag}"
        + (f" -- AND the SAME three values on plugins[foundry-infra] (version, source.ref, source.sha), in the "
           f"SAME commit (AC-FIS-11)" if infra_in_tree(tree) else "")
        + "  # feat-foundry-install-line-unpinning "
        "AC-ILU-11: ALL THREE land in R2, never in R -- a version bump left behind here (still naming "
        "the PREVIOUS release) reads as a coherent tag to tag_pin_coherence (which checks source.ref, "
        "never plugins[].version), so the machine re-check step below would report the tag as "
        "coherent over a catalogue advertising the wrong version",
        f"git -C {tree} commit -m 'release: re-pin marketplace source.sha to the {tag} content commit' "
        f"-- .claude-plugin/marketplace.json  # (R2) PATH-SCOPED — commit ONLY the manifest, or stray "
        f"working-tree edits are swept into the tag ungated",
        f"git -C {tree} tag -a {tag} -m 'agentic-foundry {tag}'    # annotated tag at R2 — the commit that CARRIES the pin",
        f"python3 scripts/foundry-cut-release.py --tree {tree} --version {version} --verify-tag  # MACHINE re-check; must print TAG-PIN-COHERENT",
        f"git -C {tree} push origin main                           # never force-push. If this is "
        f"REFUSED ('protected branch hook declined'), main requires a PR — take the FALLBACK below. "
        f"The tag push is unaffected either way",
        f"git -C {tree} push origin {tag}                          # if rejected by a parallel push: reconcile by MERGE, never force-push",
        f"# FALLBACK — only when the main push above was refused. On a repo whose main carries branch\n"
        f"# protection with enforce_admins, a direct push CANNOT succeed for anyone, so this is the\n"
        f"# normal path there rather than an exception:\n"
        f"#   git -C {tree} push origin HEAD:refs/heads/release/{tag}\n"
        f"#   open a PR from release/{tag} into main, carrying whatever lane/review signal this repo's\n"
        f"#   checks require, and land it once they are green.\n"
        f"# A squash or rebase landing REWRITES R and R2, so the tag's commit will NOT be an ancestor\n"
        f"# of main. That is expected and harmless: the TAG keeps both commits reachable, and an\n"
        f"# install resolves marketplace.json at the REF and the plugin at source.sha — never via the\n"
        f"# branch. Confirm content parity with:  git -C {tree} diff {tag}^{{commit}} origin/main",
        f"python3 scripts/foundry-cut-release.py --tree {tree} --version {version} --verify-published  "
        f"# NON-HERMETIC post-push re-check; must print PUBLISHED-TAG-COHERENT",
    ]


def signing_seam():
    """Typed, DISABLED release-time signing/provenance seam. Sigstore/SLSA is gated to the first PUBLIC
    release (staged-security-threat-model); a private release does not trigger it. No behavior today."""
    return {"status": "not-applicable", "reason": "signing gated to first public release (deferred by design)"}


def er_reconcile_steps(version, ers, repo=None):
    """The ER-reconciliation backstop (ER #134 part 2) as plan DATA. One operator-executed `gh issue close`
    per traced ER, in ascending order, with a release-referencing comment — appended AFTER the push steps so
    an ER only closes once its release is on `main`. Empty list when the release traces to no ER (no spurious
    command). NEVER executed here — the operator runs it, exactly as with the tag/push plan."""
    if not ers:
        return []
    rflag = f" -R {repo}" if repo else ""
    comment = f"Released in v{version} — reconciled at cut by /foundry:cut-release (ER #134 backstop)."
    return [f"gh{rflag} issue close {n} --reason completed --comment '{comment}'"
            f"   # ER-reconciliation backstop (ER #134); no-op if already closed" for n in ers]


def _gh_er_state(ers, repo=None):
    """Default `er_state_fn`: resolve each traced ER's open/closed state via `gh issue view`. Read-only, the
    ONLY network touchpoint, and FAIL-SAFE — returns None (→ `unavailable`, state unknown) on absent `gh`, a
    query error, or a timeout, so an offline cut NEVER reports an ER as closed on unknown state (R3)."""
    import subprocess
    rflag = ["-R", repo] if repo else []
    out = {}
    for n in ers:
        try:
            p = subprocess.run(["gh", *rflag, "issue", "view", str(n), "--json", "state", "-q", ".state"],
                               capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            return None
        if p.returncode != 0:
            return None
        out[n] = p.stdout.strip().lower()
    return out


def cut_release(tree, version, *, acceptance_fn=None, er_state_fn=None, suite_runner=None, project_dir=None):
    """The deterministic-seam. preflight → (if ok) acceptance_fn(tree) → (if pass) publish_plan. Returns a
    verdict dict {state ∈ refused|gated|ready, ...}. NEVER runs git tag/push/gh or mutates the tree.
    acceptance_fn and er_state_fn are dependency-injected (defaults to the real gate / gh resolver) so the
    selftest is hermetic. On READY, appends the ER-reconciliation backstop (ER #134): `traced_ers` from the
    CHANGELOG section, `gh issue close` plan steps, and a fail-safe `open_ers` advisory."""
    acceptance_fn = acceptance_fn or run_acceptance
    if er_state_fn is None:
        er_state_fn = _gh_er_state
    pf = preflight(tree, version, suite_runner=suite_runner, project_dir=project_dir)
    failed = [c for c in pf if not c[1]]
    if failed:
        return {"state": "refused", "stage": "preflight", "preflight": pf,
                "failures": [f"{c[0]}: {c[2]}" for c in failed], "plan": None}
    verdict = acceptance_fn(tree=tree)
    if verdict.get("verdict") != "pass":
        return {"state": "gated", "stage": "acceptance", "preflight": pf, "acceptance": verdict,
                "failures": list(verdict.get("failures", [])), "plan": None}
    repo = read_versions(tree).get("repo")
    ers = traced_ers(changelog_section(tree, version))
    plan = publish_plan(tree, version) + er_reconcile_steps(version, ers, repo)
    states = er_state_fn(ers, repo=repo) if ers else None     # unknown state ≠ closed (fail-safe, R3)
    er_state_checked = states is not None
    open_ers = sorted(n for n in ers if str(states.get(n, "")).lower() == "open") if er_state_checked else []
    return {"state": "ready", "stage": "publish-plan", "preflight": pf, "acceptance": verdict,
            "signing": signing_seam(), "plan": plan, "traced_ers": ers,
            "open_ers": open_ers, "er_state_checked": er_state_checked, "failures": []}


# ============================================================================================== #
# feat-foundry-release-completeness: --next (phases from live state) and --verify-complete
# (one checklist line per release item). Every result is derived from OBSERVATIONS (safe git reads,
# `git ls-remote`, `gh` GET reads, `npm view`); nothing is written, no progress file exists.
# ============================================================================================== #
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import shlex                                   # noqa: E402
import foundry_release_notes as _rn          # noqa: E402 -- the ONLY code that builds release notes

ITEMS = ("tag", "npm", "github-release", "docs-impact", "readme-surface", "retired-names", "docs-sweep",
         "docs-repos", "workspace-mentions", "quality-capture", "retro")
TAG_BOUND = ("npm", "github-release", "docs-impact", "readme-surface", "retired-names", "docs-sweep")
CONFIGURABLE = ("docs-repos", "workspace-mentions", "retro")
OPTIONAL = ("quality-capture",)
PASS, FAIL, SKIPPED = "PASS", "FAIL", "SKIPPED"

_GIT_BASE = ["git", "-c", "core.fsmonitor=false", "-c", "log.showSignature=false", "--literal-pathspecs"]
_OBS_TIMEOUT_S = 60
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
_TAG_RE = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+$")
_BRANCH_RE = re.compile(r"^(?!-)[A-Za-z0-9._/-]+$")
_REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
_REGULAR_MODES = ("100644", "100755")
_PROJECT_CONFIG = ".claude/foundry-project.json"


class ObserveError(Exception):
    """A read of live state failed (non-zero exit that does not mean 'absent', a timeout, or a missing
    executable). `--next` refuses on it; `--verify-complete` reports the item that needs it as FAIL.
    Printed as `<what>: <detail>`."""

    def __init__(self, what, detail="failed"):
        super().__init__(f"{what}: {detail}")


_doctor_mod = None


def _load_doctor():
    """The sibling foundry-doctor.py (by path), loaded once. The retired-name patterns and the
    non-printable filter come from it; this module builds no pattern of its own."""
    global _doctor_mod
    if _doctor_mod is None:
        path = os.path.join(HERE, "foundry-doctor.py")
        spec = importlib.util.spec_from_file_location("foundry_doctor_for_cut_release", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _doctor_mod = mod
    return _doctor_mod


def _clean(value, cap=400):
    """A value read from a remote, a file or a config, passed through the doctor's non-printable filter.
    `cap=None` keeps the whole value (a printed command is never cut)."""
    text = _load_doctor()._strip_nonprintable(value)
    return text if cap is None else text[:cap]


def _run(argv, *, input=None, binary=False):
    env = None
    if argv and argv[0] == "git":
        env = {**os.environ, "GIT_NO_LAZY_FETCH": "1"}   # a read never fetches a missing object from a remote
    try:
        r = subprocess.run(argv, capture_output=True, timeout=_OBS_TIMEOUT_S, input=input, env=env)
    except FileNotFoundError:
        raise ObserveError(argv[0], "is not installed")
    except subprocess.TimeoutExpired:
        raise ObserveError(argv[0], f"timed out after {_OBS_TIMEOUT_S} s")
    except (OSError, subprocess.SubprocessError) as e:
        raise ObserveError(argv[0], f"could not run ({type(e).__name__})")
    out = r.stdout if binary else r.stdout.decode("utf-8", "replace")
    return r.returncode, out, r.stderr.decode("utf-8", "replace")


def _sgit(directory, *args, input=None):
    """(rc, stdout) of one SAFE git call: no fsmonitor, no pathspec magic, never a fetch/pull/write."""
    rc, out, _err = _run([*_GIT_BASE, "-C", directory, *args], input=input)
    return rc, out


def _first_line(text):
    return (str(text).strip().splitlines() or ["no output"])[0][:200]


def _confined_rel(path):
    """True for a relative path with no `..` component, no leading '-' and no control character."""
    if not isinstance(path, str) or not path or len(path) > 1024 or path.startswith(("/", "-")):
        return False
    if any(ord(c) < 32 or ord(c) == 127 for c in path):
        return False
    return ".." not in path.replace("\\", "/").split("/") and not os.path.isabs(path)


def _confined_real(root, rel):
    """A confined path: relative, no `..`, and its real path has the root's real path as commonpath."""
    if not _confined_rel(rel):
        return False
    real_root = os.path.realpath(root)
    try:
        return os.path.commonpath([real_root, os.path.realpath(os.path.join(real_root, rel))]) == real_root
    except ValueError:
        return False


def docs_repo_root(project_dir, name, root):
    """(rdir, branch, problem) for one `release.docs_repos` entry's root: confined, a git repo, with a known
    default branch. `problem` is a text (and rdir and branch are None) when a check fails."""
    if not _confined_real(project_dir, root):
        return None, None, f"{name}: root is not a confined path under the project dir"
    rdir = os.path.join(os.path.realpath(project_dir), root)
    rc, top = _sgit(rdir, "rev-parse", "--show-toplevel")
    if rc != 0 or os.path.realpath(top.strip()) != os.path.realpath(rdir):
        return None, None, f"{name}: root is not a git repo"
    rc, head = _sgit(rdir, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    head = head.strip()
    branch = head[len("refs/remotes/origin/"):] if head.startswith("refs/remotes/origin/") else ""
    if rc != 0 or not _BRANCH_RE.fullmatch(branch) or ".." in branch:
        return None, None, f"{name}: the default branch is unknown (refs/remotes/origin/HEAD)"
    return rdir, branch, None


def _tree_entry(directory, ref, path):
    """(mode, type) of `path` at `ref`, or None when absent. A bad ref is an observation failure."""
    rc, out = _sgit(directory, "ls-tree", "-z", ref, "--", path.rstrip("/"))
    if rc != 0:
        raise ObserveError(f"git ls-tree {_clean(ref, 60)}", "exited non-zero")
    head = out.split("\0", 1)[0]
    if not head:
        return None
    meta = head.split("\t", 1)[0].split()
    return (meta[0], meta[1]) if len(meta) >= 2 else None


def _blob(directory, ref, path):
    """('ok', text) | ('missing', '') | ('notfile', '') for a regular file read from a commit."""
    entry = _tree_entry(directory, ref, path)
    if entry is None:
        return "missing", ""
    if entry[0] not in _REGULAR_MODES:
        return "notfile", ""
    # `./` makes the path relative to `-C <directory>`, so a project dir below the repository root works
    rc, out = _sgit(directory, "show", "--no-ext-diff", "--no-textconv", f"{ref}:./{path}")
    if rc != 0:
        raise ObserveError(f"git show {_clean(ref, 60)}:{_clean(path, 80)}", "exited non-zero")
    return "ok", out


def _json_blob(directory, ref, path):
    kind, text = _blob(directory, ref, path)
    if kind != "ok":
        return None
    try:
        doc = json.loads(text)
    except ValueError:
        return None
    return doc if isinstance(doc, dict) else None


def _list_tags(tree):
    rc, out = _sgit(tree, "tag", "--list")
    if rc != 0:
        raise ObserveError("git tag --list", "exited non-zero")
    return [t for t in out.split() if _TAG_RE.fullmatch(t)]


def _previous_tag(tree, version):
    """The highest local vA.B.C tag lower than vVERSION (semantic order), or None on a first release."""
    me = _semver_tuple(version)
    best = None
    # A CHANGELOG that records an older release whose tag is missing locally means the tags were not
    # fetched. Falling back to first-release mode would pass every docs check, so refuse instead.
    kind, text = _blob(tree, "HEAD", "CHANGELOG.md")
    if kind == "ok" and me is not None:
        older = [t for t in (_semver_tuple(m) for m in re.findall(r"(?m)^## v(\d+\.\d+\.\d+)(?=[ \t\u2014]|$)", text))
                 if t is not None and t < me]
        have = set(_list_tags(tree))
        if older and "v" + ".".join(map(str, max(older))) not in have:
            raise ObserveError("previous tag v" + ".".join(map(str, max(older))), "not found locally; fetch tags")
    for t in _list_tags(tree):
        tv = _semver_tuple(t[1:])
        if tv is not None and me is not None and tv < me and (best is None or tv > best[0]):
            best = (tv, t)
    return best[1] if best else None


def _commit_of(tree, rev):
    rc, out = _sgit(tree, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
    if rc == 0:
        return out.strip()
    if rc == 1:
        return None
    raise ObserveError(f"git rev-parse {_clean(rev, 60)}", "exited non-zero")


def _commit_date(tree, sha):
    rc, out = _sgit(tree, "log", "-1", "--no-ext-diff", "--no-textconv", "--format=%cI", sha)
    if rc != 0 or not out.strip():
        raise ObserveError("the previous tag date", "git log exited non-zero")
    return out.strip()


# --- the CHANGELOG section and its entries ------------------------------------------------------ #
def changelog_section_at(tree, ref, version):
    """The `## vX.Y.Z` block of CHANGELOG.md at `ref` ('' when absent), through the notes helper."""
    kind, text = _blob(tree, ref, "CHANGELOG.md")
    if kind != "ok":
        return ""
    return _rn.changelog_section_text(text, version)


def parse_entries(section):
    """[(first_line, [lines])] -- one per `- ` line in column 1, with its continuation lines up to the next
    blank line, the next `- ` column-1 line or the next heading."""
    entries, cur = [], None
    for ln in (section or "").split("\n")[1:]:
        if ln.startswith("- "):
            if cur:
                entries.append(cur)
            cur = (ln, [ln])
        elif cur is not None and ln.strip() and not ln.startswith("#"):
            cur[1].append(ln)
        else:
            if cur:
                entries.append(cur)
                cur = None
    if cur:
        entries.append(cur)
    return entries


def parse_docs_line(entry_lines):
    """('none', reason) | ('none-repo', name, reason) | ('cites', [cite...]) | ('invalid', why) |
    ('missing',) for the last line of a change entry."""
    last = entry_lines[-1].lstrip()
    if not last.startswith("Docs: "):
        return ("missing",)
    body = last[len("Docs: "):].strip()
    m = re.fullmatch(r"^none\s+\u2014\s+(\S.*)$", body)
    if m:
        return ("none", m.group(1).strip())
    m = re.fullmatch(r"^([a-z0-9][a-z0-9-]{0,63}):\s+none\s+\u2014\s+(\S.*)$", body)
    if m:
        return ("none-repo", m.group(1), m.group(2).strip())
    cites = [c.strip() for c in body.split(",")]
    if not body or any(not c or " " in c for c in cites):
        return ("invalid", "a cite is empty or holds a space")
    return ("cites", cites)


def split_cite(cite):
    """(name, path) for `<name>:<path>`, (None, path) for a repo path."""
    m = re.fullmatch(r"^([a-z0-9][a-z0-9-]{0,63}):(\S.*)$", cite)
    return (m.group(1), m.group(2)) if m else (None, cite)


# --- the project config ------------------------------------------------------------------------- #
def project_release_config(project_dir):
    """The `release` block of `.claude/foundry-project.json` read with `git show HEAD:<path>` in the
    project dir. {} when the file or the key is absent. A symbolic link or non-JSON is an empty config."""
    kind, text = _blob(project_dir, "HEAD", _PROJECT_CONFIG)
    if kind != "ok":
        return {}
    try:
        doc = json.loads(text)
    except ValueError:
        return {}
    rel = doc.get("release") if isinstance(doc, dict) else None
    return rel if isinstance(rel, dict) else {}


def _configured_names(cfg):
    names = set()
    for r in cfg.get("docs_repos") or []:
        if isinstance(r, dict) and isinstance(r.get("name"), str):
            names.add(r["name"])
    return names


# --- docs-impact, readme-surface, retired-names (one function each, called with a ref) ---------- #
def check_docs_impact(tree, ref, version, project_dir):
    """(ok, detail) for the `docs-impact` item at `ref` (a commit, or HEAD while no tag exists)."""
    section = changelog_section_at(tree, ref, version)
    if not section:
        return False, f"no CHANGELOG section for v{version} at {_clean(ref, 12)}"
    entries = parse_entries(section)
    names = _configured_names(project_release_config(project_dir))
    prev = _previous_tag(tree, version)
    changed = None
    if prev is not None:
        rc, out = _sgit(tree, "diff", "--name-only", "-z", prev, ref, "--")
        if rc != 0:
            raise ObserveError("git diff", "exited non-zero")
        changed = [p for p in out.split("\0") if p]
    problems, nones = [], []
    for first, lines in entries:
        label = _clean(first, 80)
        doc = parse_docs_line(lines)
        if doc[0] == "missing":
            problems.append(f"entry without a docs line: {label}")
        elif doc[0] == "invalid":
            problems.append(f"invalid docs line ({doc[1]}): {label}")
        elif doc[0] == "none":
            nones.append(f"none \u2014 {_clean(doc[1], 120)}")
        elif doc[0] == "none-repo":
            if doc[1] not in names:
                problems.append(f"`Docs: {doc[1]}: none` but release.docs_repos does not configure {doc[1]}: {label}")
            else:
                nones.append(f"{doc[1]}: none \u2014 {_clean(doc[2], 120)}")
        else:
            for cite in doc[1]:
                name, path = split_cite(cite)
                if name is not None:
                    if name not in names:
                        problems.append(f"cite {_clean(cite, 80)} names {name}, which release.docs_repos does not configure: {label}")
                    continue
                if not _confined_rel(path):
                    problems.append(f"cite {_clean(path, 80)} is not a confined path: {label}")
                    continue
                if _tree_entry(tree, ref, path) is None:
                    problems.append(f"cited doc {_clean(path, 80)} does not exist at {_clean(ref, 12)}: {label}")
                    continue
                if changed is not None:
                    bare = path.rstrip("/")
                    if not any(c == bare or c.startswith(bare + "/") for c in changed):
                        problems.append(f"cited doc {_clean(path, 80)} did not change since {prev}: {label}")
    if problems:
        suffix = f"; docs lines saying none: {'; '.join(nones)}" if nones else ""
        return False, "; ".join(problems) + suffix
    detail = f"{len(entries)} change entries, each with a docs line"
    if nones:
        detail += f"; docs lines saying none: {'; '.join(nones)}"
    return True, detail


def surface_set(tree, ref):
    """The surface set of a commit: skill dirs holding SKILL.md, agent names, plugin names, package names."""
    rc, out = _sgit(tree, "ls-tree", "-r", "--name-only", "-z", ref)
    if rc != 0:
        raise ObserveError("git ls-tree -r", "exited non-zero")
    names = set()
    for p in out.split("\0"):
        m = (re.fullmatch(r"^skills/([^/]+)/SKILL\.md$", p) or re.fullmatch(r"^plugins/[^/]+/skills/([^/]+)/SKILL\.md$", p)
             or re.fullmatch(r"^agents/([^/]+)\.md$", p) or re.fullmatch(r"^plugins/[^/]+/agents/([^/]+)\.md$", p))
        if m:
            names.add(m.group(1))
    mp = _json_blob(tree, ref, ".claude-plugin/marketplace.json") or {}
    for pl in mp.get("plugins") or []:
        if isinstance(pl, dict) and isinstance(pl.get("name"), str):
            names.add(pl["name"])
    for pkg in ("cli/package.json", "cli-update/package.json"):
        doc = _json_blob(tree, ref, pkg) or {}
        if isinstance(doc.get("name"), str):
            names.add(doc["name"])
    return names


def _readme_cited(tree, ref, version):
    for _first, lines in parse_entries(changelog_section_at(tree, ref, version)):
        doc = parse_docs_line(lines)
        if doc[0] == "cites" and "README.md" in doc[1]:
            return True
    return False


def check_readme_surface(tree, ref, version):
    """(ok, detail) for `readme-surface`: FAIL when the surface set differs from the set at the previous
    tag and no docs line cites README.md."""
    prev = _previous_tag(tree, version)
    now = surface_set(tree, ref)
    before = surface_set(tree, prev) if prev else set()
    added, removed = sorted(now - before), sorted(before - now)
    if not added and not removed:
        return True, "the surface set (skills, agents, plugins, packages) is unchanged"
    shown = f"added: {_clean(', '.join(added) or 'none', 200)}; removed: {_clean(', '.join(removed) or 'none', 200)}"
    if _readme_cited(tree, ref, version):
        return True, f"{shown}; README.md is cited"
    return False, f"{shown}; no docs line cites README.md"


_RETIRED_EXEMPT = (re.compile(r"^docs/how-to/upgrade-from-[^/]*\.md$"), re.compile(r"^docs/TERMINOLOGY\.md$"))


def retired_scan_files(tree, ref):
    """[(path, text)] of the retired-scan set at `ref`: README.md, docs/**/*.md, skills/**/*.md, minus the
    migration guides and the glossary. Regular files only (a symbolic link is skipped)."""
    rc, out = _sgit(tree, "ls-tree", "-r", "-z", ref, "--", "README.md", "docs", "skills")
    if rc != 0:
        raise ObserveError("git ls-tree -r", "exited non-zero")
    paths = []
    for rec in out.split("\0"):
        if "\t" not in rec:
            continue
        meta, path = rec.split("\t", 1)
        mode = meta.split()[0]
        if mode not in _REGULAR_MODES or not path.endswith(".md"):
            continue
        if not (path == "README.md" or path.startswith(("docs/", "skills/"))):
            continue
        if any(rx.fullmatch(path) for rx in _RETIRED_EXEMPT):
            continue
        paths.append(path)
    if not paths:
        return []
    rc, out, _err = _run([*_GIT_BASE, "-C", tree, "cat-file", "--batch"],
                         input="".join(f"{ref}:{p}\n" for p in paths).encode("utf-8"), binary=True)
    return _parse_batch(out, paths) if rc == 0 else _raise_observe("git cat-file --batch", "exited non-zero")


def _raise_observe(what, detail="failed"):
    raise ObserveError(what, detail)


def _parse_batch(raw, paths):
    data = raw
    out, pos = [], 0
    for p in paths:
        nl = data.find(b"\n", pos)
        if nl < 0:
            break
        header = data[pos:nl].decode("utf-8", "replace").split()
        pos = nl + 1
        if len(header) == 3 and header[1] == "blob":
            size = int(header[2])
            out.append((p, data[pos:pos + size].decode("utf-8", "replace")))
            pos += size + 1
    if len(out) != len(paths):
        raise ObserveError("git cat-file --batch", f"returned {len(out)} results for {len(paths)} requested paths")
    return out


def check_retired_names(tree, ref):
    """(ok, detail) for `retired-names`: the doctor's own retired patterns over the retired-scan set."""
    doc = _json_blob(tree, ref, "cli/retired-artifacts.json")
    if doc is None:
        return False, f"cannot read cli/retired-artifacts.json at {_clean(ref, 12)}"
    doctor = _load_doctor()
    try:
        pats = [(f"/{ns}:{name}", doctor._retired_verb_pattern(ns, name))
                for ns, name, _use in doctor._retired_verb_triples(doc)]
        pats += [(f"foundry:{v['name']}", doctor._retired_agent_pattern(v["name"]))
                 for v in doctor._read_retired_agents(doc)]
    except ValueError as e:
        return False, f"the retired catalogue is malformed: {_clean(e, 100)}"
    hits = []
    for path, text in retired_scan_files(tree, ref):
        for label, rx in pats:
            if rx.search(text):
                hits.append(f"{_clean(path, 120)} names {_clean(label, 80)}")
    if hits:
        return False, "; ".join(hits)
    return True, "no file of the retired-scan set names a removed verb or agent"


# --- the companion-repo and workspace items ----------------------------------------------------- #
def _release_cites(tree, ref, version):
    """{name: [paths]} and {name: True when `Docs: <name>: none`} read from the section at `ref`."""
    cites, nones = {}, set()
    for _first, lines in parse_entries(changelog_section_at(tree, ref, version)):
        doc = parse_docs_line(lines)
        if doc[0] == "cites":
            for c in doc[1]:
                name, path = split_cite(c)
                if name is not None:
                    cites.setdefault(name, []).append(path)
        elif doc[0] == "none-repo":
            nones.add(doc[1])
    return cites, nones


def check_docs_repos(tree, ref, version, project_dir):
    """(status, detail) for `docs-repos` (AC-RCM-11)."""
    repos = project_release_config(project_dir).get("docs_repos")
    if not repos:
        return SKIPPED, "not configured"
    prev = _previous_tag(tree, version)
    since = _commit_date(tree, prev) if prev else None
    cites, nones = _release_cites(tree, ref, version)
    problems = []
    for r in repos:
        name = r.get("name") if isinstance(r, dict) else None
        root = r.get("root") if isinstance(r, dict) else None
        if not (isinstance(name, str) and _NAME_RE.fullmatch(name)):
            problems.append("a docs_repos entry has no valid name")
            continue
        rdir, branch, problem = docs_repo_root(project_dir, name, root)
        if problem:
            problems.append(problem)
            continue
        bref = f"refs/heads/{branch}"
        paths = cites.get(name, [])
        if not paths and name not in nones:
            problems.append(f"{name}: no docs line cites {name}:<path> or says `Docs: {name}: none \u2014 <reason>`")
            continue
        for path in paths:
            if not _confined_rel(path):
                problems.append(f"{name}:{_clean(path, 80)} is not a confined path")
                continue
            entry = _tree_entry(rdir, bref, path)
            if entry is None or entry[0] not in _REGULAR_MODES + ("040000",):
                problems.append(f"{name}:{_clean(path, 80)} does not exist on {_clean(branch, 40)}")
                continue
            logargs = ["log", "-n", "1", "--format=%H"] + ([f"--since={since}"] if since else []) + [bref, "--", path]
            rc, out = _sgit(rdir, *logargs)
            if rc != 0:
                raise ObserveError("git log in a companion repo", "exited non-zero")
            if not out.strip():
                problems.append(f"{name}:{_clean(path, 80)} has no commit since {prev}")
    if problems:
        return FAIL, "; ".join(problems)
    return PASS, f"{len(repos)} companion repo(s) answered and their cited docs changed"


def check_docs_sweep(tree, ref, version, project_dir):
    """(ok, detail) for `docs-sweep` (charter release-docs-sweep). `ok` is a boolean: `_tag_docs_checks` and
    `compute_phase` test it as one, so this never returns the string FAIL."""
    import types
    import foundry_docs_sweep as ds
    ds.bind(types.SimpleNamespace(**globals()))   # one ObserveError class for the caller and the sweep
    ok, detail = ds.check(tree, ref, version, project_dir)
    return bool(ok), detail


def check_workspace_mentions(tree, version, project_dir):
    """(status, detail) for `workspace-mentions` (AC-RCM-12)."""
    entries = project_release_config(project_dir).get("workspace_mentions")
    if not entries:
        return SKIPPED, "not configured"
    prev = _previous_tag(tree, version)
    baseline = None
    if prev:
        rc, out = _sgit(project_dir, "rev-list", "-1", f"--before={_commit_date(tree, prev)}", "HEAD")
        if rc != 0:
            raise ObserveError("git rev-list in the project dir", "exited non-zero")
        baseline = out.strip() or None
    problems = []
    for e in entries:
        path = e.get("path") if isinstance(e, dict) else None
        pattern = e.get("pattern") if isinstance(e, dict) else None
        if not isinstance(pattern, str) or not pattern:
            problems.append("an entry has no pattern")
            continue
        if not _confined_real(project_dir, path):
            problems.append(f"{_clean(path, 80)}: not a confined path")
            continue
        needle = pattern.replace("{version}", version)
        kind, text = _blob(project_dir, "HEAD", path)
        if kind == "notfile":
            problems.append(f"{_clean(path, 80)}: not a regular file in the commit (a symbolic link is refused)")
        elif kind == "missing":
            problems.append(f"{_clean(path, 80)}: missing at HEAD")
        elif needle not in text:
            problems.append(f"{_clean(path, 80)}: does not mention {_clean(needle, 80)} at HEAD")
        elif baseline is not None:
            bkind, btext = _blob(project_dir, baseline, path)
            if bkind == "ok" and needle in btext:
                problems.append(f"{_clean(path, 80)}: already mentioned {_clean(needle, 80)} before the previous tag date")
    if problems:
        return FAIL, "; ".join(problems)
    return PASS, f"{len(entries)} mention(s) are new at HEAD"


# --- the release state: tag, remote, npm, GitHub ------------------------------------------------ #
class RelState:
    """The inputs of one --next / --verify-complete run, with memoised observations."""

    def __init__(self, tree, version, project_dir, branch="main", repo=None):
        self.tree, self.version, self.project_dir = tree, version, project_dir
        self.tag, self.branch, self._repo = f"v{version}", branch, repo
        self._memo = {}

    def memo(self, key, fn):
        if key not in self._memo:
            self._memo[key] = fn()
        return self._memo[key]

    @property
    def repo(self):
        if self._repo:
            return self._repo
        rc, url = _sgit(self.tree, "config", "--get", "remote.origin.url")
        m = re.search(r"github\.com[:/]+([^/\s]+/[^/\s]+?)(?:\.git)?/?$", url.strip()) if rc == 0 else None
        if not m or not _REPO_RE.fullmatch(m.group(1)):
            raise ObserveError("the GitHub repository", "no owner/repo in the origin URL (pass --repo)")
        self._repo = m.group(1)
        return self._repo

    def local_tag_commit(self):
        return self.memo("local", lambda: _commit_of(self.tree, f"refs/tags/{self.tag}"))

    def remote_tag_commit(self):
        def read():
            rc, out = _sgit(self.tree, "ls-remote", "origin", f"refs/tags/{self.tag}", f"refs/tags/{self.tag}^{{}}")
            if rc != 0:
                raise ObserveError("git ls-remote origin", "exited non-zero")
            plain = peeled = None
            for line in out.splitlines():
                obj, _, ref = line.partition("\t")
                if ref == f"refs/tags/{self.tag}^{{}}":
                    peeled = obj
                elif ref == f"refs/tags/{self.tag}":
                    plain = obj
            return peeled or plain
        return self.memo("remote_tag", read)

    def remote_tags(self):
        def read():
            rc, out = _sgit(self.tree, "ls-remote", "--tags", "origin")
            if rc != 0:
                raise ObserveError("git ls-remote --tags origin", "exited non-zero")
            return sorted({ln.partition("\t")[2][len("refs/tags/"):].replace("^{}", "")
                           for ln in out.splitlines() if ln.partition("\t")[2].startswith("refs/tags/")})
        return self.memo("remote_tags", read)

    def release_commit(self):
        """The head of the release line on origin while the tag is not there; the tag's commit once it is."""
        def read():
            tagged = self.remote_tag_commit()
            if tagged:
                return tagged
            rc, out = _sgit(self.tree, "ls-remote", "origin", f"refs/heads/{self.branch}")
            sha = out.split("\t", 1)[0].strip() if rc == 0 else ""
            if rc != 0:
                raise ObserveError("git ls-remote origin", "exited non-zero")
            if not re.fullmatch(r"[0-9a-f]{40}", sha):
                raise ObserveError(f"branch {_clean(self.branch, 60)}", "is not on origin")
            return sha
        return self.memo("release_commit", read)

    def gh_json(self, args):
        rc, out, err = _run(["gh", *args])
        if rc != 0:
            return None, err
        try:
            return json.loads(out), ""
        except ValueError:
            raise ObserveError("gh", "returned something that is not JSON")

    def remote_file(self, sha, path):
        """A file of the release commit through `gh api repos/<repo>/contents/<path>?ref=<sha>`; None if absent."""
        # the paths are fixed repo-relative names; percent-encode anything outside the unreserved set
        quoted = re.sub(r"[^A-Za-z0-9._~/-]", lambda m: "".join(f"%{b:02X}" for b in m.group(0).encode()), path)
        rc, out, err = _run(["gh", "api", "-H", "Accept: application/vnd.github.raw+json",
                             f"repos/{self.repo}/contents/{quoted}?ref={sha}"])
        if rc != 0:
            if "HTTP 404" in err:
                return None
            raise ObserveError(f"gh api contents {_clean(path, 60)}", _clean(_first_line(err), 120))
        return out

    def first_parent(self, sha):
        doc, err = self.gh_json(["api", f"repos/{self.repo}/commits/{sha}"])
        if doc is None:
            raise ObserveError("gh api commits", _clean(_first_line(err), 120))
        parents = doc.get("parents") if isinstance(doc, dict) else None
        if isinstance(parents, list) and not parents:
            return None                  # a root commit has no parent; the pin cannot be its parent
        if not parents or not isinstance(parents[0], dict) or not re.fullmatch(r"[0-9a-f]{40}", str(parents[0].get("sha"))):
            raise ObserveError("the release commit", "has no readable first parent")
        return parents[0]["sha"]


def _plugin_version_remote(rs, sha):
    text = rs.remote_file(sha, ".claude-plugin/plugin.json")
    try:
        return json.loads(text).get("version") if text else None
    except (ValueError, AttributeError):
        return None


def item_tag(rs):
    local = rs.local_tag_commit()
    if local is None:
        return FAIL, f"tag {rs.tag} does not exist locally"
    remote = rs.remote_tag_commit()
    if remote is None:
        return FAIL, f"tag {rs.tag} is not on origin"
    if remote != local:
        return FAIL, f"tag {rs.tag} names {remote[:12]} on origin but {local[:12]} locally"
    ok, detail = tag_pin_coherence(rs.tree, rs.version)
    if not ok:
        return FAIL, _clean(detail, 300)
    return PASS, f"{rs.tag} is on origin at {remote[:12]} and its install pin is coherent"


def item_npm(rs):
    local = rs.local_tag_commit()
    pkgs = []
    for path in ("cli/package.json", "cli-update/package.json"):
        doc = _json_blob(rs.tree, local, path)
        if not doc or not isinstance(doc.get("name"), str) or not isinstance(doc.get("version"), str):
            return FAIL, f"{path} at {rs.tag} has no name and version"
        pkgs.append((doc["name"], doc["version"]))
    missing = []
    for name, ver in pkgs:
        if not re.fullmatch(r"@?[a-z0-9._/-]+", name) or not re.fullmatch(r"[A-Za-z0-9._+-]+", ver):
            return FAIL, "a package name or version is malformed"
        rc, out, err = _run(["npm", "view", f"{name}@{ver}", "version"])
        if rc != 0:
            if "E404" in err:
                missing.append(f"{name}@{ver}")
                continue
            raise ObserveError("npm view", _clean(_first_line(err), 120))
        if out.strip() != ver:
            missing.append(f"{name}@{ver}")
    if missing:
        return FAIL, f"not on the npm registry: {', '.join(missing)}"
    return PASS, f"{', '.join(f'{n}@{v}' for n, v in pkgs)} are on the registry"


def item_github_release(rs):
    local = rs.local_tag_commit()
    kind, text = _blob(rs.tree, local, "CHANGELOG.md")
    try:
        notes = _rn.release_notes(text if kind == "ok" else "", rs.version)
    except _rn.NotesError as e:
        return FAIL, str(e)
    title = f"agentic-foundry {rs.tag}"
    try:
        release = _rn.fetch_release(rs.tag, rs.repo)
    except _rn.ObserveError as e:
        raise ObserveError("gh release view", _clean(e, 160))
    if release is None:
        return FAIL, f"no GitHub Release for {rs.tag}"
    if release.get("isDraft") or release.get("isPrerelease"):
        return FAIL, "the release is a draft or a prerelease"
    if release.get("name") != title:
        return FAIL, f"the release title is {_clean(release.get('name'), 80)!r}, expected {title!r}"
    if not _rn.bodies_equal(release.get("body"), notes):
        return FAIL, "the release body differs from the CHANGELOG section"
    doc, err = rs.gh_json(["api", f"repos/{rs.repo}/releases/latest"])
    if doc is None and "HTTP 404" not in err:
        raise ObserveError("gh api releases/latest", _clean(_first_line(err), 120))
    latest = doc.get("tag_name") if isinstance(doc, dict) else None
    tags = rs.remote_tags()
    highest = _rn.is_highest(rs.version, tags)
    if highest and latest != rs.tag:
        return FAIL, f"{rs.tag} is the highest tag but the Latest release is {_clean(latest, 40)!r}"
    if not highest and latest == rs.tag:
        return FAIL, f"{rs.tag} is not the highest tag but it is the Latest release"
    return PASS, f"release {rs.tag} exists with the right title and body; Latest is {_clean(latest, 40)}"


def _tag_docs_checks(rs, ref):
    return {"docs-impact": check_docs_impact(rs.tree, ref, rs.version, rs.project_dir),
            "readme-surface": check_readme_surface(rs.tree, ref, rs.version),
            "retired-names": check_retired_names(rs.tree, ref),
            "docs-sweep": check_docs_sweep(rs.tree, ref, rs.version, rs.project_dir)}


def retro_path(version):
    return f".foundry/retro/{version}/analysis.json"


def _retro_command(rs):
    return (f"CLAUDE_PROJECT_DIR={shlex.quote(rs.project_dir)} "
            f"python3 {shlex.quote(os.path.join(HERE, 'foundry-retro.py'))} release {rs.version}")


def item_retro(rs, allow=()):
    """Charter retro-release-invocation, AC-RRI-1/2: PASS when the retro's analysis file is present and
    well formed; SKIPPED only for a missing file under `--allow-skipped retro`; FAIL otherwise. The file is
    gitignored, so this reads the working tree of the project, not the tag."""
    import foundry_retro as fr
    path = retro_path(rs.version)
    status = fr.analysis_status(rs.project_dir, rs.version)
    if status == "present":
        return PASS, path
    if status == "missing":
        if "retro" in allow:
            return SKIPPED, f"{path} is missing; allowed by --allow-skipped"
        return FAIL, f"{path} is missing; run: {_retro_command(rs)}, then accept the analysis with foundry-retro.py analysis {rs.version} --file <path>"
    return FAIL, f"{path} is malformed, a symlink or not a regular file"


def _status(pair):
    ok, detail = pair
    return (PASS if ok else FAIL), detail


# --- --verify-complete -------------------------------------------------------------------------- #
def verify_complete(rs, allow=()):
    """(lines, exit_code). One line per checklist item, then the verdict."""
    rows = {}

    def guarded(item, fn):
        try:
            rows[item] = fn()
        except ObserveError as e:
            rows[item] = (FAIL, f"could not observe: {_clean(e, 200)}")

    guarded("tag", lambda: item_tag(rs))
    exists = None
    try:
        exists = rs.local_tag_commit()
    except ObserveError:
        pass
    if exists:
        tagref = exists
        guarded("npm", lambda: item_npm(rs))
        guarded("github-release", lambda: item_github_release(rs))
        fns = {"docs-impact": lambda: check_docs_impact(rs.tree, tagref, rs.version, rs.project_dir),
               "readme-surface": lambda: check_readme_surface(rs.tree, tagref, rs.version),
               "retired-names": lambda: check_retired_names(rs.tree, tagref),
               "docs-sweep": lambda: check_docs_sweep(rs.tree, tagref, rs.version, rs.project_dir)}
        for item, fn in fns.items():
            guarded(item, lambda fn=fn: _status(fn()))
    else:
        for item in TAG_BOUND:
            rows[item] = (SKIPPED, "no tag yet")
    cfg_ref = exists or "HEAD"
    guarded("docs-repos", lambda: check_docs_repos(rs.tree, cfg_ref, rs.version, rs.project_dir))
    guarded("workspace-mentions", lambda: check_workspace_mentions(rs.tree, rs.version, rs.project_dir))
    guarded("retro", lambda: item_retro(rs, allow))
    for item in OPTIONAL:
        rows[item] = (SKIPPED, "optional step; not checked")
    lines = [f"{rows[i][0]} {i}: {_clean(rows[i][1], 500)}" for i in ITEMS]
    fails = sum(1 for i in ITEMS if rows[i][0] == FAIL)
    skipped_cfg = [i for i in CONFIGURABLE if rows[i][0] == SKIPPED]
    blocked = [i for i in skipped_cfg if i not in allow]
    allowed = [i for i in skipped_cfg if i in allow]
    if fails or blocked:
        lines.append(f"RELEASE-INCOMPLETE {rs.tag} ({fails} FAIL; not allowed SKIPPED: {', '.join(blocked) or 'none'})")
        return lines, 1
    lines.append(f"RELEASE-COMPLETE {rs.tag}" + (f" (allowed SKIPPED: {', '.join(allowed)})" if allowed else ""))
    return lines, 0


# --- --next ------------------------------------------------------------------------------------- #
class Refused(Exception):
    pass


PHASES = ("PREP", "AWAIT-RELEASE-PR", "AWAIT-REPIN-PR", "AWAIT-TAG", "POST-TAG-DOCS-FAIL", "AWAIT-PUSH",
          "AWAIT-PUBLISH", "AWAIT-GITHUB-RELEASE", "AWAIT-COMPANION-DOCS", "AWAIT-RETRO", "COMPLETE")


def _open_pr_note(rs):
    doc, err = rs.gh_json(["pr", "list", "--repo", rs.repo, "--state", "open", "--base", rs.branch,
                            "--search", f"v{rs.version} in:title", "--json", "number,url"])
    if doc is None:
        raise ObserveError("gh pr list", _clean(_first_line(err), 120))
    if isinstance(doc, list) and doc and isinstance(doc[0], dict):
        return f" Open PR: {_clean(doc[0].get('url'), 120)}."
    return ""


def _run_url_note(rs):
    doc, err = rs.gh_json(["run", "list", "--repo", rs.repo, "--workflow", "npm-publish.yml",
                            "--branch", rs.tag, "--limit", "1", "--json", "url,status"])
    if doc is None:
        raise ObserveError("gh run list", _clean(_first_line(err), 120))
    if isinstance(doc, list) and doc and isinstance(doc[0], dict):
        return f" Run: {_clean(doc[0].get('url'), 120)} ({_clean(doc[0].get('status'), 20)})."
    return " No npm-publish run found yet."


def compute_phase(rs, allow=()):
    """(phase, step, executor, command) from observations only."""
    tree, v, tag = rs.tree, rs.version, rs.tag
    q = shlex.quote
    base = f"python3 scripts/foundry-cut-release.py --tree {q(tree)} --version {v}"
    me = f"{base} --project-dir {q(rs.project_dir)}"
    local = rs.local_tag_commit()
    if local is None:
        problems = []
        pj = _json_blob(tree, "HEAD", ".claude-plugin/plugin.json") or {}
        if pj.get("version") != v:
            problems.append(f"plugin.json at HEAD says {_clean(pj.get('version'), 20)!r}, not {v!r}")
        if not changelog_section_at(tree, "HEAD", v):
            problems.append(f"CHANGELOG.md has no `## {tag}` section")
        else:
            for item, (ok, detail) in _tag_docs_checks(rs, "HEAD").items():
                if not ok:
                    problems.append(f"{item} FAIL: {detail}")
        if problems:
            return ("PREP", "Step 1: stage the version bump per the skill's table, write the section with docs "
                    "lines, fix: " + " | ".join(problems), "agent", f"# edit, commit, then re-run: {me} --next")
    else:
        ok, detail = tag_pin_coherence(tree, v)
        if not ok:
            raise Refused(f"tag {tag} is not coherent: {_clean(detail, 300)}; delete the local tag and re-cut it, never move it")
    rel = rs.release_commit()
    if local is not None and local != rel:
        raise Refused(f"tag {tag} is not coherent: it names {local[:12]}, the release commit is {rel[:12]}; "
                      f"delete the local tag and re-cut it, never move it")
    parent = rs.first_parent(rel)       # first: a wrong repo or a missing commit is REFUSED, not "absent"
    if _plugin_version_remote(rs, rel) != v:
        return ("AWAIT-RELEASE-PR", "Steps 2-3: run the cut gate to READY, then open release PR R into "
                f"{rs.branch}; the operator merges it.{_open_pr_note(rs)}", "agent opens, operator merges", me)
    repin_needed = True
    market = rs.remote_file(rel, ".claude-plugin/marketplace.json")
    try:
        sha = select_plugin_entry(json.loads(market)).get("source", {}).get("sha")
    except Exception:  # noqa: BLE001 -- unreadable marketplace: the pin is not right
        sha = None
    if sha == parent and _plugin_version_remote(rs, parent) == v:
        repin_needed = False
    if repin_needed:
        return ("AWAIT-REPIN-PR", f"Step 4: open re-pin PR R2 that sets source.sha to the head of {rs.branch}; "
                f"the operator merges it.{_open_pr_note(rs)}", "agent opens, operator merges",
                f"# set .claude-plugin/marketplace.json source.sha to the {rs.branch} head, open a PR")
    if local is None:
        return ("AWAIT-TAG", "Steps 5-6: tag the release commit, then verify the tag", "agent",
                f"git -C {q(tree)} tag -a {tag} -m 'agentic-foundry {tag}' {rel} && {base} --verify-tag")
    ref = local
    docs = _tag_docs_checks(rs, ref)
    failing = [f"{k}: {d}" for k, (ok, d) in docs.items() if not ok]
    if failing:
        return ("POST-TAG-DOCS-FAIL", "Fix the docs: if the tag is not on origin, delete the local tag, fix the docs "
                "through a PR and re-tag; if it is on origin, propose a patch release that carries the fix. "
                "Failing: " + " | ".join(failing), "operator decides the patch release",
                f"git -C {q(tree)} tag -d {tag}   # only while the tag is not on origin")
    if rs.remote_tag_commit() is None:
        return ("AWAIT-PUSH", "Steps 7-8: push the tag (never force), then verify the published tag", "agent",
                f"git -C {q(tree)} push origin {tag} && {base} --verify-published")
    if item_npm(rs)[0] != PASS:
        return ("AWAIT-PUBLISH", "Approve the npm-publish run." + _run_url_note(rs), "operator",
                f"gh run list --repo {rs.repo} --workflow npm-publish.yml --branch {tag}")
    if item_github_release(rs)[0] != PASS:
        return ("AWAIT-GITHUB-RELEASE", "Step 9: read the github-release job log; when the job did not run, ask, "
                "then run the notes helper's github-release command", "agent",
                f"python3 scripts/foundry_release_notes.py github-release --version {v} --tree {q(tree)} --repo {rs.repo}")
    ws = [check_docs_repos(rs.tree, ref, v, rs.project_dir), check_workspace_mentions(tree, v, rs.project_dir)]
    if any(s == FAIL for s, _d in ws):
        return ("AWAIT-COMPANION-DOCS", "Steps 10-11: fix the named files in their repos through PRs: "
                + " | ".join(d for s, d in ws if s == FAIL), "agent", f"{me} --verify-complete")
    if item_retro(rs, allow)[0] not in (PASS, SKIPPED):
        return ("AWAIT-RETRO", "Run the release retro (skills/retro/SKILL.md, \"Release retro\", or /foundry:retro), "
                "then write the analysis file and accept it with `foundry-retro.py analysis "
                f"{v} --file <path>`; it never blocks the push", "agent", _retro_command(rs))
    allow_flag = f" --allow-skipped {','.join(allow)}" if allow else ""
    return ("COMPLETE", "Step 12: run --verify-complete and report its output", "agent",
            f"{me} --verify-complete{allow_flag}")


def next_step(rs, allow=()):
    """(lines, exit_code)."""
    try:
        phase, step, executor, command = compute_phase(rs, allow)
    except Refused as e:
        return [f"REFUSED: {_clean(e, 600)}"], 2
    except ObserveError as e:
        return [f"REFUSED: could not observe {_clean(e, 300)}"], 2
    return [f"phase: {phase}", f"step: {_clean(step, 1200)}", f"executor: {executor}",
            f"command: {_clean(command, None)}"], 0



def _selftest():
    # Defined INSIDE _selftest so it is structurally unreachable from main() — a module-level stub runner
    # is one stray edit away from being wired into the real cut path (which is exactly what happened once).
    _GREEN_SUITE = (lambda _t: (0, "1 passed", ""))
    """Hermetic proof of AC-CREL-1/2/3 over throwaway temp trees + an INJECTED acceptance stub — it never
    invokes the real plugin CLI and never runs git tag/push. Emits the FROZEN tokens."""
    import tempfile
    lines, ok = [], True

    def emit(token, passed, detail=""):
        nonlocal ok
        ok = ok and passed
        lines.append(f"{token}: {'PASS' if passed else 'FAIL'}{(' — ' + detail) if detail else ''}")

    def write_tree(d, *, plugin_v, mp_v, mp_ref, changelog_v):
        pdir = os.path.join(d, ".claude-plugin")
        os.makedirs(pdir, exist_ok=True)
        json.dump({"name": "foundry", "version": plugin_v}, open(os.path.join(pdir, "plugin.json"), "w"))
        json.dump({"name": "agentic-foundry", "plugins": [
            {"name": "foundry", "version": mp_v, "source": {
                "source": "github", "repo": "lukasrepublic/agentic-foundry", "ref": mp_ref, "sha": "0" * 40}}]},
            open(os.path.join(pdir, "marketplace.json"), "w"))
        with open(os.path.join(d, "CHANGELOG.md"), "w") as f:
            f.write(f"# Changelog\n\n## v{changelog_v} — 2026-01-01\n\nstuff\n")
        # A real candidate tree HAS a suite. suite_check's absent-tests/ arm is fail-closed and fires
        # BEFORE the injected runner (deliberately -- a missing suite must never be rescuable by
        # injection), so the fixture needs the directory for _GREEN_SUITE to be reached at all.
        os.makedirs(os.path.join(d, "tests"), exist_ok=True)
        open(os.path.join(d, "tests", ".keep"), "w").close()
        # A real candidate tree is ALSO a committed git checkout. The fixtures used to omit .git
        # entirely, which meant tag_pin_coherence and worktree_clean could not run at all — and while
        # the coherence check still reported "not applicable" that made the selftest a standing proof
        # of READY on a tree the gate was structurally unable to inspect. Both now fail CLOSED on a
        # non-repo, so the fixture must be a real repo or it would be proving the wrong thing.
        for cmd in (["init", "-q", "-b", "main"],
                    ["config", "user.email", "selftest@example.invalid"],
                    ["config", "user.name", "selftest"],
                    ["add", "-A"], ["commit", "-qm", "selftest fixture"]):
            subprocess.run(["git", "-C", d, *cmd], capture_output=True, text=True, timeout=30)

    def snapshot(d):
        out = {}
        for r_, _, files in os.walk(d):
            for fn in files:
                p = os.path.join(r_, fn)
                out[os.path.relpath(p, d)] = open(p, "rb").read()
        return out

    PASS = {"verdict": "pass", "artifact_sha": "sha256:deadbeef", "failures": []}
    FAIL = {"verdict": "fail", "artifact_sha": "sha256:deadbeef", "failures": ["foundry-doctor (candidate tree): RED"]}

    # AC-CREL-1: preflight REFUSES a misordered/incomplete cut and names the failing precondition.
    with tempfile.TemporaryDirectory() as d:
        write_tree(d, plugin_v="0.7.0", mp_v="0.6.0", mp_ref="v0.7.0", changelog_v="0.7.0")  # marketplace NOT bumped
        r = cut_release(d, "0.7.0", acceptance_fn=lambda **k: PASS, suite_runner=_GREEN_SUITE)
        mp_refused = r["state"] == "refused" and r["plan"] is None and any("marketplace" in f for f in r["failures"])
    with tempfile.TemporaryDirectory() as d:
        write_tree(d, plugin_v="0.7.0", mp_v="0.7.0", mp_ref="v0.7.0", changelog_v="0.6.0")  # CHANGELOG section missing
        r = cut_release(d, "0.7.0", acceptance_fn=lambda **k: PASS, suite_runner=_GREEN_SUITE)
        cl_refused = r["state"] == "refused" and r["plan"] is None and any("CHANGELOG" in f for f in r["failures"])
    with tempfile.TemporaryDirectory() as d:
        write_tree(d, plugin_v="0.7.0", mp_v="0.7.0", mp_ref="v0.6.0", changelog_v="0.7.0")  # source.ref stale
        r = cut_release(d, "0.7.0", acceptance_fn=lambda **k: PASS, suite_runner=_GREEN_SUITE)
        ref_refused = r["state"] == "refused" and any("source.ref" in f for f in r["failures"])
    emit("cut-release-preflight-refuses-misordered",
         mp_refused and cl_refused and ref_refused,
         f"marketplace_not_bumped={mp_refused} changelog_missing={cl_refused} source_ref_stale={ref_refused}")

    # AC-CREL-2: with preconditions OK, the publish plan is GATED on acceptance==pass (HARD-STOP on fail).
    with tempfile.TemporaryDirectory() as d:
        write_tree(d, plugin_v="0.7.0", mp_v="0.7.0", mp_ref="v0.7.0", changelog_v="0.7.0")
        gated = cut_release(d, "0.7.0", acceptance_fn=lambda **k: FAIL, suite_runner=_GREEN_SUITE)
        ready = cut_release(d, "0.7.0", acceptance_fn=lambda **k: PASS, suite_runner=_GREEN_SUITE)
        gate_holds = (gated["state"] == "gated" and gated["plan"] is None
                      and any("RED" in f for f in gated["failures"])
                      and ready["state"] == "ready" and ready["plan"] is not None)
    emit("cut-release-gates-on-acceptance-pass", gate_holds,
         f"fail->gated_no_plan={gated['state'] == 'gated' and gated['plan'] is None} "
         f"pass->ready_with_plan={ready['state'] == 'ready' and ready['plan'] is not None}")

    # AC-CREL-3: the emitted plan carries the gotcha-correct commands (tag-COMMIT re-pin, no --force) and
    # cut_release has NO side effects (tree byte-unchanged; never created a .git; plan is pure data).
    with tempfile.TemporaryDirectory() as d:
        write_tree(d, plugin_v="0.7.0", mp_v="0.7.0", mp_ref="v0.7.0", changelog_v="0.7.0")
        before = snapshot(d)
        refs_before = subprocess.run(["git", "-C", d, "show-ref"],
                                     capture_output=True, text=True, timeout=30).stdout
        head_before = subprocess.run(["git", "-C", d, "rev-parse", "HEAD"],
                                     capture_output=True, text=True, timeout=30).stdout
        r = cut_release(d, "0.7.0", acceptance_fn=lambda **k: PASS, suite_runner=_GREEN_SUITE)
        after = snapshot(d)
        plan = r["plan"] or []
        joined = "\n".join(plan)
        # AC-TPC-3: the plan must RE-PIN BEFORE TAGGING. Asserted on the index of the EXECUTABLE
        # STEPS, never on substring positions in the joined text. A substring search finds
        # "source.sha" in the human-readable `# edit …` COMMENT, so swapping the actual `git commit`
        # and `git tag -a` steps — the literal v1.0.0/v1.0.1 defect — still satisfied it. That is a
        # vacuous assertion, and it was here.
        def _step(pred):
            return next((n for n, s in enumerate(plan) if pred(s)), -1)
        repin_at = _step(lambda s: s.startswith("git ") and " commit " in s and "source.sha" in s)
        tag_at = _step(lambda s: s.startswith("git ") and " tag -a v0.7.0" in s)
        repin_before_tag = 0 <= repin_at < tag_at
        # …and the re-pin commit must be PATH-SCOPED. `commit -am` sweeps every modified tracked file
        # into R2, which the tag then points at — content no gate ever inspected.
        path_scoped = (repin_at >= 0 and "commit -am" not in plan[repin_at]
                       and plan[repin_at].split("#")[0].rstrip().endswith(".claude-plugin/marketplace.json"))
        verify_after_tag = 0 <= tag_at < _step(lambda s: "--verify-tag" in s)
        tag_commit_repin = repin_before_tag and path_scoped and verify_after_tag and "rev-parse HEAD" in joined
        no_force = ("push origin main" in joined and "push origin v0.7.0" in joined and "--force" not in joined)
        # The fixture is now a real repo, so "no side effects" is asserted the way the pytest suite
        # asserts it: refs and HEAD unmoved, tree byte-identical — not "never created a .git".
        rc_refs = subprocess.run(["git", "-C", d, "show-ref"], capture_output=True, text=True, timeout=30)
        rc_head = subprocess.run(["git", "-C", d, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30)
        no_side_effects = (after == before and all(isinstance(x, str) for x in plan)
                           and rc_refs.stdout == refs_before and rc_head.stdout == head_before)
    # BOTH tokens are emitted. The prior atom's contract (specs/.../release-eng/cut-release,
    # auth_seq=1) asserts the ORIGINAL token by exact string; renaming it would silently stop that
    # authorized checkpoint from matching, and a release-gate assertion that quietly stops asserting
    # is worse than the rename is tidy. The new token names what the check now covers.
    emit("cut-release-emits-tag-commit-repin-plan-no-push",
         tag_commit_repin and no_force and no_side_effects,
         f"tag_commit_repin={tag_commit_repin} no_force_push={no_force} no_side_effects={no_side_effects}")
    emit("cut-release-emits-repin-then-tag-plan-no-push",
         repin_before_tag and path_scoped and verify_after_tag,
         f"repin_step_before_tag_step={repin_before_tag} repin_is_path_scoped={path_scoped} "
         f"verify_tag_after_tag={verify_after_tag}")

    # ER #134 backstop fixtures: a two-section CHANGELOG whose v0.7.0 section cites ER #12 + ER #7 alongside
    # a bare #999 and a PR ref, and a v0.6.0 section citing ER #34 (must NOT leak into the v0.7.0 trace).
    def write_er_changelog(d):
        # NOTE: commits at the end. preflight now requires a CLEAN working tree (the re-pin commit
        # R2 is created after the acceptance verdict, so a dirty tree would ship ungated content
        # under the release tag), and a fixture that edits after write_tree's commit is dirty.
        with open(os.path.join(d, "CHANGELOG.md"), "w") as f:
            f.write("# Changelog\n\n"
                    "## v0.7.0 — 2026-01-01 — the cut\n\n"
                    "Fixed the thing (`cap`, AC-X, ER #12). Also closes ER #7. Landed in PR #500 and #999.\n\n"
                    "## v0.6.0 — 2025-12-01 — prior\n\n"
                    "An older fix (ER #34) that belongs to the previous release.\n")
        subprocess.run(["git", "-C", d, "add", "-A"], capture_output=True, text=True, timeout=30)
        subprocess.run(["git", "-C", d, "commit", "-qm", "er changelog"],
                       capture_output=True, text=True, timeout=30)

    UNAVAILABLE = lambda ers, **k: None                       # fail-safe: gh absent/offline

    # AC-CRER-1: traced_ers derives from the release's OWN section, convict-only on `ER #<digits>`.
    with tempfile.TemporaryDirectory() as d:
        write_tree(d, plugin_v="0.7.0", mp_v="0.7.0", mp_ref="v0.7.0", changelog_v="0.7.0")
        write_er_changelog(d)
        r = cut_release(d, "0.7.0", acceptance_fn=lambda **k: PASS, er_state_fn=UNAVAILABLE, suite_runner=_GREEN_SUITE)
        traced_ok = r["state"] == "ready" and r["traced_ers"] == [7, 12]  # #999/#500 (bare/PR) & #34 (other section) excluded
    emit("cut-release-traces-ers-from-changelog", traced_ok,
         f"traced_ers={r.get('traced_ers')} (expected [7, 12]; bare #999, PR #500, other-section ER #34 excluded)")

    # AC-CRER-2: the plan appends one gh-issue-close step per traced ER, after push, version in the comment;
    # a no-ER release appends none.
    with tempfile.TemporaryDirectory() as d:
        write_tree(d, plugin_v="0.7.0", mp_v="0.7.0", mp_ref="v0.7.0", changelog_v="0.7.0")
        write_er_changelog(d)
        r = cut_release(d, "0.7.0", acceptance_fn=lambda **k: PASS, er_state_fn=UNAVAILABLE, suite_runner=_GREEN_SUITE)
        plan = r["plan"] or []
        joined = "\n".join(plan)
        has_closes = "gh" in joined and "issue close 7" in joined and "issue close 12" in joined
        comment_versioned = joined.count("v0.7.0 — reconciled") >= 2
        push_idx = max((i for i, s in enumerate(plan) if "push origin v0.7.0" in s), default=-1)
        close_idx = min((i for i, s in enumerate(plan) if "issue close" in s), default=-1)
        after_push = push_idx >= 0 and close_idx > push_idx
    with tempfile.TemporaryDirectory() as d2:
        write_tree(d2, plugin_v="0.7.0", mp_v="0.7.0", mp_ref="v0.7.0", changelog_v="0.7.0")  # default CHANGELOG: no ER
        r2 = cut_release(d2, "0.7.0", acceptance_fn=lambda **k: PASS, er_state_fn=UNAVAILABLE, suite_runner=_GREEN_SUITE)
        no_er_no_step = r2["traced_ers"] == [] and not any("issue close" in s for s in (r2["plan"] or []))
    emit("cut-release-emits-er-close-plan-steps", has_closes and comment_versioned and after_push and no_er_no_step,
         f"has_closes={has_closes} versioned_comment={comment_versioned} after_push={after_push} no_er_no_step={no_er_no_step}")

    # AC-CRER-3: the open-ER advisory is fail-safe and non-gating — a stubbed state resolver flags OPEN ERs
    # without changing state; an unavailable resolver reports nothing closed.
    with tempfile.TemporaryDirectory() as d:
        write_tree(d, plugin_v="0.7.0", mp_v="0.7.0", mp_ref="v0.7.0", changelog_v="0.7.0")
        write_er_changelog(d)
        STUB = lambda ers, **k: {7: "open", 12: "closed"}
        rc = cut_release(d, "0.7.0", acceptance_fn=lambda **k: PASS, er_state_fn=STUB, suite_runner=_GREEN_SUITE)
        checked_ok = rc["state"] == "ready" and rc["er_state_checked"] is True and rc["open_ers"] == [7]
        ru = cut_release(d, "0.7.0", acceptance_fn=lambda **k: PASS, er_state_fn=UNAVAILABLE, suite_runner=_GREEN_SUITE)
        unavail_ok = ru["er_state_checked"] is False and ru["open_ers"] == [] and ru["state"] == "ready"
    emit("cut-release-open-ers-advisory-failsafe", checked_ok and unavail_ok,
         f"checked(open_ers=[7],non_gating)={checked_ok} unavailable(nothing_closed)={unavail_ok}")

    # feat-foundry-release-completeness: one token per new flag -- the parser accepts it, and the pure
    # helpers behind it answer on a literal (no git, no network).
    flags = {a for act in _build_parser()._actions for a in act.option_strings}
    section = "## v1.0.0 \u2014 2026-01-01\n\n- **A change.**\n  Docs: README.md, h:docs/a.md\n\n## v0.9.0\n"
    entry_ok = parse_docs_line(parse_entries(section)[0][1]) == ("cites", ["README.md", "h:docs/a.md"])
    emit("cut-release-flag-next", "--next" in flags and PHASES[0] == "PREP" and len(PHASES) == 11)
    emit("cut-release-flag-verify-complete", "--verify-complete" in flags and len(ITEMS) == 11)
    emit("cut-release-flag-project-dir", "--project-dir" in flags and _confined_rel("a/b") and not _confined_rel("../b"))
    emit("cut-release-flag-branch", "--branch" in flags and bool(_BRANCH_RE.fullmatch("release/1.26")))
    emit("cut-release-flag-allow-skipped", "--allow-skipped" in flags and CONFIGURABLE == ("docs-repos", "workspace-mentions", "retro"))
    emit("cut-release-docs-sweep-item",
         "docs-sweep" in ITEMS and "docs-sweep" in TAG_BOUND and "docs-sweep" not in CONFIGURABLE)
    emit("cut-release-flag-repo", "--repo" in flags and bool(_REPO_RE.fullmatch("o/n")) and entry_ok)

    print("foundry-cut-release self-test:")
    for ln in lines:
        print("  " + ln)
    print("CUT-RELEASE-SELFTEST-GREEN" if ok else "CUT-RELEASE-SELFTEST-RED")
    return 0 if ok else 1


def _record_verify(tree, version, check, ok):
    """feat-foundry-learning-outcome-writers (AC-OWR-11): one `release.verify` event after the verify
    line is printed. Fail-open: never raises, never changes the output or the exit code."""
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import foundry_outcome_writers as ow
        prov = {"release": f"v{version}"}
        try:
            r = subprocess.run(["git", "-C", tree, "rev-parse", f"v{version}^{{commit}}"],
                               capture_output=True, text=True, timeout=10)
            sha = r.stdout.strip() if r.returncode == 0 else ""
            if re.fullmatch(r"[0-9a-f]{40}", sha):
                prov["commit"] = sha
        except Exception:  # noqa: BLE001 -- no git or a timeout: no commit key
            pass
        repo = ow.repo_rule(None, tree)
        if repo:
            prov["repo"] = repo
        ow.record("release.verify", {"version": version, "check": check, "ok": bool(ok)}, prov,
                  source="foundry-cut-release")
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"outcome-ledger: write failed: {type(e).__name__}\n")


def _build_parser():
    ap = argparse.ArgumentParser(description="cut-release micro-workflow — verify the ordered preconditions, "
                                             "gate on the existing acceptance verdict, emit the publish plan "
                                             "(NEVER pushes; the operator executes the plan).")
    ap.add_argument("--tree", help="path to the candidate plugin tree (a committed checkout)")
    ap.add_argument("--version", help="the release version being cut (the operator picks it; no inference)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--verify-tag", action="store_true",
                    help="re-run ONLY the install-pin coherence check against an EXISTING tag "
                         "vTARGET, after tagging and BEFORE pushing. This is the step at which the "
                         "check stops being a no-op: during a first cut the tag does not exist yet, "
                         "so cut-release can only assert the PLAN's order, not the artifact.")
    ap.add_argument("--verify-published", action="store_true",
                    help="re-run ONLY the NON-HERMETIC upstream check, AFTER pushing the tag: the "
                         "ref an adopter fetches must resolve to the commit this release verified. "
                         "Cannot be folded into --verify-tag, which runs before the push by design. "
                         "An unreachable remote REFUSES — it is never reported as coherent.")
    # feat-foundry-release-completeness
    ap.add_argument("--next", action="store_true",
                    help="print the release phase read from live state (git refs, PRs, npm, GitHub Releases) "
                         "and ONLY the next step. Writes nothing; needs --project-dir.")
    ap.add_argument("--verify-complete", action="store_true",
                    help="print one PASS/FAIL/SKIPPED line per release item and a RELEASE-COMPLETE / "
                         "RELEASE-INCOMPLETE verdict; exit 0 only when complete. Needs --project-dir.")
    ap.add_argument("--project-dir", help="the adopter workspace holding .claude/foundry-project.json")
    ap.add_argument("--branch", default="main", help="the release line (default main)")
    ap.add_argument("--allow-skipped", default="",
                    help="comma-separated configurable item ids (docs-repos, workspace-mentions, retro) the "
                         "operator allows to stay SKIPPED; for retro it turns a missing analysis file "
                         "from FAIL into SKIPPED")
    ap.add_argument("--repo", help="<owner>/<name> of the GitHub repository when origin is not a GitHub URL")
    return ap


def main(argv=None):
    ap = _build_parser()
    args = ap.parse_args(argv)
    if args.selftest:
        return _selftest()
    if not args.tree or not args.version:
        ap.error("--tree and --version are required (unless --selftest)")
    if args.next or args.verify_complete:
        if args.next and args.verify_complete:
            ap.error("--next and --verify-complete are separate commands")
        if args.verify_tag or args.verify_published:
            ap.error("--next / --verify-complete cannot be combined with --verify-tag / --verify-published")
        if not args.project_dir:
            ap.error("--project-dir is required with --next and --verify-complete")
        if not _VERSION_RE.fullmatch(args.version):
            ap.error("--version must be X.Y.Z")
        if not _BRANCH_RE.fullmatch(args.branch) or ".." in args.branch:
            ap.error("--branch is not a valid branch name")
        if args.repo is not None and not _REPO_RE.fullmatch(args.repo):
            ap.error("--repo must be <owner>/<name>")
        allow = [a for a in args.allow_skipped.split(",") if a]
        if any(a not in CONFIGURABLE for a in allow):
            ap.error(f"--allow-skipped accepts only: {', '.join(CONFIGURABLE)}")
        if allow and args.next and allow != ["retro"]:
            ap.error("--allow-skipped with --next accepts only: retro")
        rs = RelState(os.path.abspath(args.tree), args.version, os.path.abspath(args.project_dir),
                  branch=args.branch, repo=args.repo)
        lines, code = verify_complete(rs, allow) if args.verify_complete else next_step(rs, allow)
        print("\n".join(lines))
        return code
    if args.allow_skipped:
        ap.error("--allow-skipped belongs to --verify-complete")
    if args.verify_tag and args.verify_published:
        ap.error("--verify-tag and --verify-published are separate steps in the plan's order "
                 "(tag -> verify-tag -> push -> verify-published); run them one at a time")
    if args.verify_published:
        # NO ls_remote here, EVER — same never-inject guard as the suite_runner on the cut path. A
        # stub on the CLI path would make every release report a fabricated upstream, which is
        # strictly worse than not having the check, because it would carry a green.
        ok, detail = published_tag_coherence(os.path.abspath(args.tree), args.version)
        print(f"{'PUBLISHED-TAG-COHERENT' if ok else 'PUBLISHED-TAG-INCOHERENT'}: {detail}")
        _record_verify(os.path.abspath(args.tree), args.version, "published", ok)
        return 0 if ok else 2
    if args.verify_tag:
        # A dedicated, callable post-tag verifier. Without it AC-TPC-2 has no caller on the cut that
        # creates the tag, and the only defense against recurrence is the operator following the
        # plan's order by hand — which is exactly the procedural failure this atom exists to end.
        ok, detail = tag_pin_coherence(os.path.abspath(args.tree), args.version)
        print(f"{'TAG-PIN-COHERENT' if ok else 'TAG-PIN-INCOHERENT'}: {detail}")
        _record_verify(os.path.abspath(args.tree), args.version, "tag-pin", ok)
        return 0 if ok else 2
    try:
        # NO suite_runner here, EVER. The CLI must use the real subprocess runner; injecting a stub on this
        # path would make every cut report a fabricated green suite — strictly worse than the v0.27.0 hole
        # this atom closes, because v0.27.0 at least made no claim about tests. Guarded by
        # test_cli_path_never_injects_a_suite_runner and by _GREEN_SUITE being local to _selftest.
        # the docs checks run at HEAD; the config lives in the project dir (default: the tree itself)
        r = cut_release(os.path.abspath(args.tree), args.version,
                        project_dir=os.path.abspath(args.project_dir or args.tree))
    except CutReleaseError as e:
        print(f"cut-release error: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(r, indent=2))
        return 0 if r["state"] == "ready" else 2
    print(f"cut-release: state={r['state'].upper()}  version={args.version}")
    for (name, okc, detail) in r["preflight"]:
        print(f"  [{'ok ' if okc else 'XX '}] {name}: {detail}")
    if r["state"] == "refused":
        print("\nREFUSED (preflight) — fix the failing precondition(s) above in the frozen order, then re-run.")
    elif r["state"] == "gated":
        print("\nHARD-STOP — the acceptance gate verdict is FAIL; nothing tagged/pushed. Failures:")
        for f in r["failures"]:
            print(f"  - {f}")
    else:
        print(f"\nacceptance: PASS ({(r['acceptance'].get('artifact_sha') or '')[:16]})  signing: {r['signing']['status']}")
        ers = r.get("traced_ers") or []
        if ers:
            print(f"traced ERs (from CHANGELOG ## v{args.version}): {ers}")
            if r.get("er_state_checked") and r.get("open_ers"):
                print(f"  ⚠️  ADVISORY — traced ERs still OPEN at cut: {r['open_ers']} — the plan's "
                      "`gh issue close` steps will reconcile them (ER #134 backstop).")
            elif not r.get("er_state_checked"):
                print("  (ER open/closed state not checked — gh unavailable/offline; the reconciliation "
                      "plan steps are still emitted below.)")
        print("PUBLISH PLAN — cut-release NEVER runs these; the operator executes them:")
        for step in r["plan"]:
            print(f"  $ {step}")
    return 0 if r["state"] == "ready" else 2


if __name__ == "__main__":
    sys.exit(main())
