# Synergy Auto Warehouse Inv System

**Dual brand:** product builds default to Synergy (`python app.py` / `build.py --brand synergy`). Open-source **Cthulu** uses `--brand cthulu` — see [README.cthulu.md](README.cthulu.md) and [LICENSE](LICENSE).

Warehouse barcode system: **In / Out / Inventory / Audit / Reports** with a dark sidebar shell and an **AES-GCM encrypted SQLite** vault that survives restarts.

Works on **Windows** and **Linux**.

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
- Contents are AES-GCM encrypted; the key is machine-bound and only usable through Synergy
- First launch imports seed workbook **`For qais.xlsx`** when found, or via Settings

## Build a standalone encrypted app

```bash
# Linux
chmod +x build-encrypted.sh
./build-encrypted.sh
```

```bat
REM Windows — EXE only
"Build Encrypted App.bat"
```

```bat
REM Windows — EXE + installer package
"Build Windows Package.bat"
```

Output: `dist/SynergyWarehouse` (or `.exe`).

## Windows share package

See [WINDOWS.md](WINDOWS.md). Preferred share file: `SynergyWarehouse-Setup-*.exe`.
