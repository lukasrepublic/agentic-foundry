"""1.20.0: the signing verbs are retired. Each script stub prints the message, exits 0, writes nothing."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STUBS = {
    "foundry-authorize.py": "/foundry:authorize is retired",
    "foundry-amend.py": "/foundry:amend is retired",
}


def _snapshot(d: Path):
    return sorted((p.relative_to(d).as_posix(), p.read_bytes()) for p in d.rglob("*") if p.is_file())


def test_script_stubs_print_retirement_and_write_nothing():
    for name, needle in STUBS.items():
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "spec.md").write_text("x\n")
            before = _snapshot(d)
            proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / name), "--spec", "spec.md", "--yes"],
                cwd=td, capture_output=True, text=True,
            )
            assert proc.returncode == 0, proc.stderr
            assert needle in proc.stdout
            assert "spec-review" in proc.stdout
            assert _snapshot(d) == before


def test_skill_stubs_say_retired_and_keep_name():
    for verb in ("authorize", "authorize-release", "amend"):
        text = (ROOT / "skills" / verb / "SKILL.md").read_text()
        assert f"name: {verb}\n" in text
        assert "retired in 1.20.0" in text
        assert "/foundry:spec-review" in text
