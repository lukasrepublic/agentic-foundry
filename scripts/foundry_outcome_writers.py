#!/usr/bin/env python3
"""foundry_outcome_writers -- shared helpers of the outcome writers (feat-foundry-learning-outcome-writers).

A library, not a CLI. It holds the repo rule, the PR-URL check, the findings-file check and a fail-open
`record` call. The ledger library (`foundry_outcomes`) is imported INSIDE `record`, never at module level,
so a missing library is a write failure and never an import error of a writer.

  PR_URL_RE, SLUG_RE
  pr_url_parts(url)               -> (owner, repo, number) | None
  repo_from_remote(dir, timeout)  -> "owner/repo" | None      (never stores URL user-info)
  repo_rule(pr_url, dir, timeout) -> "owner/repo" | None
  workspace_repos(root)           -> list["owner/repo"]       (the origin of root and of each repos{} entry)
  load_findings(path)             -> list[dict]               (raises FindingsError)
  load_audit(path, run_id, v)     -> (findings, runs)         (raises FindingsError)
  record(type, data, prov, source) -> (event, reason)         (never raises)
  write_report(reason)            -> None                     (one stderr line)
"""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))

PR_URL_RE = re.compile(r"^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/pull/([0-9]+)\Z")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:[.-][a-z0-9]+)*\Z")
_OWNER_REPO = r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?"
_REMOTE_RES = (
    re.compile(r"^https://(?:[^/@\s]*@)?[^/@\s:]+/" + _OWNER_REPO + r"\Z"),
    re.compile(r"^ssh://(?:[^/@\s]*@)?[^/@\s:]+(?::[0-9]+)?/" + _OWNER_REPO + r"\Z"),
    re.compile(r"^[^/@\s:]+@[^/@\s:]+:" + _OWNER_REPO + r"\Z"),
)
GIT_TIMEOUT_SECONDS = 5
SEVERITIES = ("Block", "Risk", "Nit")
STATUSES = ("open", "resolved", "deferred")


class FindingsError(Exception):
    """The input is not a findings file."""


def _safe_segment(seg):
    """An owner or repo name that cannot steer an API path: not `.`/`..`, no leading dot."""
    return bool(seg) and not seg.startswith(".")


def pr_url_parts(url):
    """(owner, repo, number) of a PR URL, else None."""
    if not isinstance(url, str) or len(url) > 300:
        return None
    m = PR_URL_RE.match(url)
    if not m or not (_safe_segment(m.group(1)) and _safe_segment(m.group(2))):
        return None
    return m.group(1), m.group(2), int(m.group(3))


_HOST_RES = (
    re.compile(r"^(?:https|ssh)://(?:[^/@\s]*@)?([^/@\s:]+)"),
    re.compile(r"^[^/@\s:]+@([^/@\s:]+):"),
)


_SSH_HOST_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,252}")


_SSH_LINE_RE = re.compile(r"(\S+?)(?:\s*=\s*|\s+)(.*)")
_SSH_CONFIG_MAX_BYTES = 1 << 20


def _read_ssh_config():
    """The text of `~/.ssh/config`, or None. A regular file only (a FIFO, device or directory gives
    None; O_NONBLOCK so a FIFO never blocks), read up to 1 MiB."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(os.path.expanduser("~/.ssh/config"), flags)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = os.read(fd, _SSH_CONFIG_MAX_BYTES)
    except OSError:
        return None
    finally:
        os.close(fd)
    return data.decode("utf-8", errors="replace")


def _is_github_host(host, timeout=GIT_TIMEOUT_SECONDS):
    """True for `github.com`, or for an SSH host alias that `~/.ssh/config` defines directly in a
    `Host` block whose first `HostName` is `github.com` or `ssh.github.com`. It reads the file only
    (no `Include`, no `Match`) and starts no process. Never raises. `timeout` is unused."""
    try:
        if host.lower() == "github.com":
            return True
        if not _SSH_HOST_RE.fullmatch(host or ""):
            return False
        text = _read_ssh_config()
        if text is None:
            return False
        want = host.lower()
        in_block = False
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            m = _SSH_LINE_RE.match(line)
            key = m.group(1).lower() if m else line.lower()
            args = m.group(2).strip() if m else ""
            if key == "match":
                in_block = False
            elif key == "host":
                in_block = any(
                    p.lower() == want and not any(c in p for c in "*?!")
                    for p in args.replace('"', "").split())
            elif key == "hostname" and in_block:
                return args.replace('"', "").strip().lower() in ("github.com", "ssh.github.com")
        return False
    except Exception:  # noqa: BLE001 -- unreadable or odd file: not GitHub
        return False


def repo_from_remote(directory, timeout=GIT_TIMEOUT_SECONDS, github_only=False):
    """The repo slug of `git -C <dir> remote get-url origin`, else None. Never raises. With
    `github_only`, a remote on any host other than github.com gives None."""
    try:
        t = max(0.1, min(GIT_TIMEOUT_SECONDS, timeout))
        r = subprocess.run(["git", "-C", directory, "remote", "get-url", "origin"],
                           capture_output=True, text=True, timeout=t)
    except Exception:  # noqa: BLE001 -- no git, a timeout or a bad dir: no slug
        return None
    if r.returncode != 0:
        return None
    url = r.stdout.strip()
    if github_only:
        host = next((m.group(1) for m in (rx.match(url) for rx in _HOST_RES) if m), "")
        if not _is_github_host(host, timeout):
            return None
    for rx in _REMOTE_RES:
        m = rx.match(url)
        if m:
            if not (_safe_segment(m.group(1)) and _safe_segment(m.group(2))):
                return None
            return f"{m.group(1)}/{m.group(2)}"
    return None


def repo_rule(pr_url=None, directory=None, timeout=GIT_TIMEOUT_SECONDS):
    """The repo rule: the PR URL's owner and repo, else the origin remote of `directory`."""
    parts = pr_url_parts(pr_url)
    if parts:
        return f"{parts[0]}/{parts[1]}"
    if directory is not None:
        return repo_from_remote(directory, timeout)
    return None


def workspace_repos(root, timeout=GIT_TIMEOUT_SECONDS):
    """AC-ARD-2: the GitHub `owner/repo` set of a workspace, without duplicates. It holds the `origin`
    remote of `root`, then the `origin` of each `repos{}` entry of `.claude/foundry-project.json`
    whose `path` (relative to `root`, inside it) is a git working tree. An entry with no GitHub
    remote, or an unsafe path, is skipped. Never raises."""
    out = []
    try:
        root = os.path.realpath(root)
        slug = repo_from_remote(root, timeout, github_only=True)
        if slug:
            out.append(slug)
        with open(os.path.join(root, ".claude", "foundry-project.json"), encoding="utf-8") as fh:
            repos = json.load(fh).get("repos")
        entries = list(repos.values()) if isinstance(repos, dict) else []
        for entry in entries:
            rel = entry.get("path") if isinstance(entry, dict) else None
            if not isinstance(rel, str) or not rel or os.path.isabs(rel) or "\x00" in rel:
                continue
            path = os.path.realpath(os.path.join(root, rel))
            if path == root or not path.startswith(root + os.sep) \
                    or not os.path.lexists(os.path.join(path, ".git")):
                continue
            slug = repo_from_remote(path, timeout, github_only=True)
            if slug and slug not in out:
                out.append(slug)
    except Exception:  # noqa: BLE001 -- an unreadable config gives the repos found so far
        pass
    return out


def findings_from_obj(obj):
    """Validate a parsed findings file; return the list, or raise FindingsError."""
    if not isinstance(obj, list):
        raise FindingsError("not a JSON array")
    seen = set()
    for i, item in enumerate(obj):
        if not isinstance(item, dict):
            raise FindingsError(f"entry {i} is not an object")
        fid = item.get("id")
        if not isinstance(fid, str) or not fid:
            raise FindingsError(f"entry {i} has no id")
        if item.get("severity") not in SEVERITIES:
            raise FindingsError(f"entry {i} has a bad severity")
        if item.get("status") not in STATUSES:
            raise FindingsError(f"entry {i} has a bad status")
        if fid in seen:
            raise FindingsError(f"entry {i} repeats an id")
        seen.add(fid)
    return obj


def load_findings(path):
    """Read a findings file from a path or from stdin ('-')."""
    try:
        if path == "-":
            raw = sys.stdin.read()
        else:
            with open(path, encoding="utf-8") as fh:
                raw = fh.read()
        obj = json.loads(raw)
    except (OSError, ValueError, UnicodeDecodeError) as e:
        raise FindingsError(f"unreadable: {type(e).__name__}") from e
    return findings_from_obj(obj)


# --- audit input (charter: foundry-learning-retro-audit-input) --------------------------------------
AUDITS = ("prompt-audit", "harness-audit", "doctor-prompt-audit", "skill-doctor")
AUDIT_SEVERITIES = ("high", "medium", "low")
AUDIT_DECISIONS = ("accept", "defer", "reject")
RUN_STATUSES = ("ran", "skipped")
SKIP_REASONS = ("claude-code-below-minimum", "operator-not-run")
HARNESS_AUDIT_MIN = (2, 1, 335)
TARGET_MAX = 200
VERSION_MAX = 64
_FINDING_FIELDS = ("id", "audit", "target", "severity", "decision", "text")


def _version_key(text):
    return tuple(int(p) for p in text.split("."))


def _has_hidden_char(text):
    return any(unicodedata.category(c) in ("Cc", "Cf") for c in text)


def audit_from_obj(obj, run_id, claude_code_version):
    """Validate a parsed audit file; return (findings, runs) or raise FindingsError naming the first fault.
    Nothing is written here: the caller writes only after the whole file passed."""
    retro = _retro()
    for name, value in (("--run-id", run_id), ("--claude-code-version", claude_code_version)):
        if not isinstance(value, str) or len(value) > VERSION_MAX or not retro.VERSION_RE.match(value):
            raise FindingsError(f"{name} is not a version")
    if not isinstance(obj, dict) or not isinstance(obj.get("findings"), list) \
            or not isinstance(obj.get("runs"), list):
        raise FindingsError("not a JSON object with lists findings and runs")
    seen = set()
    findings = []
    for i, item in enumerate(obj["findings"]):
        if not isinstance(item, dict):
            raise FindingsError(f"finding {i} is not an object")
        for key in _FINDING_FIELDS:
            if not isinstance(item.get(key), str):
                raise FindingsError(f"finding {i} has no string {key}")
        fid = item["id"]
        if not retro.ID_RE.match(fid):
            raise FindingsError(f"finding {i} has a bad id")
        if fid in seen:
            raise FindingsError(f"finding {i} repeats id {fid}")
        seen.add(fid)
        if item["audit"] not in AUDITS:
            raise FindingsError(f"finding {fid} has an unknown audit")
        if item["severity"] not in AUDIT_SEVERITIES:
            raise FindingsError(f"finding {fid} has a bad severity")
        if item["decision"] not in AUDIT_DECISIONS:
            raise FindingsError(f"finding {fid} has a bad decision")
        target = item["target"]
        if not target or target.startswith("/") or ".." in target.split("/") or len(target) > TARGET_MAX \
                or _has_hidden_char(target) or retro.valid_text(target):
            raise FindingsError(f"finding {fid} has a bad target")
        if retro.valid_text(item["text"]) or _has_hidden_char(item["text"]):
            raise FindingsError(f"finding {fid} has a bad text")
        findings.append({k: item[k] for k in _FINDING_FIELDS})
    named = set()
    runs = []
    for i, item in enumerate(obj["runs"]):
        if not isinstance(item, dict):
            raise FindingsError(f"run {i} is not an object")
        audit, status, reason = item.get("audit"), item.get("status"), item.get("reason")
        if audit not in AUDITS:
            raise FindingsError(f"run {i} has an unknown audit")
        if audit in named:
            raise FindingsError(f"run {audit} is named twice")
        named.add(audit)
        if status not in RUN_STATUSES:
            raise FindingsError(f"run {audit} has a bad status")
        if status == "skipped" and reason not in SKIP_REASONS:
            raise FindingsError(f"run {audit} is skipped with a bad reason")
        if status == "ran" and "reason" in item:
            raise FindingsError(f"run {audit} ran and holds a reason")
        if status == "ran" and audit == "harness-audit" \
                and _version_key(claude_code_version) < HARNESS_AUDIT_MIN:
            raise FindingsError("harness-audit needs Claude Code 2.1.335 or newer")
        runs.append({"audit": audit, "status": status, **({"reason": reason} if status == "skipped" else {})})
    ran = {r["audit"] for r in runs if r["status"] == "ran"}
    for f in findings:
        if f["audit"] not in ran:
            raise FindingsError(f"finding {f['id']} names audit {f['audit']}, which has no runs entry with status ran")
    return findings, runs


def load_audit(path, run_id, claude_code_version):
    """Read an audit file from a path or from stdin ('-') and validate it."""
    try:
        if path == "-":
            raw = sys.stdin.read()
        else:
            with open(path, encoding="utf-8") as fh:
                raw = fh.read()
        obj = json.loads(raw)
    except (OSError, ValueError, UnicodeDecodeError) as e:
        raise FindingsError(f"unreadable: {type(e).__name__}") from e
    return audit_from_obj(obj, run_id, claude_code_version)


def _retro():
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import importlib
    return importlib.import_module("foundry_retro")


def write_report(reason):
    try:
        sys.stderr.write(f"outcome-ledger: write failed: {reason}\n")
    except Exception:  # noqa: BLE001
        pass


def lib():
    """Import the ledger library (script dir first, so PYTHONSAFEPATH does not hide it)."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import importlib
    return importlib.import_module("foundry_outcomes")


def record(event_type, data, provenance=None, *, source, ts=None, project_dir=None):
    """Append one event. Never raises. Returns (event, None) or (None, reason); a failure also
    prints a write report (an import, call or returned failure is reported here)."""
    try:
        fo = lib()
    except Exception as e:  # noqa: BLE001 -- a missing library is a write failure
        reason = f"import: {type(e).__name__}"
        write_report(reason)
        return None, reason
    try:
        kw = {} if ts is None else {"ts": ts}
        if project_dir is not None:
            kw["project_dir"] = project_dir
        event, reason = fo.append_event(event_type, data, provenance, source=source, **kw)
    except Exception as e:  # noqa: BLE001
        reason = f"other: {type(e).__name__}"
        write_report(reason)
        return None, reason
    if event is None:
        # The library prints its own report; a second line keeps a stubbed or partial failure visible.
        write_report(reason or "unknown")
        return None, reason
    return event, None
