# Cthulu portable installer (no Inno Setup required)
# Copies dist\SynergyWarehouse.exe into the user profile and creates Start Menu + Desktop shortcuts.
# Run from the project root or from a folder that contains SynergyWarehouse.exe:
#   powershell -ExecutionPolicy Bypass -File installer\Install-Portable.ps1

param(
    [string]$SourceExe = "",
    [switch]$NoDesktop
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
if (-not $SourceExe) {
    $candidates = @(
        (Join-Path $Root "dist\SynergyWarehouse.exe"),
        (Join-Path $Root "SynergyWarehouse.exe"),
        (Join-Path (Get-Location) "SynergyWarehouse.exe"),
        (Join-Path (Get-Location) "dist\SynergyWarehouse.exe")
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { $SourceExe = $c; break }
    }
}

if (-not $SourceExe -or -not (Test-Path $SourceExe)) {
    Write-Host "SynergyWarehouse.exe not found. Build first with 'Build Windows Package.bat'." -ForegroundColor Red
    exit 1
}

$InstallDir = Join-Path $env:LOCALAPPDATA "Cthulu"
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Copy-Item -Force $SourceExe (Join-Path $InstallDir "SynergyWarehouse.exe")

$SeedSrc = Join-Path $Root "For qais.xlsx"
if (Test-Path $SeedSrc) {
    Copy-Item -Force $SeedSrc (Join-Path $InstallDir "For qais.xlsx")
}

$Wsh = New-Object -ComObject WScript.Shell
$StartMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\SynergyWarehouse"
New-Item -ItemType Directory -Force -Path $StartMenu | Out-Null
$lnk = $Wsh.CreateShortcut((Join-Path $StartMenu "SynergyWarehouse.lnk"))
$lnk.TargetPath = Join-Path $InstallDir "SynergyWarehouse.exe"
$lnk.WorkingDirectory = $InstallDir
$lnk.Description = "Synergy Auto Warehouse Inv System"
$lnk.Save()

if (-not $NoDesktop) {
    $desk = [Environment]::GetFolderPath("Desktop")
    $dlnk = $Wsh.CreateShortcut((Join-Path $desk "SynergyWarehouse.lnk"))
    $dlnk.TargetPath = Join-Path $InstallDir "SynergyWarehouse.exe"
    $dlnk.WorkingDirectory = $InstallDir
    $dlnk.Save()
}

Write-Host ""
Write-Host "Installed Synergy Warehouse to:" -ForegroundColor Green
Write-Host "  $InstallDir"
Write-Host "Encrypted database will live at:"
Write-Host "  $env:LOCALAPPDATA\Cthulu\warehouse.db.enc"
Write-Host ""
Write-Host "Launching..."
Start-Process (Join-Path $InstallDir "SynergyWarehouse.exe")
