#!/usr/bin/env python3
"""foundry-command-deck-watch — the watcher lifecycle behind `/foundry:command-deck`.

`foundry_command_deck.py` answers *what is true right now* (the ready-set, the wave barrier, the
clock, the landing evidence). This module is the surface around it: render the tick prompt a
scheduled watcher fires, and remember that a watcher was armed at all.

**Why the record exists.** A scheduled tick job is SESSION-ONLY — it lives in the running session,
is written to no file, dies when that session exits, and auto-expires after 7 days regardless. So
the fact that a programme is *supposed* to be watched cannot live in the job. It lives here, on
disk, under `.foundry/watchers/<programme>.json`, and a session that starts to find a record whose
job it does not hold knows to re-arm rather than to assume someone else is driving.

The record is a NOTE, never an authority: it grants nothing, gates nothing, and is not consulted by
any derivation. `status` reports the record and the live measurement side by side precisely so a
stale record cannot be mistaken for a running watcher.

Everything here is read-only against the corpus. The only writes are the watcher record itself.

    foundry_command_deck_watch.py prompt  <programme> [--cron EXPR] [--root DIR]
    foundry_command_deck_watch.py status  <programme> [--root DIR] [--json]
    foundry_command_deck_watch.py record  <programme> --job-id ID [--cron EXPR] [--root DIR]
    foundry_command_deck_watch.py forget  <programme> [--root DIR]
    foundry_command_deck_watch.py list    [--root DIR] [--json]
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import re
import shlex
import sys

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import foundry_command_deck as cd  # noqa: E402
import foundry_release as fr  # noqa: E402

# Off-the-hour by default: `*/20` lands every user on the same instant, and a deck that contends
# with sibling sessions for the same machine is the failure that moved a real run off it.
DEFAULT_CRON = "7,27,47 * * * *"

# The runtime auto-expires a recurring job after 7 days. Not ours to change; ours to SAY.
JOB_TTL_DAYS = 7

TEMPLATE_NAME = "tick-prompt.template.md"


class WatchError(Exception):
    pass


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _stamp(when: dt.datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_stamp(value):
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _slug(programme: str) -> str:
    """The same `[a-z0-9-]+` shape `load_release` enforces, applied before this module touches a
    path. Resolution is still delegated to `resolve_programme` — this only keeps a bad identifier
    out of `os.path.join` on the way there."""
    if not isinstance(programme, str) or not re.fullmatch(r"[a-z0-9]+(?:[.-][a-z0-9]+)*", programme.strip()):
        raise WatchError(f"programme identifier {programme!r} is not a [a-z0-9-]+ slug")
    return programme.strip()


# ── the watcher record ───────────────────────────────────────────────────────────────────────

def record_path(programme: str, project_dir=None) -> str:
    root = fr._project_dir(project_dir)
    return os.path.join(root, ".foundry", "watchers", f"{_slug(programme)}.json")


def read_record(programme: str, project_dir=None):
    """The record, or None when there is none. Distinguishes "no watcher recorded" from "could not
    read": an unreadable record RAISES rather than reading as absent."""
    path = record_path(programme, project_dir)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            rec = json.load(fh)
    except (OSError, json.JSONDecodeError) as e:
        raise WatchError(f"watcher record exists but could not be read: {path}: {e}")
    # Valid JSON that is not an object is still an unreadable record. Without this the value flows
    # into `.get()` downstream and raises an uncaught AttributeError — a traceback where this
    # module promises a REFUSED line, which is the same "could not look" case wearing a crash.
    if not isinstance(rec, dict):
        raise WatchError(
            f"watcher record is not a JSON object ({type(rec).__name__}): {path}"
        )
    return rec


def write_record(programme: str, job_id: str, cron: str, project_dir=None) -> dict:
    path = record_path(programme, project_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    armed = _now()
    rec = {
        "programme": _slug(programme),
        "job_id": cd.as_data(job_id),
        "cron": cd.as_data(cron),
        "armed_at": _stamp(armed),
        "expires_at": _stamp(armed + dt.timedelta(days=JOB_TTL_DAYS)),
        "armed_by_session": os.environ.get("CLAUDE_SESSION_ID", ""),
    }
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, indent=2, sort_keys=True)
        fh.write("\n")
    return rec


def forget_record(programme: str, project_dir=None) -> bool:
    path = record_path(programme, project_dir)
    if not os.path.isfile(path):
        return False
    os.remove(path)
    return True


def list_records(project_dir=None) -> list:
    base = os.path.join(fr._project_dir(project_dir), ".foundry", "watchers")
    if not os.path.isdir(base):
        return []
    out = []
    for name in sorted(os.listdir(base)):
        if not name.endswith(".json"):
            continue
        try:
            out.append(read_record(name[:-5], project_dir) or {})
        except WatchError as e:
            out.append({"programme": name[:-5], "unreadable": str(e)})
    return out


def record_age(rec) -> dict:
    """Whether the runtime would still be holding this job. `unknown` when the stamp will not
    parse — never silently 'fresh'."""
    expires = _parse_stamp((rec or {}).get("expires_at"))
    if expires is None:
        return {"expired": None, "remaining_hours": None}
    remaining = (expires - _now()).total_seconds() / 3600
    return {"expired": remaining <= 0, "remaining_hours": round(remaining, 1)}


# ── agent-teams advisory gate (AC-SUB-2) ────────────────────────────────────────────────────────
# The ready set is advisory (never authoritative) in a team session, because Routines/native task
# assignment there is the actual queue — this reuses the SAME effective-settings `env` read the
# doctor's own `agent-teams` probe already does (feat-agent-teams-enablement, AC-ATE-4), rather
# than re-deriving it, so the doctor's on/off verdict and this header can never disagree.

_AGENT_TEAMS_ENV_KEY = "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"
ADVISORY_HEADER = "advisory — the task list is the queue"


def _load_doctor_module():
    """Best-effort dynamic load of the sibling doctor script (hyphenated filename, so a plain
    `import` cannot name it) -- mirrors `scripts/foundry-doctor.py`'s OWN `_load_*_module` helpers
    for its sibling hyphenated scripts. Returns None on any failure (missing file, syntax error,
    etc.) so the caller always has the bounded-read fallback below."""
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "foundry-doctor.py")
    if not os.path.isfile(path):
        return None
    try:
        spec = importlib.util.spec_from_file_location("_cdw_doctor_agent_teams", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


def _import_permission_floor():
    """Deferred import of the shared bounded-read module (AC-RES-3) -- never at module load time,
    matching this file's own `_load_doctor_module` posture: a broken/absent
    `foundry_permission_floor.py` must degrade this advisory gate to its safe default (`False`),
    never raise out of `agent_teams_advisory_on`."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import foundry_permission_floor as pf
    return pf


def agent_teams_advisory_on(project_dir=None) -> bool:
    """Whether the ready set should render under the advisory header: the effective settings
    files' `env` block sets `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` to `"1"`, at the SAME
    ascending-precedence layers (user, project, project-local) the doctor's `agent-teams` probe
    reads. NEVER raises -- any failure resolves to `False` (outside a team session, nothing
    changes is the safe default).

    AC-RES-3: reuses `foundry_permission_floor.load_settings_env` (the SAME shared bounded read
    the doctor's own `check_agent_teams_flag` calls) rather than maintaining a local copy of the
    doctor's read -- first via the doctor module when it is importable (kept, since a real doctor
    run and this header can then never disagree even on some OTHER probe surface), otherwise via
    the shared module directly."""
    root = fr._project_dir(project_dir)
    doctor = _load_doctor_module()
    if doctor is not None:
        try:
            _ok, detail = doctor.check_agent_teams_flag(project_dir=root)
            return isinstance(detail, str) and detail.startswith("on")
        except Exception:
            pass
    # Fallback: the doctor module could not be loaded -- read the SAME shared helper directly.
    try:
        pf = _import_permission_floor()
        paths = [os.path.join(os.path.expanduser("~"), ".claude", "settings.json")]
        paths += [os.path.join(root, rel) for rel in pf.SETTINGS_RELATIVE_PATHS]  # one source (review)
        env = pf.load_settings_env(paths)
        return env.get(_AGENT_TEAMS_ENV_KEY) == "1"
    except Exception:
        return False


# ── measurement ──────────────────────────────────────────────────────────────────────────────

def measure(programme: str, project_dir=None, branch="main") -> dict:
    """The live programme measurement plus the watcher record, side by side.

    The two are reported separately and never reconciled here: a record is a note that a watcher was
    armed, and only the session holding the job can say whether it still fires.
    """
    release = cd.resolve_programme(programme, project_dir=project_dir)
    rs = cd.ready_set(release, project_dir=project_dir, branch=branch)
    rows = fr.derive_run_state(release, project_dir=project_dir, branch=branch)

    counts = {}
    for row in rows:
        counts[row.get("state") or "UNKNOWN"] = counts.get(row.get("state") or "UNKNOWN", 0) + 1

    rec = read_record(programme, project_dir)
    return {
        "programme": release.id,
        "description": cd.as_data(release.description),
        "release_state": release.state,
        "measured_at": _stamp(_now()),
        "total": len(release.atoms),
        "counts": counts,
        "ready": rs["ready"],
        "excluded": rs["excluded"],
        "open_wave": rs["open_wave"],
        "watcher": rec,
        "watcher_age": record_age(rec) if rec else None,
    }


# ── done_when / escalate_when (AC-DWE-3) ────────────────────────────────────────────────────────

# The one standing rule every ready atom's stop criterion is subtracted from
# (feat-foundry-contract-done-when-escalate-when, AC-DWE-3). Rendered verbatim into the tick
# prompt — never paraphrased, so a diff against the charter's wording stays a literal string
# compare.
STANDING_YIELD_RULE = (
    "yield ONLY on done_when met | escalate_when hit | a fork the fork policy parks; "
    "anything else is a Next Task and the tick continues."
)

_MD_BULLET_RE = re.compile(r"^\s*[-*]\s+(\S.*)$")


def _parse_markdown_list_section(text: str, heading: str) -> list:
    """Leniently parse a `## <heading>` section's bullet list out of charter markdown. Stops at
    the next heading of level <= 2. Returns [] when the section or its bullets are absent — this
    is a best-effort reader over prose, not a schema-validated parse (the contract path is the
    schema-validated one)."""
    items: list = []
    in_section = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            level = len(stripped) - len(stripped.lstrip("#"))
            title = stripped[level:].strip()
            if in_section and level <= 2:
                break
            if level == 2 and title.casefold() == heading.casefold():
                in_section = True
            continue
        if in_section:
            m = _MD_BULLET_RE.match(line)
            if m:
                items.append(m.group(1).strip())
    return items


def _done_escalate_from_contract(root: str, contract_ref: str) -> "tuple[list, list]":
    path = os.path.join(root, contract_ref)
    try:
        with open(path, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh) or {}
    except (OSError, yaml.YAMLError):
        return [], []
    if not isinstance(doc, dict):
        return [], []
    dw = doc.get("done_when")
    ew = doc.get("escalate_when")
    return ([str(x) for x in dw] if isinstance(dw, list) else [],
            [str(x) for x in ew] if isinstance(ew, list) else [])


def _done_escalate_from_charter(root: str, charter_ref: str) -> "tuple[list, list]":
    path = os.path.join(root, charter_ref)
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return [], []
    return (_parse_markdown_list_section(text, "Done when"),
            _parse_markdown_list_section(text, "Escalate when"))


def done_when_escalate_when(atom, project_dir=None) -> "tuple[list, list]":
    """AC-DWE-3: this atom's (done_when, escalate_when) lists — read from its contract when it
    carries a `contract_ref` with those fields set, or from its charter's `## Done when` /
    `## Escalate when` sections when it carries a `charter_ref` (added to `Atom` by a sibling
    atom, release-loader-vocabulary, riding in parallel — read via `getattr` so neither atom's
    Atom-class edit conflicts with the other's; NEVER import a `charter_ref` symbol directly).
    `charter_ref` takes precedence when present: a charter-lane atom's contract is not the
    hash-frozen record (the charter README: "no hash freeze... the committed charter is the
    record"), so its stop criteria live in the charter, not the contract.
    Returns ([], []) — rendered as "(not declared)" by the caller — on any read/parse failure or
    when neither field is populated."""
    root = fr._project_dir(project_dir)
    charter_ref = getattr(atom, "charter_ref", None)
    if charter_ref:
        return _done_escalate_from_charter(root, charter_ref)
    contract_ref = getattr(atom, "contract_ref", None)
    if contract_ref:
        return _done_escalate_from_contract(root, contract_ref)
    return [], []


def _render_done_escalate_block(release, ready_ids, project_dir=None) -> str:
    if not ready_ids:
        return "(no ready atoms)"
    lines = []
    for aid in ready_ids:
        atom = release.by_id.get(aid)
        done, escalate = done_when_escalate_when(atom, project_dir) if atom else ([], [])
        done_text = "; ".join(done) if done else "(not declared)"
        escalate_text = "; ".join(escalate) if escalate else "(not declared)"
        lines.append(f"  - {aid}")
        lines.append(f"      done_when: {done_text}")
        lines.append(f"      escalate_when: {escalate_text}")
    return "\n".join(lines)


# ── the tick prompt ──────────────────────────────────────────────────────────────────────────

def _template_text() -> str:
    """The tick-prompt template shipped beside the skill."""
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(here, "..", "skills", "command-deck", TEMPLATE_NAME),
        os.path.join(os.environ.get("CLAUDE_PLUGIN_ROOT", ""), "skills", "command-deck", TEMPLATE_NAME),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                return fh.read()
    raise WatchError(
        "the tick-prompt template was not found. Looked in: "
        + ", ".join(os.path.normpath(c) for c in candidates if c)
    )


def _snapshot(m: dict, advisory: bool = False) -> str:
    """§5 of the prompt: a state line that WILL be stale by the next tick, and says so.

    Deliberately a snapshot rather than a live query. It carries "re-measure, do not trust this
    line" and its job is to train re-measurement — a prompt that quietly stayed current would
    instead train the agent to trust a number nothing re-derives.

    `advisory` (AC-SUB-2): when the session has native agent-teams on, the ready-set line renders
    under the `ADVISORY_HEADER` -- the task list (Routines / native task assignment) is the real
    queue there, and this line is a snapshot, never an instruction to dispatch it directly.
    Outside a team session `advisory` is False and nothing about this line changes.
    """
    counts = " · ".join(f"{k} {v}" for k, v in sorted(m["counts"].items())) or "(no rows derived)"
    lines = [
        f"{m['programme']} — {m['total']} atoms, release state {fr.display_state(m['release_state'])}.",
        f"Counts at arm time: {counts}.",
        f"Open wave: {m['open_wave'] if m['open_wave'] is not None else 'none — no unfinished wave'}.",
    ]
    if m["ready"]:
        if advisory:
            lines.append(f"{ADVISORY_HEADER}:")
            lines.append(f"  Ready to dispatch at arm time: {', '.join(m['ready'])}.")
        else:
            lines.append(f"Ready to dispatch at arm time: {', '.join(m['ready'])}.")
    else:
        lines.append("Nothing was ready at arm time. Every atom's exclusion reason:")
        for aid, why in sorted(m["excluded"].items()):
            lines.append(f"  - {aid}: {why}")
    return "\n".join(lines)


# Review round 1 of PR #184: the same <=12-PHYSICAL-line ceiling AC-PSM-3 states for the
# SessionStart injection is enforced HERE too, defensively -- a state.yaml with many entries must
# not blow up the tick prompt either.
_STATE_SUMMARY_LINE_CEILING = 12


def _state_summary(release, project_dir=None) -> str:
    """§-1 of the prompt (AC-PSM-2): the programme's `state.yaml`, next_action first, rendered
    BEFORE the ready set is ever discussed. Absence -- no state.yaml at all -- is reported as one
    line, never fabricated as an empty summary; an existing-but-empty state.yaml is reported as
    such too, distinctly.

    Every free-text value (`next_action`, and every entry of the four lists) is routed through
    `cd.as_data()` -- the same manifest-free-text sanitizer the rest of this module already
    trusts for dispatch prompts -- before it ever reaches this string: a state.yaml is
    operator-authored today, but it is written by `write-state` too, and an embedded newline,
    ANSI escape, bidi override or zero-width run must never render deceptively or widen this
    block by a physical line (PR #184 review round 1, finding 1)."""
    try:
        state = cd.load_wave_state(release.id, project_dir=project_dir)
    except cd.CommandDeckError as e:
        return f"state.yaml exists but did not load: {cd.as_data(str(e))}"
    if state is None:
        return "No state.yaml recorded for this programme yet."
    if not state:
        return "state.yaml is empty."
    lines = []
    next_action = state.get("next_action")
    next_action_text = (
        cd.as_data(next_action) if isinstance(next_action, str) and next_action.strip() else ""
    )
    lines.append(f"next_action: {next_action_text}" if next_action_text else "next_action: (none recorded)")
    for key in ("decisions", "artifacts", "open_risks", "amendments_needed"):
        vals = state.get(key) or []
        if not vals:
            continue
        if key == "artifacts":
            rendered = "; ".join(
                f"{cd.as_data(a.get('path'))} ({cd.as_data(a.get('reuse_as'))})"
                for a in vals if isinstance(a, dict)
            )
        else:
            rendered = "; ".join(cd.as_data(v) for v in vals)
        lines.append(f"{key}: {rendered}")
    # Defense in depth, re-derived from the ASSEMBLED text rather than trusted as an invariant of
    # the sanitizer above: split on the physical newline and cap it, so a future key this function
    # forgets to route through as_data() still cannot widen the block past the ceiling.
    text = "\n".join(lines)
    physical = text.split("\n")
    if len(physical) > _STATE_SUMMARY_LINE_CEILING:
        text = "\n".join(physical[:_STATE_SUMMARY_LINE_CEILING])
    return text


def render_prompt(programme: str, project_dir=None, branch="main", cron=DEFAULT_CRON) -> str:
    root = fr._project_dir(project_dir)
    m = measure(programme, project_dir=project_dir, branch=branch)
    release = cd.resolve_programme(programme, project_dir=project_dir)
    # The prompt renders shell the tick will run, so the workspace path is quoted for the shell.
    # A macOS home directory with a space in it otherwise renders a `cd` that silently truncates —
    # and running from the wrong directory is the exact failure §0b of the template exists to catch.
    quoted_root = shlex.quote(root)
    measurement = (
        f"python3 ${{CLAUDE_PLUGIN_ROOT}}/scripts/foundry_command_deck_watch.py status "
        f"{m['programme']} --root {quoted_root}"
    )
    subs = {
        "{{PROGRAMME_ID}}": m["programme"],
        "{{WORKSPACE_PATH}}": quoted_root,
        "{{MEASUREMENT_COMMAND}}": measurement,
        "{{MANIFEST_PATH}}": f".foundry/releases/{m['programme']}/release.yaml",
        "{{CRON}}": cron,
        "{{ARMED_AT}}": m["measured_at"],
        "{{SNAPSHOT}}": _snapshot(m, advisory=agent_teams_advisory_on(project_dir=root)),
        "{{STATE_SUMMARY}}": _state_summary(release, project_dir=project_dir),
        "{{STANDING_YIELD_RULE}}": STANDING_YIELD_RULE,
        "{{DONE_ESCALATE}}": _render_done_escalate_block(release, m["ready"], project_dir=project_dir),
    }
    text = _template_text()
    for key, value in subs.items():
        text = text.replace(key, value)
    return text


# ── CLI ──────────────────────────────────────────────────────────────────────────────────────

def _render_status(m: dict) -> None:
    print(f"COMMAND DECK — {m['programme']}  [{fr.display_state(m['release_state'])}]")
    print(f"  measured    {m['measured_at']}")
    print(f"  atoms       {m['total']} total · " +
          (" · ".join(f"{k} {v}" for k, v in sorted(m["counts"].items())) or "no rows derived"))
    print(f"  open wave   {m['open_wave'] if m['open_wave'] is not None else 'none'}")
    print()
    if m["ready"]:
        print(f"  READY ({len(m['ready'])}) — dispatchable right now:")
        for aid in m["ready"]:
            print(f"    - {aid}")
    else:
        print("  READY (0) — nothing dispatchable. Why, per atom:")
        for aid, why in sorted(m["excluded"].items()):
            print(f"    - {aid}: {why}")
    print()
    rec, age = m["watcher"], m["watcher_age"]
    if rec is None:
        print("  watcher     NO RECORD — no watcher has been armed for this programme from this")
        print("              workspace, or the record was forgotten. This is not proof that no")
        print("              session is driving it; it is only the absence of a note.")
    else:
        expiry = "expiry UNKNOWN (unparseable stamp)"
        if age and age["expired"] is True:
            expiry = "EXPIRED — the runtime has dropped this job; re-arm"
        elif age and age["expired"] is False:
            expiry = f"expires in {age['remaining_hours']}h"
        print(f"  watcher     job {rec.get('job_id')} · cron {rec.get('cron')}")
        print(f"              armed {rec.get('armed_at')} · {expiry}")
        print("              A RECORD IS NOT A RUNNING WATCHER. The job is session-only: if the")
        print("              session that armed it has exited, nothing fires. Confirm with the")
        print("              scheduler's own listing before believing this line.")


def main(argv=None):
    ap = argparse.ArgumentParser(description="command-deck watcher lifecycle")
    ap.add_argument("cmd", choices=["prompt", "status", "record", "forget", "list"])
    ap.add_argument("programme", nargs="?", default=None)
    ap.add_argument("--root", default=os.environ.get("CLAUDE_PROJECT_DIR", os.getcwd()))
    ap.add_argument("--branch", default="main")
    ap.add_argument("--cron", default=DEFAULT_CRON)
    ap.add_argument("--job-id", default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    try:
        if args.cmd == "list":
            recs = list_records(args.root)
            if args.json:
                print(json.dumps(recs, indent=2, sort_keys=True))
            elif not recs:
                print("no watcher records in this workspace "
                      "(.foundry/watchers/ is empty or absent)")
            else:
                for rec in recs:
                    age = record_age(rec)
                    state = ("UNREADABLE" if rec.get("unreadable") else
                             "EXPIRED" if age["expired"] else
                             f"{age['remaining_hours']}h left" if age["expired"] is False else
                             "expiry UNKNOWN")
                    print(f"  {rec.get('programme'):<40} job {rec.get('job_id','-'):<12} {state}")
            return 0

        if not args.programme:
            print("no programme given; in-flight programmes:")
            for r in cd.list_inflight(args.root):
                print(f"  {r['id']}  [{fr.display_state(r['state'])}]  {r['description'][:80]}")
            return 2

        if args.cmd == "prompt":
            print(render_prompt(args.programme, project_dir=args.root,
                                branch=args.branch, cron=args.cron))
            return 0

        if args.cmd == "status":
            m = measure(args.programme, project_dir=args.root, branch=args.branch)
            print(json.dumps(m, indent=2, sort_keys=True)) if args.json else _render_status(m)
            return 0

        if args.cmd == "record":
            if not args.job_id:
                print("command-deck: REFUSED — record needs the scheduler's --job-id. Recording a "
                      "watcher with no job id would leave a note nothing can be matched against.",
                      file=sys.stderr)
                return 2
            rec = write_record(args.programme, args.job_id, args.cron, project_dir=args.root)
            print(f"recorded watcher for {rec['programme']}: job {rec['job_id']}, "
                  f"cron {rec['cron']}, expires {rec['expires_at']}")
            return 0

        if args.cmd == "forget":
            if forget_record(args.programme, project_dir=args.root):
                print(f"forgot the watcher record for {args.programme}. The scheduled job itself "
                      f"is NOT cancelled by this — cancel it with the scheduler.")
            else:
                print(f"no watcher record for {args.programme}; nothing to forget")
            return 0

    except (WatchError, cd.CommandDeckError, fr.ReleaseError) as e:
        print(f"command-deck: REFUSED — {e}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
