"""Auto-Updater: Versionsvergleich, Auswahl der Datei, Dialog und Download (ohne Internet)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


import pytest
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication

from pdfreader import updater as up

ASSETS = [
    {"name": "PDFReader-v1.6.0-windows.zip", "browser_download_url": "https://x/zip", "size": 10},
    {"name": "PDFReader-v1.6.0.exe", "browser_download_url": "https://x/exe", "size": 11},
    {"name": "PDFReader-Setup-v1.6.0.exe", "browser_download_url": "https://x/setup", "size": 12},
    {"name": "PDFReader-v1.6.0-mac-apple-silicon.dmg", "browser_download_url": "https://x/arm", "size": 13},
    {"name": "PDFReader-v1.6.0-mac-intel.dmg", "browser_download_url": "https://x/intel", "size": 14},
]
RELEASE = {"tag_name": "v1.6.0", "body": "### Neu\n- Etwas\n\n---\n**Download:** …",
           "html_url": "https://github.com/mariok90/pdf_reader/releases/tag/v1.6.0", "assets": ASSETS}


def test_versions():
    assert up.parse_version("v1.10.2") == (1, 10, 2)
    assert up.parse_version("1.2") is None
    assert up.is_newer("v1.10.0", "1.9.9")
    assert not up.is_newer("v1.5.0", "1.5.0")
    assert not up.is_newer("v1.4.0", "1.5.0")
    assert not up.is_newer("kaputt", "1.5.0")


def test_install_kind(tmp_path):
    exe = tmp_path / "PDFReader.exe"
    exe.write_bytes(b"")
    assert up.install_kind("darwin", True, str(exe)) == up.INSTALL_MAC
    assert up.install_kind("win32", True, str(exe)) == up.INSTALL_MANUAL  # Einzel-EXE
    (tmp_path / "unins000.exe").write_bytes(b"")
    assert up.install_kind("win32", True, str(exe)) == up.INSTALL_INSTALLER
    assert up.install_kind("win32", False, str(exe)) == up.INSTALL_MANUAL  # Quellcode
    assert up.install_kind("linux", True, str(exe)) == up.INSTALL_MANUAL


def test_pick_asset():
    assert up.pick_asset(ASSETS, up.INSTALL_INSTALLER)["name"] == "PDFReader-Setup-v1.6.0.exe"
    assert up.pick_asset(ASSETS, up.INSTALL_MAC, "arm64")["name"].endswith("apple-silicon.dmg")
    assert up.pick_asset(ASSETS, up.INSTALL_MAC, "x86_64")["name"].endswith("intel.dmg")
    assert up.pick_asset(ASSETS, up.INSTALL_MANUAL) is None
    assert up.pick_asset([], up.INSTALL_INSTALLER) is None


def test_parse_release():
    info = up.parse_release(RELEASE, "1.5.0", up.INSTALL_INSTALLER)
    assert info.version == "1.6.0" and info.tag == "v1.6.0"
    assert info.asset_url == "https://x/setup" and info.asset_size == 12
    assert up.parse_release(RELEASE, "1.6.0", up.INSTALL_INSTALLER) is None
    assert up.parse_release({**RELEASE, "prerelease": True}, "1.0.0", up.INSTALL_INSTALLER) is None
    assert up.parse_release({}, "1.0.0", up.INSTALL_INSTALLER) is None
    manual = up.parse_release(RELEASE, "1.5.0", up.INSTALL_MANUAL)
    assert manual.asset_url == "" and manual.page_url.endswith("v1.6.0")
    assert up.strip_download_footer(RELEASE["body"]) == "### Neu\n- Etwas"


def test_safe_file_name():
    assert up.safe_file_name("../../böse name.exe") == "b_se_name.exe"
    assert up.safe_file_name("PDFReader-Setup-v1.6.0.exe") == "PDFReader-Setup-v1.6.0.exe"


# ---------------------------------------------------------------------------- Qt-Teil
@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class FakeSettings:
    def __init__(self, **values):
        self.values = dict(values)

    def value(self, key, default=None, type=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


def _updater(qapp, monkeypatch, kind, **settings):
    monkeypatch.setattr(up, "install_kind", lambda *a, **k: kind)
    shown = []
    monkeypatch.setattr(up.UpdateDialog, "exec", lambda self: shown.append(self) or 0)
    u = up.Updater(None, "1.5.0", FakeSettings(**settings))
    return u, shown


def test_updater_shows_dialog_and_respects_skip(qapp, monkeypatch):
    u, shown = _updater(qapp, monkeypatch, up.INSTALL_INSTALLER)
    u.checker.handle_release_data(RELEASE, manual=False)
    assert len(shown) == 1
    d = shown[0]
    assert d.main_btn.text() == "Jetzt aktualisieren"
    assert "Download:" not in d.notes.toPlainText() and "Etwas" in d.notes.toPlainText()
    assert u.settings.values["update_last_check"] > 0

    # übersprungene Version: automatisch kein Dialog mehr, manuell schon
    u.settings.values["update_skip"] = "v1.6.0"
    u.checker.handle_release_data(RELEASE, manual=False)
    assert len(shown) == 1
    u.checker.handle_release_data(RELEASE, manual=True)
    assert len(shown) == 2


def test_skip_button_remembers_version(qapp, monkeypatch):
    monkeypatch.setattr(up, "install_kind", lambda *a, **k: up.INSTALL_MAC)
    monkeypatch.setattr(up.UpdateDialog, "exec", lambda self: up.UpdateDialog.SKIP)
    u = up.Updater(None, "1.5.0", FakeSettings())
    u.checker.handle_release_data(RELEASE, manual=False)
    assert u.settings.values["update_skip"] == "v1.6.0"


def test_manual_kind_opens_release_page(qapp, monkeypatch):
    u, shown = _updater(qapp, monkeypatch, up.INSTALL_MANUAL)
    u.checker.handle_release_data(RELEASE, manual=True)
    opened = []
    monkeypatch.setattr(up.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    d = shown[0]
    assert d.main_btn.text() == "Download-Seite öffnen"
    d.main_btn.click()
    assert opened == [RELEASE["html_url"]]


def test_startup_check_only_once_a_day(qapp, monkeypatch):
    calls = []
    u, _ = _updater(qapp, monkeypatch, up.INSTALL_INSTALLER)
    monkeypatch.setattr(up.QTimer, "singleShot", lambda ms, fn: calls.append(ms))
    u.check_on_startup()
    assert calls == [4000]
    u.settings.values["update_last_check"] = up.QDateTime.currentSecsSinceEpoch() - 3600
    u.check_on_startup()
    assert calls == [4000]
    u.settings.values["update_last_check"] = 0
    u.settings.values["update_auto"] = False
    u.check_on_startup()
    assert calls == [4000]


def _wait(qapp, cond, n=2000):
    from PySide6.QtTest import QTest
    for _ in range(n):
        if cond():
            return True
        QTest.qWait(5)
    return cond()


def test_download_and_start_installer(qapp, monkeypatch, tmp_path):
    payload = b"MZ" + b"x" * 5000
    src = tmp_path / "PDFReader-Setup-v1.6.0.exe"
    src.write_bytes(payload)
    monkeypatch.setattr(up, "download_folder", lambda: tmp_path / "dl")
    (tmp_path / "dl").mkdir()
    started, quits, asked = [], [], []
    monkeypatch.setattr(up.QProcess, "startDetached", lambda prog, args: started.append((prog, args)) or True)
    monkeypatch.setattr(up.UpdateDialog, "request_quit", lambda self: quits.append(1))
    info = up.ReleaseInfo("1.6.0", "v1.6.0", "", "https://x", src.name,
                          QUrl.fromLocalFile(str(src)).toString(), len(payload))
    d = up.UpdateDialog(info, "1.5.0", up.INSTALL_INSTALLER, up.QNetworkAccessManager(), "test",
                        before_install=lambda: asked.append(1) or True)
    d.main_btn.click()
    assert asked == [1]
    assert _wait(qapp, lambda: started)
    target = tmp_path / "dl" / src.name
    assert target.read_bytes() == payload
    assert started == [(str(target), up.INSTALLER_ARGS)] and quits == [1]
    assert "/STARTAPP" in up.INSTALLER_ARGS


def test_download_cancelled_by_unsaved_changes(qapp, monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(up.QProcess, "startDetached", lambda *a: started.append(a) or True)
    info = up.ReleaseInfo("1.6.0", "v1.6.0", "", "https://x", "s.exe", "file:///nicht/da.exe", 1)
    d = up.UpdateDialog(info, "1.5.0", up.INSTALL_INSTALLER, up.QNetworkAccessManager(), "test",
                        before_install=lambda: False)
    d.main_btn.click()
    assert d.main_btn.isEnabled() and d.progress.isHidden() and not started


def test_download_size_mismatch_fails(qapp, monkeypatch, tmp_path):
    src = tmp_path / "PDFReader-Setup-v1.6.0.exe"
    src.write_bytes(b"kurz")
    monkeypatch.setattr(up, "download_folder", lambda: tmp_path)
    started = []
    monkeypatch.setattr(up.QProcess, "startDetached", lambda *a: started.append(a) or True)
    info = up.ReleaseInfo("1.6.0", "v1.6.0", "", "https://x", "neu.exe",
                          QUrl.fromLocalFile(str(src)).toString(), 999)
    d = up.UpdateDialog(info, "1.5.0", up.INSTALL_INSTALLER, up.QNetworkAccessManager(), "test")
    d.main_btn.click()
    assert _wait(qapp, lambda: d.main_btn.isEnabled())
    assert "unvollständig" in d.hint.text() and not started
    assert not (tmp_path / "neu.exe").exists() and not (tmp_path / "neu.exe.part").exists()
