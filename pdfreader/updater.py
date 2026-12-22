"""Automatische Updates über die GitHub-Release-Seite.

Beim Start (höchstens einmal am Tag) und über *Hilfe → Nach Updates suchen …* wird das neueste
Release abgefragt. Unter Windows lädt die App bei installierter Version den Installer herunter
und startet ihn still (er schließt die App, aktualisiert sie und startet sie wieder).
Auf dem Mac und bei der Einzel-EXE/dem Quellcode gibt es einen Hinweis mit Download-Link.

Der obere Teil ist frei von Qt und wird direkt getestet.
"""
from __future__ import annotations

import os
import platform
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

REPO = "mariok90/pdf_reader"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
CHECK_INTERVAL_S = 20 * 3600  # automatische Prüfung höchstens etwa einmal am Tag

# Parameter für den stillen Installer-Lauf; /STARTAPP startet die App danach neu (siehe PDFReader.iss)
INSTALLER_ARGS = ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/CURRENTUSER", "/STARTAPP"]

INSTALL_INSTALLER = "installer"  # Windows, per Installer installiert: Update auf Klick
INSTALL_MAC = "mac"              # Mac: DMG herunterladen
INSTALL_MANUAL = "manual"        # Einzel-EXE oder Quellcode: nur Download-Seite öffnen


def parse_version(text: str) -> tuple[int, int, int] | None:
    m = re.fullmatch(r"\s*v?(\d+)\.(\d+)\.(\d+)\s*", text or "")
    return tuple(int(x) for x in m.groups()) if m else None  # type: ignore[return-value]


def is_newer(candidate: str, current: str) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    return a is not None and b is not None and a > b


@dataclass
class ReleaseInfo:
    version: str           # "1.6.0"
    tag: str               # "v1.6.0"
    notes: str             # Release-Notizen (Markdown)
    page_url: str          # Release-Seite im Browser
    asset_name: str = ""   # passende Download-Datei, falls vorhanden
    asset_url: str = ""
    asset_size: int = 0


def install_kind(sys_platform: str | None = None, frozen: bool | None = None,
                 executable: str | None = None) -> str:
    sys_platform = sys.platform if sys_platform is None else sys_platform
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    executable = sys.executable if executable is None else executable
    if sys_platform == "darwin":
        return INSTALL_MAC
    if sys_platform == "win32" and frozen and (Path(executable).parent / "unins000.exe").exists():
        return INSTALL_INSTALLER
    return INSTALL_MANUAL


def _mac_arch(machine: str | None = None) -> str:
    machine = (machine or platform.machine()).lower()
    return "apple-silicon" if machine in ("arm64", "aarch64") else "intel"


def pick_asset(assets: list[dict], kind: str, machine: str | None = None) -> dict | None:
    """Passende Datei des Releases für diese Installation."""
    def find(pred):
        return next((a for a in assets if pred(a.get("name", ""))), None)

    if kind == INSTALL_INSTALLER:
        return find(lambda n: n.startswith("PDFReader-Setup-") and n.endswith(".exe"))
    if kind == INSTALL_MAC:
        arch = _mac_arch(machine)
        return find(lambda n: n.endswith(f"-mac-{arch}.dmg"))
    return None


def parse_release(data: dict, current: str, kind: str, machine: str | None = None) -> ReleaseInfo | None:
    """GitHub-Antwort auswerten. None, wenn das Release nicht neuer ist (oder unbrauchbar)."""
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        return None
    tag = data.get("tag_name") or ""
    ver = parse_version(tag)
    if ver is None or not is_newer(tag, current):
        return None
    info = ReleaseInfo(version=".".join(map(str, ver)), tag=tag, notes=data.get("body") or "",
                       page_url=data.get("html_url") or f"{RELEASES_PAGE}/tag/{tag}")
    asset = pick_asset(data.get("assets") or [], kind, machine)
    if asset:
        info.asset_name = asset.get("name", "")
        info.asset_url = asset.get("browser_download_url", "")
        info.asset_size = int(asset.get("size") or 0)
    return info


def strip_download_footer(notes: str) -> str:
    """Den Download-Hinweis für die Release-Seite weglassen (in der App überflüssig)."""
    return notes.split("\n---", 1)[0].strip()


def download_folder() -> Path:
    p = Path(tempfile.gettempdir()) / "PDFReader-Update"
    p.mkdir(parents=True, exist_ok=True)
    return p


def safe_file_name(name: str) -> str:
    name = os.path.basename(name.replace("\\", "/"))
    return re.sub(r"[^A-Za-z0-9._-]", "_", name) or "update.bin"


# ============================================================================ Qt-Teil
from PySide6.QtCore import QObject, QSettings, QTimer, QUrl, Signal  # noqa: E402
from PySide6.QtCore import QDateTime, QProcess  # noqa: E402
from PySide6.QtGui import QDesktopServices  # noqa: E402
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QDialog,
    QDialogButtonBox,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)


def _request(url: str, user_agent: str) -> QNetworkRequest:
    req = QNetworkRequest(QUrl(url))
    req.setRawHeader(b"User-Agent", user_agent.encode())
    req.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                     QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy)
    req.setTransferTimeout(30_000)
    return req


class UpdateChecker(QObject):
    """Fragt das neueste Release ab (asynchron, ohne die Oberfläche zu blockieren)."""
    updateAvailable = Signal(object, bool)  # ReleaseInfo, manuell?
    upToDate = Signal(bool)
    failed = Signal(str, bool)

    def __init__(self, current_version: str, parent=None):
        super().__init__(parent)
        self.current = current_version
        self.kind = install_kind()
        self.nam = QNetworkAccessManager(self)
        self._reply: QNetworkReply | None = None

    @property
    def user_agent(self) -> str:
        return f"PDFReader/{self.current}"

    def check(self, manual: bool = False) -> None:
        if self._reply is not None:
            return
        req = _request(API_LATEST, self.user_agent)
        req.setRawHeader(b"Accept", b"application/vnd.github+json")
        self._reply = self.nam.get(req)
        self._reply.finished.connect(lambda r=self._reply, m=manual: self._finished(r, m))

    def _finished(self, reply: QNetworkReply, manual: bool) -> None:
        import json

        self._reply = None
        reply.deleteLater()
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        if reply.error() != QNetworkReply.NetworkError.NoError:
            if status == 404:
                msg = ("Auf der Release-Seite wurde nichts gefunden. Ist das Repository öffentlich? "
                       "Private Repositories kann die App ohne Anmeldung nicht abfragen.")
            else:
                msg = reply.errorString()
            self.failed.emit(msg, manual)
            return
        try:
            data = json.loads(bytes(reply.readAll()).decode("utf-8"))
        except ValueError as e:
            self.failed.emit(f"Unerwartete Antwort: {e}", manual)
            return
        self.handle_release_data(data, manual)

    def handle_release_data(self, data: dict, manual: bool) -> None:
        info = parse_release(data, self.current, self.kind)
        if info is None:
            self.upToDate.emit(manual)
        else:
            self.updateAvailable.emit(info, manual)


class UpdateDialog(QDialog):
    """Zeigt, was neu ist, und lädt bzw. installiert das Update."""
    SKIP = 2

    def __init__(self, info: ReleaseInfo, current: str, kind: str, nam: QNetworkAccessManager,
                 user_agent: str, before_install=None, parent: QWidget | None = None):
        super().__init__(parent)
        self.info, self.kind, self.nam, self.user_agent = info, kind, nam, user_agent
        self.before_install = before_install  # Rückfrage „Änderungen speichern?“, False = abbrechen
        self._reply: QNetworkReply | None = None
        self._file = None
        self.downloaded: Path | None = None
        self.setWindowTitle("Update verfügbar")
        self.resize(560, 460)
        lay = QVBoxLayout(self)
        head = QLabel(f"<b>Version {info.version} ist verfügbar.</b> Du hast Version {current}.")
        lay.addWidget(head)
        lay.addWidget(QLabel("Neu in dieser Version:"))
        self.notes = QTextBrowser(self)
        self.notes.setOpenExternalLinks(True)
        self.notes.setMarkdown(strip_download_footer(info.notes) or "(keine Beschreibung)")
        lay.addWidget(self.notes, 1)
        self.hint = QLabel(self)
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        self.progress = QProgressBar(self)
        self.progress.hide()
        lay.addWidget(self.progress)

        self.buttons = QDialogButtonBox(self)
        if kind == INSTALL_INSTALLER and info.asset_url:
            self.main_btn = QPushButton("Jetzt aktualisieren")
            self.hint.setText("Die App lädt das Update herunter, schließt sich kurz und startet "
                              "danach in der neuen Version wieder.")
        elif kind == INSTALL_MAC and info.asset_url:
            self.main_btn = QPushButton("Herunterladen")
            self.hint.setText("Die DMG-Datei wird heruntergeladen und geöffnet. Dann PDF-Reader beenden und "
                              "die neue Version auf <i>Programme</i> ziehen (vorhandene ersetzen).")
        else:
            self.main_btn = QPushButton("Download-Seite öffnen")
            self.hint.setText("Die neue Version kannst du auf der Release-Seite herunterladen.")
        self.main_btn.setDefault(True)
        self.buttons.addButton(self.main_btn, QDialogButtonBox.ButtonRole.AcceptRole)
        self.later_btn = self.buttons.addButton("Später", QDialogButtonBox.ButtonRole.RejectRole)
        self.skip_btn = self.buttons.addButton("Diese Version überspringen",
                                               QDialogButtonBox.ButtonRole.DestructiveRole)
        self.main_btn.clicked.connect(self._main_action)
        self.later_btn.clicked.connect(self.reject)
        self.skip_btn.clicked.connect(lambda: self.done(self.SKIP))
        lay.addWidget(self.buttons)

    # ------------------------------------------------------------------ Aktionen
    def _main_action(self) -> None:
        if self.kind in (INSTALL_INSTALLER, INSTALL_MAC) and self.info.asset_url:
            if self.kind == INSTALL_INSTALLER and self.before_install and not self.before_install():
                return
            self._start_download()
        else:
            QDesktopServices.openUrl(QUrl(self.info.page_url))
            self.accept()

    def _start_download(self) -> None:
        target = download_folder() / safe_file_name(self.info.asset_name)
        try:
            self._file = open(target.with_suffix(target.suffix + ".part"), "wb")
        except OSError as e:
            self._fail(f"Datei kann nicht angelegt werden: {e}")
            return
        self._target = target
        self.main_btn.setEnabled(False)
        self.skip_btn.setEnabled(False)
        self.later_btn.setText("Abbrechen")
        self.progress.setRange(0, max(1, self.info.asset_size))
        self.progress.setValue(0)
        self.progress.show()
        self.hint.setText(f"Lade {self.info.asset_name} …")
        self._reply = self.nam.get(_request(self.info.asset_url, self.user_agent))
        self._reply.readyRead.connect(self._on_ready_read)
        self._reply.downloadProgress.connect(self._on_progress)
        self._reply.finished.connect(self._on_finished)

    def _on_ready_read(self) -> None:
        if self._reply is not None and self._file is not None:
            self._file.write(bytes(self._reply.readAll()))

    def _on_progress(self, received: int, total: int) -> None:
        if total > 0:
            self.progress.setRange(0, total)
        self.progress.setValue(received)

    def _on_finished(self) -> None:
        reply, self._reply = self._reply, None
        if reply is None:
            return
        reply.deleteLater()
        self._on_ready_read_from(reply)
        part = Path(self._file.name)
        self._file.close()
        self._file = None
        if reply.error() != QNetworkReply.NetworkError.NoError:
            part.unlink(missing_ok=True)
            if reply.error() != QNetworkReply.NetworkError.OperationCanceledError:
                self._fail(f"Download fehlgeschlagen: {reply.errorString()}")
            return
        if self.info.asset_size and part.stat().st_size != self.info.asset_size:
            part.unlink(missing_ok=True)
            self._fail("Download unvollständig. Bitte später erneut versuchen.")
            return
        os.replace(part, self._target)
        self.downloaded = self._target
        self.install(self._target)

    def _on_ready_read_from(self, reply: QNetworkReply) -> None:
        if self._file is not None:
            self._file.write(bytes(reply.readAll()))

    def install(self, path: Path) -> None:
        if self.kind == INSTALL_INSTALLER:
            ok = QProcess.startDetached(str(path), INSTALLER_ARGS)
            ok = ok[0] if isinstance(ok, tuple) else ok
            if not ok:
                self._fail("Der Installer konnte nicht gestartet werden.")
                return
            self.accept()
            self.request_quit()
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            self.accept()

    def request_quit(self) -> None:
        """Nach dem Start des Installers die App beenden (Änderungen wurden vorher gesichert)."""
        from PySide6.QtWidgets import QApplication
        QTimer.singleShot(0, QApplication.instance().quit)

    def _fail(self, msg: str) -> None:
        self.progress.hide()
        self.main_btn.setEnabled(True)
        self.skip_btn.setEnabled(True)
        self.later_btn.setText("Später")
        self.hint.setText(f"<span style='color:#c5221f'>{msg}</span>")

    def reject(self) -> None:
        if self._reply is not None:
            self._reply.abort()  # löst _on_finished mit OperationCanceledError aus
        super().reject()


class Updater(QObject):
    """Verbindet Prüfung, Einstellungen und Dialog mit dem Hauptfenster."""

    def __init__(self, window, current_version: str, settings: QSettings, before_install=None):
        super().__init__(window)
        self.window = window
        self.settings = settings
        self.before_install = before_install
        self.checker = UpdateChecker(current_version, self)
        self.checker.updateAvailable.connect(self._on_available)
        self.checker.upToDate.connect(self._on_up_to_date)
        self.checker.failed.connect(self._on_failed)
        self.dialog: UpdateDialog | None = None

    def auto_enabled(self) -> bool:
        return bool(self.settings.value("update_auto", True, type=bool))

    def set_auto_enabled(self, on: bool) -> None:
        self.settings.setValue("update_auto", bool(on))

    def check_on_startup(self, delay_ms: int = 4000) -> None:
        if not self.auto_enabled():
            return
        last = int(self.settings.value("update_last_check", 0, type=int) or 0)
        now = QDateTime.currentSecsSinceEpoch()
        if now - last < CHECK_INTERVAL_S:
            return
        QTimer.singleShot(delay_ms, lambda: self.checker.check(manual=False))

    def check_now(self) -> None:
        self.checker.check(manual=True)

    def _on_available(self, info: ReleaseInfo, manual: bool) -> None:
        self.settings.setValue("update_last_check", QDateTime.currentSecsSinceEpoch())
        if not manual and self.settings.value("update_skip", "") == info.tag:
            return
        if self.dialog is not None:
            return
        self.dialog = UpdateDialog(info, self.checker.current, self.checker.kind, self.checker.nam,
                                   self.checker.user_agent, self.before_install, self.window)
        result = self.dialog.exec()
        if result == UpdateDialog.SKIP:
            self.settings.setValue("update_skip", info.tag)
        self.dialog = None

    def _on_up_to_date(self, manual: bool) -> None:
        self.settings.setValue("update_last_check", QDateTime.currentSecsSinceEpoch())
        if manual:
            QMessageBox.information(self.window, "Updates",
                                    f"Du hast bereits die neueste Version ({self.checker.current}).")

    def _on_failed(self, msg: str, manual: bool) -> None:
        if manual:  # beim automatischen Prüfen still bleiben (z. B. offline)
            QMessageBox.warning(self.window, "Updates", f"Konnte nicht nach Updates suchen.\n\n{msg}")


def network_selftest(url: str = "https://api.github.com/", timeout_ms: int = 20_000) -> int:
    """Für den Build-Test: klappt eine HTTPS-Verbindung (TLS-Plugin in der EXE vorhanden)?
    0 = Server hat geantwortet (egal mit welchem HTTP-Status), 1 = Verbindungs-/TLS-Fehler."""
    from PySide6.QtCore import QEventLoop

    nam = QNetworkAccessManager()
    reply = nam.get(_request(url, "PDFReader-selftest"))
    loop = QEventLoop()
    reply.finished.connect(loop.quit)
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
    if not reply.isFinished():
        reply.abort()
    if sys.stdout is not None:  # in der Fenster-EXE gibt es keine Konsole
        print(f"network selftest: status={status} error={reply.errorString() if status is None else ''}")
    return 0 if status else 1
