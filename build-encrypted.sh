#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(readlink -f "$0" 2>/dev/null || realpath "$0" 2>/dev/null || echo "$0")")"
python3 -m pip install -r requirements-build.txt
python3 build.py
echo
echo "Done. Run: ./dist/SynergyWarehouse"
echo "Or: ./Start\\ Scanner\\ Inventory.sh"
