#!/usr/bin/env python3
"""foundry_merge_events -- one builder of the merged `merge.result` event.

A library, not a CLI. The merge writer (`foundry-merge-when-green.py`) and the merge ingest
(`foundry-outcome.py ingest-merges`) both call `build_merged_event`, so an event has the same data
and provenance on either path (charter: foundry-learning-adopter-retro-data, AC-ARD-3).

  build_merged_event(repo, pr, view, merge_commit, budget) -> (data, provenance)

`view` is a dict with the keys of `gh pr view` (url, title, body, baseRefName, headRefName, headRefOid,
createdAt, mergedAt). The builder makes no `gh pr view` call and does not use the current directory.
`budget` has two methods: `timeout()` (the seconds left for one call, or None when spent) and
`gh_json(args)` (one gh call inside the budget; the parsed JSON, or None on any failure).

PR titles, bodies and branch names are third-party text. The builder reads titles and bodies only
through the fixed patterns below. It stores enum values, ids, times and the branch names (`head_ref`,
`base_ref`, and the `atom` taken from an `atom/` branch), which the ledger's identifier sanitising
checks. A contributor can choose a branch name that links a PR to an atom or marks it as a release
merge; that affects metrics only, and the operator's release test is the remaining coverage (a
practice, not a control).
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from datetime import datetime, timezone

GH_TIMEOUT_SEC = 30
SHA_RE = re.compile(r"^[0-9a-f]{40}\Z")
REVERTS_RE = re.compile(r"This reverts commit ([0-9a-fA-F]{40})(?![0-9a-fA-F])")
PASS_CONCLUSIONS = frozenset({"success", "skipped", "neutral"})
MAX_CHECK_RUN_QUERIES = 10
# Checks whose verdict waits for a label that is applied only after the head is pushed: the
# security-review label names the head commit, so the first push fails these by design. Their
# result does not count toward ci_first_pass, so the first-pass rate measures defects only.
LABEL_GATED_CHECKS = frozenset({"security-path", "security-path-base"})


def _ow():
    import foundry_outcome_writers as ow
    return ow


class GhBudget:
    """The total time left for gh calls. `run_gh(args, timeout)` returns a CompletedProcess and may raise."""

    def __init__(self, seconds, run_gh, clock=time.monotonic):
        self._clock = clock
        self._end = clock() + seconds
        self._run_gh = run_gh

    def left(self):
        return self._end - self._clock()

    def timeout(self):
        left = self.left()
        return None if left <= 0 else min(float(GH_TIMEOUT_SEC), left)

    def gh_json(self, args):
        t = self.timeout()
        if t is None:
            return None
        try:
            proc = self._run_gh(args, t)
        except Exception:  # noqa: BLE001 -- gh missing, a timeout or anything: no data
            return None
        if proc.returncode != 0 or not (proc.stdout or "").strip():
            return None
        try:
            return json.loads(proc.stdout)
        except ValueError:
            return None


def change_class(view):
    title = view.get("title")
    if not isinstance(title, str):
        return None, None
    body = view.get("body") if isinstance(view.get("body"), str) else ""
    head_ref = view.get("headRefName") if isinstance(view.get("headRefName"), str) else ""
    m = REVERTS_RE.search(body)
    if title.startswith('Revert "') or m:
        return "revert", (m.group(1).lower() if m else None)
    if head_ref.startswith("hotfix/"):
        return "hotfix", None
    return "change", None


def utc_time(value):
    """A time as UTC `YYYY-MM-DDTHH:MM:SSZ`, or None when it cannot be parsed."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    try:
        utc = dt.astimezone(timezone.utc)
    except (OverflowError, ValueError):
        return None
    if not 1970 <= utc.year <= 9999:
        return None
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def commit_times(commits):
    """first_commit_at (author date of the first commit with fewer than two parents) and
    last_commit_at (committer date of the last commit), from the commit list already read."""
    out = {}
    if not isinstance(commits, list) or not commits or len(commits) >= 100:
        return out

    def _date(c, who):
        inner = c.get("commit") if isinstance(c, dict) else None
        person = inner.get(who) if isinstance(inner, dict) else None
        return utc_time(person.get("date")) if isinstance(person, dict) else None
    for c in commits:
        if not isinstance(c, dict):
            continue
        parents = c.get("parents")
        if isinstance(parents, list) and len(parents) >= 2:
            continue
        t = _date(c, "author")
        if t:
            out["first_commit_at"] = t
        break
    t = _date(commits[-1], "committer")
    if t:
        out["last_commit_at"] = t
    return out


def checks_done_at(doc):
    """The latest completed_at, only when the run list is whole and every run is complete."""
    if not isinstance(doc, dict):
        return None
    total = doc.get("total_count")
    runs = doc.get("check_runs")
    if isinstance(total, bool) or not isinstance(total, int) or total < 1:
        return None
    if not isinstance(runs, list) or len(runs) != total:
        return None
    times = []
    for r in runs:
        t = utc_time(r.get("completed_at")) if isinstance(r, dict) else None
        if t is None:
            return None
        times.append(t)
    return max(times)


def ci_enrichment(repo, pr, budget, commits=None):
    """commits, fix_rounds and ci_first_pass from the PR commit list and check runs. A key that cannot
    be derived is omitted. `commits` is the list the caller already read. A run named in
    LABEL_GATED_CHECKS does not count toward ci_first_pass."""
    out = {}
    if not isinstance(commits, list) or len(commits) >= 100:
        return out
    out["commits"] = len(commits)
    non_merge = []
    for c in commits:
        if not isinstance(c, dict):
            continue
        parents = c.get("parents")
        if isinstance(parents, list) and len(parents) >= 2:
            continue
        sha = c.get("sha")
        if isinstance(sha, str) and SHA_RE.match(sha):
            non_merge.append(sha)
    for i, sha in enumerate(non_merge[:MAX_CHECK_RUN_QUERIES]):
        doc = budget.gh_json(["api", f"repos/{repo}/commits/{sha}/check-runs?per_page=100"])
        if not isinstance(doc, dict):
            return out
        total = doc.get("total_count")
        if isinstance(total, bool) or not isinstance(total, int):
            return out
        if total < 1:
            continue
        runs = doc.get("check_runs") if isinstance(doc.get("check_runs"), list) else []
        out["fix_rounds"] = len(non_merge) - 1 - i
        conclusions = [r.get("conclusion") for r in runs
                       if isinstance(r, dict) and r.get("name") not in LABEL_GATED_CHECKS]
        if any(c is not None and c not in PASS_CONCLUSIONS for c in conclusions):
            out["ci_first_pass"] = False
        elif total <= len(runs) and all(c is not None for c in conclusions):
            out["ci_first_pass"] = True
        return out
    return out


def merged_enrichment(repo, pr, view, budget):
    """(ci keys, stage_times) of a merged PR. The commit list is read once and used for both."""
    commits = budget.gh_json(["api", f"repos/{repo}/pulls/{pr}/commits?per_page=100"])
    stage = {}
    for key, field in (("opened_at", "createdAt"), ("merged_at", "mergedAt")):
        t = utc_time(view.get(field))
        if t:
            stage[key] = t
    stage.update(commit_times(commits))
    head = view.get("headRefOid")
    if isinstance(head, str) and SHA_RE.match(head):
        done = checks_done_at(budget.gh_json(["api", f"repos/{repo}/commits/{head}/check-runs?per_page=100"]))
        if done:
            stage["checks_done_at"] = done
    return ci_enrichment(repo, pr, budget, commits), stage


def build_merged_event(repo, pr, view, merge_commit, budget):
    """(data, provenance) of a merged `merge.result` event. No `gh pr view` call, no cwd."""
    ow = _ow()
    view = view if isinstance(view, dict) else {}
    url = view.get("url") if ow.pr_url_parts(view.get("url")) else None
    merge_commit = merge_commit if isinstance(merge_commit, str) and SHA_RE.match(merge_commit) else None
    head_ref = view.get("headRefName") if isinstance(view.get("headRefName"), str) else None
    cls, reverts = change_class(view)
    data = {"status": "merged", "pr": pr, "repo": repo, "blocked_class": None,
            "merge_commit": merge_commit, "head_ref": head_ref,
            "change_class": cls, "reverts": reverts}
    if url:
        data["pr_url"] = url
    if isinstance(view.get("headRefOid"), str) and SHA_RE.match(view["headRefOid"]):
        data["head"] = view["headRefOid"]
    if isinstance(view.get("baseRefName"), str):
        data["base_ref"] = view["baseRefName"]
    ci, stage = merged_enrichment(repo, pr, view, budget)
    data.update(ci)
    if stage:
        data["stage_times"] = stage
    prov = {"repo": repo}
    if url:
        prov["pr_url"] = url
    if merge_commit:
        prov["commit"] = merge_commit
    if head_ref and head_ref.startswith("atom/") and len(head_ref) > 5:
        prov["atom"] = head_ref[5:]
    return data, prov
