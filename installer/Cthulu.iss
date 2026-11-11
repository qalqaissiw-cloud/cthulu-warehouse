; Synergy Auto Warehouse Inv System — Windows installer (Inno Setup 6+)
; Build encrypted dist\SynergyWarehouse.exe first, then compile this script with ISCC.
;
; Upgrade policy: same AppId upgrades in place. Only the app under {app} is replaced.
; Warehouse data lives in %LOCALAPPDATA%\Cthulu and is NEVER installed or deleted by Setup.

#define MyAppName "Synergy Auto Warehouse Inv System"
#define MyAppVersion "1.4.1"
#define MyAppPublisher "Synergy Warehouse"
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
DisableDirPage=auto
UsePreviousAppDir=yes
UsePreviousGroup=yes
UsePreviousTasks=yes
UsePreviousSetupType=yes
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
; Do not touch user vault (%LOCALAPPDATA%\Cthulu) — not part of {app}
InfoBeforeFile=
LicenseFile=

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
FinishedLabel=Setup finished installing Synergy Warehouse.{n}{n}Your encrypted warehouse data in %LOCALAPPDATA%\Cthulu was left unchanged.

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
; App binary — replace on upgrade; never place data files here for the vault
Source: "..\dist\SynergyWarehouse.exe"; DestDir: "{app}"; Flags: ignoreversion replacesameversion
; First-run seed only if the install folder does not already have one (never overwrite)
Source: "..\For qais.xlsx"; DestDir: "{app}"; Flags: onlyifdoesntexist skipifsourcedoesntexist
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Synergy Warehouse"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
function InitializeSetup(): Boolean;
begin
  { Same AppId = in-place upgrade. Vault is outside {app} and is not modified. }
  Result := True;
end;

function InitializeUninstall(): Boolean;
begin
  Result := MsgBox('Uninstall Synergy Auto Warehouse Inv System?'#13#10#13#10 +
    'The app under Program Files will be removed.'#13#10 +
    'Your encrypted warehouse database and invoice attachments in'#13#10 +
    '%LOCALAPPDATA%\Cthulu will NOT be deleted.',
    mbConfirmation, MB_YESNO) = IDYES;
end;
