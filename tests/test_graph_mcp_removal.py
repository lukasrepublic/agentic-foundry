"""AC-GMR-1..7 (AC-GMR-2 retired with the graph library): the citation-graph cache, the graph MCP server and the citation-graph skill are removed.

Every assertion reads parsed structure (file presence, parsed JSON/YAML/AST, index output).
"""
import json
import os
import re
import subprocess
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

REMOVED_PATHS = [
    ".mcp.json",
    "scripts/foundry-graph-mcp.py",
    "scripts/foundry-build-citation-graph.py",
    "skills/citation-graph",
]
REMOVED_SCRIPTS = ["foundry-graph-mcp.py", "foundry-build-citation-graph.py"]
REMOVED_TOKEN = re.compile(r"foundry-graph|citation-graph|graph_node|graph_neighbors|graph_backlinks|graph\.json")


def _p(*parts):
    return os.path.join(ROOT, *parts)


def _json(*parts):
    with open(_p(*parts), encoding="utf-8") as fh:
        return json.load(fh)


def _text(*parts):
    with open(_p(*parts), encoding="utf-8") as fh:
        return fh.read()


def test_ac_gmr_1_removed_paths_are_absent():
    present = [rel for rel in REMOVED_PATHS if os.path.lexists(_p(rel))]
    assert present == []


def test_ac_gmr_3_floor_has_no_row_for_a_removed_script():
    cli = _json("cli", "permission-floor.json")
    assert cli == _json("docs", "permission-floor.json")
    rules = [e["rule"] for e in cli["entries"]]
    scripts = [e["script"] for e in cli["not_invoked"]]
    for removed in REMOVED_SCRIPTS:
        assert not [r for r in rules if removed in r], removed
        assert removed not in scripts


def test_ac_gmr_4a_retired_verb_citation_graph_and_repoint():
    names = {v["name"]: v for v in _json("cli", "retired-artifacts.json")["retired_verbs"]["names"]}
    assert names["citation-graph"]["removed_in"] == "1.23.0"
    # the repoint target moved when the coherence check was removed (AC-CCR-4)
    assert "foundry-spec-lint.py" in names["citation-graph"]["use"]
    assert "foundry-spec-lint.py" in names["report-citation-graph"]["use"]
    assert "citation-graph" not in names["report-citation-graph"]["use"]


def test_ac_gmr_4b_retired_file_entry_for_the_cache():
    rows = [e for e in _json("cli", "retired-artifacts.json")["entries"] if e["path"] == ".foundry/graph.json"]
    assert len(rows) == 1
    assert rows[0]["kind"] == "file" and rows[0]["retired_in"] == "1.23.0"


def test_ac_gmr_5_ci_and_contributing_run_no_removed_script():
    wf = yaml.safe_load(_text(".github", "workflows", "ci.yml"))
    runs = [str(step.get("run", "")) for job in wf["jobs"].values() for step in job.get("steps", [])]
    assert runs
    for removed in REMOVED_SCRIPTS:
        assert not [r for r in runs if removed in r], removed
        assert removed not in _text("CONTRIBUTING.md")


def _living_files():
    files = [_p("README.md")]
    for top in ("docs", "context", "skills", "agents"):
        for dirpath, _dirs, names in os.walk(_p(top)):
            files += [os.path.join(dirpath, n) for n in names]
    # The upgrade guide names removed verbs on purpose, as the CHANGELOG does.
    guide = _p("docs/how-to/upgrade-from-the-signing-model.md")
    # A migration playbook names the retired verbs on purpose: its markers search for them.
    mig = _p("context", "migrations") + os.sep
    return [f for f in files if f != guide and not f.startswith(mig)]


def test_ac_gmr_6_living_docs_do_not_name_the_removed_artifacts():
    hits = []
    for path in _living_files():
        try:
            lines = open(path, encoding="utf-8").read().splitlines()
        except UnicodeDecodeError:
            continue
        hits += [f"{os.path.relpath(path, ROOT)}:{i}" for i, line in enumerate(lines, 1) if REMOVED_TOKEN.search(line)]
    assert hits == []


def test_ac_gmr_7_help_index_lists_neither_the_skill_nor_the_server():
    out = subprocess.run([sys.executable, _p("scripts", "foundry-index.py")],
                         capture_output=True, text=True, check=True).stdout
    assert "citation-graph" not in out
    assert "foundry-graph" not in out
