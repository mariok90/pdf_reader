@echo off
REM Startet den PDF-Reader. Beim ersten Start wird eine Python-Umgebung eingerichtet (dauert 1-2 Minuten).
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Richte Python-Umgebung ein ...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    if errorlevel 1 (
        echo Python wurde nicht gefunden. Bitte Python 3.10+ von https://www.python.org installieren
        echo und beim Installieren "Add python.exe to PATH" anhaken.
        pause
        exit /b 1
    )
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 ( pause & exit /b 1 )
)
start "" ".venv\Scripts\pythonw.exe" main.py %*
