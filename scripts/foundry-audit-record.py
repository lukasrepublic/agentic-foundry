#!/usr/bin/env python3
"""foundry-audit-record — record that the §8 adversarial spec-audit ran for a spec (UL-0006).

Run at the END of /foundry:audit. Writes an evidence row bound to the spec's CURRENT content hash
to .foundry/audit-ledger.jsonl, so the Ready gate can fail-closed on an un-audited spec. See
foundry_audit_ledger for the (honest, non-crypto) threat model.

LEDGER v2 (feat-foundry-audit-ledger-taxonomy, AC-ALT-1..3): this CLI writes ONE schema-validated
v2 JSONL row per invocation — a FLAT verdict enum plus an orthogonal `--kill-reason` present IFF
`--verdict killed`, `ts`/`run_id`/`tier`/`rounds`/`findings`/`spec_ref`/`spec_sha256`/a
registry-bound `operator`. The bare string "plateau" is never written by this v2 code path
(AC-ALT-1): an EXPLICIT `--verdict plateau` maps deterministically onto `plateau-clean` (the
corpus's own convention: plateau -> plateau-clean unless the atom was security-flagged, in which
case call this with `--verdict plateau-security` explicitly).

feat-foundry-authorization-audit-ledger-allowlist (AC-ALAL-3): `--verdict` is now REQUIRED —
omitting it is a usage error (argparse exits non-zero) and nothing is appended to the ledger. A
crashed or refused audit run must never be recorded (and therefore never later read) as clean; the
prior default (`plateau-clean` when `--verdict` was omitted) let exactly that happen. The one
in-repo caller that omitted the flag was `tests/test_release.py:339`'s `_authorize()` helper —
NOT foundry-doctor.py, which has no audit-enforcement selftest that invokes this CLI — and that
caller now passes `--verdict plateau-clean` explicitly, in the same change as this fix.

  foundry-audit-record.py --spec <path> --rounds N --operator <id> --verdict <verdict>
      --verdict converged|plateau-clean|plateau-security|needs-reground|needs-operator|
                killed|dedupe-skip|refused|plateau(legacy, mapped)     # REQUIRED
      [--kill-reason watchdog|limit|error]     # required iff --verdict killed
      [--tier <alias>]                         # audit-engine model tier this run executed under
      [--run-id <id>]                          # else best-effort session-derived / generated
      [--findings-new N] [--findings-resolved N] [--findings-open N]

OUTCOME EVENT (feat-foundry-learning-outcome-writers, AC-OWR-2/-3): after the row, one
`spec_review.result` event goes to the outcome ledger. With `--review-dir <dir>` the script reads
`<dir>/round-1.json` .. `round-<k>.json` (findings files written by the spec-review skill) and counts
rounds and findings itself; `--rounds` is then optional and must equal k when given. Without
`--review-dir`, `--rounds` is required and the event carries `counted_by: caller`. A failed ledger
write never changes the output or the exit code.
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import foundry_contract as fc          # noqa: E402
import foundry_audit_ledger as al      # noqa: E402

_ROUND_RE = re.compile(r"^round-([1-9][0-9]*)\.json$")
# Safe path segment, full match (no `$`, so a trailing newline is refused). Any spec stem that fits.
_DIR_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_MAX_ROUND_BYTES = 1 << 20


class ReviewDirError(Exception):
    pass


def _has_symlink_component(path: str) -> bool:
    parts = [p for p in path.split(os.sep) if p]
    cur = os.sep if os.path.isabs(path) else ""
    for part in parts:
        cur = os.path.join(cur, part) if cur else part
        if os.path.islink(cur):
            return True
    return False


def _read_round(path: str):
    import json
    import foundry_outcome_writers as ow
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
    except OSError as e:
        raise ReviewDirError(f"{os.path.basename(path)} is unreadable") from e
    try:
        import stat
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ReviewDirError(f"{os.path.basename(path)} is not a regular file")
        raw = os.read(fd, _MAX_ROUND_BYTES + 1)
    finally:
        os.close(fd)
    if len(raw) > _MAX_ROUND_BYTES:
        raise ReviewDirError(f"{os.path.basename(path)} is too large")
    try:
        return ow.findings_from_obj(json.loads(raw.decode("utf-8")))
    except (ValueError, UnicodeDecodeError, ow.FindingsError) as e:
        raise ReviewDirError(f"{os.path.basename(path)} is not a findings file") from e


_DEVICE_NAMES = frozenset(["CON", "PRN", "AUX", "NUL"]
                          + [f"COM{i}" for i in range(1, 10)] + [f"LPT{i}" for i in range(1, 10)])


def read_review_dir(review_dir: str, spec: str):
    """AC-OWR-3 checks, then the per-round findings lists. Raises ReviewDirError."""
    try:
        import foundry_outcome_writers as ow
        root = ow.lib().ledger_root()
    except Exception as e:  # noqa: BLE001 -- containment cannot be checked: fail closed
        raise ReviewDirError("the ledger root is unavailable") from e
    if _has_symlink_component(review_dir):
        raise ReviewDirError("a component of the path is a symlink")
    real = os.path.realpath(review_dir)
    base = os.path.join(os.path.realpath(root), ".foundry", "spec-reviews")
    if os.path.dirname(real) != base:
        raise ReviewDirError("the dir is not a direct child of <ledger root>/.foundry/spec-reviews/")
    name = os.path.basename(real)
    try:
        listed = os.listdir(base)
    except OSError as e:
        raise ReviewDirError("the spec-reviews dir is unreadable") from e
    if name not in listed:
        raise ReviewDirError("the dir name is not an exact-case entry of <ledger root>/.foundry/spec-reviews/")
    if name.upper() in _DEVICE_NAMES:
        raise ReviewDirError("the dir name is a reserved device name")
    spec_name = os.path.basename(spec)
    stem = spec_name[:-3] if spec_name.endswith(".md") else spec_name
    if name != stem or not _DIR_NAME_RE.fullmatch(name):
        raise ReviewDirError("the dir name is not the spec file name without .md")
    try:
        names = os.listdir(real)
    except OSError as e:
        raise ReviewDirError("the dir is unreadable") from e
    nums = sorted(int(m.group(1)) for m in (_ROUND_RE.match(n) for n in names) if m)
    if 1 not in nums:
        raise ReviewDirError("round-1.json is missing")
    if nums != list(range(1, len(nums) + 1)):
        raise ReviewDirError("the round files are not round-1.json to round-<k>.json")
    return [_read_round(os.path.join(real, f"round-{n}.json")) for n in nums]


def count_rounds(rounds_findings):
    """AC-OWR-2: the counts derived from the per-round findings lists."""
    final = {}
    block_any = set()
    for entries in rounds_findings:
        for e in entries:
            final[e["id"]] = e
            if e["severity"] == "Block":
                block_any.add(e["id"])
    def n(pred):
        return sum(1 for e in final.values() if pred(e))
    return {
        "rounds": len(rounds_findings),
        "findings_total": len(final),
        "findings_resolved": n(lambda e: e["status"] == "resolved"),
        "findings_open": n(lambda e: e["status"] == "open"),
        "findings_deferred": n(lambda e: e["status"] == "deferred"),
        "blocks_total": len(block_any),
        "blocks_open": n(lambda e: e["severity"] == "Block" and e["status"] == "open"),
        "blocks_deferred": n(lambda e: e["severity"] == "Block" and e["status"] == "deferred"),
    }


def _spec_ref_for_event(spec: str) -> str:
    try:
        import foundry_outcome_writers as ow
        root = os.path.realpath(ow.lib().ledger_root())
        real = os.path.realpath(spec)
        if os.path.commonpath([root, real]) == root:
            return os.path.relpath(real, root).replace(os.sep, "/")
    except Exception:  # noqa: BLE001
        pass
    return os.path.basename(spec)


def record_outcome(spec: str, verdict: str, data: dict) -> None:
    """Fail-open (AC-OWR-1): never raises, never changes output or exit code."""
    try:
        import foundry_outcome_writers as ow
        body = dict(data)
        body["verdict"] = verdict
        ow.record("spec_review.result", body, {"spec_ref": _spec_ref_for_event(spec)},
                  source="foundry-audit-record")
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"outcome-ledger: write failed: import: {type(e).__name__}\n")

# AC-ALT-1: the bare string "plateau" is never written by v2 code — an explicit `--verdict
# plateau` maps onto plateau-clean deterministically.
_LEGACY_VERDICT_MAP = {"plateau": "plateau-clean"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--rounds", type=int, default=None,
                    help="number of §8 audit rounds run (>=0; 0 only for a terminus that never "
                         "ran a round, e.g. dedupe-skip/refused). Required without --review-dir; "
                         "must equal the round-file count k with it")
    ap.add_argument("--review-dir", default=None,
                    help="<ledger root>/.foundry/spec-reviews/<spec file name without .md>: the "
                         "round-<n>.json findings files the script counts (AC-OWR-2)")
    ap.add_argument("--operator", required=True)
    ap.add_argument("--verdict", required=True,
                    help="REQUIRED (AC-ALAL-3): converged|plateau-clean|plateau-security|"
                         "needs-reground|needs-operator|killed|dedupe-skip|refused (legacy "
                         "'plateau' accepted, mapped to plateau-clean). Omitting this flag is a "
                         "usage error; nothing is appended to the ledger.")
    ap.add_argument("--kill-reason", default=None, choices=list(al.KILL_REASONS),
                    help="required iff --verdict killed; refused otherwise")
    ap.add_argument("--tier", default="unspecified",
                    help="audit-engine model tier/alias this run executed under")
    ap.add_argument("--run-id", default=None,
                    help="else best-effort session-derived / generated (see foundry_audit_ledger)")
    ap.add_argument("--findings-new", type=int, default=0)
    ap.add_argument("--findings-resolved", type=int, default=0)
    ap.add_argument("--findings-open", type=int, default=0)
    args = ap.parse_args()
    if args.review_dir is None and args.rounds is None:
        ap.error("--rounds is required without --review-dir")

    if not os.path.exists(args.spec):
        print(f"FAIL: spec not found: {args.spec}", file=sys.stderr)
        return 1
    if args.rounds is not None and args.rounds < 0:
        print("FAIL: --rounds must be >= 0", file=sys.stderr)
        return 1

    if args.verdict in _LEGACY_VERDICT_MAP:
        verdict = _LEGACY_VERDICT_MAP[args.verdict]
    elif args.verdict in al.V2_VERDICTS:
        verdict = args.verdict
    else:
        print(f"FAIL: --verdict {args.verdict!r} is not a recognized verdict "
              f"({list(al.V2_VERDICTS)})", file=sys.stderr)
        return 1

    if verdict == "killed" and not args.kill_reason:
        print("FAIL: --verdict killed requires --kill-reason (watchdog|limit|error)", file=sys.stderr)
        return 1
    if verdict != "killed" and args.kill_reason:
        print("FAIL: --kill-reason is only valid together with --verdict killed", file=sys.stderr)
        return 1

    counts = None
    if args.review_dir is not None:
        try:
            counts = count_rounds(read_review_dir(args.review_dir, args.spec))
        except ReviewDirError as e:
            print(f"FAIL: review-dir: {e}", file=sys.stderr)
            return 1
        if args.rounds is not None and args.rounds != counts["rounds"]:
            print(f"FAIL: review-dir: --rounds {args.rounds} differs from the {counts['rounds']} "
                  "round file(s)", file=sys.stderr)
            return 1
        rounds = counts["rounds"]
        findings = {"new": counts["findings_total"], "resolved": counts["findings_resolved"],
                    "open": counts["findings_total"] - counts["findings_resolved"]}
    else:
        rounds = args.rounds
        findings = {"new": args.findings_new, "resolved": args.findings_resolved,
                    "open": args.findings_open}

    operator_id = al.resolve_operator_for_ledger(args.operator)
    spec_hash = fc.spec_sha256(args.spec)
    try:
        row = al.record_audit_v2(spec_ref=args.spec, spec_sha256=spec_hash, rounds=rounds,
                                 operator=operator_id, tier=args.tier, verdict=verdict,
                                 findings=findings, kill_reason=args.kill_reason,
                                 run_id=args.run_id)
    except al.LedgerWriteError as e:
        print(f"FAIL: {e}", file=sys.stderr)
        return 1

    print(f"recorded §8 audit: {args.spec}  spec_sha256={spec_hash[:16]}…  "
          f"rounds={row['rounds']}  verdict={row['verdict']}  run_id={row['run_id']}  "
          f"→ {al.ledger_path()}")
    if counts is not None:
        event = {k: counts[k] for k in ("rounds", "findings_total", "findings_open", "findings_deferred",
                                        "blocks_total", "blocks_open", "blocks_deferred")}
        event["counted_by"] = "review-dir"
    else:
        event = {"rounds": rounds, "findings_total": args.findings_new,
                 "findings_open": args.findings_open, "counted_by": "caller"}
    record_outcome(args.spec, row["verdict"], event)
    return 0


if __name__ == "__main__":
    sys.exit(main())
