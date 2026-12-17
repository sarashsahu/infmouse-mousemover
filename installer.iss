#define MyAppName "InfMouse"
#define MyAppVersion "2.2"
#define MyAppPublisher "sarashsahu"
#define MyAppEmail "mailto:sarashsahu.me@gmail.com"
#define MyAppExeName "InfMouse.exe"
#define MyAppId "{B4A1D7E2-9F3C-4E12-8A45-7C2E9D401A01}"

[Setup]
AppId={{B4A1D7E2-9F3C-4E12-8A45-7C2E9D401A01}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppEmail}
AppSupportURL={#MyAppEmail}
AppUpdatesURL={#MyAppEmail}
AppCopyright=Copyright (C) 2026 {#MyAppPublisher}
VersionInfoVersion=2.2.0.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} Installer
VersionInfoCopyright=Copyright (C) 2026 {#MyAppPublisher}
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion=2.2.0.0
DefaultDirName={autopf}\{#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=InfMouseSetup
SetupIconFile=InfMouse.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern dark
WizardBackColor=#0f1117
WizardImageBackColor=#12151f
WizardImageFile=assets\wizard_banner.png
WizardSmallImageFile=assets\logo.png
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "startup"; Description: "Start {#MyAppName} automatically when Windows starts"; GroupDescription: "Startup:"

[Files]
Source: "dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#MyAppName}"; ValueData: """{app}\{#MyAppExeName}"" --minimized"; Flags: uninsdeletevalue; Tasks: startup

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM {#MyAppExeName}"; Flags: runhidden; RunOnceId: "KillInfMouseOnUninstall"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
function GetPreviousUninstallCmd(): String;
var
  UninstallKey: String;
  Cmd: String;
begin
  Result := '';
  UninstallKey := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#MyAppId}_is1';
  if not RegQueryStringValue(HKCU, UninstallKey, 'UninstallString', Cmd) then
    RegQueryStringValue(HKLM, UninstallKey, 'UninstallString', Cmd);
  Result := RemoveQuotes(Trim(Cmd));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
  PrevUninstaller: String;
begin
  Result := '';
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM {#MyAppExeName}', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(250);

  PrevUninstaller := GetPreviousUninstallCmd();
  if (PrevUninstaller <> '') and FileExists(PrevUninstaller) then
  begin
    Exec(PrevUninstaller, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Sleep(300);
  end;
end;
