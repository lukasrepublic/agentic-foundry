"""Tests for the quality metrics (feat-foundry-learning-quality-metrics): AC-QMT-1..14.

Parser tests use fixture reports under test/fixtures/quality/. Capture tests use a temporary git repo, a
committed recipe file whose commands copy fixture reports, and a temporary CLAUDE_PROJECT_DIR. No network.
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
FIX = os.path.join(ROOT, "test", "fixtures", "quality")
CLI = os.path.join(SCRIPTS, "foundry-quality.py")
PROFILES = os.path.join(ROOT, "packs", "stack-profiles")

if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)


def _fq():
    import foundry_quality
    return foundry_quality


def _fo():
    import foundry_outcomes
    return foundry_outcomes


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    proj.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    tmpd = tmp_path / "tmpdir"
    tmpd.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmpd))
    return proj


@pytest.fixture
def proj(tmp_path):
    return tmp_path / "proj"


# ------------------------------------------------------------------------------------------ helpers
def git(cwd, *args):
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stderr)
    return r.stdout.strip()


def write(path, text):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(str(path), "w", encoding="utf-8") as f:
        f.write(text)


def tree_snapshot(path):
    snap = {}
    for dp, dn, fn in os.walk(str(path)):
        for n in fn:
            p = os.path.join(dp, n)
            if os.path.islink(p):
                snap[p] = ("link", os.readlink(p))
            else:
                with open(p, "rb") as f:
                    snap[p] = ("file", hashlib.sha256(f.read()).hexdigest())
    return snap


def recipe(key, command, report, fmt, rule=None):
    r = {"command": command, "report": f".foundry/quality/{report}", "format": fmt}
    if rule:
        r["rule"] = rule
    return r


def copy_cmd(src, dest, marker=None, extra=""):
    """A recipe command that copies one report into the quality dir (and counts its runs)."""
    parts = ["mkdir -p .foundry/quality", f'cp "{src}" ".foundry/quality/{dest}"']
    if marker:
        parts.append(f'echo x >> "{marker}"')
    if extra:
        parts.append(extra)
    return " && ".join(parts)


def junit_set(marker=None, src=None):
    cmd = copy_cmd(src or os.path.join(FIX, "junit-pytest.xml"), "junit.xml", marker)
    return {"tests": [recipe("tests", cmd, "junit.xml", "junit-xml")]}


class Repo:
    """A temporary work repo with a bare origin. `main` carries the recipe file."""

    def __init__(self, tmp_path, recipe_set=None, files=None, name="work"):
        self.path = str(tmp_path / name)
        self.origin = str(tmp_path / (name + "-origin.git"))
        os.makedirs(self.path)
        subprocess.run(["git", "init", "-q", "-b", "main", self.path], check=True)
        subprocess.run(["git", "init", "-q", "--bare", self.origin], check=True)
        for k, v in (("user.name", "t"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            git(self.path, "config", k, v)
        git(self.path, "remote", "add", "origin", self.origin)
        write(os.path.join(self.path, "app.py"), "a = 1\nb = 2\nc = 3\n")
        for rel, text in (files or {}).items():
            write(os.path.join(self.path, rel), text)
        if recipe_set is not None:
            self.set_recipes(recipe_set, commit=False)
        git(self.path, "add", "-A", "-f")
        git(self.path, "commit", "-q", "-m", "base")
        self.set_origin_head()

    def set_origin_head(self):
        git(self.path, "update-ref", "refs/remotes/origin/main", "refs/heads/main")
        git(self.path, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")

    def set_recipes(self, recipe_set, commit=True):
        write(os.path.join(self.path, ".foundry", "quality-reports.yaml"), yaml.safe_dump(recipe_set))
        if commit:
            self.commit("recipes")

    def commit(self, msg="c"):
        git(self.path, "add", "-A", "-f")
        git(self.path, "commit", "-q", "-m", msg)
        return git(self.path, "rev-parse", "HEAD")

    def head(self, ref="HEAD"):
        return git(self.path, "rev-parse", ref)


def events(proj_dir=None, types=("quality.snapshot",)):
    evs, _ = _fo().read_events(None, list(types))
    return evs


def run_cli(args, env_extra=None, cwd=None):
    env = dict(os.environ)
    env.update(env_extra or {})
    return subprocess.run([sys.executable, CLI] + list(args), capture_output=True, text=True, env=env,
                          cwd=cwd or ROOT)


def cap(rp, scope="release", commit="HEAD", **kw):
    """Run a capture in-process. Returns (exit, stdout lines)."""
    import io
    fq = _fq()
    out, err = io.StringIO(), io.StringIO()
    kw.setdefault("repo", "acme/widget")
    if scope == "release":
        kw.setdefault("version", "1.0.0")
    rc = fq.capture(scope, commit, repo_dir=rp.path, out=out, err=err, **kw)
    return rc, [ln for ln in out.getvalue().split("\n") if ln], err.getvalue()


# ------------------------------------------------------------------------------------------ AC-QMT-1
SCHEMA_PATH = os.path.join(ROOT, "schema", "stack-profile.schema.json")
RECIPE_OK = {"command": "true", "report": ".foundry/quality/r.xml", "format": "junit-xml"}

INVALID_SETS = [
    {"tests": []},
    {"tests": [RECIPE_OK] * 6},
    {"tests": [dict(RECIPE_OK, format="sarif")]},
    {"coverage": [dict(RECIPE_OK, format="junit-xml")]},
    {"static": [dict(RECIPE_OK, format="lcov")]},
    {"complexity": [dict(RECIPE_OK, format="sarif")]},
    {"complexity": [dict(RECIPE_OK, format="sarif", rule="")]},
    {"tests": [dict(RECIPE_OK, report="other/r.xml")]},
    {"tests": [dict(RECIPE_OK, report=".foundry/quality/../x.xml")]},
    {"tests": [dict(RECIPE_OK, report="/abs/.foundry/quality/r.xml")]},
    {"tests": [dict(RECIPE_OK, report=".foundry/quality/.hidden")]},
    {"tests": [dict(RECIPE_OK, report=".foundry/quality/a/b.xml")]},
    {"tests": [dict(RECIPE_OK, command="")]},
    {"tests": [dict(RECIPE_OK, extra=1)]},
    {"tests": [dict(RECIPE_OK, rule="C901")]},
    {"tests": [{"command": "true", "report": ".foundry/quality/r.xml"}]},
    {"duplication": [RECIPE_OK]},
    {"unknown_key": [RECIPE_OK]},
    {"tests": RECIPE_OK},
    {"tests": ["x"]},
    ["tests"],
]
VALID_SETS = [
    {},
    {"tests": [RECIPE_OK]},
    {"tests": [RECIPE_OK] * 5},
    {"coverage": [dict(RECIPE_OK, format="lcov"), dict(RECIPE_OK, format="cobertura-xml")]},
    {"static": [dict(RECIPE_OK, format="sarif"), dict(RECIPE_OK, format="eslint-json")]},
    {"complexity": [dict(RECIPE_OK, format="sarif", rule="C901")]},
]


def test_profile_schema_and_parser_declare_recipe_sets():
    import jsonschema
    fq = _fq()
    schema = json.load(open(SCHEMA_PATH, encoding="utf-8"))
    qr = schema["properties"]["quality_reports"]
    # (a) closed at the set, list-item and recipe levels; in no required list
    assert qr["additionalProperties"] is False
    assert set(qr["properties"]) == {"tests", "coverage", "static", "complexity", "duplication"}
    for key, lst in qr["properties"].items():
        assert lst["items"]["additionalProperties"] is False, key
        # (b) bounds and the per-key format enums
        assert (lst["minItems"], lst["maxItems"]) == (1, 5), key
        assert lst["items"]["properties"]["format"]["enum"] == list(fq.FORMATS[key]), key
        assert lst["items"]["properties"]["report"]["pattern"] == fq.REPORT_RE.pattern
    assert "rule" in qr["properties"]["complexity"]["items"]["required"]
    assert all("rule" not in qr["properties"][k]["items"]["properties"] for k in ("tests", "coverage", "static"))

    def required_lists(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "required" and isinstance(v, list):
                    yield v
                else:
                    yield from required_lists(v)
        elif isinstance(node, list):
            for v in node:
                yield from required_lists(v)

    assert not any("quality_reports" in lst for lst in required_lists(schema))
    # (c)+(d)+(e) the parser agrees with the schema on every fixture
    validator = jsonschema.Draft7Validator(qr)
    for obj in INVALID_SETS + VALID_SETS:
        schema_ok = not list(validator.iter_errors(obj))
        got, reason = fq.parse_recipe_set(yaml.safe_dump(obj))
        assert (got is not None) == schema_ok, obj
        if schema_ok:
            assert got == obj and reason is None
        else:
            assert got is None and isinstance(reason, str) and reason
    assert fq.parse_recipe_set("tests: [unclosed")[0] is None
    assert fq.parse_recipe_set("- just\n- a list\n")[0] is None
    # a complexity recipe without a rule and a report outside the quality dir are refused by name
    assert fq.parse_recipe_set(yaml.safe_dump({"complexity": [dict(RECIPE_OK, format="sarif")]}))[0] is None
    assert fq.parse_recipe_set(yaml.safe_dump({"tests": [dict(RECIPE_OK, report="x/y.xml")]}))[0] is None


# ------------------------------------------------------------------------------------------ AC-QMT-2
PY_CMD = ("uv run --locked pytest tests/unit --cov=src --cov-report=xml:.foundry/quality/coverage.xml "
          "--junitxml=.foundry/quality/junit.xml")
PY_STATIC = ("uv run --locked ruff check --exit-zero --output-format=sarif "
             "--output-file=.foundry/quality/ruff.sarif .")
PY_CPLX = ("uv run --locked ruff check --exit-zero --select C901 --config 'lint.mccabe.max-complexity=10' "
           "--output-format=sarif --output-file=.foundry/quality/ruff-c901.sarif .")
NODE_CMD = ("npm ci --no-audit --no-fund && { node_modules/.bin/vitest run --reporter=junit "
            "--outputFile=.foundry/quality/junit.xml; node_modules/.bin/eslint . -f json -o "
            ".foundry/quality/eslint.json; node_modules/.bin/eslint . --rule \"complexity: [warn, 10]\" -f json -o "
            ".foundry/quality/eslint-complexity.json; }")


def _r(command, name, fmt, rule=None):
    return recipe(None, command, name, fmt, rule)


JSCPD_PY = ('npx --yes jscpd@5.4.3 --silent --reporters json --output .foundry/quality --format python '
            '--ignore "**/node_modules/**,**/.git/**,**/.venv/**,**/dist/**,**/build/**,**/.foundry/**" .')
_JSCPD_NODE_OPTS = ('--silent --reporters json --output .foundry/quality --format javascript,typescript,jsx,tsx '
                    '--ignore "**/node_modules/**,**/.git/**,**/.venv/**,**/dist/**,**/build/**,**/.foundry/**" .')
JSCPD_NODE = ("if [ -x node_modules/.bin/jscpd ]; then node_modules/.bin/jscpd " + _JSCPD_NODE_OPTS
              + "; else npx --yes jscpd@5.4.3 " + _JSCPD_NODE_OPTS + "; fi")

EXPECTED_PY = {
    "tests": [_r(PY_CMD, "junit.xml", "junit-xml")],
    "coverage": [_r(PY_CMD, "coverage.xml", "cobertura-xml")],
    "static": [_r(PY_STATIC, "ruff.sarif", "sarif")],
    "complexity": [_r(PY_CPLX, "ruff-c901.sarif", "sarif", "C901")],
    "duplication": [_r(JSCPD_PY, "jscpd-report.json", "jscpd-json")],
}
EXPECTED_NODE = {
    "tests": [_r(NODE_CMD, "junit.xml", "junit-xml")],
    "static": [_r(NODE_CMD, "eslint.json", "eslint-json")],
    "complexity": [_r(NODE_CMD, "eslint-complexity.json", "eslint-json", "complexity")],
    "duplication": [_r(JSCPD_NODE, "jscpd-report.json", "jscpd-json")],
}
BASE_VERSIONS = {"python-uv-lib": "0.2.0", "python-uv-service": "0.2.0", "node-web": "0.4.0"}
STANDING_VERSIONS_SHA = {
    "python-uv-lib/standing-versions/compatibility.yaml": "1199e16a9cb7842c99a006f9e3867b6b7e4c2a95452a95396b591183ab46ded0",
    "python-uv-lib/standing-versions/manifest.yaml": "55823c07f3eb14cfffa6e9cdfd6ff346a4e7649cac2c35a1793086b4ffb8cc65",
    "python-uv-service/standing-versions/compatibility.yaml": "c32f7641fb4b88d2e5f2b8690a40f4c68ea9742f6eb2cbc69a5a47aa53e65e9e",
    "python-uv-service/standing-versions/manifest.yaml": "eb51d4d81b3303f1188ca0a760c4503d9081f5c80316c1db0ae3b1a9572dcd3b",
}


def _load_loader():
    spec = importlib.util.spec_from_file_location("sp_under_test", os.path.join(SCRIPTS, "foundry-stack-profile.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_shipped_profiles_declare_recipes():
    sp = _load_loader()
    for pid, expected in (("python-uv-lib", EXPECTED_PY), ("python-uv-service", EXPECTED_PY),
                          ("node-web", EXPECTED_NODE)):
        path = os.path.join(PROFILES, pid, "stack-profile.yaml")
        doc = yaml.safe_load(open(path, encoding="utf-8"))
        # (a) exactly the listed recipes, compared as parsed objects
        assert doc["quality_reports"] == expected, pid
        # (d) validates and loads through the loader
        loaded, _p, _sha = sp.load_profile(pid)
        assert loaded["quality_reports"] == expected
        # (e) the minor version is raised
        old = [int(x) for x in BASE_VERSIONS[pid].split(".")]
        new = [int(x) for x in doc["version"].split(".")]
        assert new[0] == old[0] and new[1] > old[1], pid
    # (b) the C901 recipes carry the pinned limit
    for pid in ("python-uv-lib", "python-uv-service"):
        doc = yaml.safe_load(open(os.path.join(PROFILES, pid, "stack-profile.yaml"), encoding="utf-8"))
        assert "--config 'lint.mccabe.max-complexity=10'" in doc["quality_reports"]["complexity"][0]["command"]
    # (c) node-web: no coverage key, one shared command for the non-duplication recipes
    node = yaml.safe_load(open(os.path.join(PROFILES, "node-web", "stack-profile.yaml"), encoding="utf-8"))
    assert "coverage" not in node["quality_reports"]
    assert len({r["command"] for k in node["quality_reports"] if k != "duplication"
                for r in node["quality_reports"][k]}) == 1
    # (f) every standing-versions file is byte-identical to the pre-change file
    for rel, digest in STANDING_VERSIONS_SHA.items():
        with open(os.path.join(PROFILES, rel), "rb") as f:
            assert hashlib.sha256(f.read()).hexdigest() == digest, rel
    # the version ledger registers each new version (profile immutability)
    led = json.load(open(os.path.join(PROFILES, "profile-version-ledger.json"), encoding="utf-8"))["profiles"]
    for pid in BASE_VERSIONS:
        doc = yaml.safe_load(open(os.path.join(PROFILES, pid, "stack-profile.yaml"), encoding="utf-8"))
        assert led[pid][doc["version"]]["sha256"] == sp.content_sha256(os.path.join(PROFILES, pid, "stack-profile.yaml"))


# ------------------------------------------------------------------------------------------ AC-QMT-3
FOUNDRY_P = ("python3 -m pytest tests/ -q -p no:cacheprovider --cov=scripts "
             "--cov-report=xml:.foundry/quality/coverage.xml --junitxml=.foundry/quality/pytest.xml")
FOUNDRY_N = ("cd cli && node --test --experimental-test-coverage --test-reporter=junit "
             "--test-reporter-destination=../.foundry/quality/node.xml --test-reporter=lcov "
             "--test-reporter-destination=../.foundry/quality/node.lcov 'test/**/*.test.mjs'")
EXPECTED_FOUNDRY = {
    "tests": [_r(FOUNDRY_P, "pytest.xml", "junit-xml"), _r(FOUNDRY_N, "node.xml", "junit-xml")],
    "coverage": [_r(FOUNDRY_P, "coverage.xml", "cobertura-xml"), _r(FOUNDRY_N, "node.lcov", "lcov")],
    "static": [_r("python3 -m ruff check --exit-zero --output-format=sarif --output-file=.foundry/quality/ruff.sarif .",
                  "ruff.sarif", "sarif")],
    "complexity": [_r("python3 -m ruff check --exit-zero --select C901 --config 'lint.mccabe.max-complexity=10' "
                      "--output-format=sarif --output-file=.foundry/quality/ruff-c901.sarif .",
                      "ruff-c901.sarif", "sarif", "C901")],
    "duplication": [_r("npx --yes jscpd@5.4.3 --silent --reporters json --output .foundry/quality "
                       "--format python,javascript,bash "
                       '--ignore "**/node_modules/**,**/.git/**,**/.foundry/**" scripts hooks cli/src',
                       "jscpd-report.json", "jscpd-json")],
}


def test_foundry_repo_local_recipes_pins_and_gitignore(tmp_path):
    fq = _fq()
    path = os.path.join(ROOT, ".foundry", "quality-reports.yaml")
    # (a) parses and equals the listed set
    got, reason = fq.parse_recipe_set(open(path, encoding="utf-8").read())
    assert reason is None and got == EXPECTED_FOUNDRY
    # (b) tracked
    r = subprocess.run(["git", "-C", ROOT, "ls-files", "--error-unmatch", ".foundry/quality-reports.yaml"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    # (c) the three exact pins, as parsed requirement lines
    pins = {}
    for line in open(os.path.join(ROOT, "requirements-dev.txt"), encoding="utf-8"):
        m = re.match(r"^([A-Za-z0-9_.-]+)==([^\s#]+)\s*$", line)
        if m:
            pins[m.group(1).lower()] = m.group(2)
    assert (pins["pytest-cov"], pins["coverage"], pins["ruff"]) == ("7.1.0", "7.18.0", "0.16.0")
    # (d) the fragment and the MEMBERS array each re-include it
    frag = open(os.path.join(SCRIPTS, "foundry-runtime.gitignore"), encoding="utf-8").read().split("\n")
    assert "!/.foundry/quality-reports.yaml" in frag
    sh = open(os.path.join(SCRIPTS, "foundry-apply-runtime-gitignore.sh"), encoding="utf-8").read()
    members = re.search(r"^MEMBERS=\((.*)\)$", sh, re.M).group(1)
    assert '".foundry/quality-reports.yaml"' in members.split()
    # (e) the script leaves the repo's .gitignore byte-identical
    copy_root = tmp_path / "gi"
    copy_root.mkdir()
    shutil.copy(os.path.join(ROOT, ".gitignore"), str(copy_root / ".gitignore"))
    before = (copy_root / ".gitignore").read_bytes()
    r = subprocess.run(["bash", os.path.join(SCRIPTS, "foundry-apply-runtime-gitignore.sh"), str(copy_root)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (copy_root / ".gitignore").read_bytes() == before


# ------------------------------------------------------------------------------------------ AC-QMT-4
def _git_names_worktree(repo, needle):
    return needle in git(repo.path, "worktree", "list", "--porcelain")


def test_capture_resolves_refs_and_runs_recipes_in_a_scrubbed_checkout(tmp_path, monkeypatch, proj):
    fq = _fq()
    marker = str(tmp_path / "marker.txt")
    envfile = str(tmp_path / "env.txt")
    shared = copy_cmd(os.path.join(FIX, "junit-pytest.xml"), "junit.xml", marker,
                      extra=f'{{ env; echo "CWD=$(pwd)"; echo "STDIN=$(cat | wc -c | tr -d "[:space:]")"; }} >> "{envfile}"')
    rs = {"tests": [recipe("tests", shared, "junit.xml", "junit-xml")]}
    # a second recipe for coverage that SHARES the command: the command runs once per commit
    rs["coverage"] = [recipe("coverage", shared, "junit.xml", "cobertura-xml")]
    repo = Repo(tmp_path, rs)
    base0 = repo.head()
    git(repo.path, "checkout", "-q", "-b", "feat")
    write(os.path.join(repo.path, "app.py"), "a = 1\nb = 2\nc = 3\nd = 4\n")
    head = repo.commit("feat")
    git(repo.path, "checkout", "-q", "main")
    write(os.path.join(repo.path, "other.py"), "x = 1\n")
    moved = repo.commit("main moved on")
    for k in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_CONFIG_DIR"):
        monkeypatch.setenv(k, "secret-value-" + k)
    rc, lines, _err = cap(repo, scope="pr", commit="feat", base="main")
    assert rc == 0 and len(lines) == 2
    evs = events()
    # (a) M = merge-base(B, H), not B
    assert [e["data"]["scope"] for e in evs] == ["pr-base", "pr-head"]
    assert evs[0]["data"]["commit"] == base0 and evs[0]["data"]["commit"] != moved
    assert evs[1]["data"]["commit"] == head and evs[1]["data"]["base_commit"] == base0
    # (b) a shared command runs once per commit (two commits)
    assert len(open(marker).read().split()) == 2
    # (c) the recipe environment and a closed stdin
    text = open(envfile).read()
    for k in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_CONFIG_DIR"):
        assert not re.search(rf"^{k}=", text, re.M), k
    cpd = re.findall(r"^CLAUDE_PROJECT_DIR=(.*)$", text, re.M)
    pwds = re.findall(r"^CWD=(.*)$", text, re.M)
    assert len(cpd) == 2 and cpd == pwds
    assert all(os.path.basename(p).startswith("foundry-quality-") for p in cpd)
    assert re.findall(r"^STDIN=(\d+)$", text, re.M) == ["0", "0"]
    # (f) the checkout and its temp dir are gone, and git no longer names them
    assert not [n for n in os.listdir(tempfile.gettempdir()) if n.startswith("foundry-quality-")]
    assert "foundry-quality-" not in git(repo.path, "worktree", "list", "--porcelain")
    del fq


def test_capture_ignores_planted_reports_symlinked_foundry_and_cleans_up(tmp_path, monkeypatch):
    fq = _fq()
    # (d) a planted junit.xml in the measured commit is not parsed when the recipe writes nothing
    marker = str(tmp_path / "m1.txt")
    rs = {"tests": [recipe("tests", f'echo x >> "{marker}"', "junit.xml", "junit-xml")]}
    repo = Repo(tmp_path, rs, name="w1")
    git(repo.path, "checkout", "-q", "-b", "plant")
    write(os.path.join(repo.path, ".foundry", "quality", "junit.xml"),
          open(os.path.join(FIX, "junit-pytest.xml"), encoding="utf-8").read())
    repo.commit("plant")
    rc, _l, _e = cap(repo, commit="plant")
    ev = events()[-1]
    assert rc == 0 and open(marker).read().split() == ["x"]
    assert ev["data"]["sources"]["tests"] == "report-unreadable"
    assert ev["data"]["values"]["tests_passed"] == "unavailable"
    # (g) a committed .foundry symlink: report-unreadable and no command runs
    marker2 = str(tmp_path / "m2.txt")
    rs2 = {"tests": [recipe("tests", f'echo x >> "{marker2}"', "junit.xml", "junit-xml")]}
    repo2 = Repo(tmp_path, rs2, name="w2")
    git(repo2.path, "checkout", "-q", "-b", "sym")
    git(repo2.path, "rm", "-q", "-r", "-f", ".foundry")
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(str(outside), os.path.join(repo2.path, ".foundry"))
    repo2.commit("symlink")
    rc, _l, _e = cap(repo2, commit="sym", version="1.0.1")
    ev = events()[-1]
    assert rc == 0 and not os.path.exists(marker2)
    assert ev["data"]["sources"]["tests"] == "report-unreadable"
    assert os.listdir(str(outside)) == []
    # (e) a command that sleeps past --timeout and spawns a child: both are gone afterwards
    pids = str(tmp_path / "pids.txt")
    rs3 = {"tests": [recipe("tests", f'sleep 300 & echo $! >> "{pids}"; echo $$ >> "{pids}"; sleep 300',
                            "junit.xml", "junit-xml")]}
    repo3 = Repo(tmp_path, rs3, name="w3")
    t0 = time.time()
    rc, _l, _e = cap(repo3, timeout=1)
    assert rc == 0 and time.time() - t0 < 60
    assert events()[-1]["data"]["sources"]["tests"] == "timeout"
    ids = [int(x) for x in open(pids).read().split()]
    assert len(ids) == 2
    deadline = time.time() + 5
    alive = list(ids)
    while alive and time.time() < deadline:
        alive = [p for p in alive if _alive(p)]
        if alive:
            time.sleep(0.1)
    assert alive == []
    # (f) cleanup after an injected parser-side exception
    repo4 = Repo(tmp_path, junit_set(), name="w4")

    def boom(*_a, **_k):
        raise RuntimeError("injected")

    monkeypatch.setattr(fq, "compute_size", boom)
    with pytest.raises(RuntimeError):
        cap(repo4)
    assert not [n for n in os.listdir(tempfile.gettempdir()) if n.startswith("foundry-quality-")]
    assert "foundry-quality-" not in git(repo4.path, "worktree", "list", "--porcelain")


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split(")")[-1].split()[0] != "Z"
    except OSError:
        return True


def test_capture_refuses_invalid_arguments_before_running_anything(tmp_path, proj):
    marker = str(tmp_path / "marker.txt")
    repo = Repo(tmp_path, junit_set(marker=marker))
    base = ["capture", "--repo", "acme/widget", "--repo-dir", repo.path]
    bad = [
        ["--scope", "pr", "--commit", "HEAD"],
        ["--scope", "release", "--commit", "HEAD"],
        ["--scope", "release", "--commit", "HEAD", "--version", "1.2"],
        ["--scope", "release", "--commit", "HEAD", "--version", "1.2.3", "--pr", "0"],
        ["--scope", "release", "--commit", "HEAD", "--version", "1.2.3", "--pr", "x"],
        ["--scope", "release", "--commit", "HEAD", "--version", "1.2.3", "--timeout", "0"],
        ["--scope", "other", "--commit", "HEAD"],
        ["--scope", "release", "--commit", "nosuchref", "--version", "1.2.3"],
        ["--scope", "release", "--commit=--upload-pack=evil", "--version", "1.2.3"],
        ["--scope", "pr", "--commit", "HEAD", "--base", "nosuchref"],
        ["--scope", "pr", "--commit", "HEAD", "--base=-x"],
    ]
    for extra in bad:
        r = run_cli(base + extra)
        assert r.returncode == 2, (extra, r.stdout, r.stderr)
        assert r.stderr.startswith("quality error:"), (extra, r.stderr)
        assert r.stdout == ""
    # a failed merge-base (unrelated histories)
    git(repo.path, "checkout", "-q", "--orphan", "orphan")
    git(repo.path, "rm", "-q", "-r", "-f", ".")
    write(os.path.join(repo.path, "z.txt"), "z\n")
    git(repo.path, "add", "-A")
    git(repo.path, "commit", "-q", "-m", "orphan")
    r = run_cli(base + ["--scope", "pr", "--commit", "orphan", "--base", "main"])
    assert r.returncode == 2 and r.stderr.startswith("quality error:")
    assert not os.path.exists(marker)
    assert events() == []
    assert not os.path.exists(os.path.join(str(proj), ".foundry", "outcomes.jsonl"))


# ------------------------------------------------------------------------------------------ AC-QMT-5
def _checkout_with(tmp_path, name, content, binary=False):
    co = tmp_path / "co"
    qd = co / ".foundry" / "quality"
    qd.mkdir(parents=True, exist_ok=True)
    mode = "wb" if (binary or isinstance(content, bytes)) else "w"
    with open(str(qd / name), mode) as f:
        f.write(content)
    return str(co)


def _parse(tmp_path, fixture, fmt, name="r.out"):
    fq = _fq()
    src = os.path.join(FIX, fixture)
    co = _checkout_with(tmp_path, name, open(src, "rb").read())
    return fq._read_and_parse(co, {"report": f".foundry/quality/{name}", "format": fmt})


def test_reports_are_read_safely_and_parsed_by_format(tmp_path, monkeypatch):
    fq = _fq()
    # (a) JUnit from pytest, node 22 and vitest: counts come from child elements
    assert _parse(tmp_path, "junit-pytest.xml", "junit-xml") == {"passed": 2, "failed": 2, "skipped": 2}
    assert _parse(tmp_path, "junit-node22.xml", "junit-xml") == {"passed": 1, "failed": 1, "skipped": 2}
    assert _parse(tmp_path, "junit-vitest.xml", "junit-xml") == {"passed": 2, "failed": 1, "skipped": 1}
    # (b) no testcase, and lines-valid 0, are unreadable
    assert _parse(tmp_path, "junit-empty.xml", "junit-xml") is None
    assert _parse(tmp_path, "cobertura-zero.xml", "cobertura-xml") is None
    # (c) Cobertura plus LCOV aggregate as sum covered / sum valid
    cob = _parse(tmp_path, "cobertura.xml", "cobertura-xml")
    lcov = _parse(tmp_path, "coverage.lcov", "lcov")
    assert (cob["covered"], cob["valid"]) == (8, 10) and (lcov["covered"], lcov["valid"]) == (2, 3)
    sarif = _parse(tmp_path, "ruff.sarif", "sarif")
    eslint = _parse(tmp_path, "eslint.json", "eslint-json")
    recipes = {"tests": [{"format": "junit-xml"}] * 0,
               "coverage": [{"format": "cobertura-xml"}, {"format": "lcov"}],
               "static": [{"format": "sarif"}], "complexity": [{"format": "sarif", "rule": "C901"}]}
    parsed = {"coverage": [cob, lcov], "static": [sarif], "complexity": [sarif]}
    status = {"tests": "no-recipe", "coverage": "ok", "static": "ok", "complexity": "ok"}
    v = fq._source_values(recipes, parsed, status)
    assert v["coverage_line_pct"] == round(10 / 13 * 100, 2)
    # (d) SARIF: findings, and static_errors unavailable; ESLint gives both
    assert v["static_findings"] == 3 and v["static_errors"] == "unavailable"
    # (e) complex_functions counts only the recipe rule
    assert v["complex_functions"] == 1
    recipes_es = {"static": [{"format": "eslint-json"}], "complexity": [{"format": "eslint-json", "rule": "complexity"}]}
    v2 = fq._source_values(recipes_es, {"static": [eslint], "complexity": [eslint]},
                           {"tests": "no-recipe", "coverage": "no-recipe", "static": "ok", "complexity": "ok"})
    assert (v2["static_findings"], v2["static_errors"], v2["complex_functions"]) == (3, 2, 1)
    # (g) duplication is unavailable without a duplication recipe
    assert v["duplication_pct"] == "unavailable"
    # (f) DOCTYPE and entity XML, an oversize report, a symlinked report and a symlinked quality dir
    doctype = b'<?xml version="1.0"?><!DOCTYPE a><testsuite><testcase name="a"/></testsuite>'
    entity = (b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "y">]><testsuite><testcase name="&x;"/></testsuite>')
    ok = b'<?xml version="1.0"?><testsuite><testcase name="a"/></testsuite>'
    rec = lambda co, n: fq._read_and_parse(co, {"report": f".foundry/quality/{n}", "format": "junit-xml"})  # noqa: E731
    assert rec(_checkout_with(tmp_path, "d.xml", doctype), "d.xml") is None
    assert rec(_checkout_with(tmp_path, "e.xml", entity), "e.xml") is None
    assert rec(_checkout_with(tmp_path, "ok.xml", ok), "ok.xml") == {"passed": 1, "failed": 0, "skipped": 0}
    assert fq.REPORT_CAP == 67108864
    monkeypatch.setattr(fq, "REPORT_CAP", 50)
    assert rec(_checkout_with(tmp_path, "big.xml", ok + b" " * 100), "big.xml") is None
    monkeypatch.undo()
    co = _checkout_with(tmp_path, "real.xml", ok)
    os.symlink(os.path.join(co, ".foundry", "quality", "real.xml"), os.path.join(co, ".foundry", "quality", "link.xml"))
    assert rec(co, "link.xml") is None
    co2 = tmp_path / "co2"
    (co2 / ".foundry").mkdir(parents=True)
    other = tmp_path / "other-dir"
    other.mkdir()
    (other / "x.xml").write_bytes(ok)
    os.symlink(str(other), str(co2 / ".foundry" / "quality"))
    assert rec(str(co2), "x.xml") is None
    # a malformed report is unreadable, never a guess
    assert rec(_checkout_with(tmp_path, "bad.xml", b"<testsuite><testcase"), "bad.xml") is None


# ------------------------------------------------------------------------------------------ AC-QMT-6
def _set(**kw):
    return kw


def test_source_statuses_follow_recipes_timeouts_and_reports(tmp_path):
    # (a) no recipes: the five recipe sources are no-profile
    repo = Repo(tmp_path, None, name="a")
    rc, _l, _e = cap(repo)
    d = events()[-1]["data"]
    assert rc == 0 and d["profile_id"] is None and d["recipes_sha256"] is None
    assert [d["sources"][k] for k in ("tests", "coverage", "static", "complexity", "duplication")] == ["no-profile"] * 5
    assert d["sources"]["size"] == "ok"
    # (b) a key with no recipes: no-recipe
    repo = Repo(tmp_path, junit_set(), name="b")
    cap(repo)
    s = events()[-1]["data"]["sources"]
    assert s["tests"] == "ok" and s["coverage"] == "no-recipe" and s["static"] == "no-recipe"
    # (c) one of two recipes times out: timeout
    rs = {"tests": [recipe("tests", copy_cmd(os.path.join(FIX, "junit-pytest.xml"), "a.xml"), "a.xml", "junit-xml"),
                    recipe("tests", "sleep 30", "b.xml", "junit-xml")]}
    repo = Repo(tmp_path, rs, name="c")
    cap(repo, timeout=1)
    ev = events()[-1]["data"]
    assert ev["sources"]["tests"] == "timeout" and ev["values"]["tests_passed"] == "unavailable"
    # (d)+(e) one of two coverage reports unreadable: the partial-coverage scenario
    shared = copy_cmd(os.path.join(FIX, "cobertura.xml"), "coverage.xml")
    junit = copy_cmd(os.path.join(FIX, "junit-pytest.xml"), "junit.xml")
    rs = {"tests": [recipe("tests", junit, "junit.xml", "junit-xml")],
          "coverage": [recipe("coverage", shared, "coverage.xml", "cobertura-xml"),
                       recipe("coverage", "true", "node.lcov", "lcov")]}
    repo = Repo(tmp_path, rs, name="d")
    cap(repo)
    d = events()[-1]["data"]
    assert d["sources"]["coverage"] == "report-unreadable" and d["values"]["coverage_line_pct"] == "unavailable"
    assert d["sources"]["tests"] == "ok" and d["values"]["tests_passed"] == 2
    by_source = {"tests": ("tests_passed", "tests_failed", "tests_skipped"), "coverage": ("coverage_line_pct",),
                 "static": ("static_findings", "static_errors"), "complexity": ("complex_functions",)}
    for src, keys in by_source.items():
        if d["sources"][src] != "ok":
            assert all(d["values"][k] == "unavailable" for k in keys), src
    # (f) a recipe that exits 1 with valid reports gives ok: the failing-tests scenario
    cmd = copy_cmd(os.path.join(FIX, "junit-two-fail-one-skip.xml"), "junit.xml", extra="exit 1")
    repo = Repo(tmp_path, {"tests": [recipe("tests", cmd, "junit.xml", "junit-xml")]}, name="f")
    cap(repo)
    d = events()[-1]["data"]
    assert d["sources"]["tests"] == "ok"
    assert (d["values"]["tests_passed"], d["values"]["tests_failed"], d["values"]["tests_skipped"]) == (1, 2, 1)


# ------------------------------------------------------------------------------------------ AC-QMT-7
def test_size_counts_tracked_regular_text_files_and_non_blank_lines(tmp_path):
    fq = _fq()
    repo = Repo(tmp_path, junit_set(), files={
        "a.txt": "x\n\ny\n  \nz",           # 3 non-blank lines, no final newline
        "b.txt": "\n\n \n",                 # 0 non-blank lines, still a file
        "bin.dat": "",                       # replaced below with NUL bytes
        "long.txt": "ab\n" * 5000,          # crosses the 8,192-byte probe
    })
    with open(os.path.join(repo.path, "bin.dat"), "wb") as f:
        f.write(b"ab\x00cd\nef\n")
    os.symlink("a.txt", os.path.join(repo.path, "link.txt"))
    repo.commit("fixtures")
    tracked = fq._tracked_paths(repo.path)
    assert "link.txt" in tracked and "bin.dat" in tracked
    files, lines = fq.compute_size(repo.path, tracked)
    base_files, base_lines = fq.compute_size(repo.path, ["app.py", ".foundry/quality-reports.yaml"])
    expected_files = 4 + 0  # app.py, quality-reports.yaml, a.txt, b.txt, long.txt, minus none -> counted below
    del expected_files
    names = [p for p in tracked if p not in ("bin.dat", "link.txt")]
    assert files == len(names)
    assert lines == base_lines + 3 + 0 + 5000
    assert base_files == 2
    cap(repo)
    d = events()[-1]["data"]
    assert d["sources"]["size"] == "ok"
    assert (d["values"]["size_files"], d["values"]["size_lines"]) == (files, lines)


# ------------------------------------------------------------------------------------------ AC-QMT-8
DIFF = """diff --git a/app.py b/app.py
index 111..222 100644
--- a/app.py
+++ b/app.py
@@ -3,0 +4,3 @@ def f():
+one
+++ two
+three
@@ -10 +13 @@
-old
+new
@@ -20,2 +22,0 @@
-gone
-gone2
diff --git a/img.png b/img.png
index 1..2 100644
Binary files a/img.png and b/img.png differ
diff --git a/dead.py b/dead.py
deleted file mode 100644
--- a/dead.py
+++ /dev/null
@@ -1,2 +0,0 @@
-a
-b
diff --git a/old.py b/new.py
similarity index 90%
rename from old.py
rename to new.py
--- a/old.py
+++ b/new.py
@@ -2 +2 @@
-x
+y
diff --git "a/caf\\303\\251.py" "b/caf\\303\\251.py"
--- "a/caf\\303\\251.py"
+++ "b/caf\\303\\251.py"
@@ -1 +1,2 @@
-q
+q1
+q2
diff --git a/sp ace.py b/sp ace.py
--- a/sp ace.py\t
+++ b/sp ace.py\t
@@ -5 +5 @@
-m
+n
"""


def test_pr_head_new_code_view_against_merge_base(tmp_path):
    fq = _fq()
    # (a) added-line parsing
    added = fq.parse_added_lines(DIFF)
    assert added == {"app.py": {4, 5, 6, 13}, "new.py": {2}, "café.py": {1, 2}, "sp ace.py": {5}}
    # (b) path mapping
    real = tmp_path / "real"
    (real / "pkg").mkdir(parents=True)
    (real / "pkg" / "mod one.py").write_text("x\n")
    (real / "pkg" / "m.py").write_text("x\n")
    link = tmp_path / "link"
    os.symlink(str(real), str(link))
    tracked = {"pkg/mod one.py", "pkg/m.py"}
    creal = os.path.realpath(str(link))
    assert fq.map_path(f"file://{link}/pkg/mod%20one.py", str(link), creal, tracked) == "pkg/mod one.py"
    assert fq.map_path(f"file://localhost{link}/pkg/m.py", str(link), creal, tracked) == "pkg/m.py"
    assert fq.map_path("pkg/m.py", str(link), creal, tracked) == "pkg/m.py"
    assert fq.map_path("m.py", str(real / "pkg"), creal, tracked) == "pkg/m.py"
    assert fq.map_path("/elsewhere/pkg/m.py", str(link), creal, tracked) is None
    assert fq.map_path("pkg/missing.py", str(link), creal, tracked) is None
    # (c)+(d)+(g) end to end: the head adds lines 4-6 of app.py
    cob = _cobertura("app.py", {1: 1, 2: 1, 3: 0, 4: 1, 5: 0, 6: 1})
    reports = tmp_path / "reports"
    write(reports / "cov.xml", cob)
    shutil.copy(os.path.join(FIX, "ruff.sarif"), str(reports / "ruff.sarif"))
    rs = {"coverage": [recipe("coverage", copy_cmd(str(reports / "cov.xml"), "coverage.xml"), "coverage.xml",
                              "cobertura-xml")],
          "static": [recipe("static", copy_cmd(str(reports / "ruff.sarif"), "ruff.sarif"), "ruff.sarif", "sarif")]}
    repo = Repo(tmp_path, rs)
    git(repo.path, "checkout", "-q", "-b", "feat")
    write(os.path.join(repo.path, "app.py"), "a = 1\nb = 2\nc = 3\nd = 4\ne = 5\nf = 6\n")
    repo.commit("feat")
    rc, lines, _e = cap(repo, scope="pr", commit="feat", base="main")
    base_ev, head_ev = events()
    v = head_ev["data"]["values"]
    assert (v["new_lines_coverable"], v["new_lines_covered"], v["new_code_coverage_pct"]) == (3, 2, 66.67)
    assert v["new_static_findings"] == 2  # findings at lines 5 and 6 only; line 2 is old code
    assert v["static_findings"] == 3
    for k in ("new_lines_coverable", "new_lines_covered", "new_code_coverage_pct", "new_static_findings"):
        assert base_ev["data"]["values"][k] == "unavailable"
    rc, _l, _e = cap(repo, commit="feat", version="2.0.0")
    assert events()[-1]["data"]["scope"] == "release"
    assert all(events()[-1]["data"]["values"][k] == "unavailable"
               for k in ("new_lines_coverable", "new_lines_covered", "new_code_coverage_pct", "new_static_findings"))
    # (e) a report whose entries map to no tracked path gives unavailable, not 0
    write(reports / "ruff.sarif", json.dumps({"runs": [{"results": [
        {"ruleId": "F401", "locations": [{"physicalLocation": {"artifactLocation": {
            "uri": f"file:///tmp/zz-{i}/app.py"}, "region": {"startLine": 5}}}]} for i in range(3)]}]}))
    write(reports / "cov.xml", _cobertura("/tmp/zz/other.py", {1: 1}))
    repo.commit("noop") if False else None
    repo2 = Repo(tmp_path, rs, name="w2")
    git(repo2.path, "checkout", "-q", "-b", "feat")
    write(os.path.join(repo2.path, "app.py"), "a = 1\nb = 2\nc = 3\nd = 4\ne = 5\nf = 6\n")
    repo2.commit("feat")
    cap(repo2, scope="pr", commit="feat", base="main")
    v = events()[-1]["data"]["values"]
    assert v["static_findings"] == 3 and v["new_static_findings"] == "unavailable"
    assert v["new_lines_coverable"] == "unavailable" and v["new_code_coverage_pct"] == "unavailable"
    # (f) zero coverable lines: the percentage is unavailable
    write(reports / "cov.xml", _cobertura("app.py", {1: 1, 2: 1, 3: 0}))
    repo3 = Repo(tmp_path, rs, name="w3")
    git(repo3.path, "checkout", "-q", "-b", "feat")
    write(os.path.join(repo3.path, "app.py"), "a = 1\nb = 2\nc = 3\nd = 4\n")
    repo3.commit("feat")
    cap(repo3, scope="pr", commit="feat", base="main")
    v = events()[-1]["data"]["values"]
    assert v["new_lines_coverable"] == 0 and v["new_lines_covered"] == 0
    assert v["new_code_coverage_pct"] == "unavailable"


def _cobertura(filename, hits):
    lines = "".join(f'<line number="{n}" hits="{h}"/>' for n, h in hits.items())
    covered = sum(1 for h in hits.values() if h > 0)
    return (f'<?xml version="1.0" ?><coverage lines-valid="{len(hits)}" lines-covered="{covered}">'
            f'<packages><package><classes><class filename="{filename}"><lines>{lines}</lines></class>'
            f'</classes></package></packages></coverage>')


# ------------------------------------------------------------------------------------------ ledger seeding
def seed_merge(repo, pr, head, merge_commit, status="merged"):
    data = dict(status=status, blocked_class=None, pr=pr, repo=repo, merge_commit=merge_commit, reverts=None,
                change_class=None, head_ref=None, head=head)
    ev, why = _fo().append_event("merge.result", data, {"repo": repo}, source="test")
    assert ev, why


def seed_tag(version, ok=True):
    ev, why = _fo().append_event("release.verify", {"check": "tag-pin", "ok": ok, "version": version},
                                 {"release": f"v{version}"}, source="test")
    assert ev, why


def seed_snapshot(repo, scope, commit, base=None, values=None, sha="a" * 64, release=None, sources=None):
    data = {"commit": commit, "scope": scope, "base_commit": base, "profile_id": "repo-local",
            "recipes_sha256": sha, "values": values or {"tests_passed": 10, "coverage_line_pct": 50.0},
            "sources": sources or {"tests": "ok"}}
    prov = {"repo": repo, "commit": commit}
    if release:
        prov["release"] = release
    ev, why = _fo().append_event("quality.snapshot", data, prov, source="foundry-quality")
    assert ev, why
    return ev


C = [("%040x" % i) for i in range(1, 12)]


# ------------------------------------------------------------------------------------------ AC-QMT-9
def test_pr_and_release_delta_functions_and_verb(tmp_path, proj):
    fq = _fq()
    # (a) delta per key, rounding and unavailable
    assert fq.delta({"a": 10, "b": 1.005, "c": "unavailable", "d": 5}, {"a": 4, "b": 0.5, "c": 1, "d": "unavailable"}) \
        == {"a": 6, "b": 0.5, "c": "unavailable", "d": "unavailable"}
    # (b) pr_delta: through the last merged merge.result and the pr-head base_commit
    seed_merge("acme/widget", 7, C[1], C[2])
    seed_merge("acme/widget", 7, C[3], C[4])  # a later merge of the same PR wins (fix round)
    seed_snapshot("acme/widget", "pr-base", C[0], base=C[0], values={"tests_passed": 8, "coverage_line_pct": 40.0})
    seed_snapshot("acme/widget", "pr-head", C[1], base=C[0], values={"tests_passed": 1, "coverage_line_pct": 1.0})
    seed_snapshot("acme/widget", "pr-head", C[3], base=C[0], values={"tests_passed": 11, "coverage_line_pct": 45.5})
    got = fq.pr_delta("acme/widget", 7)
    assert set(got) == {"from", "to", "recipes_changed", "values"}
    assert got["recipes_changed"] is False
    assert got["values"] == {"coverage_line_pct": 5.5, "tests_passed": 3}
    assert fq.pr_delta("acme/widget", 8) is None and fq.pr_delta("other/repo", 7) is None
    # (c) release_delta: the previous release is the highest lower tag-pin version; no skip when missing
    for v in ("1.3.0", "1.4.0", "1.5.0"):
        seed_tag(v)
    seed_tag("1.4.5", ok=False)
    seed_snapshot("acme/widget", "release", C[5], release="v1.3.0", values={"tests_passed": 1})
    seed_snapshot("acme/widget", "release", C[6], release="v1.5.0", values={"tests_passed": 9})
    assert fq.release_delta(None, "1.5.0") is None          # v1.4.0 has no snapshot: no skip to 1.3.0
    seed_snapshot("acme/widget", "release", C[7], release="v1.4.0", values={"tests_passed": 4})
    rd = fq.release_delta(None, "1.5.0")
    assert set(rd) == {"from", "to", "recipes_changed", "values", "version", "prev_version"}
    assert (rd["version"], rd["prev_version"], rd["values"]) == ("1.5.0", "1.4.0", {"tests_passed": 5})
    explicit = fq.release_delta(None, "1.5.0", "1.3.0")
    assert explicit["prev_version"] == "1.3.0" and explicit["values"] == {"tests_passed": 8}
    assert fq.release_delta(None, "1.3.0") is None          # no lower tagged version
    # (d) different recipe hashes: recipes_changed and all unavailable
    seed_snapshot("acme/widget", "release", C[8], release="v1.6.0", sha="b" * 64, values={"tests_passed": 2})
    seed_tag("1.6.0")
    seed_snapshot("acme/widget", "release", C[9], release="v1.5.0", sha="c" * 64, values={"tests_passed": 3})
    rd = fq.release_delta(None, "1.6.0")
    assert rd["recipes_changed"] is True and set(rd["values"].values()) == {"unavailable"}
    # (e) the verb prints the object and exits 2 with a message for None
    r = run_cli(["delta", "--pr", "7", "--repo", "acme/widget", "--json"])
    assert r.returncode == 0 and set(json.loads(r.stdout)) == {"from", "to", "recipes_changed", "values"}
    r = run_cli(["delta", "--version", "1.5.0", "--prev", "1.3.0", "--json"])
    assert r.returncode == 0 and json.loads(r.stdout)["prev_version"] == "1.3.0"
    r = run_cli(["delta", "--pr", "99", "--repo", "acme/widget", "--json"])
    assert r.returncode == 2 and r.stderr.strip() == "quality error: no snapshot" and r.stdout == ""
    # (f) the ledger and the repo tree are byte-identical after each call
    before_ledger = tree_snapshot(str(proj))
    cwd = tmp_path / "cwdtree"
    cwd.mkdir()
    (cwd / "f.txt").write_text("x")
    before_cwd = tree_snapshot(str(cwd))
    fq.pr_delta("acme/widget", 7)
    fq.release_delta(None, "1.5.0")
    fq.pending()
    run_cli(["delta", "--pr", "7", "--repo", "acme/widget", "--json"], cwd=str(cwd))
    run_cli(["pending", "--json"], cwd=str(cwd))
    assert tree_snapshot(str(proj)) == before_ledger and tree_snapshot(str(cwd)) == before_cwd


# ------------------------------------------------------------------------------------------ AC-QMT-10
def test_pending_lists_unmeasured_merged_heads_and_releases(tmp_path, proj):
    fq = _fq()
    # (a) the fix-round scenario: a head with no pr-head snapshot is listed with its merge commit
    seed_merge("acme/widget", 1, C[1], C[2])
    seed_snapshot("acme/widget", "pr-base", C[0], base=C[0])
    seed_snapshot("acme/widget", "pr-head", C[10], base=C[0])          # measured H1 (an older head)
    seed_merge("acme/widget", 1, C[3], C[4])                           # the merge result names H2
    # (b) a pr-head snapshot without its pr-base is listed
    seed_merge("acme/widget", 2, C[5], C[6])
    seed_snapshot("acme/widget", "pr-head", C[5], base=C[7])
    # (c) a PR with both is not listed
    seed_merge("acme/widget", 3, C[8], C[9])
    seed_snapshot("acme/widget", "pr-base", C[1], base=C[1])
    seed_snapshot("acme/widget", "pr-head", C[8], base=C[1])
    # (d) two merge.result events for one PR give one entry
    seed_merge("acme/widget", 1, C[3], C[4])
    # a blocked result does not count
    seed_merge("acme/widget", 4, C[2], None, status="blocked")
    # (e) a tag-pin version with no release snapshot is listed
    seed_tag("1.2.0")
    seed_tag("1.3.0")
    seed_tag("1.9.0", ok=False)
    seed_snapshot("acme/widget", "release", C[9], release="v1.2.0")
    # the retro repo set decides which snapshots count (charter adopter-quality-capture, AC-AQC-5)
    write(proj / ".claude" / "foundry-project.json", json.dumps({"retro": {"repos": ["acme/widget"]}}))
    before = tree_snapshot(str(proj))
    got = fq.pending()
    assert set(got) == {"prs", "releases"}
    assert got["prs"] == [
        {"repo": "acme/widget", "pr": 2, "head": C[5], "merge_commit": C[6]},
        {"repo": "acme/widget", "pr": 1, "head": C[3], "merge_commit": C[4]},
    ]
    assert got["releases"] == [{"version": "1.3.0", "kind": "version"}]
    # (f) exit 0 and no file written
    r = run_cli(["pending", "--json"])
    assert r.returncode == 0 and json.loads(r.stdout) == got
    assert tree_snapshot(str(proj)) == before


# ------------------------------------------------------------------------------------------ AC-QMT-11
def _section(text, heading):
    m = re.search(rf"^{re.escape(heading)}\s*$", text, re.M)
    assert m, heading
    rest = text[m.end():]
    nxt = re.search(r"^## ", rest, re.M)
    return rest[:nxt.start()] if nxt else rest


def test_dispatch_and_cut_release_skills_name_the_capture_steps():
    dispatch = open(os.path.join(ROOT, "skills", "dispatch", "SKILL.md"), encoding="utf-8").read()
    sec = _section(dispatch, "## Procedure (single atom)")
    step2 = re.search(r"^2\. .*?(?=^3\. )", sec, re.M | re.S).group(0)
    flat = re.sub(r"\s*\n\s*>?\s*", " ", step2)
    # (a) the capture sentence precedes the one naming gh pr create
    cap_at = flat.index("foundry-quality.py")
    assert "capture --scope pr --commit HEAD --base <PR target branch>" in flat
    assert cap_at < flat.index("gh pr create")
    assert "capture --scope pr" in flat[cap_at:cap_at + 300]
    release = open(os.path.join(ROOT, "skills", "cut-release", "SKILL.md"), encoding="utf-8").read()
    proc = _section(release, "## Procedure")
    step3 = re.search(r"^3\. .*?(?=^4\. )", proc, re.M | re.S).group(0)
    subs = re.split(r"^   (?=\d+\. )", step3, flags=re.M)[1:]
    numbered = {int(re.match(r"(\d+)\.", s).group(1)): s for s in subs}
    verify_n = [n for n, s in numbered.items() if "--verify-tag" in s and "foundry-cut-release.py" in s][0]
    capture_n = [n for n, s in numbered.items()
                 if "foundry-quality.py" in s and "capture --scope release --commit vX.Y.Z --version X.Y.Z" in s]
    # (b) the capture sub-step comes after the --verify-tag sub-step
    assert len(capture_n) == 1 and capture_n[0] > verify_n
    # (c) every step or sub-step naming foundry-retro.py release comes after the capture sub-step
    for n, s in numbered.items():
        if "foundry-retro.py release" in s:
            assert n > capture_n[0]
    capture_at = proc.index("capture --scope release")
    for m in re.finditer(r"foundry-retro\.py release", proc):
        assert m.start() > capture_at


# ------------------------------------------------------------------------------------------ AC-QMT-12
def test_cli_runs_only_recipe_commands_and_stores_only_numbers(tmp_path, monkeypatch, capsys, proj):
    fq = _fq()
    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    marker = str(tmp_path / "m.txt")
    cmd = copy_cmd(os.path.join(FIX, "junit-pytest.xml"), "junit.xml", marker,
                   extra=f"echo {token}; echo {token} >&2")
    rs = {"tests": [recipe("tests", cmd, "junit.xml", "junit-xml")],
          "static": [recipe("static", copy_cmd(os.path.join(FIX, "ruff.sarif"), "ruff.sarif"), "ruff.sarif", "sarif")]}
    repo = Repo(tmp_path, rs)
    git(repo.path, "checkout", "-q", "-b", "feat")
    write(os.path.join(repo.path, "app.py"), "a = 1\nb = 2\nc = 3\nd = 4\n")
    repo.commit("feat")
    seen = []
    real_run = fq._run_command

    def spy(command, cwd, env, timeout):
        seen.append(command)
        return real_run(command, cwd, env, timeout)

    monkeypatch.setattr(fq, "_run_command", spy)
    rc, lines, err = cap(repo, scope="pr", commit="feat", base="main", pr=7)
    rc2, lines2, err2 = cap(repo, commit="feat", version="3.0.0")
    # (a) only recipe command strings reach the shell runner, and no other shell start exists
    allowed = {r["command"] for k in rs for r in rs[k]}
    assert seen and set(seen) == allowed
    src = open(os.path.join(SCRIPTS, "foundry_quality.py"), encoding="utf-8").read()
    assert src.count("subprocess.Popen(") == 1 and "shell=True" not in src and "os.system" not in src
    # (b) a token-shaped string printed by a recipe is in no output and no event
    blob = "\n".join(lines + lines2) + err + err2 + json.dumps(events())
    assert token not in blob
    # (c) the event key sets
    evs = events()
    assert len(evs) == 3
    base = {"commit", "scope", "base_commit", "profile_id", "recipes_sha256", "values", "sources"}
    for ev in evs:
        d, p = ev["data"], ev["provenance"]
        has_pr = ev["data"]["scope"] != "release"
        assert set(d) == base | ({"pr"} if has_pr else set())
        assert set(p) == {"repo", "commit"} | ({"pr_url"} if has_pr else {"release"})
        assert set(d["values"]) <= set(fq.VALUE_KEYS) and set(d["sources"]) <= set(fq.SOURCE_KEYS)
        assert all(v == "unavailable" or (isinstance(v, (int, float)) and not isinstance(v, bool))
                   for v in d["values"].values())
        assert ev["source"] == "foundry-quality"
    # (d) the floor entries (parsed JSON)
    floor = json.load(open(os.path.join(ROOT, "cli", "permission-floor.json"), encoding="utf-8"))
    verify_rule = [e for e in floor["entries"] if e["rule"].endswith("scripts/foundry-verify.py:*)")][0]
    mine = [e for e in floor["entries"] if e["rule"].endswith("scripts/foundry-quality.py:*)")]
    assert len(mine) == 1 and mine[0]["tier"] == verify_rule["tier"] == "allow"
    assert mine[0]["rule"] == verify_rule["rule"].replace("foundry-verify.py", "foundry-quality.py")
    assert [e for e in floor["not_invoked"] if e["script"] == "foundry_quality.py"]
    # (e) the docs copy is byte-identical
    with open(os.path.join(ROOT, "cli", "permission-floor.json"), "rb") as a, \
            open(os.path.join(ROOT, "docs", "permission-floor.json"), "rb") as b:
        assert a.read() == b.read()


# ------------------------------------------------------------------------------------------ AC-QMT-13
def _plugin_root_with_profile(tmp_path, marker):
    """A copy of the plugin parts the loader needs, with a python-uv-lib profile whose commands copy fixtures."""
    plug = tmp_path / "plug"
    os.makedirs(str(plug / ".claude-plugin"))
    shutil.copy(os.path.join(ROOT, ".claude-plugin", "plugin.json"), str(plug / ".claude-plugin" / "plugin.json"))
    os.makedirs(str(plug / "schema"))
    shutil.copy(SCHEMA_PATH, str(plug / "schema" / "stack-profile.schema.json"))
    dest = plug / "packs" / "stack-profiles" / "python-uv-lib"
    shutil.copytree(os.path.join(PROFILES, "python-uv-lib"), str(dest))
    ypath = dest / "stack-profile.yaml"
    doc = yaml.safe_load(ypath.read_text(encoding="utf-8"))
    cmd = copy_cmd(os.path.join(FIX, "junit-pytest.xml"), "junit.xml", marker)
    doc["quality_reports"] = {"tests": [recipe("tests", cmd, "junit.xml", "junit-xml")]}
    # keep the header comment out: only the parsed content matters for the loader
    ypath.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return str(plug), doc


def _lock_for(repo_path, plug, doc):
    sp = _load_loader()
    ypath = os.path.join(plug, "packs", "stack-profiles", "python-uv-lib", "stack-profile.yaml")
    pdir = os.path.dirname(ypath)
    ent = {"id": "python-uv-lib", "version": doc["version"], "sha256": sp.content_sha256(ypath)}
    sv = sp._standing_versions_sha256_of(pdir, doc)
    if sv:
        ent["standing_versions_sha256"] = sv
    write(os.path.join(repo_path, ".foundry", "stack-profile.lock"), json.dumps({"schema_version": 1, "profiles": [ent]}))


def test_recipes_come_from_pinned_profile_or_trusted_tree_with_hash(tmp_path, monkeypatch, capsys):
    fq = _fq()
    # (a) a locked profile with quality_reports wins over a repo-local file
    m_profile, m_file = str(tmp_path / "mp.txt"), str(tmp_path / "mf.txt")
    plug, doc = _plugin_root_with_profile(tmp_path, m_profile)
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", plug)
    repo = Repo(tmp_path, junit_set(marker=m_file), name="a")
    _lock_for(repo.path, plug, doc)
    cap(repo)
    d = events()[-1]["data"]
    assert d["profile_id"] == "python-uv-lib" and os.path.exists(m_profile) and not os.path.exists(m_file)
    assert d["recipes_sha256"] == hashlib.sha256(json.dumps(
        doc["quality_reports"], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT")
    # (b) without a lock the file of origin/HEAD is used; a different file at the measured commit is ignored
    m_trusted, m_head = str(tmp_path / "t.txt"), str(tmp_path / "h.txt")
    repo = Repo(tmp_path, junit_set(marker=m_head), name="b")             # local main: the "head" file
    git(repo.path, "checkout", "-q", "-b", "trusted")
    repo.set_recipes(junit_set(marker=m_trusted))
    git(repo.path, "update-ref", "refs/remotes/origin/main", "refs/heads/trusted")
    git(repo.path, "checkout", "-q", "-b", "measured", "main")
    repo.set_recipes(junit_set(marker=m_head + ".measured"))
    cap(repo, commit="measured")
    d = events()[-1]["data"]
    assert d["profile_id"] == "repo-local" and open(m_trusted).read().split() == ["x"]
    assert not os.path.exists(m_head) and not os.path.exists(m_head + ".measured")
    # (c) without origin/HEAD refs/heads/main is used
    m_main = str(tmp_path / "main.txt")
    repo = Repo(tmp_path, junit_set(marker=m_main), name="c")
    git(repo.path, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
    git(repo.path, "update-ref", "-d", "refs/remotes/origin/main")
    git(repo.path, "checkout", "-q", "-b", "measured")
    repo.set_recipes(junit_set(marker=m_main + ".measured"))
    cap(repo, commit="measured")
    assert events()[-1]["data"]["profile_id"] == "repo-local" and open(m_main).read().split() == ["x"]
    assert not os.path.exists(m_main + ".measured")
    # (d) an invalid file prints a reason and gives no recipes
    repo = Repo(tmp_path, {"complexity": [dict(RECIPE_OK, format="sarif")]}, name="d")
    rc, _l, err = cap(repo)
    d = events()[-1]["data"]
    assert "recipe file invalid" in err and d["profile_id"] is None and d["recipes_sha256"] is None
    assert d["sources"]["tests"] == "no-profile"
    # a lock that does not resolve prints a reason and falls through (here: nothing to fall to)
    repo = Repo(tmp_path, None, name="d2")
    write(os.path.join(repo.path, ".foundry", "stack-profile.lock"),
          json.dumps({"schema_version": 1, "profiles": [{"id": "python-uv-lib", "version": "9.9.9", "sha256": "0" * 64}]}))
    rc, _l, err = cap(repo)
    d = events()[-1]["data"]
    assert "stack profile not used" in err and d["profile_id"] is None and d["recipes_sha256"] is None
    # (e) recipes_sha256 is the digest of the canonical JSON, null with no recipes
    rs = junit_set()
    assert fq.recipes_sha256(rs) == hashlib.sha256(json.dumps(rs, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    repo = Repo(tmp_path, rs, name="e")
    cap(repo)
    assert events()[-1]["data"]["recipes_sha256"] == fq.recipes_sha256(rs)


# ------------------------------------------------------------------------------------------ AC-QMT-14
def test_capture_appends_keyed_snapshots_and_fails_open(tmp_path, proj, capsys):
    fq = _fq()
    marker = str(tmp_path / "m.txt")
    repo = Repo(tmp_path, junit_set(marker=marker))
    git(repo.path, "checkout", "-q", "-b", "feat")
    write(os.path.join(repo.path, "app.py"), "a = 1\nb = 2\nc = 3\nd = 4\n")
    head = repo.commit("feat")
    # (a) a pr capture appends pr-base and pr-head with base_commit M; pr and pr_url only with --pr
    rc, lines, _e = cap(repo, scope="pr", commit="feat", base="main")
    evs = events()
    assert rc == 0 and [ln.split("\t")[0] for ln in lines] == ["pr-base", "pr-head"]
    assert [ln.split("\t")[1] for ln in lines] == [e["event_id"] for e in evs]
    assert all("pr" not in e["data"] and "pr_url" not in e["provenance"] for e in evs)
    assert evs[1]["data"]["commit"] == head and evs[1]["data"]["base_commit"] == repo.head("main")
    assert evs[0]["data"]["base_commit"] == evs[0]["data"]["commit"]
    rc, lines, _e = cap(repo, scope="pr", commit="feat", base="main", pr=12, repo="acme/other")
    new = events()[2:]
    assert all(e["data"]["pr"] == 12 and e["provenance"]["pr_url"] == "https://github.com/acme/other/pull/12" for e in new)
    # (b) a release capture sets release v<v> and base_commit null
    rc, lines, _e = cap(repo, commit="feat", version="4.5.6")
    ev = events()[-1]
    assert ev["provenance"]["release"] == "v4.5.6" and ev["data"]["base_commit"] is None
    assert ev["data"]["scope"] == "release" and ev["provenance"]["repo"] == "acme/widget"
    # (c) repo from --repo, from an HTTPS origin with user:password, and from an SSH origin
    assert fq.repo_slug(repo.path, "acme/x") == "acme/x"
    git(repo.path, "remote", "set-url", "origin", "https://user:pw@github.com/acme/widget.git")
    assert fq.repo_slug(repo.path) == "acme/widget"
    git(repo.path, "remote", "set-url", "origin", "git@github.com:acme/widget.git")
    assert fq.repo_slug(repo.path) == "acme/widget"
    git(repo.path, "remote", "set-url", "origin", "https://gitlab.com/acme/widget.git")
    assert fq.repo_slug(repo.path) is None
    before = open(marker).read()
    r = run_cli(["capture", "--scope", "release", "--commit", "feat", "--version", "9.9.9", "--repo-dir", repo.path])
    assert r.returncode == 2 and r.stderr.startswith("quality error:") and open(marker).read() == before
    # (d) the same key again: no recipe runs, the stored event id is printed; a changed recipe set captures again
    runs = len(open(marker).read().split())
    rc, lines, _e = cap(repo, commit="feat", version="4.5.6")
    assert len(open(marker).read().split()) == runs
    assert lines == [f"release\t{ev['event_id']}"]
    assert len(events()) == 5
    git(repo.path, "checkout", "-q", "main")
    repo.set_recipes(junit_set(marker=marker, src=os.path.join(FIX, "junit-vitest.xml")))
    repo.set_origin_head()  # the trusted tree is origin/HEAD: a recipe change counts once it is merged
    rc, lines, _e = cap(repo, commit="feat", version="4.5.6")
    assert len(open(marker).read().split()) == runs + 1 and len(events()) == 6
    assert events()[-1]["data"]["recipes_sha256"] != ev["data"]["recipes_sha256"]
    # (f) the events landed in the CLAUDE_PROJECT_DIR ledger, not in the repo dir or a checkout
    assert os.path.exists(os.path.join(str(proj), ".foundry", "outcomes.jsonl"))
    assert not os.path.exists(os.path.join(repo.path, ".foundry", "outcomes.jsonl"))
    # (e) an unwritable ledger: the write report on stderr, write-failed on stdout, exit 0
    repo2 = Repo(tmp_path, junit_set(), name="w2")
    shutil.rmtree(str(proj))
    proj.mkdir()
    (proj / ".foundry").write_text("not a directory")
    capsys.readouterr()
    import io
    out, err = io.StringIO(), io.StringIO()
    old_err = sys.stderr
    sys.stderr = err
    try:
        rc = fq.capture("release", "HEAD", version="1.0.0", repo="acme/widget", repo_dir=repo2.path, out=out, err=io.StringIO())
    finally:
        sys.stderr = old_err
    assert rc == 0 and out.getvalue() == "release\twrite-failed\n"
    assert "outcome-ledger: write failed" in err.getvalue()
