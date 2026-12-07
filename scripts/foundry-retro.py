#!/usr/bin/env python3
"""foundry-retro -- the retrospective CLI (feat-foundry-learning-retrospective).

  foundry-retro.py triggers [--json] [--now <ts>]
  foundry-retro.py item add --event <id> --target <path> --text <text> [--repo <owner/repo>]...
  foundry-retro.py item propose <id> --pr-url <url> --metric <name> [--now <ts>] [--repo <owner/repo>]...
  foundry-retro.py release [<version|release-id>] [--json] [--now <ts>] [--deck <id>]... [--repo <owner/repo>]...
  foundry-retro.py analysis <version|release-id> --file <path> [--deck <id>]... [--repo <owner/repo>]...
  foundry-retro.py curate <version|release-id> [--repo <owner/repo>]...

The repo set is the `--repo` options; else `retro.repos` in `.claude/foundry-project.json`; else the
workspace repos; else the plugin repo. The window source is `retro.release_source` (`tag-pin` or
`release-closed`), else chosen from the ledger.

`triggers` exits 3 and prints `no-ledger: run foundry-outcome.py ingest-merges` to stderr when the ledger
has no `merge.result` event. `release` prints the same line, exits 0 and sets `"ledger": "no-ledger"`.

`triggers` and `release` read the outcome ledger and the learning-item store and write nothing. The
other verbs write the store under its lock. A refusal prints `retro error: <reason>` to stderr and
exits 2.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import foundry_retro as fr  # noqa: E402


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        print(f"retro error: {message}", file=sys.stderr)
        sys.exit(2)


def _cell(v):
    return "null" if v is None else str(v)


def cmd_triggers(args):
    rows, status = fr.triggers_status(None, args.now)
    if status == fr.NO_LEDGER:
        print(fr.NO_LEDGER_LINE, file=sys.stderr)
        if args.json:
            print(fr.dumps({"status": fr.NO_LEDGER}))
        return 3
    if args.json:
        print(fr.dumps(rows))
    else:
        for r in rows:
            print(f"{r['event_id']}\t{r['rule']}\t{r['ts']}")
    return 0


def cmd_item_add(args):
    print(fr.add_item(None, args.event, args.target, args.text, repo=args.repo))
    return 0


def cmd_item_propose(args):
    print(fr.propose_item(None, args.id, args.pr_url, args.metric, args.now, repo=args.repo))
    return 0


def cmd_release(args):
    report = fr.release_report(None, args.version, args.now, args.deck, repo=args.repo)
    if report.get("ledger") == fr.NO_LEDGER:
        print(fr.NO_LEDGER_LINE, file=sys.stderr)
    if args.json:
        print(fr.dumps(report))
    else:
        for name in fr.METRIC_NAMES:
            m = report["metrics"][name]
            print("\t".join([name, _cell(m["value"]), m["signal"], m["assessment"]]))
    return 0


def cmd_analysis(args):
    ids = fr.accept_analysis(None, args.version, args.file, args.deck, repo=args.repo)
    print(json.dumps(ids))
    return 0


def cmd_curate(args):
    print(fr.dumps(fr.curate(None, args.version, repo=args.repo)))
    return 0


def _repo_opt(parser):
    parser.add_argument("--repo", action="append", default=[], metavar="OWNER/REPO",
                        help="a repo to count (repeatable); default: retro.repos, the workspace repos, "
                             "else the plugin repo")


def build_parser():
    p = _Parser(prog="foundry-retro.py")
    sub = p.add_subparsers(dest="cmd", parser_class=_Parser, required=True)

    t = sub.add_parser("triggers")
    t.add_argument("--json", action="store_true")
    t.add_argument("--now")
    t.set_defaults(fn=cmd_triggers)

    it = sub.add_parser("item")
    isub = it.add_subparsers(dest="item_cmd", parser_class=_Parser, required=True)
    a = isub.add_parser("add")
    a.add_argument("--event", required=True)
    a.add_argument("--target", required=True)
    a.add_argument("--text", required=True)
    _repo_opt(a)
    a.set_defaults(fn=cmd_item_add)
    pr = isub.add_parser("propose")
    pr.add_argument("id")
    pr.add_argument("--pr-url", required=True)
    pr.add_argument("--metric", required=True)
    pr.add_argument("--now")
    _repo_opt(pr)
    pr.set_defaults(fn=cmd_item_propose)

    r = sub.add_parser("release")
    r.add_argument("version", nargs="?")
    r.add_argument("--json", action="store_true")
    r.add_argument("--now")
    r.add_argument("--deck", action="append", default=[])
    _repo_opt(r)
    r.set_defaults(fn=cmd_release)

    an = sub.add_parser("analysis")
    an.add_argument("version")
    an.add_argument("--file", required=True)
    an.add_argument("--deck", action="append", default=[])
    _repo_opt(an)
    an.set_defaults(fn=cmd_analysis)

    c = sub.add_parser("curate")
    c.add_argument("version")
    _repo_opt(c)
    c.set_defaults(fn=cmd_curate)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except fr.RetroError as e:
        print(f"retro error: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"retro error: os-error: {e.__class__.__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
