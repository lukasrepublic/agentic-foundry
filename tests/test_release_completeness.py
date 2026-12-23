"""feat-foundry-release-completeness: the cut-release skill drives the whole release, and
`foundry-cut-release.py --next` / `--verify-complete` read live state and say whether it is complete.

One class per acceptance criterion (AC-RCM-1..14, except AC-RCM-5 which is in
tests/test_github_release_workflow.py). Everything runs offline: real git repositories with a local bare
`origin`, and a fake `gh`, a fake `npm` and a logging `git` wrapper first on PATH (tests/release_fixture.py).
"""
import importlib.util
import json
import os
import re
import subprocess
import sys

import pytest
import yaml

from release_fixture import Fx as _BaseFx, git, mini_repo, write

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(REPO_ROOT, "scripts")
CUT = os.path.join(SCRIPTS, "foundry-cut-release.py")
NOTES = os.path.join(SCRIPTS, "foundry_release_notes.py")
DOCTOR = os.path.join(SCRIPTS, "foundry-doctor.py")

if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import foundry_release_notes as rn  # noqa: E402
import foundry_docs_sweep as ds  # noqa: E402


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cut = _load("cut_release_under_test", CUT)
doctor = _load("doctor_under_test", DOCTOR)

ITEM_ORDER = ["tag", "npm", "github-release", "docs-impact", "readme-surface", "retired-names", "docs-sweep",
              "docs-repos", "workspace-mentions", "quality-capture", "retro"]

SWEEP_SOURCE = "scripts/sweepthing.py"
SWEEP_DOC = "docs/guide.md"


class Fx(_BaseFx):
    """The shared release fixture plus the docs sweep (charter release-docs-sweep). R changes a script and a
    doc that names it, so the sweep has one candidate; the sweep file is the last commit of R. Pass
    `sweep=False` for a release with no sweep file, or `sweep_reason=` to change the recorded reason."""

    sweep_on = True

    def build(self, stage, *args, sweep=True, **kw):
        self.sweep_on = sweep
        extra = dict(kw.pop("extra_r", None) or {})
        extra.setdefault(SWEEP_SOURCE, "print('x')\n")
        extra.setdefault(SWEEP_DOC, "guide v2 names sweepthing.py\n")
        return super().build(stage, *args, extra_r=extra, **kw)

    def commit_files(self, files, msg, date):
        sha = super().commit_files(files, msg, date)
        if msg != "R" or not self.sweep_on or self.first or not os.path.isdir(os.path.join(self.project, ".git")):
            return sha
        if os.path.isdir(self.handbook):
            git(self.handbook, "update-ref", "refs/remotes/origin/main", "HEAD")
        try:
            res = ds.build(self.tree, "HEAD", self.version, self.project)
        except Exception:  # noqa: BLE001 -- a hand-built release that has no previous tag has nothing to sweep
            return sha
        if not res["candidates"]:
            return sha
        for cand in res["candidates"]:
            ds.record_verdict(self.tree, self.version, self.project, cand["doc"], "updated", "fixture: changed")
        self.t("add", "-A")
        self.t("commit", "-qm", "sweep", date=date)
        return self.t("rev-parse", "HEAD")


@pytest.fixture
def fxdir(tmp_path):
    return tmp_path / "fx"


def add_retro(fx, version=None, doc=None, version_dir=None):
    """Write the retro analysis file the `retro` item observes (charter retro-release-invocation)."""
    v = version or fx.version
    body = doc if doc is not None else {"version": v, "report_core_sha256": "0" * 64,
                                        "findings": [], "recommendations": []}
    path = os.path.join(fx.project, ".foundry", "retro", version_dir or v, "analysis.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(body if isinstance(body, str) else json.dumps(body))
    return path


def read(rel):
    with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


# ------------------------------------------------------------------------------------------------ #
class TestSkillDrivesWholeRelease:
    """AC-RCM-1"""

    def _split(self):
        text = read("skills/cut-release/SKILL.md")
        m = re.match(r"\A---\n(.*?)\n---\n(.*)\Z", text, re.S)
        return yaml.safe_load(m.group(1)), m.group(2)

    def test_frontmatter_has_no_disable_model_invocation_and_a_short_operator_only_description(self):
        fm, _ = self._split()
        assert "disable-model-invocation" not in fm
        desc = fm["description"]
        assert ("operator-initiated only: start only on the operator's explicit instruction naming the version"
                in desc)
        assert len(desc) <= 400

    def test_the_twelve_step_headings_are_present_in_order(self):
        _, body = self._split()
        heads = re.findall(r"(?m)^### (Step \d+ \u2014 .*)$", body)
        assert heads == [
            "Step 1 \u2014 Prep", "Step 2 \u2014 Acceptance gate", "Step 3 \u2014 Release PR R",
            "Step 4 \u2014 Re-pin PR R2", "Step 5 \u2014 Tag", "Step 6 \u2014 Verify the tag",
            "Step 7 \u2014 Push the tag", "Step 8 \u2014 Verify the published tag",
            "Step 9 \u2014 GitHub Release", "Step 10 \u2014 Docs check", "Step 11 \u2014 Workspace checks",
            "Step 12 \u2014 Completeness verdict"]

    def test_invocation_sentence_and_the_practice_citation(self):
        _, body = self._split()
        assert ("Start this skill only after the operator has told you, in this conversation, to release a "
                "named version.") in body                      # byte-exact: no line break inside the sentence
        assert "Delivery sign-off \u2014 operator-held, the terminal step" in body
        assert "a practice, not a control" in body

    def test_do_not_report_done_sentence(self):
        _, body = self._split()
        assert "Do not report the release as done until `--verify-complete` exits 0." in body

    def test_allow_skipped_sentence(self):
        _, body = self._split()
        assert "Pass `--allow-skipped` only when the operator tells you to, naming each item." in body

    def test_the_skill_names_no_bare_trigger_phrases_and_does_not_claim_it_never_pushes(self):
        text = read("skills/cut-release/SKILL.md")
        assert "Start only on the operator's explicit instruction that names the version." in text
        for phrase in ('"cut a release"', '"release v0.6.1"', '"ship the release"', '"release the Increment"'):
            assert phrase not in text, phrase
        assert "never runs `git tag` / `git push`" not in text
        assert "The agent runs the tag (Step 5) and the tag push (Step 7)" in " ".join(text.split())


# ------------------------------------------------------------------------------------------------ #
def _phase_test(tmp, stage, expect=None, **build_kw):
    fx = Fx(tmp).build(stage, **build_kw)
    r = fx.next()
    assert r.returncode == 0, r.stdout + r.stderr
    out = r.stdout.splitlines()
    assert [ln for ln in out if ln.startswith("phase: ")] == [f"phase: {expect or stage}"], r.stdout
    assert out[0] == f"phase: {expect or stage}"
    assert out[1].startswith("step: ") and out[2].startswith("executor: ") and out[3].startswith("command: ")
    assert len(out) == 4
    return fx, out


class TestNextPhase:
    """AC-RCM-2"""

    def test_prep(self, fxdir):
        _, out = _phase_test(fxdir, "PREP")
        assert out[2] == "executor: agent"
        assert "plugin.json at HEAD says '1.27.0'" in out[1]

    def test_await_release_pr(self, fxdir):
        _, out = _phase_test(fxdir, "AWAIT-RELEASE-PR")
        assert "Steps 2-3" in out[1] and out[2] == "executor: agent opens, operator merges"

    def test_await_repin_pr(self, fxdir):
        _, out = _phase_test(fxdir, "AWAIT-REPIN-PR")
        assert "Step 4" in out[1] and out[2] == "executor: agent opens, operator merges"

    def test_await_tag(self, fxdir):
        _, out = _phase_test(fxdir, "AWAIT-TAG")
        assert "Steps 5-6" in out[1] and out[2] == "executor: agent"

    def test_post_tag_docs_fail(self, fxdir):
        _, out = _phase_test(fxdir, "POST-TAG-DOCS-FAIL", entries="- **A.**\n  Docs: docs/untouched.md\n")
        assert "patch release" in out[1] and out[2] == "executor: operator decides the patch release"

    def test_await_push(self, fxdir):
        _, out = _phase_test(fxdir, "AWAIT-PUSH")
        assert "Steps 7-8" in out[1] and "git" in out[3] and "push origin v1.28.0" in out[3]

    def test_await_publish(self, fxdir):
        _, out = _phase_test(fxdir, "AWAIT-PUBLISH")
        assert out[2] == "executor: operator"

    def test_await_github_release(self, fxdir):
        _, out = _phase_test(fxdir, "AWAIT-GITHUB-RELEASE")
        assert "Step 9" in out[1] and "foundry_release_notes.py github-release" in out[3]

    def test_await_companion_docs(self, fxdir):
        _, out = _phase_test(fxdir, "AWAIT-COMPANION-DOCS", companion="nocite")
        assert "Steps 10-11" in out[1] and "handbook" in out[1]

    def test_complete(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        add_retro(fx)
        r = fx.next()
        out = r.stdout.splitlines()
        assert out[0] == "phase: COMPLETE" and "Step 12" in out[1] and "--verify-complete" in out[3]

    def test_incoherent_local_tag_is_refused_and_exit_2(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-PUSH")
        first_parent = fx.t("rev-parse", f"{fx.tag}^{{commit}}~1")
        fx.t("tag", "-d", fx.tag)
        fx.t("tag", fx.tag, first_parent)           # a tag on R: its pin is the zero sha
        r = fx.next()
        assert r.returncode == 2
        assert r.stdout.strip().startswith(f"REFUSED: tag {fx.tag} is not coherent: ")
        assert "delete the local tag and re-cut it, never move it" in r.stdout
        assert "phase:" not in r.stdout

    def test_prep_checks_are_not_evaluated_once_a_local_tag_exists(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-PUSH")
        # HEAD now fails every PREP check (no section), but the local tag exists, so PREP is not reached
        fx.commit_files({"CHANGELOG.md": "# Changelog\n"}, "break", "2026-03-01T00:00:00+0000")
        assert fx.phase() == "AWAIT-PUSH"

    def test_missing_project_dir_is_a_usage_error(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        r = fx.run("--next", project=False)
        assert r.returncode == 2
        assert "--project-dir is required" in r.stderr
        r2 = fx.run("--verify-complete", project=False)
        assert r2.returncode == 2

    def test_a_backport_does_not_report_the_release_pr_phases(self, fxdir):
        fx = Fx(fxdir, version="1.26.1", prev="1.26.0")
        fx.init_tree()
        a = fx.commit_files(fx.files_c0(version="1.26.0"), "a", "2025-06-01T00:00:00+0000")
        fx.t("tag", "-a", "v1.26.0", "-m", "x", a, date="2025-06-01T00:00:00+0000")
        fx.commit_files({**fx.files_c0(version="1.27.0")}, "c0", "2026-01-01T00:00:00+0000")
        fx.t("tag", "-a", "v1.27.0", "-m", "x", date="2026-01-01T00:00:00+0000")
        fx.t("push", "-q", "origin", "main", "v1.26.0", "v1.27.0")
        fx.init_project(False)
        fx.t("checkout", "-q", "-b", "release/1.26", "v1.26.0")
        from release_fixture import manifests
        entries = "- **Backport fix.** Fixes `fixed-thing.py`.\n  Docs: none \u2014 backport\n"
        r = fx.commit_files({"CHANGELOG.md": fx.changelog(entries, "1.26.1", "1.26.0"),
                             "docs/guide.md": "guide names fixed-thing.py\n",
                             **manifests("1.26.1", "1.26.1", "v1.26.1", "0" * 40)}, "R", "2026-03-01T00:00:00+0000")
        fx.commit_files(manifests("1.26.1", "1.26.1", "v1.26.1", r), "R2", "2026-03-02T00:00:00+0000")
        fx.t("tag", "-a", "v1.26.1", "-m", "x", date="2026-03-02T00:00:00+0000")
        fx.t("push", "-q", "origin", "release/1.26", "v1.26.1")
        res = fx.run("--next", "--branch", "release/1.26")
        assert res.returncode == 0, res.stdout + res.stderr
        phase = res.stdout.splitlines()[0]
        assert phase not in ("phase: AWAIT-RELEASE-PR", "phase: AWAIT-REPIN-PR")
        assert phase == "phase: AWAIT-PUBLISH"


# ------------------------------------------------------------------------------------------------ #
def _snapshot(fx):
    refs = {d: git(d, "for-each-ref", "--format=%(refname) %(objectname)") for d in (fx.tree, fx.origin, fx.project)}
    status = {d: git(d, "status", "--porcelain") for d in (fx.tree, fx.project)}
    return refs, status


class TestObservationOnly:
    """AC-RCM-3"""

    def test_no_progress_file_is_read_or_written(self, fxdir, tmp_path):
        fx = Fx(fxdir).build("AWAIT-PUSH")
        cwd = tmp_path / "cwd"
        cwd.mkdir()
        before = {d: sorted(os.listdir(d)) for d in (fx.tree, fx.project)}
        for flag in ("--next", "--verify-complete"):
            fx.run(flag, cwd=str(cwd))
        assert list(cwd.iterdir()) == []
        assert {d: sorted(os.listdir(d)) for d in (fx.tree, fx.project)} == before
        assert not any(n.startswith(".foundry") for n in os.listdir(fx.tree))
        src = open(CUT, encoding="utf-8").read()
        new_block = src[src.index("feat-foundry-release-completeness: --next"):src.index("def _selftest")]
        assert not re.search(r"""open\([^)]*["'][wa]""", new_block)

    def test_same_output_twice(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        a, b = fx.verify(), fx.verify()
        assert a.stdout == b.stdout and a.returncode == b.returncode
        n1, n2 = fx.next(), fx.next()
        assert n1.stdout == n2.stdout

    def test_tree_and_refs_are_unchanged(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-PUBLISH")
        before = _snapshot(fx)
        fx.next()
        fx.verify()
        assert _snapshot(fx) == before

    def test_fake_gh_npm_git_logs_hold_only_reads(self, fxdir):
        for stage in ("AWAIT-RELEASE-PR", "AWAIT-PUBLISH", "COMPLETE"):
            d = fxdir / stage
            fx = Fx(d).build(stage)
            fx.next()
            fx.verify()
            for argv in fx.gh_calls():
                head = argv[:2]
                assert argv[0] == "api" or head in (["release", "view"], ["pr", "list"], ["run", "list"]), argv
                for bad in ("-X", "--method", "-f", "-F", "--field", "--raw-field", "--input", "create", "edit", "delete"):
                    assert bad not in argv, argv
            for line in fx.log("npm.log"):
                assert json.loads(line)[0] == "view"
            writes = {"fetch", "pull", "push", "commit", "merge", "reset", "checkout", "add", "rm", "update-ref",
                      "clone", "init", "config-write", "stash", "rebase", "cherry-pick", "gc"}
            for line in fx.log("git.log"):
                toks = line.split()
                at = toks.index("-C") + 2          # the subcommand follows `-C <dir>`
                sub = toks[at]
                assert sub not in writes, line
                if sub == "tag":
                    assert toks[at + 1] == "--list", line

    def test_missing_gh_refuses_with_exit_2(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-RELEASE-PR")
        r = fx.run("--next", with_gh=False)
        assert r.returncode == 2
        assert r.stdout.startswith("REFUSED: could not observe ")
        assert "phase:" not in r.stdout

    def test_failing_npm_view_refuses_with_exit_2(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-PUBLISH")
        fx.flag("npm.fail")
        r = fx.next()
        assert r.returncode == 2
        assert r.stdout.startswith("REFUSED: could not observe npm view")
        assert "phase:" not in r.stdout

    def test_failing_ls_remote_refuses_with_exit_2(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-TAG")
        fx.t("remote", "set-url", "origin", os.path.join(fx.root, "does-not-exist.git"))
        r = fx.next()
        assert r.returncode == 2
        assert r.stdout.startswith("REFUSED: could not observe git ls-remote origin")

    def test_verify_complete_reports_the_item_as_fail_with_the_same_reason(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        fx.flag("npm.fail")
        fx.flag("gh.fail")
        r = fx.verify()
        assert r.returncode == 1
        lines = fx.lines(r)
        assert lines["npm"].startswith("FAIL npm: could not observe: npm view")
        assert lines["github-release"].startswith("FAIL github-release: could not observe: gh release view")
        assert "RELEASE-INCOMPLETE" in r.stdout


# ------------------------------------------------------------------------------------------------ #
def _release_repo(tmp, changelog, tag="v1.0.0"):
    return mini_repo(tmp, {"CHANGELOG.md": changelog, ".claude-plugin/plugin.json": '{"version": "1.0.0"}'})


class TestOneNotesCodePath:
    """AC-RCM-4"""

    CL = "# Changelog\n\n## v1.0.0 \u2014 2026-01-01\n\n### Added\n\n- **One.**\n  Docs: none \u2014 x\n\n## v0.9.0\n\nold\n"

    def _run(self, tree, *args, env=None):
        e = dict(os.environ)
        e.update(env or {})
        return subprocess.run([sys.executable, NOTES, "notes", "--tree", str(tree), *args], capture_output=True,
                              text=True, env=e)

    def test_a_patched_section_function_changes_both_readers(self, tmp_path, monkeypatch):
        tree = _release_repo(tmp_path / "t", self.CL)
        before = (cut.changelog_section(tree, "1.0.0"), rn.release_notes(self.CL, "1.0.0"))
        monkeypatch.setattr(rn, "changelog_section_text", lambda text, version: "## v1.0.0\n\nPATCHED\n")
        after = (cut.changelog_section(tree, "1.0.0"), rn.release_notes(self.CL, "1.0.0"))
        assert before[0] != after[0] and "PATCHED" in after[0]
        assert before[1] != after[1] and after[1] == "PATCHED"
        assert cut.changelog_section_at(tree, "HEAD", "1.0.0").strip().endswith("PATCHED")

    def test_fixture_notes_equal_the_expected_text(self, tmp_path):
        tree = _release_repo(tmp_path / "t", self.CL)
        r = self._run(tree, "--version", "1.0.0")
        assert r.returncode == 0
        assert r.stdout == "### Added\n\n- **One.**\n  Docs: none \u2014 x\n"
        assert rn.release_notes(self.CL, "1.0.0") == "### Added\n\n- **One.**\n  Docs: none \u2014 x"

    def test_a_missing_section_exits_2(self, tmp_path):
        tree = _release_repo(tmp_path / "t", self.CL)
        r = self._run(tree, "--version", "9.9.9")
        assert r.returncode == 2 and "no CHANGELOG section for v9.9.9" in r.stderr

    def test_empty_notes_exit_2(self, tmp_path):
        tree = _release_repo(tmp_path / "t", "# Changelog\n\n## v1.0.0 \u2014 x\n\n\n## v0.9.0\n\nold\n")
        r = self._run(tree, "--version", "1.0.0")
        assert r.returncode == 2 and "no CHANGELOG section for v1.0.0" in r.stderr

    def test_notes_go_to_stdout_by_default(self, tmp_path):
        tree = _release_repo(tmp_path / "t", self.CL)
        r = self._run(tree, "--version", "1.0.0")
        assert "- **One.**" in r.stdout

    def test_out_under_the_temp_dir_writes_a_new_file(self, tmp_path):
        tree = _release_repo(tmp_path / "t", self.CL)
        tmp = tmp_path / "tmpdir"
        tmp.mkdir()
        out = tmp / "notes.md"
        r = self._run(tree, "--version", "1.0.0", "--out", str(out), env={"TMPDIR": str(tmp)})
        assert r.returncode == 0 and r.stdout == ""
        assert out.read_text().startswith("### Added")

    def test_out_outside_the_temp_dir_is_refused_with_no_write(self, tmp_path):
        tree = _release_repo(tmp_path / "t", self.CL)
        tmp = tmp_path / "tmpdir"
        tmp.mkdir()
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        r = self._run(tree, "--version", "1.0.0", "--out", str(elsewhere / "n.md"), env={"TMPDIR": str(tmp)})
        assert r.returncode == 2
        assert list(elsewhere.iterdir()) == []

    def test_an_existing_out_file_is_refused(self, tmp_path):
        tree = _release_repo(tmp_path / "t", self.CL)
        tmp = tmp_path / "tmpdir"
        tmp.mkdir()
        out = tmp / "notes.md"
        out.write_text("keep me")
        r = self._run(tree, "--version", "1.0.0", "--out", str(out), env={"TMPDIR": str(tmp)})
        assert r.returncode == 2 and out.read_text() == "keep me"

    def test_both_permission_floor_files_hold_the_notes_row_and_no_github_release_row(self):
        a, b = read("docs/permission-floor.json"), read("cli/permission-floor.json")
        assert a == b
        rules = [e["rule"] for e in json.loads(a)["entries"]]
        notes_rows = [r for r in rules if "foundry_release_notes.py" in r]
        assert notes_rows == ["Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_release_notes.py notes:*)"]
        assert not any("github-release" in r for r in rules)


# ------------------------------------------------------------------------------------------------ #
def _gh_release_run(fx, version, *, tree=None):
    return subprocess.run([sys.executable, NOTES, "github-release", "--version", version, "--tree", tree or fx.tree,
                           "--repo", "o/n"], capture_output=True, text=True, env=fx.env(), cwd=fx.root)


class TestGithubReleaseCommand:
    """AC-RCM-6"""

    def test_a_tag_on_no_main_or_release_commit_is_refused_with_no_gh_call(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        fx.set_gh(releases={})
        fx.commit_files({".claude-plugin/plugin.json": json.dumps({"version": "1.29.0"})}, "x", "2026-04-01T00:00:00+0000")
        fx.t("tag", "-a", "v1.29.0", "-m", "x")
        r = _gh_release_run(fx, "1.29.0")
        assert r.returncode == 1 and "not on origin/main" in r.stdout
        assert fx.gh_calls() == []

    def test_a_version_mismatch_is_refused_with_no_gh_call(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        fx.t("tag", "-a", "v1.30.0", "-m", "x", fx.tag_commit())     # on a released commit, plugin.json says 1.28.0
        r = _gh_release_run(fx, "1.30.0")
        assert r.returncode == 1 and "plugin.json version at v1.30.0 is '1.28.0'" in r.stdout
        assert fx.gh_calls() == []

    def test_create_uses_the_exact_argv(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-GITHUB-RELEASE")
        r = _gh_release_run(fx, "1.28.0")
        assert r.returncode == 0, r.stdout + r.stderr
        calls = fx.gh_calls()
        assert calls[0][:2] == ["release", "view"]
        create = calls[1]
        assert create[:7] == ["release", "create", "v1.28.0", "--verify-tag", "--title", "agentic-foundry v1.28.0",
                              "--notes-file"]
        assert create[8:] == ["--latest=true", "--repo", "o/n"]
        assert "--draft" not in create and "--prerelease" not in create
        assert open(os.path.join(fx.state, "created-notes.md")).read().rstrip() == fx.release_notes()

    def test_an_equal_release_is_a_no_op(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        fx.publish_release(body=fx.release_notes().replace("\n", "\r\n") + "\n\n")
        r = _gh_release_run(fx, "1.28.0")
        assert r.returncode == 0
        assert [c[:2] for c in fx.gh_calls()] == [["release", "view"]]

    def test_a_differing_body_fails_with_an_error_and_no_write(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        fx.publish_release(body="something else")
        r = _gh_release_run(fx, "1.28.0")
        assert r.returncode == 1
        assert "::error::release v1.28.0 exists but does not match" in r.stdout
        assert "::stop-commands::" in r.stdout
        m = re.search(r"diff written to (\S+?\.diff)", r.stdout)
        assert m and os.path.exists(m.group(1))
        assert [c[:2] for c in fx.gh_calls()] == [["release", "view"]]

    def test_a_draft_release_fails(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        fx.publish_release(isDraft=True)
        r = _gh_release_run(fx, "1.28.0")
        assert r.returncode == 1 and "draft" in r.stdout
        assert [c[:2] for c in fx.gh_calls()] == [["release", "view"]]

    def test_a_backport_gets_latest_false(self, fxdir):
        fx = Fx(fxdir, version="1.26.1", prev="1.26.0")
        fx.init_tree()
        a = fx.commit_files(fx.files_c0(version="1.26.0"), "a", "2025-06-01T00:00:00+0000")
        fx.t("tag", "-a", "v1.26.0", "-m", "x", a)
        fx.commit_files(fx.files_c0(version="1.27.0"), "c0", "2026-01-01T00:00:00+0000")
        fx.t("tag", "-a", "v1.27.0", "-m", "x")
        fx.t("push", "-q", "origin", "main", "v1.26.0", "v1.27.0")
        fx.t("checkout", "-q", "-b", "release/1.26", "v1.26.0")
        from release_fixture import manifests
        fx.commit_files({"CHANGELOG.md": fx.changelog("- **Fix.**\n  Docs: none \u2014 x\n", "1.26.1", "1.26.0"),
                         **manifests("1.26.1", "1.26.1", "v1.26.1", "0" * 40)}, "R", "2026-03-01T00:00:00+0000")
        fx.t("tag", "-a", "v1.26.1", "-m", "x")
        fx.t("push", "-q", "origin", "release/1.26", "v1.26.1")
        r = _gh_release_run(fx, "1.26.1")
        assert r.returncode == 0, r.stdout + r.stderr
        create = [c for c in fx.gh_calls() if c[:2] == ["release", "create"]][0]
        assert "--latest=false" in create and "--latest=true" not in create

    def test_a_workflow_command_in_the_body_stays_inside_the_stop_tokens(self, fxdir):
        entries = "- **Evil.**\n  ::set-output name=x::y\n  Docs: docs/guide.md\n"
        fx = Fx(fxdir).build("COMPLETE", entries=entries)
        fx.publish_release(body="not the same")
        r = _gh_release_run(fx, "1.28.0")
        assert r.returncode == 1
        lines = r.stdout.splitlines()
        start = next(i for i, ln in enumerate(lines) if ln.startswith("::stop-commands::"))
        token = lines[start][len("::stop-commands::"):]
        end = lines.index(f"::{token}::")
        inside = lines[start + 1:end]
        assert any("::set-output name=x::y" in ln for ln in inside)
        outside = lines[:start] + lines[end + 1:]
        assert not any("set-output" in ln for ln in outside)
        assert len(token) >= 16


# ------------------------------------------------------------------------------------------------ #
class TestChecklistFormat:
    """AC-RCM-7"""

    def test_line_form_and_item_order(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        r = fx.verify()
        rows = [ln for ln in r.stdout.splitlines() if re.match(r"^(PASS|FAIL|SKIPPED) ", ln)]
        assert [re.match(r"^\w+ ([a-z-]+): ", ln).group(1) for ln in rows] == ITEM_ORDER
        assert all(re.match(r"^(PASS|FAIL|SKIPPED) [a-z-]+: \S", ln) for ln in rows)

    def test_a_fail_gives_release_incomplete_and_exit_1(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion=True)
        add_retro(fx)
        fx.set_gh(releases={})
        r = fx.verify()
        assert r.returncode == 1
        assert r.stdout.splitlines()[-1] == "RELEASE-INCOMPLETE v1.28.0 (1 FAIL; not allowed SKIPPED: none)"

    def test_a_configurable_skip_not_allowed_gives_release_incomplete(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        add_retro(fx)
        r = fx.verify()
        assert r.returncode == 1
        assert r.stdout.splitlines()[-1] == ("RELEASE-INCOMPLETE v1.28.0 (0 FAIL; not allowed SKIPPED: "
                                             "docs-repos, workspace-mentions)")

    def test_allowed_skips_give_release_complete_listing_them(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        add_retro(fx)
        r = fx.verify("--allow-skipped", "docs-repos,workspace-mentions")
        assert r.returncode == 0, r.stdout
        assert r.stdout.splitlines()[-1] == "RELEASE-COMPLETE v1.28.0 (allowed SKIPPED: docs-repos, workspace-mentions)"

    def test_plain_release_complete_with_nothing_skipped(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion=True)
        add_retro(fx)
        r = fx.verify()
        assert r.returncode == 0, r.stdout
        assert r.stdout.splitlines()[-1] == "RELEASE-COMPLETE v1.28.0"

    def test_allow_skipped_accepts_only_configurable_ids(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        r = fx.verify("--allow-skipped", "tag")
        assert r.returncode == 2 and "--allow-skipped accepts only" in r.stderr
        assert fx.verify("--allow-skipped", "quality-capture").returncode == 2
        assert fx.verify("--allow-skipped", "retro").returncode == 1     # accepted now: a missing file, not an error

    def test_quality_capture_is_always_skipped_and_retro_is_observed(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion=True)
        add_retro(fx)
        lines = fx.lines(fx.verify())
        assert lines["quality-capture"] == "SKIPPED quality-capture: optional step; not checked"
        assert lines["retro"] == "PASS retro: .foundry/retro/1.28.0/analysis.json"


class TestRetroItem:
    """AC-RRI-1, AC-RRI-2, AC-RRI-3, AC-RRI-6"""

    def test_missing_file_fails_naming_the_path_and_the_release_is_incomplete(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion=True)
        r = fx.verify()
        assert r.returncode == 1
        assert fx.lines(r)["retro"].startswith("FAIL retro: .foundry/retro/1.28.0/analysis.json is missing")
        assert r.stdout.splitlines()[-1] == "RELEASE-INCOMPLETE v1.28.0 (1 FAIL; not allowed SKIPPED: none)"

    def test_allow_skipped_retro_turns_a_missing_file_into_skipped_and_names_it(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion=True)
        r = fx.verify("--allow-skipped", "retro")
        assert r.returncode == 0, r.stdout
        assert fx.lines(r)["retro"].startswith("SKIPPED retro: ")
        assert r.stdout.splitlines()[-1] == "RELEASE-COMPLETE v1.28.0 (allowed SKIPPED: retro)"

    @pytest.mark.parametrize("doc", ["{not json", "[]", json.dumps({"version": "9.9.9", "findings": [],
                                                                    "recommendations": []}),
                                     json.dumps({"version": "1.28.0", "findings": {}, "recommendations": []})])
    def test_malformed_file_fails_even_with_allow_skipped(self, fxdir, doc):
        fx = Fx(fxdir).build("COMPLETE", companion=True)
        add_retro(fx, doc=doc)
        for extra in ((), ("--allow-skipped", "retro")):
            r = fx.verify(*extra)
            assert r.returncode == 1
            assert fx.lines(r)["retro"].startswith("FAIL retro: .foundry/retro/1.28.0/analysis.json is malformed")

    def test_a_symlinked_analysis_file_fails(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion=True)
        real = add_retro(fx, version_dir="elsewhere")
        link = os.path.join(fx.project, ".foundry", "retro", "1.28.0", "analysis.json")
        os.makedirs(os.path.dirname(link))
        os.symlink(real, link)
        assert fx.lines(fx.verify())["retro"].startswith("FAIL retro: ")

    def test_a_symlinked_directory_in_the_path_fails(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion=True)
        add_retro(fx, version_dir="elsewhere", doc={"version": "1.28.0", "findings": [], "recommendations": []})
        os.symlink(os.path.join(fx.project, ".foundry", "retro", "elsewhere"),
                   os.path.join(fx.project, ".foundry", "retro", "1.28.0"))
        assert fx.lines(fx.verify())["retro"].startswith("FAIL retro: ")

    def test_a_later_ledger_event_does_not_break_a_present_analysis(self, fxdir):
        import foundry_outcome_writers as ow
        fx = Fx(fxdir).build("COMPLETE", companion=True)
        add_retro(fx)
        ow.record("release.verify", {"version": "1.28.0", "check": "tag-pin", "ok": True},
                  {"release": "later"}, source="test", project_dir=fx.project)
        events, _ = ow.lib().read_events(fx.project, ["release.verify"])
        assert len(events) == 1
        assert fx.lines(fx.verify())["retro"].startswith("PASS retro: ")

    def test_next_with_allow_skipped_retro_and_a_malformed_file_is_still_await_retro(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        add_retro(fx, doc="{broken")
        assert fx.run("--next", "--allow-skipped", "retro").stdout.splitlines()[0] == "phase: AWAIT-RETRO"

    def test_await_retro_names_the_project_dir_and_complete_carries_the_allow_list(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        out = fx.next().stdout.splitlines()
        assert out[3].startswith("command: CLAUDE_PROJECT_DIR=") and fx.project in out[3]
        assert "foundry-retro.py" in out[3] and out[3].endswith(" release 1.28.0")
        assert "Step 8" not in out[1] and "analysis 1.28.0 --file" in out[1]
        done = fx.run("--next", "--allow-skipped", "retro").stdout.splitlines()
        assert done[0] == "phase: COMPLETE" and done[3].endswith("--verify-complete --allow-skipped retro")

    def test_the_check_reads_the_project_dir_not_the_tree(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion=True)
        os.makedirs(os.path.join(fx.tree, ".foundry", "retro", "1.28.0"))
        with open(os.path.join(fx.tree, ".foundry", "retro", "1.28.0", "analysis.json"), "w") as fh:
            json.dump({"version": "1.28.0", "findings": [], "recommendations": []}, fh)
        assert fx.lines(fx.verify())["retro"].startswith("FAIL retro: ")
        add_retro(fx)
        assert fx.lines(fx.verify())["retro"].startswith("PASS retro: ")

    def test_analysis_present_is_a_pure_predicate_over_the_key(self, tmp_path):
        import foundry_retro as fr
        proj = str(tmp_path)
        for key in ("../x", "1.2.3/../4", "", None, "A.B", "1.2.3\n"):
            assert fr.analysis_present(proj, key) is False
        assert fr.analysis_status(proj, "1.2.3") == "missing"
        p = os.path.join(proj, ".foundry", "retro", "1.2.3", "analysis.json")
        os.makedirs(os.path.dirname(p))
        with open(p, "w") as fh:
            json.dump({"version": "1.2.3", "findings": [], "recommendations": []}, fh)
        assert fr.analysis_present(proj, "1.2.3") is True
        assert not os.path.exists(os.path.join(proj, ".foundry", "retro", ".lock"))

    def test_next_reports_await_retro_before_complete_and_allow_skipped_gives_complete(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        r = fx.next()
        assert r.returncode == 0, r.stdout + r.stderr
        out = r.stdout.splitlines()
        assert out[0] == "phase: AWAIT-RETRO" and out[2] == "executor: agent"
        assert out[3].startswith("command: CLAUDE_PROJECT_DIR=") and out[3].endswith("foundry-retro.py release 1.28.0")
        assert fx.run("--next", "--allow-skipped", "retro").stdout.splitlines()[0] == "phase: COMPLETE"
        add_retro(fx)
        assert fx.next().stdout.splitlines()[0] == "phase: COMPLETE"

    def test_next_accepts_only_retro_in_allow_skipped(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        r = fx.run("--next", "--allow-skipped", "docs-repos")
        assert r.returncode == 2 and "accepts only: retro" in r.stderr

    def test_no_tag_gives_tag_fail_and_tag_bound_items_skipped(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-TAG")
        r = fx.verify()
        lines = fx.lines(r)
        assert lines["tag"].startswith("FAIL tag:")
        for item in ("npm", "github-release", "docs-impact", "readme-surface", "retired-names"):
            assert lines[item] == f"SKIPPED {item}: no tag yet"
        assert r.returncode == 1

    def test_non_printable_characters_from_config_are_filtered(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        fx.set_project_config({"workspace_mentions": [{"path": "bad\x07\x1b[31mpath", "pattern": "x"}]})
        r = fx.verify()
        assert "\x07" not in r.stdout and "\x1b" not in r.stdout
        assert "FAIL workspace-mentions:" in r.stdout


# ------------------------------------------------------------------------------------------------ #
class TestReleaseItems:
    """AC-RCM-8"""

    def test_tag_npm_and_github_release_pass_on_a_complete_fixture(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        lines = fx.lines(fx.verify())
        assert lines["tag"].startswith("PASS tag:") and lines["npm"].startswith("PASS npm:")
        assert lines["github-release"].startswith("PASS github-release:")

    def test_tag_absent_on_origin_fails(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-PUSH")
        assert "FAIL tag: tag v1.28.0 is not on origin" in fx.verify().stdout

    def test_a_remote_tag_on_another_commit_fails(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        c0 = fx.t("rev-parse", "v1.27.0^{commit}")
        git(fx.origin, "update-ref", "refs/tags/v1.28.0", c0)
        out = fx.verify().stdout
        assert "FAIL tag: tag v1.28.0 names" in out and "on origin but" in out

    def test_a_missing_npm_version_fails(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        fx.set_npm({"create-x@0.28.0": "0.28.0"})
        assert "FAIL npm: not on the npm registry: update-x@0.9.0" in fx.verify().stdout

    def test_no_release_fails(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        fx.set_gh(releases={})
        assert "FAIL github-release: no GitHub Release for v1.28.0" in fx.verify().stdout

    def test_an_unequal_body_fails(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        fx.publish_release(body="different")
        assert "FAIL github-release: the release body differs" in fx.verify().stdout

    def test_a_wrong_latest_release_fails(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        fx.set_gh(latest="v1.27.0")
        out = fx.verify().stdout
        assert "FAIL github-release: v1.28.0 is the highest tag but the Latest release is 'v1.27.0'" in out


# ------------------------------------------------------------------------------------------------ #
def _docs(fx, ref=None, project=None):
    return cut.check_docs_impact(fx.tree, ref or "HEAD", fx.version, project or fx.project)


class TestDocsImpact:
    """AC-RCM-9"""

    def test_pass_on_cited_and_changed_docs(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-TAG")
        ok, detail = _docs(fx)
        assert ok, detail

    def test_fail_for_an_entry_with_no_docs_line(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-TAG", entries="- **No docs here.**\n")
        ok, detail = _docs(fx)
        assert not ok and "entry without a docs line: - **No docs here.**" in detail

    def test_fail_for_an_unchanged_cited_doc(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-TAG", entries="- **A.**\n  Docs: docs/untouched.md\n")
        ok, detail = _docs(fx)
        assert not ok and "docs/untouched.md did not change since v1.27.0" in detail

    def test_fail_for_an_unconfigured_name_cite_and_none_line(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-TAG", entries="- **A.**\n  Docs: docs/guide.md, handbook:docs/x.md\n")
        ok, detail = _docs(fx)
        assert not ok and "handbook" in detail and "does not configure" in detail
        fx2 = Fx(fxdir / "two").build("AWAIT-TAG", entries="- **A.**\n  Docs: handbook: none \u2014 nothing\n")
        ok2, detail2 = _docs(fx2)
        assert not ok2 and "does not configure handbook" in detail2

    def test_each_none_reason_is_printed(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-TAG", entries="- **A.**\n  Docs: none \u2014 tests only\n- **B.**\n  Docs: docs/guide.md\n")
        ok, detail = _docs(fx)
        assert ok and "none \u2014 tests only" in detail

    def test_a_cited_directory_passes_when_a_child_changed(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-TAG", entries="- **A.**\n  Docs: docs/\n")
        ok, detail = _docs(fx)
        assert ok, detail

    def test_on_a_first_release_every_existing_path_passes(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-TAG", entries="- **A.**\n  Docs: docs/untouched.md\n", first=True)
        ok, detail = _docs(fx)
        assert ok, detail
        ok2, d2 = cut.check_readme_surface(fx.tree, "HEAD", fx.version)
        assert not ok2 and "added:" in d2           # an empty previous set: the whole surface is new

    def test_readme_surface_fails_without_a_readme_cite(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-TAG", extra_r={"skills/beta/SKILL.md": "---\nname: beta\n---\n"})
        ok, detail = cut.check_readme_surface(fx.tree, "HEAD", fx.version)
        assert not ok and "added: beta" in detail and "no docs line cites README.md" in detail

    def test_readme_surface_passes_naming_added_and_removed_names(self, fxdir):
        entries = "- **A.**\n  Docs: README.md, docs/guide.md\n"
        fx = Fx(fxdir).build("AWAIT-TAG", entries=entries, readme_r="readme 2\n",
                             extra_r={"skills/beta/SKILL.md": "---\nname: beta\n---\n"})
        fx2_tree = fx.tree
        git(fx2_tree, "rm", "-q", "skills/alpha/SKILL.md")
        git(fx2_tree, "commit", "-qm", "rm alpha", date="2026-02-03T00:00:00+0000")
        ok, detail = cut.check_readme_surface(fx.tree, "HEAD", fx.version)
        assert ok and "added: beta" in detail and "removed: alpha" in detail

    def test_the_preflight_refuses_while_docs_impact_is_fail(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-TAG", entries="- **No docs.**\n")
        rows = cut.preflight(fx.tree, fx.version, suite_runner=lambda t: (0, "1 passed", ""), project_dir=fx.project)
        bad = [r for r in rows if not r[1] and r[0].startswith("docs-impact")]
        assert bad and not all(r[1] for r in rows)
        assert not any(r[0] == cut.SUITE_CHECK_LABEL for r in rows)       # refused before the suite ran

    def test_a_fail_at_the_tag_stays_fail_after_a_later_docs_commit(self, fxdir):
        fx = Fx(fxdir).build("POST-TAG-DOCS-FAIL", entries="- **A.**\n  Docs: docs/untouched.md\n")
        tag = fx.tag_commit()
        assert not _docs(fx, tag)[0]
        fx.commit_files({"docs/untouched.md": "changed later\n"}, "late docs", "2026-04-01T00:00:00+0000")
        assert not _docs(fx, tag)[0]
        assert _docs(fx, "HEAD")[0] is True


# ------------------------------------------------------------------------------------------------ #
class TestRetiredNames:
    """AC-RCM-10"""

    FILES = {
        "cli/retired-artifacts.json": json.dumps({"retired_verbs": {"names": [
            {"name": "old-verb", "use": "/foundry:new-verb", "removed_in": "1.0.0"}]},
            "retired_agents": {"names": [{"name": "old-agent", "use": "x", "removed_in": "1.0.0"}]}}),
        "docs/how-to/upgrade-from-the-old-way.md": "Run /foundry:old-verb to migrate.\n",
        "docs/clean.md": "Nothing retired here. /foundry:new-verb is fine.\n",
        "README.md": "Do not run /foundry:old-verb any more.\n",
    }

    def test_a_fixture_tree_gives_exactly_one_match_in_the_readme(self, tmp_path):
        tree = mini_repo(tmp_path / "t", self.FILES)
        ok, detail = cut.check_retired_names(tree, "HEAD")
        assert not ok
        assert detail == "README.md names /foundry:old-verb"

    def test_the_patterns_come_from_the_doctors_functions(self, tmp_path, monkeypatch):
        tree = mini_repo(tmp_path / "t", self.FILES)
        mod = cut._load_doctor()
        monkeypatch.setattr(mod, "_retired_verb_pattern", lambda ns, name: re.compile(r"(?!x)x"))
        ok, detail = cut.check_retired_names(tree, "HEAD")
        assert ok, detail
        assert "_retired_verb_pattern" in open(CUT, encoding="utf-8").read()

    def test_the_preflight_refuses_while_retired_names_is_fail_at_head(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-TAG", readme_r="Run /foundry:old-verb.\n",
                             entries="- **A.**\n  Docs: README.md, docs/guide.md\n")
        rows = cut.preflight(fx.tree, fx.version, suite_runner=lambda t: (0, "1 passed", ""), project_dir=fx.project)
        bad = [r for r in rows if r[0].startswith("retired-names") and not r[1]]
        assert bad and "README.md names /foundry:old-verb" in bad[0][2]


# ------------------------------------------------------------------------------------------------ #
def _safe_git_ok(lines):
    return all(ln.startswith("-c core.fsmonitor=false --literal-pathspecs -C ") for ln in lines)


class TestDocsRepos:
    """AC-RCM-11"""

    def _fx(self, fxdir, **kw):
        return Fx(fxdir).build("COMPLETE", companion=kw.pop("companion", True), **kw)

    def test_pass_with_a_changed_companion_doc(self, fxdir):
        fx = self._fx(fxdir)
        st, detail = cut.check_docs_repos(fx.tree, fx.tag_commit(), fx.version, fx.project)
        assert st == cut.PASS, detail

    def test_skipped_when_not_configured(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        assert cut.check_docs_repos(fx.tree, fx.tag_commit(), fx.version, fx.project) == (cut.SKIPPED, "not configured")

    def test_fail_for_a_configured_repo_with_no_cite(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion="nocite")
        st, detail = cut.check_docs_repos(fx.tree, fx.tag_commit(), fx.version, fx.project)
        assert st == cut.FAIL and "handbook: no docs line cites handbook:<path>" in detail

    def test_a_none_answer_passes_without_a_cite(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion="nocite",
                             entries="- **A.**\n  Docs: docs/guide.md\n- **B.**\n  Docs: handbook: none \u2014 no page\n")
        st, detail = cut.check_docs_repos(fx.tree, fx.tag_commit(), fx.version, fx.project)
        assert st == cut.PASS, detail

    def test_fail_for_a_cited_doc_with_no_commit_since_the_previous_tag_date(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion=False)
        fx.add_companion(doc_date="2025-12-01T00:00:00+0000")
        fx.set_project_config({"docs_repos": [{"name": "handbook", "root": "handbook"}]})
        # the cite lives in the CHANGELOG at the tag; build a section that cites the companion doc
        fx.commit_files({"CHANGELOG.md": fx.changelog("- **A.**\n  Docs: docs/guide.md, handbook:docs/releasing.md\n")},
                        "cl", "2026-04-01T00:00:00+0000")
        st, detail = cut.check_docs_repos(fx.tree, "HEAD", fx.version, fx.project)
        assert st == cut.FAIL and "has no commit since v1.27.0" in detail

    def test_fail_for_a_root_that_escapes_through_a_symbolic_link(self, fxdir, tmp_path):
        fx = Fx(fxdir).build("COMPLETE", companion=True)
        outside = mini_repo(tmp_path / "outside", {"docs/releasing.md": "z\n"})
        os.symlink(outside, os.path.join(fx.project, "link"))
        fx.set_project_config({"docs_repos": [{"name": "handbook", "root": "link"}]})
        st, detail = cut.check_docs_repos(fx.tree, fx.tag_commit(), fx.version, fx.project)
        assert st == cut.FAIL and "not a confined path" in detail

    def test_every_git_call_uses_safe_git(self, fxdir, monkeypatch):
        fx = self._fx(fxdir)
        monkeypatch.setenv("FX_STATE", fx.state)
        monkeypatch.setenv("PATH", fx.bin + os.pathsep + os.environ["PATH"])
        cut.check_docs_repos(fx.tree, fx.tag_commit(), fx.version, fx.project)
        cut.check_workspace_mentions(fx.tree, fx.version, fx.project)
        lines = fx.log("git.log")
        assert lines and _safe_git_ok(lines), lines


# ------------------------------------------------------------------------------------------------ #
class TestWorkspaceMentions:
    """AC-RCM-12"""

    def _fx(self, fxdir):
        return Fx(fxdir).build("COMPLETE", companion=True)

    def _mentions(self, fx, entries):
        fx.set_project_config({"workspace_mentions": entries})
        return cut.check_workspace_mentions(fx.tree, fx.version, fx.project)

    def test_pass_when_absent_at_the_baseline_and_present_at_head(self, fxdir):
        fx = self._fx(fxdir)
        st, detail = cut.check_workspace_mentions(fx.tree, fx.version, fx.project)
        assert st == cut.PASS, detail

    def test_skipped_when_not_configured(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        assert cut.check_workspace_mentions(fx.tree, fx.version, fx.project) == (cut.SKIPPED, "not configured")

    def test_fail_for_a_missing_mention(self, fxdir):
        fx = self._fx(fxdir)
        st, detail = self._mentions(fx, [{"path": "ROADMAP.md", "pattern": "v{version} is out"}])
        assert st == cut.FAIL and "does not mention v1.28.0 is out at HEAD" in detail

    def test_fail_for_a_mention_only_in_the_working_tree(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion=False)
        fx.set_project_config({"workspace_mentions": [{"path": "ROADMAP.md", "pattern": "v{version} shipped"}]})
        write(fx.project, "ROADMAP.md", "roadmap\nv1.28.0 shipped\n")        # not committed
        st, detail = cut.check_workspace_mentions(fx.tree, fx.version, fx.project)
        assert st == cut.FAIL and "at HEAD" in detail

    def test_fail_for_a_mention_already_present_at_the_baseline(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion=False)
        # the base commit (2025-12-30, before the previous tag date) already says the version
        write(fx.project, "OLD.md", "v1.28.0 shipped\n")
        git(fx.project, "add", "-A")
        git(fx.project, "commit", "-qm", "early", date="2025-12-31T00:00:00+0000")
        fx.set_project_config({"workspace_mentions": [{"path": "OLD.md", "pattern": "v{version} shipped"}]})
        st, detail = cut.check_workspace_mentions(fx.tree, fx.version, fx.project)
        assert st == cut.FAIL and "already mentioned" in detail

    def test_fail_for_an_absolute_path(self, fxdir):
        fx = self._fx(fxdir)
        st, detail = self._mentions(fx, [{"path": "/etc/hosts", "pattern": "localhost"}])
        assert st == cut.FAIL and "not a confined path" in detail

    def test_fail_for_a_dotdot_path(self, fxdir):
        fx = self._fx(fxdir)
        st, detail = self._mentions(fx, [{"path": "../tree/README.md", "pattern": "readme"}])
        assert st == cut.FAIL and "not a confined path" in detail

    def test_fail_for_a_path_committed_as_a_symbolic_link(self, fxdir):
        fx = self._fx(fxdir)
        os.symlink("ROADMAP.md", os.path.join(fx.project, "LINK.md"))
        git(fx.project, "add", "-A")
        git(fx.project, "commit", "-qm", "link", date="2026-03-02T00:00:00+0000")
        st, detail = self._mentions(fx, [{"path": "LINK.md", "pattern": "v{version} shipped"}])
        assert st == cut.FAIL and "symbolic link is refused" in detail

    def test_a_first_release_passes_with_the_mention_at_head(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion=True, first=True)
        st, detail = cut.check_workspace_mentions(fx.tree, fx.version, fx.project)
        assert st == cut.PASS, detail

    def test_the_schema_holds_both_keys_with_the_stated_limits(self):
        schema = json.loads(read("schema/foundry-project.schema.json"))
        rel = schema["properties"]["release"]
        assert rel["additionalProperties"] is False
        for key in ("docs_repos", "workspace_mentions"):
            lst = rel["properties"][key]
            assert lst["maxItems"] == 32 and lst["items"]["additionalProperties"] is False
        repo = rel["properties"]["docs_repos"]["items"]["properties"]
        assert repo["name"]["pattern"] == "^[a-z0-9][a-z0-9-]{0,63}$"
        assert repo["root"]["maxLength"] == 1024 and repo["root"]["pattern"].startswith("^(?!-)")
        men = rel["properties"]["workspace_mentions"]["items"]["properties"]
        assert men["path"]["maxLength"] == 1024 and men["path"]["pattern"].startswith("^(?!-)")
        assert men["pattern"]["minLength"] == 1 and men["pattern"]["maxLength"] == 256
        import jsonschema
        jsonschema.validate({"schema_version": 1, "release": {"docs_repos": [{"name": "h", "root": "h"}]}}, schema)
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({"schema_version": 1, "release": {"docs_repos": [{"name": "H", "root": "h"}]}}, schema)
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({"schema_version": 1, "release": {"extra": 1}}, schema)


# ------------------------------------------------------------------------------------------------ #
STEPS = ["Step 1 \u2014 Prep", "Step 2 \u2014 Acceptance gate", "Step 3 \u2014 Release PR R", "Step 4 \u2014 Re-pin PR R2",
         "Step 5 \u2014 Tag", "Step 6 \u2014 Verify the tag", "Step 7 \u2014 Push the tag",
         "Step 8 \u2014 Verify the published tag", "Step 9 \u2014 GitHub Release", "Step 10 \u2014 Docs check",
         "Step 11 \u2014 Workspace checks", "Step 12 \u2014 Completeness verdict"]


class TestDogfood:
    """AC-RCM-13 -- read the working tree, so it passes in a shallow clone without tags."""

    def _section(self):
        text = read("CHANGELOG.md")
        return rn.changelog_section_text(text, "1.28.0")

    def test_every_v1_28_0_entry_has_a_docs_line_in_a_valid_form(self):
        entries = cut.parse_entries(self._section())
        assert entries
        for first, lines in entries:
            doc = cut.parse_docs_line(lines)
            assert doc[0] in ("none", "none-repo", "cites"), f"{first!r}: {doc}"

    def test_every_repo_cite_exists_in_the_working_tree(self):
        for first, lines in cut.parse_entries(self._section()):
            doc = cut.parse_docs_line(lines)
            if doc[0] != "cites":
                continue
            for cite in doc[1]:
                name, path = cut.split_cite(cite)
                if name is None:
                    assert os.path.exists(os.path.join(REPO_ROOT, path)), f"{first!r} cites a missing path {path}"

    def test_the_how_to_holds_the_twelve_step_headings_in_order(self):
        heads = re.findall(r"(?m)^### (Step \d+ \u2014 .*)$", read("docs/how-to/cut-a-release.md"))
        assert heads == STEPS

    def test_the_how_to_names_the_commands_the_docs_line_forms_and_both_config_keys(self):
        text = read("docs/how-to/cut-a-release.md")
        for needle in ("--next", "--verify-complete", "Docs: <path>[, <path>]\u2026", "Docs: none \u2014 <reason>",
                       "Docs: <name>: none \u2014 <reason>", "release.docs_repos", "release.workspace_mentions"):
            assert needle in text, needle


# ------------------------------------------------------------------------------------------------ #
class TestReleaseTagRule:
    """AC-RCM-14"""

    def test_the_template_has_the_required_shape(self):
        doc = json.loads(read("rulesets/release-tags.json"))
        assert doc["target"] == "tag" and doc["enforcement"] == "active"
        assert doc["conditions"]["ref_name"]["include"] == ["refs/tags/v*"]
        assert sorted(r["type"] for r in doc["rules"]) == ["creation", "deletion", "update"]
        assert doc["bypass_actors"] == []

    def test_merge_floor_doc_names_the_file_and_the_bypass_actor_step(self):
        text = " ".join(read("docs/merge-floor.md").split())
        assert "rulesets/release-tags.json" in text
        assert "add the bypass actors who may create release tags" in text

    def _row(self, monkeypatch, get):
        monkeypatch.setattr(doctor, "_floor_local_inputs", lambda project_dir: ("o/n", "main", []))
        monkeypatch.setattr(doctor, "_floor_get", get)
        return doctor.check_release_tag_rule(project_dir=".")

    def test_ok_with_a_matching_ruleset(self, monkeypatch):
        def get(path):
            if "rulesets?" in path:
                return [{"id": 7, "target": "tag", "enforcement": "active"}]
            return {"name": "tags", "conditions": {"ref_name": {"include": ["~ALL"]}},
                    "rules": [{"type": "creation"}, {"type": "update"}, {"type": "deletion"}]}
        ok, detail = self._row(monkeypatch, get)
        assert ok is True, detail

    def test_advisory_naming_the_template_when_none_matches(self, monkeypatch):
        ok, detail = self._row(monkeypatch, lambda path: [{"id": 1, "target": "branch", "enforcement": "active"}])
        assert ok is doctor.ADVISORY and "rulesets/release-tags.json" in detail
        ok2, d2 = self._row(monkeypatch, lambda path: [{"id": 7, "target": "tag", "enforcement": "active"}]
                            if "rulesets?" in path else {"conditions": {"ref_name": {"include": ["refs/tags/v*"]}},
                                                         "rules": [{"type": "creation"}]})
        assert ok2 is doctor.ADVISORY and "rulesets/release-tags.json" in d2

    def _weak(self, monkeypatch, exclude=None, actors=None):
        def get(path):
            if "rulesets?" in path:
                return [{"id": 7, "target": "tag", "enforcement": "active"}]
            return {"name": "tags", "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": exclude or []}},
                    "bypass_actors": actors or [],
                    "rules": [{"type": "creation"}, {"type": "update"}, {"type": "deletion"}]}
        return self._row(monkeypatch, get)

    def test_advisory_when_the_exclude_list_is_not_empty(self, monkeypatch):
        ok, detail = self._weak(monkeypatch, exclude=["refs/tags/v1.*"])
        assert ok is doctor.ADVISORY and "exclude" in detail and "rulesets/release-tags.json" in detail

    def test_advisory_when_a_bypass_actor_is_a_broad_role(self, monkeypatch):
        ok, detail = self._weak(monkeypatch, actors=[{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}])
        assert ok is doctor.ADVISORY and "broad role" in detail and "never a role" in detail
        ok2, d2 = self._weak(monkeypatch, actors=[{"actor_id": 1, "actor_type": "OrganizationAdmin", "bypass_mode": "always"}])
        assert ok2 is doctor.ADVISORY and "OrganizationAdmin" in d2

    def test_named_apps_teams_and_pull_request_only_admin_bypass_stay_ok(self, monkeypatch):
        ok, detail = self._weak(monkeypatch, actors=[{"actor_id": 9, "actor_type": "Integration", "bypass_mode": "always"},
                                                     {"actor_id": 3, "actor_type": "Team", "bypass_mode": "always"},
                                                     {"actor_id": 1, "actor_type": "OrganizationAdmin", "bypass_mode": "pull_request"}])
        assert ok is True, detail

    def test_the_docs_say_to_list_named_people_or_apps_never_a_role(self):
        assert "List named people or apps as bypass actors, never a role" in " ".join(read("docs/merge-floor.md").split())

    def test_advisory_with_the_reason_when_the_read_fails_and_never_red(self, monkeypatch):
        def boom(path):
            raise doctor._FloorUnknown("gh is not installed")
        ok, detail = self._row(monkeypatch, boom)
        assert ok is doctor.ADVISORY and "gh is not installed" in detail
        proc = subprocess.run([sys.executable, DOCTOR], capture_output=True, text=True, cwd=REPO_ROOT,
                              env=dict(os.environ, PATH="/usr/bin:/bin"), timeout=300)
        row = [ln for ln in proc.stdout.splitlines() if "release-tag-rule" in ln]
        assert row and "[XX" not in row[0]


# ------------------------------------------------------------------------------------------------ #
class TestReviewFixes:
    """Code and security review fixes for PR #417 (R1-R4, N5-N8)."""

    def test_r1_a_404_from_a_wrong_repo_is_refused_not_read_as_absent(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-RELEASE-PR")
        fx.flag("gh.fail", text="gh: Not Found (HTTP 404)")
        r = fx.next()
        assert r.returncode == 2 and r.stdout.startswith("REFUSED: could not observe")
        assert "phase:" not in r.stdout

    def test_r1_text_that_only_looks_like_a_404_is_not_absent(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-RELEASE-PR")
        fx.flag("gh.fail", text="error connecting to api.github.com: 404 not found in proxy cache")
        r = fx.next()
        assert r.returncode == 2 and r.stdout.startswith("REFUSED: could not observe")

    def test_r1_a_network_error_is_refused_and_fails_the_item(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        fx.flag("gh.fail", text="dial tcp: lookup api.github.com: no such host")
        assert fx.next().returncode == 2
        lines = fx.lines(fx.verify())
        assert lines["github-release"].startswith("FAIL github-release: could not observe")

    def test_r1_only_e404_means_a_missing_npm_version(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        npm = os.path.join(fx.bin, "npm")
        src = open(npm).read().replace("npm error code E404", "npm error 404 not found via proxy")
        open(npm, "w").write(src)
        fx.set_npm({})
        r = fx.verify()
        assert "FAIL npm: could not observe: npm view" in r.stdout

    def test_r2_a_missing_previous_tag_is_refused_not_a_first_release(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE")
        fx.t("tag", "-d", "v1.27.0")
        r = fx.next()
        assert r.returncode == 2
        assert "previous tag v1.27.0: not found locally; fetch tags" in r.stdout
        lines = fx.lines(fx.verify())
        assert "not found locally; fetch tags" in lines["docs-impact"] and lines["docs-impact"].startswith("FAIL")

    def test_r2_a_real_first_release_still_works(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-TAG", first=True, entries="- **A.**\n  Docs: docs/untouched.md\n")
        assert cut._previous_tag(fx.tree, fx.version) is None

    def test_r3_a_batch_with_a_missing_result_is_an_observation_failure(self):
        blob = b"abc blob 3\nfoo\n"
        assert cut._parse_batch(blob, ["a"]) == [("a", "foo")]
        with pytest.raises(cut.ObserveError, match="returned 1 results for 2 requested paths"):
            cut._parse_batch(blob, ["a", "b"])
        with pytest.raises(cut.ObserveError):
            cut._parse_batch(b"x:b missing\n", ["b"])

    def test_r4_a_trailing_newline_is_refused_by_every_whole_string_validator(self, fxdir):
        for rx, good in ((cut._VERSION_RE, "1.2.3"), (cut._TAG_RE, "v1.2.3"), (cut._NAME_RE, "docs"),
                         (cut._BRANCH_RE, "main"), (cut._REPO_RE, "o/n")):
            assert rx.fullmatch(good) and not rx.fullmatch(good + "\n"), rx.pattern
        fx = Fx(fxdir).build("COMPLETE")
        assert fx.run("--next", "--branch", "main\n").returncode == 2
        assert fx.run("--next", version="1.28.0\n").returncode == 2
        bad_repo = subprocess.run([sys.executable, CUT, "--tree", fx.tree, "--version", "1.28.0", "--project-dir",
                                   fx.project, "--next", "--repo", "o/n\n"], capture_output=True, text=True)
        assert bad_repo.returncode == 2

    def test_n5_a_printed_command_is_never_truncated(self, fxdir):
        deep = fxdir / ("d" * 200) / ("e" * 200) / ("f" * 200)
        fx = Fx(deep).build("PREP")
        r = fx.next()
        cmd = [ln for ln in r.stdout.splitlines() if ln.startswith("command: ")][0]
        assert len(cmd) > 700 and cmd.endswith("--next")
        assert cut._clean("x" * 1000, None) == "x" * 1000 and len(cut._clean("x" * 1000)) == 400

    def test_n6_the_preflight_fallback_filters_non_printable_characters(self, fxdir, monkeypatch):
        fx = Fx(fxdir).build("AWAIT-TAG")

        def boom(*a, **k):
            raise cut.ObserveError("git diff", "bad\x07\x1b[31m byte")
        monkeypatch.setattr(cut, "check_docs_impact", boom)
        rows = cut.preflight(fx.tree, fx.version, suite_runner=lambda t: (0, "", ""), project_dir=fx.project)
        bad = [r for r in rows if r[0] == "docs checks could not run"]
        assert bad and "\x07" not in bad[0][2] and "\x1b" not in bad[0][2]

    def test_n7_a_project_dir_below_the_repository_root_still_reads_its_config(self, tmp_path):
        repo = mini_repo(tmp_path / "r", {"sub/.claude/foundry-project.json": json.dumps(
            {"schema_version": 1, "release": {"workspace_mentions": [{"path": "A.md", "pattern": "x"}]}}),
            "sub/A.md": "x\n"})
        assert cut.project_release_config(os.path.join(repo, "sub")) == {"workspace_mentions": [{"path": "A.md", "pattern": "x"}]}
        assert cut.check_workspace_mentions(repo, "1.0.0", os.path.join(repo, "sub"))[0] == cut.PASS

    def test_n8_the_temporary_notes_file_is_removed_after_use(self, fxdir, tmp_path):
        fx = Fx(fxdir).build("AWAIT-GITHUB-RELEASE")
        tmp = tmp_path / "tmpdir"
        tmp.mkdir()
        r = subprocess.run([sys.executable, NOTES, "github-release", "--version", "1.28.0", "--tree", fx.tree,
                            "--repo", "o/n"], capture_output=True, text=True, env=fx.env(extra={"TMPDIR": str(tmp)}))
        assert r.returncode == 0, r.stdout + r.stderr
        assert [c for c in fx.gh_calls() if c[:2] == ["release", "create"]]
        assert list(tmp.glob("release-notes-*")) == []


# ------------------------------------------------------------------------------------------------ #
class TestDocsSweepWiring:
    """Charter release-docs-sweep, AC-RDS-5 (the check itself is covered in tests/test_docs_sweep.py)"""

    def test_the_item_is_listed_tag_bound_and_not_configurable(self):
        assert "docs-sweep" in cut.ITEMS and "docs-sweep" in cut.TAG_BOUND
        assert "docs-sweep" not in cut.CONFIGURABLE
        assert len(cut.ITEMS) == 11

    def test_the_cut_gate_refuses_without_the_sweep_file_and_passes_the_item_with_it(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-RELEASE-PR", sweep=False)
        r = fx.run()
        assert r.returncode == 2 and "state=REFUSED" in r.stdout
        assert re.search(r"\[XX \] docs-sweep: .*missing", r.stdout), r.stdout
        fx2 = Fx(fxdir.parent / "fx2").build("AWAIT-RELEASE-PR")
        rows = cut.preflight(fx2.tree, fx2.version, suite_runner=lambda _t: (0, "1 passed", ""),
                             project_dir=fx2.project)
        sweep_rows = [row for row in rows if row[0].startswith("docs-sweep")]
        assert len(sweep_rows) == 1 and sweep_rows[0][1] is True, sweep_rows

    def test_next_reports_prep_before_the_tag(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-RELEASE-PR", sweep=False)
        r = fx.next()
        assert r.returncode == 0, r.stdout + r.stderr
        out = r.stdout.splitlines()
        assert out[0] == "phase: PREP" and "docs-sweep FAIL" in out[1]

    def test_next_reports_post_tag_docs_fail_after_the_tag(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-PUSH", sweep=False)
        r = fx.next()
        assert r.returncode == 0, r.stdout + r.stderr
        out = r.stdout.splitlines()
        assert out[0] == "phase: POST-TAG-DOCS-FAIL" and "docs-sweep" in out[1]

    def test_verify_complete_reports_the_item_at_the_tag_and_allow_skipped_cannot_hide_it(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion=True, sweep=False)
        add_retro(fx)
        r = fx.verify()
        assert r.returncode == 1
        line = fx.lines(r)["docs-sweep"]
        assert line.startswith("FAIL docs-sweep: ")
        r2 = fx.verify("--allow-skipped", "docs-repos,workspace-mentions,retro")
        assert r2.returncode == 1 and fx.lines(r2)["docs-sweep"].startswith("FAIL ")
        r3 = fx.verify("--allow-skipped", "docs-sweep")
        assert r3.returncode == 2 and "--allow-skipped accepts only" in r3.stderr

    def test_verify_complete_passes_the_item_with_a_sweep_file_at_the_tag(self, fxdir):
        fx = Fx(fxdir).build("COMPLETE", companion=True)
        add_retro(fx)
        r = fx.verify()
        assert fx.lines(r)["docs-sweep"].startswith("PASS docs-sweep: "), r.stdout
        assert r.returncode == 0, r.stdout

    def test_the_item_is_skipped_before_a_tag_exists(self, fxdir):
        fx = Fx(fxdir).build("AWAIT-RELEASE-PR")
        assert fx.lines(fx.verify())["docs-sweep"].startswith("SKIPPED docs-sweep: no tag yet")

    def test_the_docs_checks_return_a_boolean_ok_for_docs_sweep(self, fxdir):
        """Round-2 build note: `_tag_docs_checks` and `compute_phase` test a boolean, never the string FAIL."""
        fx = Fx(fxdir).build("AWAIT-RELEASE-PR")
        rs = cut.RelState(fx.tree, fx.version, fx.project, branch="main", repo="o/n")
        ok, _detail = cut._tag_docs_checks(rs, "HEAD")["docs-sweep"]
        assert ok is True
        fx2 = Fx(fxdir.parent / "fx2").build("AWAIT-RELEASE-PR", sweep=False)
        rs2 = cut.RelState(fx2.tree, fx2.version, fx2.project, branch="main", repo="o/n")
        ok2, detail2 = cut._tag_docs_checks(rs2, "HEAD")["docs-sweep"]
        assert ok2 is False and isinstance(detail2, str) and ok2 != "FAIL"
