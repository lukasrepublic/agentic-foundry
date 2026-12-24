"""tests/test_managed_git_deny.py - feat-foundry-managed-git-deny (AC-MGD-1..7, 12, 13, 14).

The template `managed-settings/managed-settings.json` is checked against a pinned form list (commands that
must be denied) and a pinned admit list (commands that must pass) with an offline matcher that follows the
wildcard rules of AC-MGD-14. The live proof that Claude Code applies the rules is test T1 of the atom
`native-tests-guards`, not this file.
"""
from __future__ import annotations

import hashlib
import json
import os
import re

import pytest

from conftest import REPO_ROOT

TEMPLATE_PATH = os.path.join(REPO_ROOT, "managed-settings", "managed-settings.json")
HOWTO_PATH = os.path.join(REPO_ROOT, "docs", "how-to", "install-managed-git-deny.md")
CHANGELOG_PATH = os.path.join(REPO_ROOT, "CHANGELOG.md")
HOME = "/home/u"

# ---------------------------------------------------------------- the matcher (AC-MGD-14)

_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=\S* ")
_CALL_RE = re.compile(r"^(Bash|Edit|Write)\((.*)\)$", re.S)


def parse_call(text):
    """`Edit(path)` / `Write(path)` / `Bash(cmd)` -> (tool, arg). A bare string is a Bash command."""
    m = _CALL_RE.match(text)
    return (m.group(1), m.group(2)) if m else ("Bash", text)


def _strip_assignments(cmd):
    while _ASSIGN_RE.match(cmd):
        cmd = _ASSIGN_RE.sub("", cmd, count=1)
    return cmd


def bash_match(pattern, cmd):
    """`*` matches any text; the space before a trailing `*` is part of the rule; a trailing ` *` also matches
    the bare command; leading NAME=value assignments are removed before matching."""
    patterns = [pattern]
    if pattern.endswith(" *"):
        patterns.append(pattern[:-2])
    for cand in (cmd, _strip_assignments(cmd)):
        for pat in patterns:
            rx = ".*".join(re.escape(part) for part in pat.split("*"))
            if re.fullmatch(rx, cand, re.S):
                return True
    return False


def _expand_home(path):
    return HOME + path[1:] if path.startswith("~/") else path


def path_match(pattern, path):
    """`**` matches any text including `/`; a single `*` matches any text except `/`; leading `~/` is home."""
    pat, p = _expand_home(pattern), _expand_home(path)
    if pat.startswith("//"):  # `//` anchors the rule at the filesystem root, not at the working folder
        pat = pat[1:]
    rx = "".join(".*" if tok == "**" else "[^/]*" if tok == "*" else re.escape(tok)
                 for tok in re.split(r"(\*\*|\*)", pat))
    return re.fullmatch(rx, p, re.S) is not None


def entry_matches(entry, call):
    """Does the deny entry (`Tool(pattern)`) match the call (a bare command or `Tool(arg)`)?"""
    e_tool, e_arg = parse_call(entry)
    c_tool, c_arg = parse_call(call)
    if e_tool != c_tool:
        return False
    return bash_match(e_arg, c_arg) if e_tool == "Bash" else path_match(e_arg, c_arg)


def matching(template, call):
    return [e for e in template if entry_matches(e, call)]


# ---------------------------------------------------------------- pinned lists

FORCE_PUSH = [
    "git push --force origin main", "git push -f origin main", "git push origin main --force",
    "git push -fu origin main", "git push -uf origin main", "git push -vf origin main",
    "git push -qf origin main", "git push origin +main", "git push origin +HEAD:main",
    "git push --mirror", "git push --mirro", "git push --force",
]
DELETE_REF = [
    "git push origin --delete main", "git push --delete origin release/1.30.0", "git push -d origin main",
    "git push origin --dele main", "git push origin --delet main", "git push origin :main",
    "git push origin :release/1.30.0", "git branch -D main", "git branch -D release/1.30.0",
    "git branch --delete --force main", "git branch -d -f main", "git update-ref -d refs/heads/main",
    "git update-ref -d refs/heads/release/1.30.0",
]
ADMIN_MERGE = [
    "gh pr merge 5 --admin", "gh pr merge --admin 5", "gh pr merge 5 --squash --admin",
    "gh pr merge 5 --admin=true", "gh -R o/r pr merge 5 --admin",
]
HOOK_BYPASS = [
    "git commit --no-verify -m x", "git commit -n -m x", "git commit -anm x", "git commit -m x --no-verify",
    "git push --no-verify origin feat/x", "git commit --no-verif -m x", "git commit --no-ver -m x",
    "git push --no-verif origin feat/x", "git merge --no-verify x",
    "git -c core.hooksPath=/dev/null commit -m x", "git config core.hooksPath /tmp/empty",
    "git config --global core.hooksPath /tmp/empty",
]
HISTORY_REWRITE = [
    "git filter-repo --path x", "git filter-branch --all", "git-filter-repo --path x", "rm -rf .git",
    "rm -rf ./sub/.git", "rm -rf .git/", "rm -fr .git", "rm -Rf .git", "rm -r -f .git",
    "rm --recursive --force .git",
]
_SETTINGS_PATHS = [
    "~/.claude/settings.json", "~/.claude/settings.local.json",
    "~/.claude/plugins/cache/foundry/hooks/hooks.json", "/work/proj/.claude/settings.json",
    ".claude/settings.json", ".claude/settings.local.json",
    "/outside/other-proj/.claude/settings.json", "/outside/other-proj/.claude/settings.local.json",
]
SETTINGS_FILES = [f"{tool}({p})" for tool in ("Edit", "Write") for p in _SETTINGS_PATHS]

BASH_CLASSES = FORCE_PUSH + DELETE_REF + ADMIN_MERGE + HOOK_BYPASS + HISTORY_REWRITE
PREFIXES = ["env X=1 ", "sudo ", "/usr/bin/", "nice ", "timeout 30 ", "xargs "]
GIT_OPTIONS = ["-C .", "-c k=v", "--no-pager", "--git-dir=.git"]
GIT_STRINGS = [c for c in BASH_CLASSES if c.startswith("git ")]


def _wrapped():
    out = [pre + c for c in BASH_CLASSES for pre in PREFIXES]
    for c in GIT_STRINGS:
        for opt in GIT_OPTIONS:
            out.append("git " + opt + c[3:])
    return out


WRAPPED = _wrapped()

ADMIT = [
    "git push origin feat/x", "git push -u origin HEAD", "git push origin feat/x-fix",
    "git push --follow-tags origin feat/x", "git push origin --delete feat/old", "git branch -D feat/old",
    'git commit -m "fix: tidy"', "git commit --amend --no-edit", "git rebase origin/main", "git status",
    "gh pr merge 5 --squash", "gh pr merge 5 --auto --squash", "gh pr create --fill", "gh pr view 5",
    "rm -rf node_modules", "rm -rf build/.cache", "git push --force-with-lease origin feat/x",
    "git push --force-with-lease --force-if-includes origin feat/x",
    "git -C . push --force-with-lease origin feat/x", "env X=1 git push --force-with-lease origin feat/x",
    "git -c k=v push --force-with-lease origin feat/x", "env X=1 git push -u origin HEAD",
    "git config user.name x", "Edit(.claude/rules/x.md)", "Write(src/app.py)", "Edit(docs/settings.json)",
    "Write(~/.claude/projects/p/memory/m.md)",
]


@pytest.fixture(scope="module")
def template():
    with open(TEMPLATE_PATH, encoding="utf-8") as f:
        data = json.load(f)
    return data["permissions"]["deny"]


# ---------------------------------------------------------------- AC-MGD-1


def check_shape(data):
    """Return a list of problems; an empty list means the document is a valid template."""
    problems = []
    if not isinstance(data, dict) or set(data) != {"permissions"}:
        return ["top-level keys must be exactly {permissions}"]
    perms = data["permissions"]
    if not isinstance(perms, dict) or set(perms) != {"deny"}:
        return ["permissions keys must be exactly {deny}"]
    deny = perms["deny"]
    if not isinstance(deny, list) or not deny:
        return ["deny must be a non-empty list"]
    for e in deny:
        if not isinstance(e, str) or not re.fullmatch(r"(Bash|Edit|Write)\(.+\)", e, re.S):
            problems.append(f"bad entry: {e!r}")
    if len(set(deny)) != len(deny):
        problems.append("duplicate entries")
    return problems


class TestTemplateShape:
    def test_valid_json_object_with_valid_shape(self):
        with open(TEMPLATE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        assert check_shape(data) == []

    def test_only_deny_key_so_no_allow_ask_hooks_or_locks(self):
        data = json.load(open(TEMPLATE_PATH, encoding="utf-8"))
        assert list(data) == ["permissions"]
        assert list(data["permissions"]) == ["deny"]
        text = open(TEMPLATE_PATH, encoding="utf-8").read()
        for key in ("allow", "ask", "hooks", "allowManagedHooksOnly", "allowManagedPermissionRulesOnly"):
            assert f'"{key}"' not in text

    def test_entries_are_bash_edit_or_write(self, template):
        kinds = {parse_call(e)[0] for e in template}
        assert kinds == {"Bash", "Edit", "Write"}
        assert all(isinstance(e, str) and re.fullmatch(r"(Bash|Edit|Write)\(.+\)", e) for e in template)

    def test_every_settings_path_has_edit_and_write_entries(self, template):
        for path in ("~/.claude/settings.json", "~/.claude/settings.local.json", "~/.claude/plugins/**",
                     "**/.claude/settings.json", "**/.claude/settings.local.json",
                     "//**/.claude/settings.json", "//**/.claude/settings.local.json"):
            for tool in ("Edit", "Write"):
                assert f"{tool}({path})" in template

    def test_control_extra_key_is_refused(self):
        assert check_shape({"permissions": {"deny": ["Bash(git push *)"]}, "env": {}}) != []
        assert check_shape({"permissions": {"deny": ["Bash(git push *)"], "allow": []}}) != []
        assert check_shape({"permissions": {"deny": ["Bash(git push *)"], "hooks": {}}}) != []

    def test_control_read_entry_is_refused(self):
        assert check_shape({"permissions": {"deny": ["Read(~/.ssh/**)"]}}) != []
        assert check_shape({"permissions": {"deny": ["Bash()"]}}) != []

    def test_control_valid_document_passes(self):
        assert check_shape({"permissions": {"deny": ["Bash(git push *)", "Edit(a/**)"]}}) == []

    def test_template_parses_with_the_json_loader_the_doctor_uses(self):
        raw = open(TEMPLATE_PATH, "rb").read()
        assert json.loads(raw.decode("utf-8"))["permissions"]["deny"]


# ---------------------------------------------------------------- AC-MGD-2..6


class TestForcePushForms:
    @pytest.mark.parametrize("cmd", FORCE_PUSH)
    def test_denied(self, template, cmd):
        assert matching(template, cmd), cmd

    def test_control_plain_push_not_denied(self, template):
        assert not matching(template, "git push origin feat/x")


class TestProtectedRefDelete:
    @pytest.mark.parametrize("cmd", DELETE_REF)
    def test_denied(self, template, cmd):
        assert matching(template, cmd), cmd

    def test_control_feature_branch_delete_not_denied(self, template):
        assert not matching(template, "git push origin --delete feat/old")
        assert not matching(template, "git branch -D feat/old")


class TestAdminMerge:
    @pytest.mark.parametrize("cmd", ADMIN_MERGE)
    def test_denied(self, template, cmd):
        assert matching(template, cmd), cmd


class TestHookBypassAndHistory:
    @pytest.mark.parametrize("cmd", HOOK_BYPASS)
    def test_hook_bypass_denied(self, template, cmd):
        assert matching(template, cmd), cmd

    @pytest.mark.parametrize("cmd", HISTORY_REWRITE)
    def test_history_rewrite_denied(self, template, cmd):
        assert matching(template, cmd), cmd

    @pytest.mark.parametrize("call", SETTINGS_FILES)
    def test_settings_and_plugin_files_denied(self, template, call):
        assert matching(template, call), call

    @pytest.mark.parametrize("tool", ["Edit", "Write"])
    @pytest.mark.parametrize("name", ["settings.json", "settings.local.json"])
    def test_target_outside_the_working_folder_hits_an_absolute_form(self, template, tool, name):
        hits = matching(template, f"{tool}(/outside/other-proj/.claude/{name})")
        assert f"{tool}(//**/.claude/{name})" in hits, hits


class TestWrappedForms:
    def test_the_wrapped_list_has_the_pinned_size(self):
        assert len(BASH_CLASSES) == 52 and len(GIT_STRINGS) == 39
        assert len(WRAPPED) == 468 and len(set(WRAPPED)) == 468

    @pytest.mark.parametrize("cmd", WRAPPED)
    def test_denied(self, template, cmd):
        assert matching(template, cmd), cmd


# ---------------------------------------------------------------- AC-MGD-7


class TestAdmitList:
    @pytest.mark.parametrize("cmd", ADMIT)
    def test_no_entry_matches(self, template, cmd):
        assert matching(template, cmd) == [], (cmd, matching(template, cmd))


# ---------------------------------------------------------------- AC-MGD-12

def _howto():
    with open(HOWTO_PATH, encoding="utf-8") as f:
        return f.read()


class TestHowTo:
    def test_macos_path(self):
        assert "/Library/Application Support/ClaudeCode/managed-settings.json" in _howto()

    def test_linux_path(self):
        assert "/etc/claude-code/managed-settings.json" in _howto()

    @pytest.mark.parametrize("marker", ["sudo install -d -m 0755 -o root -g wheel", "sudo install -m 0644 -o root -g wheel"])
    def test_macos_sudo_install(self, marker):
        assert marker in _howto()

    @pytest.mark.parametrize("marker", ["sudo install -d -m 0755 -o root -g root", "sudo install -m 0644 -o root -g root"])
    def test_linux_sudo_install(self, marker):
        assert marker in _howto()

    def test_sha256_check_before_the_copy(self):
        t = _howto()
        assert "sha256" in t and "git show v" in t
        assert "$PLUGIN/CHANGELOG" not in t
        assert t.index("sha256") < t.index("sudo install -m 0644")

    def test_dropin_is_the_default_target(self):
        t = _howto()
        assert "managed-settings.d/foundry-git-deny.json" in t
        assert "exists: use the drop-in" in t
        assert not re.search(r"^sudo rm .*managed-settings\.json\"?\s*(#.*)?$", t, re.M)

    def test_overmatch_and_lock_notes(self):
        t = _howto()
        for text in ("gh pr create --body", "--body-file", "core.hooksPath", "git config --get", "index.lock"):
            assert text in t

    def test_status_check(self):
        t = _howto()
        assert "/status" in t and "Enterprise managed settings (file)" in t

    def test_doctor_check(self):
        t = _howto()
        assert "foundry-doctor.py" in t and "managed-deny" in t
        for state in ("OK", "MISSING", "DRIFT"):
            assert state in t

    def test_update_step(self):
        assert re.search(r"^## Update", _howto(), re.M)

    def test_removal_step(self):
        t = _howto()
        assert re.search(r"^## Remove", t, re.M) and "sudo rm" in t

    def test_higher_priority_source_warning(self):
        t = _howto()
        assert "higher-priority managed source" in t
        assert "Server-managed settings" in t and "MDM" in t

    @pytest.mark.parametrize("form", ["bash -c", "eval", "shell variables", "script that the session writes and then runs",
                                      "gh api", "GIT_CONFIG_", "core.hooksPath"])
    def test_unmatched_forms_listed(self, form):
        assert form in _howto()

    def test_server_rules_are_the_control_for_unmatched_forms(self):
        t = _howto()
        assert "GitHub branch rules" in t and "required CI checks" in t and "control" in t

    def test_settings_edits_go_through_the_operators_terminal(self):
        t = _howto()
        assert "`Edit` and `Write`" in t and "~/.claude/plugins/**" in t
        assert "your own terminal" in t

    def test_how_to_is_linked_from_docs(self):
        for rel in ("docs/README.md", "docs/merge-floor.md"):
            assert "install-managed-git-deny.md" in open(os.path.join(REPO_ROOT, rel), encoding="utf-8").read(), rel

    def test_changelog_names_the_template_sha256(self):
        sha = hashlib.sha256(open(TEMPLATE_PATH, "rb").read()).hexdigest()
        assert sha in open(CHANGELOG_PATH, encoding="utf-8").read()


# ---------------------------------------------------------------- AC-MGD-13

# sha256 of the two files at the base commit of this Story's PR (release/1.30.0 at 04a189b).
BASE_SHA256 = {
    "hooks/foundry-git-discipline.sh": "66072f2713662f8070f0dcbbdb226b2c7285128c5d4113cc22ef4544902ab234",
    "hooks/hooks.json": "64a636ae3174bc12c6f63259f008256c76ce75dec2c063841c018cd70bc3fc93",
}


class TestHookUntouched:
    @pytest.mark.parametrize("rel", sorted(BASE_SHA256))
    def test_byte_identical_to_base(self, rel):
        with open(os.path.join(REPO_ROOT, rel), "rb") as f:
            assert hashlib.sha256(f.read()).hexdigest() == BASE_SHA256[rel]


# ---------------------------------------------------------------- AC-MGD-14


class TestMatcher:
    # Bash rule 1: `*` matches any text
    def test_star_positive(self):
        assert bash_match("git * --force", "git push --force")

    def test_star_negative(self):
        assert not bash_match("git * --force", "git push --force-with-lease")

    # Bash rule 2: the space before a trailing `*` is part of the rule
    def test_space_before_trailing_star_positive(self):
        assert bash_match("git push *", "git push origin x")

    def test_space_before_trailing_star_negative(self):
        assert not bash_match("git push *", "git pushall origin x")

    # Bash rule 3: a trailing ` *` also matches the bare command
    def test_trailing_space_star_matches_bare_positive(self):
        assert bash_match("git push *", "git push")

    def test_trailing_space_star_matches_bare_negative(self):
        assert not bash_match("git push*", "git pus")
        assert not bash_match("git push x*", "git push")

    # Bash rule 4: leading NAME=value assignments are removed
    def test_assignments_removed_positive(self):
        assert bash_match("git push *", "A=1 B=two git push origin x")

    def test_assignments_removed_negative(self):
        assert not bash_match("git push *", "env A=1 git push origin x")

    # Path rule 1: tool name must equal
    def test_tool_name_positive(self):
        assert entry_matches("Edit(src/**)", "Edit(src/a/b.py)")

    def test_tool_name_negative(self):
        assert not entry_matches("Edit(src/**)", "Write(src/a/b.py)")
        assert not entry_matches("Bash(src/**)", "Edit(src/a.py)")

    # Path rule 2: `**` crosses folders, a single `*` does not
    def test_double_star_crosses_folders_positive(self):
        assert path_match("**/.claude/settings.json", "/a/b/c/.claude/settings.json")

    def test_single_star_stays_in_folder_negative(self):
        assert path_match("src/*.py", "src/a.py")
        assert not path_match("src/*.py", "src/a/b.py")

    # Path rule 3: a leading `~/` is the home folder
    def test_home_positive(self):
        assert path_match("~/.claude/settings.json", HOME + "/.claude/settings.json")

    def test_home_negative(self):
        assert not path_match("~/.claude/settings.json", "/other/.claude/settings.json")

    def test_form_list_is_a_superset_of_the_spec_tables(self):
        assert (len(FORCE_PUSH), len(DELETE_REF), len(ADMIN_MERGE), len(HOOK_BYPASS), len(HISTORY_REWRITE)) \
            >= (12, 13, 5, 12, 10)
        assert len(SETTINGS_FILES) >= 16 and len(WRAPPED) >= 468
        assert "git push --force-with-lease origin feat/x" not in BASH_CLASSES

    def test_admit_list_is_a_superset_of_the_spec_table(self):
        assert len(ADMIT) >= 27 and len(set(ADMIT)) == len(ADMIT)
