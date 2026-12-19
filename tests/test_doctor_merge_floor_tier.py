"""tests/test_doctor_merge_floor_tier.py: the doctor rows `merge-floor-tier` and `merge-floor-token`
(feat-foundry-git-discipline-hook-shrink, AC-GDS-11 and AC-GDS-12).

A `gh` shim on PATH serves canned responses per API path and logs every call. The repository the rows
read is a local git fixture with an `origin` remote URL and remote-tracking refs; nothing is fetched.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
DOCTOR = REPO / "scripts" / "foundry-doctor.py"
EARLY = "the git-discipline hook is an early warning, not enforcement"
REAL_GIT = shutil.which("git")

_spec = importlib.util.spec_from_file_location("foundry_doctor_mft", DOCTOR)
doctor = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(doctor)

GOOD_RULES = [{"type": "pull_request"}, {"type": "non_fast_forward"}, {"type": "deletion"},
              {"type": "required_status_checks",
               "parameters": {"required_status_checks": [{"context": "merge-gate"}]}}]
NOT_ADMIN = {"permissions": {"admin": False}}

SHIM = r'''#!{py}
import json, os, sys, time
cfg = json.load(open(os.environ["GH_SHIM_CFG"]))
path = sys.argv[-1]
start = time.time()
resp = None
for key, r in cfg.items():
    if key == path or (key.endswith("*") and path.startswith(key[:-1])):
        resp = r
        break
resp = resp or cfg.get("default", {{"exit": 1, "stderr": "HTTP 404: Not Found"}})
time.sleep(resp.get("sleep", 0))
with open(os.environ["GH_SHIM_LOG"], "a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "start": start, "end": time.time()}}) + "\n")
sys.stdout.write(resp.get("stdout", ""))
sys.stderr.write(resp.get("stderr", ""))
sys.exit(resp.get("exit", 0))
'''


def _git(repo, *a, env=None):
    e = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/tmp"), "GIT_CONFIG_NOSYSTEM": "1"}
    e.update(env or {})
    return subprocess.run([REAL_GIT, "-C", str(repo)] + list(a), check=True, capture_output=True, text=True,
                          env=e).stdout.strip()


def make_repo(tmp_path, releases=(), url="https://github.com/octo/demo.git", head="main"):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "remote", "add", "origin", url)
    ident = ["-c", "user.email=t@example.com", "-c", "user.name=t"]
    _git(repo, *ident, "commit", "-q", "--allow-empty", "-m", "root")
    _git(repo, "update-ref", "refs/remotes/origin/" + head, "HEAD")
    _git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/" + head)
    for n, name in enumerate(releases):    # later entries are newer
        date = "2026-01-%02dT00:00:00" % (n + 1)
        _git(repo, *ident, "commit", "-q", "--allow-empty", "-m", name,
             env={"GIT_COMMITTER_DATE": date, "GIT_AUTHOR_DATE": date})
        _git(repo, "update-ref", "refs/remotes/origin/" + name, "HEAD")
    return repo


@pytest.fixture
def gh(tmp_path, monkeypatch):
    """Install the gh shim; returns (set_responses, read_log)."""
    bindir = tmp_path / "ghbin"
    bindir.mkdir()
    shim = bindir / "gh"
    shim.write_text(SHIM.format(py=sys.executable))
    shim.chmod(0o755)
    cfg, log = tmp_path / "gh.json", tmp_path / "gh.log"
    cfg.write_text("{}")
    monkeypatch.setenv("GH_SHIM_CFG", str(cfg))
    monkeypatch.setenv("GH_SHIM_LOG", str(log))
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ["PATH"])

    def set_responses(mapping):
        cfg.write_text(json.dumps(mapping))

    def read_log():
        return [json.loads(ln) for ln in log.read_text().splitlines()] if log.exists() else []
    return set_responses, read_log


def ok(body):
    return {"stdout": json.dumps(body)}


def rules_for(protected, unprotected=()):
    m = {"repos/octo/demo/rules/branches/" + b.replace("/", "%2F"): ok(GOOD_RULES) for b in protected}
    m.update({"repos/octo/demo/rules/branches/" + b.replace("/", "%2F"): ok([]) for b in unprotected})
    m.update({"repos/octo/demo/branches/" + b.replace("/", "%2F"): ok({"protected": False}) for b in unprotected})
    return m


def token_responses(repo_body=NOT_ADMIN, rulesets=(), pages=None):
    m = {"repos/octo/demo": ok(repo_body)}
    for n, page in enumerate(pages or [list(rulesets)], start=1):
        m["repos/octo/demo/rulesets?includes_parents=true&per_page=100&page=%d" % n] = ok(page)
    return m


def ruleset(bypass, enforcement="active", name="rs"):
    return {"name": name, "enforcement": enforcement, "current_user_can_bypass": bypass}


class TestTierRow:
    """AC-GDS-11."""

    def test_all_protected_is_ok_with_bypass_wording(self, tmp_path, gh):
        repo = make_repo(tmp_path, releases=["release/1.0.0"])
        gh[0](rules_for(["main", "release/1.0.0"]))
        mark, text = doctor.check_merge_floor_tier(project_dir=str(repo))
        assert mark is True
        assert text == ("rules present on main, release/1.0.0; they bind the agent only if its token "
                        "cannot bypass them")

    def test_main_unprotected_names_branch_sentence_and_both_remedies(self, tmp_path, gh):
        repo = make_repo(tmp_path, releases=["release/1.0.0"])
        gh[0](rules_for(["release/1.0.0"], ["main"]))
        mark, text = doctor.check_merge_floor_tier(project_dir=str(repo))
        assert mark is doctor.ADVISORY
        assert EARLY in text and "unprotected: main;" in text
        assert "apply the shipped rulesets" in text
        assert "move the repo to a plan or visibility where rulesets are enforced" in text

    def test_placeholder_context_is_not_protection(self, tmp_path, gh):
        repo = make_repo(tmp_path)
        rules = [r for r in GOOD_RULES if r["type"] != "required_status_checks"] + [
            {"type": "required_status_checks",
             "parameters": {"required_status_checks": [{"context": "<MERGE-GATE-CONTEXT>"}]}}]
        gh[0]({"repos/octo/demo/rules/branches/main": ok(rules),
               "repos/octo/demo/branches/main": ok({"protected": False})})
        mark, text = doctor.check_merge_floor_tier(project_dir=str(repo))
        assert mark is doctor.ADVISORY and "unprotected: main" in text

    def test_classic_protection_with_required_checks_counts(self, tmp_path, gh):
        """The rules endpoint does not see classic branch protection; the branch response does."""
        repo = make_repo(tmp_path)
        gh[0]({"repos/octo/demo/rules/branches/main": ok([]),
               "repos/octo/demo/branches/main": ok({"protected": True, "protection": {
                   "required_status_checks": {"enforcement_level": "everyone", "contexts": ["selftests"]}}})})
        mark, text = doctor.check_merge_floor_tier(project_dir=str(repo))
        assert mark is True and "rules present on main" in text
        assert "main: classic protection with required checks, its force-push and pull-request settings " \
               "not read" in text

    @pytest.mark.parametrize("protection", [
        {},
        {"required_status_checks": {"enforcement_level": "off", "contexts": ["selftests"]}},
        {"required_status_checks": {"enforcement_level": "everyone", "contexts": []}},
        {"required_status_checks": {"enforcement_level": "everyone", "contexts": ["<MERGE-GATE-CONTEXT>"]}},
    ])
    def test_classic_protection_without_checks_is_unprotected(self, tmp_path, gh, protection):
        repo = make_repo(tmp_path)
        gh[0]({"repos/octo/demo/rules/branches/main": ok([]),
               "repos/octo/demo/branches/main": ok({"protected": True, "protection": protection})})
        mark, text = doctor.check_merge_floor_tier(project_dir=str(repo))
        assert mark is doctor.ADVISORY and "unprotected: main" in text

    def test_branch_response_without_flag_is_unknown(self, tmp_path, gh):
        repo = make_repo(tmp_path)
        gh[0]({"repos/octo/demo/rules/branches/main": ok([]), "repos/octo/demo/branches/main": ok({})})
        mark, text = doctor.check_merge_floor_tier(project_dir=str(repo))
        assert mark is doctor.ADVISORY and "tier unknown" in text

    def test_one_of_three_release_branches_unprotected_is_named(self, tmp_path, gh):
        rels = ["release/1.0.0", "release/1.1.0", "release/1.2.0"]
        repo = make_repo(tmp_path, releases=rels)
        gh[0](rules_for(["main", "release/1.0.0", "release/1.2.0"], ["release/1.1.0"]))
        mark, text = doctor.check_merge_floor_tier(project_dir=str(repo))
        assert mark is doctor.ADVISORY and "unprotected: release/1.1.0;" in text

    def test_four_release_refs_newest_three_queried(self, tmp_path, gh):
        rels = ["release/1.0.0", "release/1.1.0", "release/1.2.0", "release/1.3.0"]
        repo = make_repo(tmp_path, releases=rels)
        gh[0](rules_for(["main"] + rels))
        doctor.check_merge_floor_tier(project_dir=str(repo))
        paths = [c["argv"][-1] for c in gh[1]()]
        assert paths == ["repos/octo/demo/rules/branches/main"] + [
            "repos/octo/demo/rules/branches/release%2F1." + v for v in ("3.0", "2.0", "1.0")]

    def test_no_release_ref_says_so(self, tmp_path, gh):
        repo = make_repo(tmp_path)
        gh[0](rules_for(["main"]))
        mark, text = doctor.check_merge_floor_tier(project_dir=str(repo))
        assert mark is True and "no release branch checked" in text

    def test_default_branch_from_origin_head(self, tmp_path, gh):
        repo = make_repo(tmp_path, head="trunk")
        gh[0](rules_for(["trunk"]))
        mark, text = doctor.check_merge_floor_tier(project_dir=str(repo))
        assert mark is True and "rules present on trunk" in text

    def test_token_admin_is_bypass(self, tmp_path, gh):
        repo = make_repo(tmp_path)
        gh[0](token_responses({"permissions": {"admin": True}}))
        mark, text = doctor.check_merge_floor_token(project_dir=str(repo))
        assert mark is doctor.ADVISORY
        assert text.startswith("the token gh uses can bypass the merge floor") and "admin" in text

    @pytest.mark.parametrize("bypass", ["always", "pull_requests_only", "exempt"])
    def test_ruleset_bypass_is_reported(self, tmp_path, gh, bypass):
        repo = make_repo(tmp_path)
        gh[0](token_responses(rulesets=[ruleset("never"), ruleset(bypass, name="r2")]))
        mark, text = doctor.check_merge_floor_token(project_dir=str(repo))
        assert mark is doctor.ADVISORY and "the token gh uses can bypass the merge floor" in text and bypass in text

    def test_never_and_not_admin_is_ok(self, tmp_path, gh):
        repo = make_repo(tmp_path)
        gh[0](token_responses(rulesets=[ruleset("never")]))
        assert doctor.check_merge_floor_token(project_dir=str(repo)) == (
            True, "the token gh uses is not a repository admin and not a ruleset bypass actor")

    def test_evaluate_mode_ruleset_is_ignored(self, tmp_path, gh):
        repo = make_repo(tmp_path)
        gh[0](token_responses(rulesets=[ruleset("always", enforcement="evaluate"), ruleset("never")]))
        assert doctor.check_merge_floor_token(project_dir=str(repo))[0] is True

    def test_second_ruleset_page_is_read(self, tmp_path, gh):
        repo = make_repo(tmp_path)
        gh[0](token_responses(pages=[[ruleset("never")] * 100, [ruleset("always", name="late")]]))
        mark, text = doctor.check_merge_floor_token(project_dir=str(repo))
        assert mark is doctor.ADVISORY and "late" in text
        assert any(c["argv"][-1].endswith("page=2") for c in gh[1]())


class TestTierRowSafety:
    """AC-GDS-12."""

    def _both(self, repo):
        return (doctor.check_merge_floor_tier(project_dir=str(repo)),
                doctor.check_merge_floor_token(project_dir=str(repo)))

    def _assert_unknown(self, tier, token):
        assert tier[0] is doctor.ADVISORY and "tier unknown" in tier[1] and EARLY in tier[1]
        assert token[0] is doctor.ADVISORY and "token bypass unknown" in token[1]

    def test_get_only_and_serial(self, tmp_path, gh):
        repo = make_repo(tmp_path, releases=["release/1.0.0"])
        m = rules_for(["main", "release/1.0.0"])
        m.update(token_responses(rulesets=[ruleset("never")]))
        gh[0](m)
        self._both(repo)
        calls = gh[1]()
        assert len(calls) == 4
        for c in calls:
            assert c["argv"][0] == "api"
            assert not {"-X", "--method", "--paginate", "-f", "-F", "--input"} & set(c["argv"])
        for a, b in zip(calls, calls[1:]):
            assert a["end"] <= b["start"]

    def test_bad_owner_repo_is_refused_without_a_call(self, tmp_path, gh):
        repo = make_repo(tmp_path, url="https://github.com/oc$to/de;mo.git")
        gh[0]({"default": ok(GOOD_RULES)})
        self._assert_unknown(*self._both(repo))
        assert gh[1]() == []

    def test_branch_name_is_quoted(self, tmp_path, gh):
        repo = make_repo(tmp_path, releases=["release/a+b#c"])
        gh[0]({"default": ok(GOOD_RULES)})
        doctor.check_merge_floor_tier(project_dir=str(repo))
        assert "repos/octo/demo/rules/branches/release%2Fa%2Bb%23c" in [c["argv"][-1] for c in gh[1]()]

    def test_control_characters_in_branch_name_are_stripped(self, tmp_path, gh, monkeypatch):
        repo = make_repo(tmp_path)
        monkeypatch.setattr(doctor, "_floor_local_inputs",
                            lambda _p: ("octo/demo", "main", ["release/\x1b[31mred\x1b[0m"]))
        gh[0]({"repos/octo/demo/rules/branches/main": ok(GOOD_RULES),
               "repos/octo/demo/branches/*": ok({"protected": False}), "default": ok([])})
        mark, text = doctor.check_merge_floor_tier(project_dir=str(repo))
        assert "\x1b" not in text and "release/[31mred[0m" in text

    def test_gh_absent(self, tmp_path, monkeypatch):
        repo = make_repo(tmp_path)
        bindir = tmp_path / "gitonly"
        bindir.mkdir()
        (bindir / "git").symlink_to(REAL_GIT)
        monkeypatch.setenv("PATH", str(bindir))
        tier, token = self._both(repo)
        self._assert_unknown(tier, token)
        assert "gh is not installed" in tier[1]

    def test_auth_failure(self, tmp_path, gh):
        repo = make_repo(tmp_path)
        gh[0]({"default": {"exit": 4, "stderr": "To get started with GitHub CLI, please run:  gh auth login\n"}})
        self._assert_unknown(*self._both(repo))

    def test_timeout(self, tmp_path, gh, monkeypatch):
        repo = make_repo(tmp_path)
        monkeypatch.setattr(doctor, "_FLOOR_GH_TIMEOUT", 1)
        gh[0]({"default": {"sleep": 3, "stdout": "[]"}})
        tier, token = self._both(repo)
        self._assert_unknown(tier, token)
        assert "timed out" in tier[1]

    def test_non_json_response(self, tmp_path, gh):
        repo = make_repo(tmp_path)
        gh[0]({"default": {"stdout": "<html>"}})
        self._assert_unknown(*self._both(repo))

    @pytest.mark.parametrize("rules,repo_body", [([{"name": "no type"}], {"permissions": {}}),
                                                 ({"rules": []}, {"name": "x"})])
    def test_missing_field(self, tmp_path, gh, rules, repo_body):
        repo = make_repo(tmp_path)
        gh[0]({"repos/octo/demo/rules/branches/main": ok(rules), "repos/octo/demo": ok(repo_body)})
        self._assert_unknown(*self._both(repo))

    def test_ruleset_without_bypass_field_is_unknown(self, tmp_path, gh):
        repo = make_repo(tmp_path)
        m = token_responses(rulesets=[{"id": 7, "name": "r", "enforcement": "active"}])
        m["repos/octo/demo/rulesets/7?includes_parents=true"] = ok({"id": 7, "name": "r", "enforcement": "active"})
        gh[0](m)
        assert "token bypass unknown" in doctor.check_merge_floor_token(project_dir=str(repo))[1]

    def test_ruleset_without_id_is_unknown(self, tmp_path, gh):
        repo = make_repo(tmp_path)
        gh[0](token_responses(rulesets=[{"name": "r", "enforcement": "active"}]))
        assert "token bypass unknown" in doctor.check_merge_floor_token(project_dir=str(repo))[1]


    def test_admin_then_rulesets_failure_keeps_bypass_text(self, tmp_path, gh):
        repo = make_repo(tmp_path)
        gh[0]({"repos/octo/demo": ok({"permissions": {"admin": True}}),
               "default": {"exit": 1, "stderr": "HTTP 500"}})
        mark, text = doctor.check_merge_floor_token(project_dir=str(repo))
        assert mark is doctor.ADVISORY and text.startswith("the token gh uses can bypass the merge floor")

    def test_no_token_printed(self, tmp_path, gh, monkeypatch):
        repo = make_repo(tmp_path)
        monkeypatch.setenv("GH_TOKEN", "ghp_secretvalue123")
        gh[0]({"default": {"exit": 1, "stderr": "HTTP 401: Bad credentials"}})
        tier, token = self._both(repo)
        assert "ghp_secretvalue123" not in tier[1] + token[1]

    def _doctor(self, repo, *args):
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(repo), CLAUDE_PLUGIN_ROOT=str(REPO))
        return subprocess.run([sys.executable, str(DOCTOR)] + list(args), cwd=str(repo), env=env,
                              capture_output=True, text=True, timeout=300)

    @pytest.mark.parametrize("mode", ["--session-start", "--heal"])
    def test_session_start_and_heal_make_no_gh_call(self, tmp_path, gh, mode):
        repo = make_repo(tmp_path)
        gh[0]({"default": ok(GOOD_RULES)})
        self._doctor(repo, mode)
        assert gh[1]() == []

    def test_exit_status_and_verdict_line_unchanged(self, tmp_path, gh):
        repo = make_repo(tmp_path)
        results = []
        for responses in ({"default": {"exit": 1, "stderr": "HTTP 500"}},
                          dict(rules_for(["main"]), **token_responses(rulesets=[ruleset("never")])),
                          dict(rules_for([], ["main"]), **token_responses({"permissions": {"admin": True}}))):
            gh[0](responses)
            p = self._doctor(repo)
            assert "merge-floor-tier" in p.stdout and "merge-floor-token" in p.stdout
            results.append((p.returncode, p.stdout.strip().splitlines()[-1]))
        assert len(set(results)) == 1, results
        assert results[0][1] in ("DOCTOR-GREEN", "DOCTOR-RED")


class TestTokenRowDetailRead:
    """AC-GDS-11, build finding: the rulesets list omits `current_user_can_bypass`, so the row reads it
    from the single-ruleset GET."""

    def test_bypass_read_from_single_ruleset(self, tmp_path, gh):
        repo = make_repo(tmp_path)
        m = token_responses(rulesets=[{"id": 7, "name": "tags", "enforcement": "active"}])
        m["repos/octo/demo/rulesets/7?includes_parents=true"] = ok(dict(ruleset("always", name="tags"), id=7))
        gh[0](m)
        mark, text = doctor.check_merge_floor_token(project_dir=str(repo))
        assert mark is doctor.ADVISORY and "tags" in text and "always" in text
        assert all("-X" not in c["argv"] for c in gh[1]())

    def test_never_from_single_ruleset_is_ok(self, tmp_path, gh):
        repo = make_repo(tmp_path)
        m = token_responses(rulesets=[{"id": 7, "name": "tags", "enforcement": "active"}])
        m["repos/octo/demo/rulesets/7?includes_parents=true"] = ok(dict(ruleset("never", name="tags"), id=7))
        gh[0](m)
        assert doctor.check_merge_floor_token(project_dir=str(repo))[0] is True
