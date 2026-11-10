#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(readlink -f "$0" 2>/dev/null || realpath "$0" 2>/dev/null || echo "$0")")"

# Prefer a prebuilt encrypted binary if present
if [[ -x "./dist/SynergyWarehouse" ]]; then
  exec "./dist/SynergyWarehouse"
fi
if [[ -x "./SynergyWarehouse" ]]; then
  exec "./SynergyWarehouse"
fi
if [[ -x "./dist/Cuthulu" ]]; then
  exec "./dist/Cuthulu"
fi
if [[ -x "./dist/ScannerInventory" ]]; then
  exec "./dist/ScannerInventory"
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 was not found. Install python3 and tkinter, then run again."
  echo "  Fedora: sudo dnf install python3 python3-tkinter"
  echo "  Ubuntu: sudo apt install python3 python3-tk python3-venv"
  exit 1
fi

if [[ ! -x ".venv/bin/python" ]]; then
  echo "Creating virtual environment..."
  python3 -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate

if ! python -c "import openpyxl, cryptography, arabic_reshaper, bidi" 2>/dev/null; then
  echo "Installing dependencies..."
  python -m pip install --upgrade pip
  python -m pip install -r requirements.txt
fi

echo "Starting Synergy Warehouse..."
exec python -B app.py
