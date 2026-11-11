@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "BRAND=%~1"
if "%BRAND%"=="" set "BRAND=synergy"

echo ============================================
echo  Warehouse — Windows package builder (%BRAND%)
echo ============================================
echo.

where python >nul 2>&1
if errorlevel 1 (
  echo Python 3.11+ was not found on PATH.
  echo Install from https://www.python.org/downloads/
  echo Enable "Add python.exe to PATH", then re-run this file.
  pause
  exit /b 1
)

echo [1/4] Installing build + app dependencies...
python -m pip install --upgrade pip
python -m pip install -r requirements-build.txt
python -m pip install pillow
if errorlevel 1 (
  echo Dependency install failed.
  pause
  exit /b 1
)

echo.
echo [2/4] Building PyArmor-encrypted + PyInstaller standalone EXE...
python build.py --brand %BRAND%
if errorlevel 1 (
  echo Build failed.
  pause
  exit /b 1
)

if /I "%BRAND%"=="cthulu" (
  set "EXE=dist\Cthulu.exe"
  set "ISS=installer\CthuluOSS.iss"
  set "SETUP=dist\installer\Cthulu-Setup-1.5.0.exe"
) else (
  set "EXE=dist\SynergyWarehouse.exe"
  set "ISS=installer\Synergy.iss"
  set "SETUP=dist\installer\SynergyWarehouse-Setup-1.5.0.exe"
)

if not exist "%EXE%" (
  echo %EXE% missing after build.
  pause
  exit /b 1
)

echo.
echo [3/4] Staging release folder...
if exist "dist\windows-release-%BRAND%" rmdir /s /q "dist\windows-release-%BRAND%"
mkdir "dist\windows-release-%BRAND%"
copy /y "%EXE%" "dist\windows-release-%BRAND%\" >nul
if /I "%BRAND%"=="synergy" if exist "For qais.xlsx" copy /y "For qais.xlsx" "dist\windows-release-%BRAND%\" >nul
if /I "%BRAND%"=="cthulu" (
  if exist "README.cthulu.md" copy /y "README.cthulu.md" "dist\windows-release-%BRAND%\README.md" >nul
  if exist "LICENSE" copy /y "LICENSE" "dist\windows-release-%BRAND%\" >nul
  if exist "assets" xcopy /e /i /y "assets" "dist\windows-release-%BRAND%\assets\" >nul
) else (
  copy /y "README.md" "dist\windows-release-%BRAND%\README.md" >nul
  copy /y "WINDOWS.md" "dist\windows-release-%BRAND%\WINDOWS.md" >nul 2>nul
)
copy /y "installer\Install-Portable.ps1" "dist\windows-release-%BRAND%\Install-Portable.ps1" >nul

echo.
echo [4/4] Building installer...
set "ISCC="
where iscc >nul 2>&1 && set "ISCC=iscc"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"

if defined ISCC (
  echo Using Inno Setup: %ISCC%
  "%ISCC%" "%ISS%"
  if errorlevel 1 (
    echo Inno Setup compile failed — portable package is still ready.
  ) else (
    echo Installer written to dist\installer\
  )
) else (
  echo Inno Setup not found — skipping Setup.exe.
)

echo.
echo Creating ZIP package...
if /I "%BRAND%"=="cthulu" (
  powershell -NoProfile -Command "Compress-Archive -Path 'dist\windows-release-cthulu\*' -DestinationPath 'dist\Cthulu-Windows.zip' -Force"
) else (
  powershell -NoProfile -Command "Compress-Archive -Path 'dist\windows-release-synergy\*' -DestinationPath 'dist\SynergyWarehouse-Windows.zip' -Force"
)

echo.
echo ============================================
echo  Done (%BRAND%)
echo ============================================
echo  EXE:       %EXE%
echo  Installer: %SETUP%
echo.
pause
endlocal
