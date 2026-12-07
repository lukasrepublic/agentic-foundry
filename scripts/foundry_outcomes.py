#!/usr/bin/env python3
"""foundry_outcomes -- the outcome ledger library (feat-foundry-learning-outcome-ledger).

One append-only, schema-validated JSONL record of factory outcomes at
`<ledger root>/.foundry/outcomes.jsonl`. Public API:

  ledger_root(project_dir=None)                       -> str
  append_event(event_type, data, provenance=None, *, source, project_dir=None)
                                                      -> (event, None) | (None, reason)
  read_events(project_dir=None, types=None)           -> (events, skipped)
  sanitize_string(s, key=None)                        -> (text, redacted)
  validate_event(event)                               -> list[str]  ([] means valid)
  failure_count(project_dir=None)                     -> int

A write never raises and never blocks the work it observes: a failure prints one stderr line and
adds one line to `outcomes.failures`. The ledger is evidence, not a control: no gate reads it.
"""
from __future__ import annotations

import copy
import errno
import fcntl
import importlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))

LEDGER_DIRNAME = ".foundry"
ACTIVE_NAME = "outcomes.jsonl"
LOCK_NAME = "outcomes.lock"
FAILURE_LOG_NAME = "outcomes.failures"
SEGMENT_RE = re.compile(r"^outcomes-\d{8}T\d{6}Z\.jsonl$")

MAX_LINE_BYTES = 8192
LOCK_TIMEOUT_SECONDS = 2.0
ROTATE_BYTES = 5 * 1024 * 1024
MAX_SEGMENTS = 10
FAILURE_LOG_MAX_BYTES = 1048576
STRING_CAP = 300
ARRAY_CAP = 20
REASONS_CAP = 10
GIT_TIMEOUT_SECONDS = 5

REASON_CLASSES = ("invalid", "oversize", "lock-timeout", "unsafe-path", "os-error", "other")


def _sibling(name):
    """Sibling import that survives PYTHONSAFEPATH (the script dir is not on sys.path[0] then)."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    return importlib.import_module(name)


# --------------------------------------------------------------------------------------- #
# schema + validation (jsonschema when importable, ALWAYS the hand-rolled check as well)
# --------------------------------------------------------------------------------------- #
def schema_path():
    return os.path.join(os.path.dirname(HERE), "schema", "outcome-event.schema.json")


_SCHEMA_CACHE = None


def load_schema():
    global _SCHEMA_CACHE
    if _SCHEMA_CACHE is None:
        with open(schema_path(), encoding="utf-8") as fh:
            _SCHEMA_CACHE = json.load(fh)
    return _SCHEMA_CACHE


def _is_type(value, name):
    if name == "object":
        return isinstance(value, dict)
    if name == "array":
        return isinstance(value, list)
    if name == "string":
        return isinstance(value, str)
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if name == "boolean":
        return isinstance(value, bool)
    if name == "null":
        return value is None
    return False


def _pattern_ok(pattern, text):
    # JSON Schema `$` must not match before a trailing newline, and `\d` is ASCII here.
    if pattern.endswith("$") and not pattern.endswith("\\$"):
        pattern = pattern[:-1] + r"\Z"
    return re.search(pattern, text, re.ASCII) is not None


def _same(a, b):
    return type(a) is type(b) and a == b


def _check(value, schema, path, errs):
    """Interpret the subset of JSON Schema that schema/outcome-event.schema.json uses. Messages
    carry the path and the rule, never the offending value."""
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is_type(value, n) for n in names):
            errs.append(f"{path}: wrong type")
            return
    if "const" in schema and not _same(value, schema["const"]):
        errs.append(f"{path}: not the constant value")
    if "enum" in schema and not any(_same(value, m) for m in schema["enum"]):
        errs.append(f"{path}: not an allowed value")
    if "anyOf" in schema:
        if not any(not _sub(value, s, path) for s in schema["anyOf"]):
            errs.append(f"{path}: matches no allowed shape")
    if isinstance(value, str):
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errs.append(f"{path}: string too long")
        if "minLength" in schema and len(value) < schema["minLength"]:
            errs.append(f"{path}: string too short")
        if "pattern" in schema and not _pattern_ok(schema["pattern"], value):
            errs.append(f"{path}: does not match the required pattern")
    if _is_type(value, "number") and "minimum" in schema and value < schema["minimum"]:
        errs.append(f"{path}: below the minimum")
    if isinstance(value, list):
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errs.append(f"{path}: too many items")
        if "items" in schema:
            for i, item in enumerate(value):
                _check(item, schema["items"], f"{path}[{i}]", errs)
    if isinstance(value, dict):
        if "maxProperties" in schema and len(value) > schema["maxProperties"]:
            errs.append(f"{path}: too many keys")
        if "minProperties" in schema and len(value) < schema["minProperties"]:
            errs.append(f"{path}: too few keys")
        for k in schema.get("required", []):
            if k not in value:
                errs.append(f"{path}: missing required key {k!r}")
        props = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for k, v in value.items():
            if "propertyNames" in schema and _sub(k, schema["propertyNames"], path):
                errs.append(f"{path}: a key does not match the key pattern")
            if k in props:
                _check(v, props[k], f"{path}.{k}", errs)
            elif extra is False:
                errs.append(f"{path}: unknown key {k!r}")
            elif isinstance(extra, dict):
                _check(v, extra, f"{path}.{k}", errs)
    for sub in schema.get("allOf", []):
        _check(value, sub, path, errs)
    if "if" in schema and "then" in schema and not _sub(value, schema["if"], path):
        _check(value, schema["then"], path, errs)


def _sub(value, schema, path):
    errs = []
    _check(value, schema, path, errs)
    return errs


def structural_errors(event):
    """The hand-rolled check. It always runs, so the write boundary never degrades to a no-op when
    `jsonschema` is missing. It interprets the shipped schema and adds the cross-field rule."""
    if not isinstance(event, dict):
        return ["event is not a JSON object"]
    errs = []
    _check(event, load_schema(), "$", errs)
    if event.get("type") == "merge.result":
        prov, data = event.get("provenance"), event.get("data")
        if isinstance(prov, dict) and isinstance(data, dict) and prov.get("repo") != data.get("repo"):
            errs.append("$.data.repo: differs from provenance.repo")
    return errs


def validate_event(event):
    """Return a list of error strings; [] means valid. Uses `jsonschema` when importable, plus the
    hand-rolled check always."""
    errs = []
    try:
        import jsonschema  # type: ignore
    except ImportError:
        jsonschema = None  # type: ignore
    if jsonschema is not None:
        try:
            jsonschema.validate(event, load_schema())
        except jsonschema.ValidationError:  # type: ignore[attr-defined]
            errs.append("$: schema violation")
        except OSError:
            errs.append("$: schema file unreadable")
    errs.extend(structural_errors(event))
    return errs


# --------------------------------------------------------------------------------------- #
# redaction
# --------------------------------------------------------------------------------------- #
_USERINFO_RE = re.compile(r"://[^/@\s]+@")


# Identifier keys whose values come from scripts and git (paths, branch and release names). For these
# keys the known-format secret scan still runs; the entropy pass is skipped only when the whole value
# is a plain identifier or path (no `+` or `=`, which base64 secrets carry).
IDENTIFIER_KEYS = frozenset({"spec_ref", "head_ref", "base_ref", "atom", "release", "deck", "version"})
_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9._/-]{1,300}$")
# A `version` value is an identifier only when it has the shape of a version or a release id.
_VERSION_SLUG_RE = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*")
VERSION_MAX = 64


# A GitHub PR URL (key `pr_url`) or a repo slug (key `repo`) in its exact shape. `fullmatch`, so a
# trailing newline does not match. The owner and repository parts get the shared shape check below
# instead of the whole-value entropy pass, which sees a real URL as one high-entropy token.
_PR_URL_RE = re.compile(r"https://github\.com/(?P<owner>[A-Za-z0-9-]{1,39})/"
                        r"(?P<repo>[A-Za-z0-9_.-]{1,100})/pull/[0-9]{1,10}")
_REPO_SLUG_RE = re.compile(r"(?P<owner>[A-Za-z0-9-]{1,39})/(?P<repo>[A-Za-z0-9_.-]{1,100})")
_GITHUB_SHAPE = {"pr_url": _PR_URL_RE, "repo": _REPO_SLUG_RE}


def _token_shaped(sr, parts, hex_rule=False):
    """The shared shape check: True when any string in `parts` is token-shaped. 16 or more characters
    with an upper-case letter and a digit; 24 or more at or above the entropy threshold; or 20 or more
    hexadecimal digits only (`hex_rule`; the identifier keys keep their original two rules)."""
    for seg in parts:
        if len(seg) >= 16 and re.search(r"[A-Z]", seg) and re.search(r"[0-9]", seg):
            return True
        if len(seg) >= 24 and sr._shannon_entropy(seg) >= sr._ENTROPY_THRESHOLD:
            return True
        if hex_rule and len(seg) >= 20 and re.fullmatch(r"[0-9a-fA-F]+", seg):
            return True
    return False


def sanitize_string(s, key=None):
    """Return (text, redacted): strip URL user-info, redact a secret-shaped or high-entropy string,
    cut to 300 characters. The entropy pass has no line-context exemption (only pure hex of a known
    digest length is exempt, a plain identifier value of an IDENTIFIER_KEYS key, and a GitHub PR URL
    or repo slug of the `pr_url` / `repo` key, which get the segment check instead)."""
    sr = _sibling("foundry_security_review")
    text = _USERINFO_RE.sub("://", s)
    if key == "version":
        is_ident = len(text) <= VERSION_MAX and _VERSION_SLUG_RE.fullmatch(text) is not None
    else:
        is_ident = key in IDENTIFIER_KEYS and _IDENTIFIER_RE.match(text) is not None
    if is_ident:
        # Known token formats (the pinned ruleset) plus a per-segment check; no whole-value entropy
        # pass for a plain identifier. Paths, branch, atom, release and deck names are lower-case words.
        try:
            if any(rx.search(text) for _typ, rx in sr._RULES):
                return "[redacted]", True
            if _token_shaped(sr, re.split(r"[/._-]", text), hex_rule=(key == "version")):
                return "[redacted]", True
        except Exception:  # noqa: BLE001 -- a scan failure is never a silent clean
            return "[redacted]", True
        return text[:STRING_CAP], False
    shape = _GITHUB_SHAPE.get(key)
    m = shape.fullmatch(text) if shape is not None else None
    if m is not None:
        try:
            if any(rx.search(text) for _typ, rx in sr._RULES):
                return "[redacted]", True
            parts = []
            for name in ("owner", "repo"):
                part = m.group(name)
                parts.append(part)
                parts.extend(re.split(r"[._-]", part))
            if _token_shaped(sr, parts, hex_rule=True):
                return "[redacted]", True
        except Exception:  # noqa: BLE001 -- a scan failure is never a silent clean
            return "[redacted]", True
        return text[:STRING_CAP], False
    try:
        if sr.scan_text(text, "outcome-event"):
            return "[redacted]", True
    except Exception:  # noqa: BLE001 -- a scan failure is never a silent clean
        return "[redacted]", True
    for tok in sr._TOKEN_RE.findall(text):
        if sr._HEX_RE.match(tok) and len(tok) in sr._ALLOWLIST_HEX_LENS:
            continue
        if sr._shannon_entropy(tok) >= sr._ENTROPY_THRESHOLD:
            return "[redacted]", True
    return text[:STRING_CAP], False


def _walk(value, fn_str, cap_arrays, key=None):
    """Rebuild `value` with fn_str(text, key) applied to each string and arrays cut to the cap."""
    if isinstance(value, str):
        return fn_str(value, key)
    if isinstance(value, list):
        return [_walk(v, fn_str, cap_arrays, key) for v in value[:cap_arrays]]
    if isinstance(value, dict):
        return {k: _walk(v, fn_str, cap_arrays, k) for k, v in value.items()}
    return value


# --------------------------------------------------------------------------------------- #
# ledger root
# --------------------------------------------------------------------------------------- #
def _git_main_tree():
    try:
        r = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           capture_output=True, text=True, timeout=GIT_TIMEOUT_SECONDS)
    except Exception:  # noqa: BLE001 -- timeout, no git, anything: fall through to the cwd
        return None
    if r.returncode != 0:
        return None
    common = r.stdout.strip()
    if not common:
        return None
    return os.path.dirname(os.path.realpath(common))


def ledger_root(project_dir=None):
    """The directory whose `.foundry/` holds the ledger. Order: the argument; CLAUDE_PROJECT_DIR;
    the git main working tree, walked up to the nearest `.claude/foundry-project.json`; the cwd."""
    if project_dir:
        return os.path.realpath(project_dir)
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env:
        return os.path.realpath(env)
    main_tree = _git_main_tree()
    if main_tree:
        cp = _sibling("foundry_control_plane")
        cur = main_tree
        for _ in range(cp.MAX_LEVELS + 1):
            if os.path.isfile(os.path.join(cur, ".claude", "foundry-project.json")):
                return os.path.realpath(cur)
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent
        return os.path.realpath(main_tree)
    return os.path.realpath(os.getcwd())


def ledger_dir(project_dir=None):
    return os.path.join(ledger_root(project_dir), LEDGER_DIRNAME)


# --------------------------------------------------------------------------------------- #
# writer
# --------------------------------------------------------------------------------------- #
class _Failure(Exception):
    def __init__(self, cls, detail=""):
        super().__init__(f"{cls}: {detail}" if detail else cls)
        self.cls = cls
        self.detail = detail


def _utc_now_ts():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _check_ts(ts):
    """A caller-given `ts` (AC-ARD-4): the strict UTC form, and not more than 5 minutes ahead."""
    if not isinstance(ts, str):
        raise _Failure("invalid", "ts must be a string")
    try:
        parsed = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError as e:
        raise _Failure("invalid", "ts is not YYYY-MM-DDTHH:MM:SSZ") from e
    if (parsed - datetime.now(timezone.utc)).total_seconds() > 300:
        raise _Failure("invalid", "ts is in the future")
    return ts


def _build_event(event_type, data, provenance, source, ts=None):
    if not isinstance(event_type, str) or not isinstance(data, dict):
        raise _Failure("invalid", "type must be a string and data an object")
    if provenance is None:
        provenance = {}
    if not isinstance(provenance, dict):
        raise _Failure("invalid", "provenance must be an object")
    data = copy.deepcopy(data)
    prov = copy.deepcopy(provenance)
    if "session" not in prov and os.environ.get("CLAUDE_CODE_SESSION_ID"):
        prov["session"] = os.environ["CLAUDE_CODE_SESSION_ID"]
    # AC-OLG-19: array caps first, then redaction.
    if event_type == "ready.result" and isinstance(data.get("reasons"), list):
        data["reasons"] = data["reasons"][:REASONS_CAP]
    flag = {"redacted": False}

    def clean(text, key=None):
        out, red = sanitize_string(text, key)
        flag["redacted"] = flag["redacted"] or red
        return out

    data = _walk(data, clean, ARRAY_CAP)
    prov = _walk(prov, clean, ARRAY_CAP)
    event = {
        "schema_version": 1,
        "event_id": "evt_" + uuid.uuid4().hex,
        "ts": _utc_now_ts() if ts is None else _check_ts(ts),
        "type": event_type,
        "source": source,
        "provenance": prov,
        "data": data,
    }
    if flag["redacted"]:
        event["redacted"] = True
    errs = validate_event(event)
    if errs:
        raise _Failure("invalid", "; ".join(errs[:3]))
    return event


def _require_regular(fd):
    """Refuse a FIFO, device or other non-regular file at a ledger path (it could block forever)."""
    import stat as _stat
    if not _stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise _Failure("unsafe-path", "a ledger file is not a regular file")
    return fd


def _open_nofollow(path, flags, mode=0o600):
    nb = getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags | os.O_NOFOLLOW | os.O_CREAT | nb | getattr(os, "O_CLOEXEC", 0), mode)
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.EMLINK):
            raise _Failure("unsafe-path", "a ledger file is a symlink") from e
        if e.errno == getattr(errno, "ENXIO", -1):
            raise _Failure("unsafe-path", "a ledger file is not a regular file") from e
        raise
    _require_regular(fd)
    if nb:
        import fcntl as _fcntl
        _fcntl.fcntl(fd, _fcntl.F_SETFL, _fcntl.fcntl(fd, _fcntl.F_GETFL) & ~nb)
    return fd


def _ensure_dir(root):
    """lstat the ledger dir; create it (0o700) when missing; refuse a symlink or a non-directory."""
    path = os.path.join(root, LEDGER_DIRNAME)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        os.makedirs(root, exist_ok=True)
        created = False
        try:
            os.mkdir(path, 0o700)
            created = True
        except FileExistsError:
            pass
        st = os.lstat(path)
        if created and not os.path.islink(path):
            os.chmod(path, 0o700, follow_symlinks=False) if os.chmod in os.supports_follow_symlinks else os.chmod(path, 0o700)
    import stat as _stat
    if _stat.S_ISLNK(st.st_mode) or not _stat.S_ISDIR(st.st_mode):
        raise _Failure("unsafe-path", "the ledger dir is a symlink or not a directory")
    return path


def _acquire_lock(fd):
    deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError as e:
            if e.errno not in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
                raise
        if time.monotonic() >= deadline:
            raise _Failure("lock-timeout", "the lock was not free within 2 seconds")
        time.sleep(0.01)


def _segments(directory):
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    return sorted(n for n in names if SEGMENT_RE.match(n))


def _rotate(directory, active_path):
    seg = os.path.join(directory, "outcomes-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + ".jsonl")
    if os.path.lexists(seg):
        return False
    os.rename(active_path, seg)
    names = _segments(directory)
    while len(names) > MAX_SEGMENTS:
        os.unlink(os.path.join(directory, names.pop(0)))
    return True


def _refuse_symlink(path):
    if os.path.islink(path):
        raise _Failure("unsafe-path", "a ledger file is a symlink")


def _write_locked(directory, line):
    # The failure log opens lazily (only after a failure), so its symlink check happens here too.
    _refuse_symlink(os.path.join(directory, FAILURE_LOG_NAME))
    lock_fd = _open_nofollow(os.path.join(directory, LOCK_NAME), os.O_RDWR)
    try:
        _acquire_lock(lock_fd)
        active = os.path.join(directory, ACTIVE_NAME)
        fd = _open_nofollow(active, os.O_WRONLY | os.O_APPEND)
        try:
            if os.fstat(fd).st_size >= ROTATE_BYTES:
                rotated = _rotate(directory, active)
                if rotated:
                    os.close(fd)
                    fd = -1
                    fd = _open_nofollow(active, os.O_WRONLY | os.O_APPEND)
            n = os.write(fd, line)
            if n != len(line):
                raise _Failure("os-error", "short write")
        finally:
            if fd >= 0:
                os.close(fd)
    finally:
        os.close(lock_fd)  # closing the descriptor releases the flock


def _log_failure(root, source, cls):
    """Best-effort: one line to the failure log while it is small. Every error is ignored."""
    try:
        directory = _ensure_dir(root)
        fd = _open_nofollow(os.path.join(directory, FAILURE_LOG_NAME), os.O_WRONLY | os.O_APPEND)
        try:
            if os.fstat(fd).st_size < FAILURE_LOG_MAX_BYTES:
                src = source if isinstance(source, str) and re.fullmatch(r"[a-z0-9_.-]{1,64}", source) else "invalid"
                os.write(fd, f"{_utc_now_ts()}\t{src}\t{cls}\n".encode("ascii"))
        finally:
            os.close(fd)
    except Exception:  # noqa: BLE001
        pass


def append_event(event_type, data, provenance=None, *, source, project_dir=None, ts=None):
    """Append one validated event. `ts` (optional) is the event time; the default is now. Returns (event, None) or (None, reason); never raises."""
    root = None
    try:
        root = ledger_root(project_dir)
        event = _build_event(event_type, data, provenance, source, ts)
        line = (json.dumps(event, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        if len(line) > MAX_LINE_BYTES:
            raise _Failure("oversize", f"the encoded line is {len(line)} bytes")
        directory = _ensure_dir(root)
        _write_locked(directory, line)
        return event, None
    except _Failure as f:
        cls, reason = f.cls, str(f)
    except OSError as e:
        cls, reason = "os-error", f"os-error: errno {e.errno}"
    except Exception as e:  # noqa: BLE001 -- fail-open by contract
        cls, reason = "other", f"other: {type(e).__name__}"
    try:
        sys.stderr.write(f"outcome-ledger: write failed: {reason}\n")
    except Exception:  # noqa: BLE001
        pass
    if root is not None:
        _log_failure(root, source, cls)
    return None, reason


# --------------------------------------------------------------------------------------- #
# reader
# --------------------------------------------------------------------------------------- #
def _read_file(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0))
    _require_regular(fd)
    try:
        chunks = []
        while True:
            b = os.read(fd, 1 << 20)
            if not b:
                break
            chunks.append(b)
        return b"".join(chunks)
    finally:
        os.close(fd)


def read_events(project_dir=None, types=None):
    """Return (events, skipped): valid events in ledger order, and the count of invalid lines. Writes
    nothing and raises nothing."""
    import stat as _stat
    directory = os.path.join(ledger_root(project_dir), LEDGER_DIRNAME)
    try:
        st = os.lstat(directory)
    except OSError:
        return [], 0
    if _stat.S_ISLNK(st.st_mode) or not _stat.S_ISDIR(st.st_mode):
        return [], 1
    wanted = set(types) if types else None
    names = _segments(directory)
    if os.path.lexists(os.path.join(directory, ACTIVE_NAME)):
        names.append(ACTIVE_NAME)
    events, skipped = [], 0
    for name in names:
        try:
            raw = _read_file(os.path.join(directory, name))
        except (OSError, _Failure):
            skipped += 1
            continue
        for chunk in raw.split(b"\n"):
            if not chunk:
                continue
            try:
                ev = json.loads(chunk.decode("utf-8"))
                bad = bool(structural_errors(ev))
            except Exception:  # noqa: BLE001
                bad = True
            if bad:
                skipped += 1
            elif wanted is None or ev["type"] in wanted:
                events.append(ev)
    return events, skipped


def failure_count(project_dir=None):
    """The number of lines in the failure log (0 when absent or unreadable)."""
    path = os.path.join(ledger_root(project_dir), LEDGER_DIRNAME, FAILURE_LOG_NAME)
    try:
        return _read_file(path).count(b"\n")
    except (OSError, _Failure):
        return 0
