#!/usr/bin/env python3
"""foundry-foreground-wait-warn.py -- PreToolUse(Bash) warning for a wait run in the foreground.

feat-foundry-token-cost-controls (v1.28.0, AC-TCC-6 to AC-TCC-9). A sleep, a polling loop or a status
watch in the foreground blocks the conversation, and every status check is a turn that re-reads the
whole context. This hook adds ONE fixed sentence to the agent's context when it sees such a command.
It NEVER blocks: no permission decision, no input rewrite, never exit 2.

What it reads: the PreToolUse JSON on stdin (at most 1 MiB) and the one environment variable
FOUNDRY_FOREGROUND_WAIT_WARN (the exact value 0 turns the hook off). What it emits: one of three
pinned strings, chosen by category NAME; no part of the command reaches the output. It evaluates,
expands and executes nothing, opens no file, and uses no network.

Categories (the first that matches wins): status-watch, wait-loop, sleep. See the how-to
docs/how-to/token-cost-controls.md. Exit 0 always.
"""
import json
import os
import shlex
import sys

MAX_STDIN = 1048576
MAX_COMMAND = 65536
SLEEP_LIMIT_SECONDS = 10
SEPARATOR_CHARS = frozenset(";&|")
UNIT_SECONDS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}

WARNING = (
    "Foundry token-cost warning (foreground wait: {c}). A wait in the foreground blocks the "
    "conversation, and each status check is a turn that re-reads the whole context. Run the command "
    "with run_in_background: true, or watch it with the Monitor tool; for pull-request checks use "
    "/foundry:merge-when-green with --watch under a Monitor. This is a warning only: the command runs."
)


def _words(command):
    """The words of a command: shlex with punctuation split off, newline as `;`, no comments."""
    try:
        lex = shlex.shlex(command.replace("\n", ";"), posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        lex.commenters = ""
        return list(lex)
    except Exception:  # noqa: BLE001 -- an unparsable command has no words
        return []


def _is_separator(w):
    """A separator word is made only of the characters `;`, `&` and `|`. shlex merges the `;` that a
    newline becomes into a neighbouring operator (`&;`, `&&;`, `;;`), so the whole family counts."""
    return bool(w) and all(ch in SEPARATOR_CHARS for ch in w)


def _is_background(w):
    """True for a separator word that backgrounds the segment before it: it ends in a single `&`
    once the `;` from a newline is dropped. `&&` is the AND operator, not a background."""
    core = w.rstrip(";")
    return core.endswith("&") and not core.endswith("&&")


def _segments(words):
    """[(segment words, backgrounded in the shell)]. A segment is a run between separator words."""
    out, cur = [], []
    for w in words:
        if _is_separator(w):
            out.append((cur, _is_background(w)))
            cur = []
        else:
            cur.append(w)
    out.append((cur, False))
    return [(s, bg) for s, bg in out if s]


def _is_sleep_word(w):
    return w == "sleep" or w.endswith("/sleep")


def _operand_seconds(w):
    """Seconds for a sleep operand, or None when the word is not an operand."""
    if len(w) > 12:
        return None
    if w == "infinity":
        return float("inf")
    body, unit = (w[:-1], w[-1]) if w[-1:] in ("s", "m", "h", "d") else (w, "")
    parts = body.split(".")
    if len(parts) > 2 or not all(p.isascii() and p.isdigit() for p in parts):
        return None
    return float(body) * UNIT_SECONDS[unit]


def _gh_watch(seg):
    for i, w in enumerate(seg):
        if w != "gh":
            continue
        j = i + 1
        if j < len(seg) and seg[j] in ("-R", "--repo"):
            j += 2
        elif j < len(seg) and seg[j].startswith("--repo="):
            j += 1
        if seg[j:j + 2] == ["pr", "checks"] and "--watch" in seg[j + 2:]:
            return True
        if seg[j:j + 2] == ["run", "watch"]:
            return True
    return False


def _kubectl_subcommand_watch(seg):
    for i, w in enumerate(seg):
        if w != "kubectl":
            continue
        rest = seg[i + 1:]
        if "-w" in rest or "--watch" in rest:
            return True
        k = 0
        while k < len(rest):
            if rest[k] in ("-n", "--namespace", "--context", "--kubeconfig"):
                k += 2
                continue
            if rest[k].startswith("-"):
                k += 1
                continue
            break
        if k < len(rest):
            if rest[k] == "wait":
                return True
            if rest[k] == "rollout" and rest[k + 1:k + 2] == ["status"]:
                return True
    return False


def _status_watch(seg):
    if _gh_watch(seg) or _kubectl_subcommand_watch(seg):
        return True
    for i, w in enumerate(seg):
        if w == "logs" and ("-f" in seg[i + 1:] or "--follow" in seg[i + 1:]):
            return True
    if seg[0] == "watch":
        return True
    if seg[0] in ("tail", "journalctl"):
        return any(w in ("-f", "-F") or w.startswith("--follow") for w in seg[1:])
    return False


def _wait_loop(words):
    """`until`/`while`/`for` (the first such word), a later `do`, a later sleep word. One pass, no
    nested search: each index is found from the previous one, so the work is linear in the words."""
    k = next((i for i, w in enumerate(words) if w in ("until", "while", "for")), None)
    if k is None:
        return False
    do = next((i for i in range(k + 1, len(words)) if words[i] == "do"), None)
    if do is None:
        return False
    sl = next((i for i in range(do + 1, len(words)) if _is_sleep_word(words[i])), None)
    if sl is None:
        return False
    done = next((i for i in range(sl + 1, len(words)) if words[i] == "done"), None)
    if done is not None and done + 1 < len(words) and _is_separator(words[done + 1]) \
            and _is_background(words[done + 1]):
        return False  # the whole loop is backgrounded
    return True


def _long_sleep(seg):
    for i, w in enumerate(seg):
        if not _is_sleep_word(w):
            continue
        total, count = 0.0, 0
        for op in seg[i + 1:]:
            secs = _operand_seconds(op)
            if secs is None:
                break
            total += secs
            count += 1
        if count >= 1 and total > SLEEP_LIMIT_SECONDS:
            return True
    return False


def category(command):
    """The matched category of a command, or None."""
    words = _words(command)
    if not words:
        return None
    segs = _segments(words)
    live = [s for s, bg in segs if not bg]
    if any(_status_watch(s) for s in live):
        return "status-watch"
    if _wait_loop(words):
        return "wait-loop"
    if any(_long_sleep(s) for s in live):
        return "sleep"
    return None


def main():
    if os.environ.get("FOUNDRY_FOREGROUND_WAIT_WARN") == "0":
        return
    data = sys.stdin.buffer.read(MAX_STDIN + 1)
    if len(data) > MAX_STDIN:
        return
    event = json.loads(data)
    if not isinstance(event, dict) or event.get("tool_name") != "Bash":
        return
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict) or tool_input.get("run_in_background") is True:
        return
    command = tool_input.get("command")
    if not isinstance(command, str) or len(command.encode("utf-8", "replace")) > MAX_COMMAND:
        return
    cat = category(command)
    if cat is None:
        return
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "additionalContext": WARNING.format(c=cat),
    }}))
    sys.stdout.flush()  # inside the try: a closed pipe is swallowed, never a traceback


if __name__ == "__main__":
    try:
        main()
    except BaseException:  # noqa: BLE001 -- never block, never write to stderr
        pass
    sys.exit(0)
