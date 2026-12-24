"""done-when (feat-foundry-merge-gate-done-when-check, AC-DWC-1..14).

Drives scripts/foundry_done_when_check.py: the plan step over a throwaway git "workspace" repository with
a fake GitHub API, the run step over real throwaway checkouts (real pytest, real shell commands), and the
workflow file parsed as data. Assertions are on computed results, never on the text of the code.
"""
import glob
import json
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

import foundry_done_when_check as dwc  # noqa: E402
import foundry_ready_pin_check as prc  # noqa: E402

WF_DIR = os.path.join(ROOT, ".github", "workflows")
WF = os.path.join(WF_DIR, "done-when.yml")
WS = "owner/ws"
SPEC_A = "specs/features/p/a/feat-a.md"
SPEC_B = "specs/features/p/b/feat-b.md"
PRE = "1" * 40
BASE = "2" * 40


@pytest.fixture(autouse=True)
def _python3_with_pytest(monkeypatch):
    """Locators run `python3 -m pytest`: make the interpreter that runs this suite the first `python3`."""
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ.get("PATH", ""))


def git(d, *args):
    return subprocess.run(["git", "-C", d, *args], capture_output=True, text=True, check=True).stdout.strip()


def cp(ac, surface="test:tests/test_x.py", locator="tests/test_x.py", op="count_gte", value=1,
       baseline="pre-change"):
    return {"ac_id": ac, "surface": surface, "locator": locator,
            "expect": {"op": op, "value": value, "baseline": baseline}}


def write_atom(d, spec_rel, done_when, checkpoints=(), raw=None):
    spec = os.path.join(d, spec_rel)
    os.makedirs(os.path.dirname(spec), exist_ok=True)
    with open(spec, "w") as f:
        f.write("# X\n")
    path = os.path.join(os.path.dirname(spec), "acceptance-contract.yaml")
    with open(path, "w") as f:
        f.write(raw if raw is not None else yaml.safe_dump(
            {"spec_ref": spec_rel, "done_when": done_when, "checkpoints": list(checkpoints)}))


def make_ws(tmp_path, atoms):
    """atoms: {spec_rel: (done_when, checkpoints) | raw-yaml-str | None (no contract)}"""
    d = str(tmp_path / "workspace")
    os.makedirs(d)
    git(d, "init", "-q", "-b", "main")
    git(d, "config", "user.email", "t@t")
    git(d, "config", "user.name", "t")
    for rel, val in atoms.items():
        if val is None:
            os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
            open(os.path.join(d, rel), "w").write("# X\n")
        elif isinstance(val, str):
            write_atom(d, rel, [], raw=val)
        else:
            write_atom(d, rel, val[0], val[1])
    git(d, "add", "-A")
    git(d, "commit", "-q", "-m", "m")
    return {"dir": d, "main": git(d, "rev-parse", "HEAD")}


class FakeApi:
    def __init__(self, body="", files=("src/a.py",), marker=None, fail=None, status="behind"):
        self.body, self.files, self.marker, self.fail, self.status = body, list(files), marker, fail, status
        self.marker_refs = []

    def _boom(self, step):
        if self.fail == step:
            raise prc.ApiError(step)

    def pr_body(self, repo, pr):
        self._boom("read pull request")
        return self.body

    def pr_files(self, repo, pr):
        self._boom("read changed files")
        return len(self.files), self.files

    def get_marker(self, repo, sha):
        self._boom("read marker")
        self.marker_refs.append(sha)
        return self.marker

    def default_branch(self, ws):
        return "main"

    def compare_status(self, ws, base, sha):
        self._boom("compare pinned commit")
        if self.status == "notfound":
            raise prc.NotFound("compare pinned commit")
        return self.status

    def pr_shas(self, repo, pr):
        self._boom("read merge base")
        return PRE, BASE


class LocalFetcher:
    def __init__(self, ws):
        self.ws = ws

    def fetch(self, sha, dest):
        shutil.rmtree(dest, ignore_errors=True)
        subprocess.run(["git", "clone", "-q", self.ws["dir"], dest], check=True, capture_output=True)
        subprocess.run(["git", "-C", dest, "checkout", "-q", "--detach", sha], check=True, capture_output=True)


def marker(entries, repo="ws"):
    return yaml.safe_dump({"authorizations": [
        {"spec_ref": r, "foundry_authorized_against": f"{repo}@{s}"} for r, s in entries]}).encode()


def body_for(*specs):
    return "Summary\n\n" + "\n".join(f"Spec: {s}" for s in specs) + "\n"


def plan(ws, **kw):
    api = FakeApi(**kw)
    return dwc.plan_check(repo="owner/code", pr=7, head_sha="h" * 40, workspace_repo=WS, api=api,
                          fetcher=LocalFetcher(ws)), api


def simple_ws(tmp_path, done_when, checkpoints=()):
    ws = make_ws(tmp_path, {SPEC_A: (done_when, checkpoints)})
    return ws, dict(body=body_for(SPEC_A), marker=marker([(SPEC_A, ws["main"])]))


def plan_dict(locators, checkpoint=None):
    items = [{"locator": loc, "checkpoint": (checkpoint or {}).get(loc)} for loc in locators]
    return {"version": 1, "status": "success", "reason": "applicable", "entries": [], "locators": items,
            "pre_change_sha": PRE, "baseline_sha": BASE}


def checkout(tmp_path, files=None, name="pr"):
    d = str(tmp_path / name)
    os.makedirs(d, exist_ok=True)
    for rel, text in (files or {}).items():
        p = os.path.join(d, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
    return d


def execute(locators, root, **kw):
    return dwc.execute(plan_dict(locators), root, **kw)


def load():
    with open(WF) as f:
        return yaml.safe_load(f)


def triggers(wf):
    return wf.get("on", wf.get(True))


def step_texts(job):
    return json.dumps(job)


PASS_TESTS = "def test_a():\n    assert True\n\ndef test_b():\n    assert True\n"


# --------------------------------------------------------------------------- #
class TestReportsOneCheckAlwaysConcludes:
    def test_triggers_cover_open_reopen_edit_and_new_head(self):
        t = triggers(load())["pull_request_target"]
        assert {"opened", "reopened", "synchronize", "edited"} <= set(t["types"])
        assert t["branches"] == ["main", "release/**"]

    def test_final_job_is_named_done_when_and_always_runs(self):
        job = load()["jobs"]["done-when"]
        assert job["name"] == "done-when"
        assert job["if"].strip() == "always()"
        assert set(job["needs"]) == {"plan", "run"}

    def test_no_path_filter_cancel_or_skip_condition(self):
        wf = load()
        assert "paths" not in triggers(wf)["pull_request_target"]
        assert "paths-ignore" not in triggers(wf)["pull_request_target"]
        assert "concurrency" not in wf and all("concurrency" not in j for j in wf["jobs"].values())
        assert "if" not in wf["jobs"]["plan"] and "if" not in wf["jobs"]["run"]

    @pytest.mark.parametrize("plan_r,run_r,code", [
        ("success", "success", 0), ("success", "failure", 1), ("failure", "skipped", 1),
        ("success", "skipped", 1), ("cancelled", "cancelled", 1), ("success", "cancelled", 1)])
    def test_verdict_step_concludes_success_or_failure_only(self, plan_r, run_r, code):
        script = load()["jobs"]["done-when"]["steps"][0]["run"]
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                           env={"PATH": os.environ["PATH"], "PLAN_RESULT": plan_r, "RUN_RESULT": run_r})
        assert r.returncode == code

    def test_script_exit_code_matches_conclusion(self, tmp_path):
        out = tmp_path / "plan.json"
        env = {"PLAN_OUT": str(out)}  # every other input absent -> failure, never an exception or a pass
        assert dwc.main(["plan"], env) == 1
        assert json.load(open(out))["status"] == "failure"
        assert dwc.main(["bogus"], {}) == 2

    def test_unexpected_exception_in_plan_is_failure(self, tmp_path):
        ws, kw = simple_ws(tmp_path, ["file:x"])

        class Boom(FakeApi):
            def pr_body(self, repo, pr):
                raise RuntimeError("x")
        res = dwc.plan_check(repo="o/c", pr=1, head_sha="h" * 40, workspace_repo=WS, api=Boom(**kw),
                             fetcher=LocalFetcher(ws))
        assert res["status"] == "failure" and "internal error" in res["reason"]


class TestNotApplicable:
    def test_no_trailer_no_marker_is_not_applicable_success(self, tmp_path):
        ws = make_ws(tmp_path, {SPEC_A: (["file:x"], [])})
        res, _ = plan(ws)
        assert (res["status"], res["reason"]) == ("success", "not applicable")

    def test_marker_in_head_makes_it_applicable_without_a_trailer(self, tmp_path):
        ws, kw = simple_ws(tmp_path, ["file:x"])
        kw["body"] = "no trailer"
        res, api = plan(ws, **kw)
        assert res["reason"] == "applicable" and api.marker_refs == ["h" * 40]

    def test_changing_the_marker_makes_it_applicable_and_a_deleted_marker_fails(self, tmp_path):
        ws = make_ws(tmp_path, {SPEC_A: (["file:x"], [])})
        res, _ = plan(ws, files=[".foundry/build-provenance.yaml"])
        assert res["status"] == "failure" and res["reason"] == "marker missing"

    def test_charter_trailer_is_not_applicable(self, tmp_path):
        ws, kw = simple_ws(tmp_path, ["file:x"])
        kw["body"] = body_for("specs/charters/2026-01-01-x.md")
        res, _ = plan(ws, **kw)
        assert (res["status"], res["reason"]) == ("success", "not applicable")

    def test_indented_trailer_is_not_a_trailer(self, tmp_path):
        ws = make_ws(tmp_path, {SPEC_A: (["file:x"], [])})
        res, _ = plan(ws, body=f"  Spec: {SPEC_A}\n")
        assert res["reason"] == "not applicable"

    def test_failures_are_never_reported_as_not_applicable(self, tmp_path):
        ws = make_ws(tmp_path, {SPEC_A: (["file:x"], [])})
        res, _ = plan(ws, fail="read pull request")
        assert res["status"] == "failure" and res["reason"] != "not applicable"
        out = tmp_path / "p.json"
        env = {"GH_TOKEN": "g", "REPO": "o/c", "HEAD_REPO": "o/c", "PR_NUMBER": "1", "HEAD_SHA": "h" * 40,
               "WORKSPACE_REPO": WS, "PLAN_OUT": str(out)}  # WS_TOKEN absent
        assert dwc.main(["plan"], env) == 1
        assert json.load(open(out))["reason"] == "api failure: read token absent"

    def test_run_step_reports_not_applicable_success(self, tmp_path):
        p = tmp_path / "plan.json"
        p.write_text(json.dumps({"version": 1, "status": "success", "reason": "not applicable"}))
        assert dwc.main(["run"], {"PLAN_FILE": str(p), "CHECKOUT": str(tmp_path)}) == 0


class TestContractFromPinnedCommit:
    def test_locators_come_from_the_pinned_contract(self, tmp_path):
        ws, kw = simple_ws(tmp_path, ["test:tests/t.py", "cli:true"])
        res, _ = plan(ws, **kw)
        assert [i["locator"] for i in res["locators"]] == ["test:tests/t.py", "cli:true"]
        assert (res["pre_change_sha"], res["baseline_sha"]) == (PRE, BASE)

    def test_a_later_shortened_contract_cannot_shorten_the_list(self, tmp_path):
        ws, kw = simple_ws(tmp_path, ["test:tests/t.py", "test:tests/deleted.py"])
        write_atom(ws["dir"], SPEC_A, ["test:tests/t.py"])  # the workspace moves on; the pin does not
        git(ws["dir"], "commit", "-qam", "shorter")
        res, _ = plan(ws, **kw)
        assert [i["locator"] for i in res["locators"]] == ["test:tests/t.py", "test:tests/deleted.py"]

    def test_union_over_every_marker_entry(self, tmp_path):
        ws = make_ws(tmp_path, {SPEC_A: (["cli:a", "cli:shared"], []), SPEC_B: (["cli:b", "cli:shared"], [])})
        res, _ = plan(ws, body=body_for(SPEC_A), marker=marker([(SPEC_A, ws["main"]), (SPEC_B, ws["main"])]))
        assert [i["locator"] for i in res["locators"]] == ["cli:a", "cli:shared", "cli:b"]

    def test_named_spec_must_be_an_entry(self, tmp_path):
        ws, kw = simple_ws(tmp_path, ["cli:true"])
        kw["body"] = body_for(SPEC_B)
        res, _ = plan(ws, **kw)
        assert res["status"] == "failure" and res["reason"] == "named spec not pinned"

    @pytest.mark.parametrize("val,why", [(None, "contract missing"), ("{[ not yaml", "contract invalid"),
                                         ("- a list\n", "contract invalid"),
                                         ("done_when: nope\n", "contract invalid")])
    def test_missing_or_invalid_contract_fails_naming_the_step(self, tmp_path, val, why):
        ws = make_ws(tmp_path, {SPEC_A: val})
        if val is None:
            os.remove(os.path.join(ws["dir"], os.path.dirname(SPEC_A), "acceptance-contract.yaml")) \
                if os.path.exists(os.path.join(ws["dir"], os.path.dirname(SPEC_A), "acceptance-contract.yaml")) else None
            git(ws["dir"], "add", "-A")
            git(ws["dir"], "commit", "-qm", "x", "--allow-empty")
            ws["main"] = git(ws["dir"], "rev-parse", "HEAD")
        res, _ = plan(ws, body=body_for(SPEC_A), marker=marker([(SPEC_A, ws["main"])]))
        assert res["status"] == "failure" and res["reason"].startswith(why)

    @pytest.mark.parametrize("mk,why", [
        (None, "marker missing"), (b"{[ nope", "marker not valid yaml"), (b"authorizations: []\n", "marker empty")])
    def test_missing_or_bad_marker_fails(self, tmp_path, mk, why):
        ws = make_ws(tmp_path, {SPEC_A: (["cli:true"], [])})
        res, _ = plan(ws, body=body_for(SPEC_A), marker=mk)
        assert res["status"] == "failure" and res["reason"] == why

    def test_foreign_and_unreachable_pins_fail(self, tmp_path):
        ws, kw = simple_ws(tmp_path, ["cli:true"])
        res, _ = plan(ws, body=kw["body"], marker=marker([(SPEC_A, ws["main"])], repo="other"))
        assert res["reason"] == "foreign pin"
        res, _ = plan(ws, status="diverged", **kw)
        assert res["reason"] == "unknown or unreachable pin"
        res, _ = plan(ws, status="notfound", **kw)
        assert res["reason"] == "unknown or unreachable pin"

    @pytest.mark.parametrize("step", ["read pull request", "read changed files", "read marker",
                                      "compare pinned commit", "read merge base"])
    def test_api_failure_names_the_step(self, tmp_path, step):
        ws, kw = simple_ws(tmp_path, ["cli:true"])
        res, _ = plan(ws, fail=step, **kw)
        assert res["status"] == "failure" and res["reason"] == f"api failure: {step}"


class TestLocatorGrammar:
    def test_empty_union_fails(self, tmp_path):
        ws, kw = simple_ws(tmp_path, [])
        res, _ = plan(ws, **kw)
        assert res["status"] == "failure" and res["reason"] == "no locators"

    @pytest.mark.parametrize("bad", ["lint:x", "x", "test:", "TEST:x"])
    def test_unknown_kind_fails_and_names_the_locator(self, tmp_path, bad):
        ws, kw = simple_ws(tmp_path, ["cli:true", bad])
        res, _ = plan(ws, **kw)
        assert res["status"] == "failure" and res["reason"] == f"invalid locator: {bad}"

    def test_non_string_locator_fails(self, tmp_path):
        ws, kw = simple_ws(tmp_path, [{"a": 1}])
        res, _ = plan(ws, **kw)
        assert res["status"] == "failure" and res["reason"].startswith("invalid locator")

    def test_checkpoint_without_definition_is_unknown_checkpoint(self, tmp_path):
        ws, kw = simple_ws(tmp_path, ["checkpoint:AC-X-9"], [cp("AC-X-1")])
        res, _ = plan(ws, **kw)
        assert res["status"] == "failure" and res["reason"] == "unknown checkpoint: checkpoint:AC-X-9"

    def test_known_checkpoint_definition_travels_in_the_plan(self, tmp_path):
        ws, kw = simple_ws(tmp_path, ["checkpoint:AC-X-1"], [cp("AC-X-1", value=3)])
        res, _ = plan(ws, **kw)
        assert res["status"] == "success"
        assert res["locators"][0]["checkpoint"]["expect"]["value"] == 3

    def test_control_characters_in_a_locator_never_reach_the_reason(self, tmp_path):
        ws, kw = simple_ws(tmp_path, ["bad\n::error::x"])
        res, _ = plan(ws, **kw)
        assert "\n" not in res["reason"] and "\x1b" not in res["reason"]

    def test_run_step_rejects_a_malformed_plan(self, tmp_path):
        for bad in ({}, {"version": 1, "status": "success", "reason": "applicable", "locators": []},
                    {"version": 1, "status": "success", "reason": "applicable",
                     "locators": [{"locator": "lint:x"}], "pre_change_sha": PRE, "baseline_sha": BASE},
                    {"version": 1, "status": "success", "reason": "applicable",
                     "locators": [{"locator": "cli:true"}], "pre_change_sha": "nope", "baseline_sha": BASE}):
            p = tmp_path / "p.json"
            p.write_text(json.dumps(bad))
            assert dwc.main(["run"], {"PLAN_FILE": str(p), "CHECKOUT": str(tmp_path)}) == 1
        assert dwc.main(["run"], {"PLAN_FILE": str(tmp_path / "absent"), "CHECKOUT": str(tmp_path)}) == 1


class TestTestLocator:
    def run_tests(self, tmp_path, src, locator="test:tests/test_x.py"):
        root = checkout(tmp_path, {"tests/test_x.py": src})
        return execute([locator], root)[0]

    def test_passing_tests_are_met(self, tmp_path):
        o = self.run_tests(tmp_path, PASS_TESTS)
        assert o.met and o.exit_code == 0

    def test_failing_test_is_not_met(self, tmp_path):
        o = self.run_tests(tmp_path, PASS_TESTS + "def test_c():\n    assert False\n")
        assert not o.met and o.exit_code == 1

    def test_only_skipped_is_not_met(self, tmp_path):
        src = "import pytest\n@pytest.mark.skip\ndef test_a():\n    pass\n"
        o = self.run_tests(tmp_path, src)
        assert not o.met and o.exit_code == 0 and o.reason == "no passed test"

    def test_only_xfail_is_not_met(self, tmp_path):
        src = "import pytest\n@pytest.mark.xfail\ndef test_a():\n    assert False\n"
        assert not self.run_tests(tmp_path, src).met

    def test_no_tests_collected_exit_5_is_not_met(self, tmp_path):
        o = self.run_tests(tmp_path, "x = 1\n")
        assert not o.met and o.exit_code == 5

    def test_name_selector_runs_only_that_test(self, tmp_path):
        src = PASS_TESTS + "def test_bad():\n    assert False\n"
        assert self.run_tests(tmp_path, src, "test:tests/test_x.py::test_a").met
        assert not self.run_tests(tmp_path, src, "test:tests/test_x.py::test_bad").met

    def test_path_outside_the_checkout_is_refused(self, tmp_path):
        o = self.run_tests(tmp_path, PASS_TESTS, "test:../x.py")
        assert not o.met and o.exit_code is None


class TestCliLocator:
    def test_exit_zero_is_met_and_nonzero_is_not(self, tmp_path):
        root = checkout(tmp_path)
        ok, bad = execute(["cli:true", "cli:exit 3"], root)
        assert ok.met and ok.exit_code == 0
        assert not bad.met and bad.exit_code == 3

    def test_runs_in_the_pull_request_checkout(self, tmp_path):
        root = checkout(tmp_path, {"marker.txt": "hello"})
        assert execute(["cli:test -s marker.txt"], root)[0].met

    def test_checkout_variables_are_defined_and_others_are_not(self, tmp_path):
        root = checkout(tmp_path)
        a, b = execute([f'cli:test "$PRE_CHANGE_SHA" = {PRE} && test "$BASELINE_SHA" = {BASE}',
                        "cli:echo $UNDEFINED_VARIABLE_XYZ"], root)
        assert a.met
        assert not b.met

    def test_tokens_are_not_in_the_locator_environment(self, tmp_path, monkeypatch):
        for k in ("GITHUB_TOKEN", "GH_TOKEN", "WS_TOKEN"):
            monkeypatch.setenv(k, "sentinel-value")
        root = checkout(tmp_path)
        assert execute(['cli:test -z "${GITHUB_TOKEN-}${GH_TOKEN-}${WS_TOKEN-}"'], root)[0].met


class TestFileLocator:
    def test_non_empty_regular_file_is_met(self, tmp_path):
        root = checkout(tmp_path, {"a/b.txt": "x"})
        assert execute(["file:a/b.txt"], root)[0].met

    def test_empty_missing_and_directory_are_not_met(self, tmp_path):
        root = checkout(tmp_path, {"empty.txt": ""})
        os.makedirs(os.path.join(root, "dir"))
        assert [o.met for o in execute(["file:empty.txt", "file:nope.txt", "file:dir"], root)] == [False] * 3

    def test_symlink_to_a_file_outside_is_not_met(self, tmp_path):
        outside = tmp_path / "outside.txt"
        outside.write_text("secret")
        root = checkout(tmp_path)
        os.symlink(str(outside), os.path.join(root, "link.txt"))
        assert not execute(["file:link.txt"], root)[0].met

    def test_symlink_to_a_file_inside_is_met(self, tmp_path):
        root = checkout(tmp_path, {"real.txt": "x"})
        os.symlink("real.txt", os.path.join(root, "link.txt"))
        assert execute(["file:link.txt"], root)[0].met

    def test_symlink_to_an_empty_file_is_not_met(self, tmp_path):
        root = checkout(tmp_path, {"real.txt": ""})
        os.symlink("real.txt", os.path.join(root, "link.txt"))
        assert not execute(["file:link.txt"], root)[0].met

    def test_dot_dot_path_is_not_met(self, tmp_path):
        (tmp_path / "up.txt").write_text("x")
        root = checkout(tmp_path)
        assert not execute(["file:../up.txt"], root)[0].met


class TestCheckpointLocator:
    def run_cp(self, tmp_path, checkpoint, files=None, **kw):
        root = checkout(tmp_path, files if files is not None else {"tests/test_x.py": PASS_TESTS})
        loc = f"checkpoint:{checkpoint['ac_id']}"
        return dwc.execute(plan_dict([loc], {loc: checkpoint}), root, **kw)[0]

    def test_count_gte_met_when_enough_tests_pass(self, tmp_path):
        assert self.run_cp(tmp_path, cp("AC-1", value=2)).met

    def test_count_gte_not_met_when_too_few_pass(self, tmp_path):
        o = self.run_cp(tmp_path, cp("AC-1", value=3))
        assert not o.met and "below 3" in o.reason

    def test_unknown_operator_is_unsupported_expect(self, tmp_path):
        o = self.run_cp(tmp_path, cp("AC-1", op="matches", value="x"))
        assert not o.met and o.reason == "unsupported expect"

    def test_non_integer_value_is_unsupported_expect(self, tmp_path):
        assert self.run_cp(tmp_path, cp("AC-1", value="2")).reason == "unsupported expect"

    @pytest.mark.parametrize("surface", ["ui:x", "api:x", "mcp:x", ""])
    def test_other_surfaces_are_unsupported(self, tmp_path, surface):
        o = self.run_cp(tmp_path, cp("AC-1", surface=surface))
        assert not o.met and o.reason == "unsupported surface"

    def test_baseline_is_measured_at_the_pre_change_tree(self, tmp_path):
        base = checkout(tmp_path, {"tests/test_x.py": "def test_a():\n    assert True\n"}, name="base")
        o = self.run_cp(tmp_path, cp("AC-1", value=2), baseline_root=base)
        assert o.met and o.baseline == "1"

    def test_baseline_unavailable_is_recorded_not_guessed(self, tmp_path):
        assert self.run_cp(tmp_path, cp("AC-1", value=2)).baseline == "unavailable"

    def test_baseline_is_not_measured_when_the_checkpoint_has_none(self, tmp_path):
        base = checkout(tmp_path, {}, name="base")
        assert self.run_cp(tmp_path, cp("AC-1", baseline=None), baseline_root=base).baseline == ""

    def test_cli_surface_counts_passed_tests_from_output(self, tmp_path):
        c = cp("AC-1", surface="cli:python3 -m pytest tests/ -q", locator="python3 -m pytest tests/ -q", value=2)
        assert self.run_cp(tmp_path, c).met

    def test_file_surface(self, tmp_path):
        c = cp("AC-1", surface="file:a.txt", locator="a.txt", value=1)
        assert self.run_cp(tmp_path, c, files={"a.txt": "x"}).met
        assert not self.run_cp(tmp_path, c, files={"a.txt": ""}).met


class TestAggregateVerdict:
    def test_all_met_is_success(self, tmp_path):
        root = checkout(tmp_path, {"f": "x"})
        assert dwc.verdict(execute(["cli:true", "file:f"], root)) == "success"

    def test_one_unmet_fails_and_the_rest_still_run(self, tmp_path):
        root = checkout(tmp_path, {"f": "x"})
        out = execute(["cli:false", "file:f", "cli:true"], root)
        assert [o.met for o in out] == [False, True, True]
        assert dwc.verdict(out) == "failure"

    def test_empty_outcome_list_is_failure(self):
        assert dwc.verdict([]) == "failure"

    def test_run_step_exit_code_follows_the_verdict(self, tmp_path):
        root = checkout(tmp_path)
        for locs, code in ((["cli:true"], 0), (["cli:true", "cli:false"], 1)):
            p = tmp_path / "plan.json"
            p.write_text(json.dumps(plan_dict(locs)))
            subprocess.run(["git", "init", "-q", root], check=True)
            assert dwc.main(["run"], {"PLAN_FILE": str(p), "CHECKOUT": root}) == code

    def test_failed_plan_makes_the_run_step_fail(self, tmp_path):
        p = tmp_path / "plan.json"
        p.write_text(json.dumps({"version": 1, "status": "failure", "reason": "marker missing"}))
        assert dwc.main(["run"], {"PLAN_FILE": str(p), "CHECKOUT": str(tmp_path)}) == 1


class TestTimeouts:
    def test_a_slow_locator_is_killed_and_the_next_one_runs(self, tmp_path):
        root = checkout(tmp_path)
        out = execute(["cli:sleep 30", "cli:true"], root, timeout=1)
        assert out[0].reason == "timeout" and not out[0].met and out[0].exit_code is None
        assert out[1].met

    def test_the_kill_reaches_child_processes(self, tmp_path):
        root = checkout(tmp_path)
        flag = tmp_path / "late.txt"
        execute([f"cli:(sleep 2; echo x > {flag}) & sleep 30"], root, timeout=1)
        import time
        time.sleep(3)
        assert not flag.exists()

    def test_exhausted_budget_marks_the_rest_not_met(self, tmp_path):
        root = checkout(tmp_path)
        ticks = iter([0, 0, 100, 100, 100, 100])
        out = execute(["cli:true", "cli:true", "cli:true"], root, budget=50, clock=lambda: next(ticks))
        assert [o.met for o in out] == [True, False, False]
        assert [o.reason for o in out[1:]] == ["job budget exhausted"] * 2
        assert dwc.verdict(out) == "failure"

    def test_limits_match_the_spec(self):
        assert dwc.LOCATOR_TIMEOUT == 15 * 60 and dwc.JOB_BUDGET == 45 * 60
        run_timeout = load()["jobs"]["run"]["timeout-minutes"]
        assert dwc.JOB_BUDGET < run_timeout * 60


class TestJobSummaryAndRedaction:
    def test_summary_lists_kind_status_exit_code_duration_and_tail(self, tmp_path):
        root = checkout(tmp_path)
        out = execute(["cli:echo hello; exit 4"], root)
        text = dwc.render_summary(plan_dict(["cli:x"]), out)
        assert "### cli:" in text and "status not met" in text and "exit code 4" in text
        assert re.search(r"\d+\.\ds", text) and "hello" in text

    def test_only_the_last_40_lines_are_kept(self, tmp_path):
        root = checkout(tmp_path)
        out = execute(["cli:for i in $(seq 1 100); do echo line$i; done"], root)
        assert len(out[0].tail) == 40
        assert out[0].tail[0] == "line61" and out[0].tail[-1] == "line100"

    @pytest.mark.parametrize("secret", [
        "ghp_" + "a" * 36, "gho_" + "b" * 36, "ghu_" + "c" * 36, "ghs_" + "d" * 36, "ghr_" + "e" * 36,
        "github_pat_" + "F" * 40, "AKIA" + "A" * 16, "ASIA" + "B" * 16, "Bearer abc.def-123",
        "-----BEGIN RSA PRIVATE KEY-----\nMIIBOgIBAAJBAK\nabc\n-----END RSA PRIVATE KEY-----"])
    def test_secret_shapes_are_redacted_before_output_is_written(self, tmp_path, secret):
        root = checkout(tmp_path, {"s.txt": secret})
        out = execute(["cli:cat s.txt"], root)
        text = dwc.render_summary(plan_dict(["cli:x"]), out)
        assert "[REDACTED]" in text
        for frag in re.split(r"\s+", secret):
            if len(frag) > 12 and "BEGIN" not in frag and "END" not in frag:
                assert frag not in text

    def test_summary_file_is_written_and_redacted(self, tmp_path):
        root = checkout(tmp_path, {"s.txt": "tok ghp_" + "z" * 30})
        subprocess.run(["git", "init", "-q", root], check=True)
        p, s = tmp_path / "plan.json", tmp_path / "summary.md"
        p.write_text(json.dumps(plan_dict(["cli:cat s.txt"])))
        assert dwc.main(["run"], {"PLAN_FILE": str(p), "CHECKOUT": root, "GITHUB_STEP_SUMMARY": str(s)}) == 0
        text = s.read_text()
        assert "ghp_" not in text and "[REDACTED]" in text

    def test_output_cannot_close_the_code_fence_or_start_a_workflow_command(self, tmp_path, capsys):
        root = checkout(tmp_path)
        out = execute(["cli:echo '```'; echo '::add-mask::x'"], root)
        assert all("```" not in ln for ln in out[0].tail)
        assert "::add-mask::" not in capsys.readouterr().out


class TestRunnerJobHasNoSecrets:
    def job(self):
        return load()["jobs"]["run"]

    def test_no_secret_or_variable_is_referenced(self):
        txt = step_texts(self.job())
        assert "secrets." not in txt and "vars." not in txt and "environment" not in self.job()

    def test_permissions_are_contents_read_only(self):
        assert self.job()["permissions"] == {"contents": "read"}

    def test_pull_request_checkout_does_not_persist_credentials(self):
        checkouts = [s for s in self.job()["steps"] if str(s.get("uses", "")).startswith("actions/checkout@")]
        assert len(checkouts) == 2
        assert all(s["with"]["persist-credentials"] is False for s in checkouts)

    def test_no_cache_is_restored_or_saved(self):
        for s in self.job()["steps"]:
            assert not str(s.get("uses", "")).startswith("actions/cache")
            assert "cache" not in (s.get("with") or {})

    def test_github_token_is_not_in_any_step_environment(self):
        txt = step_texts(self.job())
        assert "github.token" not in txt and "GITHUB_TOKEN" not in txt and "GH_TOKEN" not in txt

    def test_check_script_runs_from_a_checkout_outside_the_pull_request_checkout(self):
        steps = self.job()["steps"]
        paths = [s["with"]["path"] for s in steps if str(s.get("uses", "")).startswith("actions/checkout@")]
        assert sorted(paths) == ["foundry-scripts", "pr"]
        run = [s for s in steps if "foundry_done_when_check.py" in s.get("run", "")]
        assert len(run) == 1 and run[0]["run"].split()[1].startswith("foundry-scripts/")
        assert run[0]["env"]["CHECKOUT"].endswith("/pr")

    def test_locator_environment_never_carries_a_token(self, monkeypatch):
        monkeypatch.setenv("GITHUB_TOKEN", "x")
        env = dwc._env({"A": "b"})
        assert "GITHUB_TOKEN" not in env and env["A"] == "b"


class TestTokenOnlyInFetchJob:
    def jobs(self):
        return load()["jobs"]

    def test_secrets_are_referenced_only_in_the_plan_job(self):
        for name, job in self.jobs().items():
            assert ("secrets." in step_texts(job)) == (name == "plan"), name

    def test_secrets_come_from_one_environment_and_the_app_token_is_narrow(self):
        plan = self.jobs()["plan"]
        assert plan["environment"] == "done-when"
        mint = [s for s in plan["steps"] if str(s.get("uses", "")).startswith("actions/create-github-app-token@")]
        assert len(mint) == 1
        w = mint[0]["with"]
        assert w["permission-contents"] == "read" and "repositories" in w
        assert len([k for k in w if k.startswith("permission-")]) == 1

    def test_the_token_is_only_in_the_environment_of_the_plan_script_step(self):
        for name, job in self.jobs().items():
            for s in job["steps"]:
                has = "app-token" in json.dumps(s.get("env", {}))
                assert has == (name == "plan" and "plan" in s.get("run", "")
                               and "foundry_done_when_check.py plan" in s["run"]), (name, s.get("name"))

    def test_plan_job_checks_out_nothing_from_the_pull_request(self):
        for s in self.jobs()["plan"]["steps"]:
            if str(s.get("uses", "")).startswith("actions/checkout@"):
                w = s["with"]
                assert "repository" not in w and "pull_request" not in str(w["ref"])
                assert w["ref"] == "${{ github.sha }}" and w["persist-credentials"] is False

    def test_plan_job_runs_only_base_repository_scripts(self):
        for s in self.jobs()["plan"]["steps"]:
            run = s.get("run", "")
            assert "/pr" not in run and "github.workspace" not in run
            assert "python3 -m pip" in run or "foundry-scripts/" in run or not run or "requirements.txt" in run

    def test_only_the_plan_and_the_validated_file_cross_between_jobs_as_an_artifact(self):
        plan, run = self.jobs()["plan"], self.jobs()["run"]
        up = [s for s in plan["steps"] if str(s.get("uses", "")).startswith("actions/upload-artifact@")]
        down = [s for s in run["steps"] if str(s.get("uses", "")).startswith("actions/download-artifact@")]
        assert len(up) == 1 and len(down) == 1
        assert up[0]["with"]["name"] == down[0]["with"]["name"]
        assert up[0]["with"]["path"].endswith("plan.json")
        assert "env" not in up[0]
        assert run["needs"] == "plan"


class TestTriggerReusableUniqueNameFailClosed:
    def test_one_file_pull_request_target_only_with_the_three_jobs(self):
        wf = load()
        assert list(triggers(wf)) == ["pull_request_target"]
        assert list(wf["jobs"]) == ["plan", "run", "done-when"]

    def test_not_a_reusable_workflow(self):
        assert "workflow_call" not in triggers(load())
        for j in load()["jobs"].values():
            assert "uses" not in j

    def test_done_when_name_is_unique_across_every_workflow(self):
        seen = []
        for path in glob.glob(os.path.join(WF_DIR, "*.yml")):
            with open(path) as f:
                wf = yaml.safe_load(f)
            for jid, job in (wf.get("jobs") or {}).items():
                if "done-when" in (jid, (job or {}).get("name")):
                    seen.append((os.path.basename(path), jid))
        assert seen == [("done-when.yml", "done-when")]

    def test_every_action_is_pinned_to_a_full_commit_sha(self):
        for job in load()["jobs"].values():
            for s in job["steps"]:
                if "uses" in s:
                    assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", s["uses"]), s["uses"]

    def test_the_verdict_job_holds_no_secret_and_checks_out_nothing(self):
        job = load()["jobs"]["done-when"]
        txt = step_texts(job)
        assert "secrets." not in txt and "checkout" not in txt and "environment" not in job


# --------------------------------------------------------------------------- #
class TestForkPullRequestsAreRefused:
    def env(self, tmp_path, head_repo="owner/code"):
        e = {"GH_TOKEN": "g", "WS_TOKEN": "w", "REPO": "owner/code", "PR_NUMBER": "7", "HEAD_SHA": "h" * 40,
             "WORKSPACE_REPO": WS, "PLAN_OUT": str(tmp_path / "plan.json")}
        if head_repo is not None:
            e["HEAD_REPO"] = head_repo
        return e

    @pytest.fixture
    def no_reads(self, monkeypatch):
        calls = []

        def boom(*a, **k):
            calls.append(a)
            raise AssertionError("workspace or API read before the fork check")
        monkeypatch.setattr(dwc, "DoneWhenApi", boom)
        monkeypatch.setattr(prc, "GitFetcher", boom)
        return calls

    @pytest.mark.parametrize("head", ["stranger/code", "owner/other", None, ""])
    def test_fork_or_missing_head_repo_fails_before_any_read(self, tmp_path, no_reads, head):
        env = self.env(tmp_path, head)
        assert dwc.main(["plan"], env) == 1
        out = json.load(open(env["PLAN_OUT"]))
        assert out["status"] == "failure" and "fork" in out["reason"] and out["locators"] == []
        assert no_reads == []

    def test_same_repository_pull_request_passes_the_gate(self, tmp_path, monkeypatch):
        reached = []

        def fake_plan_check(**kw):
            reached.append(kw["repo"])
            return dwc._plan(dwc.SUCCESS, "not applicable")
        monkeypatch.setattr(dwc, "plan_check", fake_plan_check)
        monkeypatch.setattr(dwc, "DoneWhenApi", lambda *a, **k: None)
        monkeypatch.setattr(prc, "GitFetcher", lambda *a, **k: None)
        assert dwc.main(["plan"], self.env(tmp_path, "Owner/Code")) == 0
        assert reached == ["owner/code"]

    def test_failed_plan_makes_run_exit_nonzero_and_the_verdict_fail(self, tmp_path, no_reads):
        env = self.env(tmp_path, "stranger/code")
        dwc.main(["plan"], env)
        assert dwc.main(["run"], {"PLAN_FILE": env["PLAN_OUT"], "CHECKOUT": str(tmp_path)}) == 1
        script = load()["jobs"]["done-when"]["steps"][0]["run"]
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                           env={"PATH": os.environ["PATH"], "PLAN_RESULT": "failure", "RUN_RESULT": "skipped"})
        assert r.returncode == 1

    def test_workflow_passes_head_repo_and_mints_no_token_for_a_fork(self):
        steps = load()["jobs"]["plan"]["steps"]
        mint = next(s for s in steps if s.get("id") == "app-token")
        assert "head.repo.full_name" in mint["if"] and "github.repository" in mint["if"]
        plan_step = next(s for s in steps if "foundry_done_when_check.py plan" in s.get("run", ""))
        assert "github.event.pull_request.head.repo.full_name" in plan_step["env"]["HEAD_REPO"]
        assert load()["jobs"]["run"]["needs"] == "plan"


class TestRunJobInstallsWithHashes:
    def install_step(self):
        return next(s for s in load()["jobs"]["run"]["steps"] if s["name"] == "Install pinned test requirements")

    def test_install_requires_hashes_and_takes_no_unhashed_file(self):
        run = self.install_step()["run"]
        assert "--require-hashes" in run
        assert "foundry-scripts/requirements-dev.txt" not in run

    def test_every_pin_has_a_hash_and_matches_requirements_dev(self):
        run = self.install_step()["run"]
        body = run.split("<<'REQ'\n", 1)[1].split("\nREQ", 1)[0]
        entries = re.findall(r"^([A-Za-z0-9_.-]+)==(\S+) \\\n((?:\s*--hash=sha256:[0-9a-f]{64}(?: \\)?\n?)+)",
                             body + "\n", re.M)
        locked = {n.lower().replace("_", "-"): v for n, v, _ in entries}
        assert entries and all("--hash=sha256:" in h for _, _, h in entries)
        wanted = {}
        for line in open(os.path.join(ROOT, "requirements-dev.txt")):
            m = re.match(r"^([A-Za-z0-9_.-]+)==(\S+)", line)
            if m:
                wanted[m.group(1).lower().replace("_", "-")] = m.group(2)
        assert wanted and all(locked.get(k) == v for k, v in wanted.items())
