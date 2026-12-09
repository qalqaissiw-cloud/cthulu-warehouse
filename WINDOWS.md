# Synergy / Cthulu — Windows encrypted packages

One codebase, two brands:

| Brand | EXE | Setup | Vault |
|-------|-----|-------|-------|
| **Synergy** (product) | `SynergyWarehouse.exe` | `SynergyWarehouse-Setup-1.5.0.exe` | `%LOCALAPPDATA%\SynergyWarehouse` |
| **Cthulu** (open source) | `Cthulu.exe` | `Cthulu-Setup-1.5.0.exe` | `%LOCALAPPDATA%\Cthulu` |

> Windows EXE must be built **on Windows** (PyInstaller does not cross-compile from Linux).

## Quick path (on a Windows build PC)

1. Copy this whole `scanner-inventory` folder to the Windows machine.
2. Install **Python 3.11+** (check “Add python.exe to PATH”).
3. Optional but recommended: install [Inno Setup 6](https://jrsoftware.org/isinfo.php).
4. Build Synergy: `python build.py --brand synergy` then `ISCC installer\Synergy.iss`
5. Build Cthulu: `python build.py --brand cthulu` then `ISCC installer\CthuluOSS.iss`
   (wizard art: `installer\wizard-cthulu.bmp` + `wizard-cthulu-small.bmp` — white Ubuntu Cthulu chrome)

Or double-click **`Build Windows Package.bat`** (builds Synergy by default; pass `cthulu` as first arg for OSS).

## Upgrades

Run the newer Setup over the old one (same product AppId per brand). Setup replaces only the EXE. Vault folders are **never** overwritten or deleted. Seed workbook (Synergy only) uses `onlyifdoesntexist`.

Synergy 1.5+ uses `%LOCALAPPDATA%\SynergyWarehouse`. On first launch, if that vault is empty but a legacy `%LOCALAPPDATA%\Cthulu` vault exists, Synergy copies it once (legacy folder left intact).

## Portable install

```powershell
powershell -ExecutionPolicy Bypass -File Install-Portable.ps1 -Brand synergy
powershell -ExecutionPolicy Bypass -File Install-Portable.ps1 -Brand cthulu
```

## What “encrypted” means

1. **App code** — PyArmor obfuscates sources before PyInstaller packs them.
2. **Warehouse data** — AES-GCM encrypted SQLite in the brand vault folder, machine-bound key.

## Scanner

Barcode scans match **Sys SKU**.

## SKU labels

Inventory **Add SKU** creates a full item (and auto-generates Sys SKU if left blank). After save, a **label preview** opens. Use **Label** on the stock list to reprint for a selected row.

- The barcode is **Code128** encoding the **Sys SKU** (same value the scanner resolves).
- From the preview: **Save PNG…**, **Save PDF…**, or **Print…** (opens the image in the system viewer/print dialog).

## Uninstall

Removes the app under Program Files; vault data stays until you delete the LocalAppData folder manually.
