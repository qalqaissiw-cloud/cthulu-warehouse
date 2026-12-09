#!/usr/bin/env python3
"""Build a standalone, obfuscated warehouse binary for Synergy or Cthulu."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from brand import PROFILES, get_brand, set_brand

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
BUILD = ROOT / "build"
OBF = ROOT / "build" / "obf"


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
    brand = get_brand()
    for path in (DIST / brand.exe_name, DIST / f"{brand.exe_name}.exe", BUILD, ROOT / f"{brand.exe_name}.spec"):
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        elif path.exists():
            path.unlink()
    # Also clear generic build leftovers
    for path in (BUILD, ROOT / "build" / "obf"):
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)


def obfuscate() -> Path | None:
    if OBF.exists():
        shutil.rmtree(OBF)
    OBF.mkdir(parents=True, exist_ok=True)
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
                str(ROOT / "brand.py"),
            ]
        )
    except subprocess.CalledProcessError as exc:
        print(
            f"PyArmor obfuscation failed ({exc}); "
            "falling back to PyInstaller-only package."
        )
        return None

    matches = list(OBF.rglob("app.py"))
    if not matches:
        print("PyArmor produced no app.py; falling back to plain packaging.")
        return None
    return matches[0]


def package(entry: Path, *, onefile: bool = True) -> Path:
    brand = get_brand()
    app_name = brand.exe_name
    sep = os.pathsep
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        app_name,
        "--paths",
        str(entry.parent),
        "--paths",
        str(ROOT),
        "--hidden-import",
        "openpyxl",
        "--hidden-import",
        "db_store",
        "--hidden-import",
        "brand",
        "--hidden-import",
        "labels",
        "--hidden-import",
        "barcode",
        "--hidden-import",
        "barcode.writer",
        "--hidden-import",
        "barcode.codex",
        "--collect-all",
        "barcode",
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

    # Lock brand into the frozen bundle
    lock = BUILD / "brand_lock.txt"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(brand.id + "\n", encoding="utf-8")
    cmd.extend(["--add-data", f"{lock}{sep}."])

    assets = ROOT / "assets"
    if assets.is_dir():
        cmd.extend(["--add-data", f"{assets}{sep}assets"])

    if brand.logo_ico and brand.logo_ico.exists():
        cmd.extend(["--icon", str(brand.logo_ico)])

    if brand.include_seed_in_setup:
        seed = ROOT / "For qais.xlsx"
        if seed.exists():
            cmd.extend(["--add-data", f"{seed}{sep}."])

    for runtime in sorted(entry.parent.glob("pyarmor_runtime*")):
        if runtime.is_dir():
            cmd.extend(["--add-data", f"{runtime}{sep}{runtime.name}"])
            cmd.extend(["--paths", str(entry.parent)])

    # Ensure frozen process can re-resolve brand from argv defaulting to lock
    cmd.append("--onefile" if onefile else "--onedir")
    cmd.append(str(entry))
    run(cmd)

    built = DIST / (f"{app_name}.exe" if sys.platform == "win32" else app_name)
    if not built.exists():
        raise SystemExit(f"Build finished but binary not found: {built}")
    if sys.platform != "win32":
        built.chmod(built.stat().st_mode | 0o111)
    return built


def write_desktop_launcher(binary: Path) -> None:
    if sys.platform == "win32":
        return
    brand = get_brand()
    desktop = ROOT / f"{brand.exe_name}.desktop"
    desktop.write_text(
        "\n".join(
            [
                "[Desktop Entry]",
                "Version=1.0",
                "Type=Application",
                f"Name={brand.app_title}",
                f"Comment={brand.app_short}",
                f"Exec={binary} --brand={brand.id}",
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
    parser = argparse.ArgumentParser(description="Build encrypted warehouse binary")
    parser.add_argument(
        "--brand",
        choices=sorted(PROFILES.keys()),
        default=None,
        help="Brand profile to package (default: synergy)",
    )
    parser.add_argument("--clean-only", action="store_true", help="Remove build artifacts and exit")
    parser.add_argument(
        "--skip-obfuscate",
        action="store_true",
        help="Package plain sources (debug only)",
    )
    parser.add_argument("--onedir", action="store_true", help="Use onedir instead of onefile")
    args = parser.parse_args()

    brand = set_brand(args.brand or "synergy")
    os.environ["WAREHOUSE_BRAND"] = brand.id
    os.chdir(ROOT)

    if args.clean_only:
        clean()
        print("Cleaned.")
        return 0

    ensure_tools()
    clean()

    if args.skip_obfuscate:
        print(f"Packaging {brand.id} sources with PyInstaller (PyArmor skipped)...")
        entry = ROOT / "app.py"
    else:
        print("Encrypting / obfuscating Python sources with PyArmor...")
        entry = obfuscate() or ROOT / "app.py"
        if entry == ROOT / "app.py":
            print("Using plain sources for packaging (warehouse DB remains AES-GCM encrypted).")

    print(f"Packaging standalone {brand.exe_name} binary with PyInstaller...")
    built = package(entry, onefile=not args.onedir)
    write_desktop_launcher(built)

    print()
    print("Build complete.")
    print(f"  Brand:  {brand.id}")
    print(f"  Binary: {built}")
    if sys.platform == "win32":
        print(f"  Encrypted DB: %LOCALAPPDATA%\\{brand.data_dirname_win}\\warehouse.db.enc")
    else:
        print(f"  Encrypted DB: ~/.local/share/{brand.data_dirname_posix}/warehouse.db.enc")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
