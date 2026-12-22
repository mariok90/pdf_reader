; Inno-Setup-Skript für den PDF-Reader.
; Installiert ohne Administratorrechte nach %LOCALAPPDATA%\Programs\PDF-Reader und meldet
; das Programm bei Windows als PDF-Programm an, damit es unter
; Einstellungen > Apps > Standard-Apps als Standard gewählt werden kann.
; Bauen: ISCC.exe /DAppVersion=1.2.0 installer\PDFReader.iss  (nach PyInstaller, dist\PDFReader muss existieren)

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "PDF-Reader"
#define AppExe "PDFReader.exe"
#define ProgId "PDFReader.Document"
#define RegName "PDF-Reader"

[Setup]
AppId={{9AAA5927-7530-457E-BD4B-B623580E05BC}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Mario
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ChangesAssociations=yes
OutputDir=..\release
OutputBaseFilename=PDFReader-Setup-v{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
CloseApplications=yes

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "Verknüpfung auf dem Desktop erstellen"; Flags: unchecked

[Files]
Source: "..\dist\PDFReader\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Reste einer älteren Version entfernen, damit keine alten Bibliotheken liegen bleiben
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
; Dateityp (ProgID), mit dem PDFs geöffnet werden
Root: HKA; Subkey: "Software\Classes\{#ProgId}"; ValueType: string; ValueName: ""; ValueData: "PDF-Dokument"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\{#ProgId}\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"",0"
Root: HKA; Subkey: "Software\Classes\{#ProgId}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""
; In "Öffnen mit" für .pdf anbieten
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "{#ProgId}"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#AppName}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\SupportedTypes"; ValueType: string; ValueName: ".pdf"; ValueData: ""
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""
; In den Windows-Einstellungen unter "Standard-Apps" auftauchen
Root: HKA; Subkey: "Software\PDFReader"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\PDFReader\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#AppName}"
Root: HKA; Subkey: "Software\PDFReader\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "PDFs ansehen, zusammenführen, ausfüllen und unterschreiben"
Root: HKA; Subkey: "Software\PDFReader\Capabilities\FileAssociations"; ValueType: string; ValueName: ".pdf"; ValueData: "{#ProgId}"
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "{#RegName}"; ValueData: "Software\PDFReader\Capabilities"; Flags: uninsdeletevalue

[Run]
Filename: "ms-settings:defaultapps?registeredAppUser={#RegName}"; Description: "Jetzt als Standard-Programm für PDFs festlegen (öffnet die Windows-Einstellungen)"; Flags: postinstall shellexec skipifsilent nowait; Check: not IsAdminInstallMode
Filename: "ms-settings:defaultapps?registeredAppMachine={#RegName}"; Description: "Jetzt als Standard-Programm für PDFs festlegen (öffnet die Windows-Einstellungen)"; Flags: postinstall shellexec skipifsilent nowait; Check: IsAdminInstallMode
Filename: "{app}\{#AppExe}"; Description: "PDF-Reader starten"; Flags: postinstall nowait skipifsilent unchecked
; Update aus der App heraus (still, mit /STARTAPP): danach die App wieder starten
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: StartAppRequested

[Code]
function StartAppRequested: Boolean;
var
  i: Integer;
begin
  Result := False;
  for i := 1 to ParamCount do
    if CompareText(ParamStr(i), '/STARTAPP') = 0 then
      Result := True;
end;
