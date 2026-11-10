@echo off
setlocal
cd /d "%~dp0"

REM Prefer a prebuilt encrypted binary if present
if exist "dist\SynergyWarehouse.exe" (
  start "" "dist\SynergyWarehouse.exe"
  exit /b 0
)
if exist "SynergyWarehouse.exe" (
  start "" "SynergyWarehouse.exe"
  exit /b 0
)
if exist "dist\Cuthulu.exe" (
  start "" "dist\Cuthulu.exe"
  exit /b 0
)
if exist "dist\ScannerInventory.exe" (
  start "" "dist\ScannerInventory.exe"
  exit /b 0
)

where python >nul 2>&1
if errorlevel 1 (
  echo Python was not found. Install Python 3.11+ from https://www.python.org/downloads/
  echo Make sure "Add python.exe to PATH" is checked, then run this again.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating virtual environment...
  python -m venv .venv
  if errorlevel 1 (
    echo Failed to create .venv
    pause
    exit /b 1
  )
)

call ".venv\Scripts\activate.bat"
python -c "import openpyxl, cryptography, arabic_reshaper, bidi" 2>nul
if errorlevel 1 (
  echo Installing dependencies...
  python -m pip install --upgrade pip
  python -m pip install -r requirements.txt
)

echo Starting Synergy Warehouse...
python -B app.py
if errorlevel 1 pause
endlocal
