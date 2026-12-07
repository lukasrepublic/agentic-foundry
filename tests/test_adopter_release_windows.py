"""Tests for the release windows of an adopter (charter: foundry-learning-adopter-release-windows):
AC-ARW-1..12.

The ingest tests run the real `git` on throwaway repositories (commit times set through the git
environment). No test uses the network or a real ledger: CLAUDE_PROJECT_DIR is a temporary directory.
"""
import hashlib
import json
import os
import re
import subprocess
import sys

import pytest

from conftest import REPO_ROOT, load_module

SCRIPTS = os.path.join(REPO_ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import foundry_outcome_writers as ow  # noqa: E402
import foundry_outcomes as fo  # noqa: E402
import foundry_retro as fr  # noqa: E402
from test_outcome_writers import assert_valid, events  # noqa: E402
from test_retrospective import (  # noqa: E402,F401  (plug is an autouse fixture of the retro fixtures)
    REPO, TARGET, W, D, _valid_analysis, get_store, new_item, plug, proposal, put_store, run, series_world)

release = load_module("scripts/foundry_release.py", "foundry_release_arw")


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    proj.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@example.com"),
                 ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@example.com")):
        monkeypatch.setenv(k, v)
    return proj


@pytest.fixture
def proj(tmp_path):
    return str(tmp_path / "proj")


@pytest.fixture
def cli():
    return load_module("scripts/foundry-outcome.py", "foundry_outcome_cli_arw")


def closed_events(proj):
    return [e for e in events(proj, ["release.verify"]) if e["data"]["check"] == "release-closed"]


# --------------------------------------------------------------------------------------- AC-ARW-1
def _rv(version, check):
    return {"schema_version": 1, "event_id": "evt_%032x" % 1, "ts": "2026-03-01T12:00:00Z",
            "type": "release.verify", "source": "test", "provenance": {"release": "r1"},
            "data": {"version": version, "check": check, "ok": True}}


def _schema_ok(ev):
    import jsonschema
    schema = json.load(open(os.path.join(REPO_ROOT, "schema", "outcome-event.schema.json")))
    try:
        jsonschema.validate(ev, schema)
    except jsonschema.ValidationError:
        return fo.validate_event(ev) == [] and False
    return fo.validate_event(ev) == []


@pytest.mark.parametrize("version,check,ok", [
    ("r62", "release-closed", True),
    ("hotfix-v1.17.1", "release-closed", True),
    ("r62", "tag-pin", False),
    ("r62", "published", False),
    ("1.2.3", "tag-pin", True),
    ("1.2.3", "published", True),
    ("a..b", "release-closed", False),
    ("R62", "release-closed", False),
    ("../x", "release-closed", False),
    ("r" * 64, "release-closed", True),
    ("r" * 65, "release-closed", False),
    ("1.2.3", "other", False),
])
def test_schema_versions_by_check(version, check, ok):
    ev = _rv(version, check)
    assert _schema_ok(ev) is ok
    assert (fo.validate_event(ev) == []) is ok     # the hand-rolled check agrees


# --------------------------------------------------------------------------------------- AC-ARW-2
def _active_release(proj, rid="r62"):
    d = os.path.join(proj, ".foundry", "releases", rid)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "release.yaml"), "w", encoding="utf-8") as fh:
        fh.write(f"id: {rid}\ndescription: d\nstate: active  # keep\natoms:\n"
                 "  - id: a1\n    spec_ref: specs/a1.md\n    contract_ref: specs/a1.yaml\n    depends_on: []\n")
    return release.load_release(rid, project_dir=proj)


def _close(rel, proj):
    return release.transition(rel, "completed", project_dir=proj, authorized_fn=lambda a: True,
                              merged_fn=lambda a: True)


def test_close_writes_one_event_and_a_second_close_none(proj):
    rel = _close(_active_release(proj), proj)
    assert rel.state == "completed"
    (ev,) = closed_events(proj)
    assert_valid(ev)
    assert ev["data"] == {"version": "r62", "check": "release-closed", "ok": True}
    assert ev["provenance"] == {"release": "r62"}
    # a second close (the manifest is set back by hand) writes no second event
    path = os.path.join(proj, ".foundry", "releases", "r62", "release.yaml")
    text = open(path).read().replace("state: completed", "state: active")
    open(path, "w").write(text)
    _close(release.load_release("r62", project_dir=proj), proj)
    assert len(closed_events(proj)) == 1


def test_a_failed_write_keeps_the_transition(proj, monkeypatch, capsys):
    monkeypatch.setattr(fo, "append_event", lambda *a, **k: (None, "boom"))
    rel = _close(_active_release(proj), proj)
    assert rel.state == "completed"
    assert "state: completed" in open(os.path.join(proj, ".foundry", "releases", "r62", "release.yaml")).read()
    assert closed_events(proj) == []
    # a raising writer changes nothing either
    monkeypatch.setattr(ow, "record", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    rel = _close(_active_release(proj, "r63"), proj)
    assert rel.state == "completed"
    assert "write failed" in capsys.readouterr().err


def test_the_cli_close_exit_code_does_not_depend_on_the_write(proj, monkeypatch, capsys):
    _active_release(proj)
    monkeypatch.setattr(fo, "append_event", lambda *a, **k: (None, "boom"))
    monkeypatch.setattr(release, "derive_closure", lambda *a, **k: [])
    assert release.main(["close", "r62"]) == 0
    assert "CLOSED" in capsys.readouterr().out


# ------------------------------------------------------------------------ the manifest history fixture
def _git(root, *args, date=None):
    env = dict(os.environ)
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    subprocess.run(["git", "-C", root, "-c", "commit.gpgsign=false", *args], check=True,
                   capture_output=True, text=True, env=env)


def _manifest(root, rid, state, directory=None):
    d = os.path.join(root, ".foundry", "releases", directory or rid)
    os.makedirs(d, exist_ok=True)
    # "RAW:<text>" writes the text as it is (a broken revision); else a small manifest of that state
    text = state[4:] if state.startswith("RAW:") else (f"id: {rid}\ndescription: {hashlib.sha256(rid.encode()).hexdigest()}"
                                                       f"{hashlib.sha256(rid[::-1].encode()).hexdigest()}\n"
                                                       f"state: {state}\natoms: []\n")
    with open(os.path.join(d, "release.yaml"), "w", encoding="utf-8") as fh:
        fh.write(text)


class _Clock:
    """Commit dates that only move forward, one day for each commit (git needs this for `--follow`)."""

    def __init__(self):
        self.day = 0

    def next(self):
        self.day += 1
        return f"2026-01-{self.day:02d}T10:00:00Z"


def _commit(root, clock, msg="c"):
    date = clock.next()
    _git(root, "add", "-A", date=date)
    _git(root, "commit", "-q", "-m", msg, "--allow-empty", date=date)
    return date


def _history_repo(proj):
    """Return (root, dates). `dates[name]` is the commit time that must be found for that release."""
    root, clock, dates = proj, _Clock(), {}
    subprocess.run(["git", "init", "-q", root], check=True)
    # r61: active, then completed, then an edit after
    _manifest(root, "r61", "active")
    _commit(root, clock)
    _manifest(root, "r61", "completed")
    dates["r61"] = _commit(root, clock)
    with open(os.path.join(root, ".foundry", "releases", "r61", "release.yaml"), "a") as fh:
        fh.write("note: later edit\n")
    _commit(root, clock)
    # r60: a legacy `done` state
    _manifest(root, "r60", "done")
    dates["r60"] = _commit(root, clock)
    # r62: completed before a rename of its directory
    _manifest(root, "r62", "active", "old62")
    _commit(root, clock)
    _manifest(root, "r62", "completed", "old62")
    dates["r62"] = _commit(root, clock)
    _git(root, "mv", ".foundry/releases/old62", ".foundry/releases/r62")
    _commit(root, clock)
    # r63: completed after a rename
    _manifest(root, "r63", "active", "old63")
    _commit(root, clock)
    _git(root, "mv", ".foundry/releases/old63", ".foundry/releases/r63")
    _commit(root, clock)
    _manifest(root, "r63", "completed")
    dates["r63"] = _commit(root, clock)
    # r64: an unparseable revision lies between active and completed
    _manifest(root, "r64", "active")
    _commit(root, clock)
    _manifest(root, "r64", "RAW:state: [unclosed\n  : {\n")
    _commit(root, clock)
    _manifest(root, "r64", "completed")
    dates["r64"] = _commit(root, clock)
    # r66: committed active; r67: not completed; two bad directory names and a stray file are tracked
    _manifest(root, "r66", "active")
    _manifest(root, "r67", "active")
    for bad in ("R68", "a..b"):
        _manifest(root, "x", "completed", bad)
    with open(os.path.join(root, ".foundry", "releases", "note.txt"), "w") as fh:
        fh.write("not a release\n")
    _commit(root, clock)
    # r66 becomes completed in the working tree only; r65 is completed and never committed
    _manifest(root, "r66", "completed")
    _manifest(root, "r65", "completed")
    return root, dates


def _ingest_releases(cli, capsys):
    rc = cli.main(["ingest-releases"])
    return rc, capsys.readouterr().out.strip()


# --------------------------------------------------------------------------------- AC-ARW-3, -4, -5
def test_ingest_history_cases(cli, proj, capsys):
    root, dates = _history_repo(proj)
    rc, out = _ingest_releases(cli, capsys)
    assert rc == 0
    got = {e["data"]["version"]: e for e in closed_events(proj)}
    assert sorted(got) == ["r60", "r61", "r62", "r63", "r64"]
    # r61: the first completed commit, not the later edit; r60: a legacy `done` state; r62: completed
    # before the rename, found through it; r63: completed after the rename; r64: the unparseable
    # revision is passed over
    assert {k: v["ts"] for k, v in got.items()} == dates
    assert len(set(dates.values())) == 5
    for ev in got.values():
        assert_valid(ev)
        assert ev["source"] == "foundry-outcome-ingest" and ev["data"]["ok"] is True
        assert ev["provenance"] == {"release": ev["data"]["version"]}
    # skipped and counted: r65 untracked, r66 with no completed revision, R68 and a..b bad names
    assert out == "ingest-releases: written 5 skipped 4"
    # a second run writes nothing
    rc, out = _ingest_releases(cli, capsys)
    assert out == "ingest-releases: written 0 skipped 4"
    assert len(closed_events(proj)) == 5


def test_a_release_the_lifecycle_closed_is_not_written_again(cli, proj, capsys):
    root, _dates = _history_repo(proj)
    fo.append_event("release.verify", {"version": "r61", "check": "release-closed", "ok": True},
                    {"release": "r61"}, source="foundry-release")
    _ingest_releases(cli, capsys)
    assert [e["source"] for e in closed_events(proj) if e["data"]["version"] == "r61"] == ["foundry-release"]


def test_shallow_clone_skips_every_release(cli, tmp_path, monkeypatch, capsys):
    src = str(tmp_path / "src")
    subprocess.run(["git", "init", "-q", src], check=True)
    clock = _Clock()
    _manifest(src, "r61", "active")
    _commit(src, clock)
    _manifest(src, "r61", "completed")
    _commit(src, clock)
    clone = str(tmp_path / "clone")
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{src}", clone], check=True,
                   capture_output=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", clone)
    rc, out = _ingest_releases(cli, capsys)
    assert rc == 0 and out == "ingest-releases: written 0 skipped 1"
    assert events(clone, ["release.verify"]) == []


def test_no_git_or_not_a_work_tree_skips_every_release(cli, proj, tmp_path, monkeypatch, capsys):
    _manifest(proj, "r61", "completed")
    _manifest(proj, "r62", "completed")
    rc, out = _ingest_releases(cli, capsys)           # a directory that is not a git working tree
    assert rc == 0 and out == "ingest-releases: written 0 skipped 2"
    subprocess.run(["git", "init", "-q", proj], check=True)
    _commit(proj, _Clock())
    empty = tmp_path / "nogit"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))             # git is missing
    rc, out = _ingest_releases(cli, capsys)
    assert rc == 0 and out == "ingest-releases: written 0 skipped 2"
    assert closed_events(proj) == []


def test_no_releases_directory_is_a_clean_zero(cli, proj, capsys):
    subprocess.run(["git", "init", "-q", proj], check=True)
    assert _ingest_releases(cli, capsys) == (0, "ingest-releases: written 0 skipped 0")


# --------------------------------------------------------------------------------------- AC-ARW-6
def _config(proj, **retro):
    os.makedirs(os.path.join(proj, ".claude"), exist_ok=True)
    with open(os.path.join(proj, ".claude", "foundry-project.json"), "w") as fh:
        json.dump({"retro": retro} if retro else {}, fh)


def _closed(w, ts, rid):
    return w.add("release.verify", ts, {"version": rid, "check": "release-closed", "ok": True},
                 {"release": rid})


def test_source_choice(proj):
    tag_only = W(proj)
    tag_only.tag(D(10), "1.0.0")
    closed_only = W(proj)
    _closed(closed_only, D(10), "r61")
    both = W(proj)
    both.tag(D(10), "1.0.0")
    _closed(both, D(11), "r61")
    assert fr.choose_source([]) == "tag-pin"
    assert fr.choose_source(tag_only.events) == "tag-pin"
    assert fr.choose_source(closed_only.events) == "release-closed"
    assert fr.choose_source(both.events) == "tag-pin"
    # the configuration wins, both ways
    assert fr.choose_source(both.events, "release-closed") == "release-closed"
    assert fr.choose_source(closed_only.events, "tag-pin") == "tag-pin"
    _config(proj, release_source="release-closed")
    assert fr.configured_source(proj) == "release-closed"
    _config(proj)
    assert fr.configured_source(proj) is None
    _config(proj, release_source="nope")
    with pytest.raises(fr.RetroError):
        fr.configured_source(proj)


def test_windows_come_only_from_the_chosen_source(proj):
    w = W(proj)
    w.merge(D(5), 1)
    w.tag(D(10), "1.0.0")
    w.merge(D(15), 2)
    _closed(w, D(20), "r61")
    w.merge(D(25), 3)
    w.flush()
    _config(proj, release_source="release-closed")
    rep = json.loads(run("release", "r61", "--json")[1])
    assert rep["release_source"] == "release-closed" and rep["window"] == {"start": None, "end": D(20)}
    assert run("release", "1.0.0", "--json")[0] == 2           # a tag is not a release of this source
    _config(proj, release_source="tag-pin")
    rep = json.loads(run("release", "1.0.0", "--json")[1])
    assert rep["release_source"] == "tag-pin" and rep["window"] == {"start": None, "end": D(10)}
    assert run("release", "r61", "--json")[0] == 2
    _config(proj)                                             # no config, a tag-pin event: tag-pin
    assert json.loads(run("release", "--json")[1])["release_source"] == "tag-pin"


# ------------------------------------------------------------------------------ AC-ARW-7, -8, -9
def _closed_world(proj, same_ts=False):
    w = W(proj)
    for n in range(3):
        w.merge(D(2, n), 10 + n)                                # window of r61
    for n in range(6):
        w.merge(D(15, n), 20 + n, fix=n % 3, ci=n % 2 == 0)     # window of r62
    w.merge(D(30), 40)                                          # after r62
    _closed(w, D(10), "r61")
    _closed(w, D(10) if same_ts else D(20), "r62")
    w.flush()
    return w


@pytest.fixture
def no_vkey(monkeypatch):
    def boom(version):
        raise AssertionError(f"_vkey called on a release id: {version!r}")
    monkeypatch.setattr(fr, "_vkey", boom)


def test_release_report_for_closed_releases(proj, no_vkey):
    _closed_world(proj)
    put_store(proj, [])
    rep = json.loads(run("release", "r62", "--json", "--now", D(40))[1])
    assert rep["version"] == "r62" and rep["provisional"] is False and rep["release_source"] == "release-closed"
    assert rep["window"] == {"start": D(10), "end": D(20)}
    assert rep["metrics"]["merge_rate"]["sample"] == 6
    first = json.loads(run("release", "r61", "--json", "--now", D(40))[1])
    assert first["window"] == {"start": None, "end": D(10)} and first["metrics"]["merge_rate"]["sample"] == 3
    assert [s["version"] for s in rep["signoff"]] == ["r61", "r62"]
    assert [s["outcome"] for s in rep["signoff"]] == ["accepted", "pending"]
    # the provisional window runs from the last release to now
    prov = json.loads(run("release", "--json", "--now", D(40))[1])
    assert prov["provisional"] is True and prov["window"] == {"start": D(20), "end": D(40)}
    assert prov["metrics"]["merge_rate"]["sample"] == 1
    assert run("release", "r99", "--json")[0] == 2


def test_two_closes_with_the_same_ts_order_by_id(proj, no_vkey):
    _closed_world(proj, same_ts=True)
    put_store(proj, [])
    L = fr.new_ledger(fr._read_events(proj), None, set(), proj)
    assert L.source == "release-closed" and L.versions == ["r61", "r62"]
    assert L.prev("r62") == "r61" and L.window("r62") == (D(10), D(10))
    rep = json.loads(run("release", "r62", "--json", "--now", D(40))[1])
    assert rep["window"] == {"start": D(10), "end": D(10)}
    assert json.loads(run("release", "r61", "--json", "--now", D(40))[1])["window"]["end"] == D(10)


def test_analysis_curate_and_checked_releases_use_the_release_id(proj, tmp_path, no_vkey):
    _closed_world(proj)
    # an improvement PR merged in the window of r61, proposed for a metric
    put_store(proj, [new_item(id="LI-0d", status="proposed", proposal=proposal(pr=10, metric="merge_rate"))])
    rc, out, err = run("curate", "r62")
    assert rc == 0, err
    item = get_store(proj)["items"][0]
    assert item["status"] == "adopted" and item["adopted_release"] == "r61"
    assert [c["version"] for c in item["checked_releases"]] == ["r62"]
    # analysis writes under the release id
    sha = json.loads(run("release", "r62", "--json")[1])["report_core_sha256"]
    path = tmp_path / "a.json"
    path.write_text(json.dumps(_valid_analysis("r62", sha)))
    rc, out, err = run("analysis", "r62", "--file", str(path))
    assert rc == 0, err
    stored = os.path.join(proj, ".foundry", "retro", "r62", "analysis.json")
    assert json.load(open(stored))["version"] == "r62"
    assert json.loads(run("release", "r62", "--json")[1])["analysis"]["version"] == "r62"
    items = {i["id"]: i for i in get_store(proj)["items"]}
    assert any(r["version"] == "r62" for i in items.values() for r in i["analysis_refs"])
    # an id that is not a known release never reaches the path
    path.write_text(json.dumps(_valid_analysis("../x", sha)))
    assert run("analysis", "../x", "--file", str(path))[0] == 2
    assert run("curate", "../x")[0] == 2


def test_tag_pin_values_do_not_change_with_closed_events_present(proj):
    w, _versions = series_world(proj, [50, 52, 50, 52, 50, 52])
    put_store(proj, [])
    before = json.loads(run("release", "1.5.0", "--json")[1])
    _closed(w, D(55), "r61")
    w.flush()
    after = json.loads(run("release", "1.5.0", "--json")[1])
    assert after["release_source"] == "tag-pin"
    for key in ("metrics", "window", "report_core_sha256", "signoff", "provisional"):
        assert after[key] == before[key]


def test_no_vkey_call_on_a_release_id_in_the_source():
    text = open(os.path.join(SCRIPTS, "foundry_retro.py"), encoding="utf-8").read()
    uses = [m.start() for m in re.finditer(r"_vkey\(", text)]
    # the definition, the tag-pin sort and the tag-pin fallback of `prev` are the only uses
    assert len(uses) == 3, [text[u - 60:u + 30] for u in uses]


# --------------------------------------------------------------------------- AC-ARW-10, -12
def test_skills_and_docs_name_the_release_ingest():
    tick = open(os.path.join(REPO_ROOT, "skills/command-deck/tick-prompt.template.md"), encoding="utf-8").read()
    assert "ingest-releases" in tick
    assert tick.index("ingest-releases") < tick.index("foundry-retro.py\" triggers")
    how = open(os.path.join(REPO_ROOT, "docs/how-to/measure-and-improve.md"), encoding="utf-8").read()
    for word in ("ingest-releases", "retro.release_source", "release-closed", "tag-pin"):
        assert word in how
    log = open(os.path.join(REPO_ROOT, "CHANGELOG.md"), encoding="utf-8").read()
    m = re.search(r"^## v[\d.]+ — Unreleased\n(.*?)(?=^## v)", log, re.S | re.M)
    assert m and "ingest-releases" in m.group(1)
