; Synergy Auto Warehouse Inv System — Windows installer (Inno Setup 6+)
; Build encrypted dist\SynergyWarehouse.exe first, then compile this script with ISCC.
; Created by Qais Alqaissi

#define MyAppName "Synergy Auto Warehouse Inv System"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "Qais Alqaissi"
#define MyAppExeName "SynergyWarehouse.exe"
#define MyAppId "{{8F3C2A91-6B47-4E1D-9C55-A1B2C3D4E5F6}"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\SynergyWarehouse
DefaultGroupName=Synergy Warehouse
DisableProgramGroupPage=yes
OutputDir=..\dist\installer
OutputBaseFilename=SynergyWarehouse-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}
SetupIconFile=
CloseApplications=yes
RestartApplications=no
InfoBeforeFile=
LicenseFile=

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
; Encrypted / obfuscated standalone binary
Source: "..\dist\SynergyWarehouse.exe"; DestDir: "{app}"; Flags: ignoreversion
; Optional seed workbook for first-run import (if present at build time)
Source: "..\For qais.xlsx"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Synergy Warehouse"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
function InitializeUninstall(): Boolean;
begin
  Result := MsgBox('Uninstall Synergy Auto Warehouse Inv System?'#13#10#13#10 +
    'Your encrypted warehouse database in %LOCALAPPDATA%\Cthulu will NOT be deleted.',
    mbConfirmation, MB_YESNO) = IDYES;
end;
