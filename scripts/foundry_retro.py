#!/usr/bin/env python3
"""foundry_retro -- the retrospective library (feat-foundry-learning-retrospective).

The factory learns from its own outcomes in small, checked steps. This library reads the outcome
ledger (only through `foundry_outcomes.read_events`) and computes: retro triggers, the learning-item
store, delivery and quality metrics per release, XmR signals, the release report, the analysis
acceptance step, curation, the effect check and the derived sign-off outcome.

Every status, counter, vote, metric, signal and exit code is derived without reading the content of
model-written text (an item `text`, a `later_texts` entry, an analysis `observation` or
recommendation `text`). The only operations on that text are the valid-text checks, storing,
copying and printing (AC-RTR-14).

The library imports no network module.
"""
from __future__ import annotations

import errno
import fcntl
import fnmatch
import hashlib
import importlib
import json
import os
import re
import statistics
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))

STORE_NAME = "learning-items.json"
LOCK_NAME = "learning-items.lock"
LOCK_TIMEOUT_SECONDS = 5.0
TRIGGER_DAYS = 90
EXPIRY_DAYS = 90
SIGNOFF_DAYS = 14
MIN_SAMPLE = 5
SERIES_MAX = 20
RUN_LENGTH = 8
SEEN_FOR_PROPOSAL = 3
FLAG_AFTER_MEASURED = 3
FLAG_AFTER_MEASURED_TRENDING = 8
TEXT_MAX = 280

TS_FMT = "%Y-%m-%dT%H:%M:%SZ"
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
VERSION_RE = re.compile(r"^\d+(\.\d+)*\Z")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}\Z")
TARGET_RE = re.compile(r"^(skills|context|scripts|hooks|agents|schema|templates|workflows|docs)/")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
RELEASE_ID_RE = re.compile(r"^[a-z0-9]+(?:[.-][a-z0-9]+)*\Z")
RELEASE_ID_MAX = 64
SOURCES = ("tag-pin", "release-closed")
NO_LEDGER = "no-ledger"
NO_LEDGER_LINE = "no-ledger: run foundry-outcome.py ingest-merges"
PR_URL_RE = re.compile(r"^https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/pull/([0-9]+)$")

METRICS = (
    ("lead_time_hours", "lower"),
    ("spec_to_build_hours", "none"),
    ("build_hours", "none"),
    ("review_hours", "none"),
    ("ci_wait_hours", "lower"),
    ("merge_wait_hours", "lower"),
    ("merge_rate", "higher"),
    ("ci_first_pass_rate", "higher"),
    ("spec_review_rounds", "lower"),
    ("fix_rounds_per_pr", "lower"),
    ("review_blocks_per_pr", "lower"),
    ("rework_rate", "lower"),
    ("cost_per_merged_pr", "lower"),
    ("coverage_line_pct", "higher"),
    ("tests_failed", "lower"),
    ("static_findings", "lower"),
    ("complex_functions", "lower"),
    ("duplication_pct", "lower"),
    ("new_code_coverage_pct_mean", "higher"),
    ("new_static_findings_per_pr", "lower"),
    ("size_lines", "none"),
)
STAGE_METRICS = ("spec_to_build_hours", "build_hours", "review_hours", "ci_wait_hours", "merge_wait_hours")
METRIC_NAMES = tuple(n for n, _d in METRICS)
DIRECTION = dict(METRICS)

MEASUREMENT_PATHS = (
    "scripts/foundry-merge-when-green.py",
    "scripts/foundry_merge_events.py",
    "scripts/foundry-audit-record.py",
    "scripts/foundry-cut-release.py",
    "scripts/foundry_blocker_check.py",
    "scripts/foundry_release.py",
    "scripts/foundry_outcomes*",
    "scripts/foundry-outcome*",
    "scripts/foundry_quality*",
    "scripts/foundry-quality*",
    "scripts/foundry_retro*",
    "scripts/foundry-retro*",
    "schema/outcome-event*",
    "skills/spec-review/**",
    "skills/review/**",
)

ITEM_KEYS = (
    "id", "rule", "target", "text", "later_texts", "source_event_ids", "analysis_refs", "metric",
    "seen", "helpful", "harmful", "status", "unmeasured", "trending", "created_ts", "last_seen_ts",
    "proposal", "adopted_release", "checked_releases",
)
RULES = ("revert-or-hotfix", "ci-fail", "review-block", "spec-review-long", "escalation",
         "audit-finding")
VOTING_STATUSES = ("adopted", "effective", "flagged-revert")


class RetroError(Exception):
    """A refusal. The CLI prints `retro error: <message>` and exits 2."""


def _sibling(name):
    """Sibling import that survives PYTHONSAFEPATH (the script dir is not on sys.path[0] then)."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    return importlib.import_module(name)


def dumps(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


# --------------------------------------------------------------------------------------- #
# time and version helpers
# --------------------------------------------------------------------------------------- #
def utc_now_ts():
    return datetime.now(timezone.utc).strftime(TS_FMT)


def check_ts(ts, what="timestamp"):
    if not isinstance(ts, str) or not TS_RE.match(ts):
        raise RetroError(f"{what} must look like 2026-01-02T03:04:05Z")
    return ts


def _dt(ts):
    return datetime.strptime(ts, TS_FMT).replace(tzinfo=timezone.utc)


def _shift(ts, days):
    return (_dt(ts) + timedelta(days=days)).strftime(TS_FMT)


def _vkey(version):
    return tuple(int(x) for x in version.split("."))


def _round(x):
    return round(x, 2)


# --------------------------------------------------------------------------------------- #
# plugin root and foundry repo
# --------------------------------------------------------------------------------------- #
def plugin_root():
    env = os.environ.get("CLAUDE_PLUGIN_ROOT")
    return os.path.realpath(env) if env else os.path.dirname(HERE)


def foundry_repo(root=None):
    """The owner/repo of the `repository` URL in <plugin root>/.claude-plugin/plugin.json."""
    path = os.path.join(root or plugin_root(), ".claude-plugin", "plugin.json")
    try:
        with open(path, encoding="utf-8") as fh:
            url = json.load(fh).get("repository")
    except (OSError, ValueError, AttributeError) as e:
        raise RetroError("the plugin repository is unreadable") from e
    m = re.match(r"^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$", url or "")
    if not m:
        raise RetroError("the plugin repository URL is not a GitHub URL")
    return f"{m.group(1)}/{m.group(2)}"


def _repo_list(value, what):
    """A list of `owner/repo` from a string or an iterable; RetroError on a bad entry."""
    if value is None:
        return []
    items = [value] if isinstance(value, str) else list(value)
    for r in items:
        if not isinstance(r, str) or not REPO_RE.match(r) or r.split("/")[0].startswith(".") \
                or r.split("/")[1].startswith("."):
            raise RetroError(f"{what} must be a list of owner/repo")
    return items


def project_config(project_dir=None):
    """The parsed `.claude/foundry-project.json` under the ledger root; {} when absent or unreadable."""
    path = os.path.join(_project_root(project_dir), ".claude", "foundry-project.json")
    try:
        with open(path, encoding="utf-8") as fh:
            obj = json.load(fh)
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    return obj if isinstance(obj, dict) else {}


def _retro_config(project_dir):
    retro = project_config(project_dir).get("retro")
    return retro if isinstance(retro, dict) else {}


def resolve_repos(repo=None, project_dir=None, root=None):
    """AC-ARD-7: the repo set. Order: the explicit `repo` (the --repo options); `retro.repos` in
    `.claude/foundry-project.json`; the workspace repos when not empty; else the plugin repo."""
    explicit = _repo_list(repo, "--repo")
    if explicit:
        return frozenset(explicit)
    configured = _retro_config(project_dir).get("repos")
    if configured is not None:
        listed = _repo_list(configured, "retro.repos")
        if listed:
            return frozenset(listed)
    workspace = _sibling("foundry_outcome_writers").workspace_repos(_project_root(project_dir))
    if workspace:
        return frozenset(workspace)
    return frozenset({foundry_repo(root)})


def configured_source(project_dir=None):
    """`retro.release_source` of `.claude/foundry-project.json`, or None when absent."""
    value = _retro_config(project_dir).get("release_source")
    if value is None:
        return None
    if value not in SOURCES:
        raise RetroError("retro.release_source must be tag-pin or release-closed")
    return value


def choose_source(events, configured=None):
    """AC-ARW-6: the configured source; else tag-pin when the ledger has a tag-pin event; else
    release-closed when it has a release-closed event; else tag-pin."""
    if configured:
        return configured
    checks = {ev["data"].get("check") for ev in events if ev["type"] == "release.verify"}
    if "tag-pin" in checks:
        return "tag-pin"
    if "release-closed" in checks:
        return "release-closed"
    return "tag-pin"


def has_merge_results(events):
    return any(ev["type"] == "merge.result" for ev in events)


# --------------------------------------------------------------------------------------- #
# the ledger view
# --------------------------------------------------------------------------------------- #
def _normalise_window(window):
    if isinstance(window, dict):
        return window.get("start"), window.get("end")
    return window[0], window[1]


def _in_window(ts, window):
    start, end = _normalise_window(window)
    return (start is None or ts > start) and (end is None or ts <= end)


class _Ledger:
    """Indexes over one read of the ledger. `repos` is the repo set (a string is a set of one)."""

    def __init__(self, events, repos, improvement_keys=(), source=None):
        # AC-ARD-6: order by ts; the file order breaks ties (sorted is stable).
        events = sorted(events, key=lambda e: e["ts"])
        self.events = events
        self.repos = frozenset([repos] if isinstance(repos, str) else (repos or ()))
        self.source = source or choose_source(events)
        self.finals = {}
        self.merged = {}
        self.tag = {}
        self.revert_commits = set()
        for ev in events:
            t, d = ev["type"], ev["data"]
            if t == "merge.result":
                key = (d["repo"], d["pr"])
                if key in self.merged:
                    continue            # only the earliest merged event of a PR counts
                self.finals[key] = ev
                if d["status"] == "merged":
                    self.merged[key] = ev
                    if d.get("change_class") == "revert" and d.get("merge_commit"):
                        self.revert_commits.add(d["merge_commit"])
            elif t == "release.verify" and d.get("ok") is True and isinstance(d.get("version"), str):
                if self.source == "tag-pin" and d.get("check") == "tag-pin" and VERSION_RE.match(d["version"]):
                    self.tag[d["version"]] = ev["ts"]
                elif (self.source == "release-closed" and d.get("check") == "release-closed"
                      and len(d["version"]) <= RELEASE_ID_MAX and RELEASE_ID_RE.match(d["version"])):
                    self.tag.setdefault(d["version"], ev["ts"])
        if self.source == "tag-pin":
            self.versions = sorted(self.tag, key=_vkey)
        else:  # release ids are not versions: order by event ts, then by id (never `_vkey`)
            self.versions = sorted(self.tag, key=lambda v: (self.tag[v], v))
        self.rank = {v: i for i, v in enumerate(self.versions)}
        self.improvement_keys = set(improvement_keys)
        self.improvement_commits = set()
        for key in self.improvement_keys:
            ev = self.merged.get(key)
            if ev and ev["data"].get("merge_commit"):
                self.improvement_commits.add(ev["data"]["merge_commit"])
        self.first_ci_fail = {}
        for ev in events:
            if ev["type"] == "merge.result" and _ci_fail_match(ev["data"]):
                self.first_ci_fail.setdefault((ev["data"]["repo"], ev["data"]["pr"]), ev["event_id"])

    def prev(self, version):
        if version in self.rank:
            i = self.rank[version]
            return self.versions[i - 1] if i > 0 else None
        if self.source == "tag-pin" and VERSION_RE.match(version or ""):
            lower = [v for v in self.versions if _vkey(v) < _vkey(version)]
            return lower[-1] if lower else None
        return None

    def later_than(self, version, other):
        """True when release `version` comes after `other` (both are known releases)."""
        return self.rank[version] > self.rank[other]

    def release_label(self, version):
        """The `provenance.release` of a quality snapshot of this release."""
        return f"v{version}" if self.source == "tag-pin" else version

    def window(self, version):
        p = self.prev(version)
        return (self.tag[p] if p else None, self.tag[version])

    def provisional_window(self, now):
        return (self.tag[self.versions[-1]] if self.versions else None, now)

    def excluded_revert(self, ev):
        """An improvement revert or a revert of a revert."""
        d = ev["data"]
        if d["status"] != "merged" or d.get("change_class") != "revert":
            return False
        r = d.get("reverts")
        return bool(r) and (r in self.improvement_commits or r in self.revert_commits)

    def window_prs(self, window):
        return [k for k, ev in sorted(self.finals.items(), key=lambda kv: kv[0])
                if _in_window(ev["ts"], window) and ev["provenance"].get("repo") in self.repos]

    def is_release_merge(self, ev):
        d = ev["data"]
        return d.get("base_ref") == "main" and isinstance(d.get("head_ref"), str) \
            and d["head_ref"].startswith("release/")

    def merged_prs(self, window):
        out = []
        for k in self.window_prs(window):
            ev = self.finals[k]
            if not self.is_release_merge(ev) and ev["data"]["status"] == "merged":
                out.append(k)
        return out

    def rule(self, ev):
        """The first AC-RTR-1 rule that the event matches, or None."""
        t, d = ev["type"], ev["data"]
        if t == "merge.result":
            if d["status"] == "merged" and self.merged.get((d["repo"], d["pr"])) is not ev:
                return None             # a later merged event of the same PR is a duplicate
            if d["status"] == "merged" and d.get("change_class") in ("revert", "hotfix") \
                    and not self.excluded_revert(ev):
                return "revert-or-hotfix"
            if _ci_fail_match(d) and self.first_ci_fail.get((d["repo"], d["pr"])) == ev["event_id"]:
                return "ci-fail"
            if d["status"] == "escalate":
                return "escalation"
            return None
        if t == "review.result":
            return "review-block" if d.get("blocks", 0) >= 1 else None
        if t == "spec_review.result":
            return "spec-review-long" if d.get("rounds", 0) > 2 or d.get("verdict") == "needs-operator" else None
        if t == "escalation":
            return "escalation"
        if t == "audit.finding":
            # a deferred finding on a plugin file; a finding on any other file is recorded, never an item
            if d.get("decision") == "defer" and valid_target(d.get("target"), getattr(self, "root", None)) is None:
                return "audit-finding"
            return None
        return None


def _ci_fail_match(d):
    return d.get("blocked_class") == "failing-check" or (d.get("status") == "merged"
                                                         and d.get("ci_first_pass") is False)


def _read_events(project_dir):
    fo = _sibling("foundry_outcomes")
    events, _skipped = fo.read_events(project_dir)
    return events


def _project_root(project_dir):
    return _sibling("foundry_outcomes").ledger_root(project_dir)


# --------------------------------------------------------------------------------------- #
# texts and targets
# --------------------------------------------------------------------------------------- #
def valid_text(text):
    """None when valid, else the failed condition. The only operations on model-written text."""
    if not isinstance(text, str) or not (1 <= len(text) <= TEXT_MAX):
        return f"text must be 1 to {TEXT_MAX} characters"
    if "\n" in text or "\r" in text:
        return "text must not hold a newline"
    try:
        found = _sibling("foundry_security_review").scan_text(text, "learning-item")
    except Exception:  # noqa: BLE001 -- a scan failure is never a silent clean
        return "text scan failed"
    if found:
        return "text holds a secret-shaped string"
    return None


def valid_target(target, root=None):
    """None when valid, else the failed condition."""
    if not isinstance(target, str) or not target:
        return "target must be a relative path"
    if target.startswith("/") or "\\" in target or "\x00" in target:
        return "target must be a relative path"
    if ".." in target.split("/"):
        return "target must not hold a .. segment"
    if not TARGET_RE.match(target):
        return "target is outside the allowed directories"
    base = os.path.realpath(root or plugin_root())
    path = os.path.realpath(os.path.join(base, target))
    if not path.startswith(base + os.sep) or not os.path.isfile(path):
        return "target is not an existing file under the plugin root"
    return None


def touches_measurement(target):
    return any(fnmatch.fnmatchcase(target, pat) for pat in MEASUREMENT_PATHS)


# --------------------------------------------------------------------------------------- #
# the store
# --------------------------------------------------------------------------------------- #
def _safe_subdir(parent, name):
    """parent/name as a real directory: created 0o700 when missing; a symlink or non-directory refused."""
    import stat as _stat
    path = os.path.join(parent, name)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            pass
        st = os.lstat(path)
    if _stat.S_ISLNK(st.st_mode) or not _stat.S_ISDIR(st.st_mode):
        raise RetroError(f"the {name} directory is a symlink or not a directory")
    return path


def _foundry_dir(root):
    path = os.path.join(root, ".foundry")
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        os.makedirs(root, exist_ok=True)
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            pass
        st = os.lstat(path)
    import stat as _stat
    if _stat.S_ISLNK(st.st_mode) or not _stat.S_ISDIR(st.st_mode):
        raise RetroError("the .foundry directory is a symlink or not a directory")
    return path


def _validate_store(obj):
    if not isinstance(obj, dict) or type(obj.get("schema_version")) is not int or obj["schema_version"] != 1:
        raise RetroError("store unreadable")
    items = obj.get("items")
    if not isinstance(items, list):
        raise RetroError("store unreadable")
    for it in items:
        if not isinstance(it, dict) or any(k not in it for k in ITEM_KEYS):
            raise RetroError("store unreadable")
    return obj


def _read_store_bytes(path):
    """Return the bytes of the store, or None when it is absent. A symlink is refused."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
                     | getattr(os, "O_NONBLOCK", 0))
    except FileNotFoundError:
        return None
    except OSError as e:
        raise RetroError("store unreadable") from e
    try:
        import stat as _stat
        if not _stat.S_ISREG(os.fstat(fd).st_mode):
            raise RetroError("store unreadable")
        chunks = []
        while True:
            b = os.read(fd, 1 << 20)
            if not b:
                break
            chunks.append(b)
        return b"".join(chunks)
    finally:
        os.close(fd)


def read_store(project_dir=None):
    """Read the store without the lock (read-only verbs). An absent store is empty."""
    root = _project_root(project_dir)
    raw = _read_store_bytes(os.path.join(root, ".foundry", STORE_NAME))
    if raw is None:
        return {"schema_version": 1, "items": []}
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise RetroError("store unreadable") from e
    return _validate_store(obj)


class Store:
    """The locked read-change-write of the store: `with Store(project_dir) as s: ...; s.commit()`."""

    def __init__(self, project_dir=None):
        self.root = _project_root(project_dir)
        self.dir = None
        self.path = None
        self.lock_fd = -1
        self.obj = None
        self.raw = None

    def __enter__(self):
        self.dir = _foundry_dir(self.root)
        self.path = os.path.join(self.dir, STORE_NAME)
        try:
            self.lock_fd = os.open(os.path.join(self.dir, LOCK_NAME),
                                   os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
                                   | getattr(os, "O_NONBLOCK", 0), 0o600)
        except OSError as e:
            if e.errno in (errno.ELOOP, errno.EMLINK, getattr(errno, "ENXIO", -1)):
                raise RetroError("store lock is a symlink or not a regular file") from e
            raise RetroError("store locked") from e
        try:
            deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
            while True:
                try:
                    fcntl.flock(self.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as e:
                    if e.errno not in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
                        raise RetroError("store locked") from e
                if time.monotonic() >= deadline:
                    raise RetroError("store locked")
                time.sleep(0.05)
            self.raw = _read_store_bytes(self.path)
            if self.raw is None:
                self.obj = {"schema_version": 1, "items": []}
            else:
                try:
                    self.obj = _validate_store(json.loads(self.raw.decode("utf-8")))
                except (ValueError, UnicodeDecodeError) as e:
                    raise RetroError("store unreadable") from e
        except BaseException:
            self._release()
            raise
        return self

    def _release(self):
        if self.lock_fd >= 0:
            os.close(self.lock_fd)  # closing the descriptor releases the flock
            self.lock_fd = -1

    def __exit__(self, *_exc):
        self._release()
        return False

    @property
    def items(self):
        return self.obj["items"]

    def commit(self):
        """Write the store as a temporary file in the same directory plus os.replace. Nothing is
        written when the bytes do not change (a second curate run leaves the store identical)."""
        obj = {"schema_version": 1, "items": sorted(self.obj["items"], key=lambda i: i["id"])}
        data = dumps(obj).encode("utf-8")
        if self.raw is None and not obj["items"]:
            return
        if data == self.raw:
            return
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".learning-items.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        self.raw = data


def improvement_keys(items):
    out = set()
    for it in items:
        p = it.get("proposal")
        if isinstance(p, dict) and p.get("repo") and p.get("pr"):
            out.add((p["repo"], p["pr"]))
    return out


# --------------------------------------------------------------------------------------- #
# triggers (AC-RTR-1)
# --------------------------------------------------------------------------------------- #
def compute_triggers(events, items, now, repo=None):
    L = _Ledger(events, repo or (), improvement_keys(items))
    linked = {eid for it in items for eid in it["source_event_ids"]}
    floor = _shift(now, -TRIGGER_DAYS)
    out = []
    for ev in events:
        if ev["ts"] < floor or ev["ts"] > now or ev["event_id"] in linked:
            continue
        rule = L.rule(ev)
        if rule:
            out.append({"event_id": ev["event_id"], "rule": rule, "ts": ev["ts"],
                        "provenance": ev["provenance"]})
    return out


def list_triggers(project_dir=None, now=None):
    now = check_ts(now) if now else utc_now_ts()
    return compute_triggers(_read_events(project_dir), read_store(project_dir)["items"], now)


def triggers_status(project_dir=None, now=None):
    """AC-ARD-9: (rows, status). `status` is `no-ledger` when the ledger has no merge.result event."""
    now = check_ts(now) if now else utc_now_ts()
    events = _read_events(project_dir)
    rows = compute_triggers(events, read_store(project_dir)["items"], now)
    return rows, (NO_LEDGER if not has_merge_results(events) else "ok")


# --------------------------------------------------------------------------------------- #
# metrics (AC-RTR-4, AC-RTR-5)
# --------------------------------------------------------------------------------------- #
def _result(value, sample, advisory):
    if sample is None or sample < MIN_SAMPLE or value is None:
        value = None
    else:
        value = _round(value)
    return {"value": value, "sample": sample, "advisory": bool(advisory)}


def _ratio(num, den, advisory=False):
    if not den:
        return _result(None, 0, advisory)
    return _result(num / den, den, advisory)


def _mean(values, advisory=False):
    if not values:
        return _result(None, 0, advisory)
    return _result(sum(values) / len(values), len(values), advisory)


def _stage_result(hours, excluded):
    """A metric result that also reports how many PRs were excluded for a negative interval."""
    res = _result(statistics.median(hours) if hours else None, len(hours), False)
    res["excluded"] = excluded
    return res


def _stage_intervals(times, first_ready_ts):
    """The five stage intervals of one PR, in seconds. A value is None when a needed time is missing."""
    def get(key):
        v = times.get(key) if isinstance(times, dict) else None
        try:
            return _dt(v) if isinstance(v, str) else None
        except (ValueError, TypeError):
            return None
    opened, first, last = get("opened_at"), get("first_commit_at"), get("last_commit_at")
    done, merged = get("checks_done_at"), get("merged_at")
    ready = _dt(first_ready_ts) if first_ready_ts else None
    review_end = max(opened, last) if opened and last else None

    def diff(a, b):
        return None if a is None or b is None else (b - a).total_seconds()
    return {
        "spec_to_build_hours": diff(ready, first),
        "build_hours": diff(first, opened),
        "review_hours": diff(opened, review_end),
        "ci_wait_hours": diff(review_end, done),
        "merge_wait_hours": diff(done, merged),
    }


def _resolve_keys(improvement_prs, project_dir):
    if improvement_prs is None:
        return improvement_keys(read_store(project_dir)["items"])
    return set(improvement_prs)


def new_ledger(events, repo, keys, project_dir=None, root=None):
    """A ledger over the resolved repo set (AC-ARD-7) and the chosen release source (AC-ARW-6)."""
    repos = resolve_repos(repo, project_dir, root)
    return _Ledger(events, repos, keys, choose_source(events, configured_source(project_dir)))


def _ledger_for(events, repo, improvement_prs, project_dir):
    return new_ledger(events, repo, _resolve_keys(improvement_prs, project_dir), project_dir)


def _delivery(L, window, decks):
    events = L.events
    prs = L.window_prs(window)
    non_release = [k for k in prs if not L.is_release_merge(L.finals[k])]
    merged = L.merged_prs(window)
    finals = [L.finals[k] for k in merged]
    out = {}

    first_ready = {}
    for ev in events:
        if ev["type"] == "ready.result" and ev["data"].get("state") == "READY":
            atom = ev["provenance"].get("atom")
            if atom and atom not in first_ready:
                first_ready[atom] = ev["ts"]
    hours = []
    for ev in finals:
        atom = ev["provenance"].get("atom")
        if atom in first_ready and first_ready[atom] <= ev["ts"]:
            hours.append((_dt(ev["ts"]) - _dt(first_ready[atom])).total_seconds() / 3600.0)
    out["lead_time_hours"] = _result(statistics.median(hours) if hours else None, len(hours), False)

    stage_hours = {name: [] for name in STAGE_METRICS}
    stage_excluded = {name: 0 for name in STAGE_METRICS}
    for ev in finals:
        times = ev["data"].get("stage_times")
        if not isinstance(times, dict):
            continue
        for name, secs in _stage_intervals(times, first_ready.get(ev["provenance"].get("atom"))).items():
            if secs is None:
                continue
            if secs < 0:
                stage_excluded[name] += 1
            else:
                stage_hours[name].append(secs / 3600.0)
    for name in STAGE_METRICS:
        out[name] = _stage_result(stage_hours[name], stage_excluded[name])

    out["merge_rate"] = _ratio(len(merged), len(non_release))

    known = [ev for ev in finals if isinstance(ev["data"].get("ci_first_pass"), bool)]
    out["ci_first_pass_rate"] = _ratio(sum(1 for ev in known if ev["data"]["ci_first_pass"]), len(known))

    srs = [ev for ev in events if ev["type"] == "spec_review.result" and _in_window(ev["ts"], window)]
    out["spec_review_rounds"] = _mean([ev["data"]["rounds"] for ev in srs],
                                      any(ev["data"].get("counted_by") == "caller" for ev in srs))

    fr = [ev["data"]["fix_rounds"] for ev in finals if isinstance(ev["data"].get("fix_rounds"), int)]
    out["fix_rounds_per_pr"] = _mean(fr)

    rrs = [ev for ev in events if ev["type"] == "review.result" and _in_window(ev["ts"], window)
           and _pr_url_repo(ev["provenance"].get("pr_url")) in L.repos]
    out["review_blocks_per_pr"] = _mean([ev["data"]["blocks"] for ev in rrs],
                                        any(ev["data"].get("basis") == "session-reported" for ev in rrs))

    reworked = [ev for ev in finals if ev["data"].get("change_class") in ("revert", "hotfix")
                and not L.excluded_revert(ev)]
    out["rework_rate"] = _ratio(len(reworked), len(finals))

    ticks = [ev for ev in events if ev["type"] == "deck.tick" and _in_window(ev["ts"], window)
             and (not decks or ev["data"].get("deck") in decks)]
    adv = any(ev["data"].get("basis") == "session-reported" for ev in ticks)
    if not ticks:
        out["cost_per_merged_pr"] = _result(None, len(finals), adv)
    else:
        out["cost_per_merged_pr"] = _ratio(sum(ev["data"]["agents_started"] for ev in ticks), len(finals), adv)
    return out


def _pr_url_repo(url):
    m = PR_URL_RE.match(url) if isinstance(url, str) else None
    return m.group(1) if m else None


def delivery_metrics(events, window, decks=None, improvement_prs=None, repo=None, project_dir=None):
    """A metric result per delivery metric, computed only from events with ts in the window."""
    L = _ledger_for(events, repo, improvement_prs, project_dir)
    return _delivery(L, window, list(decks) if decks else None)


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _snap_value(values, key):
    v = values.get(key) if isinstance(values, dict) else None
    return v if _num(v) else None


def _last(events, pred):
    hit = None
    for ev in events:
        if pred(ev):
            hit = ev
    return hit


def _pr_quality(L, window):
    snaps = [ev for ev in L.events if ev["type"] == "quality.snapshot"]
    fq = _sibling("foundry_quality")
    out = []
    for key in L.merged_prs(window):
        ev = L.finals[key]
        repo, pr = key
        head = ev["data"].get("head")
        entry = {"repo": repo, "pr": pr, "head": head, "new_code_coverage_pct": None,
                 "new_static_findings": None, "delta": None}
        hs = _last(snaps, lambda s: s["data"].get("scope") == "pr-head" and s["data"].get("commit") == head
                   and s["provenance"].get("repo") == repo) if head else None
        if hs is not None:
            hv = hs["data"].get("values", {})
            entry["new_code_coverage_pct"] = _snap_value(hv, "new_code_coverage_pct")
            entry["new_static_findings"] = _snap_value(hv, "new_static_findings")
            bc = hs["data"].get("base_commit")
            bs = _last(snaps, lambda s: s["data"].get("scope") == "pr-base" and s["data"].get("commit") == bc
                       and s["provenance"].get("repo") == repo) if bc else None
            if bs is not None:
                entry["delta"] = fq.delta(hv, bs["data"].get("values", {}))
        out.append(entry)
    return out


def _quality_core(L, window, version):
    out = {}
    snap = None
    if version is not None:
        snap = _last(L.events, lambda s: s["type"] == "quality.snapshot" and s["data"].get("scope") == "release"
                     and s["provenance"].get("release") == L.release_label(version)
                     and s["provenance"].get("repo") in L.repos)
    for name in ("coverage_line_pct", "tests_failed", "static_findings", "complex_functions", "duplication_pct",
                 "size_lines"):
        v = _snap_value(snap["data"].get("values", {}), name) if snap else None
        out[name] = {"value": v, "sample": 1 if v is not None else 0, "advisory": False}
    pq = _pr_quality(L, window)
    out["pr_quality"] = pq
    cov = [p["new_code_coverage_pct"] for p in pq if p["new_code_coverage_pct"] is not None]
    fnd = [p["new_static_findings"] for p in pq if p["new_static_findings"] is not None]
    out["new_code_coverage_pct_mean"] = _mean(cov)
    out["new_static_findings_per_pr"] = _mean(fnd)
    return out


def quality_metrics(events, window, version=None, project_dir=None, improvement_prs=None, repo=None):
    L = _ledger_for(events, repo, improvement_prs, project_dir)
    out = _quality_core(L, window, version)
    delta = None
    if version is not None:
        prev = L.prev(version)
        if prev is not None and L.source == "tag-pin":
            delta = _sibling("foundry_quality").release_delta(project_dir, version, prev)
    out["quality_release_delta"] = delta
    return out


# --------------------------------------------------------------------------------------- #
# the XmR signal (AC-RTR-6)
# --------------------------------------------------------------------------------------- #
def _assess(signal, direction):
    if direction not in ("higher", "lower") or signal not in ("above", "below", "run-above", "run-below"):
        return "none"
    up = signal in ("above", "run-above")
    good = up if direction == "higher" else not up
    return "improving" if good else "worsening"


def xmr_signal(values, direction, baseline_end=None, post_run=False):
    out = {"signal": "none", "assessment": "none", "centre": None, "lower": None, "upper": None}
    if not values or values[-1] is None:
        out["signal"] = "no-data"
    be = len(values) - 2 if baseline_end is None else baseline_end
    base = [v for i, v in enumerate(values) if i <= be and v is not None]
    if len(base) < MIN_SAMPLE:
        if out["signal"] != "no-data":
            out["signal"] = "insufficient-baseline"
        return out
    base = base[-SERIES_MAX:]
    centre = sum(base) / len(base)
    mr = sum(abs(b - a) for a, b in zip(base, base[1:])) / (len(base) - 1)
    out["centre"] = _round(centre)
    out["lower"] = _round(centre - 2.66 * mr)
    out["upper"] = _round(centre + 2.66 * mr)
    if out["signal"] == "no-data":
        return out
    point = values[-1]
    if point > out["upper"]:
        sig = "above"
    elif point < out["lower"]:
        sig = "below"
    else:
        sig = "none"
        pool = [v for i, v in enumerate(values) if v is not None and (not post_run or i > be)]
        tail = pool[-RUN_LENGTH:]
        if len(tail) == RUN_LENGTH:
            if all(v > out["centre"] for v in tail):
                sig = "run-above"
            elif all(v < out["centre"] for v in tail):
                sig = "run-below"
    out["signal"] = sig
    out["assessment"] = _assess(sig, direction)
    return out


# --------------------------------------------------------------------------------------- #
# the sign-off outcome (AC-RTR-12)
# --------------------------------------------------------------------------------------- #
def signoff_outcome(events, version, improvement_prs=None, repo=None, project_dir=None):
    L = _ledger_for(events, repo, improvement_prs, project_dir)
    return _signoff(L, version)


def _signoff(L, version):
    if version not in L.tag:
        raise RetroError(f"{version} is not a tagged release")
    t = L.tag[version]
    end = _shift(t, SIGNOFF_DAYS)
    win = L.window(version)
    window_commits = {ev["data"]["merge_commit"] for ev in L.events
                      if ev["type"] == "merge.result" and ev["data"]["status"] == "merged"
                      and ev["data"].get("merge_commit") and ev["provenance"].get("repo") in L.repos
                      and _in_window(ev["ts"], win)}
    times = list(L.tag.values())
    for ev in L.events:
        if ev["type"] != "merge.result" or ev["provenance"].get("repo") not in L.repos:
            continue
        d = ev["data"]
        if d["status"] != "merged" or not (t < ev["ts"] <= end):
            continue
        if d.get("change_class") == "revert" and not L.excluded_revert(ev) and d.get("reverts") in window_commits:
            return "failed"
        if d.get("change_class") == "hotfix":
            before = [x for x in times if x < ev["ts"]]
            if before and max(before) == t:
                return "failed"
    if any(L.later_than(v, version) for v in L.versions):
        return "accepted"
    return "pending"


# --------------------------------------------------------------------------------------- #
# the metric table, series and the release report (AC-RTR-7)
# --------------------------------------------------------------------------------------- #
def _row(L, window, version, decks):
    row = _delivery(L, window, decks)
    q = _quality_core(L, window, version)
    for name in ("coverage_line_pct", "tests_failed", "static_findings", "complex_functions", "duplication_pct",
                 "size_lines", "new_code_coverage_pct_mean", "new_static_findings_per_pr"):
        row[name] = q[name]
    return row, q["pr_quality"]


def _table(L, decks):
    return {v: _row(L, L.window(v), v, decks)[0] for v in L.versions}


def _series_versions(L, version):
    vs = [v for v in L.versions if not L.later_than(v, version)]
    return vs[-SERIES_MAX:]


def _analysis_path(root, version):
    return os.path.join(root, ".foundry", "retro", version, "analysis.json")


def _load_analysis(root, version):
    if version is None:
        return None
    try:
        raw = _read_store_bytes(_analysis_path(root, version))
        return json.loads(raw.decode("utf-8")) if raw is not None else None
    except (RetroError, ValueError, UnicodeDecodeError, OSError):
        return None


ANALYSIS_MAX_BYTES = 1 << 20


def analysis_status(project_dir, key):
    """Charter retro-release-invocation, AC-RRI-3: `present`, `missing` or `invalid` for
    `<ledger root>/.foundry/retro/<key>/analysis.json`. Read-only: no write, no lock, no network.
    `invalid` covers a bad key, a symlink in any part of the path, a file that is not a regular file,
    and content that is not a JSON object with `version` == key and list `findings`/`recommendations`."""
    import stat as _stat
    if not isinstance(key, str) or not (VERSION_RE.match(key) or RELEASE_ID_RE.match(key)):
        return "invalid"
    cur = _project_root(project_dir)
    for part in (".foundry", "retro", key, "analysis.json"):
        cur = os.path.join(cur, part)
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            return "missing"
        except OSError:
            return "invalid"
        if _stat.S_ISLNK(st.st_mode):
            return "invalid"
    if not _stat.S_ISREG(st.st_mode) or st.st_size > ANALYSIS_MAX_BYTES:
        return "invalid"
    try:
        fd = os.open(cur, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
                     | getattr(os, "O_NONBLOCK", 0))
        try:
            if not _stat.S_ISREG(os.fstat(fd).st_mode):
                return "invalid"
            with os.fdopen(fd, "rb", closefd=False) as fh:
                obj = json.loads(fh.read(ANALYSIS_MAX_BYTES + 1).decode("utf-8"))
        finally:
            os.close(fd)
    except (OSError, ValueError, UnicodeDecodeError):
        return "invalid"
    if (isinstance(obj, dict) and obj.get("version") == key and isinstance(obj.get("findings"), list)
            and isinstance(obj.get("recommendations"), list)):
        return "present"
    return "invalid"


def analysis_present(project_dir, key):
    """AC-RRI-3: true only when `analysis_status` is `present`."""
    return analysis_status(project_dir, key) == "present"


def release_report(project_dir=None, version=None, now=None, decks=None, items=None, events=None, repo=None):
    now = check_ts(now) if now else utc_now_ts()
    root = _project_root(project_dir)
    if items is None:
        items = read_store(project_dir)["items"]
    if events is None:
        events = _read_events(project_dir)
    decks = list(decks) if decks else None
    L = new_ledger(events, repo, improvement_keys(items), project_dir)
    repos = sorted(L.repos)
    if version is not None and version not in L.tag:
        raise RetroError(f"{version} is not a tagged release")
    provisional = version is None
    table = _table(L, decks)
    if provisional:
        window = L.provisional_window(now)
        row, pq = _row(L, window, None, decks)
        series_vs = L.versions[-SERIES_MAX:]
        delta = None
    else:
        window = L.window(version)
        row, pq = _row(L, window, version, decks)
        series_vs = _series_versions(L, version)
        delta = None
        prev = L.prev(version)
        if prev is not None and L.source == "tag-pin":
            delta = _sibling("foundry_quality").release_delta(project_dir, version, prev)
    metrics = {}
    for name, direction in METRICS:
        series = [table[v][name]["value"] for v in series_vs]
        if provisional:
            series.append(row[name]["value"])
        elif series_vs and series_vs[-1] == version:
            series[-1] = row[name]["value"]
        sig = xmr_signal(series, direction)
        entry = dict(row[name])
        entry.update({k: sig[k] for k in ("centre", "lower", "upper", "signal", "assessment")})
        metrics[name] = entry
    core = {"version": version, "metrics": metrics, "quality_release_delta": delta, "pr_quality": pq}
    release_merges = sum(1 for k in L.window_prs(window) if L.is_release_merge(L.finals[k])
                         and L.finals[k]["data"]["status"] == "merged")
    shown = L.versions[-SERIES_MAX:]
    open_items = [{"id": i["id"], "rule": i["rule"], "target": i["target"], "text": i["text"],
                   "seen": i["seen"], "status": i["status"]}
                  for i in sorted(items, key=lambda x: x["id"]) if i["status"] in ("open", "proposal-due")]
    impr = []
    for i in sorted(items, key=lambda x: x["id"]):
        p = i.get("proposal")
        if not isinstance(p, dict):
            continue
        merged_ev = L.merged.get((p.get("repo"), p.get("pr")))
        if merged_ev is not None and _in_window(merged_ev["ts"], window):
            state = "merged"
        elif i["status"] == "proposed":
            state = "open"
        else:
            continue
        impr.append({"item_id": i["id"], "repo": p.get("repo"), "pr": p.get("pr"), "metric": p.get("metric"),
                     "state": state, "touches_measurement": bool(p.get("touches_measurement"))})

    def _metric(i):
        p = i.get("proposal")
        return p.get("metric") if isinstance(p, dict) else i.get("metric")

    report = {
        "version": version,
        "provisional": provisional,
        "repo": repos[0] if len(repos) == 1 else None,
        "repos": repos,
        "release_source": L.source,
        "ledger": "ok" if has_merge_results(events) else NO_LEDGER,
        "window": {"start": window[0], "end": window[1]},
        "metrics": metrics,
        "quality_release_delta": delta,
        "pr_quality": pq,
        "release_merges": release_merges,
        "report_core_sha256": hashlib.sha256(dumps(core).encode("utf-8")).hexdigest(),
        "analysis": _load_analysis(root, version if not provisional else (L.versions[-1] if L.versions else None)),
        "signoff": [{"version": v, "outcome": _signoff(L, v), "advisory": True} for v in shown],
        "open_items": open_items,
        "improvement_prs": impr,
        "flagged_revert": [{"item_id": i["id"], "metric": _metric(i), "checked_releases": i["checked_releases"]}
                           for i in sorted(items, key=lambda x: x["id"]) if i["status"] == "flagged-revert"],
        "trending": [{"item_id": i["id"], "metric": _metric(i), "checked_releases": i["checked_releases"]}
                     for i in sorted(items, key=lambda x: x["id"])
                     if i["status"] == "adopted" and i["trending"] is True],
        "unmeasured": [i["id"] for i in sorted(items, key=lambda x: x["id"])
                       if i["status"] == "adopted" and i["unmeasured"] is True],
        "unlinked_triggers": len(compute_triggers(events, items, now, L.repos)),
    }
    return report


# --------------------------------------------------------------------------------------- #
# items (AC-RTR-2)
# --------------------------------------------------------------------------------------- #
def item_id(rule, target):
    return "LI-" + hashlib.sha256(f"{rule}\0{target}".encode("utf-8")).hexdigest()[:12]


def _upsert(items, L, rule, target, text, ts, event=None, analysis_ref=None, metric=None):
    iid = item_id(rule, target)
    item = next((i for i in items if i["id"] == iid), None)
    if item is None:
        item = {"id": iid, "rule": rule, "target": target, "text": text, "later_texts": [],
                "source_event_ids": [event["event_id"]] if event else [], "analysis_refs": [],
                "metric": None, "seen": 1, "helpful": 0, "harmful": 0, "status": "open",
                "unmeasured": False, "trending": False, "created_ts": ts, "last_seen_ts": ts,
                "proposal": None, "adopted_release": None, "checked_releases": []}
        items.append(item)
    else:
        if event:
            item["source_event_ids"].append(event["event_id"])
        item["last_seen_ts"] = max(item["last_seen_ts"], ts)
        if text != item["text"] and text not in item["later_texts"]:
            item["later_texts"] = (item["later_texts"] + [text])[-5:]
        if item["status"] in ("expired", "abandoned"):
            item["status"] = "open"
        elif event and item["status"] in VOTING_STATUSES:
            p = item.get("proposal")
            merged = L.merged.get((p.get("repo"), p.get("pr"))) if isinstance(p, dict) else None
            if merged is not None and event["ts"] > merged["ts"]:
                item["harmful"] += 1
    if analysis_ref is not None:
        item["metric"] = metric
        if not any(r.get("version") == analysis_ref["version"] for r in item["analysis_refs"]):
            item["analysis_refs"].append(analysis_ref)
    item["seen"] = len(item["source_event_ids"]) + len(item["analysis_refs"])
    return item


def add_item(project_dir, event_id, target, text, root=None, repo=None):
    """AC-RTR-2. Return the item id; raise RetroError on a refused input."""
    events = _read_events(project_dir)
    ev = next((e for e in events if e["event_id"] == event_id), None)
    if ev is None:
        raise RetroError("event is not in the ledger")
    with Store(project_dir) as s:
        L = new_ledger(events, repo, improvement_keys(s.items), project_dir, root)
        L.root = root
        rule = L.rule(ev)
        if rule is None:
            raise RetroError("event matches no trigger rule")
        if rule == "audit-finding" and target != ev["data"]["target"]:
            raise RetroError("target must equal the target of the audit finding")
        if any(event_id in i["source_event_ids"] for i in s.items):
            raise RetroError("event is already linked to an item")
        why = valid_target(target, root)
        if why:
            raise RetroError(why)
        why = valid_text(text)
        if why:
            raise RetroError(why)
        item = _upsert(s.items, L, rule, target, text, ev["ts"], event=ev)
        s.commit()
        return item["id"]


# --------------------------------------------------------------------------------------- #
# proposals (AC-RTR-10)
# --------------------------------------------------------------------------------------- #
def propose_item(project_dir, iid, pr_url, metric, now=None, repo=None, root=None):
    now = check_ts(now, "--now") if now else utc_now_ts()
    events = _read_events(project_dir)
    with Store(project_dir) as s:
        item = next((i for i in s.items if i["id"] == iid), None)
        if item is None:
            raise RetroError("no item with that id")
        if item["status"] != "proposal-due":
            raise RetroError("item status is not proposal-due")
        m = PR_URL_RE.match(pr_url or "")
        if not m:
            raise RetroError("PR URL is not a GitHub pull request URL")
        L = new_ledger(events, repo, improvement_keys(s.items), project_dir, root)
        if m.group(1) not in L.repos:
            raise RetroError("PR URL names another repository")
        key = (m.group(1), int(m.group(2)))
        if key in L.merged:
            raise RetroError("PR is already merged")
        if metric not in DIRECTION or DIRECTION[metric] == "none":
            raise RetroError("metric is unknown or has no direction")
        if not L.versions:
            raise RetroError("no tagged release to measure against")
        table = _table(L, None)
        usable = [table[v][metric]["value"] for v in L.versions[-SERIES_MAX:]
                  if table[v][metric]["value"] is not None and not table[v][metric]["advisory"]]
        if len(usable) < MIN_SAMPLE:
            raise RetroError(f"metric has fewer than {MIN_SAMPLE} usable series values")
        item["proposal"] = {"repo": key[0], "pr": key[1], "pr_url": pr_url, "metric": metric,
                            "proposed_ts": now, "touches_measurement": touches_measurement(item["target"])}
        item["status"] = "proposed"
        s.commit()
        return item["id"]


# --------------------------------------------------------------------------------------- #
# the analysis (AC-RTR-8)
# --------------------------------------------------------------------------------------- #
def _has_number(x):
    if isinstance(x, bool):
        return False
    if isinstance(x, (int, float)):
        return True
    if isinstance(x, list):
        return any(_has_number(v) for v in x)
    if isinstance(x, dict):
        return any(_has_number(v) for v in x.values())
    return False


def _bad_constant(name):
    raise ValueError("not JSON")


def check_analysis(obj, version, core_sha, root=None):
    """Return a normalised (findings, recommendations) or raise RetroError."""
    if not isinstance(obj, dict) or _has_number(obj):
        raise RetroError("analysis must be a JSON object that holds no number")
    if set(obj) != {"version", "report_core_sha256", "findings", "recommendations"}:
        raise RetroError("analysis has the wrong keys")
    if obj["version"] != version:
        raise RetroError("analysis version differs from the argument")
    if obj["report_core_sha256"] != core_sha:
        raise RetroError("analysis report_core_sha256 does not match the current report")
    findings, recs = obj["findings"], obj["recommendations"]
    if not isinstance(findings, list) or len(findings) > 10 or not isinstance(recs, list) or len(recs) > 5:
        raise RetroError("analysis has too many findings or recommendations")
    ids = []
    for f in findings:
        if not isinstance(f, dict) or set(f) != {"id", "metric", "observation"}:
            raise RetroError("a finding has the wrong keys")
        if not isinstance(f["id"], str) or not ID_RE.match(f["id"]):
            raise RetroError("a finding id is invalid")
        if f["metric"] not in METRIC_NAMES and f["metric"] != "none":
            raise RetroError("a finding names an unknown metric")
        why = valid_text(f["observation"])
        if why:
            raise RetroError(f"a finding observation is invalid: {why}")
        ids.append(f["id"])
    finding_ids = set(ids)
    for r in recs:
        if not isinstance(r, dict) or set(r) != {"id", "finding_ids", "metric", "target", "text"}:
            raise RetroError("a recommendation has the wrong keys")
        if not isinstance(r["id"], str) or not ID_RE.match(r["id"]):
            raise RetroError("a recommendation id is invalid")
        fids = r["finding_ids"]
        if not isinstance(fids, list) or not fids or not all(isinstance(x, str) and x in finding_ids
                                                              for x in fids):
            raise RetroError("a recommendation names an unknown finding")
        if r["metric"] not in DIRECTION or DIRECTION[r["metric"]] == "none":
            raise RetroError("a recommendation metric is unknown or has no direction")
        why = valid_target(r["target"], root)
        if why:
            raise RetroError(f"a recommendation target is invalid: {why}")
        why = valid_text(r["text"])
        if why:
            raise RetroError(f"a recommendation text is invalid: {why}")
        ids.append(r["id"])
    if len(set(ids)) != len(ids):
        raise RetroError("analysis ids are not unique")
    return findings, recs


def accept_analysis(project_dir, version, path, decks=None, now=None, root=None, repo=None):
    """AC-RTR-8. Validate, then write the analysis and feed the items. Return the item ids."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read((1 << 20) + 1)
        obj = json.loads(raw.decode("utf-8"), parse_constant=_bad_constant)
    except (OSError, ValueError, UnicodeDecodeError) as e:
        raise RetroError("analysis file is unreadable or not JSON") from e
    events = _read_events(project_dir)
    repo = resolve_repos(repo, project_dir, root)
    with Store(project_dir) as s:
        report = release_report(project_dir, version, now, decks, items=s.items, events=events, repo=repo)
        _findings, recs = check_analysis(obj, version, report["report_core_sha256"], root)
        L = new_ledger(events, repo, improvement_keys(s.items), project_dir, root)
        t = L.tag[version]
        ids = []
        for r in recs:
            item = _upsert(s.items, L, "release-analysis", r["target"], r["text"], t,
                           analysis_ref={"version": version, "recommendation_id": r["id"],
                                         "finding_ids": list(r["finding_ids"])},
                           metric=r["metric"])
            ids.append(item["id"])
        root = _project_root(project_dir)
        final = _analysis_path(root, version)
        # Refuse a symlinked .foundry, retro or <version> directory, as for the store.
        out_dir = _safe_subdir(_safe_subdir(_foundry_dir(root), "retro"), version)
        if os.path.dirname(final) != out_dir:
            raise RetroError("the analysis path is outside the retro directory")
        fd, tmp = tempfile.mkstemp(dir=out_dir, prefix=".analysis.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(dumps(obj).encode("utf-8"))
            # The store commits first; the analysis file appears only after the store is written.
            s.commit()
            os.replace(tmp, final)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return sorted(set(ids))


# --------------------------------------------------------------------------------------- #
# curation and the effect check (AC-RTR-9, AC-RTR-11)
# --------------------------------------------------------------------------------------- #
def _effect_check(L, table, item):
    p = item.get("proposal")
    metric = p.get("metric") if isinstance(p, dict) else None
    a = item.get("adopted_release")
    if metric not in DIRECTION or not a or a not in L.tag:
        return
    direction = DIRECTION[metric]
    done = {c["version"] for c in item["checked_releases"]}
    for r in [v for v in L.versions if L.later_than(v, a) and v not in done]:
        if r not in table or L.later_than(r, L.effect_limit):
            continue
        svs = _series_versions(L, r)
        values = [table[v][metric]["value"] for v in svs]
        advisory = table[r][metric]["advisory"]
        idx = svs.index(a) if a in svs else None
        sig = None
        if idx is not None:
            sig = xmr_signal(values, direction, baseline_end=idx, post_run=True)
        if advisory or idx is None or sig["signal"] in ("no-data", "insufficient-baseline"):
            result = "unmeasured"
            item["unmeasured"] = True
        else:
            result = sig["assessment"]
            item["unmeasured"] = False
        item["checked_releases"].append({"version": r, "result": result})
        if result == "improving":
            item["helpful"] += 1
            item["status"] = "effective"
        elif result == "worsening":
            item["harmful"] += 1
        trending = False
        if sig is not None and sig["centre"] is not None:
            post = [v for i, v in enumerate(values) if i > idx and v is not None]
            if len(post) >= 3:
                if direction == "higher":
                    trending = all(v > sig["centre"] for v in post)
                else:
                    trending = all(v < sig["centre"] for v in post)
        item["trending"] = trending
        if result == "improving":
            break
    if item["status"] == "adopted":
        measured = sum(1 for c in item["checked_releases"] if c["result"] != "unmeasured")
        if (measured >= FLAG_AFTER_MEASURED and not item["trending"]) or measured >= FLAG_AFTER_MEASURED_TRENDING:
            item["status"] = "flagged-revert"


def curate(project_dir, version, root=None, repo=None):
    """AC-RTR-9. Return {status: [ids]} of the items whose status changed."""
    events = _read_events(project_dir)
    with Store(project_dir) as s:
        L = new_ledger(events, repo, improvement_keys(s.items), project_dir, root)
        if version not in L.tag:
            raise RetroError(f"{version} is not a tagged release")
        L.effect_limit = version
        t = L.tag[version]
        before = {i["id"]: i["status"] for i in s.items}
        cutoff = _shift(t, -EXPIRY_DAYS)
        for i in s.items:
            if i["status"] in ("open", "proposal-due") and i["last_seen_ts"] < cutoff:
                i["status"] = "expired"
        for i in s.items:
            if i["status"] == "open" and i["seen"] >= SEEN_FOR_PROPOSAL:
                i["status"] = "proposal-due"
        for i in s.items:
            p = i.get("proposal")
            if i["status"] == "proposed" and isinstance(p, dict):
                m = L.merged.get((p.get("repo"), p.get("pr")))
                if m is not None and m["ts"] <= t:
                    i["status"] = "adopted"
                    i["adopted_release"] = next((v for v in L.versions if L.tag[v] >= m["ts"]), version)
        for i in s.items:
            p = i.get("proposal")
            if i["status"] == "proposed" and isinstance(p, dict) and p.get("proposed_ts", "") < cutoff:
                i["status"] = "abandoned"
        for i in s.items:
            p = i.get("proposal")
            if i["status"] in VOTING_STATUSES and isinstance(p, dict):
                m = L.merged.get((p.get("repo"), p.get("pr")))
                commit = m["data"].get("merge_commit") if m else None
                if commit and any(e["type"] == "merge.result" and e["data"]["status"] == "merged"
                                  and e["data"].get("change_class") == "revert"
                                  and e["data"].get("reverts") == commit and e["ts"] <= t
                                  for e in events):
                    i["status"] = "reverted"
        table = _table(L, None)
        for i in s.items:
            if i["status"] == "adopted":
                _effect_check(L, table, i)
        changed = {}
        for i in s.items:
            if before.get(i["id"]) != i["status"]:
                changed.setdefault(i["status"], []).append(i["id"])
        s.commit()
        return {k: sorted(v) for k, v in sorted(changed.items())}
