"""Schwärzen in der Oberfläche: Reiter „Schwärzen“, Hinweisleiste und Ablauf.

Ablauf wie in Acrobat: Stellen markieren (Rechteck aufziehen, Wort anklicken, markierten Text oder
alle Fundstellen eines Suchbegriffs), prüfen, dann „Schwärzen anwenden“. Erst dann wird der Inhalt
endgültig entfernt (bis zum Speichern mit Strg+Z rückgängig zu machen).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QMenuBar,
    QMessageBox,
    QPushButton,
)

from . import icons, redaction

if TYPE_CHECKING:  # pragma: no cover
    from .app import MainWindow
    from .ribbon import Ribbon

# Symbole aus Lucide (https://lucide.dev), ISC-Lizenz – siehe icons.py
icons.PATHS.update({
    "square-dashed": '<path d="M5 3a2 2 0 0 0-2 2" /> <path d="M19 3a2 2 0 0 1 2 2" /> '
                     '<path d="M21 19a2 2 0 0 1-2 2" /> <path d="M5 21a2 2 0 0 1-2-2" /> <path d="M9 3h1" /> '
                     '<path d="M9 21h1" /> <path d="M14 3h1" /> <path d="M14 21h1" /> <path d="M3 9v1" /> '
                     '<path d="M21 9v1" /> <path d="M3 14v1" /> <path d="M21 14v1" />',
    "text-search": '<path d="M21 5H3" /> <path d="M10 12H3" /> <path d="M10 19H3" /> '
                   '<circle cx="17" cy="15" r="3" /> <path d="m21 19-1.9-1.9" />',
    "shield-check": '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 '
                    '1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z" /> '
                    '<path d="m9 12 2 2 4-4" />',
    "eraser": '<path d="m7 21-4.3-4.3c-1-1-1-2.5 0-3.4l9.6-9.6c1-1 2.5-1 3.4 0l5.6 5.6c1 1 1 2.5 0 3.4L13 21" /> '
              '<path d="M22 21H7" /> <path d="m5 11 9 9" />',
    "eye-off": '<path d="M10.733 5.076a10.744 10.744 0 0 1 11.205 6.575 1 1 0 0 1 0 .696 10.747 10.747 0 0 1-1.444 '
               '2.49" /> <path d="M14.084 14.158a3 3 0 0 1-4.242-4.242" /> <path d="M17.479 17.499a10.75 10.75 0 0 '
               '1-15.417-5.151 1 1 0 0 1 0-.696 10.75 10.75 0 0 1 4.446-5.143" /> <path d="m2 2 20 20" />',
})

HINT_TOOL = ("Rechteck über die Stelle <b>ziehen</b> oder auf ein Wort <b>klicken</b>. Markierungen lassen sich "
             "verschieben, an der Ecke vergrößern und mit <b>Entf</b> löschen. <b>Esc</b> beendet das Werkzeug.")
HINT_MARKS = ("Rot markierte Stellen werden erst mit <b>Schwärzen anwenden</b> endgültig entfernt – "
              "bis dahin ist nichts verändert.")


class RedactController(QObject):
    """Aktionen, Reiter und Leiste fürs Schwärzen. Das Hauptfenster ruft nur wenige Haken auf."""

    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        self.win = win
        self.view = win.view
        A = win._act
        self.a_tool = A("Bereich schwärzen", lambda: self.view.set_redacting(not self.view.redacting),
                        "Ctrl+Shift+X", "Stelle zum Schwärzen markieren: Rechteck ziehen oder auf ein Wort klicken")
        self.a_tool.setCheckable(True)
        self.a_search = A("Text suchen und schwärzen …", self.mark_search, None,
                          "Alle Fundstellen eines Wortes (z. B. Name, IBAN) zum Schwärzen markieren")
        self.a_selection = A("Markierten Text schwärzen", self.mark_selection, None,
                             "Den mit der Maus markierten Text zum Schwärzen vormerken")
        self.a_clear = A("Markierungen entfernen", self.clear_marks, None,
                         "Alle noch nicht angewendeten Schwärzungs-Markierungen verwerfen")
        self.a_apply = A("Schwärzen anwenden …", self.apply, None,
                         "Inhalt unter allen Markierungen endgültig aus der PDF entfernen")
        self.a_hidden = A("Versteckte Informationen entfernen …", self.remove_hidden, None,
                          "Autor, Titel, Metadaten, Anhänge und Skripte aus der PDF löschen")
        for a, text in ((self.a_tool, "Bereich"), (self.a_search, "Text suchen …"),
                        (self.a_selection, "Markierten Text"), (self.a_clear, "Alle entfernen"),
                        (self.a_apply, "Schwärzen anwenden"), (self.a_hidden, "Versteckte Infos")):
            a.setIconText(text)
        self.actions = [self.a_tool, self.a_search, self.a_selection, self.a_clear, self.a_apply, self.a_hidden]
        self.icon_names = {self.a_tool: "square-dashed", self.a_search: "text-search",
                           self.a_selection: "text-select", self.a_clear: "eraser",
                           self.a_apply: "shield-check", self.a_hidden: "eye-off"}
        self.bar = self._build_bar()
        self.view.redactModeChanged.connect(self._on_mode)
        self.view.redactMarksChanged.connect(self._on_marks)
        self.view.selectionChanged.connect(lambda _has: self.update_enabled())
        self.update_enabled()

    # ------------------------------------------------------------------ Aufbau
    def _build_bar(self) -> QFrame:
        bar = QFrame(self.win)
        bar.setObjectName("fillbar")  # gleiche Farben wie die Ausfüllen-Leiste
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(10, 4, 10, 4)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.hint, 1)
        self.apply_button = QPushButton("Schwärzen anwenden …")
        self.apply_button.clicked.connect(self.apply)
        clear = QPushButton("Markierungen entfernen")
        clear.clicked.connect(self.clear_marks)
        done = QPushButton("Werkzeug beenden")
        done.clicked.connect(lambda: self.view.set_redacting(False))
        self.done_button = done
        for b in (self.apply_button, clear, done):
            lay.addWidget(b)
        bar.hide()
        return bar

    def add_menu(self, mb: QMenuBar) -> QMenu:
        m = mb.addMenu("Sch&wärzen")
        m.addActions([self.a_tool, self.a_search, self.a_selection])
        m.addSeparator()
        m.addActions([self.a_apply, self.a_clear])
        m.addSeparator()
        m.addAction(self.a_hidden)
        return m

    def add_ribbon_tab(self, r: "Ribbon") -> None:
        tab = r.add_tab("Schwärzen")
        g = r.add_group(tab, "Markieren")
        g.big(self.a_tool)
        g.big(self.a_search)
        g.small(self.a_selection)
        g.small(self.a_clear)
        g.finish()
        g = r.add_group(tab, "Anwenden")
        g.big(self.a_apply)
        g = r.add_group(tab, "Dokument")
        g.big(self.a_hidden)

    def apply_icons(self, t) -> None:
        for a, name in self.icon_names.items():
            a.setIcon(icons.icon(name, t.accent if a is self.a_apply else t.icon, t.disabled))

    # ------------------------------------------------------------------ Zustand
    def update_enabled(self) -> None:
        has = self.win.doc is not None
        n = len(self.view.redact_marks)
        for a in (self.a_tool, self.a_search, self.a_hidden):
            a.setEnabled(has)
        self.a_selection.setEnabled(has and self.view.has_selection())
        self.a_apply.setEnabled(has and n > 0)
        self.a_clear.setEnabled(n > 0)
        self.apply_button.setEnabled(n > 0)

    def _on_mode(self, on: bool) -> None:
        self.a_tool.setChecked(on)
        self._refresh_bar()

    def _on_marks(self, count: int) -> None:
        if count:
            self.win.dirty = True
            self.win._update_ui()
        self._refresh_bar()

    def _refresh_bar(self) -> None:
        n = len(self.view.redact_marks)
        parts = []
        if n:
            parts.append(f"<b>{n} {'Stelle' if n == 1 else 'Stellen'} markiert.</b>")
        parts.append(HINT_TOOL if self.view.redacting else HINT_MARKS)
        self.hint.setText(" ".join(parts))
        self.done_button.setVisible(self.view.redacting)
        self.bar.setVisible(self.view.redacting or n > 0)
        self.update_enabled()

    # ------------------------------------------------------------------ Markieren
    def mark_selection(self) -> None:
        n = self.view.mark_selection_for_redaction()
        if n:
            self.win.statusBar().showMessage("Markierter Text ist zum Schwärzen vorgemerkt.", 5000)
        else:
            self.win.statusBar().showMessage("Zuerst Text mit der Maus markieren.", 4000)

    def mark_search(self) -> None:
        win = self.win
        if win.doc is None:
            return
        preset = self.view.selected_text().strip() or win.search_bar.text().strip()
        query, ok = QInputDialog.getText(win, "Text suchen und schwärzen",
                                         "Welcher Text soll überall im Dokument geschwärzt werden?\n"
                                         "(Groß-/Kleinschreibung egal)", text=preset.splitlines()[0] if preset else "")
        if not ok or not query.strip():
            return
        self.mark_query(query)

    def mark_query(self, query: str) -> int:
        """Alle Fundstellen von `query` markieren; liefert die Anzahl."""
        win = self.win
        areas = redaction.search_areas(win.doc, query, cache=win._text_cache)
        if not areas:
            QMessageBox.information(win, "Schwärzen", f"„{query.strip()}“ kommt im Dokument nicht vor.\n\n"
                                    "Hinweis: In eingescannten Seiten ohne Texterkennung lässt sich nicht "
                                    "suchen – dort die Stelle als Bereich markieren.")
            return 0
        n = self.view.add_redact_marks(areas)
        self.view.go_to_page(areas[0][0])
        pages = len({p for p, _r in areas})
        win.statusBar().showMessage(f"{n} Fundstelle(n) auf {pages} Seite(n) zum Schwärzen markiert – "
                                    "bitte prüfen und dann „Schwärzen anwenden“.", 10000)
        return n

    def clear_marks(self) -> None:
        self.view.clear_redact_marks()

    # ------------------------------------------------------------------ Anwenden
    def _confirm(self, n: int, pages: int) -> tuple[bool, bool]:
        """(anwenden?, versteckte Informationen auch entfernen?)"""
        box = QMessageBox(self.win)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Schwärzen anwenden")
        box.setText(f"{n} {'Stelle' if n == 1 else 'Stellen'} auf {pages} Seite(n) schwärzen?")
        box.setInformativeText(
            "Text, Bilder und Grafiken unter den Markierungen werden endgültig aus der PDF entfernt – "
            "nicht nur überdeckt. Auch Formularfelder, Kommentare und Links dort werden gelöscht.\n\n"
            "Bis zum Speichern lässt sich das mit Strg+Z rückgängig machen. Tipp: mit „Speichern unter“ "
            "als neue Datei speichern, dann bleibt das Original erhalten.")
        cb = QCheckBox("Auch versteckte Informationen entfernen (Autor, Titel, Metadaten, Anhänge, Skripte)")
        box.setCheckBox(cb)
        ok = box.addButton("Schwärzen", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(ok)
        box.exec()
        return box.clickedButton() is ok, cb.isChecked()

    def apply(self, ask: bool = True, hidden_info: bool = False) -> bool:
        win = self.win
        if win.doc is None:
            return False
        self.view.close_editor(True)
        win.commit_overlays()  # eingefügte Texte unter einer Markierung sollen mit verschwinden
        areas = self.view.redact_areas()
        if not areas:
            QMessageBox.information(win, "Schwärzen", "Es ist noch nichts markiert.\n\nIm Reiter „Schwärzen“ "
                                    "mit „Bereich“ ein Rechteck aufziehen oder mit „Text suchen …“ alle "
                                    "Fundstellen eines Wortes markieren.")
            return False
        if ask:
            go, hidden_info = self._confirm(len(areas), len({p for p, _r in areas}))
            if not go:
                return False
        win._push_undo()
        try:
            res = redaction.apply_redactions(win.doc, areas)
            if hidden_info:
                redaction.remove_hidden_info(win.doc)
        except Exception as e:  # noqa: BLE001
            win._error("Schwärzen fehlgeschlagen.", e)
            win.undo()
            return False
        self.view.set_redacting(False)
        self.view.clear_redact_marks()
        win._changed(list(res.pages))
        if res.removed_fields:
            self.view.reload_fields()
        extra = " Versteckte Informationen wurden entfernt." if hidden_info else ""
        win.statusBar().showMessage(f"{res.areas} Stelle(n) geschwärzt.{extra} Jetzt speichern, am besten mit "
                                    "„Speichern unter“ als neue Datei. Rückgängig mit Strg+Z.", 12000)
        return True

    def remove_hidden(self) -> None:
        win = self.win
        if win.doc is None:
            return
        if QMessageBox.question(win, "Versteckte Informationen entfernen",
                                "Autor, Titel und weitere Dokumenteigenschaften, XML-Metadaten, angehängte "
                                "Dateien, Skripte und eingebettete Vorschaubilder aus der PDF löschen?\n\n"
                                "Der sichtbare Inhalt bleibt unverändert.") != QMessageBox.StandardButton.Yes:
            return
        win._push_undo()
        redaction.remove_hidden_info(win.doc)
        win._changed([])
        win.statusBar().showMessage("Versteckte Informationen entfernt. Speichern nicht vergessen.", 8000)

    # ------------------------------------------------------------------ Haken fürs Hauptfenster
    def before_save(self) -> bool:
        """Vor dem Speichern: noch nicht angewendete Markierungen ansprechen. False = abbrechen."""
        n = len(self.view.redact_marks)
        if not n or self.win.doc is None:
            return True
        box = QMessageBox(self.win)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Schwärzen")
        box.setText(f"{n} markierte {'Stelle ist' if n == 1 else 'Stellen sind'} noch nicht geschwärzt.")
        box.setInformativeText("Die roten Markierungen werden nicht mitgespeichert. Jetzt schwärzen?")
        b_apply = box.addButton("Schwärzen und speichern", QMessageBox.ButtonRole.AcceptRole)
        b_skip = box.addButton("Ohne Schwärzen speichern", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(b_apply)
        box.exec()
        if box.clickedButton() is b_apply:
            return self.apply(ask=False)
        return box.clickedButton() is b_skip
