#!/usr/bin/env python3
"""foundry-quality -- deterministic code-quality snapshots (feat-foundry-learning-quality-metrics).

  foundry-quality.py capture --scope pr|release [--commit <ref>] [--base <ref>]
                             [--version <v> | --release-id <id>]
                             [--pr <n>] [--repo <owner/repo>] [--repo-dir <d>] [--timeout <s>]
  foundry-quality.py delta (--pr <n> [--repo <owner/repo>] | --version <v> [--prev <p>]) --json
  foundry-quality.py pending --json

`capture` runs the recipes of the selected recipe set in a temporary checkout and appends
`quality.snapshot` events to the outcome ledger. `delta` and `pending` read the ledger and write
nothing. A usage or setup failure prints `quality error: <reason>` to stderr and exits 2.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import foundry_quality as fq  # noqa: E402


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        print(f"quality error: {message}", file=sys.stderr)
        sys.exit(2)


def _dump(obj):
    print(json.dumps(obj, sort_keys=True, separators=(",", ":")))


def cmd_capture(args):
    return fq.capture(args.scope, args.commit, base=args.base, version=args.version, pr=args.pr,
                      repo=args.repo, repo_dir=args.repo_dir, timeout=args.timeout,
                      release_id=args.release_id)


def cmd_delta(args):
    if (args.pr is None) == (args.version is None):
        raise fq.QualityError("give exactly one of --pr and --version")
    if args.pr is not None:
        if not args.pr.isascii() or not args.pr.isdigit() or int(args.pr) < 1:
            raise fq.QualityError("--pr must be a positive integer")
        repo = fq.repo_slug(os.getcwd(), args.repo)
        if not repo:
            raise fq.QualityError("cannot name the repository: pass --repo owner/repo")
        result = fq.pr_delta(repo, int(args.pr))
    else:
        if not fq.VERSION_RE.match(args.version) or (args.prev and not fq.VERSION_RE.match(args.prev)):
            raise fq.QualityError("--version and --prev must look like 1.2.3")
        result = fq.release_delta(None, args.version, args.prev)
    if result is None:
        raise fq.QualityError("no snapshot")
    _dump(result)
    return 0


def cmd_pending(_args):
    _dump(fq.pending())
    return 0


def main(argv=None):
    ap = _Parser(description="foundry quality snapshots")
    sub = ap.add_subparsers(dest="verb", required=True, parser_class=_Parser)
    c = sub.add_parser("capture", help="measure a commit and append quality.snapshot events")
    c.add_argument("--scope", required=True)
    c.add_argument("--commit", default=None)
    c.add_argument("--base", default=None)
    c.add_argument("--version", default=None)
    c.add_argument("--release-id", default=None)
    c.add_argument("--pr", default=None)
    c.add_argument("--repo", default=None)
    c.add_argument("--repo-dir", default=None)
    c.add_argument("--timeout", default=str(fq.DEFAULT_TIMEOUT))
    c.set_defaults(fn=cmd_capture)
    d = sub.add_parser("delta", help="compare two snapshots")
    d.add_argument("--pr", default=None)
    d.add_argument("--repo", default=None)
    d.add_argument("--version", default=None)
    d.add_argument("--prev", default=None)
    d.add_argument("--json", action="store_true")
    d.set_defaults(fn=cmd_delta)
    p = sub.add_parser("pending", help="list unmeasured merged heads and releases")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_pending)
    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except fq.QualityError as e:
        print(f"quality error: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 -- never a traceback; the temporary checkout is already removed
        print(f"quality error: internal failure ({type(e).__name__})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
