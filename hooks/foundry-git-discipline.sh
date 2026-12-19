#!/usr/bin/env bash
# foundry-git-discipline: a PreToolUse(Bash) check for destructive git operations.
# This hook is an early warning, not enforcement. The server ruleset is the control.
# GitHub branch protection on `main` and the `release/*` ruleset refuse a force push, a branch deletion
# and a merge without green checks, from any client; `/foundry:doctor` rows `merge-floor-tier` and
# `merge-floor-token` report whether a repo has them. See docs/merge-floor.md.
#
# It refuses (exit 2, one JSON observation on stdout, one line on stderr):
#   * a force push to a protected branch (`main`, `release/*`, any `--protected` name), with --all, --branches,
#     --mirror, --tags or --prune (or an abbreviation), or with no destination when the current branch or its upstream
#     is protected or cannot be read, or when a git global option (-C, --git-dir, ...), an assignment (GIT_DIR=) or an
#     earlier clause other than a branch-preserving git command can change which branch is pushed;
#   * deletion of a protected branch: git branch -D, git push --delete or :<branch>, git update-ref -d;
#   * `gh pr merge --admin`, the only merge refusal. A plain or --auto merge passes: the server
#     rulesets enforce the required checks. /foundry:merge-when-green is the documented route;
#   * git commit --no-verify (or -n), git filter-repo, git filter-branch, rm -rf on a `.git` path;
#   * with --strict-history only: git reset --hard and git rebase -i.
# It reads every clause (split on ; && || | & and newlines outside quotes) at its command position,
# after NAME=value assignments and the closed wrapper list env, command, builtin, exec, nohup, time,
# sudo and xargs. A path-qualified verb (/usr/bin/git) is the verb.
# Unread (documented, not chased): heredoc bodies; `bash -c`, `sh -c` and `eval` strings; variable
# indirection; aliases; scripts that the command writes and then runs; wrappers outside the closed
# list (for example `ssh`, `watch`, `find -exec`, `parallel`).
#
# Config: only the hooks.json arguments (--protected <a,b>, --strict-history), which only widen.
# Fail-closed: a payload with no command admits; once a command is recovered, a decision step that
# fails, runs past 10 seconds or reaches no verdict blocks. One python3 decision step starts, and from
# it only `git symbolic-ref` and `git config --get` (5 s each, GIT_* removed). No gh, no network.
set -uo pipefail
PROTECTED="main,release/*"; STRICT=0
while [ $# -gt 0 ]; do
  case "$1" in
    --protected) shift; [ $# -gt 0 ] && PROTECTED="$PROTECTED,$1" ;;
    --protected=*) PROTECTED="$PROTECTED,${1#--protected=}" ;;
    --strict-history) STRICT=1 ;;
    *) ;;  # unknown arguments are ignored; none of them turns a block into an admit
  esac
  [ $# -gt 0 ] && shift
done
payload=""
IFS= read -r -d '' payload || true
[ -z "$payload" ] && exit 0
# The decision step, read into a variable by a builtin: one process; bash 3.2 parses this shape.
IFS= read -r -d '' DECIDE <<'PY' || true
import fnmatch, json, os, re, signal, subprocess, sys
ADMIT, BLOCK = 10, 11
prot = [p.strip() for p in sys.argv[1].split(",") if p.strip()] + ["main", "release/*"]
strict = sys.argv[2] == "1"
try:
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
    cmd, cwd = data.get("tool_input", {}).get("command", ""), data.get("cwd", "")
except Exception:
    sys.exit(ADMIT)
if not isinstance(cmd, str) or not cmd.strip():
    sys.exit(ADMIT)
SECRET = re.compile(r"(?i)\b([A-Za-z_][A-Za-z0-9_]*(?:TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|_KEY|_PAT))=(\S+)")
FIX = ("This is a destructive git operation and the hook has no in-session override. If you mean it, "
       "run it yourself in a terminal outside this agent session.")
NAME_DEST = "Name the destination: git push --force-with-lease origin <branch>. A non-protected branch passes."
def block(reason, fix=FIX, retryable=False):
    reason = SECRET.sub(r"\1=<redacted>", reason)
    obs = {"status": "blocked", "guard": "git-discipline", "reason": reason,
           "evidence": [SECRET.sub(r"\1=<redacted>", cmd)[:2000]], "retryable": retryable, "remediation": fix}
    sys.stdout.write(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason},
        "observation": obs}) + "\n" + re.sub(r"[^\x20-\x7e]", " ", "FOUNDRY GIT-DISCIPLINE: BLOCKED - %s %s"
                                             % (reason, fix)) + "\n")
    sys.stdout.flush()
    os._exit(BLOCK)
signal.signal(signal.SIGALRM, lambda *_: block("the decision step ran past 10 seconds (fail-closed).",
                                               "Retry; if it persists, report a framework defect.", True))
signal.alarm(10)
TOK = re.compile("|".join([
    r"(?P<sp>[ \t\r]+)", r"(?P<nl>\n)", r"(?P<hs><<<)",
    r"""(?P<hd><<-?[ \t]*)(?P<dl>(?:'[^']*'|"[^"]*"|\\.|[^\s;&|()<>`'"\\])+)""",
    r"(?P<rd>\d*(?:&>>?|[<>][>&|]*))", r"(?P<op>[;&|()`])", r"(?P<sq>'[^']*')",
    r'(?P<dq>"(?:\\.|[^"\\])*")', r"(?P<es>\\.)", r"""(?P<wd>[^\s;&|()<>`'"\\]+)""", r"(?P<bad>.)"]), re.S)
def skip_bodies(text, i, pending):        # bodies in opener order; an opener with no terminator has none
    for delim, tabs in pending:
        m = re.compile(r"^%s%s$" % ("\t*" if tabs else "", re.escape(delim)), re.M).search(text, i)
        i = m.end() + 1 if m else i
    return i
def scan(text):
    """Clauses of (word, quoted) tokens: quote-aware, heredoc bodies skipped, redirect targets dropped."""
    out, cur, w, drop, pend, bad, i, stk = [], [], None, False, [], False, 0, []
    while i < len(text):
        m = TOK.match(text, i)
        k, v, i = m.lastgroup, m.group(0), m.end()
        if k == "wd" and w is None and v.startswith("#"):          # a comment runs to the end of the line
            i = text.find("\n", m.start()) % (len(text) + 1)
            continue
        if k == "op" and (v == "(" and w and w[0].endswith("$") or v == "`" and not (stk and stk[-1][2] == "`")):
            stk.append((cur, w, v))           # a $(...) or `...` substitution is a clause of its own
            cur, w = [], None
            continue
        if k == "op" and stk and v == {"(": ")", "`": "`"}[stk[-1][2]]:
            out.append(cur + ([w] if w is not None and not drop else []))
            (cur, w, _), drop = stk.pop(), False
            w = ((w or ("", False))[0] + "$(...)", (w or ("", False))[1])   # the outer word is not literal
            continue
        if k in ("sq", "dq", "es", "wd"):
            part = v if k == "wd" else v[1:-1] if k == "sq" else v[1:].strip("\n") if k == "es" else re.sub(
                r'\\([\\"$`])|\\\n', lambda x: x.group(1) or "", v[1:-1])
            w = ((w or ("", False))[0] + part, (w or ("", False))[1] or k in ("sq", "dq"))
            continue
        cur += [w] if w is not None and not drop else []
        drop = drop if w is None else False
        w = None
        if k in ("nl", "op"):
            out, cur, drop = out + ([cur] if cur else []), [], False
            i, pend = (skip_bodies(text, i, pend) if k == "nl" else i), (pend if k == "op" else [])
        elif k in ("rd", "hs"):
            drop = True
        elif k == "dl":
            pend.append((re.sub(r"""['"\\]""", "", m.group("dl")), "-" in m.group("hd")))
        bad = bad or k == "bad"
    cur += [w] if w is not None and not drop else []
    return out + ([cur] if cur else []), bad
WRAPPERS = {"env", "command", "builtin", "exec", "nohup", "time", "sudo", "xargs"}
WRAP_VAL = {"sudo": {"-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-U"}, "env": {"-u", "-C", "-S"},
            "xargs": {"-n", "-I", "-L", "-P", "-s", "-d", "-E", "-a"}}
LEAD = {"{", "}", "!", "if", "then", "do", "else", "elif", "while", "until"}
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
def command_of(cl):                       # index of the command word, and the clause's assignments
    k, assigns = 0, []
    while k < len(cl):
        w = cl[k][0]
        if w in LEAD or ASSIGN.match(w):
            assigns, k = assigns + ([w] if ASSIGN.match(w) else []), k + 1
            continue
        base = w.rsplit("/", 1)[-1]
        if base not in WRAPPERS:
            return k, assigns
        k += 1
        while k < len(cl) and (cl[k][0].startswith("-") or (base == "env" and ASSIGN.match(cl[k][0]))):
            assigns += [cl[k][0]] if ASSIGN.match(cl[k][0]) else []
            k += 2 if cl[k][0] in WRAP_VAL.get(base, ()) else 1
    return None, assigns
def split_sub(words, valopts):            # (global options, subcommand, the words after it)
    k = 0
    while k < len(words):
        if not words[k].startswith("-"):
            return words[:k], words[k].lower(), words[k + 1:]
        k += 2 if words[k] in valopts else 1
    return words, None, []
is_prot = lambda b: any(fnmatch.fnmatchcase(b, p) for p in prot)  # noqa: E731
short_of = lambda flags: "".join(f[1:] for f in flags if not f.startswith("--"))  # noqa: E731
def dest(r):
    r = r[1:] if r.startswith("+") else r
    d = r.split(":", 1)[1] if ":" in r else r
    return d[11:] if d.startswith("refs/heads/") else d[6:] if d.startswith("heads/") else d
def current_branches(remote):
    base = cwd if isinstance(cwd, str) and os.path.isabs(cwd) and os.path.isdir(cwd) else os.getcwd()
    env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": os.environ.get("HOME", "/")}
    def git(*a):
        return subprocess.run(("git",) + a, cwd=base, env=env, capture_output=True, text=True,
                              timeout=5).stdout.strip()
    try:
        b = git("symbolic-ref", "--quiet", "--short", "HEAD")
        if not b:
            raise ValueError("HEAD is detached or the repository cannot be read")
        r = remote or git("config", "--get", "branch.%s.remote" % b) or "origin"
        cfg = [git("config", "--get", k % v) for k, v in (("push.default", ()), ("remote.%s.mirror", r),
                                                            ("remote.%s.push", r))]
        if cfg[0].lower() == "matching" or cfg[1].lower() == "true" or cfg[2]:
            raise ValueError("push.default=matching, a mirror remote or a remote push refspec decides it")
        m = git("config", "--get", "branch.%s.merge" % b)
    except Exception as e:
        block("a force push names no destination and the current branch cannot be read (%s)." % e, NAME_DEST)
    return [b] + ([m[11:] if m.startswith("refs/heads/") else m] if m else [])
FORCE = ("--force", "--force-with-lease", "--force-if-includes")   # git accepts a long option's abbreviation
is_force = lambda f: len(f.split("=")[0]) > 2 and any(x.startswith(f.split("=")[0]) for x in FORCE)  # noqa: E731
WIDE = ("--all", "--branches", "--mirror", "--tags", "--prune")   # pushes many refs; abbreviations count
is_wide = lambda f: len(f) > 2 and any(x.startswith(f) for x in WIDE)  # noqa: E731
def check_push(globs, words, assigns, moved):
    flags, bare, k = [], [], 0
    while k < len(words):
        w = words[k]
        if w == "--":
            bare += words[k + 1:]
            break
        if w.startswith("-") and len(w) > 1:
            flags.append(w)
            k += 2 if w in ("-o", "--push-option", "--repo", "--receive-pack", "--exec") else 1
            continue
        bare, k = bare + [w], k + 1
    refspecs, short = bare[1:], short_of(flags)
    for r in refspecs:
        if ("--delete" in flags or "d" in short or r.startswith(":")) and is_prot(dest(r)):
            block("git push deletes the protected branch %r." % dest(r))
    plus = any(r.startswith("+") for r in refspecs)
    if not ("f" in short or plus or any(is_force(f) or (len(f) > 2 and "--mirror".startswith(f)) for f in flags)):
        return
    if any(is_wide(f) for f in flags):
        block("a force push with --all, --branches, --mirror, --tags or --prune rewrites or deletes many refs, "
              "protected ones and release tags included.")
    if any(re.search(r"[$`*?\[]", b) for b in bare):
        block("a force push whose remote or destination is not a literal word (destination unknown).", NAME_DEST)
    dests = [dest(r) for r in refspecs]
    for d in dests:
        if d not in ("", "HEAD", "@") and is_prot(d):
            block("a force push to the protected branch %r." % d)
    if refspecs and all(d not in ("", "HEAD", "@") for d in dests):
        return
    if moved or globs or assigns:
        block("a force push names no destination, and a git global option, an assignment or an earlier clause "
              "can change the branch it pushes.", NAME_DEST)
    for b in current_branches(bare[0] if bare else None):
        if is_prot(b):
            block("a force push with no destination resolves to the protected branch %r." % b)
GIT_VAL = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env")
COMMIT_VAL = ("-m", "-F", "-C", "-c", "-t", "--message", "--file", "--author", "--date", "--template",
              "--trailer", "--fixup", "--squash")
SAFE_PRIOR = {"add", "commit", "status", "fetch", "log", "diff", "show", "pull", "stash", "tag", "restore", "rm",
              "mv", "merge", "cherry-pick", "revert", "reset", "rebase", "rev-parse", "describe", "ls-files", "grep"}
def check_git(args, assigns, moved):
    globs, sub, words = split_sub([w for w, _ in args], GIT_VAL)
    flags = [w for w in words if w.startswith("-")]
    short = short_of(flags)
    if sub == "push":
        check_push(globs, words, assigns, moved)
    elif sub == "branch":
        if "D" in short or (("d" in short or "--delete" in flags) and ("f" in short or "--force" in flags)):
            for w in words:
                if not w.startswith("-") and is_prot(dest(w)):
                    block("git branch force-deletes the protected branch %r." % dest(w))
    elif sub == "update-ref" and ("-d" in flags or "--delete" in flags):
        refs = [w for w in words if not w.startswith("-")]
        if refs and is_prot(dest(refs[0])):
            block("git update-ref -d deletes the protected branch %r." % dest(refs[0]))
    elif sub == "commit":
        k = 0
        while k < len(words) and words[k] != "--":
            w = words[k]
            if (len(w) > 8 and "--no-verify".startswith(w)) or (w[:1] == "-" and w[1:2] != "-" and "n" in w):
                block("git commit --no-verify skips the repository's commit hooks.",
                      "Commit without --no-verify and fix what the hooks report.")
            k += 2 if w in COMMIT_VAL else 1
    elif sub in ("filter-repo", "filter-branch"):
        block("git %s rewrites history." % sub)
    elif strict and sub == "reset" and "--hard" in words:
        block("git reset --hard (strict history mode is on).")
    elif strict and sub == "rebase" and ("-i" in words or "--interactive" in words):
        block("git rebase -i (strict history mode is on).")
    return sub in SAFE_PRIOR and not (sub == "stash" and "branch" in words) and not (   # keeps the branch
        sub == "rebase" and len([w for w in words if not w.startswith("-")]) > 1)
MERGE_VAL = ("-b", "--body", "-F", "--body-file", "-t", "--subject", "-A", "--author-email",
             "--match-head-commit", "-R", "--repo")
def check_gh(args):
    bare, k = [], 0
    while k < len(args) and len(bare) < 2:
        w = args[k][0]
        k += 2 if w in ("-R", "--repo") else 1
        bare += [] if w.startswith("-") else [w.lower()]
    rest = args[k:]
    admin, j = False, 0
    while bare == ["pr", "merge"] and j < len(rest):   # quoting does not hide it; an option's value is skipped
        w = rest[j][0]
        admin = admin or w == "--admin" or w.startswith("--admin=")
        j += 2 if w in MERGE_VAL else 1
    if admin:
        pr = rest[0][0] if rest and not rest[0][0].startswith("-") else "<pr>"
        block("gh pr merge --admin asks GitHub to bypass the branch rules.",
              "Use /foundry:merge-when-green %s: it waits for green checks, then merges. An admin merge is an "
              "operator action, from the operator's own terminal or the GitHub web interface."
              % re.sub(r"[^\w/:.#<>-]", "", pr)[:200])
def check_rm(args):
    words = [w for w, _ in args]
    flags = [w for w in words if w.startswith("-")]
    short = short_of(flags)
    if ("r" in short or "R" in short or "--recursive" in flags) and ("f" in short or "--force" in flags) and any(
            not w.startswith("-") and w.rstrip("/").rsplit("/", 1)[-1] == ".git" for w in words):
        block("rm -rf on a .git directory destroys the repository's history.")
clauses, open_quote = scan(cmd)
if open_quote:                            # unbalanced quotes: scan again with every quote removed
    clauses, _ = scan(cmd.replace("'", "").replace('"', ""))
moved = False                             # an earlier clause may have changed the directory or branch
for cl in clauses:
    k, assigns = command_of(cl)
    verb, args = (cl[k][0].rsplit("/", 1)[-1].lower(), cl[k + 1:]) if k is not None else ("", [])
    keeps = verb == "git" and check_git(args, assigns, moved)
    if verb == "gh":
        check_gh(args)
    elif verb == "rm":
        check_rm(args)
    moved = moved or not keeps
sys.exit(ADMIT)
PY
out="$(python3 -I -c "$DECIDE" "$PROTECTED" "$STRICT" 2>/dev/null <<<"$payload")"
rc=$?   # 10 admit; 11 block, with the JSON line then the stderr line on stdout
[ "$rc" -eq 10 ] && exit 0
if [ "$rc" -eq 11 ]; then { IFS= read -r j; IFS= read -r e; } <<<"$out"; echo "$j"; echo "$e" >&2; exit 2; fi
case "$payload" in *'"command"'*) ;; *) exit 0 ;; esac   # the decision step failed: fail closed
R="The git-discipline decision step failed (fail-closed)."
printf '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", %s\n' \
  "\"permissionDecisionReason\": \"$R\"}, \"observation\": {\"status\": \"blocked\", \"guard\": \"git-discipline\",\
 \"reason\": \"$R\", \"evidence\": [\"(command withheld: the decision step failed)\"], \"retryable\": true,\
 \"remediation\": \"Retry once python3 runs; if it persists, report a framework defect.\"}}"
echo "FOUNDRY GIT-DISCIPLINE: BLOCKED - $R Retry once python3 runs." >&2
exit 2
