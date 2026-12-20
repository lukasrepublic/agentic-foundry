#!/usr/bin/env python3
"""foundry_release_notes.py -- the ONLY code that finds a CHANGELOG section and builds release notes
(feat-foundry-release-completeness, AC-RCM-4/5/6).

Two readers use it and nothing else does this job: `scripts/foundry-cut-release.py` (the completeness
checks) and the `github-release` job of `.github/workflows/npm-publish.yml`.

Subcommands
  notes          print the release notes of `## vX.Y.Z` read from a git ref, to stdout or to a NEW file
                 under the system temp dir. Reads the repo, writes nothing else.
  github-release create the GitHub Release for a tag from the CHANGELOG section at that tag, or verify
                 that an existing release matches. Never edits, deletes or overwrites a release.

Python standard library only, so the workflow needs no `pip install`.
"""
import argparse
import difflib
import os
import re
import secrets
import subprocess
import sys
import tempfile

TAG_RE = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
VERSION_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
_REPO_RE = re.compile(r"[\w.-]+/[\w.-]+")

# Safe git: no fsmonitor hook, no pathspec magic, never a fetch / pull / write command.
GIT_BASE = ["git", "-c", "core.fsmonitor=false", "--literal-pathspecs"]
GH_TIMEOUT_S = 60
GIT_TIMEOUT_S = 60


class NotesError(Exception):
    """The notes cannot be built (no section, empty notes)."""


class ObserveError(Exception):
    """A read of live state failed (a tool is missing, timed out, or exited with an unexpected status)."""


# ------------------------------------------------------------------------------------------------ #
# the section and the notes (pure functions)
# ------------------------------------------------------------------------------------------------ #
def changelog_section_text(text, version):
    """The `## v<version>` block of a CHANGELOG: the heading line up to (not including) the next line that
    starts with `## `, or the end of the text. '' when there is no such heading."""
    m = re.search(rf"(?m)^##[ \t]+v{re.escape(version)}(?=[ \t\u2014]|$).*", text or "")
    if not m:
        return ""
    nxt = re.search(r"(?m)^## ", text[m.end():])
    return text[m.start():] if nxt is None else text[m.start():m.end() + nxt.start()]


def release_notes(text, version):
    """The section without its heading line, leading and trailing blank lines removed.
    Raises NotesError('no CHANGELOG section for vX.Y.Z') when the section is missing or empty."""
    section = changelog_section_text(text, version)
    lines = section.split("\n")[1:] if section else []
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    body = "\n".join(lines)
    if not section or not body.strip():
        raise NotesError(f"no CHANGELOG section for v{version}")
    return body


def normalize_body(s):
    return (s or "").replace("\r\n", "\n").rstrip()


def bodies_equal(a, b):
    """Equal after each CRLF becomes LF and trailing whitespace at the end of the whole text is removed."""
    return normalize_body(a) == normalize_body(b)


def _version_tuple(tag):
    if not TAG_RE.fullmatch(tag or ""):
        return None
    return tuple(int(p) for p in tag[1:].split("."))


def is_highest(version, tags):
    """True when no tag of the form vA.B.C in `tags` is higher than v<version>."""
    me = _version_tuple(f"v{version}")
    if me is None:
        return False
    return not any((t := _version_tuple(tag)) is not None and t > me for tag in tags)


# ------------------------------------------------------------------------------------------------ #
# git / gh readers
# ------------------------------------------------------------------------------------------------ #
def _git(tree, *args):
    try:
        r = subprocess.run([*GIT_BASE, "-C", tree, *args], capture_output=True, text=True,
                           timeout=GIT_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as e:
        raise ObserveError(f"git could not run: {type(e).__name__}")
    return r.returncode, (r.stdout or ""), (r.stderr or "")


def read_changelog(tree, ref):
    """CHANGELOG.md at a git ref, through `git show`."""
    if not ref or ref.startswith("-"):
        raise ObserveError(f"refusing ref {ref!r}")
    rc, out, err = _git(tree, "show", f"{ref}:CHANGELOG.md")
    if rc != 0:
        raise ObserveError(f"cannot read CHANGELOG.md at {ref}: {err.strip().splitlines()[:1]}")
    return out


def tag_conditions(tree, tag):
    """The three conditions of the inline step of the workflow job. Returns a list of failure strings;
    empty means every condition holds."""
    if not TAG_RE.fullmatch(tag or ""):
        return [f"tag name {tag!r} does not match ^v[0-9]+\\.[0-9]+\\.[0-9]+$"]
    fails = []
    rc, commit, _ = _git(tree, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}")
    commit = commit.strip()
    if rc != 0 or not commit:
        return [f"tag {tag} does not exist in this checkout"]
    rc, refs, _ = _git(tree, "for-each-ref", "--format=%(refname)",
                       "refs/remotes/origin/main", "refs/remotes/origin/release")
    if rc != 0:
        raise ObserveError("git for-each-ref failed")
    on_line = False
    for ref in refs.split():
        if ref != "refs/remotes/origin/main" and not ref.startswith("refs/remotes/origin/release/"):
            continue
        rc, _, _ = _git(tree, "merge-base", "--is-ancestor", commit, ref)
        if rc == 0:
            on_line = True
            break
        if rc != 1:
            raise ObserveError("git merge-base failed")
    if not on_line:
        fails.append(f"tag {tag} commit {commit[:12]} is not on origin/main or an origin/release/* branch")
    rc, pj, _ = _git(tree, "show", f"refs/tags/{tag}:.claude-plugin/plugin.json")
    version = None
    if rc == 0:
        try:
            import json
            version = json.loads(pj).get("version")
        except (ValueError, AttributeError):
            version = None
    if version != tag[1:]:
        fails.append(f"plugin.json version at {tag} is {version!r}, expected {tag[1:]!r}")
    return fails


def _gh(args):
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=GH_TIMEOUT_S)
    except FileNotFoundError:
        raise ObserveError("gh is not installed")
    except (OSError, subprocess.SubprocessError) as e:
        raise ObserveError(f"gh could not run: {type(e).__name__}")
    return r.returncode, (r.stdout or ""), (r.stderr or "")


def fetch_release(tag, repo=None):
    """The release for a tag as a dict, or None when none exists (`release not found`). Any other failure
    raises ObserveError."""
    import json
    args = ["release", "view", tag, "--json", "isDraft,isPrerelease,name,body,tagName"]
    if repo:
        args += ["--repo", repo]
    rc, out, err = _gh(args)
    if rc != 0:
        if "release not found" in err.lower():
            return None
        raise ObserveError(f"gh release view failed: {(err.strip().splitlines() or ['no output'])[0][:200]}")
    try:
        doc = json.loads(out)
    except ValueError:
        raise ObserveError("gh release view returned something that is not JSON")
    if not isinstance(doc, dict):
        raise ObserveError("gh release view returned something that is not an object")
    return doc


def local_tags(tree):
    rc, out, _ = _git(tree, "tag", "--list")
    if rc != 0:
        raise ObserveError("git tag --list failed")
    return out.split()


# ------------------------------------------------------------------------------------------------ #
# subcommands
# ------------------------------------------------------------------------------------------------ #
def _write_new_temp_file(path, text):
    """Write `text` to `path` only when its real path is under the real path of the system temp dir and
    the file does not exist yet. Returns None on success or a refusal string."""
    tmp_root = os.path.realpath(tempfile.gettempdir())
    parent = os.path.realpath(os.path.dirname(os.path.abspath(path)) or ".")
    target = os.path.join(parent, os.path.basename(path))
    try:
        inside = os.path.commonpath([tmp_root, parent]) == tmp_root
    except ValueError:
        inside = False
    if not inside or not os.path.basename(path):
        return f"--out must be under {tmp_root}"
    if os.path.lexists(target):
        return "--out exists already; refusing to overwrite"
    try:
        with open(target, "x", encoding="utf-8") as fh:
            fh.write(text + "\n")
    except OSError as e:
        return f"cannot write --out: {type(e).__name__}"
    return None


def cmd_notes(args):
    if not VERSION_RE.fullmatch(args.version):
        print(f"bad --version {args.version!r}", file=sys.stderr)
        return 2
    try:
        notes = release_notes(read_changelog(args.tree, args.ref), args.version)
    except NotesError as e:
        print(str(e), file=sys.stderr)
        return 2
    except ObserveError as e:
        print(f"could not read the CHANGELOG: {e}", file=sys.stderr)
        return 2
    if args.out is None:
        print(notes)
        return 0
    refusal = _write_new_temp_file(args.out, notes)
    if refusal:
        print(refusal, file=sys.stderr)
        return 2
    return 0


def _print_error_block(summary, body):
    """One ::error:: line, then the body between stop-commands tokens, so a line of the body can never be
    run as a workflow command."""
    token = secrets.token_hex(16)
    print(f"::error::{summary}")
    print(f"::stop-commands::{token}")
    print(body)
    print(f"::{token}::")


def cmd_github_release(args):
    version = args.version
    if not VERSION_RE.fullmatch(version):
        print(f"bad --version {version!r}", file=sys.stderr)
        return 2
    tag = f"v{version}"
    if args.repo is not None and not _REPO_RE.fullmatch(args.repo):
        print(f"bad --repo {args.repo!r}", file=sys.stderr)
        return 2
    try:
        fails = tag_conditions(args.tree, tag)
        if fails:
            for f in fails:
                print(f"::error::{f}")
            return 1
        notes = release_notes(read_changelog(args.tree, f"refs/tags/{tag}"), version)
        title = f"agentic-foundry {tag}"
        release = fetch_release(tag, args.repo)
        if release is None:
            latest = "true" if is_highest(version, local_tags(args.tree)) else "false"
            fd, notes_file = tempfile.mkstemp(prefix="release-notes-", suffix=".md")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(notes + "\n")
            cmd = ["release", "create", tag, "--verify-tag", "--title", title, "--notes-file", notes_file,
                   f"--latest={latest}"]
            if args.repo:
                cmd += ["--repo", args.repo]
            try:
                rc, out, err = _gh(cmd)
            finally:
                try:
                    os.unlink(notes_file)
                except OSError:
                    pass
            if rc != 0:
                print(f"::error::gh release create failed: {(err.strip().splitlines() or ['no output'])[0][:200]}")
                return 1
            print(f"created release {tag} (latest={latest})")
            return 0
    except NotesError as e:
        print(f"::error::{e}")
        return 1
    except ObserveError as e:
        print(f"::error::could not observe: {e}")
        return 1
    problems = []
    if release.get("isDraft"):
        problems.append("the release is a draft")
    if release.get("isPrerelease"):
        problems.append("the release is a prerelease")
    if release.get("name") != title:
        problems.append(f"the title is {release.get('name')!r}, expected {title!r}")
    body_ok = bodies_equal(release.get("body"), notes)
    if body_ok and not problems:
        print(f"release {tag} exists and matches the CHANGELOG; nothing to do")
        return 0
    diff = "\n".join(difflib.unified_diff(normalize_body(release.get("body")).split("\n"),
                                          normalize_body(notes).split("\n"),
                                          "release body", "CHANGELOG section", lineterm=""))
    fd, diff_file = tempfile.mkstemp(prefix="release-body-diff-", suffix=".diff")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(diff + "\n")
    if not body_ok:
        problems.append("the body differs from the CHANGELOG section")
    _print_error_block(f"release {tag} exists but does not match: {'; '.join(problems)} "
                       f"(diff written to {diff_file}; no command edits a release)", diff)
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="release notes from CHANGELOG.md; the GitHub Release job")
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("notes", help="print the release notes of a version")
    n.add_argument("--version", required=True)
    n.add_argument("--tree", default=".")
    n.add_argument("--ref", default="HEAD")
    n.add_argument("--out", default=None, help="a NEW file under the system temp dir")
    g = sub.add_parser("github-release", help="create or verify the GitHub Release for a tag")
    g.add_argument("--version", required=True)
    g.add_argument("--tree", default=".")
    g.add_argument("--repo", default=None, help="<owner>/<name> (default: gh decides from the checkout)")
    args = ap.parse_args(argv)
    return cmd_notes(args) if args.cmd == "notes" else cmd_github_release(args)


if __name__ == "__main__":
    sys.exit(main())
