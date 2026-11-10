#!/usr/bin/env python3
"""Build a standalone, obfuscated Scanner Inventory binary for this OS.

Raises the bar against casual reverse engineering by:
  1. PyArmor bytecode encryption / obfuscation (--mix-str)
  2. PyInstaller onefile packaging

This is not unbreakable DRM — determined reverse engineers can still analyze
binaries — but source is not shipped in plain form.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
BUILD = ROOT / "build"
OBF = ROOT / "build" / "obf"
APP_NAME = "SynergyWarehouse"


def run(cmd: list[str], *, cwd: Path | None = None) -> None:
    print("+", " ".join(cmd))
    subprocess.run(cmd, cwd=cwd or ROOT, check=True)


def ensure_tools() -> None:
    missing: list[str] = []
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        missing.append("pyinstaller")
    try:
        import pyarmor  # noqa: F401
    except ImportError:
        missing.append("pyarmor")
    if missing:
        run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                *missing,
                "-r",
                str(ROOT / "requirements.txt"),
            ]
        )


def clean() -> None:
    for path in (DIST, BUILD, ROOT / f"{APP_NAME}.spec"):
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        elif path.exists():
            path.unlink()


def obfuscate() -> Path | None:
    """Encrypt/obfuscate Python sources into build/obf.

    Returns None if PyArmor cannot run (common with trial license size limits)
    so the caller can fall back to packaging plain sources with PyInstaller.
    """
    if OBF.exists():
        shutil.rmtree(OBF)
    OBF.mkdir(parents=True, exist_ok=True)

    # Note: PyArmor trial rejects --mix-str / large scripts; obfuscation still
    # encrypts bytecode when licensed so plain source is not shipped.
    try:
        run(
            [
                sys.executable,
                "-m",
                "pyarmor.cli",
                "gen",
                "-O",
                str(OBF),
                "--obf-code",
                "1",
                str(ROOT / "app.py"),
                str(ROOT / "db_store.py"),
            ]
        )
    except subprocess.CalledProcessError as exc:
        print(
            f"PyArmor obfuscation failed ({exc}); "
            "falling back to PyInstaller-only package (no plain .py next to the EXE)."
        )
        return None

    matches = list(OBF.rglob("app.py"))
    if not matches:
        print("PyArmor produced no app.py; falling back to plain packaging.")
        return None
    return matches[0]


def package(entry: Path, *, onefile: bool = True) -> Path:
    """Bundle app with PyInstaller (includes optional seed workbook if present)."""
    sep = os.pathsep
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        APP_NAME,
        "--paths",
        str(entry.parent),
        "--hidden-import",
        "openpyxl",
        "--hidden-import",
        "db_store",
        "--hidden-import",
        "cryptography",
        "--hidden-import",
        "cryptography.hazmat.primitives.ciphers.aead",
        "--collect-all",
        "cryptography",
        "--hidden-import",
        "arabic_reshaper",
        "--hidden-import",
        "bidi",
        "--hidden-import",
        "bidi.algorithm",
        # Obfuscated entry hides imports from analysis — declare UI deps explicitly
        "--hidden-import",
        "tkinter",
        "--hidden-import",
        "_tkinter",
        "--hidden-import",
        "tkinter.ttk",
        "--hidden-import",
        "tkinter.filedialog",
        "--hidden-import",
        "tkinter.messagebox",
        "--collect-all",
        "tkinter",
    ]
    seed = ROOT / "For qais.xlsx"
    if seed.exists():
        cmd.extend(["--add-data", f"{seed}{sep}."])


    # Bundle any PyArmor runtime folders sitting next to obfuscated scripts
    for runtime in sorted(entry.parent.glob("pyarmor_runtime*")):
        if runtime.is_dir():
            cmd.extend(["--add-data", f"{runtime}{sep}{runtime.name}"])
            cmd.extend(["--paths", str(entry.parent)])

    cmd.append("--onefile" if onefile else "--onedir")
    cmd.append(str(entry))
    run(cmd)

    built = DIST / (f"{APP_NAME}.exe" if sys.platform == "win32" else APP_NAME)
    if not built.exists():
        raise SystemExit(f"Build finished but binary not found: {built}")
    if sys.platform != "win32":
        built.chmod(built.stat().st_mode | 0o111)
    return built


def write_desktop_launcher(binary: Path) -> None:
    if sys.platform == "win32":
        return
    desktop = ROOT / "ScannerInventory.desktop"
    script = ROOT / "Start Scanner Inventory.sh"
    target = binary if binary.exists() else script
    desktop.write_text(
        "\n".join(
            [
                "[Desktop Entry]",
                "Version=1.0",
                "Type=Application",
                "Name=Scanner Inventory",
                "Comment=Barcode inventory In/Out/Lookup",
                f"Exec={target}",
                f"Path={ROOT}",
                "Terminal=false",
                "Categories=Office;",
                "StartupNotify=true",
                "",
            ]
        ),
        encoding="utf-8",
    )
    desktop.chmod(desktop.stat().st_mode | 0o111)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build encrypted Scanner Inventory binary")
    parser.add_argument("--clean-only", action="store_true", help="Remove build artifacts and exit")
    parser.add_argument(
        "--skip-obfuscate",
        action="store_true",
        help="Package plain sources (debug only)",
    )
    parser.add_argument("--onedir", action="store_true", help="Use onedir instead of onefile")
    args = parser.parse_args()

    os.chdir(ROOT)
    if args.clean_only:
        clean()
        print("Cleaned.")
        return 0

    ensure_tools()
    clean()

    if args.skip_obfuscate:
        print("Packaging sources with PyInstaller (PyArmor skipped)...")
        entry = ROOT / "app.py"
    else:
        print("Encrypting / obfuscating Python sources with PyArmor...")
        entry = obfuscate() or ROOT / "app.py"
        if entry == ROOT / "app.py":
            print("Using plain sources for packaging (warehouse DB remains AES-GCM encrypted).")

    print("Packaging standalone binary with PyInstaller...")
    built = package(entry, onefile=not args.onedir)
    write_desktop_launcher(built)

    print()
    print("Build complete.")
    print(f"  Binary: {built}")
    print("  Open with the Start launcher, or run the binary directly.")
    if sys.platform == "win32":
        print("  Encrypted DB: %LOCALAPPDATA%\\Cthulu\\warehouse.db.enc")
        print("  Full Windows package + installer: run Build Windows Package.bat")
    else:
        print("  Encrypted warehouse DB: ~/.local/share/cthulu/warehouse.db.enc")
        print("  Note: Windows .exe must be built on Windows (see WINDOWS.md).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
