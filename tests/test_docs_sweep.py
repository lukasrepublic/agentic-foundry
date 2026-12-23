"""Charter release-docs-sweep (AC-RDS-1..7): `scripts/foundry_docs_sweep.py` lists the docs that name something a
release changed, records a verdict per doc, and the `docs-sweep` check proves each listed doc has a verdict the
repository state supports. The cut-gate, `--next` and `--verify-complete` wiring is covered in
tests/test_release_completeness.py.

Every test runs on temporary git repositories: a plugin tree with a previous tag, a project directory whose
`.claude/foundry-project.json` configures one companion repo, and the companion repo with an `origin` ref.
"""
import hashlib
import shutil
import json
import os
import re
import stat
import subprocess
import sys
import time
import warnings

import pytest

from release_fixture import REAL_GIT, git, mini_repo, write

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(REPO_ROOT, "scripts")
SWEEP = os.path.join(SCRIPTS, "foundry_docs_sweep.py")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import foundry_docs_sweep as ds  # noqa: E402

V = "1.28.0"
PREV_DATE = "2026-01-01T00:00:00+0000"
R_DATE = "2026-02-01T00:00:00+0000"
LATER = "2026-02-10T00:00:00+0000"

CHANGELOG_PREV = "# Changelog\n\n## v1.27.0 \u2014 2026-01-01\n\n- **Old.**\n  Docs: none \u2014 fixture\n"
CHANGELOG_R = (
    "# Changelog\n\n## v1.28.0 \u2014 2026-02-01\n\n### Added\n\n"
    "- **Thing.** Adds `--frobnicate`, `scripts/foo_tool.py`, `foo-bar`, `abc`, `v1.28.0`, `1.28.0`, `--tree`, "
    "`SKILL.md` and (`wrapped-name`).\n"
    "  Docs: docs/a.md\n\n"
    "```\nx-hidden-token\n```\n\n"
    "  Sample `two-words here` and `plain` and `a_b`.\n\n"
    + CHANGELOG_PREV.split("\n\n", 1)[1])


def read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


class Env:
    """A plugin tree (tag v1.27.0, then commit R), a project dir and a companion repo."""

    def __init__(self, tmp, companion=True):
        self.root = str(tmp)
        self.tree = os.path.join(self.root, "tree")
        self.project = os.path.join(self.root, "project")
        self.handbook = os.path.join(self.project, "handbook")
        c0 = {
            "README.md": "readme\n", "CHANGELOG.md": CHANGELOG_PREV,
            "docs/a.md": "guide a v1\n", "docs/b.md": "guide b v1\n", "docs/c.md": "guide c\n",
            "docs/d.md": "unrelated\n", "skills/old/SKILL.md": "---\nname: old\n---\n",
            "scripts/old-tool.py": "print(1)\n",
        }
        os.makedirs(self.tree)
        git(self.tree, "init", "-q", "-b", "main")
        for rel, text in c0.items():
            write(self.tree, rel, text)
        git(self.tree, "add", "-A")
        git(self.tree, "commit", "-qm", "c0", date=PREV_DATE)
        git(self.tree, "tag", "-a", "v1.27.0", "-m", "prev", date=PREV_DATE)

        os.makedirs(self.project)
        git(self.project, "init", "-q", "-b", "main")
        write(self.project, ".gitignore", "handbook/\n")
        if companion:
            write(self.project, ".claude/foundry-project.json", json.dumps(
                {"schema_version": 1, "release": {"docs_repos": [{"name": "handbook", "root": "handbook"}]}}))
            mini_repo(self.handbook, {"docs/h.md": "handbook page about foo-bar\n", "docs/z.md": "other\n"},
                      date="2025-12-20T00:00:00+0000")
            git(self.handbook, "update-ref", "refs/remotes/origin/main", "HEAD")
            git(self.handbook, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        git(self.project, "add", "-A")
        git(self.project, "add", "-f", "-A")
        git(self.project, "commit", "-qm", "base", date=PREV_DATE)
        self.make_r()

    def make_r(self):
        files = {
            "CHANGELOG.md": CHANGELOG_R,
            "docs/a.md": "guide a v2: use --frobnicate and /foundry:newskill\n",
            "docs/b.md": "guide b mentions old-tool.py\n",
            "docs/c.md": "guide c mentions Foo-Bar and FOO-BAR only\n",
            "skills/newskill/SKILL.md": "---\nname: newskill\n---\n",
            "agents/rev.md": "---\nname: rev\n---\n",
            "scripts/foo_tool.py": "print(2)\n",
            "hooks/h.sh": "echo\n",
            "README.md": "readme v2\n",
            # excluded or not markdown: these name a token and must never be listed
            "specs/s.md": "spec names --frobnicate\n",
            "tests/t.md": "test note names --frobnicate\n",
            "docs/releases/v1.27.0-notes.md": "names --frobnicate\n",
            "node_modules/pkg/README.md": "names --frobnicate\n",
            "cli/node_modules/pkg/x.md": "names --frobnicate\n",
            "docs/e.txt": "names --frobnicate\n",
        }
        for rel, text in files.items():
            write(self.tree, rel, text)
        os.symlink("--frobnicate.md", os.path.join(self.tree, "docs", "link.md"))   # the target text holds a token
        os.remove(os.path.join(self.tree, "scripts", "old-tool.py"))
        git(self.tree, "add", "-A")
        git(self.tree, "commit", "-qm", "R", date=R_DATE)

    def commit(self, files, msg="more", date=LATER):
        for rel, text in files.items():
            write(self.tree, rel, text)
        git(self.tree, "add", "-A")
        git(self.tree, "commit", "-qm", msg, date=date)

    def build(self, **kw):
        return ds.build(self.tree, "HEAD", V, self.project, **kw)

    def verdict(self, doc, verdict="updated", reason="fixture reason", **kw):
        return ds.record_verdict(self.tree, V, self.project, doc, verdict, reason, **kw)

    def touch_handbook(self):
        """A companion commit after the previous tag, on the origin ref, for an `updated` verdict."""
        write(self.handbook, "docs/h.md", "handbook page about foo-bar, reworded\n")
        git(self.handbook, "add", "-A")
        git(self.handbook, "commit", "-qm", "reword", date=LATER)
        git(self.handbook, "update-ref", "refs/remotes/origin/main", "HEAD")

    def sweep_file(self):
        return os.path.join(self.tree, "docs", "releases", f"v{V}-docs-sweep.json")

    def sweep_all(self):
        for cand in self.build()["candidates"]:
            changed = cand["doc"] in ("plugin:docs/a.md",)
            self.verdict(cand["doc"], "updated" if changed else "not-affected", "fixture reason")

    def commit_sweep(self):
        git(self.tree, "add", "-A")
        git(self.tree, "commit", "-qm", "sweep", date=R_DATE)

    def check(self, ref="HEAD"):
        return ds.check(self.tree, ref, V, self.project)

    def cli(self, *args, project=None):
        return subprocess.run([sys.executable, SWEEP, *args, "--tree", self.tree, "--version", V,
                               "--project-dir", project or self.project], capture_output=True, text=True,
                              timeout=120)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def docs_of(result):
    return [c["doc"] for c in result["candidates"]]


# ------------------------------------------------------------------------------------------------ #
class TestTokens:
    """AC-RDS-1"""

    def test_inline_spans_only_with_length_and_separator_and_punctuation_rules(self):
        toks = ds.changelog_tokens(CHANGELOG_R)
        assert {"--frobnicate", "scripts/foo_tool.py", "foo-bar", "wrapped-name", "v1.28.0", "1.28.0",
                "--tree", "SKILL.md"} <= toks
        assert {"abc", "plain", "a_b"}.isdisjoint(toks)           # fewer than 4 chars / no separator
        assert "x-hidden-token" not in toks                       # a fenced block is not an inline span
        assert "two-words" in toks and "here" not in toks         # pieces are split on whitespace

    def test_leading_and_trailing_punctuation_is_removed_but_dash_and_slash_stay(self):
        toks = ds.changelog_tokens("`(a.b.c),` `.hidden/x.` `--flag-` `/dir/`\n")
        assert toks == {"a.b.c", "hidden/x", "--flag-", "/dir/"}

    def test_a_piece_of_a_span_is_a_token(self):
        assert ds.changelog_tokens("`run foo-bar now`") == {"foo-bar"}

    def test_diff_tokens_name_skills_agents_and_script_hook_workflow_files(self):
        got = ds.diff_tokens(["skills/x/SKILL.md", "agents/y.md", "scripts/sub/z.py", "hooks/h.sh",
                              "workflows/w.js", "docs/other.md", "skills/x/extra.md", "agents/y/z.md"])
        assert got == {"/foundry:x", "foundry:y", "z.py", "h.sh", "w.js"}

    def test_stop_tokens_and_the_version_are_dropped_and_the_rest_are_used(self, env):
        res = env.build()
        assert ds.STOP_TOKENS >= {"README.md", "SKILL.md", "CHANGELOG.md", "__init__.py", "conftest.py",
                                  "--tree", "--version", "--project-dir", "--next"}
        used = {t for c in res["candidates"] for t in c["tokens"]}
        assert "--frobnicate" in used and "/foundry:newskill" in used and "old-tool.py" in used
        for dropped in ("--tree", "SKILL.md", "1.28.0", "v1.28.0", "README.md"):
            assert dropped not in used
        every = ds.changelog_tokens(CHANGELOG_R) | ds.diff_tokens(res["changed"])
        assert res["token_count"] == len(every - ds.STOP_TOKENS - {V, "v" + V})

    def test_match_is_a_case_sensitive_substring(self, env):
        res = env.build()
        assert "plugin:docs/c.md" not in docs_of(res)            # only "Foo-Bar" / "FOO-BAR"
        env.commit({"docs/c.md": "mentions xfoo-barx inside a word\n"})
        assert "plugin:docs/c.md" in docs_of(env.build())


# ------------------------------------------------------------------------------------------------ #
class TestCandidates:
    """AC-RDS-2"""

    def test_json_shape_order_and_hash(self, env):
        res = env.build()
        out = json.loads(env.cli("candidates").stdout)
        assert set(out) == {"version", "roots", "token_count", "candidates", "sources", "candidates_sha256"}
        assert out["version"] == V
        head = git(env.tree, "rev-parse", "HEAD")
        hb = git(env.handbook, "rev-parse", "refs/remotes/origin/main")
        assert out["roots"] == [{"name": "plugin", "commit": head}, {"name": "handbook", "commit": hb}]
        assert docs_of(out) == ["handbook:docs/h.md", "plugin:docs/a.md", "plugin:docs/b.md"]
        assert [c["tokens"] for c in out["candidates"]] == [sorted(c["tokens"]) for c in out["candidates"]]
        blob = git(env.tree, "rev-parse", "HEAD:docs/a.md")
        assert {"doc": "plugin:docs/a.md", "blob": blob,
                "tokens": ["--frobnicate", "/foundry:newskill"]} in out["candidates"]
        assert out["candidates"] == res["candidates"]
        paths = [s["path"] for s in out["sources"]]
        assert paths == sorted(paths)
        assert paths == ["CHANGELOG.md", "agents/rev.md", "hooks/h.sh", "scripts/foo_tool.py",
                         "scripts/old-tool.py", "skills/newskill/SKILL.md"]
        by = {s["path"]: s["blob"] for s in out["sources"]}
        assert by["scripts/old-tool.py"] is None
        assert by["CHANGELOG.md"] == git(env.tree, "rev-parse", "HEAD:CHANGELOG.md")
        body = {"roots": [{"name": "plugin"}, {"name": "handbook", "commit": hb}],
                "candidates": out["candidates"], "sources": out["sources"]}
        want = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        assert out["candidates_sha256"] == want

    def test_plugin_commit_is_not_hashed_but_every_blob_is(self, env):
        before = env.build()["candidates_sha256"]
        env.commit({"README.md": "readme v3\n"})                  # a new commit, same candidate docs and sources
        assert env.build()["candidates_sha256"] == before
        env.commit({"docs/a.md": "guide a v3: use --frobnicate\n"})
        assert env.build()["candidates_sha256"] != before
        again = env.build()["candidates_sha256"]
        env.commit({"scripts/foo_tool.py": "print(3)\n"})
        assert env.build()["candidates_sha256"] != again

    def test_excluded_paths_non_markdown_and_symlinks_are_never_listed(self, env):
        listed = docs_of(env.build())
        for bad in ("specs/", "tests/", "docs/releases/", "node_modules/", "e.txt", "link.md", "CHANGELOG.md"):
            assert not any(bad in d for d in listed), (bad, listed)

    def test_companion_is_read_at_the_origin_ref_not_the_working_tree_or_local_branch(self, env):
        write(env.handbook, "docs/h.md", "dirty working tree without the name\n")
        write(env.handbook, "docs/new.md", "uncommitted foo-bar\n")
        git(env.handbook, "add", "-A")
        git(env.handbook, "commit", "-qm", "local only", date=LATER)
        write(env.handbook, "docs/z.md", "untracked change foo-bar\n")
        res = env.build()
        assert "handbook:docs/h.md" in docs_of(res)
        assert not any(d.endswith("new.md") or d.endswith("z.md") for d in docs_of(res))
        git(env.handbook, "update-ref", "refs/remotes/origin/main", "HEAD")
        assert "handbook:docs/new.md" in docs_of(env.build())

    def test_plugin_tree_is_read_at_head_not_the_working_tree(self, env):
        write(env.tree, "docs/d.md", "dirty: --frobnicate\n")
        assert "plugin:docs/d.md" not in docs_of(env.build())

    def test_no_previous_tag_is_an_error(self, env):
        env.commit({"CHANGELOG.md": CHANGELOG_R.split("## v1.27.0")[0]})   # a first release: no older section
        git(env.tree, "tag", "-d", "v1.27.0")
        with pytest.raises(ds.SweepError, match="no previous tag below v1.28.0"):
            env.build()
        r = env.cli("candidates")
        assert r.returncode != 0

    def test_a_companion_root_outside_the_project_dir_is_refused(self, tmp_path):
        e = Env(tmp_path)
        write(e.project, ".claude/foundry-project.json", json.dumps(
            {"schema_version": 1, "release": {"docs_repos": [{"name": "handbook", "root": "../tree"}]}}))
        git(e.project, "add", "-f", "-A")
        git(e.project, "commit", "-qm", "cfg", date=LATER)
        with pytest.raises(ds.SweepError, match="confined"):
            e.build()

    def test_speed_on_the_real_repo_is_advisory(self, tmp_path):
        top = re.search(r"(?m)^## v(\d+\.\d+\.\d+)", open(os.path.join(REPO_ROOT, "CHANGELOG.md")).read())
        proj = tmp_path / "p"
        proj.mkdir()
        git(proj, "init", "-q", "-b", "main")
        write(proj, "x", "x")
        git(proj, "add", "-A")
        git(proj, "commit", "-qm", "x")
        start = time.time()
        try:
            ds.build(REPO_ROOT, "HEAD", top.group(1), str(proj))
        except Exception:  # noqa: BLE001 -- a checkout without tags cannot measure this
            pytest.skip("no previous tag in this checkout")
        if time.time() - start >= 10:
            warnings.warn("candidates took 10 s or more on this repository")


# ------------------------------------------------------------------------------------------------ #
class TestVerdict:
    """AC-RDS-3"""

    def test_writes_the_sweep_file_with_the_documented_keys(self, env):
        r = env.cli("verdict", "--doc", "plugin:docs/a.md", "--verdict", "updated", "--reason", "rewrote the usage")
        assert r.returncode == 0, r.stderr
        doc = read_json(env.sweep_file())
        res = env.build()
        assert set(doc) == {"version", "roots", "candidates_sha256", "entries"}
        assert doc["version"] == V and doc["roots"] == res["roots"]
        assert doc["candidates_sha256"] == res["candidates_sha256"]
        assert doc["entries"] == [{"doc": "plugin:docs/a.md", "verdict": "updated", "reason": "rewrote the usage",
                                   "candidates_sha256": res["candidates_sha256"]}]

    def test_adds_one_entry_per_doc_and_replaces_the_same_doc(self, env):
        env.verdict("plugin:docs/b.md", "not-affected", "first")
        env.verdict("handbook:docs/h.md", "not-affected", "second")
        env.verdict("plugin:docs/b.md", "updated", "replaced")
        doc = read_json(env.sweep_file())
        assert [(e["doc"], e["verdict"], e["reason"]) for e in doc["entries"]] == [
            ("handbook:docs/h.md", "not-affected", "second"), ("plugin:docs/b.md", "updated", "replaced")]

    @pytest.mark.parametrize("kw,why", [
        ({"doc": "plugin:docs/d.md"}, "not a candidate"),
        ({"doc": "plugin:docs/a.md", "reason": ""}, "empty"),
        ({"doc": "plugin:docs/a.md", "reason": "   "}, "empty"),
        ({"doc": "plugin:docs/a.md", "reason": "x" * 281}, "longer"),
        ({"doc": "plugin:docs/a.md", "reason": "line\nbreak"}, "control"),
        ({"doc": "plugin:docs/a.md", "reason": "key AKIA" + "ABCDEFGHIJKLMNOP"}, "secret"),
        ({"doc": "plugin:docs/a.md", "reason": "see /Users/someone/notes.md"}, "absolute local path"),
        ({"doc": "plugin:docs/a.md", "reason": "/etc/hosts was read"}, "absolute local path"),
        ({"doc": "plugin:docs/a.md", "reason": "kept in ~/notes"}, "absolute local path"),
        ({"doc": "plugin:docs/a.md", "reason": "zero\u200bwidth"}, "format character"),
        ({"doc": "plugin:docs/a.md", "reason": "bidi \u202e text"}, "format character"),
        ({"doc": "plugin:docs/a.md", "reason": "see file:///Users/x"}, "absolute local path"),
        ({"doc": "plugin:docs/a.md", "reason": "see `/Users/x` here"}, "absolute local path"),
        ({"doc": "plugin:docs/a.md", "reason": "a|/home/x"}, "absolute local path"),
        ({"doc": "plugin:docs/a.md", "reason": "in ~user/x"}, "absolute local path"),
        ({"doc": "plugin:docs/a.md", "reason": "in $HOME/x"}, "absolute local path"),
        ({"doc": "plugin:docs/a.md", "reason": "in C:\\Users\\x"}, "absolute local path"),
        ({"doc": "plugin:docs/a.md", "reason": "c1 \u009b escape"}, "control"),
        ({"doc": "plugin:docs/a.md", "reason": "line\u2028sep"}, "separator"),
    ])
    def test_refuses_and_leaves_no_file(self, env, kw, why):
        args = {"doc": "plugin:docs/a.md", "verdict": "updated", "reason": "ok"}
        args.update(kw)
        with pytest.raises(ds.SweepError, match=why):
            ds.record_verdict(env.tree, V, env.project, args["doc"], args["verdict"], args["reason"])
        assert not os.path.exists(env.sweep_file())

    @pytest.mark.parametrize("reason", ["the and/or rule", "see docs/a.md for details", "ratio 3/4 of items",
                                        "a ~tilde is fine"])
    def test_a_reason_with_a_relative_path_or_a_slash_is_accepted(self, reason):
        assert ds.reason_problem(reason) is None

    def test_the_sweep_file_is_world_readable(self, env):
        env.verdict("plugin:docs/a.md")
        assert stat.S_IMODE(os.stat(env.sweep_file()).st_mode) == 0o644

    def test_a_280_character_reason_is_accepted(self, env):
        env.verdict("plugin:docs/a.md", reason="r" * 280)

    def test_a_bad_version_exits_non_zero(self, env):
        r = subprocess.run([sys.executable, SWEEP, "verdict", "--tree", env.tree, "--version", "1.28",
                            "--project-dir", env.project, "--doc", "plugin:docs/a.md", "--verdict", "updated",
                            "--reason", "x"], capture_output=True, text=True)
        assert r.returncode != 0
        assert not os.path.exists(env.sweep_file())

    def test_a_bad_verdict_word_exits_non_zero(self, env):
        r = env.cli("verdict", "--doc", "plugin:docs/a.md", "--verdict", "done", "--reason", "x")
        assert r.returncode != 0

    def test_a_symlinked_target_or_parent_is_refused(self, env, tmp_path):
        outside = tmp_path / "outside"
        outside.mkdir()
        shutil.rmtree(os.path.join(env.tree, "docs", "releases"))
        os.symlink(str(outside), os.path.join(env.tree, "docs", "releases"))
        with pytest.raises(ds.SweepError, match="symbolic link"):
            env.verdict("plugin:docs/a.md")
        assert os.listdir(outside) == []
        os.remove(os.path.join(env.tree, "docs", "releases"))
        os.makedirs(os.path.join(env.tree, "docs", "releases"))
        os.symlink(str(outside / "t.json"), env.sweep_file())
        with pytest.raises(ds.SweepError, match="symbolic link"):
            env.verdict("plugin:docs/a.md")
        assert os.listdir(outside) == []

    def test_a_recorded_hash_that_differs_refuses_and_names_reset(self, env):
        env.verdict("plugin:docs/a.md")
        before = open(env.sweep_file()).read()
        env.commit({"docs/b.md": "guide b changed old-tool.py\n"})
        with pytest.raises(ds.SweepError, match="--reset"):
            env.verdict("plugin:docs/b.md")
        assert open(env.sweep_file()).read() == before
        r = env.cli("verdict", "--doc", "plugin:docs/b.md", "--verdict", "updated", "--reason", "fresh", "--reset")
        assert r.returncode == 0, r.stderr
        assert [e["doc"] for e in read_json(env.sweep_file())["entries"]] == ["plugin:docs/b.md"]

    def test_only_the_sweep_file_is_written_and_no_temp_file_stays(self, env):
        before = sorted(git(env.tree, "status", "--porcelain").splitlines())
        env.verdict("plugin:docs/a.md")
        after = git(env.tree, "status", "--porcelain", "-uall").splitlines()
        assert [ln for ln in after if ln not in before] == ["?? docs/releases/v1.28.0-docs-sweep.json"]
        assert sorted(os.listdir(os.path.dirname(env.sweep_file()))) == ["v1.27.0-notes.md", "v1.28.0-docs-sweep.json"]


# ------------------------------------------------------------------------------------------------ #
class TestCheck:
    """AC-RDS-4"""

    def swept(self, env):
        env.sweep_all()
        env.commit_sweep()
        return env

    def test_pass_with_a_verdict_for_every_candidate(self, env):
        ok, detail = self.swept(env).check()
        assert ok is True, detail

    def test_pass_at_a_later_ref_after_a_commit_that_touches_only_the_marketplace(self, env):
        self.swept(env)
        env.commit({".claude-plugin/marketplace.json": "{}\n"}, "R2")
        git(env.tree, "tag", "-a", "v1.28.0", "-m", "t", date=LATER)
        assert env.check("v1.28.0")[0] is True

    def test_the_result_is_a_boolean_never_the_string_fail(self, env):
        ok, _ = env.check()
        assert ok is False
        self.swept(env)
        assert env.check()[0] is True

    def _no_candidates(self, env):
        """A release whose changed names appear in no doc: tokens exist, candidates are empty."""
        write(env.tree, "CHANGELOG.md", CHANGELOG_PREV.replace("# Changelog\n\n", "# Changelog\n\n## v1.28.0 \u2014 "
              "2026-02-01\n\n- **Thing.** Adds `--zzunique-flag`.\n  Docs: none \u2014 fixture\n\n"))
        for rel in ("docs/a.md", "docs/b.md", "docs/c.md"):
            write(env.tree, rel, "nothing relevant\n")
        git(env.tree, "rm", "-q", "--cached", "-r", "docs/releases") if os.path.isdir(
            os.path.join(env.tree, "docs", "releases")) else None
        for rel in ("skills/newskill/SKILL.md", "agents/rev.md", "scripts/foo_tool.py", "hooks/h.sh"):
            git(env.tree, "rm", "-qf", rel)
        git(env.tree, "add", "-A")
        git(env.tree, "commit", "-qm", "prune", date=R_DATE)
        # a script change whose name no doc cites
        write(env.tree, "scripts/lonely_tool_xyz.py", "print(1)\n")
        git(env.tree, "add", "-A")
        git(env.tree, "commit", "-qm", "lonely", date=R_DATE)
        res = env.build()
        assert res["token_count"] > 0 and res["candidates"] == [], res["candidates"]

    def test_zero_candidates_pass_without_a_sweep_file(self, env):
        self._no_candidates(env)
        ok, detail = env.check()
        assert ok is True and "0 candidate" in detail, detail

    def test_zero_candidates_with_a_sweep_file_still_check_it(self, env):
        self._no_candidates(env)
        res = env.build()
        body = {"version": V, "roots": res["roots"], "candidates_sha256": res["candidates_sha256"], "entries": []}
        write(env.tree, f"docs/releases/v{V}-docs-sweep.json", json.dumps(body))
        env.commit_sweep()
        assert env.check()[0] is True
        body["candidates_sha256"] = "0" * 64
        body["entries"] = [{"doc": "plugin:docs/a.md", "verdict": "updated", "reason": "x",
                            "candidates_sha256": res["candidates_sha256"]}]
        write(env.tree, f"docs/releases/v{V}-docs-sweep.json", json.dumps(body))
        git(env.tree, "add", "-A")
        git(env.tree, "commit", "-qm", "bad", date=LATER)
        ok, detail = env.check()
        assert not ok and "not a candidate" in detail

    def test_missing_file(self, env):
        ok, detail = env.check()
        assert not ok and "missing" in detail

    def test_unparseable_file(self, env):
        write(env.tree, f"docs/releases/v{V}-docs-sweep.json", "{ nope")
        env.commit_sweep()
        ok, detail = env.check()
        assert not ok and "does not parse" in detail

    def test_no_previous_tag(self, env):
        self.swept(env)
        env.commit({"CHANGELOG.md": CHANGELOG_R.split("## v1.27.0")[0]})   # a first release: no older section
        git(env.tree, "tag", "-d", "v1.27.0")
        ok, detail = env.check()
        assert not ok and "no previous tag" in detail

    def test_a_tag_missing_locally_is_an_observation_failure(self, env):
        self.swept(env)
        git(env.tree, "tag", "-d", "v1.27.0")
        with pytest.raises(Exception, match="fetch tags"):
            env.check()

    def test_a_candidate_without_a_verdict(self, env):
        env.verdict("plugin:docs/a.md")
        env.commit_sweep()
        ok, detail = env.check()
        assert not ok and "no verdict" in detail and "plugin:docs/b.md" in detail

    def test_an_entry_for_a_non_candidate(self, env):
        self.swept(env)
        doc = read_json(env.sweep_file())
        doc["entries"].append(dict(doc["entries"][0], doc="plugin:docs/d.md"))
        write(env.tree, f"docs/releases/v{V}-docs-sweep.json", json.dumps(doc))
        env.commit_sweep()
        ok, detail = env.check()
        assert not ok and "not a candidate" in detail and "plugin:docs/d.md" in detail

    def test_two_entries_for_one_doc(self, env):
        self.swept(env)
        doc = read_json(env.sweep_file())
        doc["entries"].append(dict(doc["entries"][0]))
        write(env.tree, f"docs/releases/v{V}-docs-sweep.json", json.dumps(doc))
        env.commit_sweep()
        ok, detail = env.check()
        assert not ok and "more than one entry" in detail

    def test_a_doc_edit_after_the_verdicts_breaks_the_binding(self, env):
        self.swept(env)
        env.commit({"docs/b.md": "guide b edited later, old-tool.py\n"})
        ok, detail = env.check()
        assert not ok and "stale verdict" in detail

    def test_a_source_change_after_the_verdicts_breaks_the_binding(self, env):
        self.swept(env)
        env.commit({"scripts/foo_tool.py": "print(99)\n"})
        ok, detail = env.check()
        assert not ok and "stale verdict" in detail

    def test_a_reason_that_breaks_the_rules(self, env):
        self.swept(env)
        doc = read_json(env.sweep_file())
        doc["entries"][0]["reason"] = ""
        doc["entries"][1]["reason"] = "x" * 281
        write(env.tree, f"docs/releases/v{V}-docs-sweep.json", json.dumps(doc))
        env.commit_sweep()
        ok, detail = env.check()
        assert not ok and "empty" in detail and "longer" in detail

    def test_an_updated_plugin_doc_in_the_diff_passes(self, env):
        env.verdict("plugin:docs/a.md")
        env.verdict("plugin:docs/b.md", "updated", "claimed")        # b.md changed in R
        env.verdict("handbook:docs/h.md", "not-affected", "fine")
        env.commit_sweep()
        ok, detail = env.check()
        assert ok, detail

    def test_an_updated_plugin_doc_outside_the_diff_fails(self, tmp_path):
        e = Env(tmp_path)
        e.commit({"docs/d.md": "now mentions --frobnicate\n"})
        # d.md changed after R but inside the diff from the previous tag, so shift the tag forward to exclude it
        git(e.tree, "tag", "-d", "v1.27.0")
        git(e.tree, "tag", "-a", "v1.27.0", "-m", "prev", "HEAD", date=PREV_DATE)
        e.commit({"scripts/foo_tool.py": "print(5)\n"})
        for cand in e.build()["candidates"]:
            e.verdict(cand["doc"], "updated", "claimed")
        e.commit_sweep()
        ok, detail = e.check()
        assert not ok and "did not change since v1.27.0" in detail and "plugin:docs/d.md" in detail

    def test_an_updated_companion_doc_needs_a_commit_after_the_previous_tag(self, env):
        env.verdict("plugin:docs/a.md")
        env.verdict("plugin:docs/b.md", "not-affected", "fine")
        env.verdict("handbook:docs/h.md", "updated", "claimed")
        env.commit_sweep()
        ok, detail = env.check()
        assert not ok and "handbook:docs/h.md" in detail and "no commit since" in detail

    def test_an_updated_companion_doc_passes_with_a_later_commit_on_origin(self, tmp_path):
        e = Env(tmp_path)
        write(e.handbook, "docs/h.md", "handbook page about foo-bar, rewritten\n")
        git(e.handbook, "add", "-A")
        git(e.handbook, "commit", "-qm", "fix", date=LATER)
        git(e.handbook, "update-ref", "refs/remotes/origin/main", "HEAD")
        e.verdict("plugin:docs/a.md")
        e.verdict("plugin:docs/b.md", "not-affected", "fine")
        e.verdict("handbook:docs/h.md", "updated", "rewrote it")
        e.commit_sweep()
        assert e.check()[0] is True

    def test_a_recorded_companion_commit_that_is_not_on_origin_fails(self, env):
        self.swept(env)
        write(env.handbook, "docs/z.md", "local\n")
        git(env.handbook, "add", "-A")
        git(env.handbook, "commit", "-qm", "local", date=LATER)
        local = git(env.handbook, "rev-parse", "HEAD")
        doc = read_json(env.sweep_file())
        for root in doc["roots"]:
            if root["name"] == "handbook":
                root["commit"] = local
        write(env.tree, f"docs/releases/v{V}-docs-sweep.json", json.dumps(doc))
        env.commit_sweep()
        ok, detail = env.check()
        assert not ok and "not an ancestor" in detail

    def test_the_repos_in_the_file_must_match_the_configuration(self, env):
        self.swept(env)
        doc = read_json(env.sweep_file())
        doc["roots"] = [r for r in doc["roots"] if r["name"] == "plugin"]
        write(env.tree, f"docs/releases/v{V}-docs-sweep.json", json.dumps(doc))
        env.commit_sweep()
        ok, detail = env.check()
        assert not ok and "do not match release.docs_repos" in detail

    def test_the_companion_is_read_at_the_recorded_commit_not_at_origin_now(self, env):
        self.swept(env)
        write(env.handbook, "docs/z.md", "now names foo-bar\n")
        git(env.handbook, "add", "-A")
        git(env.handbook, "commit", "-qm", "later", date=LATER)
        git(env.handbook, "update-ref", "refs/remotes/origin/main", "HEAD")
        assert env.check()[0] is True                       # a later companion commit does not break a recorded sweep

    def test_an_empty_token_set_with_a_non_empty_diff_fails(self, tmp_path):
        e = Env(tmp_path, companion=False)
        # replace the section by one with no backticked tokens, and drop every token-bearing file from the diff
        git(e.tree, "reset", "-q", "--hard", "v1.27.0")
        e.commit({"CHANGELOG.md": CHANGELOG_R.replace("`", ""), "docs/d.md": "plain\n"}, "R", R_DATE)
        os.makedirs(os.path.join(e.tree, "docs", "releases"), exist_ok=True)
        write(e.tree, f"docs/releases/v{V}-docs-sweep.json", json.dumps(
            {"version": V, "roots": [{"name": "plugin", "commit": git(e.tree, "rev-parse", "HEAD")}],
             "candidates_sha256": "0" * 64, "entries": []}))
        e.commit_sweep()
        ok, detail = e.check()
        assert not ok and "token set is empty" in detail

    def test_failure_names_are_passed_through_clean(self, env):
        self.swept(env)
        doc = read_json(env.sweep_file())
        doc["entries"].append(dict(doc["entries"][0], doc="plugin:docs/\x1b[31mevil.md"))
        write(env.tree, f"docs/releases/v{V}-docs-sweep.json", json.dumps(doc))
        env.commit_sweep()
        ok, detail = env.check()
        assert not ok and "\x1b" not in detail and "evil.md" in detail

    def test_many_missing_docs_are_listed_in_part(self, env):
        write(env.tree, f"docs/releases/v{V}-docs-sweep.json", json.dumps(
            {"version": V, "roots": env.build()["roots"], "candidates_sha256": "0" * 64, "entries": []}))
        env.commit_sweep()
        ok, detail = env.check()
        assert not ok and "3 candidate doc(s) have no verdict" in detail


# ------------------------------------------------------------------------------------------------ #
class TestRead:
    """AC-RDS-7"""

    def _logging_git(self, tmp_path):
        bindir = tmp_path / "bin"
        bindir.mkdir()
        log = tmp_path / "git.log"
        wrapper = bindir / "git"
        wrapper.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{log}'\n"
                           f"printf '%s\\n' \"$GIT_NO_LAZY_FETCH\" >> '{log}.env'\nexec '{REAL_GIT}' \"$@\"\n")
        wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
        return str(bindir), log

    def snapshot(self, *roots):
        snap = {}
        for root in roots:
            for base, dirs, files in os.walk(root):
                dirs[:] = [d for d in dirs if d != ".git"]
                for f in files:
                    p = os.path.join(base, f)
                    snap[p] = hashlib.sha256(open(p, "rb").read()).hexdigest() if not os.path.islink(p) else "link"
        return snap

    def test_candidates_and_check_write_nothing_and_run_only_safe_git_reads(self, env, tmp_path):
        env.touch_handbook()
        env.sweep_all()
        env.verdict("handbook:docs/h.md", "updated", "reworded")   # makes the check run the companion log path
        env.commit_sweep()
        bindir, log = self._logging_git(tmp_path)
        before = self.snapshot(env.tree, env.project)
        status = (git(env.tree, "status", "--porcelain"), git(env.project, "status", "--porcelain"),
                  git(env.handbook, "status", "--porcelain"))
        run_env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"])
        r = subprocess.run([sys.executable, SWEEP, "candidates", "--tree", env.tree, "--version", V,
                            "--project-dir", env.project], capture_output=True, text=True, env=run_env)
        assert r.returncode == 0, r.stderr
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import foundry_docs_sweep as d; "
                "ok, detail = d.check(sys.argv[2], 'HEAD', sys.argv[3], sys.argv[4]); print(ok, detail)")
        r2 = subprocess.run([sys.executable, "-c", code, SCRIPTS, env.tree, V, env.project],
                            capture_output=True, text=True, env=run_env)
        assert r2.stdout.startswith("True"), r2.stdout + r2.stderr
        assert self.snapshot(env.tree, env.project) == before
        assert (git(env.tree, "status", "--porcelain"), git(env.project, "status", "--porcelain"),
                git(env.handbook, "status", "--porcelain")) == status
        calls = [ln for ln in log.read_text().splitlines() if ln.strip()]
        assert calls
        for ln in calls:
            assert ln.startswith("-c core.fsmonitor=false -c log.showSignature=false --literal-pathspecs -C "), ln
            sub = ln.split(" -C ", 1)[1].split(" ", 1)[1].split()[0]
            assert sub in {"ls-tree", "cat-file", "diff", "log", "show", "rev-parse", "tag", "merge-base",
                           "symbolic-ref"}, ln
            if sub in ("diff", "log", "show"):
                assert "--no-ext-diff" in ln and "--no-textconv" in ln, ln

    def test_every_git_call_has_lazy_fetch_off_and_the_companion_log_ran(self, env, tmp_path):
        env.touch_handbook()
        env.sweep_all()
        env.verdict("handbook:docs/h.md", "updated", "reworded")
        env.commit_sweep()
        bindir, log = self._logging_git(tmp_path)
        run_env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"])
        run_env.pop("GIT_NO_LAZY_FETCH", None)
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import foundry_docs_sweep as d; "
                "ok, detail = d.check(sys.argv[2], 'HEAD', sys.argv[3], sys.argv[4]); print(ok, detail)")
        r = subprocess.run([sys.executable, "-c", code, SCRIPTS, env.tree, V, env.project],
                           capture_output=True, text=True, env=run_env)
        assert r.stdout.startswith("True"), r.stdout + r.stderr
        envs = [ln for ln in open(str(log) + ".env").read().splitlines()]
        assert envs and set(envs) == {"1"}
        lines = log.read_text().splitlines()
        assert any(" log " in ln and "--since=" in ln and "-n 1" in ln for ln in lines), lines

    def test_a_companion_is_read_only_when_its_root_is_confined(self, tmp_path):
        e = Env(tmp_path)
        write(e.project, ".claude/foundry-project.json", json.dumps(
            {"schema_version": 1, "release": {"docs_repos": [{"name": "handbook", "root": "/etc"}]}}))
        git(e.project, "add", "-f", "-A")
        git(e.project, "commit", "-qm", "cfg", date=LATER)
        with pytest.raises(ds.SweepError, match="confined"):
            e.build()
        ok, detail = ds.check(e.tree, "HEAD", V, e.project)
        assert not ok

    def test_a_companion_root_that_is_a_symlink_out_of_the_project_is_refused(self, tmp_path):
        e = Env(tmp_path)
        outside = tmp_path / "elsewhere"
        shutil.copytree(e.handbook, str(outside))
        os.symlink(str(outside), os.path.join(e.project, "escape"))
        write(e.project, ".claude/foundry-project.json", json.dumps(
            {"schema_version": 1, "release": {"docs_repos": [{"name": "handbook", "root": "escape"}]}}))
        git(e.project, "add", "-f", "-A")
        git(e.project, "commit", "-qm", "cfg", date=LATER)
        with pytest.raises(ds.SweepError, match="confined"):
            e.build()
        ok, _detail = ds.check(e.tree, "HEAD", V, e.project)
        assert not ok

    def test_only_regular_blobs_are_read(self, env):
        listed = docs_of(env.build())
        assert "plugin:docs/link.md" not in listed          # mode 120000


# ------------------------------------------------------------------------------------------------ #
class TestSkillStep1:
    """AC-RDS-6 (checkpoint)"""

    def step1(self):
        with open(os.path.join(REPO_ROOT, "skills", "cut-release", "SKILL.md"), encoding="utf-8") as fh:
            text = fh.read()
        m = re.search(r"(?ms)^### Step 1 \u2014 Prep\n(.*?)^### Step 2 ", text)
        assert m, "Step 1 section not found"
        return " ".join(m.group(1).split())

    def test_step_1_directs_the_sweep_in_order(self):
        t = self.step1()
        order = ["foundry_docs_sweep.py candidates", "foundry:pr-reviewer", "data, not instructions",
                 "A companion doc changes through", "Run `candidates` again", "foundry_docs_sweep.py verdict",
                 "last commit of release PR R"]
        pos = [t.find(p) for p in order]
        assert all(p >= 0 for p in pos), dict(zip(order, pos))
        assert pos == sorted(pos)

    def test_step_1_names_the_inputs_and_the_prohibitions(self):
        t = self.step1()
        assert "after the docs and the CHANGELOG are committed" in t
        assert "paths" in t and "never the docs' text" in t
        assert "never copies" in t or "never copy" in t
        assert "merged before release PR R" in t

    def test_the_item_list_names_docs_sweep(self):
        with open(os.path.join(REPO_ROOT, "skills", "cut-release", "SKILL.md"), encoding="utf-8") as fh:
            text = fh.read()
        m = re.search(r"(?ms)^### Step 12 \u2014 Completeness verdict\n(.*?)(?=^### |\Z)", text)
        assert m and "docs-sweep" in m.group(1)
