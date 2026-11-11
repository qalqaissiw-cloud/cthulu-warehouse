; Cthulu Warehouse — open-source Windows installer (Inno Setup 6+)
; Build: python build.py --brand cthulu
;
; Upgrade policy: same AppId upgrades in place. Only the app under {app} is replaced.
; Warehouse data lives in %LOCALAPPDATA%\Cthulu and is NEVER installed or deleted by Setup.
; No client seed workbook is bundled in the OSS Setup.

#define MyAppName "Cthulu Warehouse"
#define MyAppVersion "1.5.0"
#define MyAppPublisher "Cthulu Open Source"
#define MyAppExeName "Cthulu.exe"
#define MyAppId "{{B2E91F04-8C33-4A7D-9E18-7D4F6A1B0C22}"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\Cthulu
DefaultGroupName=Cthulu
DisableProgramGroupPage=yes
DisableDirPage=auto
UsePreviousAppDir=yes
UsePreviousGroup=yes
UsePreviousTasks=yes
UsePreviousSetupType=yes
OutputDir=..\dist\installer
OutputBaseFilename=Cthulu-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}
SetupIconFile=..\assets\cthulu.ico
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
FinishedLabel=Setup finished installing Cthulu Warehouse.{n}{n}Your encrypted warehouse data in %LOCALAPPDATA%\Cthulu was left unchanged.

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "..\dist\Cthulu.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.cthulu.md"; DestDir: "{app}"; DestName: "README.md"; Flags: ignoreversion skipifsourcedoesntexist
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
Source: "..\assets\cthulu-mark.png"; DestDir: "{app}\assets"; Flags: ignoreversion skipifsourcedoesntexist
Source: "..\assets\cthulu.ico"; DestDir: "{app}\assets"; Flags: ignoreversion skipifsourcedoesntexist

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Cthulu Warehouse"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
function InitializeSetup(): Boolean;
begin
  // Same AppId = in-place upgrade. Vault stays in LocalAppData and is not modified.
  Result := True;
end;

function InitializeUninstall(): Boolean;
begin
  Result := MsgBox('Uninstall Cthulu Warehouse?'#13#10#13#10 +
    'The app under Program Files will be removed.'#13#10 +
    'Your encrypted warehouse database and invoice attachments in'#13#10 +
    '%LOCALAPPDATA%\Cthulu will NOT be deleted.',
    mbConfirmation, MB_YESNO) = IDYES;
end;
