import subprocess
import sys
from pathlib import Path

from pdfreader import __version__

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "release_notes.py"


def run(tag):
    return subprocess.run([sys.executable, str(SCRIPT), tag], capture_output=True, text=True)


def test_current_version_has_changelog():
    r = run(f"v{__version__}")
    assert r.returncode == 0, r.stderr
    assert "### Neu" in r.stdout


def test_wrong_version_rejected():
    assert run("v99.0.0").returncode != 0
    assert run("1.0").returncode != 0
