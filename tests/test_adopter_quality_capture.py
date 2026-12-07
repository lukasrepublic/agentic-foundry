"""Tests for the release quality snapshots of an adopter (charter: foundry-learning-adopter-quality-capture):
AC-AQC-1..12.

Capture tests use a temporary git repo with a committed shell recipe that copies a fixture report. No test
runs npm or a recipe that installs packages. CLAUDE_PROJECT_DIR is a temporary directory.
"""
import contextlib
import io
import json
import os
import subprocess
import sys

import pytest

from conftest import REPO_ROOT, load_module

SCRIPTS = os.path.join(REPO_ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import foundry_outcomes as fo  # noqa: E402
import foundry_quality as fq  # noqa: E402
from test_adopter_release_windows import _active_release, _close, release  # noqa: E402,F401
from test_quality_metrics import Repo, git, junit_set, run_cli, seed_snapshot, seed_tag, write  # noqa: E402
from test_retrospective import D, W, plug, run  # noqa: E402,F401  (plug is an autouse fixture)

SLUG = "acme/widget"


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    proj.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    tmpd = tmp_path / "tmpdir"
    tmpd.mkdir()
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", str(tmpd))
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@example.com"),
                 ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@example.com")):
        monkeypatch.setenv(k, v)
    return proj


@pytest.fixture
def proj(tmp_path):
    return str(tmp_path / "proj")


def config(proj, repos=(SLUG,), source=None):
    retro = {"repos": list(repos)}
    if source:
        retro["release_source"] = source
    write(os.path.join(proj, ".claude", "foundry-project.json"), json.dumps({"retro": retro}))


def at(monkeypatch, iso):
    monkeypatch.setenv("GIT_AUTHOR_DATE", iso)
    monkeypatch.setenv("GIT_COMMITTER_DATE", iso)


def closed(w, ts, rid):
    return w.add("release.verify", ts, {"version": rid, "check": "release-closed", "ok": True}, {"release": rid})


def rcap(rp, rid="r62", commit=None, **kw):
    """An in-process release-id capture. Returns (exit, stdout lines, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    kw.setdefault("repo", SLUG)
    rc = fq.capture("release", commit, repo_dir=rp.path, out=out, err=err, release_id=rid, **kw)
    return rc, [ln for ln in out.getvalue().split("\n") if ln], err.getvalue()


def snapshots():
    evs, _ = fo.read_events(None, ["quality.snapshot"])
    return evs


def history(monkeypatch, tmp_path, recipe_set=None):
    """main: A (Jan 1), B (Jan 2); a side branch commit S (Jan 3); merge M (Jan 7). Returns (repo, hashes)."""
    at(monkeypatch, "2026-01-01T10:00:00Z")
    rp = Repo(tmp_path, recipe_set if recipe_set is not None else junit_set())
    a = rp.head()
    git(rp.path, "checkout", "-q", "-b", "side")
    at(monkeypatch, "2026-01-03T10:00:00Z")
    write(os.path.join(rp.path, "side.txt"), "s\n")
    s = rp.commit("side")
    git(rp.path, "checkout", "-q", "main")
    at(monkeypatch, "2026-01-02T10:00:00Z")
    write(os.path.join(rp.path, "b.txt"), "b\n")
    b = rp.commit("b")
    at(monkeypatch, "2026-01-07T10:00:00Z")
    git(rp.path, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    m = rp.head()
    rp.set_origin_head()
    return rp, {"a": a, "b": b, "s": s, "m": m}


# --------------------------------------------------------------------------------------- AC-AQC-1
@pytest.mark.parametrize("rid", ["r62", "1.2.3", "a", "r6.2-x", "a" * 64])
def test_release_id_accepted(rid):
    assert fq.validate_capture_args("release", None, None, None, "10", release_id=rid) == (None, 10)


@pytest.mark.parametrize("rid", ["R62", "a..b", "", "-a", "a-", "a b", "a" * 65, "r62\n", "a/b"])
def test_release_id_refused(rid):
    with pytest.raises(fq.QualityError):
        fq.validate_capture_args("release", None, None, None, "10", release_id=rid)


def test_exactly_one_of_version_and_release_id():
    with pytest.raises(fq.QualityError):
        fq.validate_capture_args("release", None, "1.2.3", None, "10", release_id="r62")
    with pytest.raises(fq.QualityError):
        fq.validate_capture_args("release", None, None, None, "10")
    assert fq.validate_capture_args("release", None, "1.2.3", None, "10") == (None, 10)


def test_cli_refuses_with_exit_2(proj):
    for args in (["--release-id", "R62"], [], ["--release-id", "r62", "--version", "1.0.0"]):
        r = run_cli(["capture", "--scope", "release", "--commit", "HEAD", *args])
        assert r.returncode == 2 and r.stderr.startswith("quality error:"), (args, r.stderr)


# --------------------------------------------------------------------------------------- AC-AQC-2
def test_provenance_of_both_kinds(tmp_path, monkeypatch, proj):
    config(proj)
    rp, h = history(monkeypatch, tmp_path)
    assert rcap(rp, "r62", commit=h["b"])[0] == 0
    out = io.StringIO()
    assert fq.capture("release", h["a"], version="1.2.3", repo=SLUG, repo_dir=rp.path, out=out,
                      err=io.StringIO()) == 0
    rel = {e["provenance"]["release"]: e["provenance"]["commit"] for e in snapshots()}
    assert rel == {"r62": h["b"], "v1.2.3": h["a"]}


def test_a_snapshot_of_another_label_is_not_reused(tmp_path, monkeypatch, proj):
    config(proj)
    rp, h = history(monkeypatch, tmp_path)
    out = io.StringIO()
    fq.capture("release", h["b"], version="1.2.3", repo=SLUG, repo_dir=rp.path, out=out, err=io.StringIO())
    rcap(rp, "r62", commit=h["b"])
    assert sorted(e["provenance"]["release"] for e in snapshots()) == ["r62", "v1.2.3"]


# --------------------------------------------------------------------------------------- AC-AQC-3
def test_the_first_parent_commit_before_the_close_time(tmp_path, monkeypatch, proj):
    config(proj)
    rp, h = history(monkeypatch, tmp_path)
    w = W(proj)
    closed(w, "2026-01-05T00:00:00Z", "r62")
    w.flush()
    rc, lines, err = rcap(rp, "r62")
    assert rc == 0 and len(lines) == 1
    (ev,) = snapshots()
    # B, not the side commit S (newer than B, older than the close time) and not the merge M
    assert ev["provenance"]["commit"] == h["b"] and ev["provenance"]["release"] == "r62"
    assert "refs/remotes/origin/main" in err and h["b"] in err


def test_an_explicit_commit_is_used_as_given(tmp_path, monkeypatch, proj):
    config(proj)
    rp, h = history(monkeypatch, tmp_path)
    assert rcap(rp, "r62", commit=h["a"])[0] == 0      # no event needed
    assert snapshots()[0]["provenance"]["commit"] == h["a"]


def test_refused_with_no_event_or_no_commit(tmp_path, monkeypatch, proj):
    config(proj)
    rp, h = history(monkeypatch, tmp_path)
    with pytest.raises(fq.QualityError) as e:
        rcap(rp, "r62")
    assert "no release-closed event" in str(e.value) and "refs/remotes/origin/main" in str(e.value)
    w = W(proj)
    closed(w, "2025-12-31T00:00:00Z", "r62")          # before the first commit
    w.flush()
    with pytest.raises(fq.QualityError) as e:
        rcap(rp, "r62")
    assert "no commit" in str(e.value) and "refs/remotes/origin/main" in str(e.value)
    assert snapshots() == []
    r = run_cli(["capture", "--scope", "release", "--release-id", "r62", "--repo", SLUG,
                 "--repo-dir", rp.path])
    assert r.returncode == 2 and "no commit" in r.stderr


# --------------------------------------------------------------------------------------- AC-AQC-4
def test_a_repo_outside_the_retro_set_is_refused(tmp_path, monkeypatch, proj):
    config(proj, repos=("example-owner/example-repo",))
    rp, h = history(monkeypatch, tmp_path)
    with pytest.raises(fq.QualityError) as e:
        rcap(rp, "r62", commit=h["a"])
    assert "example-owner/example-repo" in str(e.value) and SLUG in str(e.value)
    assert snapshots() == []


# --------------------------------------------------------------------------------------- AC-AQC-5
def pend(proj):
    return fq.pending()["releases"]


def test_pending_lists_release_ids_oldest_first(proj):
    config(proj, source="release-closed")
    w = W(proj)
    closed(w, D(12), "r63")
    closed(w, D(10), "r61")
    closed(w, D(11), "r62")
    w.flush()
    assert pend(proj) == [{"version": v, "kind": "release-id"} for v in ("r61", "r62", "r63")]
    seed_snapshot(SLUG, "release", "c" * 40, release="r62")
    assert pend(proj) == [{"version": v, "kind": "release-id"} for v in ("r61", "r63")]
    r = run_cli(["pending", "--json"])
    assert json.loads(r.stdout)["releases"] == pend(proj)


def test_pending_ignores_a_snapshot_from_a_repo_outside_the_set(proj):
    config(proj, source="release-closed")
    w = W(proj)
    closed(w, D(10), "r61")
    w.flush()
    seed_snapshot("example-owner/example-repo", "release", "c" * 40, release="r61")
    assert pend(proj) == [{"version": "r61", "kind": "release-id"}]


def test_pending_for_tag_pin_keeps_its_versions(proj):
    config(proj, source="tag-pin")
    seed_tag("1.2.0")
    seed_tag("1.3.0")
    seed_snapshot(SLUG, "release", "c" * 40, release="v1.2.0")
    assert pend(proj) == [{"version": "1.3.0", "kind": "version"}]


# --------------------------------------------------------------------------------------- AC-AQC-6
def lock_path(proj):
    return os.path.join(proj, ".foundry", "quality", "capture.lock")


def put_lock(proj, pid, start):
    """A lock FILE with content but no flock on it: it never blocks a capture."""
    write(lock_path(proj), json.dumps({"pid": pid, "start": start}))


def vcap(rp, **kw):
    out, err = io.StringIO(), io.StringIO()
    rc = fq.capture("release", "HEAD", version="1.0.0", repo=SLUG, repo_dir=rp.path, out=out, err=err, **kw)
    return rc, out.getvalue()


def _hold_flock(path):
    """Start a child process that holds an exclusive flock on `path` until it is killed."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    code = ("import fcntl,os,sys,time;fd=os.open(sys.argv[1],os.O_RDWR|os.O_CREAT,0o600);"
            "fcntl.flock(fd,fcntl.LOCK_EX);print('held',flush=True);time.sleep(60)")
    child = subprocess.Popen([sys.executable, "-c", code, path], stdout=subprocess.PIPE, text=True)
    assert child.stdout.readline().strip() == "held"
    return child


def test_a_lock_held_by_another_process_refuses(tmp_path, proj):
    pytest.importorskip("fcntl")
    rp = Repo(tmp_path, junit_set())
    child = _hold_flock(lock_path(proj))
    try:
        with pytest.raises(fq.QualityError, match="a release capture is running"):
            vcap(rp)
        assert snapshots() == []
        r = run_cli(["capture", "--scope", "release", "--version", "1.0.0", "--commit", "HEAD", "--repo",
                     SLUG, "--repo-dir", rp.path], env_extra={"CLAUDE_PROJECT_DIR": proj})
        assert r.returncode == 2 and "a release capture is running" in r.stderr
    finally:
        child.kill()
        child.wait()


def test_a_lock_left_by_a_killed_process_does_not_block(tmp_path, proj):
    pytest.importorskip("fcntl")
    rp = Repo(tmp_path, junit_set())
    child = _hold_flock(lock_path(proj))
    child.kill()
    child.wait()
    assert os.path.exists(lock_path(proj))               # the file stays; the kernel freed the flock
    assert vcap(rp)[0] == 0 and len(snapshots()) == 1


def test_a_lock_file_without_a_flock_does_not_block(tmp_path, proj):
    rp = Repo(tmp_path, junit_set())
    put_lock(proj, os.getpid(), "1")
    assert vcap(rp)[0] == 0 and len(snapshots()) == 1
    write(lock_path(proj), "not json")
    other = Repo(tmp_path, junit_set(), name="w2")
    assert fq.capture("release", "HEAD", version="1.0.1", repo=SLUG, repo_dir=other.path,
                      out=io.StringIO(), err=io.StringIO()) == 0


def test_the_lock_is_free_after_a_failed_capture(tmp_path, monkeypatch, proj):
    pytest.importorskip("fcntl")
    import fcntl
    rp = Repo(tmp_path, junit_set())
    seen = {}

    def boom(*a, **k):
        seen["lock"] = json.load(open(lock_path(proj)))
        raise RuntimeError("x")

    monkeypatch.setattr(fq, "measure_commit", boom)
    with pytest.raises(RuntimeError):
        vcap(rp)
    assert seen["lock"]["pid"] == os.getpid() and "start" in seen["lock"]
    fd = os.open(lock_path(proj), os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)      # free again: no BlockingIOError
    finally:
        os.close(fd)


def test_a_symlinked_quality_directory_is_refused(tmp_path, proj):
    rp = Repo(tmp_path, junit_set())
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    os.makedirs(os.path.join(proj, ".foundry"))
    os.symlink(str(elsewhere), os.path.join(proj, ".foundry", "quality"))
    with pytest.raises(fq.QualityError, match="symlink"):
        vcap(rp)
    assert os.listdir(str(elsewhere)) == [] and snapshots() == []


def test_a_symlinked_lock_file_is_refused(tmp_path, proj):
    pytest.importorskip("fcntl")
    rp = Repo(tmp_path, junit_set())
    target = tmp_path / "target"
    target.write_text("keep")
    os.makedirs(os.path.join(proj, ".foundry", "quality"))
    os.symlink(str(target), lock_path(proj))
    with pytest.raises(fq.QualityError, match="symlink"):
        vcap(rp)
    assert target.read_text() == "keep" and snapshots() == []


def test_a_pr_capture_ignores_the_lock(tmp_path, proj):
    pytest.importorskip("fcntl")
    rp = Repo(tmp_path, junit_set())
    write(os.path.join(rp.path, "n.txt"), "n\n")
    rp.commit("feature")
    child = _hold_flock(lock_path(proj))
    try:
        rc = fq.capture("pr", "HEAD", base="HEAD~1", repo=SLUG, repo_dir=rp.path, out=io.StringIO(),
                        err=io.StringIO())
        assert rc == 0
    finally:
        child.kill()
        child.wait()


# --------------------------------------------------------------------------------------- AC-AQC-7
def test_closing_a_release_prints_the_command_and_runs_nothing(proj, capsys, monkeypatch):
    monkeypatch.setattr(fq, "capture", lambda *a, **k: pytest.fail("the close ran a capture"))
    rel = _close(_active_release(proj), proj)
    assert rel.state == "completed"
    err = capsys.readouterr().err
    lines = [ln for ln in err.splitlines() if "foundry-quality.py capture --scope release --release-id r62" in ln]
    assert len(lines) == 1
    assert snapshots() == []


# --------------------------------------------------------------------------------------- AC-AQC-8
def test_the_tick_template_names_the_step():
    text = open(os.path.join(REPO_ROOT, "skills", "command-deck", "tick-prompt.template.md"),
                encoding="utf-8").read()
    for needle in ("foundry-quality.py\" pending --json", "--release-id", "--version",
                   "background", "Do not wait", "Next Task line, never a blocker"):
        assert needle in text, needle


# --------------------------------------------------------------------------------------- AC-AQC-9
def test_the_release_retro_shows_the_captured_values(tmp_path, monkeypatch, proj):
    config(proj, source="release-closed")
    rp, h = history(monkeypatch, tmp_path)
    w = W(proj)
    closed(w, "2026-01-05T00:00:00Z", "r62")
    w.flush()
    assert rcap(rp, "r62")[0] == 0
    (ev,) = snapshots()
    rc, out, err = run("release", "r62", "--json", "--now", D(40))
    assert rc == 0, err
    q = json.loads(out)["metrics"]
    assert q["size_lines"]["value"] == ev["data"]["values"]["size_lines"] > 0
    assert q["tests_failed"]["value"] == ev["data"]["values"]["tests_failed"]


# --- adopter acceptance finding: an SSH-alias origin names the repository -------------------------
def _alias_repo(tmp_path, monkeypatch, config_text):
    import subprocess as sp
    repo = tmp_path / "alias-repo"
    repo.mkdir()
    sp.run(["git", "init", "-q", str(repo)], check=True)
    sp.run(["git", "-C", str(repo), "remote", "add", "origin", "git@gh-work:example-owner/example-repo.git"],
           check=True)
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    if config_text is not None:
        (home / ".ssh" / "config").write_text(config_text)
    monkeypatch.setenv("HOME", str(home))
    return str(repo)


def test_ssh_alias_origin_names_the_repository(tmp_path, monkeypatch):
    repo = _alias_repo(tmp_path, monkeypatch, "Host gh-work\n  HostName github.com\n")
    assert fq.repo_slug(repo) == "example-owner/example-repo"


def test_unknown_alias_origin_still_needs_repo(tmp_path, monkeypatch):
    repo = _alias_repo(tmp_path, monkeypatch, None)
    assert fq.repo_slug(repo) is None


# --- security review of PR 389: atomic lock, own-lock release, fail closed, quoting ----------------
def test_a_lock_that_cannot_be_made_in_a_writable_ledger_fails_closed(proj, monkeypatch):
    def refuse(*a, **k):
        raise PermissionError("no")
    monkeypatch.setattr(fq.os, "open", refuse)
    with pytest.raises(fq.QualityError, match="cannot create the capture lock"):
        fq.acquire_capture_lock()


def test_tick_template_quotes_the_release_value():
    text = open(os.path.join(REPO_ROOT, "skills", "command-deck", "tick-prompt.template.md"),
                encoding="utf-8").read()
    assert "--release-id '<version>'" in text and "single quotes" in text
