"""feat-foundry-release-completeness, AC-RCM-5: the `github-release` job of the tag workflow.

The workflow-shape tests read this repository's own file. They stop a change to this repo from removing a
guard by accident; they prove nothing about a tagged commit that someone else wrote (the control against an
unauthorised tag is the server-side tag ruleset, see docs/merge-floor.md). The inline tag check is run with
bash on fixture repos.
"""
import json
import os
import re
import shutil
import subprocess

import pytest
import yaml

from release_fixture import git, mini_repo, write

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOW = os.path.join(REPO_ROOT, ".github", "workflows", "npm-publish.yml")
needs_jq = pytest.mark.skipif(shutil.which("jq") is None, reason="the inline tag check reads plugin.json with jq")
CHECKOUT_SHA = "actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09"


@pytest.fixture(scope="module")
def wf():
    with open(WORKFLOW, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def job(wf):
    return wf["jobs"]["github-release"]


def run_steps(j):
    return [s for s in j["steps"] if "run" in s]


class TestGithubReleaseJob:
    def test_needs_both_publish_jobs_and_runs_only_on_a_tag_push_when_both_succeeded(self, wf):
        j = job(wf)
        assert j["needs"] == ["publish-cli", "publish-cli-update"]
        assert j["if"] == ("github.event_name == 'push' && github.ref_type == 'tag' && "
                           "needs.publish-cli.result == 'success' && needs.publish-cli-update.result == 'success'")

    def test_permissions_are_exactly_contents_write(self, wf):
        assert job(wf)["permissions"] == {"contents": "write"}

    def test_checkout_is_sha_pinned_without_credentials_and_with_full_history_and_no_other_action(self, wf):
        uses = [s["uses"].split(" ")[0] for s in job(wf)["steps"] if "uses" in s]
        assert uses == [CHECKOUT_SHA]
        step = [s for s in job(wf)["steps"] if "uses" in s][0]
        assert step["with"] == {"persist-credentials": False, "fetch-depth": 0}
        for other in ("publish-cli", "publish-cli-update"):
            assert any(s.get("uses", "").startswith(CHECKOUT_SHA) for s in wf["jobs"][other]["steps"])

    def test_the_tag_name_and_the_token_reach_run_steps_only_through_env(self, wf):
        for s in run_steps(job(wf)):
            assert "${{" not in s["run"], s["name"]
        notes_step = run_steps(job(wf))[-1]
        assert notes_step["env"]["GH_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"
        assert notes_step["env"]["TAG"] == "${{ github.ref_name }}"
        assert run_steps(job(wf))[0]["env"] == {"TAG": "${{ github.ref_name }}"}

    def test_the_first_run_step_is_inline_and_a_later_step_runs_the_notes_helper(self, wf):
        steps = run_steps(job(wf))
        assert "scripts/" not in steps[0]["run"] and "python" not in steps[0]["run"]
        later = " ".join(s["run"] for s in steps[1:])
        assert "python3 scripts/foundry_release_notes.py github-release" in later
        assert job(wf)["steps"].index(steps[0]) < job(wf)["steps"].index(steps[1])

    def test_no_step_uses_set_x_or_prints_the_token(self, wf):
        for s in run_steps(job(wf)):
            assert not re.search(r"set\s+-\w*x", s["run"]), s["name"]
            assert "xtrace" not in s["run"]
            for line in s["run"].splitlines():
                if re.match(r"\s*(echo|printf|env|printenv|set)\b", line):
                    assert "GH_TOKEN" not in line and "GITHUB_TOKEN" not in line, line

    def test_the_top_level_permissions_stay_contents_read(self, wf):
        assert wf["permissions"] == {"contents": "read"}

    def test_the_publish_jobs_keep_their_v1_27_1_environment_permissions_needs_and_ifs(self, wf):
        cond = "steps.gate.outputs.publish == 'true' && inputs.dry_run != true && github.ref_type == 'tag'"
        a, b = wf["jobs"]["publish-cli"], wf["jobs"]["publish-cli-update"]
        assert a["environment"] == b["environment"] == "npm-publish"
        assert a["permissions"] == b["permissions"] == {"contents": "read", "id-token": "write"}
        assert "needs" not in a and b["needs"] == "publish-cli"
        for j in (a, b):
            ifs = [s["if"] for s in j["steps"] if "if" in s]
            assert ifs == [cond, cond]

    # --- the inline step, run with bash on fixture repos --------------------------------------- #
    def _script(self, wf):
        return run_steps(job(wf))[0]["run"]

    def _repo(self, tmp_path, version="1.2.3"):
        origin = tmp_path / "origin.git"
        git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
        work = mini_repo(tmp_path / "work", {".claude-plugin/plugin.json": json.dumps({"version": version})})
        git(work, "remote", "add", "origin", str(origin))
        git(work, "push", "-q", "origin", "main")
        return work

    def _check(self, wf, work, tag):
        return subprocess.run(["bash", "-c", self._script(wf)], cwd=work, capture_output=True, text=True,
                              env=dict(os.environ, TAG=tag), timeout=60)

    @needs_jq
    def test_the_inline_step_passes_on_a_released_commit(self, wf, tmp_path):
        work = self._repo(tmp_path)
        git(work, "tag", "-a", "v1.2.3", "-m", "x")
        r = self._check(wf, work, "v1.2.3")
        assert r.returncode == 0, r.stdout + r.stderr

    @needs_jq
    def test_the_inline_step_passes_for_a_commit_on_a_release_branch(self, wf, tmp_path):
        work = self._repo(tmp_path)
        git(work, "checkout", "-q", "-b", "release/1.2")
        write(work, "x.txt", "x")
        git(work, "add", "-A")
        git(work, "commit", "-qm", "x")
        git(work, "push", "-q", "origin", "release/1.2")
        git(work, "tag", "-a", "v1.2.3", "-m", "x")
        git(work, "branch", "-q", "-D", "release/1.2", check=False)
        git(work, "checkout", "-q", "main")
        assert self._check(wf, work, "v1.2.3").returncode == 0

    def test_the_inline_step_exits_1_for_a_tag_on_an_unmerged_commit(self, wf, tmp_path):
        work = self._repo(tmp_path)
        write(work, "x.txt", "x")
        git(work, "add", "-A")
        git(work, "commit", "-qm", "unmerged")
        git(work, "tag", "-a", "v1.2.3", "-m", "x")
        r = self._check(wf, work, "v1.2.3")
        assert r.returncode == 1 and "not on main or a release/* branch" in r.stdout

    @needs_jq
    def test_the_inline_step_exits_1_for_a_version_mismatch(self, wf, tmp_path):
        work = self._repo(tmp_path)
        git(work, "tag", "-a", "v1.2.4", "-m", "x")
        r = self._check(wf, work, "v1.2.4")
        assert r.returncode == 1 and "does not hold the tag's version" in r.stdout

    @pytest.mark.parametrize("tag", ["v1.2", "v1.2.3.4", "1.2.3", "v1.2.3-rc1", "v1..3", "v.1.2", "v1.2.3\nv1.2.3", "v"])
    def test_the_inline_step_exits_1_for_a_tag_name_that_is_not_vn_n_n(self, wf, tmp_path, tag):
        work = self._repo(tmp_path)
        r = self._check(wf, work, tag)
        assert r.returncode == 1
        assert "::error::refusing a tag name" in r.stdout
