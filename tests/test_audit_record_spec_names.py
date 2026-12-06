"""AC-ARN-1..5: `foundry-audit-record.py --review-dir` accepts every safe spec file name."""
import json
import os
import re
import subprocess
import sys

import pytest

from conftest import REPO_ROOT

SCRIPT = os.path.join(REPO_ROOT, "scripts", "foundry-audit-record.py")
ROUND = [{"id": "F1", "severity": "Risk", "status": "open"}]


@pytest.fixture
def proj(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    return p


def _mk(proj, name, *, spec_name=None, parent=(".foundry", "spec-reviews")):
    spec = os.path.join(str(proj), "specs", f"{spec_name or name}.md")
    os.makedirs(os.path.dirname(spec), exist_ok=True)
    with open(spec, "w") as fh:
        fh.write("# spec\n")
    d = os.path.join(str(proj), *parent, name)
    os.makedirs(d, exist_ok=True)
    for n in (1, 2):
        with open(os.path.join(d, f"round-{n}.json"), "w") as fh:
            json.dump(ROUND, fh)
    return spec, d


def _run(proj, spec, d, script=SCRIPT):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
    env["CLAUDE_PROJECT_DIR"] = str(proj)
    return subprocess.run([sys.executable, script, "--spec", spec, "--operator", "op_test",
                           "--verdict", "plateau-clean", "--run-id", "run-1", "--review-dir", d],
                          capture_output=True, text=True, env=env, timeout=120)


def _lines(path):
    return [json.loads(x) for x in open(path) if x.strip()] if os.path.exists(path) else []


def _ledger(proj):
    return _lines(os.path.join(str(proj), ".foundry", "audit-ledger.jsonl"))


def _events(proj):
    return _lines(os.path.join(str(proj), ".foundry", "outcomes.jsonl"))


def _recorded(proj, p):
    assert p.returncode == 0, (p.stdout, p.stderr)
    rows = _ledger(proj)
    assert len(rows) == 1 and rows[0]["rounds"] == 2
    ev = [e for e in _events(proj) if e["type"] == "spec_review.result"]
    assert len(ev) == 1
    assert ev[0]["data"]["rounds"] == 2 and ev[0]["data"]["counted_by"] == "review-dir"


def _refused(proj, p):
    assert p.returncode == 1, (p.stdout, p.stderr)
    assert p.stderr.splitlines()[-1].startswith("FAIL: review-dir:"), p.stderr
    assert _ledger(proj) == [] and _events(proj) == []


def test_spec_app_name_is_recorded(proj):
    spec, d = _mk(proj, "spec-app-example")
    _recorded(proj, _run(proj, spec, d))


def test_feat_name_is_still_recorded(proj):
    spec, d = _mk(proj, "feat-demo-thing")
    _recorded(proj, _run(proj, spec, d))


def test_128_char_name_is_recorded(proj):
    spec, d = _mk(proj, "A" + "b_-" * 42 + "c")
    assert len(os.path.basename(d)) == 128
    _recorded(proj, _run(proj, spec, d))


@pytest.mark.parametrize("name", ["spec.app", "spec-app\n", "a" * 129])
def test_unsafe_names_are_refused(proj, name):
    spec, d = _mk(proj, name)
    _refused(proj, _run(proj, spec, d))


def test_name_differing_from_spec_stem_is_refused(proj):
    spec, d = _mk(proj, "spec-app-other", spec_name="spec-app-example")
    _refused(proj, _run(proj, spec, d))


def test_dir_outside_spec_reviews_is_refused(proj):
    spec, d = _mk(proj, "spec-app-example", parent=("other",))
    _refused(proj, _run(proj, spec, d))


def test_symlink_component_is_refused(proj):
    spec, real = _mk(proj, "spec-app-example", parent=("elsewhere",))
    link = os.path.join(str(proj), ".foundry", "spec-reviews", "spec-app-example")
    os.makedirs(os.path.dirname(link), exist_ok=True)
    os.symlink(real, link)
    _refused(proj, _run(proj, spec, link))


def test_changelog_names_the_fix_under_topmost_unreleased():
    text = open(os.path.join(REPO_ROOT, "CHANGELOG.md"), encoding="utf-8").read()
    heads = list(re.finditer(r"^## (v\S+) .*$", text, re.M))
    top = next(m for m in heads if m.group(0).rstrip().endswith("Unreleased"))
    nxt = next((m for m in heads if m.start() > top.start()), None)
    body = text[top.end(): nxt.start() if nxt else len(text)]
    assert "--review-dir" in body
