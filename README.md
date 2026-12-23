# PDF-Reader (privat)

Schlanker PDF-Reader und -Editor für Windows und macOS – als Ersatz für Adobe Acrobat für die Alltagsaufgaben.

## Funktionen

- **Anzeigen**: PDFs öffnen (auch passwortgeschützte), fortlaufend scrollen, Seitenleiste mit Vorschaubildern,
  Zoom (Strg + Mausrad, Strg+1 ganze Seite, Strg+2 Seitenbreite), zuletzt geöffnete Dateien, Datei per Drag & Drop öffnen.
- **Suchen** (Strg+F): Text im ganzen Dokument finden, Groß-/Kleinschreibung egal (auch bei Umlauten).
  Alle Treffer sind gelb markiert, der aktuelle orange; **Enter**/**F3** springt zum nächsten,
  **Umschalt+Enter**/**Umschalt+F3** zum vorherigen, **Esc** schließt die Suche.
- **Text markieren und kopieren**: mit der Maus markieren, Doppelklick für ein Wort, **Strg+C** kopiert,
  **Strg+A** markiert alles. Gescannte Seiten ohne Textebene lassen sich (noch) nicht markieren.
- **Drucken** (Strg+P) mit Druckvorschau: alles, aktuelle Seite, Bereich oder markierte Seiten; Seiten werden
  aufs Papier eingepasst, Querformat automatisch gedreht.
- **Neue PDF zusammenstellen** (Strg+M): beliebig viele PDFs und Bilder (PNG, JPG, BMP, TIFF, WebP …) in einer
  frei sortierbaren Liste zu einer neuen PDF zusammenführen. Bilder werden auf Wunsch auf A4 eingepasst,
  Handyfotos automatisch richtig gedreht.
- **Dateien einfügen** (Strg+I): PDFs/Bilder hinter der aktuellen Seite in das offene Dokument einfügen.
- **Seiten bearbeiten**: Seiten in der Seitenleiste markieren (Strg/Umschalt-Klick) und löschen (Entf), drehen,
  per Drag & Drop umsortieren. Alles mit **Rückgängig** (Strg+Z).
- **Oberfläche mit Reitern** (Datei, Start, Seiten, Ausfüllen & Unterschreiben, Kommentieren, Ansicht) und
  **hellem oder dunklem Design**; standardmäßig wie im System eingestellt, umschaltbar über das Symbol oben rechts
  oder *Ansicht → Design*.
- **Aufteilen**: markierte Seiten oder einen Bereich wie `1-3, 5` als neue PDF speichern (Strg+E) oder das ganze
  Dokument in Einzelseiten aufteilen.
- **Formulare ausfüllen**: vorhandene Formularfelder sind blau hinterlegt – einfach hineinklicken.
  Textfelder, Kontrollkästchen, Optionsfelder und Auswahllisten; **Tab** springt zum nächsten Feld.
- **Text und Symbole** (Reiter *Ausfüllen & Unterschreiben*): Text überall auf der Seite (Strg+T), Haken (Strg+K),
  Kreuz (Strg+Umschalt+K), Punkt und Kreis. Werkzeug wählen, auf die Seite klicken – fertig.
- **Unterschriften** (Strg+U): beliebig viele Unterschriften einmal anlegen – aus einem Bild (PNG/JPG, weißer
  Hintergrund wird auf Wunsch entfernt) oder mit der Maus gezeichnet. Sie bleiben gespeichert
  (`%LOCALAPPDATA%\PrivatePDF\PDFReader\Unterschriften`) und lassen sich über den Pfeil neben
  *Unterschrift*, die Auswahlliste in der Leiste oder *Ausfüllen & Unterschreiben → Verwalten …* wählen,
  umbenennen, sortieren und löschen. Die gewählte hängt als Vorschau am Mauszeiger, **jeder Klick setzt eine
  weitere** – auch verschiedene Unterschriften im selben Dokument. **Esc** beendet das Werkzeug.
- **Kommentieren** (Reiter *Kommentieren*): Text **hervorheben** (Strg+H), **unterstreichen** oder
  **durchstreichen** – Werkzeug wählen und Text mit der Maus überstreichen, oder erst markieren und dann klicken.
  **Notizen** anheften (Strg+Umschalt+N) und **freihändig zeichnen** (Strg+Umschalt+P, drei Stiftstärken).
  Farbe frei wählbar. Ein Kommentar lässt sich anklicken und mit **Entf** löschen, per Doppelklick mit einer Notiz
  versehen, per Rechtsklick umfärben. Die **Kommentarliste** zeigt alle Kommentare, ein Klick springt hin.
  Kommentare sind echte PDF-Kommentare: Acrobat, Vorschau am Mac usw. zeigen sie ebenfalls an.
- Alles, was du setzt (Text, Symbole, Unterschrift), bleibt verschiebbar, über die blaue Ecke größenveränderbar
  und mit **Entf** löschbar, bis du **Fertig** klickst, **Enter** drückst oder speicherst. Danach mit Strg+S
  bzw. Strg+Umschalt+S speichern.

- **Updates**: die App sucht beim Start nach neuen Versionen (abschaltbar unter *Hilfe*). Unter Windows
  (mit dem Installer installiert) aktualisiert ein Klick auf *Jetzt aktualisieren* alles automatisch,
  auf dem Mac wird die neue DMG-Datei geladen. Voraussetzung: das Repository ist öffentlich.

Hinweis: Die Unterschrift ist ein eingefügtes Bild, keine kryptografische digitale Signatur.

## Starten

**Am einfachsten:** unter [Releases](https://github.com/mariok90/pdf_reader/releases) die neueste
`PDFReader-Setup-vX.Y.Z.exe` herunterladen und ausführen (keine Admin-Rechte nötig).

### Als Standard-Programm für PDFs festlegen

1. Mit dem Installer installieren. Am Ende das Häkchen „Jetzt als Standard-Programm für PDFs festlegen“
   lassen – es öffnen sich die Windows-Einstellungen.
2. Dort bei **.pdf** das bisherige Programm anklicken und **PDF-Reader** wählen
   (unter Windows 11 alternativ oben *Standard festlegen*).

Später geht das auch über *Hilfe → Als Standard-PDF-Programm festlegen …* im Programm oder per Rechtsklick auf
eine PDF → *Öffnen mit* → *Andere App auswählen* → *PDF-Reader* → *Immer*.
Windows erlaubt Programmen nicht, sich selbst ungefragt als Standard einzutragen, deshalb ist dieser eine Klick nötig.

### Auf dem Mac

1. Unter [Releases](https://github.com/mariok90/pdf_reader/releases) die passende DMG laden:
   `…-mac-apple-silicon.dmg` für Macs mit Apple-Chip (M1 und neuer), `…-mac-intel.dmg` für Intel-Macs
   (steht unter  → *Über diesen Mac*).
2. DMG öffnen und **PDF-Reader** auf **Programme** ziehen.
3. Beim ersten Start meldet macOS, dass die App nicht geöffnet werden kann, weil sie nicht von Apple beglaubigt
   ist: *Fertig* klicken, *Systemeinstellungen → Datenschutz & Sicherheit* öffnen, nach unten scrollen und bei
   „PDF-Reader“ *Dennoch öffnen* klicken. Das ist nur einmal nötig.
4. Als Standard für PDFs: im Finder eine PDF mit Control-Klick → *Informationen* → *Öffnen mit*: **PDF-Reader** →
   *Alle ändern …*.

Unterschriften liegen auf dem Mac unter `~/Library/Application Support/PrivatePDF/PDFReader/Unterschriften`.
Selbst bauen: `APP_VERSION=1.4.0 pyinstaller --noconfirm installer/PDFReader-macos.spec` ergibt `dist/PDF-Reader.app`.

**Oder aus dem Quellcode:**


1. Einmalig **Python 3.10 oder neuer** installieren: <https://www.python.org/downloads/>
   (beim Installieren „Add python.exe to PATH“ anhaken).
2. Doppelklick auf **`start.bat`**. Beim ersten Start werden die Bibliotheken installiert (1–2 Minuten),
   danach startet das Programm sofort.

Optional: **`build_exe.bat`** erzeugt `dist\PDFReader\PDFReader.exe`, die ohne Python läuft. Diese EXE kann man
in Windows unter *Öffnen mit → Andere App auswählen* als Standardprogramm für PDFs festlegen.

## Technik

Python · PySide6 (Qt) für die Oberfläche · PyMuPDF für alles rund um PDF · Pillow für Bilder.

```
pdfreader/core.py     PDF-Funktionen ohne Oberfläche (getestet)
pdfreader/viewer.py   Seitenanzeige, Formularfelder, platzierbare Texte/Symbole/Unterschrift
pdfreader/app.py      Hauptfenster, Menüs, Aktionen
pdfreader/ribbon.py   Reiterleiste
pdfreader/theme.py    Helles/dunkles Design (Palette + Stylesheet)
pdfreader/icons.py    Symbole (Lucide, ISC-Lizenz)
pdfreader/dialogs.py  Dialoge (Zusammenstellen, Seitenbereich)
tests/                pytest-Tests
```

Tests: `python -m pytest -q`

Lizenzhinweis: PyMuPDF steht unter AGPL – für private Nutzung unproblematisch.

## Neue Version veröffentlichen

Versionen folgen [Semantic Versioning](https://semver.org/lang/de/) (Details in [CHANGELOG.md](CHANGELOG.md)).

1. Änderungen laufend unter `## [Unveröffentlicht]` in `CHANGELOG.md` eintragen.
2. Zum Release den Abschnitt in `## [1.0.1] - JJJJ-MM-TT` umbenennen und die Version in
   `pdfreader/__init__.py` auf denselben Wert setzen, committen.
3. Dann auf GitHub unter
*Actions → Windows-EXE bauen → Run workflow* die Version eintragen (z. B. `v1.0.1`) und starten.
Alternativ ein Tag `v1.0.1` pushen. GitHub Actions baut dann die EXE und legt das Release an.
