#!/usr/bin/env python3
"""foundry_fork_policy -- the fork-policy resolver and the auto-answer record.

The fork policy is a project setting: the top-level `fork_policy` key of
`.claude/foundry-project.json`, with the closed set {`park`, `two-way-auto`} and the default `park`.
The operator edits the file. No command in this script writes the setting.

  resolve(project_dir=None) -> "park" | "two-way-auto"
      Reads the key through `foundry_project_config._load_project_config`. It returns `park` when
      the file is absent, unreadable, not a JSON object, or holds no `fork_policy` key. It returns
      `park` and writes one warning line to stderr that names the value when the value is outside
      the closed set. It never raises. Auto-answer needs an explicit, valid opt-in (fail-safe).

  record_auto_answer(project_dir, session_id, question, options, chosen, reversibility_rationale,
                     ts=None) -> {"ok": bool, ...}
      Appends one JSON line `{ts, session_id, question, options, chosen, reversibility_rationale}`
      to the append-only log `.foundry/auto-answers.jsonl`. It never rewrites an earlier line. It
      rejects (ok False) when no session id in UUID form resolves from the argument or from
      `CLAUDE_CODE_SESSION_ID`, and it appends nothing in that case.

The fork policy is advisory: it changes which reversible question forks a command-deck tick
auto-answers. It grants no approval and does not touch the merge floor or the git-discipline hook.

CLI: `resolve [--root <dir>]` | `record-auto-answer --question <q> --chosen <opt>
[--options <json-array>] [--rationale <text>] [--session-id <id>] [--root <dir>]`.
`--root` defaults to `CLAUDE_PROJECT_DIR`, else the current directory.
"""
import argparse
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from foundry_project_config import _load_project_config  # noqa: E402

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

FORK_POLICIES = ("park", "two-way-auto")
DEFAULT_FORK_POLICY = "park"

AUTO_ANSWER_LOG_REL = os.path.join(".foundry", "auto-answers.jsonl")


def resolve(project_dir=None):
    """Return the project's fork policy; `park` on every absent, unreadable or invalid value."""
    try:
        cfg = _load_project_config(project_dir)
        if "fork_policy" not in cfg:
            return DEFAULT_FORK_POLICY
        value = cfg["fork_policy"]
        if isinstance(value, str) and value in FORK_POLICIES:
            return value
        print(f"foundry_fork_policy: invalid fork_policy {value!r} in .claude/foundry-project.json; "
              f"using {DEFAULT_FORK_POLICY!r} (valid: {', '.join(FORK_POLICIES)})", file=sys.stderr)
    except Exception:
        pass
    return DEFAULT_FORK_POLICY


def _resolve_session_id(session_id):
    sid = session_id if session_id is not None else os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not sid or not UUID_RE.match(sid):
        return None
    return sid


def record_auto_answer(project_dir, session_id, question, options, chosen, reversibility_rationale,
                       ts=None):
    """Append one auto-answer record; reject-closed (no write) when no valid session id resolves."""
    sid = _resolve_session_id(session_id)
    if sid is None:
        return {"ok": False, "reason": "no/invalid $CLAUDE_CODE_SESSION_ID (reject-closed, no fallback)"}
    rec = {
        "ts": ts or datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "session_id": sid,
        "question": question,
        "options": options,
        "chosen": chosen,
        "reversibility_rationale": reversibility_rationale,
    }
    root = project_dir or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    log_path = os.path.join(root, AUTO_ANSWER_LOG_REL)
    try:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, sort_keys=True) + "\n")
    except OSError as e:
        return {"ok": False, "reason": f"append failed: {e}"}
    return {"ok": True, "record": rec, "path": log_path}


def main():
    ap = argparse.ArgumentParser(description="foundry_fork_policy -- resolve the fork policy; "
                                             "record an auto-answer")
    ap.add_argument("cmd", choices=["resolve", "record-auto-answer"])
    ap.add_argument("--session-id", default=None)
    ap.add_argument("--question", default=None, help="record-auto-answer: the fork's question")
    ap.add_argument("--options", default=None, help="record-auto-answer: JSON array string")
    ap.add_argument("--chosen", default=None, help="record-auto-answer: the chosen option")
    ap.add_argument("--rationale", default=None, help="record-auto-answer: reversibility_rationale")
    ap.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR", os.getcwd()))
    a = ap.parse_args()

    if a.cmd == "resolve":
        print(resolve(a.root))
        return 0

    if not a.question or not a.chosen:
        print("usage: foundry_fork_policy.py record-auto-answer --question <q> --chosen <opt> "
              "[--options <json-array>] [--rationale <text>] [--session-id <id>]", file=sys.stderr)
        return 2
    options = []
    if a.options:
        try:
            options = json.loads(a.options)
        except ValueError:
            print("REJECTED: --options must be a JSON array string", file=sys.stderr)
            return 2
    res = record_auto_answer(a.root, a.session_id, a.question, options, a.chosen, a.rationale or "")
    if res["ok"]:
        print(json.dumps(res["record"], sort_keys=True))
        return 0
    print(f"REJECTED: {res['reason']}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
