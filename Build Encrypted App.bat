@echo off
setlocal
cd /d "%~dp0"
where python >nul 2>&1
if errorlevel 1 (
  echo Python was not found. Install Python 3.11+ and try again.
  pause
  exit /b 1
)
echo Installing build tools...
python -m pip install -r requirements-build.txt
echo Building encrypted standalone app...
python build.py
echo.
echo Done. Run: dist\SynergyWarehouse.exe
echo Or double-click "Start Scanner Inventory.bat"
pause
endlocal
