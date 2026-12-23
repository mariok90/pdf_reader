# Changelog

Alle wichtigen Änderungen am PDF-Reader stehen hier.
Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), Versionsnummern nach
[Semantic Versioning](https://semver.org/lang/de/): `MAJOR.MINOR.PATCH`

- **PATCH** (1.0.**1**): Fehlerbehebungen, nichts Neues
- **MINOR** (1.**1**.0): neue Funktionen
- **MAJOR** (**2**.0.0): große Umbauten oder Änderungen, die bisheriges Verhalten brechen

## [Unveröffentlicht]

## [1.10.0] - 2026-12-23

### Neu
- **Kommentieren** im neuen Reiter *Kommentieren*:
  - Text **hervorheben** (Strg+H), **unterstreichen** und **durchstreichen**: Werkzeug wählen und Text mit der Maus
    überstreichen – oder erst Text markieren und dann auf das Werkzeug klicken.
  - **Notizen** an eine Stelle heften (Strg+Umschalt+N). Der Text erscheint, wenn die Maus darüber steht.
  - **Freihand zeichnen** (Strg+Umschalt+P), Stiftstärke fein, mittel oder dick.
  - **Farbe** je Werkzeug wählbar (Gelb, Grün, Blau, Rosa, Orange, Rot, Schwarz); die Wahl bleibt gespeichert.
  - Kommentare **anklicken** und mit **Entf** löschen, per **Doppelklick** eine Notiz dazuschreiben oder ändern,
    per **Rechtsklick** umfärben, löschen oder den markierten Text kopieren.
  - **Kommentarliste** rechts mit allen Kommentaren des Dokuments; ein Klick springt hin.
- Kommentare werden als echte PDF-Kommentare gespeichert: Acrobat, die Vorschau am Mac und andere Programme
  zeigen sie ebenfalls an, und vorhandene Kommentare aus anderen Programmen erscheinen in der Liste.

## [1.9.0] - 2026-12-23

### Neu
- **Drucken** (Strg+P, *Datei → Drucken* oder *Start → Drucken*): ganzes Dokument, aktuelle Seite, ein
  Seitenbereich oder die links markierten Seiten. Die Seiten werden aufs Papier eingepasst, Querformat-Seiten
  automatisch gedreht. Ausgefüllte Felder, Texte, Symbole und Unterschriften werden mitgedruckt.
- **Druckvorschau** (*Datei → Druckvorschau*): zeigt, wie die Seiten auf dem Papier liegen, und druckt direkt
  daraus; auf Wunsch in Originalgröße statt eingepasst.

## [1.8.0] - 2026-12-23

### Neu
- **Neue Oberfläche mit Reitern**: *Datei*, *Start*, *Seiten*, *Ausfüllen & Unterschreiben* und *Ansicht*, darunter
  gruppierte Werkzeuge mit Symbolen. Speichern, Rückgängig und Design sind oben rechts immer erreichbar.
- **Helles und dunkles Design**: richtet sich standardmäßig nach der System-Einstellung (auch beim Umschalten
  im laufenden Betrieb) und lässt sich fest auf *Hell* oder *Dunkel* stellen.

### Geändert
- Die Menüleiste ist unter Windows ausgeblendet, alle Befehle und Tastenkürzel gibt es weiter über die Reiter.
  Auf dem Mac bleibt die Menüleiste oben am Bildschirm.
- Seitenvorschauen werden beim Auswählen nicht mehr bläulich eingefärbt.

## [1.7.0] - 2026-12-22

### Neu
- **Text markieren und kopieren**: Text einfach mit der Maus markieren (über Zeilen und Seiten hinweg),
  **Doppelklick** markiert ein Wort, **Umschalt+Klick** erweitert die Markierung. **Strg+C** oder Rechtsklick →
  *Kopieren* legt den Text in die Zwischenablage, Zeilenumbrüche bleiben erhalten. **Strg+A** markiert den ganzen
  Text, **Esc** oder ein Klick daneben hebt die Markierung auf. Über Text wird der Mauszeiger zum Textcursor.

## [1.6.0] - 2026-12-22

### Neu
- **Suchen im Dokument** (Strg+F oder *🔍 Suchen*): durchsucht alle Seiten, Groß-/Kleinschreibung egal, auch bei
  Umlauten. Alle Treffer werden gelb markiert, der aktuelle orange, mit Trefferzahl („3 von 12 Treffer“).
  **Enter**/**F3** springt zum nächsten Treffer, **Umschalt+Enter**/**Umschalt+F3** zum vorherigen, **Esc**
  schließt die Suche. Funktioniert auch über Zeilenumbrüche hinweg und auf gedrehten Seiten.

## [1.5.0] - 2026-12-22

### Neu
- **Automatische Updates**: beim Start (höchstens einmal am Tag) schaut die App nach einer neuen Version und
  zeigt, was neu ist. Unter Windows genügt ein Klick auf *Jetzt aktualisieren*: das Update wird geladen, die App
  schließt sich kurz und startet in der neuen Version wieder. Auf dem Mac wird die passende DMG-Datei geladen und
  geöffnet. *Hilfe → Nach Updates suchen …* prüft sofort; das automatische Prüfen lässt sich dort abschalten, eine
  Version lässt sich überspringen.

## [1.4.0] - 2026-12-22

### Neu
- **Mac-Version**: den PDF-Reader gibt es jetzt auch als Mac-App (`PDFReader-…-mac-apple-silicon.dmg` für Macs mit
  Apple-Chip, `PDFReader-…-mac-intel.dmg` für Intel-Macs) auf der Release-Seite.
- Auf dem Mac öffnen sich PDFs per Doppelklick, über *Öffnen mit* oder durch Ziehen auf das Dock-Symbol im
  PDF-Reader. *Hilfe → Als Standard-PDF-Programm festlegen …* erklärt, wie er dort zum Standard wird.

## [1.3.1] - 2026-12-22

### Behoben
- Beim Ausfüllen von Formularfeldern war der getippte Text im dunklen Windows-Design unsichtbar (helle Schrift
  auf weißem Feld) und erschien erst nach dem Verlassen des Feldes. Die Schrift im Feld ist jetzt immer schwarz.

## [1.3.0] - 2026-11-30

### Neu
- **Unterschriften-Bibliothek**: beliebig viele Unterschriften dauerhaft in der App speichern – aus einem Bild
  oder direkt mit der Maus gezeichnet. Auswahl über den Pfeil neben *✍ Unterschrift*, die Auswahlliste in der
  Ausfüll-Leiste oder *Unterschrift → Unterschriften verwalten …* (umbenennen, sortieren, löschen).
- **Beliebig viele Unterschriften setzen**: das Unterschrift-Werkzeug bleibt nach dem Klick aktiv, jeder weitere
  Klick setzt eine weitere Unterschrift; **Esc** beendet es.

### Geändert
- Die bisher gemerkte Unterschrift wird beim ersten Start automatisch als „Meine Unterschrift“ übernommen.

### Behoben
- Eine andere Unterschrift zu wählen hat bereits gesetzte, noch nicht übernommene Unterschriften
  überschrieben. Gesetzte Unterschriften behalten jetzt ihr Bild.

## [1.2.0] - 2026-11-10

### Neu
- **Installer** (`PDFReader-Setup-vX.Y.Z.exe`): installiert den Reader ohne Administratorrechte, legt einen
  Startmenü-Eintrag an und meldet ihn bei Windows als PDF-Programm an. Danach lässt er sich unter
  *Einstellungen → Apps → Standard-Apps* als Standard für PDFs festlegen; am Ende der Installation
  öffnet sich die passende Seite direkt. Deinstallieren über *Apps → Installierte Apps*.
- Menü *Hilfe → Als Standard-PDF-Programm festlegen …* öffnet die Windows-Einstellungen an der richtigen Stelle.

## [1.1.0] - 2026-11-04

### Neu
- **Formulare ausfüllen**: vorhandene PDF-Formularfelder sind hervorgehoben und lassen sich direkt
  anklicken – Textfelder (auch mehrzeilig), Kontrollkästchen, Optionsfelder und Auswahllisten.
  **Tab** springt zum nächsten Feld, Hervorhebung abschaltbar im Menü *Ausfüllen*.
- **Text überall einfügen** (Strg+T): auf die Seite klicken und losschreiben, auch mehrzeilig,
  mit Umlauten, ß und €. Schriftgröße und Farbe (Schwarz, Blau, Rot) wählbar.
- **Symbole setzen**: Haken (Strg+K), Kreuz (Strg+Umschalt+K), Punkt und Kreis (zum Einkreisen)
  per Klick, mit Vorschau am Mauszeiger.
- Klick auf ein Unterschriftsfeld eines Formulars passt die Unterschrift direkt dort ein.

### Geändert
- **Unterschrift per Klick platzieren**: Die Unterschrift hängt als Vorschau am Mauszeiger und wird
  mit einem Klick gesetzt – wie bei Acrobat oder Foxit. Danach lässt sie sich (wie Texte und Symbole)
  weiter verschieben, an der blauen Ecke vergrößern und mit Entf löschen. Fest in die PDF übernommen
  wird alles erst mit **Fertig**, **Enter** oder beim Speichern. Strg+Z entfernt das zuletzt gesetzte Element.

### Behoben
- Beim Zoomen verrutschte eine noch nicht eingefügte Unterschrift.
- Die Werkzeugleiste zum Ausfüllen passt sich dem hellen bzw. dunklen Windows-Farbschema an
  (vorher war sie im dunklen Modus kaum lesbar).
- Eine Unterschrift mit entferntem weißem Hintergrund lässt sich überall in ihrer Box anklicken und
  verschieben, nicht nur genau auf der Schrift.

## [1.0.0] - 2026-11-04

### Neu
- PDFs anzeigen: fortlaufendes Scrollen, Seitenleiste mit Vorschaubildern, Zoom (Strg + Mausrad,
  ganze Seite, Seitenbreite), passwortgeschützte PDFs, zuletzt geöffnete Dateien, Öffnen per Drag & Drop.
- Neue PDF aus mehreren PDFs und Bildern zusammenstellen (Reihenfolge frei sortierbar,
  Bilder optional auf A4 eingepasst, Handyfotos automatisch richtig gedreht).
- Dateien in ein offenes Dokument einfügen.
- Seiten löschen, drehen und per Drag & Drop umsortieren, mit Rückgängig (Strg+Z).
- Seitenbereiche als neue PDF speichern und Dokumente in Einzelseiten aufteilen.
- Unterschrift als Bild (PNG/JPG) einfügen: verschiebbar, größenveränderbar,
  weißer Hintergrund wird auf Wunsch entfernt.
- Windows-EXE und ZIP werden automatisch über GitHub Releases bereitgestellt.

[Unveröffentlicht]: https://github.com/mariok90/pdf_reader/compare/v1.9.0...HEAD
[1.9.0]: https://github.com/mariok90/pdf_reader/releases/tag/v1.9.0
[1.8.0]: https://github.com/mariok90/pdf_reader/releases/tag/v1.8.0
[1.7.0]: https://github.com/mariok90/pdf_reader/releases/tag/v1.7.0
[1.6.0]: https://github.com/mariok90/pdf_reader/releases/tag/v1.6.0
[1.5.0]: https://github.com/mariok90/pdf_reader/releases/tag/v1.5.0
[1.4.0]: https://github.com/mariok90/pdf_reader/releases/tag/v1.4.0
[1.3.1]: https://github.com/mariok90/pdf_reader/releases/tag/v1.3.1
[1.3.0]: https://github.com/mariok90/pdf_reader/releases/tag/v1.3.0
[1.2.0]: https://github.com/mariok90/pdf_reader/releases/tag/v1.2.0
[1.1.0]: https://github.com/mariok90/pdf_reader/releases/tag/v1.1.0
[1.0.0]: https://github.com/mariok90/pdf_reader/releases/tag/v1.0.0
