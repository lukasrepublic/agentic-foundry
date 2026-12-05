#!/usr/bin/env python3
"""foundry-outcome -- read the outcome ledger (feat-foundry-learning-outcome-ledger).

  foundry-outcome.py query [--type <type>]... [--since <ts>] [--json]
  foundry-outcome.py build --atom <release>/<atom> --result <path|->
  foundry-outcome.py review --pr-url <url> --findings <path|->
  foundry-outcome.py tick --deck <id> --agents-started <n> --longest-calls <c> --items-closed <k>

`query` prints the events of `.foundry/outcomes.jsonl` (and its segments). It writes nothing and exits 0.
The ledger root follows `foundry_outcomes.ledger_root` (CLAUDE_PROJECT_DIR, else git, else cwd).

`build`, `review` and `tick` append one event each (feat-foundry-learning-outcome-writers). Their input
comes from the session, so each event carries `basis: session-reported`. Each verb keeps only enum
fields and counts. A refused input prints a line that starts with `outcome: refused:` to stderr, exits 2
and writes nothing. A failed ledger write exits 0.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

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
    t = sub.add_parser("tick", help="append a deck.tick event")
    t.add_argument("--deck", required=True)
    t.add_argument("--agents-started", required=True, type=_count)
    t.add_argument("--longest-calls", required=True, type=_count)
    t.add_argument("--items-closed", required=True, type=_count)
    t.set_defaults(fn=cmd_tick)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
