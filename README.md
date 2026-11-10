# Cthulu

Warehouse barcode system: **In / Out / Inventory / Audit** with a Mate-style sidebar and an **AES-GCM encrypted SQLite** database that survives restarts. Built by **Mage**. Works on **Windows** and **Linux**.

## Open right away

### Windows
Double-click **`Start Scanner Inventory.bat`**

### Linux
```bash
chmod +x "Start Scanner Inventory.sh"
./Start\ Scanner\ Inventory.sh
```

The Start launcher will:
1. Use a prebuilt encrypted binary in `dist/` if it exists
2. Otherwise create a local `.venv`, install deps, and run the app

**Linux note:** install Tk support once if needed:
- Fedora: `sudo dnf install python3 python3-tkinter`
- Ubuntu: `sudo apt install python3 python3-tk python3-venv`

## Data (encrypted, persistent)

- Database file: `~/.local/share/cthulu/warehouse.db.enc` (Linux) or `%LOCALAPPDATA%\Cthulu\warehouse.db.enc` (Windows)
- Contents are AES-GCM encrypted; the key is machine-bound and only usable through Cthulu
- First launch imports seed workbook **`For qais.xlsx`** when found (default path `/home/cipher/Downloads/For qais.xlsx`, or via Settings)

## Build a standalone encrypted app

```bash
# Linux
chmod +x build-encrypted.sh
./build-encrypted.sh
```

```bat
REM Windows — EXE only
"Build Encrypted App.bat"

REM Windows — EXE + ZIP + installer package (recommended for another PC)
"Build Windows Package.bat"
```

See **[WINDOWS.md](WINDOWS.md)** for the full Windows install/test flow.

Output: `dist/Cthulu` (or `.exe`). PyArmor obfuscates logic; the warehouse DB stays encrypted at rest separately.

## How scanning works

1. Plug in the USB scanner.
2. Start Cthulu and keep focus in **Scan**.
3. Flows:
   - **In:** scan → qty → **invoice number** → stock + movement saved
   - **Out:** scan → qty → reason (Selling / Workshop / Garage); oversell is blocked with an error sound
   - **Inventory:** search SKU / description / location; select an item for details + movement history
   - Shelf: scan `LOC:A9-7-3` or a known location like `A9-7-3`

HID scanners act as a keyboard (type code + Enter). No special driver needed.

## Seed workbook columns

`Sys SKU`, `SKU 1`, `SKU 2`, `Description (English)`, `Description (Arabic)`, `Location`, `Type`, `Opening Qty`, `Unit Cost`, `Selling Price`, `minimum stock`

Scan accepts **Sys SKU** (the system barcode id).

## Developer run

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python3 -B app.py
```
