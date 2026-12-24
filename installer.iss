; Spotify Voice installer (Inno Setup). build.bat compiles this into "Spotify Voice Setup.exe".
#define AppName "Spotify Voice"
#define VerFile FileOpen("version.txt")
#define AppVersion Trim(FileRead(VerFile))
#expr FileClose(VerFile)
#define AppExe "Spotify Voice.exe"

[Setup]
AppId={{5ED4AE70-5395-4F8D-8A66-DEB2C2EAC7BD}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Spotify Voice
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
OutputDir=.
OutputBaseFilename=Spotify Voice Setup
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
InfoBeforeFile=installer_info.txt
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Put a shortcut on my desktop"; GroupDescription: "Shortcuts:"
Name: "startup"; Description: "Start Spotify Voice when Windows starts"; GroupDescription: "Startup:"

[Files]
Source: "dist\Spotify Voice\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#AppName}"; ValueData: """{app}\{#AppExe}"" --minimized"; Tasks: startup; Flags: uninsdeletevalue

[InstallDelete]
; quick-update copies are replaced by whatever this installer brings
Type: filesandordirs; Name: "{userappdata}\Spotify Voice\code"

[Run]
Filename: "{app}\{#AppExe}"; Description: "Open Spotify Voice now"; Flags: nowait postinstall skipifsilent
; after an automatic (silent) update, reopen the app
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: WizardSilent

[Code]
// Closing the app's window only hides it in the tray, so a running copy would keep its
// files locked and the install would give up. Stop every copy before files are checked.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM "{#AppExe}"', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(800);
  Result := '';
end;
