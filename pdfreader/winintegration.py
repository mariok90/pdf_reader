"""Windows: prüfen, ob der Installer das Programm als PDF-Programm angemeldet hat,
und die passende Seite in den Windows-Einstellungen öffnen."""
from __future__ import annotations

import os
import sys

REG_NAME = "PDF-Reader"  # muss zu RegName in installer/PDFReader.iss passen


def registration_scope() -> str | None:
    """'user' oder 'machine', wenn das Programm unter RegisteredApplications steht, sonst None."""
    if sys.platform != "win32":
        return None
    import winreg

    for hive, scope in ((winreg.HKEY_CURRENT_USER, "user"), (winreg.HKEY_LOCAL_MACHINE, "machine")):
        try:
            with winreg.OpenKey(hive, r"Software\RegisteredApplications") as key:
                winreg.QueryValueEx(key, REG_NAME)
                return scope
        except OSError:
            continue
    return None


def default_apps_uri(scope: str | None) -> str:
    if scope == "user":
        return f"ms-settings:defaultapps?registeredAppUser={REG_NAME}"
    if scope == "machine":
        return f"ms-settings:defaultapps?registeredAppMachine={REG_NAME}"
    return "ms-settings:defaultapps"


def open_default_apps_settings(scope: str | None) -> None:
    os.startfile(default_apps_uri(scope))  # type: ignore[attr-defined]  # nur unter Windows
