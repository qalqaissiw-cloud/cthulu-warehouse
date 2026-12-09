# Security

CUTHULU is a **local** desktop app. It is not a hosted SaaS and does not require a cloud account for day-to-day inventory.

## What we claim (and what we do not)

- The on-disk vault is SQLite wrapped with **AES-GCM** encryption.
- The encryption key is **machine-bound** for normal use through the app (not a user-chosen cloud password).
- There is **no cloud sync or telemetry** built into the open-source Cthulu brand for inventory data.
- This document is **not** an independent security audit. Treat “encrypted” as a design description you can inspect in source, not a certification.

## Vault location

- Windows: `%LOCALAPPDATA%\Cthulu\warehouse.db.enc`
- Linux: `~/.local/share/cthulu/warehouse.db.enc`
- Attachments: `attachments/` beside the vault

## Backup

Copy the vault file **and** the attachments folder to safe storage. That pair is your recovery set.

## Recovery

Restore those files onto a machine that can open the vault with the app. Losing the machine-bound key context can make a vault unreadable — keep backups before hardware changes or OS reinstalls.

## Upgrades

Installers replace the **app binary**, not the vault file. Still back up before major upgrades.

## LAN mode

LAN multi-user mode uses a **self-signed** HTTPS certificate on your network. Do not expose the LAN host to the public internet.

## Downloads

Verify release binaries with the published **SHA-256** checksums (`SHA256SUMS.txt` on the website and in each GitHub Release). Windows SmartScreen may warn on an unsigned independent publisher EXE — that is expected until a code-signing certificate is used.

## Reporting issues

Please open a [GitHub Issue](https://github.com/qalqaissiw-cloud/cthulu-warehouse/issues). For sensitive reports, describe impact without attaching live vault files that contain real stock data.
