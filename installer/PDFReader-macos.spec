# PyInstaller-Spezifikation für die Mac-App (PDF-Reader.app).
# Bauen (auf einem Mac, im Projektordner):  APP_VERSION=1.3.0 pyinstaller --noconfirm installer/PDFReader-macos.spec
# Ergebnis: dist/PDF-Reader.app
# Die Info.plist meldet die App bei macOS als PDF-Programm an, damit sie im Finder unter
# „Öffnen mit“ erscheint und als Standard gewählt werden kann.
import os

version = os.environ.get("APP_VERSION", "0.0.0")
root = os.path.abspath(os.path.join(SPECPATH, ".."))

a = Analysis([os.path.join(root, "main.py")], pathex=[root])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="PDFReader", console=False,
          argv_emulation=False)
coll = COLLECT(exe, a.binaries, a.datas, name="PDFReader")
app = BUNDLE(
    coll,
    name="PDF-Reader.app",
    bundle_identifier="de.privatepdf.pdfreader",
    version=version,
    info_plist={
        "CFBundleDisplayName": "PDF-Reader",
        "CFBundleShortVersionString": version,
        "CFBundleVersion": version,
        "NSHighResolutionCapable": True,
        "LSApplicationCategoryType": "public.app-category.productivity",
        "CFBundleDocumentTypes": [{
            "CFBundleTypeName": "PDF-Dokument",
            "CFBundleTypeRole": "Editor",
            "LSHandlerRank": "Alternate",
            "LSItemContentTypes": ["com.adobe.pdf"],
        }],
    },
)
