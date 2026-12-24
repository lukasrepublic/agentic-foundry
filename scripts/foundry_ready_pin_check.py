#!/usr/bin/env python3
"""The required CI check `provenance-ready`.

Server-side twin of the in-session `TaskCreated` Ready hook. For a pull request that names a spec
(`Spec:` line in the body) or changes `.foundry/build-provenance.yaml`, it reads the marker at the
head commit, fetches each pinned workspace commit, and runs `foundry_authz.spec_state` on the pinned
spec and contract. Every code path ends in an explicit `success` or `failure`; a missing input,
a malformed marker, an API error or a timeout is a failure, never a pass.

Public output (log + job summary) carries only `spec_ref` values, pinned SHAs and fixed reason
codes. Free text from `spec_state` is never printed.

The pull request is read only as data through the GitHub API. This script never checks out or
executes pull request content. The token for the private workspace repository is read from the
environment and handed to git through `GIT_CONFIG_*` variables; it is never written to disk.

Environment (main): GH_TOKEN (pull request reads), WS_TOKEN (workspace read), REPO, PR_NUMBER,
HEAD_SHA, WORKSPACE_REPO, GITHUB_STEP_SUMMARY (optional), GITHUB_API_URL / WORKSPACE_GIT_URL (tests).
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass, field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

MARKER_PATH = ".foundry/build-provenance.yaml"
MARKER_MAX_BYTES = 256 * 1024
API_TIMEOUT = 20
GIT_TIMEOUT = 120
_REF_CHARS = re.compile(r"[A-Za-z0-9._/-]+")
_PIN = re.compile(r"^([A-Za-z0-9_.-]+)@([0-9a-f]{40})$")

SUCCESS = "success"
FAILURE = "failure"


class ApiError(Exception):
    """An API or git call failed. `step` names the failed step."""

    def __init__(self, step: str, detail: str = ""):
        super().__init__(step)
        self.step = step
        self.detail = detail


class NotFound(ApiError):
    pass


@dataclass
class Result:
    conclusion: str
    reason: str
    entries: list = field(default_factory=list)  # [(spec_ref, sha)]

    def lines(self) -> list[str]:
        out = [f"provenance-ready: {self.conclusion.upper()} - {self.reason}"]
        for ref, sha in self.entries:
            out.append(f"- {ref} @ {sha}")
        return out


def _fail(reason: str, entries=None) -> Result:
    return Result(FAILURE, reason, list(entries or []))


# --------------------------------------------------------------------------- #
# Applicability
# --------------------------------------------------------------------------- #
def spec_lines(body: str) -> list[str]:
    """Every `Spec: <value>` line of the body, as raw values. Same rule as spec-link-base (`grep '^Spec: .+'`).

    grep splits lines on LF only, so this does too: `str.splitlines()` also splits on CR, VT, FF, NEL and
    U+2028/U+2029, which let a line pass spec-link-base here and be missed (`not applicable`) by this check.
    spec-link-base reads the body through bash command substitution, which drops NUL bytes, so they are
    dropped here too. One trailing CR (a CRLF body from the web editor) is removed from the value; any other
    padding is kept, so an empty or padded value still counts as a Spec line and fails `_normalized_spec_ref`."""
    out = []
    for line in (body or "").replace("\x00", "").split("\n"):
        if line.startswith("Spec: ") and len(line) > len("Spec: "):
            value = line[len("Spec: "):]
            out.append(value[:-1] if value.endswith("\r") else value)
    return out


# --------------------------------------------------------------------------- #
# Marker parsing (pure)
# --------------------------------------------------------------------------- #
def _normalized_spec_ref(ref) -> bool:
    if not isinstance(ref, str) or not ref or ref != ref.strip():
        return False
    # Path characters only: a ref is printed in the check's log and job summary, so a control character
    # (a newline before `::error::`, for example) must never get that far.
    if not _REF_CHARS.fullmatch(ref):
        return False
    if ref.startswith("/") or "\\" in ref or "\x00" in ref:
        return False
    parts = ref.split("/")
    if parts[0] != "specs" or len(parts) < 2:
        return False
    return all(p not in ("", ".", "..") for p in parts)


def parse_marker(raw: bytes) -> tuple[list[tuple[str, str, str]] | None, str]:
    """Return ([(spec_ref, repo, sha)], "") or (None, reason)."""
    import yaml

    if len(raw) > MARKER_MAX_BYTES:
        return None, "marker too large"
    try:
        data = yaml.safe_load(raw.decode("utf-8"))
    except Exception:
        return None, "marker not valid yaml"
    if not isinstance(data, dict):
        return None, "marker not valid yaml"
    auths = data.get("authorizations")
    legacy = data.get("specs")
    entries: list[tuple[str, str, str]] = []
    pins: dict[str, set] = {"a": set(), "l": set()}
    for key, items, field_name in (("a", auths, "foundry_authorized_against"),
                                   ("l", legacy, "spec_commit")):
        if items is None:
            continue
        if not isinstance(items, list):
            return None, f"invalid entry: {field_name} list"
        for i, it in enumerate(items):
            tag = f"{'authorizations' if key == 'a' else 'specs'}[{i}]"
            if not isinstance(it, dict):
                return None, f"invalid entry: {tag}"
            ref = it.get("spec_ref")
            if not ref:
                return None, f"invalid entry: {tag} spec_ref missing"
            if not _normalized_spec_ref(ref):
                return None, f"invalid entry: {tag} spec_ref not normalized"
            pin = it.get(field_name)
            m = _PIN.match(pin) if isinstance(pin, str) else None
            if not m:
                return None, f"invalid entry: {tag} pin malformed"
            entries.append((ref, m.group(1), m.group(2)))
            pins[key].add((ref, m.group(2)))
    if pins["a"] and pins["l"] and pins["a"] != pins["l"]:
        return None, "invalid entry: shapes name different commits"
    if not entries:
        return None, "marker empty"
    seen, uniq = set(), []
    for e in entries:
        if e not in seen:
            seen.add(e)
            uniq.append(e)
    return uniq, ""


# --------------------------------------------------------------------------- #
# The check
# --------------------------------------------------------------------------- #
def run_check(*, repo: str, pr: int, head_sha: str, workspace_repo: str, api, fetcher) -> Result:
    """`api` offers pr_body, pr_files, get_marker, default_branch, compare_status.
    `fetcher.fetch(sha, dest)` materializes the pinned commit as a git checkout in `dest`."""
    try:
        return _run(repo, pr, head_sha, workspace_repo, api, fetcher)
    except ApiError as e:
        return _fail(f"api failure: {e.step}")
    except Exception as e:  # fail closed on anything unforeseen
        return _fail(f"internal error: {type(e).__name__}")


def _run(repo, pr, head_sha, workspace_repo, api, fetcher) -> Result:
    body = api.pr_body(repo, pr)
    named = spec_lines(body)
    if any(not _normalized_spec_ref(n) for n in named):
        return _fail("invalid spec trailer")
    total, files = api.pr_files(repo, pr)
    if total > len(files):
        return _fail("file list truncated")
    touches_marker = MARKER_PATH in files
    if not named and not touches_marker:
        return Result(SUCCESS, "not applicable")

    raw = api.get_marker(repo, head_sha)
    if raw is None:
        return _fail("marker missing")
    entries, why = parse_marker(raw)
    if entries is None:
        return _fail(why)

    shown = [(ref, sha) for ref, _repo, sha in entries]
    ws_name = workspace_repo.split("/")[-1]
    for ref, pin_repo, sha in entries:
        if pin_repo not in (ws_name, workspace_repo):
            return _fail("foreign pin", shown)

    default = api.default_branch(workspace_repo)
    for ref, _r, sha in entries:
        try:
            status = api.compare_status(workspace_repo, default, sha)
        except NotFound:
            return _fail("unknown or unreachable pin", shown)
        if status not in ("behind", "identical"):
            return _fail("unknown or unreachable pin", shown)

    import foundry_authz

    cache: dict[str, str] = {}
    try:
        for ref, _r, sha in entries:
            if sha not in cache:
                dest = tempfile.mkdtemp(prefix="provready-")
                cache[sha] = dest
                fetcher.fetch(sha, dest)
            root = cache[sha]
            spec = os.path.join(root, ref)
            contract = os.path.join(os.path.dirname(spec), "acceptance-contract.yaml")
            if not _inside(root, spec) or not _inside(root, contract):
                return _fail("invalid entry: spec_ref escapes checkout", shown)
            state, _reasons = foundry_authz.spec_state(spec, contract, project_dir=root)
            if state != foundry_authz.READY:
                return _fail(f"spec not ready: {ref}", shown)
    finally:
        for d in cache.values():
            shutil.rmtree(d, ignore_errors=True)

    pinned = {ref for ref, _r, _s in entries}
    if any(n not in pinned for n in named):
        return _fail("named spec not pinned", shown)
    return Result(SUCCESS, "all pinned specs are Ready", shown)


def _inside(root: str, path: str) -> bool:
    """True when `path` resolves inside `root` and no component of it is a symlink."""
    rel = os.path.relpath(path, root)
    if rel.startswith(".."):
        return False
    cur = root
    for part in rel.split(os.sep):
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            return False
    return os.path.realpath(path).startswith(os.path.realpath(root) + os.sep)


# --------------------------------------------------------------------------- #
# Real API client and git fetcher
# --------------------------------------------------------------------------- #
class GitHubApi:
    def __init__(self, pr_token: str, ws_token: str, base: str = "https://api.github.com"):
        self.pr_token, self.ws_token, self.base = pr_token, ws_token, base.rstrip("/")

    def _get(self, path: str, token: str, step: str, accept: str = "application/vnd.github+json"):
        req = urllib.request.Request(self.base + path, headers={
            "Authorization": f"Bearer {token}", "Accept": accept,
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "provenance-ready-check"})
        try:
            with urllib.request.urlopen(req, timeout=API_TIMEOUT) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotFound(step, "404")
            raise ApiError(step, str(e.code))
        except Exception as e:
            raise ApiError(step, type(e).__name__)

    def pr_body(self, repo, pr):
        d = json.loads(self._get(f"/repos/{repo}/pulls/{pr}", self.pr_token, "read pull request"))
        return d.get("body") or ""

    def pr_files(self, repo, pr):
        d = json.loads(self._get(f"/repos/{repo}/pulls/{pr}", self.pr_token, "read pull request"))
        try:
            total = int(d["changed_files"])
        except (KeyError, TypeError, ValueError):
            raise ApiError("read pull request", "changed_files absent")
        files, previous, page, seen = [], [], 1, 0
        while True:
            chunk = json.loads(self._get(f"/repos/{repo}/pulls/{pr}/files?per_page=100&page={page}",
                                         self.pr_token, "read changed files"))
            seen += len(chunk)
            files.extend(f["filename"] for f in chunk)
            previous.extend(f["previous_filename"] for f in chunk if f.get("previous_filename"))
            if len(chunk) < 100 or page >= 30:
                break
            page += 1
        if seen < total:
            return total, files  # truncated: the caller fails closed
        return total, files + previous  # a renamed-away path counts as touched

    def get_marker(self, repo, sha):
        try:
            return self._get(f"/repos/{repo}/contents/{MARKER_PATH}?ref={sha}", self.pr_token,
                             "read marker", accept="application/vnd.github.raw+json")
        except NotFound:
            return None

    def default_branch(self, ws):
        d = json.loads(self._get(f"/repos/{ws}", self.ws_token, "read workspace repository"))
        return d["default_branch"]

    def compare_status(self, ws, base, sha):
        d = json.loads(self._get(f"/repos/{ws}/compare/{base}...{sha}", self.ws_token,
                                 "compare pinned commit"))
        return d.get("status", "")


class GitFetcher:
    """Fetch one commit into `dest` with git. The token travels only in the process environment."""

    def __init__(self, url: str, token: str):
        self.url, self.token = url, token

    def fetch(self, sha: str, dest: str) -> None:
        basic = base64.b64encode(f"x-access-token:{self.token}".encode()).decode()
        env = {k: v for k, v in os.environ.items() if not (k.startswith("GIT_CONFIG") or k.startswith("GIT_TRACE")
                                                          or k == "GIT_CURL_VERBOSE")}
        env.update({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraheader",
                    "GIT_CONFIG_VALUE_0": f"Authorization: basic {basic}",
                    "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"})
        base = ["git", "-c", "core.hooksPath=/dev/null"]
        for args in (["init", "-q", dest],
                     ["-C", dest, "fetch", "-q", "--depth=1", "--no-tags", self.url, sha],
                     ["-C", dest, "checkout", "-q", "--detach", "FETCH_HEAD"]):
            try:
                r = subprocess.run(base + args, env=env, capture_output=True, timeout=GIT_TIMEOUT)
            except Exception:
                raise ApiError("fetch pinned commit")
            if r.returncode != 0:
                raise ApiError("fetch pinned commit")


# --------------------------------------------------------------------------- #
def main(argv=None, env=None) -> int:
    env = os.environ if env is None else env
    need = ("GH_TOKEN", "WS_TOKEN", "REPO", "PR_NUMBER", "HEAD_SHA", "WORKSPACE_REPO")
    missing = [k for k in need if not env.get(k)]
    if missing:
        if "WS_TOKEN" in missing:
            res = _fail("api failure: read token absent")
        else:
            res = _fail("api failure: missing input " + ",".join(m.lower() for m in missing))
    else:
        base = env.get("GITHUB_API_URL", "https://api.github.com")
        ws = env["WORKSPACE_REPO"]
        url = env.get("WORKSPACE_GIT_URL", f"https://github.com/{ws}.git")
        try:
            pr = int(env["PR_NUMBER"])
            res = run_check(repo=env["REPO"], pr=pr, head_sha=env["HEAD_SHA"], workspace_repo=ws,
                            api=GitHubApi(env["GH_TOKEN"], env["WS_TOKEN"], base),
                            fetcher=GitFetcher(url, env["WS_TOKEN"]))
        except ValueError:
            res = _fail("api failure: missing input pr_number")
    text = "\n".join(res.lines())
    print(text)
    summ = env.get("GITHUB_STEP_SUMMARY")
    if summ:
        with open(summ, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    return 0 if res.conclusion == SUCCESS else 1


if __name__ == "__main__":
    sys.exit(main())
