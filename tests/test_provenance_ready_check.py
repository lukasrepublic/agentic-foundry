"""provenance-ready (feat-foundry-merge-gate-provenance-ready-check, AC-PRC-1..14).

Drives scripts/foundry_ready_pin_check.py over a real throwaway git "workspace" repository
(a Ready spec, a Draft spec, a commit on an unmerged branch) with a fake GitHub API, and parses the two
workflow files as data. Assertions are on computed results, never on the text of the code.
"""
import os
import re
import shutil
import subprocess
import sys

import pytest
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import foundry_authz as fa  # noqa: E402
import foundry_contract as fc  # noqa: E402
import foundry_ready_pin_check as prc  # noqa: E402

WF_DIR = os.path.join(ROOT, ".github", "workflows")
CALLER = os.path.join(WF_DIR, "provenance-ready.yml")
REUSABLE = os.path.join(WF_DIR, "provenance-ready-reusable.yml")
WS = "owner/ws"
SPEC_A = "specs/features/p/a/feat-a.md"
SPEC_B = "specs/features/p/b/feat-b.md"
TOKEN = "tok-SENTINEL-0123456789"


def git(d, *args):
    return subprocess.run(["git", "-C", d, *args], capture_output=True, text=True, check=True).stdout.strip()


def write_atom(d, spec_rel, covered=True):
    spec = os.path.join(d, spec_rel)
    os.makedirs(os.path.dirname(spec), exist_ok=True)
    with open(spec, "w") as f:
        f.write("# X\n\n<!-- normative -->\n- **AC-X-1** (Requirement): x holds.\n<!-- /normative -->\n")
    cps = ('checkpoints:\n  - {ac_id: AC-X-1, surface: "cli:x", locator: "true", '
           'expect: {op: matches, value: "x", baseline: pre-change}}\n') if covered else "checkpoints: []\n"
    with open(os.path.join(os.path.dirname(spec), "acceptance-contract.yaml"), "w") as f:
        f.write(f'spec_ref: {spec_rel}\nspec_sha256: "{fc.spec_sha256(spec)}"\n'
                'scope:\n  allowed_paths: ["dummy/**"]\n' + cps)


@pytest.fixture(scope="module")
def ws(tmp_path_factory):
    d = str(tmp_path_factory.mktemp("workspace"))
    git(d, "init", "-q", "-b", "main")
    git(d, "config", "user.email", "t@t")
    git(d, "config", "user.name", "t")
    write_atom(d, SPEC_A)
    write_atom(d, SPEC_B, covered=False)  # Draft: Definition of Ready fails
    git(d, "add", "-A")
    git(d, "commit", "-q", "-m", "main")
    main_sha = git(d, "rev-parse", "HEAD")
    git(d, "checkout", "-q", "-b", "unmerged")
    with open(os.path.join(d, "x.txt"), "w") as f:
        f.write("x")
    git(d, "add", "-A")
    git(d, "commit", "-q", "-m", "unmerged")
    unmerged = git(d, "rev-parse", "HEAD")
    git(d, "checkout", "-q", "main")
    return {"dir": d, "main": main_sha, "unmerged": unmerged}


class FakeApi:
    def __init__(self, ws, body="", files=("src/a.py",), total=None, marker=None, fail=None):
        self.ws, self.body, self.files = ws, body, list(files)
        self.total = len(self.files) if total is None else total
        self.marker, self.fail = marker, fail
        self.marker_refs = []

    def _boom(self, step):
        if self.fail == step:
            raise prc.ApiError(step)

    def pr_body(self, repo, pr):
        self._boom("read pull request")
        return self.body

    def pr_files(self, repo, pr):
        self._boom("read changed files")
        return self.total, self.files

    def get_marker(self, repo, sha):
        self._boom("read marker")
        self.marker_refs.append(sha)
        return self.marker

    def default_branch(self, ws_repo):
        self._boom("read workspace repository")
        return "main"

    def compare_status(self, ws_repo, base, sha):
        self._boom("compare pinned commit")
        r = subprocess.run(["git", "-C", self.ws["dir"], "merge-base", "--is-ancestor", sha, base],
                           capture_output=True)
        if r.returncode == 0:
            return "identical" if sha == git(self.ws["dir"], "rev-parse", base) else "behind"
        known = subprocess.run(["git", "-C", self.ws["dir"], "cat-file", "-e", sha + "^{commit}"],
                               capture_output=True).returncode == 0
        if not known:
            raise prc.NotFound("compare pinned commit")
        return "diverged"


class LocalFetcher:
    def __init__(self, ws):
        self.ws = ws

    def fetch(self, sha, dest):
        shutil.rmtree(dest, ignore_errors=True)
        subprocess.run(["git", "clone", "-q", self.ws["dir"], dest], check=True, capture_output=True)
        subprocess.run(["git", "-C", dest, "checkout", "-q", "--detach", sha], check=True, capture_output=True)


def marker(entries, shape="authorizations", repo="ws"):
    key, field = ("authorizations", "foundry_authorized_against") if shape == "authorizations" \
        else ("specs", "spec_commit")
    return yaml.safe_dump({key: [{"spec_ref": r, field: f"{repo}@{s}"} for r, s in entries]}).encode()


def check(ws, **kw):
    api = FakeApi(ws, **kw)
    res = prc.run_check(repo="owner/code", pr=7, head_sha="h" * 40, workspace_repo=WS, api=api,
                        fetcher=LocalFetcher(ws))
    return res, api


def body_for(*specs):
    return "Summary\n\n" + "\n".join(f"Spec: {s}" for s in specs) + "\n"


def good(ws, **extra):
    kw = dict(body=body_for(SPEC_A), marker=marker([(SPEC_A, ws["main"])]))
    kw.update(extra)
    return kw


def load(path):
    with open(path) as f:
        return yaml.safe_load(f)


def triggers(wf):
    return wf.get("on", wf.get(True))


# --------------------------------------------------------------------------- #
class TestReportsOneCheck:
    def test_context_is_caller_job_slash_called_job(self):
        caller, reusable = load(CALLER), load(REUSABLE)
        assert list(caller["jobs"]) == ["provenance-ready"]
        assert list(reusable["jobs"]) == ["provenance-ready"]
        assert caller["jobs"]["provenance-ready"]["uses"] == "./.github/workflows/provenance-ready-reusable.yml"

    def test_triggers_cover_open_reopen_edit_and_new_head(self):
        t = triggers(load(CALLER))["pull_request_target"]
        assert {"opened", "reopened", "synchronize", "edited"} <= set(t["types"])
        assert "main" in t["branches"] and "release/**" in t["branches"]

    def test_marker_is_read_at_the_head_sha(self, ws):
        res, api = check(ws, **good(ws))
        assert api.marker_refs == ["h" * 40]

    def test_head_sha_flows_from_event_to_script_env(self):
        caller = load(CALLER)["jobs"]["provenance-ready"]
        assert caller["with"]["head_sha"] == "${{ github.event.pull_request.head.sha }}"
        step = load(REUSABLE)["jobs"]["provenance-ready"]["steps"][-1]
        assert step["env"]["HEAD_SHA"] == "${{ inputs.head_sha }}"

    def test_one_result_one_summary_block(self, ws, tmp_path):
        summ = tmp_path / "s.md"
        env = {"GH_TOKEN": "x", "WS_TOKEN": "", "REPO": "o/r", "PR_NUMBER": "1", "HEAD_SHA": "a" * 40,
               "WORKSPACE_REPO": WS, "GITHUB_STEP_SUMMARY": str(summ)}
        assert prc.main(env=env) == 1
        assert summ.read_text().count("provenance-ready:") == 1


class TestAlwaysConcludes:
    def test_job_has_no_if(self):
        for wf in (load(CALLER), load(REUSABLE)):
            for job in wf["jobs"].values():
                assert "if" not in job

    def test_no_path_filters(self):
        for wf in (load(CALLER), load(REUSABLE)):
            t = triggers(wf)
            for ev in t.values() if isinstance(t, dict) else []:
                if isinstance(ev, dict):
                    assert "paths" not in ev and "paths-ignore" not in ev

    def test_no_concurrency_cancel(self):
        for p in (CALLER, REUSABLE):
            wf = load(p)
            assert "concurrency" not in wf
            assert all("concurrency" not in j for j in wf["jobs"].values())

    def test_unexpected_exception_is_failure(self, ws):
        class Bad(FakeApi):
            def pr_body(self, repo, pr):
                raise RuntimeError("boom")
        res = prc.run_check(repo="o/r", pr=1, head_sha="h" * 40, workspace_repo=WS, api=Bad(ws),
                            fetcher=LocalFetcher(ws))
        assert res.conclusion == "failure"

    def test_every_outcome_is_success_or_failure(self, ws):
        for kw in (good(ws), dict(body="x"), dict(body=body_for(SPEC_A)), good(ws, marker=b"::: not yaml")):
            res, _ = check(ws, **kw)
            assert res.conclusion in ("success", "failure")

    def test_exit_code_matches_conclusion(self, ws):
        assert prc.main(env={}) == 1


class TestNotApplicable:
    def test_no_spec_line_no_marker_change(self, ws):
        res, _ = check(ws, body="just a fix")
        assert (res.conclusion, res.reason) == ("success", "not applicable")

    @pytest.mark.parametrize("value", ["TBD", "docs/readme.md", "./specs/x.md", "specs/../x.md",
                                       "/specs/x.md", "specs", "\r", " \r", "\x0bTBD", "\u2028specs/x.md",
                                       "specs/a\x85b.md", "specs/a b.md"])
    def test_spec_line_that_is_not_a_specs_path_fails(self, ws, value):
        res, _ = check(ws, body=f"Spec: {value}\n")
        assert (res.conclusion, res.reason) == ("failure", "invalid spec trailer")

    def test_invalid_trailer_fails_even_beside_a_valid_one(self, ws):
        res, _ = check(ws, **good(ws, body=body_for(SPEC_A, "TBD")))
        assert (res.conclusion, res.reason) == ("failure", "invalid spec trailer")

    def test_truncated_file_list_fails(self, ws):
        res, _ = check(ws, body="x", total=400, files=["a"] * 300)
        assert (res.conclusion, res.reason) == ("failure", "file list truncated")

    def test_complete_file_list_not_flagged(self, ws):
        res, _ = check(ws, body="x", total=2, files=["a", "b"])
        assert res.reason == "not applicable"

    def test_marker_change_makes_it_applicable(self, ws):
        res, _ = check(ws, body="no spec line", files=[prc.MARKER_PATH], marker=None)
        assert (res.conclusion, res.reason) == ("failure", "marker missing")

    def test_indented_or_inline_spec_text_is_not_a_line(self, ws):
        res, _ = check(ws, body=f"see Spec: {SPEC_A} inline\n  Spec: {SPEC_A}\n")
        assert res.reason == "not applicable"


class TestMarkerMissing:
    def test_spec_line_without_marker(self, ws):
        res, _ = check(ws, body=body_for(SPEC_A), marker=None)
        assert (res.conclusion, res.reason) == ("failure", "marker missing")

    def test_deleted_marker_in_diff(self, ws):
        res, _ = check(ws, body="", files=[prc.MARKER_PATH, "src/a.py"], marker=None)
        assert (res.conclusion, res.reason) == ("failure", "marker missing")


SHA = "a" * 40


def _entry(**kw):
    e = {"spec_ref": SPEC_A, "foundry_authorized_against": f"ws@{SHA}"}
    e.update(kw)
    return {k: v for k, v in e.items() if v is not None}


BAD_MARKERS = {
    "not-yaml": b"a: [unclosed",
    "not-a-mapping": b"- 1\n- 2\n",
    "oversize": b"#" + b"x" * (256 * 1024),
    "no-spec-ref": yaml.safe_dump({"authorizations": [_entry(spec_ref=None)]}).encode(),
    "absolute-ref": yaml.safe_dump({"authorizations": [_entry(spec_ref="/specs/a.md")]}).encode(),
    "dotdot-ref": yaml.safe_dump({"authorizations": [_entry(spec_ref="specs/../hooks/a.md")]}).encode(),
    "outside-specs": yaml.safe_dump({"authorizations": [_entry(spec_ref="docs/a.md")]}).encode(),
    "no-pin": yaml.safe_dump({"authorizations": [_entry(foundry_authorized_against=None)]}).encode(),
    "short-sha": yaml.safe_dump({"authorizations": [_entry(foundry_authorized_against="ws@abc1234")]}).encode(),
    "upper-sha": yaml.safe_dump({"authorizations": [_entry(foundry_authorized_against="ws@" + "A" * 40)]}).encode(),
    "no-repo": yaml.safe_dump({"authorizations": [_entry(foundry_authorized_against=SHA)]}).encode(),
    "shapes-disagree": yaml.safe_dump({
        "authorizations": [_entry()],
        "specs": [{"spec_ref": SPEC_A, "spec_commit": "ws@" + "b" * 40}]}).encode(),
    "entry-not-mapping": yaml.safe_dump({"authorizations": ["x"]}).encode(),
}


class TestMarkerMalformed:
    @pytest.mark.parametrize("name", sorted(BAD_MARKERS))
    def test_fails_closed(self, ws, name):
        res, _ = check(ws, body=body_for(SPEC_A), marker=BAD_MARKERS[name])
        assert res.conclusion == "failure", (name, res.reason)
        assert res.reason != "marker missing"

    def test_names_the_invalid_entry(self, ws):
        res, _ = check(ws, body=body_for(SPEC_A), marker=BAD_MARKERS["short-sha"])
        assert "authorizations[0]" in res.reason

    @pytest.mark.parametrize("m", [b"authorizations: []\n", b"{}\n", b"specs: []\n"])
    def test_empty_marker(self, ws, m):
        res, _ = check(ws, body=body_for(SPEC_A), marker=m)
        assert (res.conclusion, res.reason) == ("failure", "marker empty")

    def test_symlink_component_rejected(self, ws, tmp_path):
        # A spec_ref that is a symlink in the pinned tree must never be read.
        d = str(tmp_path / "w")
        shutil.copytree(ws["dir"], d)
        os.makedirs(os.path.join(d, "specs/features/p/link"), exist_ok=True)
        os.symlink(os.path.join(d, "specs/features/p/a"), os.path.join(d, "specs/features/p/ln"))
        git(d, "add", "-A")
        git(d, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "link")
        sha = git(d, "rev-parse", "HEAD")
        w2 = {"dir": d, "main": sha}
        res, _ = check(w2, body=body_for("specs/features/p/ln/feat-a.md"),
                       marker=marker([("specs/features/p/ln/feat-a.md", sha)]))
        assert res.conclusion == "failure"


class TestForeignPin:
    def test_other_repository(self, ws):
        res, _ = check(ws, body=body_for(SPEC_A), marker=marker([(SPEC_A, ws["main"])], repo="other"))
        assert (res.conclusion, res.reason) == ("failure", "foreign pin")

    def test_one_foreign_entry_among_good_ones(self, ws):
        m = yaml.safe_dump({"authorizations": [
            {"spec_ref": SPEC_A, "foundry_authorized_against": f"ws@{ws['main']}"},
            {"spec_ref": SPEC_B, "foundry_authorized_against": f"evil@{ws['main']}"}]}).encode()
        res, _ = check(ws, body=body_for(SPEC_A), marker=m)
        assert res.reason == "foreign pin"

    def test_workspace_repo_name_matches(self, ws):
        res, _ = check(ws, **good(ws))
        assert res.conclusion == "success"


class TestUnknownOrUnreachablePin:
    def test_commit_does_not_exist(self, ws):
        res, _ = check(ws, body=body_for(SPEC_A), marker=marker([(SPEC_A, "c" * 40)]))
        assert (res.conclusion, res.reason) == ("failure", "unknown or unreachable pin")

    def test_commit_on_unmerged_branch(self, ws):
        res, _ = check(ws, body=body_for(SPEC_A), marker=marker([(SPEC_A, ws["unmerged"])]))
        assert (res.conclusion, res.reason) == ("failure", "unknown or unreachable pin")

    def test_unexpected_compare_status(self, ws):
        class Ahead(FakeApi):
            def compare_status(self, *a):
                return "ahead"
        api = Ahead(ws, **good(ws))
        res = prc.run_check(repo="o/r", pr=1, head_sha="h" * 40, workspace_repo=WS, api=api,
                            fetcher=LocalFetcher(ws))
        assert res.reason == "unknown or unreachable pin"

    def test_reachable_commit_passes(self, ws):
        res, _ = check(ws, **good(ws))
        assert res.conclusion == "success"


class TestReadyEvaluation:
    def test_ready_spec_passes(self, ws):
        res, _ = check(ws, **good(ws))
        assert res.conclusion == "success"

    def test_draft_spec_fails_with_fixed_code(self, ws):
        res, _ = check(ws, body=body_for(SPEC_B), marker=marker([(SPEC_B, ws["main"])]))
        assert (res.conclusion, res.reason) == ("failure", f"spec not ready: {SPEC_B}")

    def test_spec_absent_at_pin_fails(self, ws):
        ref = "specs/features/p/zzz/feat-z.md"
        res, _ = check(ws, body=body_for(ref), marker=marker([(ref, ws["main"])]))
        assert res.conclusion == "failure"

    def test_spec_state_called_with_scratch_root_and_no_release(self, ws, monkeypatch):
        seen = {}
        fa = sys.modules["foundry_authz"]  # the module the script imports (other tests may reload it)
        real = fa.spec_state

        def spy(spec, contract, project_dir=None, release_id=None, **kw):
            seen.update(spec=spec, project_dir=project_dir, release_id=release_id)
            return real(spec, contract, project_dir=project_dir, release_id=release_id)
        monkeypatch.setattr(fa, "spec_state", spy)
        check(ws, **good(ws))
        assert seen["release_id"] is None
        assert seen["spec"] == os.path.join(seen["project_dir"], SPEC_A)
        assert not os.path.exists(seen["project_dir"])  # scratch removed afterwards

    def test_free_text_of_spec_state_never_printed(self, ws, monkeypatch):
        fa = sys.modules["foundry_authz"]
        monkeypatch.setattr(fa, "spec_state", lambda *a, **k: (fa.DRAFT, ["SECRET-FREE-TEXT-xyz"]))
        res, _ = check(ws, **good(ws))
        assert res.conclusion == "failure" and "SECRET-FREE-TEXT" not in "\n".join(res.lines())

    def test_one_draft_entry_fails_the_whole_marker(self, ws):
        res, _ = check(ws, body=body_for(SPEC_A),
                       marker=marker([(SPEC_A, ws["main"]), (SPEC_B, ws["main"])]))
        assert res.conclusion == "failure"

    def test_legacy_specs_shape_is_read(self, ws):
        res, _ = check(ws, body=body_for(SPEC_A), marker=marker([(SPEC_A, ws["main"])], shape="specs"))
        assert res.conclusion == "success"


class TestNamedSpecPinned:
    def test_named_spec_not_in_marker(self, ws):
        res, _ = check(ws, body=body_for(SPEC_A, SPEC_B), marker=marker([(SPEC_A, ws["main"])]))
        assert (res.conclusion, res.reason) == ("failure", "named spec not pinned")

    def test_byte_exact_comparison(self, ws):
        res, _ = check(ws, body=body_for("specs/features/p/a/FEAT-a.md"),
                       marker=marker([(SPEC_A, ws["main"])]))
        assert res.reason == "named spec not pinned"

    def test_all_named_pinned(self, ws):
        res, _ = check(ws, body=body_for(SPEC_A), marker=marker([(SPEC_A, ws["main"])]))
        assert res.conclusion == "success"

    def test_marker_change_without_spec_line_needs_no_binding(self, ws):
        res, _ = check(ws, body="", files=[prc.MARKER_PATH], marker=marker([(SPEC_A, ws["main"])]))
        assert res.conclusion == "success"


class TestSuccessSummary:
    def test_lists_each_spec_with_its_pin(self, ws):
        res, _ = check(ws, **good(ws))
        assert f"- {SPEC_A} @ {ws['main']}" in res.lines()

    def test_only_refs_shas_and_codes_are_printed(self, ws, capsys, tmp_path):
        res, _ = check(ws, **good(ws))
        text = "\n".join(res.lines())
        assert set(re.findall(r"[0-9a-f]{40}", text)) == {ws["main"]}
        assert TOKEN not in text

    def test_failure_summary_has_reason_code(self, ws):
        res, _ = check(ws, body=body_for(SPEC_A), marker=None)
        assert "marker missing" in res.lines()[0]

    def test_main_writes_summary_file(self, ws, tmp_path, monkeypatch):
        summ = tmp_path / "s.md"
        monkeypatch.setattr(prc, "GitHubApi", lambda *a, **k: FakeApi(ws, **good(ws)))
        monkeypatch.setattr(prc, "GitFetcher", lambda *a, **k: LocalFetcher(ws))
        env = {"GH_TOKEN": "g", "WS_TOKEN": TOKEN, "REPO": "o/r", "PR_NUMBER": "3", "HEAD_SHA": "h" * 40,
               "WORKSPACE_REPO": WS, "GITHUB_STEP_SUMMARY": str(summ)}
        assert prc.main(env=env) == 0
        assert SPEC_A in summ.read_text() and TOKEN not in summ.read_text()


class TestFailsClosedOnApiError:
    @pytest.mark.parametrize("step", ["read pull request", "read changed files", "read marker",
                                      "read workspace repository", "compare pinned commit"])
    def test_api_failure_names_the_step(self, ws, step):
        res, _ = check(ws, fail=step, **good(ws))
        assert (res.conclusion, res.reason) == ("failure", f"api failure: {step}")

    def test_absent_token(self):
        env = {"GH_TOKEN": "g", "REPO": "o/r", "PR_NUMBER": "1", "HEAD_SHA": "a" * 40, "WORKSPACE_REPO": WS}
        assert prc.main(env=env) == 1

    def test_http_error_and_timeout_become_api_errors(self, monkeypatch):
        import urllib.error
        import urllib.request
        api = prc.GitHubApi("a", "b", "http://127.0.0.1:9")
        for exc in (urllib.error.HTTPError("u", 403, "rate", {}, None), TimeoutError()):
            def raiser(*a, **k):
                raise exc
            monkeypatch.setattr(urllib.request, "urlopen", raiser)
            with pytest.raises(prc.ApiError) as e:
                api.pr_body("o/r", 1)
            assert e.value.step == "read pull request"

    def test_fetch_failure_is_a_failure(self, ws):
        class Broken:
            def fetch(self, sha, dest):
                raise prc.ApiError("fetch pinned commit")
        api = FakeApi(ws, **good(ws))
        res = prc.run_check(repo="o/r", pr=1, head_sha="h" * 40, workspace_repo=WS, api=api, fetcher=Broken())
        assert (res.conclusion, res.reason) == ("failure", "api failure: fetch pinned commit")

    def test_real_fetcher_fetches_and_leaves_no_token_on_disk(self, ws, tmp_path):
        dest = str(tmp_path / "scratch")
        prc.GitFetcher(ws["dir"], TOKEN).fetch(ws["main"], dest)
        assert os.path.exists(os.path.join(dest, SPEC_A))
        import base64
        needles = [TOKEN.encode(), base64.b64encode(f"x-access-token:{TOKEN}".encode())]
        for dp, _dn, fn in os.walk(dest):
            for n in fn:
                data = open(os.path.join(dp, n), "rb").read()
                assert not any(x in data for x in needles), os.path.join(dp, n)

    def test_real_fetcher_failure_raises(self, ws, tmp_path):
        with pytest.raises(prc.ApiError):
            prc.GitFetcher(ws["dir"], TOKEN).fetch("d" * 40, str(tmp_path / "s2"))


# --------------------------------------------------------------------------- #
def _all_steps():
    return load(REUSABLE)["jobs"]["provenance-ready"]["steps"]


class TestWorkflowTriggerAndNoCheckout:
    def test_trigger_is_pull_request_target_only(self):
        assert set(triggers(load(CALLER))) == {"pull_request_target"}

    def test_only_checkout_is_foundry_scripts_without_credentials(self):
        cos = [s for s in _all_steps() if str(s.get("uses", "")).startswith("actions/checkout@")]
        assert len(cos) == 1
        w = cos[0]["with"]
        assert w["persist-credentials"] is False
        assert w["ref"] == "${{ github.job_workflow_sha }}"

    def test_no_pull_request_ref_in_any_step_or_checkout(self):
        for p in (CALLER, REUSABLE):
            text = open(p).read()
            code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
            assert not re.search(r"github\.event\.pull_request\.head\.(ref|repo)", code)
            assert "merge_commit_sha" not in code and "refs/pull" not in code

    def test_run_steps_read_no_pull_request_path(self):
        for s in _all_steps():
            run = s.get("run", "")
            assert "github.event" not in run and "${{" not in run
            assert "pull" not in run.replace("provenance", "")

    def test_only_pinned_workspace_commits_are_fetched(self, ws):
        fetched = []

        class Spy(LocalFetcher):
            def fetch(self, sha, dest):
                fetched.append(sha)
                super().fetch(sha, dest)
        api = FakeApi(ws, **good(ws))
        prc.run_check(repo="o/r", pr=1, head_sha="h" * 40, workspace_repo=WS, api=api, fetcher=Spy(ws))
        assert fetched == [ws["main"]]


class TestWorkflowPermissionsAndToken:
    def test_permissions_are_read_only(self):
        for p in (CALLER, REUSABLE):
            assert load(p)["permissions"] == {"contents": "read", "pull-requests": "read"}

    def test_job_declares_environment(self):
        assert load(REUSABLE)["jobs"]["provenance-ready"]["environment"] == "provenance-ready"

    def test_token_reaches_steps_only_through_env(self):
        for s in _all_steps():
            assert "app-token" not in s.get("run", "") and "WS_TOKEN" not in s.get("run", "")
        step = _all_steps()[-1]
        assert step["env"]["WS_TOKEN"] == "${{ steps.app-token.outputs.token }}"

    def test_token_is_app_installation_token_limited_to_contents_read(self):
        s = [x for x in _all_steps() if x.get("id") == "app-token"][0]
        assert s["uses"].startswith("actions/create-github-app-token@")
        assert re.search(r"@[0-9a-f]{40}( |$)", s["uses"])
        assert s["with"]["permission-contents"] == "read"
        assert [k for k in s["with"] if k.startswith("permission-")] == ["permission-contents"]
        assert s["with"]["repositories"]

    def test_scripts_come_from_workflow_commit_not_base_or_head(self):
        text = open(REUSABLE).read()
        assert "job_workflow_sha" in text
        assert "base.ref" not in text and "base.sha" not in text

    def test_token_not_in_a_checkout_or_written_to_disk(self):
        src = open(os.path.join(ROOT, "scripts", "foundry_ready_pin_check.py")).read()
        assert ".git/config" not in src and "extraheader" in src
        for s in _all_steps():
            if str(s.get("uses", "")).startswith("actions/checkout@"):
                assert "token" not in s["with"]

    def test_all_actions_pinned_to_commit_sha(self):
        for s in _all_steps():
            if "uses" in s:
                assert re.search(r"@[0-9a-f]{40}$", s["uses"].split(" ")[0]), s["uses"]

    def test_job_has_a_timeout(self):
        assert load(REUSABLE)["jobs"]["provenance-ready"]["timeout-minutes"] <= 5


class TestReusableAndUniqueName:
    def test_workflow_call_trigger(self):
        assert "workflow_call" in triggers(load(REUSABLE))

    def test_repository_uses_its_own_reusable_workflow(self):
        assert load(CALLER)["jobs"]["provenance-ready"]["uses"].endswith("provenance-ready-reusable.yml")

    def test_job_name_unique_across_workflows(self):
        found = []
        for fn in sorted(os.listdir(WF_DIR)):
            if not fn.endswith(".yml"):
                continue
            for jid, job in (load(os.path.join(WF_DIR, fn)).get("jobs") or {}).items():
                if "provenance-ready" in (jid, job.get("name")):
                    found.append((fn, jid))
        assert sorted(found) == [("provenance-ready-reusable.yml", "provenance-ready"),
                                 ("provenance-ready.yml", "provenance-ready")]

    def test_lane_rule_agrees_with_spec_link_base(self):
        """Drift guard: both rules see a `Spec:` line on the same bodies (spec-link-base greps `^Spec: .+`)."""
        spec_link = re.compile(r"^Spec: .+", re.M)
        bodies = [f"Spec: {SPEC_A}\n", "text\nSpec: specs/x.md", "no trailer", f" Spec: {SPEC_A}",
                  f"inline Spec: {SPEC_A}", "Spec: \n", "Spec:specs/x.md",
                  "Spec: TBD", "Spec: docs/readme.md", "Spec: ./specs/x.md",
                  "Spec: \r\n", "a\r\nSpec: \r\nb", "Spec: \x0bTBD", "Spec: \u2028x", "Spec: \x85x",
                  "Spec: \x0cx", "x\rSpec: specs/x.md", "Spec\x00: specs/x.md", "\x00Spec: specs/x.md",
                  "Spec: specs/x.md\r\n"]
        for b in bodies:
            # A stand-in for .github/workflows/btb-gates-base.yml: the body is read with bash `$(gh pr view ...)`,
            # which drops NUL bytes, then `grep -qE '^Spec: .+'`. Change this test if either step changes.
            assert bool(prc.spec_lines(b)) == bool(spec_link.search(b.replace("\x00", ""))), repr(b)


class TestTrailerAndRefCharacters:
    """Second security review: control characters in a Spec line or a marker spec_ref."""

    def test_crlf_body_keeps_the_value(self):
        assert prc.spec_lines("intro\r\nSpec: specs/a.md\r\nmore\r\n") == ["specs/a.md"]

    def test_crlf_empty_value_still_counts_and_fails(self):
        assert prc.spec_lines("Spec: \r\n") == [""]
        assert not prc._normalized_spec_ref("")

    def test_nul_bytes_are_dropped_like_bash(self):
        assert prc.spec_lines("Spec\x00: TBD\n") == ["TBD"]
        assert prc.spec_lines("\x00Spec: specs/a.md") == ["specs/a.md"]

    def test_spec_ref_with_control_character_is_not_normalized(self):
        for ref in ["specs/a\n::error::x.md", "specs/a\r.md", "specs/a\x1b.md", "specs/a\u2028.md"]:
            assert not prc._normalized_spec_ref(ref), repr(ref)

    def test_plain_spec_ref_is_normalized(self):
        assert prc._normalized_spec_ref("specs/features/foundry/x-y/feat-x_1.2.md")


class TestReviewFixes:
    """Security-review fixes: previous_filename, missing changed_files, fetcher environment."""

    def _api(self, monkeypatch, pr_json, files_json):
        import json
        api = prc.GitHubApi("g", "w")

        def fake_get(path, token, step, accept=""):
            return json.dumps(files_json if "/files" in path else pr_json).encode()
        monkeypatch.setattr(api, "_get", fake_get)
        return api

    def test_renamed_away_marker_counts_as_touched(self, monkeypatch):
        api = self._api(monkeypatch, {"changed_files": 1},
                        [{"filename": "moved.yaml", "previous_filename": prc.MARKER_PATH}])
        total, files = api.pr_files("o/r", 1)
        assert prc.MARKER_PATH in files and total <= len(files)

    def test_missing_changed_files_fails_closed(self, monkeypatch):
        api = self._api(monkeypatch, {"body": "x"}, [{"filename": "a"}])
        with pytest.raises(prc.ApiError):
            api.pr_files("o/r", 1)

    def test_truncation_still_detected_with_renames(self, monkeypatch):
        api = self._api(monkeypatch, {"changed_files": 5},
                        [{"filename": "b", "previous_filename": "a"}])
        total, files = api.pr_files("o/r", 1)
        assert total > len(files)

    def _spy(self, monkeypatch, ws, tmp_path):
        calls = []
        real = subprocess.run

        def spy(cmd, **kw):
            calls.append((cmd, kw.get("env") or {}))
            return real(cmd, **kw)
        monkeypatch.setattr(prc.subprocess, "run", spy)
        return calls

    def test_production_fetcher_does_not_widen_file_protocol(self, ws, tmp_path, monkeypatch):
        calls = self._spy(monkeypatch, ws, tmp_path)
        try:
            prc.GitFetcher(ws["dir"], TOKEN).fetch(ws["main"], str(tmp_path / "d"))
        except prc.ApiError:
            pass
        assert calls and not any("protocol.file.allow=always" in c for cmd, _e in calls for c in cmd)

    def test_fetcher_strips_git_trace_variables(self, ws, tmp_path, monkeypatch):
        for k in ("GIT_TRACE", "GIT_TRACE_CURL", "GIT_TRACE_PACKET", "GIT_CURL_VERBOSE"):
            monkeypatch.setenv(k, "1")
        calls = self._spy(monkeypatch, ws, tmp_path)
        try:
            prc.GitFetcher(ws["dir"], TOKEN).fetch(ws["main"], str(tmp_path / "d"))
        except prc.ApiError:
            pass
        assert calls
        for _cmd, env in calls:
            assert not [k for k in env if k.startswith("GIT_TRACE") or k == "GIT_CURL_VERBOSE"]

    def test_install_step_pins_pyyaml_with_hashes(self):
        run = next(s["run"] for s in _all_steps() if "pip" in str(s.get("run", "")))
        assert "--require-hashes" in run and "PyYAML==6.0.3" in run
        assert len(re.findall(r"--hash=sha256:[0-9a-f]{64}", run)) >= 2

    def test_docs_state_residuals(self):
        text = open(os.path.join(ROOT, "docs", "merge-floor.md"), encoding="utf-8").read()
        assert "same-named check" in text and ".github/workflows/**" in text
        assert "fork barrier" not in text
