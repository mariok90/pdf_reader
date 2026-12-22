import subprocess
import sys
from pathlib import Path

from pdfreader import __version__

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "release_notes.py"


def run(tag):
    return subprocess.run([sys.executable, str(SCRIPT), tag], capture_output=True, text=True,
                          encoding="utf-8")  # Changelog enthält Emojis; Windows nimmt sonst cp1252


def test_current_version_has_changelog():
    r = run(f"v{__version__}")
    assert r.returncode == 0, r.stderr
    assert "### " in r.stdout  # mindestens ein Abschnitt (Neu, Geändert oder Behoben)


def test_wrong_version_rejected():
    assert run("v99.0.0").returncode != 0
    assert run("1.0").returncode != 0
