"""AC-QDU-1..8, AC-QDU-10: duplication (jscpd-json) in the quality snapshot.

No test runs npm or jscpd. Reports are fixture JSON in the real jscpd shape.
"""
import json
import os
import sys

import pytest
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_quality_metrics as tqm  # noqa: E402,F401  (fixtures and helpers)
from test_quality_metrics import Repo, cap, events, recipe, write, _env, proj  # noqa: E402,F401

ROOT = tqm.ROOT
DUP_OK = {"command": "true", "report": ".foundry/quality/jscpd-report.json", "format": "jscpd-json"}


def _report(dup, lines):
    return {"duplicates": [], "statistics": {"total": {
        "clones": 1, "duplicatedLines": dup, "duplicatedTokens": 220, "lines": lines, "newClones": 0,
        "newDuplicatedLines": 0, "percentage": 50.0, "percentageTokens": 50.0, "sources": 2, "tokens": 440}}}


def _fq():
    return tqm._fq()


def _parse(tmp_path, name, obj_or_text):
    checkout = tmp_path / "co"
    (checkout / ".foundry" / "quality").mkdir(parents=True, exist_ok=True)
    text = obj_or_text if isinstance(obj_or_text, str) else json.dumps(obj_or_text)
    (checkout / ".foundry" / "quality" / name).write_text(text, encoding="utf-8")
    return _fq()._read_and_parse(str(checkout), {"report": f".foundry/quality/{name}", "format": "jscpd-json"})


def _dup_cmd(content, name="jscpd-report.json"):
    """A command that writes a fixed report (no jscpd, no npm)."""
    return f"mkdir -p .foundry/quality && printf '%s' '{content}' > .foundry/quality/{name}"


# ------------------------------------------------------------------------------------ AC-QDU-1
def test_recipe_set_accepts_duplication_and_refuses_bad_ones():
    fq = _fq()
    assert "duplication" in fq.RECIPE_KEYS
    assert fq.recipe_set_reason({"duplication": [DUP_OK]}) is None
    assert fq.recipe_set_reason({"duplication": [DUP_OK] * 5}) is None
    assert fq.recipe_set_reason({"duplication": [DUP_OK] * 6}) is not None
    assert fq.recipe_set_reason({"duplication": []}) is not None
    assert fq.recipe_set_reason({"duplication": [dict(DUP_OK, format="sarif")]}) is not None
    assert fq.recipe_set_reason({"duplication": [dict(DUP_OK, report="other/r.json")]}) is not None
    assert fq.recipe_set_reason({"duplication": [dict(DUP_OK, rule="x")]}) is not None
    assert fq.recipe_set_reason({"dupes": [DUP_OK]}) is not None
    assert fq.recipe_set_reason({"tests": [dict(DUP_OK)]}) is not None  # jscpd-json is not a tests format


def test_schema_accepts_and_refuses_the_same_sets():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.load(open(os.path.join(ROOT, "schema", "stack-profile.schema.json"), encoding="utf-8"))
    sub = schema["properties"]["quality_reports"]
    jsonschema.validate({"duplication": [DUP_OK]}, sub)
    for bad in ({"duplication": [dict(DUP_OK, format="sarif")]},
                {"duplication": [dict(DUP_OK, report="x/y.json")]},
                {"duplication": []}, {"nope": [DUP_OK]}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, sub)


# ------------------------------------------------------------------------------ AC-QDU-2, -3
def test_parser_reads_counts_and_refuses_bad_shapes(tmp_path):
    rep = _parse(tmp_path, "a.json", _report(32, 64))
    assert (rep["duplicated"], rep["lines"]) == (32, 64)
    for bad in ("not json", "[]", "{}", json.dumps({"statistics": {}}),
                json.dumps({"statistics": {"total": {"lines": 5}}}),
                json.dumps(_report(-1, 10)), json.dumps(_report(1.5, 10)), json.dumps(_report("1", 10)),
                json.dumps(_report(True, 10))):
        assert _parse(tmp_path, "b.json", bad) is None, bad
    assert _fq()._read_and_parse(str(tmp_path / "co"), {"report": ".foundry/quality/missing.json",
                                                         "format": "jscpd-json"}) is None


def test_oversize_report_is_unreadable(tmp_path, monkeypatch):
    fq = _fq()
    monkeypatch.setattr(fq, "REPORT_CAP", 10)
    assert _parse(tmp_path, "big.json", _report(1, 2)) is None


def test_source_values_combine_by_lines_and_guard_zero():
    fq = _fq()
    st = {"tests": "no-recipe", "coverage": "no-recipe", "static": "no-recipe", "complexity": "no-recipe",
          "duplication": "ok"}
    v = fq._source_values({}, {"duplication": [{"duplicated": 32, "lines": 64}]}, st)
    assert v["duplication_pct"] == 50.0
    v = fq._source_values({}, {"duplication": [{"duplicated": 10, "lines": 100}, {"duplicated": 20, "lines": 200}]}, st)
    assert v["duplication_pct"] == round(100 * 30 / 300, 2)
    v = fq._source_values({}, {"duplication": [{"duplicated": 0, "lines": 0}]}, st)
    assert v["duplication_pct"] == 0.0
    v = fq._source_values({}, {}, dict(st, duplication="timeout"))
    assert v["duplication_pct"] == "unavailable"


# ------------------------------------------------------------------------------ AC-QDU-3, -4, -7
def _dup_set(*cmds):
    return {"duplication": [recipe("duplication", c, n, "jscpd-json") for c, n in cmds]}


def test_capture_ok_and_two_reports_combine(tmp_path):
    rs = _dup_set((_dup_cmd(json.dumps(_report(10, 100)), "jscpd-report.json"), "jscpd-report.json"),
                  (_dup_cmd(json.dumps(_report(20, 200)), "second.json"), "second.json"))
    repo = Repo(tmp_path, rs)
    rc, _l, _e = cap(repo)
    d = events()[-1]["data"]
    assert rc == 0 and d["sources"]["duplication"] == "ok"
    assert d["values"]["duplication_pct"] == 10.0
    assert d["sources"]["tests"] == "no-recipe"
    assert d["values"]["tests_passed"] == "unavailable"


def test_capture_zero_lines_gives_zero(tmp_path):
    repo = Repo(tmp_path, _dup_set((_dup_cmd(json.dumps(_report(0, 0))), "jscpd-report.json")))
    cap(repo)
    d = events()[-1]["data"]
    assert d["sources"]["duplication"] == "ok" and d["values"]["duplication_pct"] == 0.0


def test_capture_malformed_missing_and_timeout(tmp_path):
    repo = Repo(tmp_path, _dup_set((_dup_cmd("{bad"), "jscpd-report.json")), name="m")
    cap(repo)
    d = events()[-1]["data"]
    assert d["sources"]["duplication"] == "report-unreadable" and d["values"]["duplication_pct"] == "unavailable"
    repo = Repo(tmp_path, _dup_set(("true", "jscpd-report.json")), name="x")
    cap(repo)
    d = events()[-1]["data"]
    assert d["sources"]["duplication"] == "report-unreadable" and d["values"]["duplication_pct"] == "unavailable"
    repo = Repo(tmp_path, _dup_set(("sleep 5", "jscpd-report.json")), name="t")
    cap(repo, timeout=1)
    d = events()[-1]["data"]
    assert d["sources"]["duplication"] == "timeout" and d["values"]["duplication_pct"] == "unavailable"


def test_capture_without_duplication_recipe_is_unchanged(tmp_path):
    repo = Repo(tmp_path, tqm.junit_set(), name="u")
    cap(repo)
    d = events()[-1]["data"]
    assert d["sources"]["duplication"] == "no-recipe" and d["sources"]["tests"] == "ok"
    assert d["values"]["duplication_pct"] == "unavailable"
    assert d["values"]["tests_passed"] != "unavailable"
    repo = Repo(tmp_path, None, name="p")
    cap(repo)
    d = events()[-1]["data"]
    assert d["sources"]["duplication"] == "no-profile" and d["values"]["duplication_pct"] == "unavailable"


# ------------------------------------------------------------------------------ AC-QDU-5, -6
REPO_CMD = ('npx --yes jscpd@5.4.3 --silent --reporters json --output .foundry/quality --format python,javascript,bash '
            '--ignore "**/node_modules/**,**/.git/**,**/.foundry/**" scripts hooks cli/src')


def test_repository_recipe_file_has_the_duplication_recipe():
    fq = _fq()
    text = open(os.path.join(ROOT, ".foundry", "quality-reports.yaml"), encoding="utf-8").read()
    rs, reason = fq.parse_recipe_set(text)
    assert reason is None
    assert rs["duplication"] == [{"command": REPO_CMD, "report": ".foundry/quality/jscpd-report.json",
                                  "format": "jscpd-json"}]


@pytest.mark.parametrize("pid,expected", [("python-uv-lib", tqm.JSCPD_PY), ("python-uv-service", tqm.JSCPD_PY),
                                          ("node-web", tqm.JSCPD_NODE)])
def test_profiles_carry_the_literal_duplication_recipe(pid, expected):
    fq = _fq()
    doc = yaml.safe_load(open(os.path.join(tqm.PROFILES, pid, "stack-profile.yaml"), encoding="utf-8"))
    assert fq.recipe_set_reason(doc["quality_reports"]) is None
    assert doc["quality_reports"]["duplication"] == [
        {"command": expected, "report": ".foundry/quality/jscpd-report.json", "format": "jscpd-json"}]


def test_node_web_command_uses_an_if_not_or():
    doc = yaml.safe_load(open(os.path.join(tqm.PROFILES, "node-web", "stack-profile.yaml"), encoding="utf-8"))
    cmd = doc["quality_reports"]["duplication"][0]["command"]
    assert cmd.startswith("if [ -x node_modules/.bin/jscpd ]; then ") and "||" not in cmd and cmd.endswith("; fi")


# --- security review of PR 388: bounded counts ------------------------------------------------------
def test_huge_counts_are_unreadable_not_a_crash(tmp_path):
    assert _parse(tmp_path, "huge.json", _report(10 ** 400, 1)) is None
    assert _parse(tmp_path, "edge.json", _report(10 ** 15, 10 ** 15)) is None
    assert _parse(tmp_path, "ok.json", _report(10 ** 15 - 1, 10 ** 15 - 1)) == {
        "duplicated": 10 ** 15 - 1, "lines": 10 ** 15 - 1}


def test_more_duplicated_than_total_lines_is_unreadable(tmp_path):
    assert _parse(tmp_path, "over.json", _report(65, 64)) is None
    assert _parse(tmp_path, "full.json", _report(64, 64)) == {"duplicated": 64, "lines": 64}
