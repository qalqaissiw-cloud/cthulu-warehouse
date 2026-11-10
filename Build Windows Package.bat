@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ============================================
echo  Cthulu — Windows encrypted package builder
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
if errorlevel 1 (
  echo Dependency install failed.
  pause
  exit /b 1
)

echo.
echo [2/4] Building PyArmor-encrypted + PyInstaller standalone EXE...
python build.py
if errorlevel 1 (
  echo Build failed.
  pause
  exit /b 1
)

if not exist "dist\Cthulu.exe" (
  echo dist\Cthulu.exe missing after build.
  pause
  exit /b 1
)

echo.
echo [3/4] Staging release folder...
if exist "dist\windows-release" rmdir /s /q "dist\windows-release"
mkdir "dist\windows-release"
copy /y "dist\Cthulu.exe" "dist\windows-release\Cthulu.exe" >nul
if exist "For qais.xlsx" copy /y "For qais.xlsx" "dist\windows-release\For qais.xlsx" >nul
copy /y "README.md" "dist\windows-release\README.md" >nul
copy /y "installer\Install-Portable.ps1" "dist\windows-release\Install-Portable.ps1" >nul
copy /y "WINDOWS.md" "dist\windows-release\WINDOWS.md" >nul 2>nul

echo.
echo [4/4] Building installer...
set "ISCC="
where iscc >nul 2>&1 && set "ISCC=iscc"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"

if defined ISCC (
  echo Using Inno Setup: %ISCC%
  "%ISCC%" "installer\Cthulu.iss"
  if errorlevel 1 (
    echo Inno Setup compile failed — portable package is still ready.
  ) else (
    echo Installer written to dist\installer\
    if exist "dist\installer\Cthulu-Setup-*.exe" (
      for %%F in ("dist\installer\Cthulu-Setup-*.exe") do copy /y "%%~F" "dist\windows-release\" >nul
    )
  )
) else (
  echo Inno Setup not found — skipping Setup.exe.
  echo Install Inno Setup 6 from https://jrsoftware.org/isinfo.php for a full installer.
  echo Portable Install-Portable.ps1 is included instead.
)

echo.
echo Creating ZIP package...
powershell -NoProfile -Command ^
  "Compress-Archive -Path 'dist\windows-release\*' -DestinationPath 'dist\Cthulu-Windows-Encrypted.zip' -Force"
if errorlevel 1 (
  echo ZIP step failed — folder is still at dist\windows-release\
) else (
  echo ZIP: dist\Cthulu-Windows-Encrypted.zip
)

echo.
echo ============================================
echo  Done
echo ============================================
echo  EXE:       dist\Cthulu.exe
echo  Folder:    dist\windows-release\
echo  ZIP:       dist\Cthulu-Windows-Encrypted.zip
echo  Installer: dist\installer\Cthulu-Setup-1.0.0.exe  ^(if Inno Setup installed^)
echo.
echo  On the test PC: run the Setup.exe OR
echo  powershell -ExecutionPolicy Bypass -File Install-Portable.ps1
echo.
pause
endlocal
