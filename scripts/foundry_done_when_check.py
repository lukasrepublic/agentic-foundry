#!/usr/bin/env python3
"""The required CI check `done-when`: the done_when evidence of a built atom is produced in CI.

Server-side twin of the in-session `TaskCompleted` hook. The hook reads an evidence file that the
builder writes. This check does not trust a file: it runs every `done_when` locator of the atom
itself, and the CI run is the evidence.

Two modes, run in two different jobs of `.github/workflows/done-when.yml`:

  plan  Holds the read-only workspace token. Reads the pull request only as data through the GitHub
        API, reads the marker with the same code as `provenance-ready`, reads the `done_when` list of
        every marker entry from the acceptance contract at its pinned workspace commit, validates the
        list and writes one JSON file (`plan.json`). It checks out and runs nothing from the pull request.
  run   Holds no secret. Reads `plan.json` as data, runs each locator in the pull request checkout
        (a different directory from this script) and writes a redacted job summary.

Every code path ends in an explicit success or failure. Zero locators, an unknown locator kind, a
missing contract, a timeout and an unexpected exception are failures, never a pass.

Environment (plan): GH_TOKEN, WS_TOKEN, REPO, PR_NUMBER, HEAD_SHA, WORKSPACE_REPO, PLAN_OUT,
GITHUB_STEP_SUMMARY (optional), GITHUB_API_URL / WORKSPACE_GIT_URL (tests).
Environment (run): PLAN_FILE, CHECKOUT, GITHUB_STEP_SUMMARY (optional).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import foundry_ready_pin_check as prc  # noqa: E402  (the marker and pin reader shared with provenance-ready)

LOCATOR_TIMEOUT = 15 * 60   # AC-DWC-10: fixed limit per locator
JOB_BUDGET = 45 * 60        # AC-DWC-10: below the platform timeout-minutes of the run job
TAIL_LINES = 40
OUTPUT_KEEP_BYTES = 256 * 1024
PLAN_MAX_BYTES = 1024 * 1024
KINDS = ("test", "cli", "file", "checkpoint")
SURFACES = ("test", "cli", "file")
_LOCATOR = re.compile(r"^(test|cli|file|checkpoint):.+")
_SHA = re.compile(r"^[0-9a-f]{40}$")
_PASSED = re.compile(r"(\d+) passed")
CHARTER_PREFIX = "specs/charters/"
# The environment a locator gets. No token of any kind is ever in it.
_ENV_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "VIRTUAL_ENV", "CI")

SUCCESS, FAILURE = prc.SUCCESS, prc.FAILURE


# --------------------------------------------------------------------------- #
# Redaction and text hygiene
# --------------------------------------------------------------------------- #
_REDACTIONS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]+"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]+"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{8,}"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=\-]+"),
)


def redact(text: str) -> str:
    for rx in _REDACTIONS:
        text = rx.sub("[REDACTED]", text)
    return text


def _clean(text, limit: int = 200) -> str:
    """Printable ASCII only, so a locator text cannot inject a workflow command or a fence into a log."""
    s = "".join(c if 32 <= ord(c) < 127 else "?" for c in str(text))
    return s.replace("`", "'")[:limit]


# --------------------------------------------------------------------------- #
# Plan mode
# --------------------------------------------------------------------------- #
class DoneWhenApi(prc.GitHubApi):
    """The provenance-ready API client plus the two commits the `cli:` variables need."""

    def pr_shas(self, repo, pr):
        """(PRE_CHANGE_SHA, BASELINE_SHA): the merge base of the pull request, and the base branch head."""
        d = json.loads(self._get(f"/repos/{repo}/pulls/{pr}", self.pr_token, "read pull request"))
        try:
            base, head = d["base"]["sha"], d["head"]["sha"]
        except (KeyError, TypeError):
            raise prc.ApiError("read pull request", "base or head absent")
        c = json.loads(self._get(f"/repos/{repo}/compare/{base}...{head}", self.pr_token, "read merge base"))
        try:
            mb = c["merge_base_commit"]["sha"]
        except (KeyError, TypeError):
            raise prc.ApiError("read merge base", "absent")
        return mb, base


def _plan(status, reason, **extra) -> dict:
    out = {"version": 1, "status": status, "reason": reason, "entries": [], "locators": [],
           "pre_change_sha": "", "baseline_sha": ""}
    out.update(extra)
    return out


def _fail(reason, **extra) -> dict:
    return _plan(FAILURE, reason, **extra)


def plan_check(*, repo, pr, head_sha, workspace_repo, api, fetcher) -> dict:
    try:
        return _plan_check(repo, pr, head_sha, workspace_repo, api, fetcher)
    except prc.ApiError as e:
        return _fail(f"api failure: {_clean(e.step)}")
    except Exception as e:  # fail closed on anything unforeseen
        return _fail(f"internal error: {type(e).__name__}")


def _load_contract(root, ref):
    import yaml

    spec = os.path.join(root, ref)
    path = os.path.join(os.path.dirname(spec), "acceptance-contract.yaml")
    if not prc._inside(root, path):
        return None, "contract missing"
    if not os.path.isfile(path):
        return None, "contract missing"
    try:
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh.read())
    except Exception:
        return None, "contract invalid"
    if not isinstance(data, dict):
        return None, "contract invalid"
    return data, ""


def _plan_check(repo, pr, head_sha, workspace_repo, api, fetcher) -> dict:
    body = api.pr_body(repo, pr)
    named = prc.spec_lines(body)
    if any(not prc._normalized_spec_ref(n) for n in named):
        return _fail("invalid spec trailer")
    if any(n.startswith(CHARTER_PREFIX) for n in named):
        return _plan(SUCCESS, "not applicable")
    total, files = api.pr_files(repo, pr)
    if total > len(files):
        return _fail("file list truncated")
    touches_marker = prc.MARKER_PATH in files
    raw = api.get_marker(repo, head_sha)
    if not named and not touches_marker and raw is None:
        return _plan(SUCCESS, "not applicable")
    if raw is None:
        return _fail("marker missing")
    entries, why = prc.parse_marker(raw)
    if entries is None:
        return _fail(why)
    shown = [[ref, sha] for ref, _r, sha in entries]
    ws_name = workspace_repo.split("/")[-1]
    for ref, pin_repo, sha in entries:
        if pin_repo not in (ws_name, workspace_repo):
            return _fail("foreign pin", entries=shown)
    default = api.default_branch(workspace_repo)
    for ref, _r, sha in entries:
        try:
            status = api.compare_status(workspace_repo, default, sha)
        except prc.NotFound:
            return _fail("unknown or unreachable pin", entries=shown)
        if status not in ("behind", "identical"):
            return _fail("unknown or unreachable pin", entries=shown)
    pinned = {ref for ref, _r, _s in entries}
    if any(n not in pinned for n in named):
        return _fail("named spec not pinned", entries=shown)

    locators, seen = [], set()
    cache: dict[str, str] = {}
    try:
        for ref, _r, sha in entries:
            if sha not in cache:
                dest = tempfile.mkdtemp(prefix="donewhen-")
                cache[sha] = dest
                fetcher.fetch(sha, dest)
            contract, why = _load_contract(cache[sha], ref)
            if contract is None:
                return _fail(f"{why}: {ref}", entries=shown)
            dw = contract.get("done_when")
            if not isinstance(dw, list):
                return _fail(f"contract invalid: {ref}", entries=shown)
            cps = contract.get("checkpoints")
            cps = cps if isinstance(cps, list) else []
            for item in dw:
                if not isinstance(item, str) or not _LOCATOR.match(item):
                    return _fail(f"invalid locator: {_clean(item)}", entries=shown)
                cp = None
                if item.startswith("checkpoint:"):
                    ac = item[len("checkpoint:"):].strip()
                    for c in cps:
                        if isinstance(c, dict) and c.get("ac_id") == ac:
                            cp = {k: c.get(k) for k in ("ac_id", "surface", "locator", "expect")}
                            break
                    if cp is None:
                        return _fail(f"unknown checkpoint: {_clean(item)}", entries=shown)
                key = (item, json.dumps(cp, sort_keys=True, default=str))
                if key not in seen:
                    seen.add(key)
                    locators.append({"locator": item, "checkpoint": cp})
    finally:
        for d in cache.values():
            shutil.rmtree(d, ignore_errors=True)
    if not locators:
        return _fail("no locators", entries=shown)
    pre, base = api.pr_shas(repo, pr)
    if not (_SHA.match(pre or "") and _SHA.match(base or "")):
        return _fail("api failure: read merge base", entries=shown)
    return _plan(SUCCESS, "applicable", entries=shown, locators=locators,
                 pre_change_sha=pre, baseline_sha=base)


def validate_plan(data):
    """Return (plan, "") for a well-formed plan, else (None, reason). The run job treats the file as data."""
    if not isinstance(data, dict) or data.get("version") != 1:
        return None, "plan invalid"
    if data.get("status") not in (SUCCESS, FAILURE):
        return None, "plan invalid"
    if data["status"] == FAILURE:
        return data, ""
    if data.get("reason") == "not applicable":
        return data, ""
    locs = data.get("locators")
    if not isinstance(locs, list) or not locs:
        return None, "plan invalid: no locators"
    for it in locs:
        if not isinstance(it, dict) or not isinstance(it.get("locator"), str) or not _LOCATOR.match(it["locator"]):
            return None, "plan invalid: locator"
        cp = it.get("checkpoint")
        if it["locator"].startswith("checkpoint:") and not isinstance(cp, dict):
            return None, "plan invalid: checkpoint"
    for k in ("pre_change_sha", "baseline_sha"):
        if not _SHA.match(str(data.get(k, ""))):
            return None, "plan invalid: sha"
    return data, ""


# --------------------------------------------------------------------------- #
# Run mode
# --------------------------------------------------------------------------- #
@dataclass
class Outcome:
    locator: str
    kind: str
    status: str = "not met"
    reason: str = ""
    exit_code: int | None = None
    duration: float = 0.0
    tail: list = field(default_factory=list)
    baseline: str = ""

    @property
    def met(self) -> bool:
        return self.status == "met"


def _env(extra: dict) -> dict:
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    env.update(extra)
    return env


def _exec(argv, cwd, env, timeout):
    """Run one command in its own process group. Returns (rc, output, timed_out)."""
    p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, start_new_session=True)
    try:
        out, _ = p.communicate(timeout=timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            p.kill()
        out, _ = p.communicate()
        timed_out = True
    text = (out or b"")[-OUTPUT_KEEP_BYTES:].decode("utf-8", "replace")
    return (None if timed_out else p.returncode), text, timed_out


def _tail(text: str) -> list:
    lines = redact(text).splitlines()
    return [_clean(ln, 400) for ln in lines[-TAIL_LINES:]]


def _passed(text: str) -> int:
    """Passed-test count from pytest's final summary line only."""
    lines = [x for x in text.splitlines() if x.strip()]
    m = _PASSED.search(lines[-1]) if lines else None
    return int(m.group(1)) if m else 0


def _safe_rel(path: str) -> bool:
    return bool(path) and not os.path.isabs(path) and not path.startswith("-") and ".." not in path.split("/") \
        and "\x00" not in path


def _file_ok(root: str, rel: str) -> bool:
    if not _safe_rel(rel):
        return False
    real = os.path.realpath(os.path.join(root, rel))
    if not real.startswith(os.path.realpath(root) + os.sep):
        return False
    return os.path.isfile(real) and os.path.getsize(real) > 0


def _run_test(root, target, env, timeout):
    """-> (met, rc, text, timed_out, passed_count)"""
    if not _safe_rel(target.split("::", 1)[0]):
        return False, None, "invalid path", False, 0
    rc, text, to = _exec(["python3", "-m", "pytest", target], root, env, timeout)
    n = _passed(text)
    return (rc == 0 and n >= 1), rc, text, to, n


def _run_cli(root, cmd, env, timeout):
    rc, text, to = _exec(["bash", "-u", "-c", cmd], root, env, timeout)
    return rc == 0, rc, text, to


def run_one(item: dict, root: str, env: dict, timeout: float, baseline_root=None) -> Outcome:
    loc = item["locator"]
    kind, _, arg = loc.partition(":")
    o = Outcome(loc, kind)
    t0 = time.monotonic()
    try:
        if kind == "test":
            met, rc, text, to, _n = _run_test(root, arg, env, timeout)
            o.exit_code, o.tail = rc, _tail(text)
            if to:
                o.reason = "timeout"
            elif met:
                o.status = "met"
            else:
                o.reason = "no passed test" if rc == 0 else "tests failed"
        elif kind == "cli":
            met, rc, text, to = _run_cli(root, arg, env, timeout)
            o.exit_code, o.tail = rc, _tail(text)
            if to:
                o.reason = "timeout"
            elif met:
                o.status = "met"
            else:
                o.reason = "command failed"
        elif kind == "file":
            if _file_ok(root, arg):
                o.status = "met"
            else:
                o.reason = "not a non-empty regular file inside the checkout"
        elif kind == "checkpoint":
            _run_checkpoint(o, item.get("checkpoint") or {}, root, env, timeout, baseline_root)
        else:
            o.reason = "unsupported locator"
    except Exception as e:
        o.status, o.reason = "not met", f"internal error: {type(e).__name__}"
    o.duration = time.monotonic() - t0
    return o


def _count(surface, locator, root, env, timeout):
    """-> (count, rc, text, timed_out)"""
    if surface == "test":
        met, rc, text, to, n = _run_test(root, locator, env, timeout)
        return n, rc, text, to
    if surface == "cli":
        _m, rc, text, to = _run_cli(root, locator, env, timeout)
        return (_passed(text) if rc == 0 else 0), rc, text, to
    ok = _file_ok(root, locator)
    return (1 if ok else 0), 0 if ok else 1, "", False


def _run_checkpoint(o, cp, root, env, timeout, baseline_root):
    surface = str(cp.get("surface", "")).split(":", 1)[0]
    if surface not in SURFACES:
        o.reason = "unsupported surface"
        return
    exp = cp.get("expect")
    exp = exp if isinstance(exp, dict) else {}
    value = exp.get("value")
    if exp.get("op") != "count_gte" or not isinstance(value, int) or isinstance(value, bool):
        o.reason = "unsupported expect"
        return
    locator = str(cp.get("locator", ""))
    n, rc, text, to = _count(surface, locator, root, env, timeout)
    o.exit_code, o.tail = rc, _tail(text)
    if exp.get("baseline") == "pre-change":
        if baseline_root:
            bn, _rc, _t, bto = _count(surface, locator, baseline_root, env, timeout)
            o.baseline = "timeout" if bto else str(bn)
        else:
            o.baseline = "unavailable"
    if to:
        o.reason = "timeout"
    elif n >= value:
        o.status = "met"
    else:
        o.reason = f"count {n} below {value}"


def execute(plan: dict, root: str, *, timeout=LOCATOR_TIMEOUT, budget=JOB_BUDGET, baseline_root=None,
            clock=time.monotonic) -> list:
    env = _env({"PRE_CHANGE_SHA": plan["pre_change_sha"], "BASELINE_SHA": plan["baseline_sha"]})
    start = clock()
    out = []
    for item in plan["locators"]:
        remaining = budget - (clock() - start)
        if remaining <= 0:
            kind = item["locator"].partition(":")[0]
            out.append(Outcome(item["locator"], kind, reason="job budget exhausted"))
            continue
        out.append(run_one(item, root, env, min(timeout, remaining), baseline_root))
    return out


def verdict(outcomes: list) -> str:
    return SUCCESS if outcomes and all(o.met for o in outcomes) else FAILURE


def render_summary(plan: dict, outcomes: list) -> str:
    lines = [f"done-when: {verdict(outcomes).upper()} - {len(outcomes)} locator(s)"]
    for ref, sha in plan.get("entries", []):
        lines.append(f"- {_clean(ref)} @ {_clean(sha, 40)}")
    for o in outcomes:
        code = "none" if o.exit_code is None else str(o.exit_code)
        reason = f" ({o.reason})" if o.reason else ""
        base = f", baseline {o.baseline}" if o.baseline else ""
        lines.append("")
        lines.append(f"### {o.kind}: {_clean(o.locator)}")
        lines.append(f"status {o.status}{reason}; exit code {code}; {o.duration:.1f}s{base}")
        lines.append("```")
        lines.extend(o.tail)
        lines.append("```")
    return redact("\n".join(lines))


# --------------------------------------------------------------------------- #
def _emit(text: str, env) -> None:
    print(text.splitlines()[0] if text else "")
    summ = env.get("GITHUB_STEP_SUMMARY")
    if summ:
        with open(summ, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")


def fork_refusal(env):
    """Return a failing plan when the head repository is not the base repository, else None. Runs before any read."""
    head, repo = env.get("HEAD_REPO") or "", env.get("REPO") or ""
    if not head or not repo or head.casefold() != repo.casefold():
        return _fail("fork pull request refused")
    return None


def main_plan(env) -> int:
    need = ("GH_TOKEN", "WS_TOKEN", "REPO", "PR_NUMBER", "HEAD_SHA", "WORKSPACE_REPO", "PLAN_OUT")
    missing = [k for k in need if not env.get(k)]
    refused = fork_refusal(env)
    if refused is not None:
        plan = refused
    elif missing:
        if "WS_TOKEN" in missing:
            plan = _fail("api failure: read token absent")
        else:
            plan = _fail("api failure: missing input " + ",".join(m.lower() for m in missing))
    else:
        ws = env["WORKSPACE_REPO"]
        base = env.get("GITHUB_API_URL", "https://api.github.com")
        url = env.get("WORKSPACE_GIT_URL", f"https://github.com/{ws}.git")
        try:
            plan = plan_check(repo=env["REPO"], pr=int(env["PR_NUMBER"]), head_sha=env["HEAD_SHA"],
                              workspace_repo=ws, api=DoneWhenApi(env["GH_TOKEN"], env["WS_TOKEN"], base),
                              fetcher=prc.GitFetcher(url, env["WS_TOKEN"]))
        except ValueError:
            plan = _fail("api failure: missing input pr_number")
    out = env.get("PLAN_OUT")
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(plan, fh)
    n = len(plan["locators"])
    _emit(f"done-when plan: {plan['status'].upper()} - {_clean(plan['reason'])} ({n} locator(s))", env)
    return 0 if plan["status"] == SUCCESS else 1


def main_run(env) -> int:
    path, root = env.get("PLAN_FILE"), env.get("CHECKOUT")
    try:
        if not path or not root or os.path.getsize(path) > PLAN_MAX_BYTES:
            raise ValueError("plan input")
        with open(path, encoding="utf-8") as fh:
            plan, why = validate_plan(json.load(fh))
    except Exception:
        plan, why = None, "plan unreadable"
    if plan is None:
        _emit(f"done-when: FAILURE - {why}", env)
        return 1
    if plan["status"] == FAILURE:
        _emit(f"done-when: FAILURE - {_clean(plan.get('reason', ''))}", env)
        return 1
    if plan.get("reason") == "not applicable":
        _emit("done-when: SUCCESS - not applicable", env)
        return 0
    wt = None
    try:
        tmp = tempfile.mkdtemp(prefix="donewhen-base-")
        r = subprocess.run(["git", "-C", root, "worktree", "add", "--detach", os.path.join(tmp, "w"),
                            plan["pre_change_sha"]], capture_output=True, timeout=300)
        wt = os.path.join(tmp, "w") if r.returncode == 0 else None
    except Exception:
        wt = None
    outcomes = execute(plan, root, baseline_root=wt)
    text = render_summary(plan, outcomes)
    _emit(text, env)
    return 0 if verdict(outcomes) == SUCCESS else 1


def main(argv=None, env=None) -> int:
    env = os.environ if env is None else env
    argv = sys.argv[1:] if argv is None else argv
    mode = argv[0] if argv else ""
    try:
        if mode == "plan":
            return main_plan(env)
        if mode == "run":
            return main_run(env)
    except Exception as e:  # fail closed
        print(f"done-when: FAILURE - internal error: {type(e).__name__}")
        return 1
    print("usage: foundry_done_when_check.py plan|run")
    return 2


if __name__ == "__main__":
    sys.exit(main())
