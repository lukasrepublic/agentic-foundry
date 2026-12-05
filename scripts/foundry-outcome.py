#!/usr/bin/env python3
"""foundry-outcome -- read the outcome ledger (feat-foundry-learning-outcome-ledger).

  foundry-outcome.py query [--type <type>]... [--since <ts>] [--json]

Prints the events of `.foundry/outcomes.jsonl` (and its segments). Writes nothing and exits 0.
The ledger root follows `foundry_outcomes.ledger_root` (CLAUDE_PROJECT_DIR, else git, else cwd).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import foundry_outcomes as fo  # noqa: E402

_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _ts(value):
    if not _TS_RE.match(value):
        raise argparse.ArgumentTypeError("expected a UTC time like 2026-01-31T12:00:00Z")
    return value


def cmd_query(args):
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


def main(argv=None):
    ap = argparse.ArgumentParser(description="foundry outcome ledger")
    sub = ap.add_subparsers(dest="verb", required=True)
    q = sub.add_parser("query", help="print ledger events")
    q.add_argument("--type", action="append", default=[], help="event type filter (repeatable)")
    q.add_argument("--since", type=_ts, default=None, help="only events at or after this UTC time")
    q.add_argument("--json", action="store_true", help="print one JSON array")
    q.set_defaults(fn=cmd_query)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
