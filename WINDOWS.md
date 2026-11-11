# Synergy Warehouse — Windows encrypted package

Build a **PyArmor-obfuscated** standalone `SynergyWarehouse.exe` plus an installer for another Windows PC.

> Windows EXE must be built **on Windows** (PyInstaller does not cross-compile from Linux).

## Quick path (on a Windows build PC)

1. Copy this whole `scanner-inventory` folder to the Windows machine.
2. Install **Python 3.11+** (check “Add python.exe to PATH”).
3. Optional but recommended: install [Inno Setup 6](https://jrsoftware.org/isinfo.php) for `SynergyWarehouse-Setup-*.exe`.
4. Double-click **`Build Windows Package.bat`**.

Outputs:

| Path | What |
|------|------|
| `dist\SynergyWarehouse.exe` | Encrypted standalone app |
| `dist\windows-release\` | Ready-to-copy folder |
| `dist\SynergyWarehouse-Windows.zip` | ZIP for USB / share |
| `dist\installer\SynergyWarehouse-Setup-1.4.1.exe` | Windows installer (if Inno Setup present) |

## Install / upgrade on the test device

### Option A — Setup.exe (preferred)
Run `SynergyWarehouse-Setup-1.4.1.exe` → installs under Program Files (or per-user) and offers a desktop shortcut.

**Upgrades:** run the newer Setup over the old one (same product id). Setup replaces only `SynergyWarehouse.exe` in the install folder. Encrypted stock, movements, invoices, and attachments in `%LOCALAPPDATA%\Cthulu` are **not** overwritten or deleted. The optional seed workbook is copied only if missing (`onlyifdoesntexist`).

### Option B — Portable PowerShell install
From the unzipped release folder:

```powershell
powershell -ExecutionPolicy Bypass -File Install-Portable.ps1
```

Installs to `%LOCALAPPDATA%\Cthulu\` and creates Start Menu / Desktop shortcuts.

## What “encrypted” means

1. **App code** — PyArmor obfuscates `app.py` / `db_store.py` before PyInstaller packs them (no plain source in the EXE).
2. **Warehouse data** — AES-GCM encrypted SQLite at `%LOCALAPPDATA%\Cthulu\warehouse.db.enc`, machine-bound key. Survives restarts; not a plaintext Excel file.

This is strong against casual copying/editing of data and source, not unbreakable DRM.

## First run / seed data

If `For qais.xlsx` is next to the EXE (installer includes it when present), the first launch imports it into the encrypted DB automatically.

## Scanner

Barcode scans match **Sys SKU**.

## Uninstall

Use Windows “Apps & features”, or delete `%LOCALAPPDATA%\Cthulu\` for a portable install.  
Uninstall removes the app; it leaves the encrypted DB and attachments unless you delete `%LOCALAPPDATA%\Cthulu` manually.
