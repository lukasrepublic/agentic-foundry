"""Tests for the outcome PR-URL redaction fix: AC-PRU-1..10."""
import json
import os
import re
import sys

import pytest

from conftest import REPO_ROOT

SCRIPTS = os.path.join(REPO_ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import foundry_outcomes as fo  # noqa: E402

OWNER = "example-owner"
REPO_NAME = "example-repository-name"
URL = f"https://github.com/{OWNER}/{REPO_NAME}/pull/376"
SHA = "a" * 40
REDACTED = ("[redacted]", True)


def url(repo, owner=OWNER):
    return f"https://github.com/{owner}/{repo}/pull/7"


def san(value, key):
    return fo.sanitize_string(value, key=key)


def both(owner, repo):
    """The same owner/repo through pr_url and through repo."""
    return san(url(repo, owner), "pr_url"), san(f"{owner}/{repo}", "repo")


def test_real_shaped_values_kept():  # AC-PRU-1, 2, 5
    assert san(URL, "pr_url") == (URL, False)
    assert san(f"{OWNER}/{REPO_NAME}", "repo") == (f"{OWNER}/{REPO_NAME}", False)
    long_repo = "agentic-foundry-with-a-long-varied-name-here"
    assert san(url(long_repo), "pr_url") == (url(long_repo), False)


def test_known_token_format_redacted():  # AC-PRU-3
    tok = "ghp_" + "A1" * 18
    assert san(url(tok), "pr_url") == REDACTED
    assert san(f"{OWNER}/{tok}", "repo") == REDACTED


def test_mixed_case_digit_segment():  # AC-PRU-4a
    for r_url, r_slug in [both(OWNER, "Ab1" + "x" * 13)]:
        assert r_url == REDACTED and r_slug == REDACTED
    ok_url, ok_slug = both(OWNER, "Ab1" + "x" * 12)
    assert ok_url[1] is False and ok_slug[1] is False
    # as a split segment
    assert both(OWNER, "name-" + "Ab1" + "x" * 13)[0] == REDACTED


def test_high_entropy_lowercase_segment():  # AC-PRU-4b
    seg = "qzxjkvwpmbtrhdnsycfglaeo"
    assert len(seg) == 24
    assert both(OWNER, seg) == (REDACTED, REDACTED)


def test_hex_segment():  # AC-PRU-4c
    seg = "0123456789abcdef0123"
    assert len(seg) == 20
    assert both(OWNER, seg) == (REDACTED, REDACTED)
    assert both(OWNER, "0123456789abcdef012")[0][1] is False
    assert both("0123456789abcdef0123", "repo") == (REDACTED, REDACTED)


def test_trailing_newline_no_shape():  # AC-PRU-1, 6
    out, red = san(URL + "\n", "pr_url")
    # not the shaped path: falls to the normal steps, which redact a whole high-entropy URL
    assert (out, red) == REDACTED


def test_non_github_host_normal_steps():  # AC-PRU-6
    other = f"https://gitlab.com/{OWNER}/{REPO_NAME}/pull/376"
    assert san(other, "pr_url") == REDACTED


def test_token_in_url_path_redacted():  # AC-PRU-9
    tok = "ghp_" + "A1" * 18
    assert san(f"https://github.com/{OWNER}/{REPO_NAME}/pull/7/{tok}", "pr_url") == REDACTED


def test_userinfo_removed_then_stored():  # AC-PRU-9
    out, red = san(f"https://user:pw@github.com/{OWNER}/{REPO_NAME}/pull/376", "pr_url")
    assert (out, red) == (URL, False)


def test_other_key_unchanged():  # AC-PRU-6
    assert san(URL, "title") == REDACTED


def test_identifier_key_behaviour_unchanged():  # AC-PRU-7
    assert san("feat/some-branch_name.v1", "head_ref") == ("feat/some-branch_name.v1", False)
    assert san("feat/Ab1" + "x" * 13, "head_ref") == REDACTED
    assert san("a" * 24, "head_ref") == ("a" * 24, False)


def test_shared_helper_is_single_function():  # AC-PRU-7
    src = open(os.path.join(SCRIPTS, "foundry_outcomes.py"), encoding="utf-8").read()
    assert src.count("def _token_shaped(") == 1
    assert src.count("if _token_shaped(sr,") == 2
    assert src.count("len(seg) >= 16") == 1


def _merge_event(repo, pr_url):
    data = {"status": "merged", "pr": 376, "repo": repo, "blocked_class": None, "merge_commit": SHA,
            "head_ref": "atom/demo", "change_class": "change", "reverts": None, "pr_url": pr_url,
            "head": SHA, "base_ref": "main"}
    prov = {"repo": repo, "pr_url": pr_url, "commit": SHA, "atom": "demo"}
    return data, prov


def _ledger(tmp_path):
    out = os.path.join(str(tmp_path), ".foundry", "outcomes.jsonl")
    return [json.loads(x) for x in open(out, encoding="utf-8")] if os.path.exists(out) else []


def test_merge_result_stored_end_to_end(tmp_path):  # AC-PRU-8
    repo = f"{OWNER}/{REPO_NAME}"
    data, prov = _merge_event(repo, URL)
    ev, reason = fo.append_event("merge.result", data, prov, source="test", project_dir=str(tmp_path))
    assert reason is None and ev is not None
    stored = _ledger(tmp_path)
    assert len(stored) == 1
    assert stored[0]["data"]["pr_url"] == URL and stored[0]["provenance"]["pr_url"] == URL
    assert stored[0]["data"]["repo"] == repo and stored[0]["provenance"]["repo"] == repo
    assert not os.path.exists(os.path.join(str(tmp_path), ".foundry", "outcomes.failures"))


def test_merge_result_with_40_char_varied_repo(tmp_path):  # AC-PRU-8
    name = "repo-name-with-many-varied-words-in-it-x"[:40]
    assert len(name) == 40
    repo = f"{OWNER}/{name}"
    pr_url = f"https://github.com/{repo}/pull/376"
    data, prov = _merge_event(repo, pr_url)
    ev, reason = fo.append_event("merge.result", data, prov, source="test", project_dir=str(tmp_path))
    assert reason is None, reason
    assert _ledger(tmp_path)[0]["data"]["repo"] == repo
    assert not os.path.exists(os.path.join(str(tmp_path), ".foundry", "outcomes.failures"))


def test_token_shaped_event_not_stored(tmp_path):  # AC-PRU-9
    repo = f"{OWNER}/" + "ghp_" + "A1" * 18
    data, prov = _merge_event(repo, f"https://github.com/{repo}/pull/376")
    ev, reason = fo.append_event("merge.result", data, prov, source="test", project_dir=str(tmp_path))
    assert ev is None and reason
    assert _ledger(tmp_path) == []


def test_changelog_names_fix():  # AC-PRU-10
    text = open(os.path.join(REPO_ROOT, "CHANGELOG.md"), encoding="utf-8").read()
    sec = re.split(r"^## v1\.25\.0 — [^\n]*\n", text, maxsplit=1, flags=re.M)[1].split("\n## ", 1)[0]
    assert "PR URL" in sec and "outcome" in sec.lower()
