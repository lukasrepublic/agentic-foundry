#!/usr/bin/env python3
"""foundry-outcome -- read the outcome ledger (feat-foundry-learning-outcome-ledger).

  foundry-outcome.py query [--type <type>]... [--since <ts>] [--json]
  foundry-outcome.py build --atom <release>/<atom> --result <path|->
  foundry-outcome.py review --pr-url <url> --findings <path|->
  foundry-outcome.py audit --run-id <release-version> --findings <path|-> --claude-code-version <v>
  foundry-outcome.py tick --deck <id> --agents-started <n> --longest-calls <c> --items-closed <k>
  foundry-outcome.py ingest-merges [--repo <owner/repo>]... [--since <ts>] [--max <n>] [--max-seconds <s>]
  foundry-outcome.py ingest-releases

`query` prints the events of `.foundry/outcomes.jsonl` (and its segments). It writes nothing and exits 0.
The ledger root follows `foundry_outcomes.ledger_root` (CLAUDE_PROJECT_DIR, else git, else cwd).

`build`, `review` and `tick` append one event each (feat-foundry-learning-outcome-writers). Their input
comes from the session, so each event carries `basis: session-reported`. Each verb keeps only enum
fields and counts. A refused input prints a line that starts with `outcome: refused:` to stderr, exits 2
and writes nothing. A failed ledger write exits 0.

`audit` (feat-foundry-learning-retro-audit-input) differs: it exits 0 when every event is written, 1
when a write fails (stderr names the first id not written, or `audit.run`), and 2 when the input is
refused (nothing is written). A rerun with the same `--run-id` writes only the findings not yet written.
After a complete run it adds only new findings and does not rewrite the `audit.run` event.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:  # the library import is a write failure for the writer verbs, never a crash (AC-OWR-1)
    import foundry_outcomes as fo  # noqa: E402
except Exception:  # noqa: BLE001
    fo = None

_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _ts(value):
    if not _TS_RE.match(value):
        raise argparse.ArgumentTypeError("expected a UTC time like 2026-01-31T12:00:00Z")
    return value


def cmd_query(args):
    if fo is None:
        print("outcome-ledger: the ledger library is unavailable", file=sys.stderr)
        return 0
    events, skipped = fo.read_events(types=args.type or None)
    if args.since:
        events = [e for e in events if e["ts"] >= args.since]
    if args.json:
        print(json.dumps(events, sort_keys=True, separators=(",", ":")))
    else:
        for e in events:
            print(f"{e['ts']}\t{e['type']}\t{e['event_id']}")
    if skipped > 0:
        print(f"outcome-ledger: skipped {skipped} invalid line(s)", file=sys.stderr)
    failed = fo.failure_count()
    if failed > 0:
        print(f"outcome-ledger: {failed} failed write(s) recorded", file=sys.stderr)
    return 0


_BUILD_STATUS = ("ready", "failed")
_SEAM_VERDICTS = ("PASS", "FAIL", "EVIDENCE-MISSING", "NOT-APPLICABLE")
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:[.-][a-z0-9]+)*\Z")


def _refuse(why):
    print(f"outcome: refused: {why}", file=sys.stderr)
    return 2


def _writers():
    if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import foundry_outcome_writers as ow
    return ow


def _read_text(path):
    if path == "-":
        return sys.stdin.read()
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def cmd_build(args):
    ow = _writers()
    parts = args.atom.split("/")
    if len(parts) != 2 or not all(_SLUG_RE.match(p) for p in parts):
        return _refuse("--atom must be <release>/<atom>")
    try:
        obj = json.loads(_read_text(args.result))
    except (OSError, ValueError, UnicodeDecodeError):
        return _refuse("the result is not a JSON object")
    if not isinstance(obj, dict):
        return _refuse("the result is not a JSON object")
    verdict = obj.get("seam_verdict", obj.get("walk_verdict"))
    if obj.get("status") not in _BUILD_STATUS or verdict not in _SEAM_VERDICTS:
        return _refuse("the result has no valid status and seam_verdict")
    data = {"status": obj["status"], "seam_verdict": verdict, "basis": "session-reported"}
    if isinstance(obj.get("branch"), str):
        data["branch"] = obj["branch"]
    prov = {"release": parts[0], "atom": parts[1]}
    if ow.pr_url_parts(obj.get("pr_url")):
        prov["pr_url"] = obj["pr_url"]
        prov["repo"] = ow.repo_rule(obj["pr_url"])
    ow.record("build.result", data, prov, source="foundry-outcome")
    return 0


def cmd_review(args):
    ow = _writers()
    parts = ow.pr_url_parts(args.pr_url)
    if not parts:
        return _refuse("--pr-url is not a PR URL")
    try:
        findings = ow.load_findings(args.findings)
    except ow.FindingsError as e:
        return _refuse(f"the findings input is invalid ({e})")
    n = {sev: sum(1 for f in findings if f["severity"] == sev) for sev in ow.SEVERITIES}
    data = {"pr": parts[2], "blocks": n["Block"], "risks": n["Risk"], "nits": n["Nit"],
            "basis": "session-reported"}
    prov = {"pr_url": args.pr_url, "repo": ow.repo_rule(args.pr_url)}
    ow.record("review.result", data, prov, source="foundry-outcome")
    return 0


def cmd_audit(args):
    """Record the release audits: one audit.finding event per finding, then one audit.run event."""
    ow = _writers()
    try:
        findings, runs = ow.load_audit(args.findings, args.run_id, args.claude_code_version)
    except ow.FindingsError as e:
        return _refuse(f"the audit input is invalid ({e})")
    if fo is None:
        return _refuse("the ledger library is unavailable")
    events, _skipped = fo.read_events(types=["audit.finding", "audit.run"])
    have = {(e["data"].get("run_id"), e["data"].get("id")) for e in events if e["type"] == "audit.finding"}
    has_run = any(e["type"] == "audit.run" and e["data"].get("run_id") == args.run_id for e in events)
    prov = {"release": args.run_id}
    for f in findings:
        if (args.run_id, f["id"]) in have:
            continue
        data = dict(f, run_id=args.run_id, claude_code_version=args.claude_code_version)
        event, _reason = ow.record("audit.finding", data, prov, source="foundry-outcome")
        if event is None:
            print(f"outcome: audit: not written: {f['id']}", file=sys.stderr)
            return 1
    if not has_run:
        data = {"run_id": args.run_id, "claude_code_version": args.claude_code_version, "runs": runs}
        event, _reason = ow.record("audit.run", data, prov, source="foundry-outcome")
        if event is None:
            print("outcome: audit: not written: audit.run", file=sys.stderr)
            return 1
    return 0


# --- ingest-merges (charter: foundry-learning-adopter-retro-data) ----------------------------------------
_REPO_ARG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
_LIST_FIELDS = "number,url,title,body,baseRefName,headRefName,headRefOid,createdAt,mergedAt,mergeCommit"
_PER_PR_SECONDS = 20
_GH_CALL_SECONDS = 30
_mono = time.monotonic        # the clock of the ingest (a test replaces it)


def _run_gh(args, timeout):
    """One gh call. Raises FileNotFoundError when gh is missing and TimeoutExpired on a timeout."""
    return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=timeout)


def _repo_arg(text):
    if not _REPO_ARG_RE.match(text) or any(p.startswith(".") for p in text.split("/")):
        raise argparse.ArgumentTypeError("expected owner/repo")
    return text


def _bounded(low, high):
    def parse(text):
        if not re.fullmatch(r"[0-9]{1,9}", text or "") or not low <= int(text) <= high:
            raise argparse.ArgumentTypeError(f"expected an integer from {low} to {high}")
        return int(text)
    return parse


def _merged_keys(fo_mod):
    events, _skipped = fo_mod.read_events(types=["merge.result"])
    return {(e["data"].get("repo"), e["data"].get("pr")) for e in events if e["data"].get("status") == "merged"}


def _gh_ready():
    """None when gh runs and is signed in, else the reason."""
    try:
        r = _run_gh(["auth", "status"], _GH_CALL_SECONDS)
    except FileNotFoundError:
        return "gh is not installed"
    except Exception:  # noqa: BLE001 -- a timeout or an OS error
        return "gh did not answer"
    return None if r.returncode == 0 else "gh is not authenticated"


def cmd_ingest_merges(args):
    if fo is None:
        return _refuse("the ledger library is unavailable")
    ow = _writers()
    me = _merge_events()
    why = _gh_ready()
    if why:
        return _refuse(why)
    since = args.since or (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%Y-%m-%dT%H:%M:%SZ")
    repos = args.repo or ow.workspace_repos(fo.ledger_root())
    repos = list(dict.fromkeys(repos))
    started = _mono()
    written = skipped = failed = 0
    stopped = False
    for repo in repos:
        if _mono() - started >= args.max_seconds:
            stopped = True
            break
        # The search API returns [] (exit 0) for a repo this gh login cannot see: check access first,
        # so no access is a failure and never a silent zero.
        try:
            acc = _run_gh(["api", f"repos/{repo}", "--jq", ".full_name"], _GH_CALL_SECONDS)
            visible = acc.returncode == 0 and (acc.stdout or "").strip().lower() == repo.lower()
        except Exception:  # noqa: BLE001
            visible = False
        if not visible:
            print(f"ingest-merges: no access: {repo}", file=sys.stderr)
            failed += 1
            continue
        try:
            r = _run_gh(["pr", "list", "--repo", repo, "--state", "merged", "--search",
                         f"merged:>={since[:10]}", "--limit", str(args.max), "--json", _LIST_FIELDS],
                        _GH_CALL_SECONDS)
            rows = json.loads(r.stdout) if r.returncode == 0 else None
        except Exception:  # noqa: BLE001 -- a timeout, bad JSON or an OS error
            rows = None
        if not isinstance(rows, list):
            failed += 1
            continue
        listed = []
        for row in rows[:args.max]:
            if not isinstance(row, dict) or isinstance(row.get("number"), bool) \
                    or not isinstance(row.get("number"), int) or row["number"] < 1:
                skipped += 1
                continue
            merged_at = me.utc_time(row.get("mergedAt"))
            if merged_at is None or merged_at < since:
                skipped += 1
                continue
            listed.append((merged_at, row["number"], row))
        known = _merged_keys(fo)
        for merged_at, number, row in sorted(listed, key=lambda t: (t[0], t[1])):
            if (repo, number) in known:
                skipped += 1
                continue
            if _mono() - started >= args.max_seconds:
                stopped = True
                break
            commit = row.get("mergeCommit")
            oid = commit.get("oid") if isinstance(commit, dict) else None
            budget = me.GhBudget(_PER_PR_SECONDS, _run_gh, _mono)
            try:
                data, prov = me.build_merged_event(repo, number, row, oid, budget)
            except Exception:  # noqa: BLE001 -- one bad PR never stops the run
                failed += 1
                continue
            if (repo, number) in _merged_keys(fo):      # re-read just before the write (AC-ARD-1)
                skipped += 1
                continue
            event, _reason = ow.record("merge.result", data, prov, source="foundry-outcome-ingest",
                                       ts=merged_at)
            if event is None:
                failed += 1
            else:
                written += 1
        if stopped:
            break
    print(f"ingest-merges: repos {len(repos)} written {written} skipped {skipped} failed {failed} "
          f"stopped {'yes' if stopped else 'no'}")
    return 0


# --- ingest-releases (charter: foundry-learning-adopter-release-windows) ---------------------------------
_RELEASE_ID_RE = re.compile(r"^[a-z0-9]+(?:[.-][a-z0-9]+)*\Z")
_RELEASE_ID_MAX = 64
_GIT_SECONDS = 30
_HEX40_RE = re.compile(r"^[0-9a-f]{40}\Z")
_LOG_HEAD_RE = re.compile(r"^([0-9a-f]{40}) (\S+)$")


def _git(root, *args):
    """(returncode, stdout) of `git -C root ...`; (None, "") when git is missing or does not answer."""
    try:
        r = subprocess.run(["git", "-C", root, "-c", "core.quotepath=false", *args],
                           capture_output=True, text=True, timeout=_GIT_SECONDS)
    except Exception:  # noqa: BLE001
        return None, ""
    return r.returncode, r.stdout


def _closed_ids(fo_mod):
    events, _skipped = fo_mod.read_events(types=["release.verify"])
    return {e["data"].get("version") for e in events
            if e["data"].get("check") == "release-closed" and e["data"].get("ok") is True}


def _first_completed(root, rel_path, release_id, release_mod):
    """The committer time (UTC) of the first revision of `rel_path` whose state maps to `completed`,
    else None. `git log --follow` also yields the path of the file at each revision. The list is
    reversed here: git does not follow a rename correctly with `--reverse` (it cuts the history short).
    A revision whose `id` names another release (git can follow a near-copy) is passed over."""
    me = _merge_events()
    rc, out = _git(root, "log", "--follow", "--name-only", "--format=%H %cI", "--", rel_path)
    if rc != 0:
        return None
    records, cur = [], None
    for line in out.splitlines():
        m = _LOG_HEAD_RE.match(line)
        if m:
            cur = [m.group(1), m.group(2), None]
            records.append(cur)
        elif line.strip() and cur is not None and cur[2] is None:
            cur[2] = line.strip()
    for sha, when, name in reversed(records):
        rc, text = _git(root, "show", f"{sha}:{name or './' + rel_path}")
        if rc != 0:
            continue
        try:
            doc = release_mod._yl.safe_load(text)
        except Exception:  # noqa: BLE001 -- a revision that does not parse is passed over
            continue
        if not isinstance(doc, dict) or doc.get("id", release_id) != release_id:
            continue
        state = doc.get("state")
        if isinstance(state, str) and release_mod._STATE_READ_SYNONYMS.get(state, state) == "completed":
            return me.utc_time(when)
    return None


def cmd_ingest_releases(args):
    if fo is None:
        return _refuse("the ledger library is unavailable")
    ow = _writers()
    root = fo.ledger_root()
    base = os.path.join(root, ".foundry", "releases")
    try:
        names = sorted(n for n in os.listdir(base) if os.path.isdir(os.path.join(base, n)))
    except OSError:
        names = []
    written = skipped = 0
    candidates = []
    for name in names:
        directory = os.path.join(base, name)
        manifest = os.path.join(directory, "release.yaml")
        real_dir = os.path.realpath(directory)
        ok = bool(_RELEASE_ID_RE.match(name)) and len(name) <= _RELEASE_ID_MAX \
            and os.path.commonpath([os.path.realpath(base), real_dir]) == os.path.realpath(base) \
            and os.path.isfile(manifest) \
            and os.path.commonpath([real_dir, os.path.realpath(manifest)]) == real_dir
        if ok:
            candidates.append((name, manifest))
        else:
            skipped += 1
    rc, inside = _git(root, "rev-parse", "--is-inside-work-tree")
    rc2, shallow = _git(root, "rev-parse", "--is-shallow-repository")
    if rc != 0 or inside.strip() != "true" or rc2 is None or shallow.strip() == "true":
        print(f"ingest-releases: written 0 skipped {skipped + len(candidates)}")
        return 0
    try:
        import foundry_release as release_mod
    except Exception:  # noqa: BLE001 -- no PyYAML or no module: nothing can be read
        print(f"ingest-releases: written 0 skipped {skipped + len(candidates)}")
        return 0
    closed = _closed_ids(fo)
    for name, manifest in candidates:
        try:
            with open(manifest, encoding="utf-8") as fh:
                doc = release_mod._yl.safe_load(fh)
        except Exception:  # noqa: BLE001
            skipped += 1
            continue
        state = doc.get("state") if isinstance(doc, dict) else None
        if not isinstance(state, str) or release_mod._STATE_READ_SYNONYMS.get(state, state) != "completed" \
                or name in closed:
            continue
        rel_path = os.path.relpath(os.path.realpath(manifest), os.path.realpath(root))
        if rel_path.startswith(".."):
            skipped += 1
            continue
        when = _first_completed(root, rel_path, name, release_mod)
        if when is None or name in _closed_ids(fo):
            skipped += 1
            continue
        event, _reason = ow.record("release.verify", {"version": name, "check": "release-closed", "ok": True},
                                   {"release": name}, source="foundry-outcome-ingest", ts=when)
        if event is None:
            skipped += 1
        else:
            written += 1
    print(f"ingest-releases: written {written} skipped {skipped}")
    return 0


def _merge_events():
    if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import foundry_merge_events
    return foundry_merge_events


def _count(text):
    if not re.fullmatch(r"[0-9]{1,9}", text or ""):
        raise argparse.ArgumentTypeError("expected an integer >= 0")
    return int(text)


def cmd_tick(args):
    ow = _writers()
    if not args.deck:
        return _refuse("--deck is empty")
    data = {"deck": args.deck, "agents_started": args.agents_started,
            "longest_calls": args.longest_calls, "items_closed": args.items_closed,
            "basis": "session-reported"}
    ow.record("deck.tick", data, {}, source="foundry-outcome")
    return 0


class _RefusingParser(argparse.ArgumentParser):
    """A value that argparse rejects on a writer verb is a refusal (exit 2, no write)."""

    def error(self, message):
        print(f"outcome: refused: {message}", file=sys.stderr)
        raise SystemExit(2)


def main(argv=None):
    ap = _RefusingParser(description="foundry outcome ledger")
    sub = ap.add_subparsers(dest="verb", required=True)
    q = sub.add_parser("query", help="print ledger events")
    q.add_argument("--type", action="append", default=[], help="event type filter (repeatable)")
    q.add_argument("--since", type=_ts, default=None, help="only events at or after this UTC time")
    q.add_argument("--json", action="store_true", help="print one JSON array")
    q.set_defaults(fn=cmd_query)
    b = sub.add_parser("build", help="append a build.result event")
    b.add_argument("--atom", required=True, help="<release>/<atom>")
    b.add_argument("--result", required=True, help="path of the structured return as JSON, or -")
    b.set_defaults(fn=cmd_build)
    r = sub.add_parser("review", help="append a review.result event")
    r.add_argument("--pr-url", required=True)
    r.add_argument("--findings", required=True, help="path of a findings file, or -")
    r.set_defaults(fn=cmd_review)
    a = sub.add_parser("audit", help="append audit.finding events and one audit.run event")
    a.add_argument("--run-id", required=True, help="the release version")
    a.add_argument("--findings", required=True, help="path of an audit file, or -")
    a.add_argument("--claude-code-version", required=True)
    a.set_defaults(fn=cmd_audit)
    t = sub.add_parser("tick", help="append a deck.tick event")
    t.add_argument("--deck", required=True)
    t.add_argument("--agents-started", required=True, type=_count)
    t.add_argument("--longest-calls", required=True, type=_count)
    t.add_argument("--items-closed", required=True, type=_count)
    t.set_defaults(fn=cmd_tick)
    m = sub.add_parser("ingest-merges", help="write merge.result events from merged PRs on GitHub")
    m.add_argument("--repo", action="append", default=[], type=_repo_arg, help="owner/repo (repeatable)")
    m.add_argument("--since", type=_ts, default=None, help="only PRs merged at or after this UTC time")
    m.add_argument("--max", type=_bounded(1, 1000), default=200, help="most PRs listed per repo")
    m.add_argument("--max-seconds", type=_bounded(1, 86400), default=300, help="stop starting PRs after this")
    m.set_defaults(fn=cmd_ingest_merges)
    rl = sub.add_parser("ingest-releases", help="write release-closed events from the manifest history")
    rl.set_defaults(fn=cmd_ingest_releases)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
