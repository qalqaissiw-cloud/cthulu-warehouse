# Portable installer for Synergy or Cthulu (no Inno Setup required)
#   powershell -ExecutionPolicy Bypass -File installer\Install-Portable.ps1 -Brand synergy
#   powershell -ExecutionPolicy Bypass -File installer\Install-Portable.ps1 -Brand cthulu

param(
    [ValidateSet("synergy", "cthulu")]
    [string]$Brand = "synergy",
    [string]$SourceExe = "",
    [switch]$NoDesktop
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$ExeName = if ($Brand -eq "cthulu") { "Cthulu.exe" } else { "SynergyWarehouse.exe" }
$InstallName = if ($Brand -eq "cthulu") { "Cthulu" } else { "SynergyWarehouse" }
$DisplayName = if ($Brand -eq "cthulu") { "Cthulu Warehouse" } else { "Synergy Warehouse" }

if (-not $SourceExe) {
    $candidates = @(
        (Join-Path $Root "dist\$ExeName"),
        (Join-Path $Root $ExeName),
        (Join-Path (Get-Location) $ExeName),
        (Join-Path (Get-Location) "dist\$ExeName")
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { $SourceExe = $c; break }
    }
}

if (-not $SourceExe -or -not (Test-Path $SourceExe)) {
    Write-Host "$ExeName not found. Build first: python build.py --brand $Brand" -ForegroundColor Red
    exit 1
}

$InstallDir = Join-Path $env:LOCALAPPDATA $InstallName
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null

# Update app binary only — never wipe warehouse.db.enc / attachments / salt
Copy-Item -Force $SourceExe (Join-Path $InstallDir $ExeName)

if ($Brand -eq "synergy") {
    $SeedSrc = Join-Path $Root "For qais.xlsx"
    $SeedDst = Join-Path $InstallDir "For qais.xlsx"
    if ((Test-Path $SeedSrc) -and -not (Test-Path $SeedDst)) {
        Copy-Item $SeedSrc $SeedDst
    }
}

if ($Brand -eq "cthulu" -and (Test-Path (Join-Path $Root "assets"))) {
    $AssetsDst = Join-Path $InstallDir "assets"
    New-Item -ItemType Directory -Force -Path $AssetsDst | Out-Null
    Copy-Item -Force (Join-Path $Root "assets\*") $AssetsDst -ErrorAction SilentlyContinue
}

$Wsh = New-Object -ComObject WScript.Shell
$StartMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\$InstallName"
New-Item -ItemType Directory -Force -Path $StartMenu | Out-Null
$lnk = $Wsh.CreateShortcut((Join-Path $StartMenu "$DisplayName.lnk"))
$lnk.TargetPath = Join-Path $InstallDir $ExeName
$lnk.WorkingDirectory = $InstallDir
$lnk.Description = $DisplayName
$lnk.Save()

if (-not $NoDesktop) {
    $desk = [Environment]::GetFolderPath("Desktop")
    $dlnk = $Wsh.CreateShortcut((Join-Path $desk "$DisplayName.lnk"))
    $dlnk.TargetPath = Join-Path $InstallDir $ExeName
    $dlnk.WorkingDirectory = $InstallDir
    $dlnk.Save()
}

Write-Host ""
Write-Host "Installed / updated $DisplayName to:" -ForegroundColor Green
Write-Host "  $InstallDir"
Write-Host "App binary was updated; existing vault data was left in place:"
Write-Host "  $env:LOCALAPPDATA\$InstallName\warehouse.db.enc"
Write-Host ""
Write-Host "Launching..."
Start-Process (Join-Path $InstallDir $ExeName)
