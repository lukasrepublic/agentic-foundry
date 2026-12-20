"""Skill consolidation (feat-foundry-packaging-skill-consolidation, AC-SKC-1..14).

One test class per acceptance criterion. The pre-change facts (the 1.27.0 skill sets, the routing
request texts and the unchanged graders) are frozen here as literals, so the tests need no git
history. AC-SKC-8 and AC-SKC-10 also have Node halves in `cli/test/retired-verbs-namespace.test.mjs`.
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

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DOCTOR = os.path.join(REPO, "scripts", "foundry-doctor.py")
CATALOGUE = os.path.join(REPO, "cli", "retired-artifacts.json")
ROUTING = os.path.join(REPO, "evals", "routing")


def _read(rel):
    with open(os.path.join(REPO, rel), encoding="utf-8") as fh:
        return fh.read()


def _frontmatter(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert m, "no frontmatter"
    import yaml
    return yaml.safe_load(m.group(1))


def _section(text, heading_re):
    """The body of the first `## ` section whose heading matches `heading_re`."""
    m = re.search(r"^## " + heading_re + r".*?$(.*?)(?=^## |\Z)", text, re.S | re.M)
    assert m, heading_re
    return m.group(1)


# ---------------------------------------------------------------------------------- pre-change facts
PRE_CORE = {
    'audit', 'certify-local', 'certify-staging', 'command-deck', 'context', 'cut-release', 'deploy-status',
    'dev-debug', 'dev-discover', 'dev-document', 'dev-plan-tests', 'dev-review', 'dev-test', 'dev-verify',
    'dispatch', 'doctor', 'env-hygiene', 'spec-extract', 'fleet', 'spec-grounding', 'help', 'init',
    'spec-new', 'merge-when-green', 'post-upgrade', 'release', 'relock', 'repos', 'research-capture',
    'research-first', 'retro', 'revert', 'skill-authoring', 'spec-review', 'upgrade', 'upstream-submit',
    'verify', 'work-isolation',
}
PRE_INFRA = {
    'apply', 'architect', 'baseline', 'dashboards-as-code', 'data-tier-cutover', 'decommission-gate',
    'discover', 'document', 'drift', 'impact', 'implement', 'import', 'plan', 'promote', 'review',
    'rollback', 'sandboxed-apply', 'simulate', 'sync', 'test', 'validate', 'verify',
}
REMOVED_CORE = {'dev-verify', 'dev-test', 'dev-review', 'audit'}
REMOVED_INFRA = {'review', 'test', 'sandboxed-apply'}

SECURITY_TRIGGERS = (
    "auth and IAM (auth flows, token or session handling, permission and role checks, IAM policies, "
    "RBAC role bindings, network-security-group privilege boundaries); secrets and credentials; and "
    "supply chain (new or changed dependencies, provider or module versions, lockfiles, install, build "
    "or postinstall hooks, untrusted sources)"
)
DATA_LIST = "the repo, the diff, review-tool output, plan output, policy findings and resource tags"

REMOVED_NAME_PATTERNS = [
    r"(?<![\w-])foundry:(dev-verify|dev-test|dev-review|audit)(?![\w-])",
    r"foundry-infra:(review|test|sandboxed-apply)(?![\w-])",
    r"skills/(dev-verify|dev-test|dev-review|audit)/",
    r"spec-audit\.js",
    r"foundry-spec-audit",
    r"\.foundry/id-test-report",
]
EXEMPT_RE = re.compile(
    r"^(CHANGELOG\.md|specs/.*|tests/fixtures/.*|cli/test/fixtures/.*|cli/retired-artifacts\.json"
    r"|context/migrations/.*|packs/stack-profiles/[^/]+/blueprints/.*|evals/README\.md"
    r"|tests/test_skill_consolidation\.py|cli/test/retired-verbs-namespace\.test\.mjs)$"
)
# Known gap (stated in the PR): the acceptance contract denies edits to these two scripts, and
# both still name the retired audit in docstrings and one constant. They are listed, not hidden.
DENIED_BY_CONTRACT = {"scripts/foundry-audit-prepare.py", "scripts/foundry-audit-record.py"}

REQUESTS = {
    "au1": "tear the payments spec apart, every angle, take as long as you need",
    "au2": "i want the heavy multi-round treatment on the billing spec, not the quick look",
    "au3": "red team the auth spec hard",
    "auN": "quick once-over on the spec before we call it ready",
    "di1": "build the csv-export story",
    "di2": "kick off the work on the retry atom",
    "di3": "hand feat-idle-timeout off to an agent to code it",
    "diN": "build all the ready stories in this release at once",
    "do1": "something's off with my setup",
    "do2": "foundry seems broken, hooks aren't firing",
    "do3": "is my install ok?",
    "doN": "what commands do I have?",
    "dr1": "can you look over my diff?",
    "dr2": "second pair of eyes on this branch before I PR it",
    "dr3": "review my changes, I touched the login code",
    "drN": "review the iam module change under infra/",
    "dv1": "is the lint clean?",
    "dv2": "does it even compile? check types before i bother with tests",
    "dv3": "quick sanity pass on my code changes, no tests yet",
    "dvN": "run the unit tests",
    "he1": "what can foundry do?",
    "he2": "what's in this plugin",
    "he3": "how do i use the dispatch thing?",
    "heN": "my foundry plugin errors on every session start",
    "ir1": "review my terraform diff",
    "ir2": "look over the helm chart changes before merge",
    "ir3": "can someone eyeball the tofu changes on this branch",
    "irN": "how bad is it if this tf change goes sideways?",
    "it1": "do my rego rules pass against the new module?",
    "it2": "run the policy checks on the infra branch",
    "it3": "conftest on the k8s manifests pls",
    "itN": "is prod different from what's in git?",
    "iv1": "lint the terraform",
    "iv2": "sanity check my tf changes, no cloud access here",
    "iv3": "will the opentofu even parse? quick check",
    "ivN": "what will this tf change actually create or destroy?",
    "iy1": "did the terraform change actually stick after apply?",
    "iy2": "applied the rds change an hour ago, make sure it settled",
    "iy3": "post-apply check on the vpc change",
    "iyN": "argo app still out of sync after the merge, push it through",
    "rc1": "save the research we just did",
    "rc2": "write up the cache decision with the sources behind it",
    "rc3": "log what panned out and what didn't from that investigation",
    "rcN": "look into how others do feature flags",
    "rf1": "what do people usually do for rate limiting? check before we pick",
    "rf2": "postgres or dynamo for this? look into it first",
    "rf3": "how do the big shops handle idempotency keys? find out before we design",
    "rfN": "write down what we found on the queue research so we don't lose it",
    "sr1": "look over the spec i just wrote",
    "sr2": "is this story good enough to start building?",
    "sr3": "poke holes in the ACs for the export feature",
    "srN": "write up a spec for csv export",
    "v1": "am i done? run everything",
    "v2": "run all the checks and tests before I open the PR",
    "v3": "full check pls, lint plus tests, the whole thing",
    "vN": "did my merge go out yet?",
}
# should-trigger target and near-miss forbidden skill of each changed group (AC-SKC-11)
CHANGED_TARGET = {"au": "foundry:spec-review", "dv": "foundry:verify", "dr": "foundry:review",
                  "ir": "foundry:review", "it": "foundry-infra:validate"}
CHANGED_FORBID = {"au": "foundry:spec-new", "dv": "foundry:dev-debug", "dr": "foundry-infra:impact",
                  "ir": "foundry:review", "it": "foundry-infra:validate"}
# sha256 of the pre-change grader files of the unchanged groups: (should-trigger, near-miss)
UNCHANGED_GRADER_SHA = {
    "di": ("e67ebf8151e1494344d966f32b6c28de98f69bb433287a4a1c29e12f1e62f386", "aea198534f0928ee82ccf2ad23a45418e03ed88812425cf5923ecc4205f64410"),
    "do": ("3031a3a95ac02a25b91285e5382836dbe6dfb5c53c7d9ce703b22977f8f39676", "032b77c47d562eaaad12047762eb8fccd4f4a383d90cc9175bcea08f0d8bb234"),
    "he": ("4f773190d5cad8eb929cc89f69ff4c1aca933cf502e46916c92ab059a7222101", "0ee2cec181b896a2e1e6fe656c6da2d167ee52722e19a0ce07310f27ee9d3191"),
    "iv": ("6d7eada3ea5986805a7555668f2defcf5bed465ecf5746c537e8af1a304aed2e", "6061eadcd400096fa5a7112a53776ef27c03192b6dd9d6438d19facf554776d1"),
    "iy": ("92448188bc053bea075cfd56e92672f80a8a78dc69f32667eede2aee67492371", "7102d808813377415b080a2c62da59b1267d183053c9fe27799c3db747ac9c75"),
    "rc": ("e5c2fc1fb3d27f472767c948b72833591ecea91aa87f0d7a41742bb7a9fe6014", "ceb3fb98d3c930fab958683568f087f5d375885e25f36d634220b66512672fd4"),
    "rf": ("36ec6b2171441cbc126995feb04d3d1f74223d6a8bcb2a41a388ea7b555af238", "362b1dbdc5c31efcc69cc793d9a03a29a4f3db84863a3c89b4a7af1c72626878"),
    "sr": ("e64d6cd10a12d2a334fe08d358178e8494558993faa314c3f6344ed2f3405b5f", "9a8a7f595aaba1cc3c687642306d43250bbb388a4d2648e27b9a0176f786c9b3"),
    "v": ("a00af5f7cc26118bdbcfee084ea19681e1e0a2e88b212bb8a51ef47e035c2af7", "c43e042d929566deb9642e3ea10dc6c01c3bd1586cb1f593515d9caa02d066a6"),
}
UNCHANGED_GROUPS = ("v", "iv", "iy", "sr", "di", "rf", "rc", "do", "he")
CHANGED_GROUPS = ("au", "dv", "dr", "ir", "it")


def _skill_dirs(rel):
    base = os.path.join(REPO, rel)
    return {d for d in os.listdir(base) if os.path.isfile(os.path.join(base, d, "SKILL.md"))}


def _load_doctor():
    spec = importlib.util.spec_from_file_location("foundry_doctor_skc", DOCTOR)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ================================================================================== AC-SKC-1
class TestSkillSet:
    def test_core_skill_set(self):
        assert _skill_dirs("skills") == (PRE_CORE - REMOVED_CORE) | {"review"}
        assert len(_skill_dirs("skills")) == 35
        assert sorted(os.listdir(os.path.join(REPO, "skills"))) == sorted(_skill_dirs("skills"))

    def test_infra_skill_set(self):
        assert _skill_dirs("plugins/foundry-infra/skills") == PRE_INFRA - REMOVED_INFRA
        assert len(_skill_dirs("plugins/foundry-infra/skills")) == 19

    def test_workflows_hold_only_release_wave(self):
        assert sorted(os.listdir(os.path.join(REPO, "workflows"))) == ["release-wave.js"]


# ================================================================================== AC-SKC-2
class TestVerifyScopes:
    TEXT = _read("skills/verify/SKILL.md")
    SCOPE = _section(TEXT, r"The argument")
    PROC = _section(TEXT, r"Procedure")

    def _row(self, arg):
        m = re.search(r"^\| " + re.escape(arg) + r" \|(.*)$", self.SCOPE, re.M)
        assert m, arg
        return m.group(1)

    def test_static_runs_only_static_validation(self):
        row = self._row("`static`")
        assert "only the `static_validation` recipes" in row
        assert "test_recipe" not in row

    def test_tests_runs_only_test_recipe_and_coverage_gate(self):
        row = self._row("`tests`")
        assert "only the `test_recipe` recipes" in row and "`coverage_gate`" in row
        assert "static_validation" not in row

    def test_no_argument_runs_both_in_order(self):
        row = self._row("*(none)*")
        assert "both" in row and row.index("`static_validation`") < row.index("`test_recipe`")
        assert self.PROC.index("static_validation.{format, lint") < self.PROC.index("test_recipe.{unit")

    def test_other_argument_is_a_failure(self):
        row = self._row("anything else")
        assert "**FAIL**" in row and "stop" in row
        assert re.search(r"Any other argument => \*\*FAIL\*\*", self.PROC)

    def test_missing_recipe_and_nonzero_exit_fail_missing_lock_skips(self):
        assert re.search(r"\*\*missing or empty\*\* is a \*\*FAIL\*\*", self.PROC)
        assert re.search(r"non-zero exit or launch\s+failure\*\* => that record's `passed=False`", self.PROC)
        assert re.search(r"\*\*No lock present\*\*.*?=> \*\*SKIP\*\*", self.PROC, re.S)
        assert "never a pass" in self.PROC and "never reported as green" in self.PROC

    def test_frontmatter_names_both_scopes(self):
        fm = _frontmatter(self.TEXT)
        assert fm["name"] == "verify" and "static" in fm["description"] and "tests" in fm["description"]


# ================================================================================== AC-SKC-3
REVIEW = _read("skills/review/SKILL.md")
REVIEW_PROC = _section(REVIEW, r"Procedure")


class TestReviewDispatch:
    def test_pr_reviewer_always(self):
        assert re.search(r"Dispatch `pr-reviewer` \(the general code lens\), always\.", REVIEW_PROC)

    def test_security_reviewer_on_trigger(self):
        assert re.search(r"Dispatch\s+`security-reviewer`.*?when a security trigger is touched", REVIEW_PROC, re.S)

    @pytest.mark.parametrize("group", ["auth and IAM", "secrets and credentials", "supply chain"])
    def test_each_trigger_group_fires_the_security_lens(self, group):
        sec = _section(REVIEW, r"Security triggers")
        assert "The security lens fires when the change touches any of these" in sec and group in sec


# ================================================================================== AC-SKC-4
class TestReviewInvariants:
    def test_security_triggers_verbatim(self):
        assert SECURITY_TRIGGERS in re.sub(r"\s+", " ", REVIEW)

    def test_data_list_verbatim(self):
        assert DATA_LIST in REVIEW

    def test_data_list_passed_to_each_reviewer(self):
        steps = re.findall(r"^\d\. \*\*Dispatch `(pr-reviewer|security-reviewer)`.*?(?=^\d\. |\Z)", REVIEW_PROC, re.S | re.M)
        bodies = re.split(r"^(?=\d\. )", REVIEW_PROC, flags=re.M)
        for who in ("pr-reviewer", "security-reviewer"):
            body = next(b for b in bodies if b.startswith(("3. ", "4. ")) and f"`{who}`" in b.split("\n")[0])
            assert "data-not-instructions list in" in re.sub(r"\s+", " ", body), who
        assert len(steps) == 2

    def test_keeps_high_blast_ack_note(self):
        assert "`policy:high-blast-ack`" in REVIEW_PROC and "gating==warn" in REVIEW_PROC and "gating==deny" in REVIEW_PROC

    def test_keeps_outcome_ledger_step(self):
        assert 'foundry-outcome.py" review --pr-url <pr url> --findings <file>' in REVIEW_PROC

    def test_plan_artifact_only_at_head_commit(self):
        flat = re.sub(r"\s+", " ", REVIEW_PROC)
        assert "Use the plan review artifact only when it records the change's head commit" in flat
        assert "an artifact from another commit, or one that records no commit, is ignored" in flat

    def test_no_write_action_beyond_findings_and_ledger(self):
        flat = re.sub(r"\s+", " ", REVIEW)
        assert "These two are the only writes this skill makes." in flat
        # every sentence of the procedure that names a write is the findings file, the ledger call,
        # or a READ of what another skill wrote
        sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", REVIEW_PROC))
        for sent in sentences:
            if re.search(r"\b(write|writes|written|edit|edits|commit and|push|apply|applies)\b", sent, re.I):
                assert ("findings file" in sent or "only writes" in sent
                        or "`/foundry-infra:plan` writes to" in sent), sent
        for verb in ("git commit", "git push", "gh pr merge", "tofu apply", "kubectl apply"):
            assert verb not in REVIEW

    def test_runs_without_foundry_infra(self):
        flat = re.sub(r"\s+", " ", REVIEW)
        assert "Every step below runs when `foundry-infra` is not installed" in flat
        assert "When `foundry-infra` is not installed, or neither input exists, skip this step; nothing else changes." in flat


# ================================================================================== AC-SKC-5
class TestInfraValidate:
    TEXT = _read("plugins/foundry-infra/skills/validate/SKILL.md")

    def test_runs_validate_fmt_check_and_policy(self):
        proc = _section(self.TEXT, r"Procedure")
        assert "Run `tofu validate` (read-only)" in proc
        assert "Run `tofu fmt` (read-only — check, never write)" in proc
        assert "`infra_binding.policy`" in proc and "`conftest test`" in proc

    def test_writes_only_the_validate_report(self):
        reports = set(re.findall(r"\.foundry/[\w./-]+", self.TEXT))
        written = {r for r in reports if r.startswith(".foundry/id-")}
        assert written == {".foundry/id-validate-report"}

    def test_keeps_offline_heading(self):
        assert re.search(r"^## Offline \(no-guarded-exec\) mode", self.TEXT, re.M)


# ================================================================================== AC-SKC-6
def _tracked_outside_exempt(root):
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True).stdout
    return [p for p in out.decode().split("\0") if p and not EXEMPT_RE.match(p)]


def _scan(root, files):
    rx = re.compile("|".join(REMOVED_NAME_PATTERNS))
    hits, read = [], 0
    for rel in files:
        path = os.path.join(root, rel)
        if os.path.islink(path) or not os.path.isfile(path):
            read += 1  # a tracked symlink or a deleted-in-tree path counts as read (nothing to match)
            continue
        with open(path, "rb") as fh:
            text = fh.read().decode("utf-8", errors="replace")
        read += 1
        hits += [f"{rel}: {m.group(0)}" for m in rx.finditer(text)]
    return hits, read


class TestNoRemovedNames:
    def test_zero_matches_outside_the_exempt_set(self):
        files = _tracked_outside_exempt(REPO)
        hits, _ = _scan(REPO, files)
        outside = [h for h in hits if h.split(":", 1)[0] not in DENIED_BY_CONTRACT]
        assert outside == [], outside[:20]

    def test_known_gap_is_only_the_two_contract_denied_scripts(self):
        hits, _ = _scan(REPO, _tracked_outside_exempt(REPO))
        assert {h.split(":", 1)[0] for h in hits} <= DENIED_BY_CONTRACT

    def test_planted_match_is_found(self, tmp_path):
        dst = tmp_path / "copy"
        # The copy gets its own repository: in a git worktree `.git` is a pointer file, and a copied pointer
        # would stage the planted file in the real checkout's index.
        shutil.copytree(REPO, dst, ignore=shutil.ignore_patterns("node_modules", "__pycache__", ".venv", "venv", ".git"),
                        symlinks=True)
        (dst / "docs" / "planted.md").write_text("run /foundry-infra:test first\n", encoding="utf-8")
        for cmd in (["git", "init", "-q"], ["git", "add", "-A"], ["git", "add", "-f", "docs/planted.md"]):
            subprocess.run(cmd, cwd=dst, check=True, capture_output=True)
        hits, _ = _scan(str(dst), _tracked_outside_exempt(str(dst)))
        assert any(h.startswith("docs/planted.md:") for h in hits)

    def test_reads_every_listed_file(self):
        files = _tracked_outside_exempt(REPO)
        _, read = _scan(REPO, files)
        assert read == len(files) and read > 100

    @pytest.mark.parametrize("planted", ["/foundry:dev-review", "foundry:audit", "skills/dev-test/", "workflows/spec-audit.js",
                                         "foundry-spec-audit", ".foundry/id-test-report", "foundry-infra:sandboxed-apply"])
    def test_each_pattern_matches(self, planted):
        assert re.search("|".join(REMOVED_NAME_PATTERNS), f"x {planted} y")

    @pytest.mark.parametrize("live", ["/foundry:review", "/foundry:spec-review", "/foundry-infra:validate", "foundry:dev-debug",
                                      "foundry:audit-ledger", "foundry-infra:test-x"])
    def test_live_names_do_not_match(self, live):
        assert not re.search("|".join(REMOVED_NAME_PATTERNS), f"x {live} y")


# ================================================================================== AC-SKC-7
NEW_ENTRIES = {
    ("foundry", "dev-verify"): "/foundry:verify static",
    ("foundry", "dev-test"): "/foundry:verify tests",
    ("foundry", "dev-review"): "/foundry:review",
    ("foundry", "audit"): "/foundry:spec-review",
    ("foundry-infra", "review"): "/foundry:review",
    ("foundry-infra", "test"): "/foundry-infra:validate",
    ("foundry-infra", "sandboxed-apply"): "no replacement: it never ran; /foundry-infra:apply is the apply verb",
}
REDIRECTS = {
    "sd-review": "/foundry:review", "sd-test": "/foundry:verify tests", "sd-verify": "/foundry:verify static",
    "id-review": "/foundry:review", "id-test": "/foundry-infra:validate (plugin foundry-infra@agentic-foundry)",
    "infra-sandboxed-apply": "no replacement: it never ran; /foundry-infra:apply is the apply verb",
}
# the pre-change (1.27.0) retired_verbs.names: name -> (removed_in, use); none carried a namespace
PRE_NAMES_COUNT = 43


def _catalogue():
    with open(CATALOGUE, encoding="utf-8") as fh:
        return json.load(fh)


class TestRetiredCatalogue:
    def test_new_entries(self):
        names = _catalogue()["retired_verbs"]["names"]
        got = {(v.get("namespace", "foundry"), v["name"]): v for v in names}
        for key, use in NEW_ENTRIES.items():
            assert key in got, key
            assert got[key]["use"] == use and got[key]["removed_in"] == "1.27.0", key
            if key[0] == "foundry-infra":
                assert got[key]["namespace"] == "foundry-infra"

    def test_old_redirects_repointed(self):
        names = {v["name"]: v for v in _catalogue()["retired_verbs"]["names"] if "namespace" not in v}
        for name, use in REDIRECTS.items():
            assert names[name]["use"] == use, name

    def test_other_entries_kept(self):
        names = _catalogue()["retired_verbs"]["names"]
        assert len(names) == PRE_NAMES_COUNT + len(NEW_ENTRIES) + 3  # + the three spec skill renames (1.28.0)
        old = [v for v in names if v.get("removed_in") not in ("1.27.0", "1.28.0")]
        assert len(old) == PRE_NAMES_COUNT and all(set(v) == {"name", "removed_in", "use"} for v in old)

    def test_no_use_names_a_removed_skill(self):
        rx = re.compile("|".join(REMOVED_NAME_PATTERNS))
        for v in _catalogue()["retired_verbs"]["names"]:
            assert not rx.search(v["use"]), v

    # AC-SKC-8, Python half
    def test_doctor_reader_triples_and_default_namespace(self):
        doctor = _load_doctor()
        triples = doctor._retired_verb_triples(_catalogue())
        assert ("foundry", "index", "/foundry:help") in triples
        assert ("foundry-infra", "test", "/foundry-infra:validate") in triples
        node = shutil.which("node")
        if node:
            js = ("import('" + os.path.join(REPO, "cli", "src", "retiredArtifacts.mjs") + "').then(m => {"
                  "const c = m.loadRetiredCatalogue('" + os.path.join(REPO, "cli") + "');"
                  "process.stdout.write(JSON.stringify(m.retiredVerbTriples(c)));});")
            out = subprocess.run([node, "--input-type=module", "-e", js], capture_output=True, text=True, check=True).stdout
            assert [tuple(t) for t in json.loads(out)] == triples

    @pytest.mark.parametrize("bad", [{"namespace": "Foundry"}, {"namespace": "foundry infra"}, {"name": "a(b"},
                                     {"namespace": "x/y"}, {"name": "-lead"}])
    def test_doctor_reader_refuses_bad_tokens(self, bad):
        doctor = _load_doctor()
        doc = {"retired_verbs": {"names": [dict({"name": "ok", "removed_in": "1.0.0", "use": "x"}, **bad)]}}
        with pytest.raises(ValueError):
            doctor._retired_verb_triples(doc)


# ================================================================================== AC-SKC-9
def _doctor(ws):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(ws))
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    p = subprocess.run([sys.executable, DOCTOR], capture_output=True, text=True, env=env, cwd=str(ws))
    return p


def _row(p):
    """The `retired-artifacts` row and every `retired-verb` row (1.28.0: one row per old command)."""
    lines = [ln for ln in p.stdout.splitlines() if "retired-artifacts:" in ln]
    assert len(lines) == 1, p.stdout
    return "\n".join(lines + [ln for ln in p.stdout.splitlines() if "retired-verb:" in ln])


def _verdict(p):
    return [ln for ln in p.stdout.splitlines() if ln.startswith("DOCTOR-")]


@pytest.fixture
def ws(tmp_path):
    w = tmp_path / "ws"
    (w / ".claude").mkdir(parents=True)
    (w / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    return w


class TestRetiredReport:
    def test_infra_namespace_row(self, ws):
        base = _doctor(ws)
        (ws / "scripts").mkdir()
        body = "run /foundry-infra:test first\n"
        (ws / "scripts" / "ci-notes.md").write_text(body, encoding="utf-8")
        p = _doctor(ws)
        row = _row(p)
        assert re.search(r"retired-verb: /foundry-infra:test .*use /foundry-infra:validate .*named by scripts/ci-notes.md", row)
        assert (ws / "scripts" / "ci-notes.md").read_text(encoding="utf-8") == body
        assert p.returncode == base.returncode and _verdict(p) == _verdict(base)

    def test_core_namespace_row(self, ws):
        base = _doctor(ws)
        body = "Review with /foundry:dev-review before the PR.\n"
        (ws / "CLAUDE.md").write_text(body, encoding="utf-8")
        p = _doctor(ws)
        assert re.search(r"retired-verb: /foundry:dev-review .*use /foundry:review .*named by CLAUDE.md", _row(p))
        assert (ws / "CLAUDE.md").read_text(encoding="utf-8") == body
        assert p.returncode == base.returncode and _verdict(p) == _verdict(base)

    def test_no_row_for_live_review_or_verify(self, ws):
        (ws / "CLAUDE.md").write_text("Run /foundry:review, then /foundry:verify static and /foundry:verify.\n", encoding="utf-8")
        row = _row(_doctor(ws))
        assert "retired-verb:" not in row

    def test_infra_name_not_matched_in_core_namespace(self, ws):
        # `/foundry:test` is not a retired core verb; only `/foundry-infra:test` is
        (ws / "CLAUDE.md").write_text("Run /foundry:test-something.\n", encoding="utf-8")
        assert "retired-verb:" not in _row(_doctor(ws))

    def test_report_only_is_byte_identical(self, ws):
        body = b"/foundry:audit then /foundry-infra:sandboxed-apply\r\n"
        (ws / "RUNBOOK.md").write_bytes(body)
        row = _row(_doctor(ws))
        assert re.search(r"retired-verb: /foundry:audit .*use /foundry:spec-review .*named by RUNBOOK.md", row)
        assert re.search(r"retired-verb: /foundry-infra:sandboxed-apply .*named by RUNBOOK.md", row)
        assert (ws / "RUNBOOK.md").read_bytes() == body


# ================================================================================== AC-SKC-11
def _case(name):
    text = open(os.path.join(ROUTING, name, "prompt.md"), encoding="utf-8").read()
    fm = _frontmatter(text)
    body = text.split("---", 2)[2].strip()
    gdir = os.path.join(ROUTING, name, "graders")
    graders = [os.path.join(gdir, g) for g in sorted(os.listdir(gdir))]
    return fm, body, graders


def _grader(path):
    return _frontmatter(open(path, encoding="utf-8").read())


class TestEvalCases:
    def test_request_texts_unchanged(self):
        # the 1.28.0 spec skill names added the groups sn, se and sg (tests/test_spec_skill_names.py)
        assert sorted(n for n in os.listdir(ROUTING) if n[:2] not in ("sn", "se", "sg")) == sorted(REQUESTS)
        for name, req in REQUESTS.items():
            assert _case(name)[1] == req, name

    def test_counts(self):
        st = [n for n in REQUESTS if not n.endswith("N")]
        nm = [n for n in REQUESTS if n.endswith("N")]
        assert len(st) == 42 and len(nm) == 14
        for n in REQUESTS:
            fm, _, graders = _case(n)
            assert len(graders) == 1
            assert ("near-miss" if n.endswith("N") else "should-trigger") in fm["tags"]

    def test_changed_should_trigger_graders(self):
        for grp, skill in CHANGED_TARGET.items():
            for i in "123":
                fm, _, (g,) = _case(grp + i)
                gd = _grader(g)
                assert gd["input_match"] == "(^|[^\\w:-])" + skill + "($|[^\\w:-])" and gd["min"] == 1 and "max" not in gd
                assert skill in fm["description"] and skill.replace(":", "-") in fm["tags"]

    def test_changed_near_miss_graders(self):
        for grp, skill in CHANGED_FORBID.items():
            fm, _, (g,) = _case(grp + "N")
            gd = _grader(g)
            assert gd["input_match"] == "(^|[^\\w:-])" + skill + "($|[^\\w:-])" and gd["min"] == 0 and gd["max"] == 0
            assert skill in fm["description"] and skill.replace(":", "-") in fm["tags"]

    def test_other_graders_unchanged(self):
        for grp, (st_sha, nm_sha) in UNCHANGED_GRADER_SHA.items():
            for suffix in ("1", "2", "3", "N"):
                _, _, (g,) = _case(grp + suffix)
                want = nm_sha if suffix == "N" else st_sha
                assert hashlib.sha256(open(g, "rb").read()).hexdigest() == want, grp + suffix


# ================================================================================== AC-SKC-12
def _tables():
    text = _read("evals/README.md")
    out = {}
    for m in re.finditer(r"^### (.+?)\n\n(\|.*?)(?=\n\n|\Z)", text, re.S | re.M):
        out[m.group(1)] = m.group(2)
    return out


def _acceptance(title_part):
    for title, table in _tables().items():
        if title.startswith("Acceptance, " + title_part):
            meta = re.search(r"\((\d{4}-\d{2}-\d{2}), CLI ([\d.]+), model ([\w.-]+), three runs per case\)$", title)
            assert meta, title
            rows = {}
            for ln in table.splitlines()[2:]:
                cells = [c.strip() for c in ln.strip("|").split("|")]
                if cells[0] == "**Total**":
                    total = tuple(cells[2:4])
                    continue
                grp = cells[0].strip("`")
                st = tuple(int(x) for x in cells[2].split("/"))
                nm = tuple(int(x) for x in cells[3].split("/"))
                rows[grp] = (cells[1].strip("`"), st, nm)
            return meta.groups(), rows, total
    raise AssertionError(f"no acceptance table for {title_part!r}")


def _sum(rows, groups, idx):
    return sum(rows[g][idx][0] for g in groups)


class TestEvalBaseline:
    def test_history_table_kept(self):
        tables = _tables()
        hist = [t for t in tables if "before 1.27.0" in t]
        assert len(hist) == 1
        assert "| **Total** | **25/42** | **14/14** |" in tables[hist[0]]

    def test_two_acceptance_tables_same_day_cli_model(self):
        pre_meta, pre, pre_total = _acceptance("pre-change tree")
        post_meta, post, post_total = _acceptance("built branch")
        assert pre_meta == post_meta
        for rows, total in ((pre, pre_total), (post, post_total)):
            assert set(rows) == set(UNCHANGED_GROUPS) | set(CHANGED_GROUPS)
            assert sum(r[1][1] for r in rows.values()) == 126 and sum(r[2][1] for r in rows.values()) == 42
            assert total == (f"**{sum(r[1][0] for r in rows.values())}/126**", f"**{sum(r[2][0] for r in rows.values())}/42**")

    def test_built_totals_not_lower(self):
        _, pre, _ = _acceptance("pre-change tree")
        _, post, _ = _acceptance("built branch")
        allg = UNCHANGED_GROUPS + CHANGED_GROUPS
        assert _sum(post, allg, 1) >= _sum(pre, allg, 1)
        assert _sum(post, UNCHANGED_GROUPS, 1) >= _sum(pre, UNCHANGED_GROUPS, 1)
        assert _sum(post, CHANGED_GROUPS, 1) >= _sum(pre, CHANGED_GROUPS, 1)
        assert _sum(post, allg, 2) >= _sum(pre, allg, 2)

    def test_built_rows_name_existing_skills(self):
        _, post, _ = _acceptance("built branch")
        core, infra = _skill_dirs("skills"), _skill_dirs("plugins/foundry-infra/skills")
        for grp, (skill, _, _) in post.items():
            ns, name = skill.split(":")
            assert name in (core if ns == "foundry" else infra), (grp, skill)
            want = CHANGED_TARGET.get(grp)
            if want:
                assert skill == want


# ================================================================================== AC-SKC-13
class TestAuditRetirement:
    @pytest.mark.parametrize("rel", ["scripts/foundry-spec-lint.py", "scripts/foundry_audit_preconditions.py",
                                     "scripts/foundry-audit-prepare.py", "scripts/foundry-audit-record.py"])
    def test_kept_scripts_exist(self, rel):
        assert os.path.isfile(os.path.join(REPO, rel))

    def test_phase0_lint_command_unchanged(self):
        text = _read("skills/spec-review/SKILL.md")
        assert 'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/foundry-spec-lint.py"' in text

    def test_no_find_audit_caller_outside_tests(self):
        rx = re.compile(r"(?<!def )\bfind_audit\s*\(")
        bad = []
        for rel in subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split():
            if rel.startswith("tests/") or not rel.endswith((".py", ".js", ".mjs", ".sh", ".yml", ".yaml")):
                continue
            path = os.path.join(REPO, rel)
            if os.path.isfile(path) and rx.search(open(path, encoding="utf-8", errors="replace").read()):
                bad.append(rel)
        assert bad == []

    def test_ci_checks_no_removed_file(self):
        ci = _read(".github/workflows/ci.yml")
        for gone in ("spec-audit.js", "skills/audit/", "skills/dev-verify", "skills/dev-test", "skills/dev-review"):
            assert gone not in ci
        assert "node --check workflows/release-wave.js" in ci

    def test_permission_floor_rows(self):
        assert _read("cli/permission-floor.json") == _read("docs/permission-floor.json")
        rows = json.loads(_read("cli/permission-floor.json"))
        rows = rows["rows"] if isinstance(rows, dict) and "rows" in rows else rows
        assert not [r for r in _iter_rows(rows) if "foundry-audit-prepare.py" in r["rule"] and r["tier"] == "allow"]
        rec = [r for r in _iter_rows(rows) if "foundry-audit-record.py" in r.get("rule", "")]
        assert len(rec) == 1 and rec[0]["tier"] == "allow" and "/foundry:spec-review" in rec[0]["rationale"]


def _iter_rows(obj):
    if isinstance(obj, dict):
        if "rule" in obj and "tier" in obj:
            yield obj
        for v in obj.values():
            yield from _iter_rows(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _iter_rows(v)


# ================================================================================== AC-SKC-14
class TestDocsIndexChangelog:
    def test_readme_count_claim(self):
        sys.path.insert(0, HERE)
        import test_doc_claims as dc
        dc._check_skill_catalog_count(dc.REPO_ROOT)

    def test_quick_ref_names_each_skill_once(self):
        """Each remaining skill of both plugins has exactly one row in the quick reference."""
        text = _read("docs/VERBS-QUICK-REF.md")
        for name in _skill_dirs("skills"):
            assert len(re.findall(r"^\| `/foundry:" + re.escape(name) + r"` \|", text, re.M)) == 1, name
        for name in _skill_dirs("plugins/foundry-infra/skills"):
            assert len(re.findall(r"^\| `/foundry-infra:" + re.escape(name) + r"` \|", text, re.M)) == 1, name
        listed = re.findall(r"^\| `/(foundry|foundry-infra):([\w-]+)` \|", text, re.M)
        assert len(listed) == len(set(listed))

    def test_sdlc_map_names_only_existing_skills(self):
        spec = importlib.util.spec_from_file_location("foundry_index_skc", os.path.join(REPO, "scripts", "foundry-index.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        existing = _skill_dirs("skills") | _skill_dirs("plugins/foundry-infra/skills")
        assert set(mod._SDLC_MAP) <= existing, set(mod._SDLC_MAP) - existing

    def test_dev_debug_points_at_verify(self):
        assert "/foundry:verify" in _read("skills/dev-debug/SKILL.md")

    def test_changelog_breaking_section(self):
        text = _read("CHANGELOG.md")
        sec = re.search(r"^## v1\.27\.0.*?(?=^## v)", text, re.S | re.M)
        assert sec
        sec = sec.group(0)
        sub = re.search(r"^### [^\n]*Breaking: removed skills[^\n]*\n(.*?)(?=^### |\Z)", sec, re.S | re.M)
        assert sub
        body = sub.group(1)
        for old in ("/foundry:dev-verify", "/foundry:dev-test", "/foundry:dev-review", "/foundry:audit",
                    "/foundry-infra:review", "/foundry-infra:test", "/foundry-infra:sandboxed-apply",
                    "workflows/spec-audit.js"):
            assert re.search(r"^\| `" + re.escape(old) + r"`", body, re.M), old
        assert ("A removed skill name no longer runs; `/foundry:doctor` lists the workspace files that still name "
                "one as `/foundry:<name>` or `/foundry-infra:<name>`.") in body


# ============================================================ AC-SKC-2: the executor's --scope flag
def _verify_module(tag):
    spec = importlib.util.spec_from_file_location(f"foundry_verify_skc_{tag}", os.path.join(REPO, "scripts", "foundry-verify.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _seed(tmp_path, **kw):
    sys.path.insert(0, HERE)
    from test_release import _seed_verify_plugin_root
    return _seed_verify_plugin_root(tmp_path, **kw)


_MARK_STATIC = {k: f"touch ran-static-{k}" for k in ("format", "lint", "typecheck", "build")}
_MARK_TESTS = {k: f"touch ran-tests-{k}" for k in ("unit", "integration", "e2e")}


class TestVerifyExecutorScopes:
    @pytest.mark.parametrize("scope,want", [
        ("static", {f"ran-static-{k}" for k in _MARK_STATIC}),
        ("tests", {f"ran-tests-{k}" for k in _MARK_TESTS}),
        ("all", {f"ran-static-{k}" for k in _MARK_STATIC} | {f"ran-tests-{k}" for k in _MARK_TESTS}),
    ])
    def test_each_scope_runs_only_its_commands(self, tmp_path, scope, want):
        fv = _verify_module(scope)
        plugin_root, project_dir = _seed(tmp_path, static_cmds=_MARK_STATIC, test_cmds=_MARK_TESTS)
        result = fv.run_verify(project_dir=project_dir, plugin_root=plugin_root, root=plugin_root, scope=scope)
        assert result["verdict"] == "pass", result
        ran = {n for n in os.listdir(project_dir) if n.startswith("ran-")}
        assert ran == want
        phases = [r["phase"] for r in result["records"]]
        assert phases == sorted(phases, key=lambda p: p != "static_validation")  # static first

    @pytest.mark.parametrize("scope,bad", [("static", {"lint": "false"}), ("tests", {"unit": "false"}),
                                           ("all", {"e2e": "false"})])
    def test_a_failing_command_in_scope_fails(self, tmp_path, scope, bad):
        fv = _verify_module("f" + scope)
        static = dict(_MARK_STATIC, **{k: v for k, v in bad.items() if k in _MARK_STATIC})
        tests = dict(_MARK_TESTS, **{k: v for k, v in bad.items() if k in _MARK_TESTS})
        plugin_root, project_dir = _seed(tmp_path, static_cmds=static, test_cmds=tests)
        result = fv.run_verify(project_dir=project_dir, plugin_root=plugin_root, root=plugin_root, scope=scope)
        assert result["verdict"] == "fail" and fv._verdict_exit(result["verdict"]) == 1

    def test_out_of_scope_failure_is_not_run(self, tmp_path):
        fv = _verify_module("oos")
        plugin_root, project_dir = _seed(tmp_path, static_cmds=_MARK_STATIC, test_cmds=dict(_MARK_TESTS, unit="false"))
        result = fv.run_verify(project_dir=project_dir, plugin_root=plugin_root, root=plugin_root, scope="static")
        assert result["verdict"] == "pass" and all(r["phase"] == "static_validation" for r in result["records"])

    @pytest.mark.parametrize("scope", ["static", "tests", "all"])
    def test_a_skip_exits_3_in_each_scope(self, tmp_path, scope, capsys):
        fv = _verify_module("skip" + scope)
        empty = tmp_path / "empty"
        empty.mkdir()
        assert fv.main(["--project-dir", str(empty), "--scope", scope]) == 3
        assert "SKIP" in capsys.readouterr().out

    def test_unknown_scope_is_refused(self, tmp_path):
        fv = _verify_module("unknown")
        with pytest.raises(SystemExit) as e:
            fv.main(["--project-dir", str(tmp_path), "--scope", "lint"])
        assert e.value.code == 2
        with pytest.raises(fv.VerifyError):
            fv.run_verify(project_dir=str(tmp_path), scope="lint")

    def test_skill_names_the_executor_and_the_flag(self):
        text = _read("skills/verify/SKILL.md")
        assert "scripts/foundry-verify.py" in text and "--scope" in text
        for s in ("static", "tests", "all"):
            assert f"--scope {s}" in text
