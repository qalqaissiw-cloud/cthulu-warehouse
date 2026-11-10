# Cthulu portable installer (no Inno Setup required)
# Copies dist\Cthulu.exe into the user profile and creates Start Menu + Desktop shortcuts.
# Run from the project root or from a folder that contains Cthulu.exe:
#   powershell -ExecutionPolicy Bypass -File installer\Install-Portable.ps1

param(
    [string]$SourceExe = "",
    [switch]$NoDesktop
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
if (-not $SourceExe) {
    $candidates = @(
        (Join-Path $Root "dist\Cthulu.exe"),
        (Join-Path $Root "Cthulu.exe"),
        (Join-Path (Get-Location) "Cthulu.exe"),
        (Join-Path (Get-Location) "dist\Cthulu.exe")
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { $SourceExe = $c; break }
    }
}

if (-not $SourceExe -or -not (Test-Path $SourceExe)) {
    Write-Host "Cthulu.exe not found. Build first with 'Build Windows Package.bat'." -ForegroundColor Red
    exit 1
}

$InstallDir = Join-Path $env:LOCALAPPDATA "Cthulu"
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Copy-Item -Force $SourceExe (Join-Path $InstallDir "Cthulu.exe")

$SeedSrc = Join-Path $Root "For qais.xlsx"
if (Test-Path $SeedSrc) {
    Copy-Item -Force $SeedSrc (Join-Path $InstallDir "For qais.xlsx")
}

$Wsh = New-Object -ComObject WScript.Shell
$StartMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Cthulu"
New-Item -ItemType Directory -Force -Path $StartMenu | Out-Null
$lnk = $Wsh.CreateShortcut((Join-Path $StartMenu "Cthulu.lnk"))
$lnk.TargetPath = Join-Path $InstallDir "Cthulu.exe"
$lnk.WorkingDirectory = $InstallDir
$lnk.Description = "Cthulu warehouse inventory"
$lnk.Save()

if (-not $NoDesktop) {
    $desk = [Environment]::GetFolderPath("Desktop")
    $dlnk = $Wsh.CreateShortcut((Join-Path $desk "Cthulu.lnk"))
    $dlnk.TargetPath = Join-Path $InstallDir "Cthulu.exe"
    $dlnk.WorkingDirectory = $InstallDir
    $dlnk.Save()
}

Write-Host ""
Write-Host "Installed Cthulu to:" -ForegroundColor Green
Write-Host "  $InstallDir"
Write-Host "Encrypted database will live at:"
Write-Host "  $env:LOCALAPPDATA\Cthulu\warehouse.db.enc"
Write-Host ""
Write-Host "Launching..."
Start-Process (Join-Path $InstallDir "Cthulu.exe")
