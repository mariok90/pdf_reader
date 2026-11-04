@echo off
REM Baut eine eigenstaendige Programmversion in dist\PDFReader\PDFReader.exe (kein Python mehr noetig).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    py -3 -m venv .venv 2>nul || python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)
".venv\Scripts\python.exe" -m pip install pyinstaller
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed --name PDFReader main.py
echo.
echo Fertig: dist\PDFReader\PDFReader.exe
pause
