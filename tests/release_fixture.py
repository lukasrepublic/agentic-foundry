"""Offline fixtures for the release-completeness tests (feat-foundry-release-completeness).

Real git repositories (a bare `origin`, a release tree, a project dir, a companion docs repo) plus a fake
`gh`, a fake `npm` and a logging `git` wrapper that sit first on PATH. The fakes answer from files in a
state dir and append each call's argv to a log, so a test can prove that every call is a read.
"""
import json
import os
import shutil
import stat
import subprocess
import sys

REAL_GIT = shutil.which("git")
REPO = "o/n"

_FAKE_GH = r'''#!__PY__
import json, os, subprocess, sys
state = os.environ["FX_STATE"]
argv = sys.argv[1:]
with open(os.path.join(state, "gh.log"), "a") as fh:
    fh.write(json.dumps(argv) + "\n")
if os.path.exists(os.path.join(state, "gh.fail")):
    msg = open(os.path.join(state, "gh.fail")).read()
    sys.stderr.write((msg if msg != "1" else "boom: gh exploded") + "\n")
    sys.exit(1)
cfg = json.load(open(os.path.join(state, "gh.json")))
origin = cfg["origin"]


def git(*a):
    return subprocess.run(["__GIT__", "-C", origin, *a], capture_output=True, text=True)


def not_found():
    sys.stderr.write("gh: Not Found (HTTP 404)\n")
    sys.exit(1)


if argv[0] == "api":
    path = argv[-1]
    rest = path.split("/", 3)[3] if path.startswith("repos/") else path
    if rest.startswith("contents/"):
        p, _, q = rest[len("contents/"):].partition("?ref=")
        from urllib.parse import unquote
        r = git("show", q + ":" + unquote(p))
        if r.returncode != 0:
            not_found()
        sys.stdout.write(r.stdout)
        sys.exit(0)
    if rest.startswith("commits/"):
        sha = rest[len("commits/"):]
        r = git("rev-list", "--parents", "-n", "1", sha)
        if r.returncode != 0:
            not_found()
        parts = r.stdout.split()
        print(json.dumps({"sha": parts[0], "parents": [{"sha": p} for p in parts[1:]]}))
        sys.exit(0)
    if rest == "releases/latest":
        if not cfg.get("latest"):
            not_found()
        print(json.dumps({"tag_name": cfg["latest"]}))
        sys.exit(0)
    not_found()
if argv[:2] == ["release", "view"]:
    rel = cfg.get("releases", {}).get(argv[2])
    if rel is None:
        sys.stderr.write("release not found\n")
        sys.exit(1)
    print(json.dumps(rel))
    sys.exit(0)
if argv[:2] == ["pr", "list"]:
    print(json.dumps(cfg.get("prs", [])))
    sys.exit(0)
if argv[:2] == ["run", "list"]:
    print(json.dumps(cfg.get("runs", [])))
    sys.exit(0)
if argv[:2] == ["release", "create"]:
    nf = argv[argv.index("--notes-file") + 1]
    open(os.path.join(state, "created-notes.md"), "w").write(open(nf).read())
    print("https://example.invalid/release")
    sys.exit(0)
sys.stderr.write("fake gh: unsupported call\n")
sys.exit(2)
'''

_FAKE_NPM = r'''#!__PY__
import json, os, sys
state = os.environ["FX_STATE"]
with open(os.path.join(state, "npm.log"), "a") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\n")
if os.path.exists(os.path.join(state, "npm.fail")):
    sys.stderr.write("npm error network down\n")
    sys.exit(1)
have = json.load(open(os.path.join(state, "npm.json")))
if sys.argv[1:2] == ["view"] and sys.argv[2] in have:
    print(have[sys.argv[2]])
    sys.exit(0)
sys.stderr.write("npm error code E404\n")
sys.exit(1)
'''

_FAKE_GIT = r'''#!/bin/sh
printf '%s\n' "$*" >> "$FX_STATE/git.log"
exec __GIT__ "$@"
'''


def _exe(path, text):
    with open(path, "w") as fh:
        fh.write(text.replace("__PY__", sys.executable).replace("__GIT__", REAL_GIT))
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


def git(cwd, *args, date=None, check=True):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    env.pop("GIT_DIR", None)
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    r = subprocess.run([REAL_GIT, "-C", str(cwd), *args], capture_output=True, text=True, env=env)
    if check and r.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {r.stderr}")
    return r.stdout.strip()


def write(root, rel, text):
    p = os.path.join(str(root), rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)


def mini_repo(path, files, date="2026-01-01T00:00:00+0000"):
    os.makedirs(str(path), exist_ok=True)
    git(path, "init", "-q", "-b", "main")
    for rel, text in files.items():
        write(path, rel, text)
    git(path, "add", "-A")
    git(path, "commit", "-qm", "init", date=date)
    return str(path)


PREV_DATE = "2026-01-01T00:00:00+0000"
R_DATE = "2026-02-01T00:00:00+0000"
R2_DATE = "2026-02-02T00:00:00+0000"

DEFAULT_ENTRY = ("- **A change.** It changes the guide.\n"
                 "  Docs: docs/guide.md\n")
RETIRED = {"retired_verbs": {"names": [{"name": "old-verb", "use": "/foundry:new-verb", "removed_in": "1.0.0"}]}}


def manifests(plugin, mp, ref, sha):
    return {
        ".claude-plugin/plugin.json": json.dumps({"name": "foundry", "version": plugin}),
        ".claude-plugin/marketplace.json": json.dumps({"name": "m", "plugins": [
            {"name": "foundry", "version": mp, "source": {"source": "github", "ref": ref, "sha": sha}}]}),
    }


class Fx:
    """One release fixture. `stage` names the state the fixture is built into (see STAGES)."""

    STAGES = ("PREP", "AWAIT-RELEASE-PR", "AWAIT-REPIN-PR", "AWAIT-TAG", "POST-TAG-DOCS-FAIL", "AWAIT-PUSH",
              "AWAIT-PUBLISH", "AWAIT-GITHUB-RELEASE", "AWAIT-COMPANION-DOCS", "COMPLETE")

    def __init__(self, tmp, version="1.28.0", prev="1.27.0"):
        self.root = str(tmp)
        self.version, self.prev, self.tag = version, prev, f"v{version}"
        self.first = False
        self.origin = os.path.join(self.root, "origin.git")
        self.tree = os.path.join(self.root, "tree")
        self.project = os.path.join(self.root, "project")
        self.bin = os.path.join(self.root, "bin")
        self.state = os.path.join(self.root, "state")
        self.handbook = os.path.join(self.project, "handbook")
        for d in (self.bin, self.state):
            os.makedirs(d)
        _exe(os.path.join(self.bin, "gh"), _FAKE_GH)
        _exe(os.path.join(self.bin, "npm"), _FAKE_NPM)
        _exe(os.path.join(self.bin, "git"), _FAKE_GIT)
        self.write_gh({})
        write(self.state, "npm.json", "{}")
        git(self.root, "init", "-q", "--bare", "-b", "main", self.origin)

    # -- environment for the script under test ----------------------------------------------- #
    def env(self, with_gh=True, extra=None):
        bindir = self.bin
        if not with_gh:
            bindir = os.path.join(self.root, "bin-nogh")
            os.makedirs(bindir, exist_ok=True)
            for name in ("npm", "git"):
                if not os.path.exists(os.path.join(bindir, name)):
                    shutil.copy(os.path.join(self.bin, name), os.path.join(bindir, name))
        path = bindir + os.pathsep + (os.environ.get("PATH", "") if with_gh else "/usr/bin:/bin")
        env = dict(os.environ, FX_STATE=self.state, PATH=path)
        env.pop("CLAUDE_CODE_SESSION_ID", None)
        env.update(extra or {})
        return env

    def log(self, name):
        p = os.path.join(self.state, name)
        if not os.path.exists(p):
            return []
        with open(p) as fh:
            return [ln.rstrip("\n") for ln in fh if ln.strip()]

    def gh_calls(self):
        return [json.loads(ln) for ln in self.log("gh.log")]

    def write_gh(self, cfg):
        base = {"origin": self.origin, "releases": {}, "latest": None, "prs": [], "runs": []}
        base.update(cfg)
        write(self.state, "gh.json", json.dumps(base))

    def gh_cfg(self):
        with open(os.path.join(self.state, "gh.json")) as fh:
            return json.load(fh)

    def set_gh(self, **kw):
        cfg = self.gh_cfg()
        cfg.update(kw)
        write(self.state, "gh.json", json.dumps(cfg))

    def set_npm(self, have):
        write(self.state, "npm.json", json.dumps(have))

    def flag(self, name, on=True, text="1"):
        p = os.path.join(self.state, name)
        if on:
            write(self.state, name, text)
        elif os.path.exists(p):
            os.remove(p)

    # -- tree content -------------------------------------------------------------------------- #
    def t(self, *args, **kw):
        return git(self.tree, *args, **kw)

    def files_c0(self, plugin=None, version=None):
        v = version or self.prev
        files = {
            "README.md": "readme\n",
            "docs/guide.md": "guide v1\n",
            "docs/untouched.md": "untouched\n",
            "skills/alpha/SKILL.md": "---\nname: alpha\n---\n",
            "cli/package.json": json.dumps({"name": "create-x", "version": "0.27.0"}),
            "cli-update/package.json": json.dumps({"name": "update-x", "version": "0.8.0"}),
            "cli/retired-artifacts.json": json.dumps(RETIRED),
            "CHANGELOG.md": f"# Changelog\n\n## v{v} \u2014 2026-01-01\n\n- **Old.**\n  Docs: none \u2014 fixture\n",
        }
        if self.first:
            files["CHANGELOG.md"] = "# Changelog\n"
        files.update(manifests(v, v, f"v{v}", "0" * 40))
        return files

    def init_tree(self):
        os.makedirs(self.tree)
        git(self.tree, "init", "-q", "-b", "main")
        git(self.tree, "remote", "add", "origin", self.origin)

    def commit_files(self, files, msg, date):
        for rel, text in files.items():
            write(self.tree, rel, text)
        self.t("add", "-A")
        self.t("commit", "-qm", msg, date=date)
        return self.t("rev-parse", "HEAD")

    def changelog(self, entries, version=None, prev=None):
        v, p = version or self.version, prev or self.prev
        older = "" if self.first else f"## v{p} \u2014 2026-01-01\n\n- **Old.**\n  Docs: none \u2014 fixture\n"
        return f"# Changelog\n\n## v{v} \u2014 2026-02-01\n\n### Added\n\n{entries}\n{older}"

    def build(self, stage, entries=DEFAULT_ENTRY, companion=False, first=False, extra_r=None, readme_r=None):
        """Build the fixture into `stage`. `entries` is the CHANGELOG body of the new section."""
        assert stage in self.STAGES
        self.first = first
        self.init_tree()
        c0 = self.commit_files(self.files_c0(), "c0", PREV_DATE)
        if not first:
            self.t("tag", "-a", f"v{self.prev}", "-m", "prev", c0, date=PREV_DATE)
        self.t("push", "-q", "origin", "main")
        if not first:
            self.t("push", "-q", "origin", f"v{self.prev}")
        self.init_project(companion)
        if stage == "PREP":
            return self
        v = self.version
        if companion is True:
            entries = entries.replace("Docs: docs/guide.md", "Docs: docs/guide.md, handbook:docs/releasing.md")
        r_files = {
            "docs/guide.md": "guide v2\n",
            "cli/package.json": json.dumps({"name": "create-x", "version": "0.28.0"}),
            "cli-update/package.json": json.dumps({"name": "update-x", "version": "0.9.0"}),
            "CHANGELOG.md": self.changelog(entries),
        }
        r_files.update(manifests(v, v, f"v{v}", "0" * 40))
        r_files.update(extra_r or {})
        if readme_r is not None:
            r_files["README.md"] = readme_r
        r = self.commit_files(r_files, "R", R_DATE)
        if stage == "AWAIT-RELEASE-PR":
            return self
        self.t("push", "-q", "origin", "main")
        if stage == "AWAIT-REPIN-PR":
            return self
        r2 = self.commit_files(manifests(v, v, f"v{v}", r), "R2", R2_DATE)
        if stage == "AWAIT-TAG":
            self.t("push", "-q", "origin", "main")
            return self
        self.t("tag", "-a", self.tag, "-m", f"agentic-foundry {self.tag}", date=R2_DATE)
        self.t("push", "-q", "origin", "main")
        if stage in ("POST-TAG-DOCS-FAIL", "AWAIT-PUSH"):
            return self
        self.t("push", "-q", "origin", self.tag)
        if stage == "AWAIT-PUBLISH":
            return self
        self.set_npm({"create-x@0.28.0": "0.28.0", "update-x@0.9.0": "0.9.0"})
        if stage == "AWAIT-GITHUB-RELEASE":
            return self
        self.publish_release()
        return self

    def release_notes(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
        import foundry_release_notes as rn
        return rn.release_notes(self.t("show", f"{self.tag}:CHANGELOG.md"), self.version)

    def publish_release(self, body=None, **over):
        rel = {"isDraft": False, "isPrerelease": False, "name": f"agentic-foundry {self.tag}",
               "tagName": self.tag, "body": self.release_notes() if body is None else body}
        rel.update(over)
        cfg = self.gh_cfg()
        cfg["releases"] = {self.tag: rel}
        cfg["latest"] = self.tag
        write(self.state, "gh.json", json.dumps(cfg))

    def tag_commit(self):
        return self.t("rev-parse", f"{self.tag}^{{commit}}")

    # -- project dir and companion repo ------------------------------------------------------- #
    def init_project(self, companion):
        os.makedirs(self.project)
        git(self.project, "init", "-q", "-b", "main")
        write(self.project, "ROADMAP.md", "roadmap\n")
        write(self.project, ".gitignore", "handbook/\n")
        git(self.project, "add", "-A")
        git(self.project, "commit", "-qm", "base", date="2025-12-30T00:00:00+0000")
        self.companion_cfg = None
        if companion:
            self.add_companion()
            self.set_project_config({
                "docs_repos": [{"name": "handbook", "root": "handbook"}],
                "workspace_mentions": [{"path": "ROADMAP.md", "pattern": "v{version} shipped"}]})
            write(self.project, "ROADMAP.md", f"roadmap\nv{self.version} shipped\n")
            git(self.project, "add", "-A")
            git(self.project, "commit", "-qm", "mention", date="2026-03-01T00:00:00+0000")

    def add_companion(self, doc_date="2026-02-15T00:00:00+0000"):
        mini_repo(self.handbook, {"docs/releasing.md": "x\n"}, date="2025-11-01T00:00:00+0000")
        write(self.handbook, "docs/releasing.md", "y\n")
        git(self.handbook, "add", "-A")
        git(self.handbook, "commit", "-qm", "doc", date=doc_date)
        git(self.handbook, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")

    def set_project_config(self, release, extra=None):
        doc = {"schema_version": 1, "release": release}
        doc.update(extra or {})
        write(self.project, ".claude/foundry-project.json", json.dumps(doc))
        git(self.project, "add", "-f", "-A")
        git(self.project, "commit", "-qm", "config", date="2026-01-15T00:00:00+0000")

    # -- running the script ------------------------------------------------------------------- #
    def run(self, *flags, version=None, with_gh=True, cwd=None, project=True, extra_env=None):
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts",
                              "foundry-cut-release.py")
        argv = [sys.executable, script, "--tree", self.tree, "--version", version or self.version]
        if project:
            argv += ["--project-dir", self.project]
        argv += ["--repo", REPO, *flags]
        return subprocess.run(argv, capture_output=True, text=True, env=self.env(with_gh, extra_env),
                              cwd=cwd or self.root, timeout=300)

    def next(self, **kw):
        r = self.run("--next", **kw)
        return r

    def phase(self):
        r = self.next()
        assert r.returncode == 0, r.stdout + r.stderr
        first = r.stdout.splitlines()[0]
        assert first.startswith("phase: "), r.stdout
        return first[len("phase: "):]

    def verify(self, *extra, **kw):
        return self.run("--verify-complete", *extra, **kw)

    def lines(self, r):
        return {ln.split(":", 1)[0].split(" ", 1)[1]: ln for ln in r.stdout.splitlines()
                if ln.split(" ", 1)[0] in ("PASS", "FAIL", "SKIPPED") and ":" in ln}
