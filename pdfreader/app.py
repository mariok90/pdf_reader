"""Hauptfenster des PDF-Readers."""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

import pymupdf as fitz
from PySide6.QtCore import QEvent, QSettings, QSize, QStandardPaths, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QCursor,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__, core, icons, printing, theme, winintegration
from .dialogs import (
    OPEN_FILTER,
    MergeDialog,
    PageRangeDialog,
    SignatureManagerDialog,
    add_signature_from_file,
    draw_new_signature,
    signature_icon,
)
from .ribbon import Ribbon
from .searchbar import SearchBar
from .updater import Updater
from .viewer import PdfView, render_page

APP_NAME = "PDF-Reader"
THUMB_WIDTH = 110
UNDO_LIMIT = 25
FILL_COLORS = [("Schwarz", "#000000"), ("Blau", "#0b3d91"), ("Rot", "#c5221f")]
COMMENT_LABELS = {"highlight": "Hervorheben", "underline": "Unterstreichen", "strikeout": "Durchstreichen",
                  "note": "Notiz", "ink": "Freihand"}
INK_WIDTHS = [("Fein", 1.0), ("Mittel", 2.0), ("Dick", 4.0)]
TOOL_LABELS = {"text": "Text", "check": "Haken", "cross": "Kreuz", "dot": "Punkt",
               "circle": "Kreis", "signature": "Unterschrift"}


def signature_folder() -> Path:
    """Ordner der gespeicherten Unterschriften (Windows: %LOCALAPPDATA%\\PrivatePDF\\PDFReader\\Unterschriften,
    macOS: ~/Library/Application Support/PrivatePDF/PDFReader/Unterschriften)."""
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
    return Path(base or Path.home()) / "PrivatePDF" / "PDFReader" / "Unterschriften"


class _ThumbDelegate(QStyledItemDelegate):
    """Seitenzahl unter dem Vorschaubild statt daneben."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.decorationPosition = QStyleOptionViewItem.Position.Top
        option.displayAlignment = Qt.AlignmentFlag.AlignHCenter


class ThumbList(QListWidget):
    """Seitenvorschau links; Mehrfachauswahl, Umsortieren per Drag & Drop."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListWidget.ViewMode.ListMode)
        self.setIconSize(QSize(THUMB_WIDTH, int(THUMB_WIDTH * 1.42)))
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSpacing(4)
        self.setUniformItemSizes(False)
        self.setMinimumWidth(THUMB_WIDTH + 60)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setItemDelegate(_ThumbDelegate(self))

    def selected_pages(self) -> list[int]:
        return sorted(self.row(i) for i in self.selectedItems())


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("PrivatePDF", "PDFReader")
        self.doc: fitz.Document | None = None
        self.path: Path | None = None
        self.dirty = False
        self._undo: list[bytes] = []
        self._thumb_queue: list[int] = []
        self._committing = False
        self.sig_lib = core.SignatureLibrary(signature_folder())
        self._migrate_old_signature()
        self._sig_id: str | None = self.settings.value("sig_current", "") or None
        self._text_cache: dict[int, core.PageText] = {}  # Seitentext für die Suche

        self.view = PdfView(self)
        self.view.text_cache = self._text_cache  # dieselben Seitentexte für Suche und Markieren
        self.view.currentPageChanged.connect(self._on_page_changed)
        self.view.zoomChanged.connect(self._on_zoom_changed)
        self.view.filesDropped.connect(self._on_files_dropped)
        self.view.fieldChanged.connect(self._on_field_changed)
        self.view.signatureFieldClicked.connect(self._on_signature_field)
        self.view.toolChanged.connect(self._on_tool_changed)
        self.view.overlaysChanged.connect(self._on_overlays_changed)
        self.view.finishRequested.connect(self.finish_fill)
        self.view.markupRequested.connect(self._on_markup)
        self.view.noteRequested.connect(self._on_note)
        self.view.inkDrawn.connect(self._on_ink)
        self.view.commentAction.connect(self._on_comment_action)
        self.view.commentSelected.connect(self._on_comment_selected)

        self.thumbs = ThumbList(self)
        self.thumbs.setObjectName("thumbs")
        self.thumbs.itemClicked.connect(lambda it: self.view.go_to_page(self.thumbs.row(it)))
        self.thumbs.customContextMenuRequested.connect(self._thumb_menu)
        self.thumbs.model().rowsMoved.connect(lambda *a: QTimer.singleShot(0, self._apply_thumb_order))

        self._thumb_timer = QTimer(self)
        self._thumb_timer.setInterval(0)
        self._thumb_timer.timeout.connect(self._render_thumb_batch)

        self.updater = Updater(self, __version__, self.settings, self._prepare_update)
        self._build_actions()
        self.fill_bar = self._build_fill_bar()
        self.search_bar = self._build_search_bar()
        self.comment_panel = self._build_comment_panel()
        self._refresh_signatures()

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addWidget(self.search_bar)
        rl.addWidget(self.fill_bar)
        rl.addWidget(self.view, 1)

        splitter = QSplitter(self)
        splitter.addWidget(self.thumbs)
        splitter.addWidget(right)
        splitter.addWidget(self.comment_panel)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([THUMB_WIDTH + 70, 900, 260])
        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self.ribbon)
        cl.addWidget(splitter, 1)
        self.setCentralWidget(central)

        self._build_status()
        self.theme_mode = str(self.settings.value("theme", "system"))
        if self.theme_mode not in theme.MODES:
            self.theme_mode = "system"
        self.theme_actions[self.theme_mode].setChecked(True)
        self.apply_theme()
        hints = QGuiApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):  # Systemwechsel hell/dunkel live übernehmen
            hints.colorSchemeChanged.connect(lambda *_: self.theme_mode == "system" and self.apply_theme())
        self._update_ui()

        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        else:
            self.resize(1200, 850)
        self.setAcceptDrops(True)

    # ================================================================== UI-Aufbau
    def _act(self, text, slot, shortcut=None, tip=None) -> QAction:
        a = QAction(text, self)
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setToolTip(tip)
            a.setStatusTip(tip)
        return a

    def _build_actions(self):
        A = self._act
        self.a_open = A("Öffnen …", self.open_dialog, QKeySequence.StandardKey.Open)
        self.a_save = A("Speichern", self.save, QKeySequence.StandardKey.Save)
        self.a_save_as = A("Speichern unter …", self.save_as, "Ctrl+Shift+S")
        self.a_close = A("Schließen", self.close_document, "Ctrl+W")
        self.a_print = A("Drucken …", self.print_document, QKeySequence.StandardKey.Print,
                         "Dokument oder einzelne Seiten drucken (Strg+P)")
        self.a_print_preview = A("Druckvorschau …", self.print_preview, None,
                                 "Vorschau, wie die Seiten auf dem Papier liegen")
        self.a_quit = A("Beenden", self.close, "Ctrl+Q")

        self.a_merge = A("Neue PDF zusammenstellen …", self.merge_dialog, "Ctrl+M",
                         "Mehrere PDFs und Bilder zu einer neuen PDF zusammenführen")
        self.a_append = A("Dateien einfügen …", self.append_dialog, "Ctrl+I",
                          "PDFs oder Bilder hinter der aktuellen Seite einfügen")
        self.a_delete = A("Seiten löschen", self.delete_selected, QKeySequence.StandardKey.Delete,
                          "Markierte Seiten löschen (Seitenleiste links)")
        self.a_delete_range = A("Seiten löschen (Bereich) …", self.delete_range)
        self.a_extract = A("Seiten als neue PDF speichern …", self.extract_dialog, "Ctrl+E",
                           "Ausgewählte Seiten in eine eigene PDF speichern")
        self.a_split = A("In Einzelseiten aufteilen …", self.split_dialog, None,
                         "Jede Seite als eigene PDF in einen Ordner speichern")
        self.a_rot_l = A("Nach links drehen", lambda: self.rotate_selected(-90), "Ctrl+Shift+L")
        self.a_rot_r = A("Nach rechts drehen", lambda: self.rotate_selected(90), "Ctrl+Shift+R")
        self.a_undo = A("Rückgängig", self.undo, QKeySequence.StandardKey.Undo)
        self.a_copy = A("Kopieren", self.copy_text, QKeySequence.StandardKey.Copy,
                        "Markierten Text kopieren (Text mit der Maus markieren)")
        self.a_select_all = A("Alles auswählen", self.view.select_all, QKeySequence.StandardKey.SelectAll,
                              "Den ganzen Text des Dokuments markieren")
        self.a_find = A("Suchen …", self.show_search, QKeySequence.StandardKey.Find,
                        "Text im Dokument suchen (Strg+F)")
        self.a_find_next = A("Weitersuchen", lambda: self.find_step(1), "F3")
        self.a_find_prev = A("Rückwärts suchen", lambda: self.find_step(-1), "Shift+F3")

        self.a_sign = A("Unterschrift einfügen", self.start_signature, "Ctrl+U",
                        "Unterschrift per Klick auf die Seite setzen – beliebig oft. "
                        "Über den kleinen Pfeil eine andere gespeicherte Unterschrift wählen")
        self.a_sign_add = A("Neue Unterschrift aus Bild …", self.add_signature_image)
        self.a_sign_draw = A("Neue Unterschrift zeichnen …", self.add_signature_drawn)
        self.a_sign_manage = A("Unterschriften verwalten …", self.manage_signatures)

        # Ausfüllen: Werkzeuge für Text und Symbole
        self.tool_actions: dict[str, QAction] = {}
        tips = {"text": "Text an beliebiger Stelle schreiben (auf die Seite klicken)",
                "check": "Haken setzen (auf die Seite klicken)",
                "cross": "Kreuz setzen (auf die Seite klicken)",
                "dot": "Punkt setzen (auf die Seite klicken)",
                "circle": "Kreis setzen, z. B. um etwas einzukreisen",
                "signature": "Unterschrift per Klick auf die Seite setzen"}
        keys = {"text": "Ctrl+T", "check": "Ctrl+K", "cross": "Ctrl+Shift+K"}
        names = {"text": "Text einfügen", **{k: f"{v} setzen" for k, v in core.SYMBOLS.items()}}
        for tool in self.view.TOOLS:
            if tool == "signature":
                continue
            a = A(names[tool], lambda checked=False, t=tool: self.toggle_tool(t), keys.get(tool), tips[tool])
            a.setCheckable(True)
            a.setIconText(TOOL_LABELS[tool])
            self.tool_actions[tool] = a
        self.a_sign.setCheckable(True)
        self.tool_actions["signature"] = self.a_sign
        self.a_fill_done = A("Ausfüllen abschließen", self.finish_fill, None,
                             "Platzierte Texte und Symbole fest in die PDF übernehmen")
        self.a_highlight = A("Formularfelder hervorheben", self.view.set_highlight_fields)
        self.a_highlight.setCheckable(True)
        self.a_highlight.setChecked(self.settings.value("highlight_fields", True, type=bool))
        self.a_highlight.toggled.connect(lambda on: self.settings.setValue("highlight_fields", on))
        self.view.set_highlight_fields(self.a_highlight.isChecked())
        self.a_next_field = A("Nächstes Formularfeld", lambda: self._jump_field(1), None,
                              "Zum nächsten ausfüllbaren Feld springen")

        # Kommentieren: echte PDF-Anmerkungen
        self.comment_actions: dict[str, QAction] = {}
        ctips = {"highlight": "Text farbig hervorheben: Text markieren (oder erst markieren, dann klicken)",
                 "underline": "Text unterstreichen: Text mit der Maus markieren",
                 "strikeout": "Text durchstreichen: Text mit der Maus markieren",
                 "note": "Notiz an eine Stelle heften (auf die Seite klicken)",
                 "ink": "Freihand auf der Seite zeichnen"}
        ckeys = {"highlight": "Ctrl+H", "note": "Ctrl+Shift+N", "ink": "Ctrl+Shift+P"}
        for tool in self.view.COMMENT_TOOLS:
            a = A(COMMENT_LABELS[tool], lambda checked=False, t=tool: self.toggle_comment_tool(t),
                  ckeys.get(tool), ctips[tool])
            a.setCheckable(True)
            self.comment_actions[tool] = a
        for tool in self.view.COMMENT_TOOLS:
            col = self.settings.value(f"comment_color_{tool}", "")
            if col and QColor.isValidColorName(col):
                self.view.comment_colors[tool] = QColor(col)
        self.view.ink_width = float(self.settings.value("ink_width", 2.0))
        self._color_tool = "highlight"  # für dieses Werkzeug gilt die Farbwahl
        self.comment_color_menu = QMenu("Farbe", self)
        self.comment_color_menu.aboutToShow.connect(self._fill_comment_color_menu)
        self.a_comment_color = A("Farbe", lambda: self.comment_color_menu.exec(QCursor.pos()))
        self.ink_width_menu = QMenu("Stiftstärke", self)
        group = QActionGroup(self)
        for label, w in INK_WIDTHS:
            a = QAction(label, self, checkable=True)
            a.setChecked(abs(w - self.view.ink_width) < 0.01)
            a.triggered.connect(lambda checked=False, w=w: self._set_ink_width(w))
            group.addAction(a)
            self.ink_width_menu.addAction(a)
        self.a_comment_delete = A("Kommentar löschen", self.delete_comment, None,
                                  "Den ausgewählten Kommentar löschen (anklicken, dann Entf)")
        self.a_comment_list = A("Kommentarliste", self.toggle_comment_panel, None,
                                "Alle Kommentare des Dokuments rechts auflisten")
        self.a_comment_list.setCheckable(True)

        self.a_zoom_in = A("Vergrößern", self.view.zoom_in, QKeySequence.StandardKey.ZoomIn)
        self.a_zoom_out = A("Verkleinern", self.view.zoom_out, QKeySequence.StandardKey.ZoomOut)
        self.a_fit_w = A("Seitenbreite", self.view.fit_width, "Ctrl+2")
        self.a_fit_p = A("Ganze Seite", self.view.fit_page, "Ctrl+1")
        self.a_100 = A("100 %", lambda: self.view.set_zoom(1.0), "Ctrl+0")
        self.a_prev = A("Vorherige Seite", lambda: self.view.go_to_page(self.view.current_page() - 1), "PgUp")
        self.a_next = A("Nächste Seite", lambda: self.view.go_to_page(self.view.current_page() + 1), "PgDown")
        self.a_first = A("Erste Seite", lambda: self.view.go_to_page(0), "Ctrl+Home")
        self.a_last = A("Letzte Seite", lambda: self.view.go_to_page(10 ** 6), "Ctrl+End")

        # Kurze Beschriftungen für die Werkzeugleiste
        for a, t in ((self.a_merge, "Neue PDF"), (self.a_append, "Einfügen"),
                     (self.a_extract, "Seiten speichern"), (self.a_delete, "Löschen"),
                     (self.a_rot_l, "⟲ Drehen"), (self.a_rot_r, "⟳ Drehen"),
                     (self.a_sign, "✍ Unterschrift"), (self.a_zoom_out, "−"), (self.a_zoom_in, "+"),
                     (self.a_fit_w, "Breite"), (self.a_undo, "↶ Rückgängig"), (self.a_find, "🔍 Suchen")):
            a.setIconText(t)

        mb = self.menuBar()
        m = mb.addMenu("&Datei")
        m.addActions([self.a_open, self.a_save, self.a_save_as])
        self.recent_menu = m.addMenu("Zuletzt geöffnet")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        m.addActions([self.a_print, self.a_print_preview])
        m.addSeparator()
        m.addActions([self.a_close, self.a_quit])

        m = mb.addMenu("&Bearbeiten")
        m.addAction(self.a_undo)
        m.addSeparator()
        m.addActions([self.a_copy, self.a_select_all])
        m.addSeparator()
        m.addActions([self.a_find, self.a_find_next, self.a_find_prev])
        m.addSeparator()
        m.addActions([self.a_delete, self.a_delete_range, self.a_rot_l, self.a_rot_r])

        m = mb.addMenu("&Seiten")
        m.addActions([self.a_merge, self.a_append])
        m.addSeparator()
        m.addActions([self.a_extract, self.a_split])

        m = mb.addMenu("Aus&füllen")
        m.addActions([self.tool_actions[t] for t in self.view.TOOLS if t != "signature"])
        m.addSeparator()
        m.addAction(self.a_fill_done)
        m.addSeparator()
        m.addActions([self.a_next_field, self.a_highlight])

        m = mb.addMenu("&Kommentieren")
        m.addActions(list(self.comment_actions.values()))
        m.addSeparator()
        m.addMenu(self.comment_color_menu)
        m.addMenu(self.ink_width_menu)
        m.addSeparator()
        m.addActions([self.a_comment_delete, self.a_comment_list])

        self.sig_menu = mb.addMenu("&Unterschrift")
        self.sig_menu.aboutToShow.connect(self._fill_sig_menu)
        self._fill_sig_menu()

        m = mb.addMenu("&Ansicht")
        self.view_menu = m
        m.addActions([self.a_zoom_in, self.a_zoom_out, self.a_100, self.a_fit_w, self.a_fit_p])
        m.addSeparator()
        m.addActions([self.a_first, self.a_prev, self.a_next, self.a_last])

        m = mb.addMenu("&Hilfe")
        self.a_default = self._act("Als Standard-PDF-Programm festlegen …", self._set_as_default)
        self.a_about = self._act("Über …", self._about)
        self.a_update_check = A("Nach Updates suchen …", self.updater.check_now)
        self.a_update_auto = A("Beim Start automatisch nach Updates suchen", self.updater.set_auto_enabled)
        self.a_update_auto.setCheckable(True)
        self.a_update_auto.setChecked(self.updater.auto_enabled())
        m.addAction(self.a_default)
        m.addSeparator()
        m.addActions([self.a_update_check, self.a_update_auto])
        m.addSeparator()
        m.addAction(self.a_about)

        # Design (hell/dunkel/wie System)
        self.theme_menu = QMenu("Design", self)
        group = QActionGroup(self)
        self.theme_actions: dict[str, QAction] = {}
        for mode, label in theme.MODES.items():
            a = QAction(label, self, checkable=True)
            a.triggered.connect(lambda checked=False, m=mode: self.set_theme_mode(m))
            group.addAction(a)
            self.theme_menu.addAction(a)
            self.theme_actions[mode] = a
        self.a_theme = QAction("Design", self)
        self.a_theme.setToolTip("Hell, dunkel oder wie im System eingestellt")
        self.view_menu.addSeparator()
        self.view_menu.addMenu(self.theme_menu)
        self.a_recent = QAction("Zuletzt geöffnet", self)
        self.a_recent.setMenu(self.recent_menu)

        self._build_ribbon()
        # Auf Windows/Linux ersetzt die Reiterleiste die Menüleiste; der Mac zeigt seine Menüleiste oben.
        # Die Tastenkürzel bleiben aktiv, weil das Fenster die Aktionen selbst kennt.
        if not mb.isNativeMenuBar():
            mb.hide()
        for menu in mb.findChildren(QMenu):
            self.addActions([a for a in menu.actions() if not a.isSeparator() and a.menu() is None])

        self._edit_actions = [self.a_save, self.a_save_as, self.a_close, self.a_append, self.a_delete,
                              self.a_delete_range, self.a_extract, self.a_split, self.a_rot_l,
                              self.a_rot_r, self.a_sign, self.a_zoom_in, self.a_zoom_out, self.a_fit_w,
                              self.a_fit_p, self.a_100, self.a_prev, self.a_next, self.a_first,
                              self.a_last, self.a_next_field, *self.tool_actions.values(), self.a_fill_done,
                              self.a_find, self.a_find_next, self.a_find_prev, self.a_select_all,
                              self.a_print, self.a_print_preview,
                              *self.comment_actions.values(), self.a_comment_color, self.a_comment_list]

    # Symbol je Aktion (Name aus icons.PATHS)
    def _icon_map(self) -> dict[QAction, str]:
        t = self.tool_actions
        return {self.a_open: "folder-open", self.a_save: "save", self.a_save_as: "save-all",
                self.a_recent: "history", self.a_close: "file-x", self.a_merge: "files",
                self.a_append: "file-plus", self.a_extract: "file-output", self.a_split: "scissors",
                self.a_delete: "trash-2", self.a_delete_range: "list-x", self.a_rot_l: "rotate-ccw",
                self.a_rot_r: "rotate-cw", self.a_undo: "undo-2", t["text"]: "type", t["check"]: "check",
                t["cross"]: "x", t["dot"]: "dot", t["circle"]: "circle", self.a_sign: "signature",
                self.a_sign_add: "image-plus", self.a_sign_draw: "pencil-line",
                self.a_sign_manage: "library", self.a_fill_done: "circle-check-big",
                self.a_next_field: "text-cursor-input", self.a_highlight: "scan",
                self.a_zoom_in: "zoom-in", self.a_zoom_out: "zoom-out", self.a_fit_w: "move-horizontal",
                self.a_fit_p: "fullscreen", self.a_100: "percent", self.a_first: "chevrons-up",
                self.a_prev: "chevron-up", self.a_next: "chevron-down", self.a_last: "chevrons-down",
                self.a_theme: "sun-moon", self.a_default: "pin", self.a_about: "info",
                self.a_find: "search", self.a_find_next: "chevron-down", self.a_find_prev: "chevron-up",
                self.a_update_check: "refresh-cw", self.a_update_auto: "search-check",
                self.a_copy: "copy", self.a_select_all: "text-select", self.a_print: "printer",
                self.a_print_preview: "file-search",
                self.comment_actions["highlight"]: "highlighter",
                self.comment_actions["underline"]: "underline",
                self.comment_actions["strikeout"]: "strikethrough",
                self.comment_actions["note"]: "sticky-note", self.comment_actions["ink"]: "pen-line",
                self.a_comment_delete: "message-square-x", self.a_comment_list: "message-square-text"}

    def _build_ribbon(self):
        r = self.ribbon = Ribbon(self)
        t = self.tool_actions
        for a, text in ((self.a_open, "Öffnen"), (self.a_save, "Speichern"),
                        (self.a_save_as, "Speichern unter"), (self.a_close, "Schließen"),
                        (self.a_split, "Aufteilen"), (self.a_delete_range, "Bereich löschen …"),
                        (self.a_rot_l, "Links drehen"), (self.a_rot_r, "Rechts drehen"),
                        (self.a_undo, "Rückgängig"), (self.a_sign, "Unterschrift"),
                        (self.a_zoom_out, "Verkleinern"), (self.a_zoom_in, "Vergrößern"),
                        (self.a_fit_w, "Seitenbreite"), (self.a_fit_p, "Ganze Seite"),
                        (self.a_sign_add, "Aus Bild …"), (self.a_sign_draw, "Zeichnen …"),
                        (self.a_sign_manage, "Verwalten …"), (self.a_fill_done, "Fertig"),
                        (self.a_next_field, "Nächstes Feld"), (self.a_highlight, "Felder hervorheben"),
                        (self.a_default, "Als Standard festlegen"), (self.a_about, "Über"),
                        (self.a_find, "Suchen"), (self.a_find_next, "Weitersuchen"),
                        (self.a_find_prev, "Rückwärts suchen"), (self.a_update_check, "Nach Updates suchen"),
                        (self.a_update_auto, "Automatisch nach Updates suchen"), (self.a_print, "Drucken"),
                        (self.a_print_preview, "Druckvorschau")):
            a.setIconText(text)

        tab = r.add_tab("Datei")
        g = r.add_group(tab, "Dokument")
        g.big(self.a_open)
        g.big(self.a_save)
        g.small(self.a_save_as)
        g.small(self.a_recent, self.recent_menu, split=False)
        g.small(self.a_close)
        g.finish()
        g = r.add_group(tab, "Drucken")
        g.big(self.a_print)
        g.small(self.a_print_preview)
        g.finish()
        g = r.add_group(tab, "Updates")
        g.big(self.a_update_check)
        g.small(self.a_update_auto)
        g.finish()
        g = r.add_group(tab, "Programm")
        g.small(self.a_default)
        g.small(self.a_about)
        g.finish()

        tab = r.add_tab("Start")
        g = r.add_group(tab, "Datei")
        g.big(self.a_open)
        g.big(self.a_save)
        g.big(self.a_print)
        g = r.add_group(tab, "Seiten")
        g.big(self.a_merge)
        g.big(self.a_append)
        g.big(self.a_delete)
        g = r.add_group(tab, "Bearbeiten")
        g.small(self.a_copy)
        g.small(self.a_select_all)
        g.small(self.a_undo)
        g.small(self.a_rot_l)
        g.small(self.a_rot_r)
        g.finish()
        g = r.add_group(tab, "Ausfüllen")
        g.big(t["text"])
        g.big(t["check"])
        g.big(t["cross"])
        g.big(self.a_sign, self.sig_menu)
        g = r.add_group(tab, "Ansicht")
        g.small(self.a_zoom_in)
        g.small(self.a_zoom_out)
        g.small(self.a_fit_w)
        g.finish()
        g = r.add_group(tab, "Suchen")
        g.big(self.a_find)

        tab = r.add_tab("Seiten")
        g = r.add_group(tab, "Zusammenstellen")
        g.big(self.a_merge)
        g.big(self.a_append)
        g = r.add_group(tab, "Herauslösen")
        g.big(self.a_extract)
        g.big(self.a_split)
        g = r.add_group(tab, "Drehen")
        g.big(self.a_rot_l)
        g.big(self.a_rot_r)
        g = r.add_group(tab, "Löschen")
        g.big(self.a_delete)
        g.small(self.a_delete_range)
        g.finish()
        g = r.add_group(tab, "Verlauf")
        g.big(self.a_undo)

        tab = r.add_tab("Ausfüllen && Unterschreiben")
        g = r.add_group(tab, "Setzen")
        for tool in ("text", "check", "cross", "dot", "circle"):
            g.big(t[tool])
        g = r.add_group(tab, "Unterschrift")
        g.big(self.a_sign, self.sig_menu)
        g.small(self.a_sign_add)
        g.small(self.a_sign_draw)
        g.small(self.a_sign_manage)
        g.finish()
        g = r.add_group(tab, "Formular")
        g.small(self.a_next_field)
        g.small(self.a_highlight)
        g.finish()
        g = r.add_group(tab, "Abschließen")
        g.big(self.a_fill_done)

        tab = r.add_tab("Kommentieren")
        c = self.comment_actions
        g = r.add_group(tab, "Text")
        g.big(c["highlight"])
        g.big(c["underline"])
        g.big(c["strikeout"])
        g = r.add_group(tab, "Notizen & Zeichnen")
        g.big(c["note"])
        g.big(c["ink"], self.ink_width_menu)
        g = r.add_group(tab, "Farbe")
        g.big(self.a_comment_color, self.comment_color_menu, split=False)
        g = r.add_group(tab, "Kommentare")
        g.small(self.a_comment_list)
        g.small(self.a_comment_delete)
        g.small(self.a_undo)
        g.finish()

        tab = r.add_tab("Ansicht")
        g = r.add_group(tab, "Zoom")
        g.big(self.a_zoom_out)
        g.big(self.a_zoom_in)
        g.small(self.a_100)
        g.small(self.a_fit_w)
        g.small(self.a_fit_p)
        g.finish()
        g = r.add_group(tab, "Suchen")
        g.big(self.a_find)
        g.small(self.a_find_next)
        g.small(self.a_find_prev)
        g.finish()
        g = r.add_group(tab, "Blättern")
        g.small(self.a_first)
        g.small(self.a_prev)
        g.small(self.a_next)
        g.small(self.a_last)
        g.finish()
        g = r.add_group(tab, "Darstellung")
        g.big(self.a_theme, self.theme_menu, split=False)

        r.corner_button(self.a_find)
        r.corner_button(self.a_save)
        r.corner_button(self.a_undo)
        r.corner_button(self.a_theme, self.theme_menu)
        r.tabs.setCurrentIndex(1)

    # ================================================================== Design
    def set_theme_mode(self, mode: str) -> None:
        self.theme_mode = mode
        self.theme_actions[mode].setChecked(True)
        self.settings.setValue("theme", mode)
        self.apply_theme()

    def apply_theme(self) -> None:
        t = self.theme = theme.resolve(self.theme_mode)
        app = QApplication.instance()
        if app is not None:
            theme.apply(app, t)
        accent = {self.a_save, self.a_sign, self.a_fill_done}
        for a, name in self._icon_map().items():
            a.setIcon(icons.icon(name, t.accent if a in accent else t.icon, t.disabled))
        self.ribbon.logo.setPixmap(icons.icon("file-text", t.accent).pixmap(QSize(22, 22)))
        self.view.set_colors(QColor(t.canvas), QColor(t.page_border))
        self._update_comment_color_icon()

    def _build_status(self):
        sb = self.statusBar()
        self.page_spin = QSpinBox()
        self.page_spin.setMinimum(1)
        self.page_spin.setKeyboardTracking(False)
        self.page_spin.valueChanged.connect(lambda v: self.view.go_to_page(v - 1))
        self.page_total = QLabel("/ 0")
        self.zoom_label = QLabel("100 %")
        self.zoom_label.setMinimumWidth(60)
        sb.addPermanentWidget(QLabel("Seite"))
        sb.addPermanentWidget(self.page_spin)
        sb.addPermanentWidget(self.page_total)
        sb.addPermanentWidget(self.zoom_label)

    def _build_fill_bar(self) -> QFrame:
        bar = QFrame(self)
        bar.setObjectName("fillbar")  # Farben: theme.stylesheet
        outer = QVBoxLayout(bar)
        outer.setContentsMargins(10, 4, 10, 4)
        outer.setSpacing(2)
        lay = QHBoxLayout()
        outer.addLayout(lay)
        self.fill_buttons: dict[str, QToolButton] = {}
        for tool in self.view.TOOLS:
            b = QToolButton(bar)
            b.setDefaultAction(self.tool_actions[tool])
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setIconSize(QSize(16, 16))
            lay.addWidget(b)
            self.fill_buttons[tool] = b
        lay.addStretch(1)
        row2 = QHBoxLayout()
        outer.addLayout(row2)
        row2.addWidget(QLabel("Größe:"))
        self.fill_size = QDoubleSpinBox(bar)
        self.fill_size.setRange(4, 72)
        self.fill_size.setDecimals(0)
        self.fill_size.setSuffix(" pt")
        self.fill_size.valueChanged.connect(self._fill_size_changed)
        row2.addWidget(self.fill_size)
        row2.addWidget(QLabel("Farbe:"))
        self.fill_color = QComboBox(bar)
        for name, hexcol in FILL_COLORS:
            self.fill_color.addItem(name, hexcol)
        self.fill_color.setCurrentIndex(max(0, self.fill_color.findData(
            self.settings.value("fill_color", FILL_COLORS[0][1]))))
        self.fill_color.currentIndexChanged.connect(self._fill_color_changed)
        row2.addWidget(self.fill_color)
        # Auswahl der gespeicherten Unterschriften
        self.sig_label = QLabel("Unterschrift:")
        self.sig_combo = QComboBox(bar)
        self.sig_combo.setIconSize(QSize(96, 30))
        self.sig_combo.setMinimumWidth(220)
        self.sig_combo.setToolTip("Welche gespeicherte Unterschrift mit dem nächsten Klick gesetzt wird")
        self.sig_combo.activated.connect(lambda i: self.use_signature(self.sig_combo.itemData(i)))
        self.sig_new = QToolButton(bar)
        self.sig_new.setText("＋ Neue")
        self.sig_new.setToolTip("Weitere Unterschrift hinzufügen (aus Bild oder gezeichnet)")
        self.sig_new.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        new_menu = QMenu(self.sig_new)
        new_menu.addActions([self.a_sign_add, self.a_sign_draw])
        self.sig_new.setMenu(new_menu)
        self.sig_manage = QPushButton("Verwalten …")
        self.sig_manage.clicked.connect(self.manage_signatures)
        self._sig_widgets = [self.sig_label, self.sig_combo, self.sig_new, self.sig_manage]
        for w in self._sig_widgets:
            row2.addWidget(w)
        done = QPushButton("Fertig")
        done.setToolTip("Alles fest in die PDF übernehmen")
        done.clicked.connect(self.finish_fill)
        discard = QPushButton("Verwerfen")
        discard.setToolTip("Noch nicht übernommene Texte und Symbole entfernen")
        discard.clicked.connect(self.discard_fill)
        lay.addWidget(done)
        lay.addWidget(discard)
        self.fill_hint = QLabel()
        self.fill_hint.setWordWrap(True)
        self.fill_hint.setMinimumWidth(200)
        row2.addSpacing(10)
        row2.addWidget(self.fill_hint, 1)
        bar.hide()
        self.view.signature_width = float(self.settings.value("sig_width", 160))
        self.fill_size.blockSignals(True)
        self.fill_size.setValue(self.view.text_size)
        self.fill_size.blockSignals(False)

        self.view.text_size = float(self.settings.value("text_size", 11))
        self.view.symbol_size = float(self.settings.value("symbol_size", 12))
        self.view.fill_color = QColor(self.fill_color.currentData())
        return bar

    def _build_search_bar(self) -> SearchBar:
        bar = SearchBar(self)
        bar.searchChanged.connect(lambda _t: self.run_search())
        bar.nextRequested.connect(lambda: self.find_step(1))
        bar.prevRequested.connect(lambda: self.find_step(-1))
        bar.closed.connect(self.hide_search)
        bar.hide()
        return bar

    # ================================================================== Zustand
    def _update_ui(self):
        has = self.doc is not None
        for a in self._edit_actions:
            a.setEnabled(has)
        self.a_undo.setEnabled(bool(self._undo))
        self.a_comment_delete.setEnabled(has and self.view.selected_comment is not None)
        name = self.path.name if self.path else ("Unbenannt" if has else "")
        star = " *" if self.dirty else ""
        self.setWindowTitle(f"{name}{star} – {APP_NAME}" if has else APP_NAME)
        n = self.doc.page_count if has else 0
        self.page_spin.blockSignals(True)
        self.page_spin.setMaximum(max(1, n))
        self.page_spin.setValue(self.view.current_page() + 1 if has else 1)
        self.page_spin.blockSignals(False)
        self.page_spin.setEnabled(has)
        self.page_total.setText(f"/ {n}")

    def _on_page_changed(self, i: int):
        self.page_spin.blockSignals(True)
        self.page_spin.setValue(i + 1)
        self.page_spin.blockSignals(False)
        if 0 <= i < self.thumbs.count() and not self.thumbs.item(i).isSelected():
            self.thumbs.blockSignals(True)
            self.thumbs.setCurrentRow(i)
            self.thumbs.blockSignals(False)
            self.thumbs.scrollToItem(self.thumbs.item(i))

    def _on_zoom_changed(self, z: float):
        self.zoom_label.setText(f"{round(z * 100)} %")

    def _set_document(self, doc: fitz.Document | None, path: Path | None, dirty=False):
        self.view.set_tool(None)
        if self.doc is not None and self.doc is not doc:
            self.doc.close()
        self.doc = doc
        self.path = path
        self.dirty = dirty
        self._undo.clear()
        self._text_cache.clear()
        self.view.clear_search()
        self.view.set_document(doc)
        self._rebuild_thumbs()
        self._refresh_comment_list()
        if doc is not None:
            QTimer.singleShot(0, self.view.fit_width)
        self._update_ui()
        n_fields = len(self.view.editable_field_indices())
        if doc is not None and self.search_bar.isVisible() and self.search_bar.text().strip():
            self.run_search()
        if n_fields:
            self.statusBar().showMessage(
                f"Dieses Dokument hat {n_fields} ausfüllbare Felder – einfach hineinklicken. "
                "Tab springt zum nächsten Feld.", 10000)

    def _changed(self, pages: list[int] | None = None):
        """Nach jeder Bearbeitung aufrufen."""
        self.dirty = True
        self.view.refresh(pages)
        self._text_changed(pages)
        if pages is None:
            self._rebuild_thumbs()
        else:
            for p in pages:
                self._render_thumb(p)
        self._refresh_comment_list()
        self._update_ui()

    def _push_undo(self):
        # Noch schwebende Texte/Symbole zuerst fest übernehmen, damit sie nicht verloren gehen
        if not self._committing and self.view.overlays:
            self.commit_overlays()
        self._undo.append(core.snapshot(self.doc))
        del self._undo[:-UNDO_LIMIT]

    def undo(self):
        if self.doc is None:
            return
        if self.view.editing_text():
            return  # Strg+Z gehört dann zum Textfeld
        if self.view.remove_last_overlay():
            return
        if not self._undo:
            return
        self.view.close_editor(False)
        old = self.doc
        self.doc = core.restore(self._undo.pop())
        old.close()
        self.view.set_document(self.doc, keep_position=True)
        self.dirty = True
        self._text_changed(None)
        self._rebuild_thumbs()
        self._refresh_comment_list()
        self._update_ui()

    # ================================================================== Suchen
    def show_search(self):
        if self.doc is None:
            return
        self.search_bar.show()
        self.search_bar.focus_input()
        if self.search_bar.text().strip() and not self.view.search_hits:
            self.run_search()

    def hide_search(self):
        self.search_bar.hide()
        self.view.clear_search()
        self.search_bar.set_result(None)
        self.view.setFocus()

    def run_search(self, jump: bool = True) -> int:
        """Sucht den Text der Suchleiste im ganzen Dokument; gibt die Trefferzahl zurück.
        Mit `jump` wird der erste Treffer ab der aktuellen Seite angesprungen."""
        query = self.search_bar.text()
        if self.doc is None or not query.strip():
            self.view.clear_search()
            self.search_bar.set_result(None)
            return 0
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            hits = core.search_text(self.doc, query, self._text_cache)
        finally:
            QApplication.restoreOverrideCursor()
        if not hits:
            self.view.clear_search()
            self.search_bar.set_result(0, 0)
            return 0
        if jump:
            cur = self.view.current_page()
            index = next((i for i, h in enumerate(hits) if h.page >= cur), 0)
            self.view.set_search_hits(hits, index)
        else:
            old = self.view.search_index
            self.view.set_search_hits(hits)
            self.view.search_index = min(max(old, 0), len(hits) - 1)
            self.view._recolor_search()
        self.search_bar.set_result(self.view.search_index, len(hits))
        return len(hits)

    def find_step(self, step: int):
        if self.doc is None:
            return
        if not self.search_bar.isVisible() or not self.search_bar.text().strip():
            self.show_search()
            return
        if self.search_bar.flush():
            return
        if not self.view.search_hits:
            self.run_search()
            return
        self.view.set_search_index(self.view.search_index + step)
        self.search_bar.set_result(self.view.search_index, len(self.view.search_hits))

    def copy_text(self):
        if self.view.copy_selection():
            n = len(self.view.selected_text())
            self.statusBar().showMessage(f"{n} Zeichen kopiert.", 3000)
        elif self.doc is not None:
            self.statusBar().showMessage("Zum Kopieren zuerst Text mit der Maus markieren.", 4000)

    def _text_changed(self, pages: list[int] | None):
        """Seitentext hat sich geändert: Zwischenspeicher leeren und Treffer neu bestimmen."""
        self.view.clear_selection()  # Zeichenpositionen stimmen nach Änderungen nicht mehr
        if pages is None:
            self._text_cache.clear()
        else:
            for p in pages:
                self._text_cache.pop(p, None)
        if self.view.search_hits or (self.search_bar.isVisible() and self.search_bar.text().strip()):
            self.run_search(jump=False)

    # ================================================================== Vorschaubilder
    def _rebuild_thumbs(self):
        self._thumb_timer.stop()
        self.thumbs.blockSignals(True)
        self.thumbs.clear()
        if self.doc is not None:
            placeholder = QPixmap(THUMB_WIDTH, int(THUMB_WIDTH * 1.41))
            placeholder.fill(Qt.GlobalColor.white)
            for i in range(self.doc.page_count):
                it = QListWidgetItem(QIcon(placeholder), str(i + 1))
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.thumbs.addItem(it)
            self._thumb_queue = list(range(self.doc.page_count))
            self._thumb_timer.start()
        self.thumbs.blockSignals(False)

    def _render_thumb(self, i: int):
        if self.doc is None or i >= self.thumbs.count():
            return
        page = self.doc[i]
        img = render_page(page, THUMB_WIDTH / page.rect.width)
        pm = QPixmap.fromImage(img)
        icon = QIcon(pm)
        icon.addPixmap(pm, QIcon.Mode.Selected)  # Vorschau bei Auswahl nicht einfärben
        self.thumbs.item(i).setIcon(icon)

    def _render_thumb_batch(self):
        for _ in range(4):
            if not self._thumb_queue:
                self._thumb_timer.stop()
                return
            self._render_thumb(self._thumb_queue.pop(0))

    def _apply_thumb_order(self):
        """Nach Drag & Drop in der Seitenleiste die Seiten im Dokument umsortieren."""
        if self.doc is None:
            return
        order = [int(self.thumbs.item(r).text()) - 1 for r in range(self.thumbs.count())]
        if order == list(range(self.doc.page_count)):
            return
        self._push_undo()
        core.reorder_pages(self.doc, order)
        self._changed()

    def _thumb_menu(self, pos):
        if self.doc is None:
            return
        m = QMenu(self)
        m.addActions([self.a_delete, self.a_extract, self.a_rot_l, self.a_rot_r])
        m.exec(self.thumbs.mapToGlobal(pos))

    def _target_pages(self) -> list[int]:
        """Markierte Seiten, sonst die aktuelle Seite."""
        sel = self.thumbs.selected_pages()
        return sel or [self.view.current_page()]

    # ================================================================== Datei
    def _print_title(self) -> str:
        return self.path.name if self.path else "Unbenannt"

    def _prepare_print(self) -> bool:
        """Offene Eingaben und platzierte Elemente übernehmen, damit sie mitgedruckt werden."""
        if self.doc is None:
            return False
        self.view.close_editor(True)
        if self.view.overlays:
            self.view.set_tool(None)
            self.commit_overlays()
        return True

    def print_document(self):
        if not self._prepare_print():
            return
        try:
            n = printing.print_dialog(self, self.doc, self._print_title(), self.view.current_page(),
                                      self.thumbs.selected_pages())
        except Exception as e:  # Druckerfehler sollen die App nicht beenden
            QMessageBox.warning(self, APP_NAME, f"Drucken fehlgeschlagen:\n{e}")
            return
        if n:
            self.statusBar().showMessage(f"{n} Seite{'n' if n != 1 else ''} an den Drucker geschickt.", 5000)

    def print_preview(self):
        if not self._prepare_print():
            return
        sel = self.thumbs.selected_pages()
        pages = sel if len(sel) > 1 else list(range(self.doc.page_count))
        dlg = printing.PreviewDialog(self.doc, self._print_title(), pages, self)
        dlg.exec()

    def _ask_save_changes(self) -> bool:
        """True = weitermachen, False = abbrechen."""
        if self.doc is not None:
            self.view.close_editor(True)
        if not self.dirty or self.doc is None:
            return True
        r = QMessageBox.question(
            self, APP_NAME, "Das Dokument wurde geändert. Änderungen speichern?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel)
        if r == QMessageBox.StandardButton.Save:
            return self.save()
        return r == QMessageBox.StandardButton.Discard

    def _last_dir(self) -> str:
        return self.settings.value("last_dir", str(Path.home()))

    def _remember_dir(self, p):
        self.settings.setValue("last_dir", str(Path(p).parent))

    def open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Datei öffnen", self._last_dir(), OPEN_FILTER)
        if path:
            self.open_path(path)

    def open_path(self, path: str) -> bool:
        if not self._ask_save_changes():
            return False
        p = Path(path)
        try:
            doc = self._open_with_password(p)
        except Exception as e:  # noqa: BLE001
            self._error(f"„{p.name}“ konnte nicht geöffnet werden.", e)
            return False
        if doc is None:
            return False
        self._remember_dir(p)
        self._add_recent(p)
        is_pdf = p.suffix.lower() == ".pdf"
        self._set_document(doc, p if is_pdf else None, dirty=not is_pdf)
        return True

    def _open_with_password(self, p: Path) -> fitz.Document | None:
        password = None
        while True:
            try:
                return core.open_pdf(p, password)
            except core.PasswordRequired:
                prompt = ("Passwort falsch. Bitte erneut eingeben:" if password is not None
                          else f"„{p.name}“ ist passwortgeschützt. Passwort:")
                password, ok = QInputDialog.getText(self, "Passwort", prompt, QLineEdit.EchoMode.Password)
                if not ok:
                    return None

    def save(self) -> bool:
        if self.doc is None:
            return False
        if self.path is None:
            return self.save_as()
        return self._save_to(self.path)

    def save_as(self) -> bool:
        if self.doc is None:
            return False
        start = str(self.path) if self.path else str(Path(self._last_dir()) / "Dokument.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Speichern unter", start, "PDF (*.pdf)")
        if not path:
            return False
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        return self._save_to(Path(path))

    def _save_to(self, path: Path) -> bool:
        self.view.close_editor(True)
        self.commit_overlays()
        try:
            core.save_pdf(self.doc, path)
        except Exception as e:  # noqa: BLE001
            self._error("Speichern fehlgeschlagen.", e)
            return False
        self.path = path
        self.dirty = False
        self.view.reload_fields()  # Speichern nummeriert PDF-Objekte neu
        self._remember_dir(path)
        self._add_recent(path)
        self._update_ui()
        self.statusBar().showMessage(f"Gespeichert: {path}", 5000)
        return True

    def close_document(self):
        if self._ask_save_changes():
            self._set_document(None, None)

    def _add_recent(self, p: Path):
        recent = [r for r in self.settings.value("recent", [], type=list) if r != str(p)]
        recent.insert(0, str(p))
        self.settings.setValue("recent", recent[:10])

    def _fill_recent(self):
        self.recent_menu.clear()
        recent = [r for r in self.settings.value("recent", [], type=list) if Path(r).exists()]
        if not recent:
            a = self.recent_menu.addAction("(keine)")
            a.setEnabled(False)
        for r in recent:
            self.recent_menu.addAction(r, lambda r=r: self.open_path(r))

    def _on_files_dropped(self, paths: list[str]):
        paths = [p for p in paths if Path(p).suffix.lower() in core.SUPPORTED_EXTENSIONS]
        if not paths:
            return
        if self.doc is None and len(paths) == 1:
            self.open_path(paths[0])
            return
        if self.doc is None:
            self.merge_dialog(paths)
            return
        box = QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setText(f"{len(paths)} Datei(en) abgelegt. Was möchtest du tun?")
        b_insert = box.addButton("In dieses Dokument einfügen", QMessageBox.ButtonRole.AcceptRole)
        b_open = box.addButton("Öffnen" if len(paths) == 1 else "Neue PDF zusammenstellen",
                               QMessageBox.ButtonRole.ActionRole)
        box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is b_insert:
            self._append(paths, fit_a4=True)
        elif box.clickedButton() is b_open:
            if len(paths) == 1:
                self.open_path(paths[0])
            else:
                self.merge_dialog(paths)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self._on_files_dropped([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    # ================================================================== Seiten
    def merge_dialog(self, initial=None):
        if initial is None and self.path is not None and not self.dirty:
            initial = [str(self.path)]
        dlg = MergeDialog(self, initial_paths=initial)
        dlg.last_dir = self._last_dir()
        if not dlg.exec():
            return
        if not self._ask_save_changes():
            return
        try:
            doc = core.merge_files(dlg.paths(), dlg.fit_a4.isChecked())
        except core.PasswordRequired as e:
            self._error(f"„{Path(str(e)).name}“ ist passwortgeschützt. Bitte erst öffnen und "
                        "ohne Passwort speichern.")
            return
        except Exception as e:  # noqa: BLE001
            self._error("Zusammenführen fehlgeschlagen.", e)
            return
        self._set_document(doc, None, dirty=True)
        self.statusBar().showMessage(
            f"Neue PDF mit {doc.page_count} Seiten erstellt – noch nicht gespeichert (Strg+S).", 8000)

    def append_dialog(self):
        if self.doc is None:
            return
        dlg = MergeDialog(self, title="Dateien einfügen", ok_text="Einfügen")
        dlg.last_dir = self._last_dir()
        if dlg.exec():
            self._append(dlg.paths(), dlg.fit_a4.isChecked())

    def _append(self, paths, fit_a4: bool):
        at = self.view.current_page() + 1
        self._push_undo()
        try:
            core.append_files(self.doc, paths, fit_a4, at=at)
        except Exception as e:  # noqa: BLE001
            self._undo.pop()
            self._error("Einfügen fehlgeschlagen.", e)
            return
        self._changed()
        self.view.go_to_page(at)

    def delete_selected(self):
        if self.doc is None:
            return
        if self.view.editing_text() or self.view.editor_widget() is not None:
            return  # Entf gehört dann zum Eingabefeld
        if self.view.remove_selected_overlays():
            return
        if self.view.selected_comment is not None:  # Entf auf einen angeklickten Kommentar
            self.delete_comment()
            return
        pages = self._target_pages()
        self._delete(pages)

    def delete_range(self):
        if self.doc is None:
            return
        dlg = PageRangeDialog(self, "Seiten löschen", "Welche Seiten sollen gelöscht werden?",
                              self.doc.page_count, core.format_page_ranges(self._target_pages()))
        if dlg.exec():
            self._delete(dlg.indices)

    def _delete(self, pages):
        try:
            if len(set(pages)) >= self.doc.page_count:
                raise ValueError("Es kann nicht jede Seite gelöscht werden – mindestens eine muss übrig bleiben.")
            self._push_undo()
            core.delete_pages(self.doc, pages)
        except ValueError as e:
            self._error(str(e))
            return
        self._changed()
        self.statusBar().showMessage(f"{len(set(pages))} Seite(n) gelöscht. Rückgängig mit Strg+Z.", 5000)

    def rotate_selected(self, deg: int):
        if self.doc is None:
            return
        pages = self._target_pages()
        self._push_undo()
        core.rotate_pages(self.doc, pages, deg)
        self._changed()

    def extract_dialog(self):
        if self.doc is None:
            return
        dlg = PageRangeDialog(self, "Seiten als neue PDF speichern",
                              "Welche Seiten sollen in die neue PDF?", self.doc.page_count,
                              core.format_page_ranges(self._target_pages()))
        if not dlg.exec():
            return
        stem = self.path.stem if self.path else "Dokument"
        start = str(Path(self._last_dir()) / f"{stem}_Auszug.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Neue PDF speichern", start, "PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            out = core.extract_pages(self.doc, dlg.indices)
            core.save_pdf(out, path)
            out.close()
        except Exception as e:  # noqa: BLE001
            self._error("Speichern fehlgeschlagen.", e)
            return
        self._remember_dir(path)
        self.statusBar().showMessage(f"{len(dlg.indices)} Seite(n) gespeichert: {path}", 6000)

    def split_dialog(self):
        if self.doc is None:
            return
        folder = QFileDialog.getExistingDirectory(self, "Zielordner für die Einzelseiten", self._last_dir())
        if not folder:
            return
        stem = self.path.stem if self.path else "Dokument"
        try:
            files = core.split_into_single_pages(self.doc, folder, stem)
        except Exception as e:  # noqa: BLE001
            self._error("Aufteilen fehlgeschlagen.", e)
            return
        QMessageBox.information(self, APP_NAME, f"{len(files)} PDF-Dateien gespeichert in:\n{folder}")

    # ================================================================== Unterschrift
    def _migrate_old_signature(self) -> None:
        """Bis 1.2: ein einzelnes Bild per Pfad gemerkt – einmalig in die Bibliothek übernehmen."""
        old = self.settings.value("signature_path", "")
        if not old or self.sig_lib.entries() or self.settings.value("sig_migrated", False, type=bool):
            return
        self.settings.setValue("sig_migrated", True)
        if Path(old).is_file():
            try:
                e = self.sig_lib.add_from_file(old, self._sig_remove_white(), "Meine Unterschrift")
                self.settings.setValue("sig_current", e.id)
            except Exception:  # noqa: BLE001 – altes Bild unlesbar: einfach neu anlegen lassen
                pass

    def _sig_remove_white(self) -> bool:
        return self.settings.value("sig_remove_white", True, type=bool)

    def _current_signature(self) -> core.SavedSignature | None:
        entries = self.sig_lib.entries()
        return next((e for e in entries if e.id == self._sig_id), entries[0] if entries else None)

    def _refresh_signatures(self) -> None:
        """Auswahlliste neu füllen, z. B. nach Hinzufügen oder Löschen."""
        cur = self._current_signature()
        self._sig_id = cur.id if cur else None
        self.sig_combo.blockSignals(True)
        self.sig_combo.clear()
        for e in self.sig_lib.entries():
            try:
                icon = signature_icon(e.path.read_bytes(), QSize(96, 30))
            except OSError:
                continue
            self.sig_combo.addItem(icon, e.name, e.id)
        self.sig_combo.setCurrentIndex(max(0, self.sig_combo.findData(self._sig_id)))
        self.sig_combo.blockSignals(False)
        self.view.set_signature_image(self._signature_bytes())

    def _fill_sig_menu(self) -> None:
        m = self.sig_menu
        m.clear()
        m.addAction(self.a_sign)
        entries = self.sig_lib.entries()
        if entries:
            m.addSeparator()
            for e in entries:
                try:
                    icon = signature_icon(e.path.read_bytes(), QSize(96, 30))
                except OSError:
                    continue
                a = m.addAction(icon, e.name)
                a.setCheckable(True)
                a.setChecked(e.id == self._sig_id)
                a.setEnabled(self.doc is not None)
                a.triggered.connect(lambda checked=False, sid=e.id: self.use_signature(sid))
        m.addSeparator()
        m.addActions([self.a_sign_add, self.a_sign_draw, self.a_sign_manage])

    def _signature_bytes(self) -> bytes | None:
        e = self._current_signature()
        if e is None:
            return None
        try:
            return e.path.read_bytes()
        except OSError:
            return None

    def _set_current_signature(self, sig_id: str | None) -> None:
        self._sig_id = sig_id
        self.settings.setValue("sig_current", sig_id or "")
        self._refresh_signatures()

    def use_signature(self, sig_id: str | None):
        """Gespeicherte Unterschrift auswählen und das Werkzeug damit starten.
        Bereits gesetzte Unterschriften bleiben unverändert – nur wenn das Werkzeug aus ist und
        gezielt eine gesetzte Unterschrift markiert wurde, bekommt diese das neue Bild."""
        if not sig_id or self.sig_lib.get(sig_id) is None:
            return
        self._set_current_signature(sig_id)
        data = self._signature_bytes()
        if data and self.view.tool != "signature" and self.view.replace_selected_signatures(data):
            return
        if self.doc is not None and data:
            self.view.set_tool("signature")

    def add_signature_image(self) -> bool:
        e = add_signature_from_file(self, self.sig_lib, self._sig_remove_white(), self._last_dir())
        if e is None:
            return False
        self.use_signature(e.id)
        return True

    def add_signature_drawn(self) -> bool:
        e = draw_new_signature(self, self.sig_lib)
        if e is None:
            return False
        self.use_signature(e.id)
        return True

    def manage_signatures(self):
        dlg = SignatureManagerDialog(self, self.sig_lib, self._sig_remove_white(), self._last_dir())
        dlg.reload(self._sig_id)
        dlg.exec()
        self.settings.setValue("sig_remove_white", dlg.remove_white.isChecked())
        if dlg.chosen_id:
            self.use_signature(dlg.chosen_id)
        else:
            self._refresh_signatures()

    def _ensure_signature(self, ask: bool = True) -> bool:
        """Gibt es eine gespeicherte Unterschrift? Beim ersten Mal anbieten, eine anzulegen."""
        if self._signature_bytes() is None and ask:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Information)
            box.setWindowTitle(APP_NAME)
            box.setText("Du hast noch keine Unterschrift gespeichert.")
            box.setInformativeText("Lege sie einmalig an – aus einem Bild (am besten PNG mit transparentem "
                                   "oder weißem Hintergrund) oder mit der Maus gezeichnet. Sie bleibt "
                                   "gespeichert, und du kannst später weitere hinzufügen.")
            b_img = box.addButton("Bild wählen …", QMessageBox.ButtonRole.AcceptRole)
            b_draw = box.addButton("Zeichnen …", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is b_img:
                e = add_signature_from_file(self, self.sig_lib, self._sig_remove_white(), self._last_dir())
            elif box.clickedButton() is b_draw:
                e = draw_new_signature(self, self.sig_lib)
            else:
                e = None
            if e is not None:
                self._set_current_signature(e.id)
        data = self._signature_bytes()
        self.view.set_signature_image(data)
        return data is not None

    def start_signature(self):
        """Unterschrift-Werkzeug: Vorschau hängt am Mauszeiger, jeder Klick setzt eine."""
        if self.doc is None:
            self.a_sign.setChecked(False)
            return
        if self.view.tool == "signature":
            self.view.set_tool(None)
            return
        if not self._ensure_signature():
            self.a_sign.setChecked(False)
            return
        self.view.set_tool("signature")

    def _on_signature_field(self, page: int, rect: fitz.Rect):
        """Klick auf ein Unterschriftsfeld: Unterschrift direkt dort einpassen."""
        if self._ensure_signature():
            self.view.add_signature_in(page, rect)

    # ================================================================== Formulare & Ausfüllen
    def _on_field_changed(self, page: int, xref: int, value):
        self._push_undo()
        try:
            core.set_field_value(self.doc, page, xref, value)
        except Exception as e:  # noqa: BLE001
            self._undo.pop()
            self._error("Das Feld konnte nicht ausgefüllt werden.", e)
            return
        self.view.reload_fields()
        self._changed([page])

    def _jump_field(self, step: int):
        idx = self.view.editable_field_indices()
        if not idx:
            self.statusBar().showMessage("Dieses Dokument hat keine ausfüllbaren Felder.", 4000)
            return
        cur = self.view._editor_index
        if cur in idx:
            self.view.close_editor(True, move=step)
            return
        page = self.view.current_page()
        nxt = next((i for i in idx if self.view.fields[i].page >= page), idx[0])
        self.view.go_to_page(self.view.fields[nxt].page)
        self.view.activate_field(nxt)

    def toggle_tool(self, tool: str):
        if self.doc is None:
            return
        self.view.set_tool(None if self.view.tool == tool else tool)

    def _on_tool_changed(self, tool):
        for t, a in self.tool_actions.items():
            a.setChecked(t == tool)
        for t, a in self.comment_actions.items():
            a.setChecked(t == tool)
        if tool in self.view.COMMENT_TOOLS or (tool is None and self._comment_hint):
            self._comment_tool_changed(tool)
            if tool is not None:
                self._update_fill_bar()
                return
        is_sig = tool == "signature"
        for w in self._sig_widgets:
            w.setVisible(is_sig or self._has_pending_signature())
        self.fill_size.setEnabled(not is_sig)
        self.fill_color.setEnabled(not is_sig)
        if is_sig:
            self.fill_hint.setText("Die Unterschrift hängt am Mauszeiger – jeder <b>Klick</b> setzt eine, "
                                   "so oft du willst. Verschieben per Ziehen, Größe an der blauen Ecke, "
                                   "<b>Entf</b> löscht, <b>Esc</b> beendet.")
        elif tool == "text":
            self.fill_size.blockSignals(True)
            self.fill_size.setValue(self.view.text_size)
            self.fill_size.blockSignals(False)
            self.fill_hint.setText("Auf die Seite klicken und schreiben. Doppelklick bearbeitet, "
                                   "Ziehen verschiebt, <b>Entf</b> löscht.")
        elif tool is not None:
            self.fill_size.blockSignals(True)
            self.fill_size.setValue(self.view.symbol_size)
            self.fill_size.blockSignals(False)
            self.fill_hint.setText(f"Auf die Seite klicken, um einen {core.SYMBOLS[tool]} zu setzen. "
                                   "Ziehen verschiebt, blaue Ecke ändert die Größe, <b>Entf</b> löscht.")
        else:
            self.fill_hint.setText("Elemente lassen sich noch verschieben, an der blauen Ecke in der Größe "
                                   "ändern und mit <b>Entf</b> löschen. <b>Fertig</b> (oder Speichern) "
                                   "übernimmt alles fest in die PDF.")
        self._update_fill_bar()
        if tool is not None:
            self.view.setFocus()

    def _has_pending_signature(self) -> bool:
        from .viewer import SignatureItem
        return any(isinstance(it, SignatureItem) for it in self.view.overlays)

    def _on_overlays_changed(self, count: int):
        if count:
            self.dirty = True
        self._on_tool_changed(self.view.tool)
        self._update_ui()

    def _update_fill_bar(self):
        self.fill_bar.setVisible(self.view.tool in self.view.TOOLS or bool(self.view.overlays))

    def _fill_size_changed(self, value: float):
        """Größe gilt für neue Elemente des Werkzeugs und für markierte Elemente."""
        from .viewer import SymbolItem, TextBoxItem
        sel = self.view.selected_overlays()
        texts = [it for it in sel if isinstance(it, TextBoxItem)]
        syms = [it for it in sel if isinstance(it, SymbolItem)]
        if self.view.tool == "text" or (texts and not syms):
            self.view.text_size = value
            self.settings.setValue("text_size", value)
        else:
            self.view.symbol_size = value
            self.settings.setValue("symbol_size", value)
        for it in texts:
            it.set_font_size(value)
        for it in syms:
            it.set_size_pt(value, value * it.h_pt / max(1e-6, it.w_pt))
        self.view._remove_ghost()

    def _fill_color_changed(self, _index: int):
        from .viewer import SymbolItem, TextBoxItem
        col = QColor(self.fill_color.currentData())
        self.view.fill_color = col
        self.settings.setValue("fill_color", col.name())
        for it in self.view.selected_overlays():
            if isinstance(it, TextBoxItem):
                it.setDefaultTextColor(col)
            elif isinstance(it, SymbolItem):
                it.color = QColor(col)
                it.update()
        self.view._remove_ghost()

    def commit_overlays(self) -> bool:
        """Platzierte Texte und Symbole fest in die PDF schreiben (ein Rückgängig-Schritt)."""
        if self.doc is None or not self.view.overlays:
            return False
        items = self.view.take_overlays()
        if not items:
            return False
        self._committing = True
        try:
            self._push_undo()
        finally:
            self._committing = False
        pages = set()
        try:
            for it in items:
                if it["type"] == "image":
                    core.stamp_image(self.doc, it["page"], it["rect"], it["data"])
                    self.settings.setValue("sig_width", it["rect"].width)
                    self.view.signature_width = it["rect"].width
                elif it["type"] == "text":
                    core.insert_text_box(self.doc, it["page"], it["top_left"], it["text"], it["size"],
                                         it["color"], it["ascent"], it["line_height"])
                else:
                    core.draw_symbol(self.doc, it["page"], it["kind"], it["rect"], it["color"])
                pages.add(it["page"])
        except Exception as e:  # noqa: BLE001
            self._error("Texte/Symbole konnten nicht eingefügt werden.", e)
        self._changed(sorted(pages))
        return True

    def finish_fill(self):
        self.view.set_tool(None)
        if self.commit_overlays():
            self.statusBar().showMessage("Fest in die PDF übernommen. Speichern mit Strg+S oder "
                                         "Strg+Umschalt+S.", 8000)
        self._update_fill_bar()

    def discard_fill(self):
        self.view.clear_overlays()
        self.view.set_tool(None)
        self._update_fill_bar()

    # ================================================================== Kommentieren
    _comment_hint = False

    def toggle_comment_tool(self, tool: str):
        if self.doc is None:
            self.comment_actions[tool].setChecked(False)
            return
        self._color_tool = tool
        if tool in self.view.MARKUP_TOOLS and self.view.tool != tool and self.view.has_selection():
            # Text ist schon markiert: gleich anwenden, ohne das Werkzeug einzuschalten
            self.comment_actions[tool].setChecked(self.view.tool == tool)
            self._on_markup(tool)
            self._update_comment_color_icon()
            return
        if self.view.tool in self.view.TOOLS and self.view.overlays:
            self.commit_overlays()
        self.view.set_tool(None if self.view.tool == tool else tool)

    _COMMENT_HINTS = {
        "highlight": "Hervorheben: Text mit der Maus markieren – loslassen färbt ihn ein. Esc beendet.",
        "underline": "Unterstreichen: Text mit der Maus markieren. Esc beendet.",
        "strikeout": "Durchstreichen: Text mit der Maus markieren. Esc beendet.",
        "note": "Notiz: auf die Stelle klicken, an die die Notiz soll. Esc beendet.",
        "ink": "Freihand: mit gedrückter Maustaste zeichnen, beliebig oft. Esc beendet.",
    }

    def _comment_tool_changed(self, tool):
        if tool is None:
            self.statusBar().clearMessage()
            self._comment_hint = False
            return
        self._color_tool = tool
        self._update_comment_color_icon()
        self.statusBar().showMessage(self._COMMENT_HINTS[tool])
        self._comment_hint = True
        self.view.setFocus()

    def _ask_note_text(self, title: str, text: str = "") -> str | None:
        """Notiztext abfragen (None = abgebrochen)."""
        value, ok = QInputDialog.getMultiLineText(self, title, "Text der Notiz:", text)
        return value if ok else None

    @staticmethod
    def _rgb(col: QColor) -> tuple[float, float, float]:
        return (col.redF(), col.greenF(), col.blueF())

    def _on_markup(self, tool: str):
        ranges = self.view.selection_ranges()
        if self.doc is None or not ranges:
            return
        self._push_undo()
        pages = []
        col = self._rgb(self.view.comment_colors[tool])
        try:
            for page, start, end in ranges:
                rects = core.line_rects(self.view.page_text(page), start, end)
                if core.add_markup(self.doc, page, tool, rects, col) is not None:
                    pages.append(page)
        except Exception as e:  # noqa: BLE001
            self._error("Der Text konnte nicht markiert werden.", e)
        self._changed(pages)
        self.statusBar().showMessage(f"{COMMENT_LABELS[tool]}: erledigt. Rechtsklick darauf ändert Farbe, "
                                     "Notiz oder löscht.", 5000)

    def _on_note(self, page: int, point):
        if self.doc is None:
            return
        text = self._ask_note_text("Neue Notiz")
        self.view.set_tool(None)
        if text is None:
            return
        self._push_undo()
        try:
            xref = core.add_note(self.doc, page, point, text, self._rgb(self.view.comment_colors["note"]))
        except Exception as e:  # noqa: BLE001
            self._error("Die Notiz konnte nicht eingefügt werden.", e)
            return
        self._changed([page])
        self.view.select_comment(page, xref)

    def _on_ink(self, page: int, points: list):
        if self.doc is None:
            return
        self._push_undo()
        try:
            core.add_ink(self.doc, page, [points], self._rgb(self.view.comment_colors["ink"]),
                         self.view.ink_width)
        except Exception as e:  # noqa: BLE001
            self._error("Die Zeichnung konnte nicht eingefügt werden.", e)
        self._changed([page])

    def _on_comment_action(self, action: str, c: core.Comment, arg):
        if self.doc is None:
            return
        try:
            if action == "delete":
                self._push_undo()
                core.delete_comment(self.doc, c.page, c.xref)
                self.view._set_comment_selection(None)
            elif action == "edit":
                title = "Notiz bearbeiten" if c.kind == "note" or c.content else "Notiz hinzufügen"
                text = self._ask_note_text(title, c.content)
                if text is None or text == c.content:
                    return
                self._push_undo()
                core.set_comment_text(self.doc, c.page, c.xref, text)
            elif action == "color":
                self._push_undo()
                core.set_comment_color(self.doc, c.page, c.xref, self._rgb(QColor(arg)))
            else:
                return
        except Exception as e:  # noqa: BLE001
            self._error("Der Kommentar konnte nicht geändert werden.", e)
            return
        self._changed([c.page])

    def delete_comment(self):
        c = self.view.selected_comment
        if c is not None:
            self._on_comment_action("delete", c, None)

    def _fill_comment_color_menu(self):
        m = self.comment_color_menu
        m.clear()
        sel = self.view.selected_comment
        current = self.view.comment_colors[self._color_tool].name()
        if sel is not None:
            m.addSection(f"Ausgewählter Kommentar ({sel.label})")
        else:
            m.addSection(f"Für {COMMENT_LABELS[self._color_tool]}")
        for name, hexcol in core.COMMENT_COLORS:
            a = m.addAction(self._swatch(QColor(hexcol)), name)
            a.setCheckable(True)
            a.setChecked(sel is None and hexcol == current)
            a.triggered.connect(lambda checked=False, h=hexcol: self._set_comment_color(h))

    def _set_comment_color(self, hexcol: str):
        sel = self.view.selected_comment
        if sel is not None:
            self._on_comment_action("color", sel, hexcol)
            return
        tool = self._color_tool
        self.view.comment_colors[tool] = QColor(hexcol)
        self.settings.setValue(f"comment_color_{tool}", hexcol)
        self._update_comment_color_icon()

    def _set_ink_width(self, w: float):
        self.view.ink_width = w
        self.settings.setValue("ink_width", w)
        if self.view.tool != "ink" and self.doc is not None:
            self.view.set_tool("ink")

    @staticmethod
    def _swatch(col: QColor, size: int = 32) -> QIcon:
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(0, 0, 0, 90), max(1, size // 16)))
        p.setBrush(col)
        m = size // 6
        p.drawRoundedRect(m, m, size - 2 * m, size - 2 * m, size / 6, size / 6)
        p.end()
        return QIcon(pm)

    def _update_comment_color_icon(self):
        if not hasattr(self, "a_comment_color"):
            return
        self.a_comment_color.setIcon(self._swatch(self.view.comment_colors[self._color_tool]))
        self.a_comment_color.setToolTip(f"Farbe für {COMMENT_LABELS[self._color_tool]} "
                                        "(oder für den ausgewählten Kommentar)")

    # Kommentarliste rechts
    def _build_comment_panel(self) -> QWidget:
        panel = QWidget(self)
        panel.setObjectName("commentPanel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(6)
        head = QHBoxLayout()
        self.comment_title = QLabel("<b>Kommentare</b>")
        head.addWidget(self.comment_title, 1)
        close = QToolButton(panel)
        close.setText("✕")
        close.setAutoRaise(True)
        close.setToolTip("Kommentarliste schließen")
        close.clicked.connect(lambda: self.toggle_comment_panel(False))
        head.addWidget(close)
        v.addLayout(head)
        self.comment_list = QListWidget(panel)
        self.comment_list.setObjectName("comments")
        self.comment_list.setWordWrap(True)
        self.comment_list.setIconSize(QSize(14, 14))
        self.comment_list.itemClicked.connect(self._comment_item_clicked)
        self.comment_list.itemDoubleClicked.connect(self._comment_item_double_clicked)
        self.comment_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.comment_list.customContextMenuRequested.connect(self._comment_list_menu)
        v.addWidget(self.comment_list, 1)
        self.comment_empty = QLabel("Noch keine Kommentare. Im Reiter <i>Kommentieren</i> Text hervorheben, "
                                    "Notizen anheften oder zeichnen.")
        self.comment_empty.setWordWrap(True)
        v.addWidget(self.comment_empty)
        panel.setMinimumWidth(200)
        panel.hide()
        return panel

    def toggle_comment_panel(self, on: bool | None = None):
        if on is None:
            on = not self.comment_panel.isVisible()
        self.a_comment_list.setChecked(on)
        self.comment_panel.setVisible(on)
        self._refresh_comment_list()

    def _refresh_comment_list(self):
        if not hasattr(self, "comment_panel") or not self.comment_panel.isVisible():
            return
        lst = self.comment_list
        lst.clear()
        items = core.comments(self.doc) if self.doc is not None else []
        for c in items:
            text = c.content.strip() or (f"„{c.marked_text}“" if c.marked_text else "")
            if len(text) > 160:
                text = text[:157] + "…"
            head = f"Seite {c.page + 1} · {c.label}" + (f" · {c.author}" if c.author else "")
            it = QListWidgetItem(f"{head}\n{text}" if text else head)
            it.setData(Qt.ItemDataRole.UserRole, (c.page, c.xref))
            if c.color:
                it.setIcon(self._swatch(QColor.fromRgbF(*c.color), 14))
            it.setToolTip(c.content or c.marked_text)
            lst.addItem(it)
        self.comment_title.setText(f"<b>Kommentare</b> ({len(items)})" if items else "<b>Kommentare</b>")
        self.comment_empty.setVisible(not items)

    def _on_comment_selected(self, c):
        self._update_ui()
        if self.comment_panel.isVisible():
            lst = self.comment_list
            lst.blockSignals(True)
            lst.clearSelection()
            for i in range(lst.count()):
                if c is not None and lst.item(i).data(Qt.ItemDataRole.UserRole) == (c.page, c.xref):
                    lst.setCurrentRow(i)
                    lst.scrollToItem(lst.item(i))
                    break
            lst.blockSignals(False)

    def _comment_item_clicked(self, it: QListWidgetItem):
        page, xref = it.data(Qt.ItemDataRole.UserRole)
        self.view.select_comment(page, xref)

    def _comment_item_double_clicked(self, it: QListWidgetItem):
        page, xref = it.data(Qt.ItemDataRole.UserRole)
        c = self.view.select_comment(page, xref)
        if c is not None:
            self._on_comment_action("edit", c, None)

    def _comment_list_menu(self, pos):
        it = self.comment_list.itemAt(pos)
        if it is None:
            return
        page, xref = it.data(Qt.ItemDataRole.UserRole)
        c = self.view.select_comment(page, xref)
        if c is not None:
            self.view.comment_menu(c).exec(self.comment_list.viewport().mapToGlobal(pos))

    # ================================================================== Sonstiges
    def _error(self, text: str, exc: Exception | None = None):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(APP_NAME)
        box.setText(text)
        if exc is not None:
            box.setInformativeText(str(exc))
            box.setDetailedText("".join(traceback.format_exception(exc)))
        box.exec()

    def _set_as_default(self):
        if sys.platform == "darwin":
            QMessageBox.information(
                self, APP_NAME,
                "So wird der PDF-Reader auf dem Mac zum Standard für PDFs:<br><br>"
                "Im Finder eine PDF mit Rechtsklick (bzw. Control-Klick) anklicken → "
                "<i>Informationen</i> → unter <b>Öffnen mit</b> <b>PDF-Reader</b> wählen → "
                "<b>Alle ändern …</b> → <i>Fortfahren</i>.")
            return
        if sys.platform != "win32":
            QMessageBox.information(self, APP_NAME, "Das geht nur unter Windows und macOS.")
            return
        scope = winintegration.registration_scope()
        if scope is None:
            QMessageBox.information(
                self, APP_NAME,
                "Damit Windows den PDF-Reader als Standard-Programm anbietet, muss er einmal mit dem "
                "Installer <b>PDFReader-Setup-…exe</b> (unter GitHub → Releases) installiert werden.<br><br>"
                "Die einzelne EXE-Datei ohne Installer kannst du alternativ so zuordnen: Rechtsklick auf "
                "eine PDF → <i>Öffnen mit</i> → <i>Andere App auswählen</i> → <i>App auf dem PC "
                "auswählen</i> → PDFReader.exe wählen → <i>Immer</i>.")
            return
        QMessageBox.information(
            self, APP_NAME,
            "Gleich öffnen sich die Windows-Einstellungen. Klicke dort bei <b>.pdf</b> auf das "
            "aktuelle Programm und wähle <b>PDF-Reader</b> (bzw. oben auf <i>Standard festlegen</i>).")
        try:
            winintegration.open_default_apps_settings(scope)
        except OSError as e:
            self._error("Die Windows-Einstellungen konnten nicht geöffnet werden.", e)

    def _about(self):
        QMessageBox.about(self, APP_NAME,
                          f"<b>{APP_NAME}</b> {__version__}<br>Privater PDF-Reader und -Editor.<br>"
                          f"PyMuPDF {fitz.VersionBind} · Qt (PySide6)")

    def _prepare_update(self) -> bool:
        """Vor dem Update: Änderungen sichern oder verwerfen. False = Update abbrechen."""
        if not self._ask_save_changes():
            return False
        self.dirty = False  # beim Beenden für das Update nicht noch einmal fragen
        return True

    def closeEvent(self, event):
        if not self._ask_save_changes():
            event.ignore()
            return
        self.settings.setValue("geometry", self.saveGeometry())
        event.accept()


class PdfApplication(QApplication):
    """Fängt unter macOS das Öffnen von Dateien aus dem Finder ab (Doppelklick, „Öffnen mit“,
    Ablegen auf dem Dock-Symbol). macOS übergibt die Datei nicht als Argument, sondern als Ereignis."""

    def __init__(self, argv):
        super().__init__(argv)
        self.window = None
        self.pending: list[str] = []

    def event(self, e):
        if e.type() == QEvent.Type.FileOpen:
            path = e.file()
            if path:
                if self.window is None:
                    self.pending.append(path)
                else:
                    self.window.raise_()
                    self.window.activateWindow()
                    self.window.open_path(path)
            return True
        return super().event(e)


def main(argv=None):
    argv = sys.argv if argv is None else argv
    app = PdfApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("PrivatePDF")
    if "--selftest-network" in argv:  # nur für den automatischen Build-Test
        from .updater import network_selftest
        return network_selftest()
    win = MainWindow()
    app.window = win
    win.show()
    win.updater.check_on_startup()
    # macOS hängt beim Start aus dem Finder ein -psn_…-Argument an, das wird hier mit ausgefiltert.
    files = [a for a in argv[1:] if not a.startswith("-")] + app.pending
    app.pending.clear()
    if files:
        QTimer.singleShot(0, lambda: win.open_path(files[-1]))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
