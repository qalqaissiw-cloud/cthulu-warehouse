# CUTHULU Warehouse

Open-source barcode warehouse inventory for the floor PC: **In / Out / Inventory / Audit / Reports / Trends / Invoices**, with an **AES-GCM encrypted** local SQLite vault.

**Created by Qais Alqaissi** — an independent project (not a company product).

- In production use at **Synergy Auto** (Jordan) — automotive trading, spare parts, and service
- Website: [https://cuthulu.site](https://cuthulu.site)
- License: [MIT](LICENSE)
- Security notes: [SECURITY.md](SECURITY.md)
- Changelog: [CHANGELOG.md](CHANGELOG.md)

## Run from source

### Linux (clone from GitHub — no tarball)

You do **not** need `Cthulu-linux-x86_64.tar.gz`. Clone the repo and run:

```bash
git clone https://github.com/qalqaissiw-cloud/cthulu-warehouse.git
cd cthulu-warehouse

# Fedora
sudo dnf install python3 python3-tkinter python3-pip git

# Debian/Ubuntu
# sudo apt install python3 python3-tk python3-venv python3-pip git

python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 app.py --brand cthulu
```

After dependencies are installed, you can also use the helper:

```bash
WAREHOUSE_BRAND=cthulu ./Start\ Scanner\ Inventory.sh
```

### Already have the tree

```bash
python3 -m pip install -r requirements.txt
python3 app.py --brand cthulu
```

Windows: double-click `Start Scanner Inventory.bat` (or run the same `app.py` command).

## Downloads

Prebuilt installers are on [GitHub Releases](https://github.com/qalqaissiw-cloud/cthulu-warehouse/releases) and [cuthulu.site](https://cuthulu.site/#get).

Verify every file with SHA-256 sums published in the release and at [`website/downloads/SHA256SUMS.txt`](website/downloads/SHA256SUMS.txt).

## Data (local vault)

| Platform | Vault path |
|----------|------------|
| Windows | `%LOCALAPPDATA%\Cthulu\warehouse.db.enc` |
| Linux | `~/.local/share/cthulu/warehouse.db.enc` |

Invoice attachments live beside the vault under `attachments/`.

**Upgrades:** installers replace the app binary only. They do not delete or wipe the vault file. Always keep a backup before major changes.

## Build

```bash
# Linux helper
./build-encrypted.sh

# Or
python3 build.py --brand cthulu
```

Windows package (Inno Setup):

```bat
python build.py --brand cthulu
"Inno Setup 6\ISCC.exe" installer\CthuluOSS.iss
```

## Brand note

This public tree is the **Cthulu** MIT brand. A separate private product build can share the engine with different branding and data folder; that product is not required to use Cthulu.

## Support

Open a [GitHub Issue](https://github.com/qalqaissiw-cloud/cthulu-warehouse/issues) with OS, version, and steps to reproduce.
