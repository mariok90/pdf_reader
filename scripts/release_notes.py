"""Gibt den Changelog-Abschnitt einer Version aus und prüft, dass sie zur App-Version passt.

Aufruf: python scripts/release_notes.py v1.0.0 > notes.md
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def app_version() -> str:
    text = (ROOT / "pdfreader" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'__version__\s*=\s*"([^"]+)"', text).group(1)


def changelog_section(version: str) -> str:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|^\[[^\]]+\]: |\Z)",
                  text, re.S | re.M)
    if not m or not m.group(1).strip():
        raise SystemExit(f"Kein Eintrag für Version {version} in CHANGELOG.md")
    return m.group(1).strip()


def main() -> None:
    tag = sys.argv[1]
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise SystemExit(f"Ungültige Version „{tag}“ – erwartet z. B. v1.2.3")
    version = tag[1:]
    if version != app_version():
        raise SystemExit(f"Version {version} passt nicht zu pdfreader/__init__.py ({app_version()})")
    sys.stdout.reconfigure(encoding="utf-8")
    print(changelog_section(version))


if __name__ == "__main__":
    main()
