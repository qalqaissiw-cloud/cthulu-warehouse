"""Brand profiles for Synergy (private) and Cthulu (open-source) builds."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"

# Keep current Synergy industrial teal palette
_SYNERGY_COLORS = {
    "bg": "#E6EDF2",
    "surface": "#FFFFFF",
    "surface_2": "#F7FAFC",
    "ink": "#0A1520",
    "muted": "#5A6B7A",
    "line": "#D0DBE5",
    "line_strong": "#B7C6D3",
    "blue": "#0E7C96",
    "blue_soft": "#DFF3F7",
    "blue_hover": "#0A5F74",
    "blue_glow": "#3EC4D9",
    "ok": "#1B8A55",
    "ok_soft": "#E5F6EC",
    "err": "#C0392B",
    "err_bg": "#FDECEA",
    "row_alt": "#F3F7FA",
    "sidebar": "#0C141C",
    "sidebar_elev": "#162230",
    "sidebar_text": "#8FA3B5",
    "sidebar_active": "#F4F8FB",
    "sidebar_accent": "#2EC4D9",
    "selling": "#0E7C96",
    "workshop": "#D4831A",
    "garage": "#1B8A55",
    "warn_soft": "#FFF5E8",
    "shadow": "#C5D2DD",
}

# Deep-sea Cthulu palette — muted seafoam / dark ocean charcoal / ember eyes
# Inspired by aquatic teal-orange artwork (desaturated sea greens + glow accents)
_CTHULU_COLORS = {
    "bg": "#0E1A1C",
    "surface": "#162428",
    "surface_2": "#1C3034",
    "ink": "#D9EBE7",
    "muted": "#7FA3A0",
    "line": "#2A4044",
    "line_strong": "#3D585C",
    "blue": "#5F9E94",
    "blue_soft": "#1A3330",
    "blue_hover": "#4E8A81",
    "blue_glow": "#8FC9BE",
    "ok": "#6FB5A8",
    "ok_soft": "#1A3330",
    "err": "#E05A3A",
    "err_bg": "#3A1E18",
    "row_alt": "#122022",
    "sidebar": "#081012",
    "sidebar_elev": "#0E1A1C",
    "sidebar_text": "#7FA3A0",
    "sidebar_active": "#E5F2EF",
    "sidebar_accent": "#8FC9BE",
    "selling": "#5F9E94",
    "workshop": "#E07A3A",
    "garage": "#6FB5A8",
    "warn_soft": "#3A2818",
    "shadow": "#050A0B",
}


@dataclass(frozen=True)
class BrandProfile:
    id: str
    app_brand: str
    app_title: str
    app_short: str
    publisher: str
    exe_name: str
    data_dirname_win: str
    data_dirname_posix: str
    setup_app_id: str
    colors: dict[str, str] = field(repr=False)
    logo_png: Path | None = None
    logo_ico: Path | None = None
    license_note: str = ""
    creator: str = ""
    credits: str = ""
    include_seed_in_setup: bool = True
    polish: bool = False  # Cthulu UI polish extras


PROFILES: dict[str, BrandProfile] = {
    "synergy": BrandProfile(
        id="synergy",
        app_brand="Synergy",
        app_title="Synergy Auto Warehouse Inv System",
        app_short="Synergy Warehouse",
        publisher="Synergy Warehouse",
        exe_name="SynergyWarehouse",
        data_dirname_win="SynergyWarehouse",
        data_dirname_posix="synergy-warehouse",
        setup_app_id="{8F3C2A91-6B47-4E1D-9C55-A1B2C3D4E5F6}",
        colors=dict(_SYNERGY_COLORS),
        logo_png=None,
        logo_ico=None,
        license_note="Proprietary product build.",
        creator="",
        credits="",
        include_seed_in_setup=True,
        polish=False,
    ),
    "cthulu": BrandProfile(
        id="cthulu",
        app_brand="Cthulu",
        app_title="Cthulu Warehouse",
        app_short="Cthulu",
        publisher="Qais Alqaissi",
        exe_name="Cthulu",
        data_dirname_win="Cthulu",
        data_dirname_posix="cthulu",
        setup_app_id="{B2E91F04-8C33-4A7D-9E18-7D4F6A1B0C22}",
        colors=dict(_CTHULU_COLORS),
        logo_png=ASSETS / "cthulu-mark.png",
        logo_ico=ASSETS / "cthulu.ico",
        license_note="MIT-licensed open-source warehouse inventory.",
        creator="Qais Alqaissi",
        credits=(
            "Created by Qais Alqaissi — sole creator. "
            "All credits for Cthulu Warehouse belong to Qais Alqaissi."
        ),
        include_seed_in_setup=False,
        polish=True,
    ),
}

_ACTIVE: BrandProfile | None = None


def _brand_lock_candidates() -> list[Path]:
    paths = [ROOT / "brand_lock.txt", ASSETS / "brand_lock.txt"]
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        paths.insert(0, exe_dir / "brand_lock.txt")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            paths.insert(0, Path(meipass) / "brand_lock.txt")
    return paths


def resolve_brand_id(argv: list[str] | None = None) -> str:
    """Resolve brand id from env / argv / brand_lock.txt. Default: synergy."""
    env = (os.environ.get("WAREHOUSE_BRAND") or os.environ.get("CTHULU_BRAND") or "").strip().lower()
    if env in PROFILES:
        return env
    if os.environ.get("SYNERGY_BRAND", "").strip() in ("1", "true", "yes", "synergy"):
        return "synergy"

    args = list(argv if argv is not None else sys.argv[1:])
    for i, arg in enumerate(args):
        if arg.startswith("--brand="):
            value = arg.split("=", 1)[1].strip().lower()
            if value in PROFILES:
                return value
        if arg == "--brand" and i + 1 < len(args):
            value = args[i + 1].strip().lower()
            if value in PROFILES:
                return value
        if arg == "--cthulu":
            return "cthulu"
        if arg == "--synergy":
            return "synergy"

    for lock in _brand_lock_candidates():
        try:
            if lock.is_file():
                value = lock.read_text(encoding="utf-8").strip().splitlines()[0].strip().lower()
                if value in PROFILES:
                    return value
        except OSError:
            continue
    return "synergy"


def set_brand(brand_id: str) -> BrandProfile:
    global _ACTIVE
    key = brand_id.strip().lower()
    if key not in PROFILES:
        raise ValueError(f"Unknown brand: {brand_id!r} (expected synergy|cthulu)")
    _ACTIVE = PROFILES[key]
    os.environ["WAREHOUSE_BRAND"] = key
    return _ACTIVE


def get_brand() -> BrandProfile:
    global _ACTIVE
    if _ACTIVE is None:
        return set_brand(resolve_brand_id())
    return _ACTIVE


def asset_path(name: str) -> Path:
    """Resolve an asset next to the source tree or frozen EXE."""
    candidates = [
        ASSETS / name,
        ROOT / "assets" / name,
    ]
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.insert(0, exe_dir / "assets" / name)
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.insert(0, Path(meipass) / "assets" / name)
            candidates.insert(0, Path(meipass) / name)
    for path in candidates:
        if path.exists():
            return path
    return ASSETS / name
