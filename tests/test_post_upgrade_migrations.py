"""tests/test_post_upgrade_migrations.py -- AC-MIG-1..12 (charter-foundry-post-upgrade-migrations).

The selector `scripts/foundry-migrations.py` and the playbook `context/migrations/signing-model-to-ready.md`
are checked through their parsed fields and through the CLI in a throw-away git work tree.
"""
import json
import os
import re
import subprocess
import sys

import pytest
import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "scripts", "foundry-migrations.py")
MIG_DIR = os.path.join(REPO, "context", "migrations")
PLAYBOOK = os.path.join(MIG_DIR, "signing-model-to-ready.md")
SKILL = os.path.join(REPO, "skills", "post-upgrade", "SKILL.md")
sys.path.insert(0, os.path.join(REPO, "scripts"))

import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("foundry_migrations", SCRIPT)
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)

MARKER = "/foundry:authorize "  # matches pattern 1 of the shipped playbook


def _front(path):
    text = open(path, encoding="utf-8").read()
    m = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
    assert m, path
    return yaml.safe_load(m.group(1)), text


def _git(d, *args):
    subprocess.run(["git", "-C", str(d)] + list(args), check=True, capture_output=True)


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    c = tmp_path / "cfg"
    c.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(c))
    return c


def make_repo(tmp_path, files, name="ws"):
    d = tmp_path / name
    d.mkdir()
    _git(d, "init", "-q")
    for rel, body in files.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(body, bytes):
            p.write_bytes(body)
        else:
            p.write_text(body, encoding="utf-8")
    _git(d, "add", "-A")
    return d


def run(d, *extra, report=None):
    args = [sys.executable, SCRIPT, "list", "--project-dir", str(d)]
    if report is not None:
        args += ["--report", str(report)]
    return subprocess.run(args + list(extra), capture_output=True, text=True, env=os.environ.copy())


def write_report(path, frm, to):
    path.write_text(json.dumps({"from_plugin_version": frm, "to_plugin_version": to}), encoding="utf-8")
    return path


def lines(res):
    return [ln.split("\t") for ln in res.stdout.splitlines()]


# ------------------------------------------------------------------------- AC-MIG-1, AC-MIG-2

def test_every_shipped_playbook_has_valid_front_matter_and_sections():
    names = [n for n in os.listdir(MIG_DIR) if n.endswith(".md")]
    assert "signing-model-to-ready.md" in names
    for n in names:
        fm, text = _front(os.path.join(MIG_DIR, n))
        assert set(fm) == {"id", "title", "applies_below", "markers", "exclude"}
        assert fm["id"] == n[:-3]
        assert mig.parse_version(fm["applies_below"]) is not None
        assert fm["markers"] and all(re.compile(p, re.I) for p in fm["markers"])
        for e in fm["exclude"]:
            assert e.endswith("/") or "/" in e or "." in e
        heads = re.findall(r"^## (.+)$", text, re.M)
        for h in ("Facts", "Inventory", "Steps", "Do not touch", "Check"):
            assert h in heads, (n, h)
        check = text.split("\n## Check", 1)[1]
        assert "foundry-migrations.py" in check and "kept as history" in check and "defect" in check


def test_signing_playbook_contract():
    fm, text = _front(PLAYBOOK)
    assert fm["applies_below"] == "1.20.0"
    body = text
    for needle in ("CLAUDE.md", ".claude/rules/", "MEMORY.md", "WORKFLOW.md", "CONTRIBUTING.md",
                   "templates", "`//` comment keys", "foundry-infra", "run-state", "dependency-merged",
                   "spec_ref", "blocking: false", "migrations_applied", ".migration-backup"):
        assert needle in body, needle
    dnt = body.split("\n## Do not touch", 1)[1].split("\n## Check", 1)[0]
    for needle in ("acceptance-contract.yaml", "specs/", "Dated records", ".foundry/",
                   ".claude/foundry-operators.json", "permission rules", "Guard hooks"):
        assert needle in dnt, needle
    # the generic-text rule: no retired-framework token anywhere (built from parts so the CI guard
    # that greps the tree for it does not flag this test)
    token = "c" + "tx"
    assert not re.search(r"\b" + token + r"\b", body, re.I)


# ------------------------------------------------------------------------- AC-MIG-3 / 4 version trigger

@pytest.mark.parametrize("frm,to,hit", [
    ("1.18.5", "1.24.0", True),     # lower -> higher
    ("1.19.9", "1.20.0", True),     # to equal applies_below
    ("1.20.0", "1.24.0", False),    # from equal: not crossed
    ("1.21.0", "1.24.0", False),    # from higher
    ("1.18.5", "1.19.0", False),    # to below applies_below
    ("1.19.0-rc.1", "1.20.0-rc.1", False),   # to is a pre-release of applies_below: lower
    ("1.19.0", "1.20.0-rc.1", False),
    ("1.19.0", "1.20.1-rc.1", True),
])
def test_version_trigger(tmp_path, cfg, frm, to, hit):
    d = make_repo(tmp_path, {"README.md": "clean\n"})
    rep = write_report(tmp_path / "r.json", frm, to)
    res = run(d, report=rep)
    assert res.returncode == 0, res.stderr
    if hit:
        assert lines(res) == [["signing-model-to-ready", f"version {frm} -> {to}"]]
    else:
        assert lines(res) == []


@pytest.mark.parametrize("frm,to", [(None, "1.24.0"), ("1.18.5", None), ("v1.18", "1.24.0"), (7, "1.24.0")])
def test_null_or_unparseable_version_is_trigger_false_with_one_warning(tmp_path, cfg, frm, to):
    d = make_repo(tmp_path, {"README.md": "clean\n"})
    rep = write_report(tmp_path / "r.json", frm, to)
    res = run(d, report=rep)
    assert res.returncode == 0 and lines(res) == []
    assert res.stderr.count("warning") == 1


def test_missing_and_symlinked_report_count_as_no_report(tmp_path, cfg):
    d = make_repo(tmp_path, {"README.md": "clean\n"})
    res = run(d)  # default path, missing
    assert lines(res) == [] and res.stderr.count("warning") == 1
    real = write_report(tmp_path / "real.json", "1.18.5", "1.24.0")
    (d / ".foundry").mkdir()
    os.symlink(real, d / ".foundry" / "upgrade-report.json")
    res = run(d)
    assert lines(res) == []


def test_default_report_path_is_read(tmp_path, cfg):
    d = make_repo(tmp_path, {"README.md": "clean\n"})
    (d / ".foundry").mkdir()
    write_report(d / ".foundry" / "upgrade-report.json", "1.18.5", "1.24.0")
    assert lines(run(d)) == [["signing-model-to-ready", "version 1.18.5 -> 1.24.0"]]


def test_semver_order():
    k = mig.parse_version
    assert k("1.2.3-alpha") < k("1.2.3-alpha.1") < k("1.2.3-beta") < k("1.2.3-rc.1") < k("1.2.3")
    assert k("1.2.3-rc.2") < k("1.2.3-rc.10")
    assert k("1.9.0") < k("1.10.0")
    assert k("1.2") is None and k("x") is None and k(None) is None and k("1.2.3-") is None


# ------------------------------------------------------------------------- AC-MIG-3 marker trigger

def test_marker_in_tracked_file(tmp_path, cfg):
    d = make_repo(tmp_path, {"CLAUDE.md": f"run {MARKER}now\n", "a.md": "clean\n"})
    res = run(d, report=tmp_path / "none.json")
    assert lines(res) == [["signing-model-to-ready", "markers: 1 file(s)"]]


def test_marker_match_is_case_insensitive(tmp_path, cfg):
    d = make_repo(tmp_path, {"CLAUDE.md": "use /FOUNDRY:AUTHORIZE here\n"})
    assert len(lines(run(d, report=tmp_path / "none.json"))) == 1


def test_marker_in_excluded_path_does_not_trigger(tmp_path, cfg):
    d = make_repo(tmp_path, {"specs/x/feat.md": MARKER + "\n", ".foundry/l.md": MARKER + "\n",
                             "CHANGELOG.md": MARKER + "\n"})
    assert lines(run(d, report=tmp_path / "none.json")) == []


def test_marker_in_untracked_file_does_not_trigger(tmp_path, cfg):
    d = make_repo(tmp_path, {"a.md": "clean\n"})
    (d / "untracked.md").write_text(MARKER, encoding="utf-8")
    assert lines(run(d, report=tmp_path / "none.json")) == []


def test_exact_path_exclude_and_prefix_semantics():
    ex = ["docs/audits/", "CHANGELOG.md"]
    assert mig.excluded("docs/audits/a.md", ex) and mig.excluded("CHANGELOG.md", ex)
    assert not mig.excluded("docs/audits-x/a.md", ex) and not mig.excluded("sub/CHANGELOG.md", ex)


def test_marker_in_memory_file(tmp_path, cfg):
    d = make_repo(tmp_path, {"a.md": "clean\n"})
    mem = cfg / "projects" / re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(d)) / "memory"
    mem.mkdir(parents=True)
    (mem / "m.md").write_text("grant: " + MARKER, encoding="utf-8")
    res = run(d, report=tmp_path / "none.json")
    assert lines(res) == [["signing-model-to-ready", "markers: 1 file(s)"]]
    # the backup directory of an earlier migration is never scanned
    (mem / "m.md").write_text("fine\n", encoding="utf-8")
    bk = mem / ".migration-backup" / "2026-12-06"
    bk.mkdir(parents=True)
    (bk / "m.md").write_text(MARKER, encoding="utf-8")
    assert lines(run(d, report=tmp_path / "none.json")) == []


# ------------------------------------------------------------------------- AC-MIG-5 slug

def test_slug_rule_for_dot_and_underscore_path(tmp_path, cfg):
    d = make_repo(tmp_path, {"a.md": "x\n"}, name="my.work_space")
    real = os.path.realpath(d)
    full = cfg / "projects" / re.sub(r"[^A-Za-z0-9]", "-", real) / "memory"
    slash = cfg / "projects" / real.replace("/", "-") / "memory"
    assert "my-work-space" in str(full) and "my.work_space" in str(slash)
    assert mig.memory_dir_for(str(d)) is None
    slash.mkdir(parents=True)
    assert mig.memory_dir_for(str(d)) == str(slash)       # fallback slug
    full.mkdir(parents=True)
    assert mig.memory_dir_for(str(d)) == str(full)        # the first slug wins
    out = json.loads(run(d, "--json", report=tmp_path / "none.json").stdout)
    assert out["memory_dir"] == str(full)


def test_memory_dir_null_in_json(tmp_path, cfg):
    d = make_repo(tmp_path, {"a.md": "x\n"})
    assert json.loads(run(d, "--json", report=tmp_path / "n.json").stdout)["memory_dir"] is None


def test_config_dir_defaults_to_home_claude(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    d = make_repo(tmp_path, {"a.md": "x\n"})
    slug = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(d))
    mem = tmp_path / ".claude" / "projects" / slug / "memory"
    mem.mkdir(parents=True)
    assert mig.memory_dir_for(str(d)) == str(mem)


# ------------------------------------------------------------------------- migrations_applied / --force

def test_migrations_applied_and_force(tmp_path, cfg):
    d = make_repo(tmp_path, {"CLAUDE.md": MARKER, ".claude/foundry-project.json":
                             json.dumps({"schema_version": 1, "migrations_applied": ["signing-model-to-ready"]})})
    assert lines(run(d, report=tmp_path / "n.json")) == []
    assert len(lines(run(d, "--force", report=tmp_path / "n.json"))) == 1


def test_post_migration_fixture_returns_no_playbook(tmp_path, cfg):
    d = make_repo(tmp_path, {
        "CLAUDE.md": "A spec is Ready after spec-review and a commit.\n",
        ".claude/foundry-project.json": json.dumps({"schema_version": 1, "fork_policy": "park",
                                                    "migrations_applied": ["signing-model-to-ready"]}),
        "specs/old/feat.md": MARKER + "\n"})
    rep = write_report(tmp_path / "r.json", "1.18.5", "1.24.0")
    assert lines(run(d, report=rep)) == []
    # and without the applied record, the version trigger would fire: the record is what stops it
    (d / ".claude" / "foundry-project.json").write_text("{}", encoding="utf-8")
    assert len(lines(run(d, report=rep))) == 1


def test_schema_declares_migrations_applied():
    sch = json.load(open(os.path.join(REPO, "schema", "foundry-project.schema.json"), encoding="utf-8"))
    prop = sch["properties"]["migrations_applied"]
    assert prop["type"] == "array" and prop["items"] == {"type": "string"} and prop["uniqueItems"] is True
    assert "migrations_applied" not in sch.get("required", [])


# ------------------------------------------------------------------------- AC-MIG-6 skips and errors

def test_symlink_size_and_non_utf8_skips(tmp_path, cfg):
    d = make_repo(tmp_path, {"ok.md": "clean\n", "big.md": MARKER + "x" * (2 * 1024 * 1024),
                             "bin.dat": b"\xff\xfe" + MARKER.encode(), "real.md": MARKER})
    os.symlink(d / "real.md", d / "link.md")
    _git(d, "add", "-A")
    (d / "real.md").write_text("clean\n", encoding="utf-8")   # only link.md and big/bin could hit
    res = run(d, "--json", report=tmp_path / "n.json")
    out = json.loads(res.stdout)
    assert out["skipped"] == 3 and out["playbooks"] == []
    assert "skipped: 3" in res.stderr


def test_a_tracked_file_deleted_from_the_tree_is_ignored(tmp_path, cfg):
    d = make_repo(tmp_path, {"gone.md": MARKER, "a.md": "x\n"})
    os.remove(d / "gone.md")
    res = run(d, "--json", report=tmp_path / "n.json")
    assert res.returncode == 0 and json.loads(res.stdout)["skipped"] == 0


def test_non_git_directory_exits_2(tmp_path, cfg):
    d = tmp_path / "plain"
    d.mkdir()
    res = run(d, report=tmp_path / "n.json")
    assert res.returncode == 2 and "not a git work tree" in res.stderr and res.stdout == ""


def test_git_timeout_exits_2(monkeypatch, tmp_path):
    def boom(*a, **k):
        raise subprocess.TimeoutExpired("git", 30)
    monkeypatch.setattr(mig.subprocess, "run", boom)
    with pytest.raises(mig.SelectorError, match="timed out"):
        mig.tracked_files(str(tmp_path))


@pytest.mark.parametrize("text,why", [
    ("no front matter\n", "no YAML front matter"),
    ("---\nid: bad\ntitle: t\napplies_below: 1.0.0\nmarkers: [x]\n---\n", "keys must be exactly"),
    ("---\nid: other\ntitle: t\napplies_below: 1.0.0\nmarkers: [x]\nexclude: []\n---\n", "file stem"),
    ("---\nid: bad\ntitle: t\napplies_below: 1.0\nmarkers: [x]\nexclude: []\n---\n", "applies_below"),
    ("---\nid: bad\ntitle: t\napplies_below: 1.0.0\nmarkers: []\nexclude: []\n---\n", "markers"),
    ("---\nid: bad\ntitle: t\napplies_below: 1.0.0\nmarkers: ['(']\nexclude: []\n---\n", "does not compile"),
    ("---\nid: [\n---\n", "not valid YAML"),
])
def test_invalid_front_matter_is_rejected(tmp_path, text, why):
    pb = tmp_path / "pb"
    pb.mkdir()
    (pb / "bad.md").write_text(text, encoding="utf-8")
    with pytest.raises(mig.SelectorError, match=why):
        mig.load_playbooks(str(pb))


def test_cli_exit_2_on_broken_playbook(tmp_path, cfg):
    d = make_repo(tmp_path, {"a.md": "x\n"})
    bad = os.path.join(MIG_DIR, "zz-broken-test.md")
    try:
        open(bad, "w").write("broken\n")
        res = run(d, report=tmp_path / "n.json")
    finally:
        os.remove(bad)
    assert res.returncode == 2 and "zz-broken-test.md" in res.stderr


# ------------------------------------------------------------------------- JSON shape and sort order

def test_json_shape_and_file_cap(tmp_path, cfg):
    files = {f"f{i:02d}.md": MARKER for i in range(25)}
    d = make_repo(tmp_path, files)
    out = json.loads(run(d, "--json", report=tmp_path / "n.json").stdout)
    assert set(out) == {"memory_dir", "skipped", "playbooks"}
    (pb,) = out["playbooks"]
    assert set(pb) == {"id", "reason", "files"}
    assert pb["reason"] == "markers: 25 file(s)" and len(pb["files"]) == 20


def test_playbooks_sort_by_applies_below_then_id(tmp_path, cfg):
    pb = tmp_path / "pb"
    pb.mkdir()
    for pid, below in (("b-late", "2.0.0"), ("z-early", "1.5.0"), ("a-early", "1.5.0"), ("c-pre", "1.5.0-rc.1")):
        (pb / f"{pid}.md").write_text(
            f"---\nid: {pid}\ntitle: t\napplies_below: {below}\nmarkers: ['zzz']\nexclude: []\n---\n",
            encoding="utf-8")
    books = mig.load_playbooks(str(pb))
    assert [b["id"] for b in books] == ["c-pre", "a-early", "z-early", "b-late"]
    d = make_repo(tmp_path, {"a.md": "zzz\n"})
    rep = write_report(tmp_path / "r.json", "1.0.0", "3.0.0")
    out = mig.select(str(d), str(rep), books=books)
    assert [p["id"] for p in out["playbooks"]] == ["c-pre", "a-early", "z-early", "b-late"]


def test_selector_does_not_write(tmp_path, cfg):
    d = make_repo(tmp_path, {"CLAUDE.md": MARKER})
    before = sorted((str(p), p.stat().st_mtime_ns) for p in d.rglob("*") if ".git" not in p.parts)
    run(d, "--json", report=tmp_path / "n.json")
    after = sorted((str(p), p.stat().st_mtime_ns) for p in d.rglob("*") if ".git" not in p.parts)
    assert before == after
    assert not re.search(r"open\([^)]*['\"][wa]", open(SCRIPT).read())


# ------------------------------------------------------------------------- AC-MIG-7 skill step

def _skill_steps():
    text = open(SKILL, encoding="utf-8").read()
    body = text.split("## Procedure", 1)[1]
    steps = re.split(r"\n(?=\d+b?\. \*\*)", body)
    return text, [s for s in steps if re.match(r"\d+b?\. \*\*", s)]


def test_skill_step_position_and_wording():
    text, steps = _skill_steps()
    titles = [re.match(r"(\d+b?)\. \*\*([^*]+)\*\*", s).groups() for s in steps]
    names = [t[1] for t in titles]
    i = names.index("Migration playbooks.")
    assert names[i - 1].startswith("Stack-profile lock") and names[i + 1].startswith("Truth pass")
    step = steps[i]
    for needle in ("foundry-migrations.py", "no question to the operator", "one PR",
                   ".migration-backup/<UTC date>/", "PR body lists each memory change",
                   "migrations_applied", ".claude/foundry-project.json", "exit 2",
                   "one table row", "For the operator", "no migration applies"):
        assert needle in step, needle
    assert "plugin text" in text.split("## Prompt-injection discipline", 1)[1].split("\n## Never", 1)[0]
    inj = text.split("## Prompt-injection discipline", 1)[1].split("\n## Never", 1)[0]
    assert "workspace text" in inj and "stays data" in inj


# ------------------------------------------------------------------------- AC-MIG-8 floor

BASE = os.path.join(REPO, "tests", "fixtures", "post-upgrade-migrations", "permission-floor-base.json")
NEW_RULE = "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-migrations.py:*)"
PREPARE_RULE = "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry-audit-prepare.py:*)"
NOTES_RULE = "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_release_notes.py notes:*)"
SWEEP_RULES = ["Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_docs_sweep.py candidates:*)",
               "Bash(~/.claude/plugins/cache/*/foundry/*/scripts/foundry_docs_sweep.py verdict:*)"]


def test_floor_gains_exactly_one_allow_row_and_is_byte_identical():
    base = json.load(open(BASE, encoding="utf-8"))
    cur = json.load(open(os.path.join(REPO, "cli", "permission-floor.json"), encoding="utf-8"))
    rules = sorted(e["rule"] for e in cur["entries"])
    # feat-foundry-release-completeness (AC-RCM-4) later added the foundry_release_notes.py notes allow row
    # charter release-docs-sweep later added the foundry_docs_sweep.py candidates (allow) and verdict (ask) rows
    assert sorted(set(rules) - set(base["rules"])) == sorted([NEW_RULE, NOTES_RULE] + SWEEP_RULES)
    # the 1.27.0 skill consolidation later removed the foundry-audit-prepare.py row (AC-SKC-13)
    assert set(base["rules"]) - set(rules) == {PREPARE_RULE}
    assert len(rules) == len(set(rules)) == len(base["rules"]) + 3
    tiers = {e["rule"]: e["tier"] for e in cur["entries"]}
    assert tiers[NEW_RULE] == "allow" and tiers[NOTES_RULE] == "allow"
    assert {r: tiers[r] for r in base["rules"] if r != PREPARE_RULE} == {r: t for r, t in base["tiers"].items() if r != PREPARE_RULE}
    # ... and moved foundry-audit-prepare.py to a library row
    assert sorted(e["script"] for e in cur["not_invoked"] if e["script"] not in ("foundry-audit-prepare.py", "verify-spec-skill-names-migration.py", "foundry_ready_pin_check.py", "foundry_done_when_check.py")) == base["not_invoked"]
    assert open(os.path.join(REPO, "cli", "permission-floor.json"), "rb").read() == \
        open(os.path.join(REPO, "docs", "permission-floor.json"), "rb").read()


# ------------------------------------------------------------------------- AC-MIG-9 docs / changelog

def test_docs_and_changelog_name_the_playbooks():
    for rel in ("docs/how-to/post-upgrade.md", "docs/how-to/upgrade-from-the-signing-model.md"):
        t = open(os.path.join(REPO, rel), encoding="utf-8").read()
        assert "/foundry:post-upgrade" in t and "playbook" in t, rel
        assert "npx update-agentic-workspace@latest" in t and "fresh" in t, rel
    cl = open(os.path.join(REPO, "CHANGELOG.md"), encoding="utf-8").read()
    sec = re.split(r"^## v1\.25\.0 — [^\n]*\n", cl, maxsplit=1, flags=re.M)[1].split("\n## v", 1)[0]
    assert "migration playbooks" in sec and "foundry-migrations.py" in sec


# ------------------------------------------------------------------------- AC-MIG-11 / 12

def test_truth_pass_searches_every_retired_verb():
    text = open(SKILL, encoding="utf-8").read()
    step5 = text.split("5. **Truth pass", 1)[1].split("\n6. **Retired artifacts", 1)[0]
    assert "retired_verbs" in step5 and "cli/retired-artifacts.json" in step5 and "/foundry:<name>" in step5
    cat = json.load(open(os.path.join(REPO, "cli", "retired-artifacts.json"), encoding="utf-8"))
    assert cat["retired_verbs"]["names"]


def test_session_mode_is_a_retired_dir_entry():
    cat = json.load(open(os.path.join(REPO, "cli", "retired-artifacts.json"), encoding="utf-8"))
    rows = [e for e in cat["entries"] if e["path"] == ".foundry/session-mode"]
    assert len(rows) == 1 and rows[0]["kind"] == "dir" and rows[0]["retired_in"] == "1.23.0"
