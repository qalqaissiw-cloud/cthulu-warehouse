# Cthulu Warehouse

Open-source barcode warehouse inventory: **In / Out / Inventory / Audit / Reports / Trends / Invoices** with an **AES-GCM encrypted** local SQLite vault.

**Created by Qais Alqaissi — sole creator.**  
All credits for Cthulu Warehouse belong to **Qais Alqaissi**.

This is the **Cthulu** brand of the shared warehouse codebase (MIT). The private **Synergy** product build uses the same engine with different branding and data folder.

## Run from source

```bash
python3 -m pip install -r requirements.txt
python3 app.py --brand cthulu
```

Linux Start helper:

```bash
WAREHOUSE_BRAND=cthulu ./Start\ Scanner\ Inventory.sh
```

## Data

- Windows: `%LOCALAPPDATA%\Cthulu\warehouse.db.enc`
- Linux: `~/.local/share/cthulu/warehouse.db.enc`
- Invoice attachments: `…/attachments/`

Setup upgrades replace only the app binary — the vault is never wiped.

## Build Windows package

```bat
python build.py --brand cthulu
"Inno Setup 6\ISCC.exe" installer\CthuluOSS.iss
```

Output: `dist\Cthulu.exe` and `dist\installer\Cthulu-Setup-1.5.0.exe`.

## Logo

App mark is the **Elder Sign** from [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Elder_Sign.svg) (free cultural work), tinted to the Cthulu green. See `assets/ATTRIBUTION.txt`.

## Author

- **Creator:** Qais Alqaissi (sole creator)
- **Credits:** All application design, engineering, and packaging credits to Qais Alqaissi

## License

MIT — see [LICENSE](LICENSE). Copyright (c) 2026 Qais Alqaissi.
