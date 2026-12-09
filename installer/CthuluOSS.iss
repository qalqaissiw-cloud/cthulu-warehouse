; Cthulu Warehouse — open-source Windows installer (Inno Setup 6+)
; Build: python build.py --brand cthulu
;        then: ISCC installer\CthuluOSS.iss
;
; Upgrade policy: same AppId upgrades in place. Only the app under {app} is replaced.
; Warehouse data lives in %LOCALAPPDATA%\Cthulu and is NEVER installed or deleted by Setup.
; No client seed workbook is bundled in the OSS Setup.

#define MyAppName "Cthulu Warehouse"
#define MyAppVersion "1.5.0"
#define MyAppPublisher "Qais Alqaissi"
#define MyAppExeName "Cthulu.exe"
#define MyAppId "{{B2E91F04-8C33-4A7D-9E18-7D4F6A1B0C22}"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppCopyright=Copyright (C) 2026 Qais Alqaissi — MIT License
DefaultDirName={autopf}\Cthulu
DefaultGroupName=Cthulu
DisableProgramGroupPage=yes
DisableDirPage=auto
DisableWelcomePage=no
DisableFinishedPage=no
UsePreviousAppDir=yes
UsePreviousGroup=yes
UsePreviousTasks=yes
UsePreviousSetupType=yes
OutputDir=..\dist\installer
OutputBaseFilename=Cthulu-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
WizardSizePercent=120
WizardResizable=yes
WizardImageFile=wizard-cthulu.bmp
WizardSmallImageFile=wizard-cthulu-small.bmp
WizardImageStretch=yes
WizardImageBackColor=clWhite
SetupIconFile=..\assets\cthulu.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no
ShowLanguageDialog=no
VersionInfoVersion={#MyAppVersion}.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=CUTHULU Warehouse Setup
VersionInfoProductName={#MyAppName}
VersionInfoCopyright=Copyright (C) 2026 Qais Alqaissi

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
; White Ubuntu product voice — matches marketing site / app polish
SetupWindowTitle=CUTHULU Setup — {#MyAppName}
WelcomeLabel1=Welcome to CUTHULU Warehouse
WelcomeLabel2=This will install CUTHULU on your PC — open-source barcode inventory with a local encrypted vault.%n%nSetup replaces only the app. Your warehouse data in %%LOCALAPPDATA%%\Cthulu is never wiped.%n%nClick Next to continue.
FinishedHeadingLabel=CUTHULU is ready
FinishedLabel=Setup finished installing CUTHULU Warehouse.%n%nYour encrypted vault in %%LOCALAPPDATA%%\Cthulu was left unchanged. Launch the app when you are ready for the aisle.
ClickFinish=Click Finish to exit Setup.
SelectTasksLabel2=Select optional shortcuts, then click Next.
SelectDirLabel3=Setup will install CUTHULU into the following folder.
InstallingLabel=Installing CUTHULU Warehouse…
ButtonInstall=&Install
ButtonFinish=&Finish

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
Filename: "{app}\{#MyAppExeName}"; Description: "Launch CUTHULU Warehouse"; Flags: nowait postinstall skipifsilent

[Code]
function InitializeSetup(): Boolean;
begin
  // Same AppId = in-place upgrade. Vault stays in LocalAppData and is not modified.
  Result := True;
end;

function InitializeUninstall(): Boolean;
begin
  Result := MsgBox('Uninstall CUTHULU Warehouse?'#13#10#13#10 +
    'The app under Program Files will be removed.'#13#10 +
    'Your encrypted warehouse database and invoice attachments in'#13#10 +
    '%LOCALAPPDATA%\Cthulu will NOT be deleted.',
    mbConfirmation, MB_YESNO) = IDYES;
end;
