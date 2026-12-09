"""Encrypted SQLite warehouse store for Cthulu."""

from __future__ import annotations

import csv
import hashlib
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from copy import copy
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
from openpyxl import load_workbook

Direction = Literal["IN", "OUT"]
Reason = Literal["Receiving", "Selling", "Workshop", "Garage"]

SCHEMA_VERSION = "6"
LOC_PREFIX = "LOC:"

# Obfuscation companion secret — not public DRM, raises casual access bar
_APP_SECRET = b"cthulu-warehouse-v1-7f3a9c2e8b1d4a56"

DEFAULT_SEED = Path("/home/cipher/Downloads/For qais.xlsx")


class InventoryError(Exception):
    """User-facing inventory / database error."""


@dataclass
class Item:
    sys_sku: str
    sku: str
    sku_alt: str
    description: str
    description_ar: str
    cost: float
    selling_price: float
    qty_on_hand: int
    location: str
    item_type: str
    min_stock: int
    row: int = 0  # compatibility alias for sys_sku hash / UI iid use
    category_id: int | None = None
    supplier_id: int | None = None
    track_mode: str = "none"  # none | lot | serial


@dataclass
class MovementResult:
    item: Item
    direction: Direction
    reason: Reason
    qty: int
    qty_before: int
    qty_after: int
    invoice_no: str = ""


@dataclass
class MovementRecord:
    timestamp: str
    sku: str
    direction: str
    reason: str
    qty: int
    qty_before: int
    qty_after: int
    location: str
    row: int
    sys_sku: str = ""
    invoice_no: str = ""
    note: str = ""
    supplier: str = ""


@dataclass
class InvoiceRecord:
    invoice_no: str
    supplier: str = ""
    invoice_date: str = ""
    notes: str = ""
    attachment_name: str = ""
    attachment_rel: str = ""
    updated_at: str = ""
    receive_count: int = 0


@dataclass
class DashboardStats:
    item_count: int
    total_qty: int
    inventory_value: float
    movement_count: int
    low_stock_count: int
    location_count: int


@dataclass
class ReasonBreakdown:
    reason: str
    direction: str
    qty: int
    events: int


@dataclass
class LocationMoveBreakdown:
    location: str
    in_qty: int
    out_qty: int
    events: int


@dataclass
class LocationStockBreakdown:
    location: str
    sku_count: int
    qty: int


@dataclass
class StockAlert:
    item: Item
    level: str  # "zero" | "below_min" | "near"
    gap: int  # qty - min_stock (negative when below)


@dataclass
class DashboardOverview:
    stats: DashboardStats
    period: str  # "today" | "day" | "all"
    day: str
    in_qty: int
    out_qty: int
    in_count: int
    out_count: int
    reasons: list[ReasonBreakdown]
    locations_moved: list[LocationMoveBreakdown]
    locations_stock: list[LocationStockBreakdown]
    recent: list[MovementRecord]
    stock_alerts: list[StockAlert]
    inventory_sell_value: float
    zero_count: int
    below_min_count: int
    near_min_count: int
    receive_spend: float = 0.0
    issued_cost: float = 0.0


@dataclass
class DailySummary:
    date: str
    in_qty: int
    out_qty: int
    in_count: int
    out_count: int
    by_reason: dict[str, int]


@dataclass
class MonthTotals:
    month: str  # YYYY-MM
    in_qty: int
    out_qty: int
    in_count: int
    out_count: int

    @property
    def net(self) -> int:
        return self.in_qty - self.out_qty


@dataclass
class SkuTrendRow:
    sys_sku: str
    sku: str
    description: str
    on_hand: int
    avg_monthly_out: float
    pred_out_next_month: float
    months_cover: float | None
    risk: str  # "high" | "watch" | "ok"


@dataclass
class TrendForecast:
    ready: bool
    message: str
    months_used: list[str]
    pred_in: float
    pred_out: float
    pred_net: float
    history: list[MonthTotals]
    sku_rows: list[SkuTrendRow]


def _prev_month_key(year: int, month: int) -> tuple[int, int]:
    if month == 1:
        return year - 1, 12
    return year, month - 1


def _month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def is_location_code(code: str) -> bool:
    return code.strip().upper().startswith(LOC_PREFIX)


def parse_location_code(code: str) -> str:
    text = code.strip()
    if not is_location_code(text):
        raise InventoryError(f"Not a shelf barcode: {code!r}")
    location = text[len(LOC_PREFIX) :].strip()
    if not location:
        raise InventoryError("Shelf barcode is missing a location after LOC:")
    return location


NEAR_MIN_WITHIN = 2


def stock_alert_level(item: Item, *, near_within: int = NEAR_MIN_WITHIN) -> str | None:
    """Classify stock pressure: zero, at/below min, or within `near_within` above min."""
    qty = int(item.qty_on_hand)
    minimum = max(0, int(item.min_stock))
    if qty <= 0:
        return "zero"
    if qty <= minimum:
        return "below_min"
    if qty <= minimum + max(0, near_within):
        return "near"
    return None


def _legacy_cthulu_data_dir() -> Path:
    """Pre-1.5 Synergy vault path (shared name with Cthulu OSS)."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "Cthulu"
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "cthulu"


def data_dir() -> Path:
    """Brand-specific vault directory (Synergy and Cthulu stay separate)."""
    try:
        from brand import get_brand

        brand = get_brand()
        win_name = brand.data_dirname_win
        posix_name = brand.data_dirname_posix
    except Exception:  # noqa: BLE001
        win_name, posix_name = "SynergyWarehouse", "synergy-warehouse"

    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        path = base / win_name
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        path = base / posix_name
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def maybe_migrate_synergy_vault_from_legacy() -> bool:
    """One-time copy of legacy %LOCALAPPDATA%/Cthulu vault into SynergyWarehouse.

    Leaves the old folder intact. Only runs for the Synergy brand when the new
    vault has no database yet and the legacy vault has one.
    """
    try:
        from brand import get_brand

        if get_brand().id != "synergy":
            return False
    except Exception:  # noqa: BLE001
        return False

    dest = data_dir()
    dest_db = dest / "warehouse.db.enc"
    if dest_db.exists() and dest_db.stat().st_size > 0:
        return False

    src = _legacy_cthulu_data_dir()
    src_db = src / "warehouse.db.enc"
    if not src_db.exists() or src_db.stat().st_size <= 0:
        return False

    # Copy DB + salt + attachments tree
    shutil.copy2(src_db, dest_db)
    src_salt = src / ".machine_salt"
    if src_salt.exists():
        shutil.copy2(src_salt, dest / ".machine_salt")
    src_att = src / "attachments"
    if src_att.is_dir():
        dest_att = dest / "attachments"
        if dest_att.exists():
            shutil.rmtree(dest_att, ignore_errors=True)
        shutil.copytree(src_att, dest_att)
    marker = dest / ".migrated_from_legacy_cthulu"
    try:
        marker.write_text(
            f"copied from {src}\n",
            encoding="utf-8",
        )
    except OSError:
        pass
    return True


def attachments_dir() -> Path:
    path = data_dir() / "attachments"
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def _safe_invoice_folder(invoice_no: str) -> str:
    """Filesystem-safe folder name derived from invoice number."""
    cleaned = re.sub(r"[^\w.\-]+", "_", invoice_no.strip(), flags=re.UNICODE)
    cleaned = cleaned.strip("._") or "invoice"
    return cleaned[:80]


def default_db_path() -> Path:
    return data_dir() / "warehouse.db.enc"


def _salt_path() -> Path:
    return data_dir() / ".machine_salt"


def _load_or_create_salt() -> bytes:
    path = _salt_path()
    if path.exists():
        return path.read_bytes()
    salt = os.urandom(16)
    path.write_bytes(salt)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return salt


def _derive_key() -> bytes:
    salt = _load_or_create_salt()
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=200_000,
    )
    return kdf.derive(_APP_SECRET)


def _encrypt_bytes(plain: bytes) -> bytes:
    key = _derive_key()
    nonce = os.urandom(12)
    token = AESGCM(key).encrypt(nonce, plain, None)
    return b"CTH1" + nonce + token


def _decrypt_bytes(blob: bytes) -> bytes:
    if not blob.startswith(b"CTH1"):
        raise InventoryError("Warehouse database is not a valid encrypted vault file.")
    key = _derive_key()
    nonce = blob[4:16]
    token = blob[16:]
    try:
        return AESGCM(key).decrypt(nonce, token, None)
    except Exception as exc:  # noqa: BLE001
        raise InventoryError(
            "Cannot decrypt warehouse database (wrong machine key or corrupted file)."
        ) from exc


def _as_float(value, field: str) -> float:
    if value is None or value == "":
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise InventoryError(f"Invalid {field} value: {value!r}") from exc


def _as_int(value, field: str) -> int:
    if value is None or value == "":
        return 0
    try:
        return int(float(value))
    except (TypeError, ValueError) as exc:
        raise InventoryError(f"Invalid {field} value: {value!r}") from exc


def _cell(row: tuple, idx: int):
    if idx >= len(row):
        return None
    return row[idx]


from store_ext import StoreExtMixin, ensure_extended_schema  # noqa: E402


class WarehouseStore(StoreExtMixin):
    """AES-GCM encrypted SQLite warehouse (or plain SQLite for LAN host mode)."""

    def __init__(self, path: Path | None = None, *, plain: bool = False):
        self.path = Path(path) if path else default_db_path()
        self.plain = plain
        self._conn: sqlite3.Connection | None = None
        self._temp_db: Path | None = None

    @property
    def is_open(self) -> bool:
        return self._conn is not None

    def open(self) -> None:
        if self._conn is not None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.plain:
            # LAN host mode — concurrent-safe-ish single writer via SQLite file
            self._temp_db = None
            self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._ensure_schema()
            self._conn.commit()
            return

        fd, temp_name = tempfile.mkstemp(prefix="cthulu_", suffix=".db", dir=str(data_dir()))
        os.close(fd)
        temp = Path(temp_name)
        try:
            os.chmod(temp, 0o600)
        except OSError:
            pass

        if self.path.exists() and self.path.stat().st_size > 0:
            plain = _decrypt_bytes(self.path.read_bytes())
            temp.write_bytes(plain)
        else:
            # empty db file
            if temp.exists():
                temp.unlink(missing_ok=True)
            # sqlite will create on connect
            pass

        self._temp_db = temp
        self._conn = sqlite3.connect(str(temp))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._ensure_schema()
        self._persist()

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._persist()
                self._conn.close()
            except Exception:  # noqa: BLE001
                pass
        self._conn = None
        if self._temp_db is not None:
            try:
                self._temp_db.unlink(missing_ok=True)
            except OSError:
                pass
        self._temp_db = None

    def _persist(self) -> None:
        if self._conn is None:
            return
        self._conn.commit()
        if self.plain:
            try:
                self._conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
            except sqlite3.Error:
                pass
            return
        if self._temp_db is None:
            return
        # Checkpoint so the file bytes are complete
        self._conn.execute("PRAGMA wal_checkpoint(FULL)")
        self._conn.commit()
        # Ensure no WAL sidecar left unread — reopen dump via backup API
        plain = self._dump_db_bytes()
        blob = _encrypt_bytes(plain)
        tmp = self.path.with_suffix(".enc.tmp")
        tmp.write_bytes(blob)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(self.path)

    def _dump_db_bytes(self) -> bytes:
        assert self._conn is not None
        # Prefer serialize when available
        serialize = getattr(self._conn, "serialize", None)
        if callable(serialize):
            data = serialize()
            if data:
                return data
        # Fallback: vacuum into a memory copy via backup
        mem = sqlite3.connect(":memory:")
        self._conn.backup(mem)
        raw = mem.serialize() if hasattr(mem, "serialize") else None
        if raw:
            mem.close()
            return raw
        # Last resort: read temp file after checkpoint
        self._conn.commit()
        return self._temp_db.read_bytes()  # type: ignore[union-attr]

    def _ensure_schema(self) -> None:
        assert self._conn is not None
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS items (
                sys_sku TEXT PRIMARY KEY,
                sku TEXT NOT NULL,
                sku_alt TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                description_ar TEXT NOT NULL DEFAULT '',
                location TEXT NOT NULL DEFAULT '',
                item_type TEXT NOT NULL DEFAULT '',
                qty_on_hand INTEGER NOT NULL DEFAULT 0,
                cost REAL NOT NULL DEFAULT 0,
                selling_price REAL NOT NULL DEFAULT 0,
                min_stock INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_items_sku ON items(sku);
            CREATE INDEX IF NOT EXISTS idx_items_sku_alt ON items(sku_alt);
            CREATE INDEX IF NOT EXISTS idx_items_location ON items(location);
            CREATE TABLE IF NOT EXISTS movements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                sys_sku TEXT NOT NULL,
                sku TEXT NOT NULL,
                direction TEXT NOT NULL,
                reason TEXT NOT NULL,
                qty INTEGER NOT NULL,
                qty_before INTEGER NOT NULL,
                qty_after INTEGER NOT NULL,
                location TEXT NOT NULL DEFAULT '',
                invoice_no TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                FOREIGN KEY(sys_sku) REFERENCES items(sys_sku)
            );
            CREATE INDEX IF NOT EXISTS idx_mov_sku ON movements(sku);
            CREATE INDEX IF NOT EXISTS idx_mov_sys ON movements(sys_sku);
            CREATE INDEX IF NOT EXISTS idx_mov_invoice ON movements(invoice_no);
            CREATE TABLE IF NOT EXISTS invoices (
                invoice_no TEXT PRIMARY KEY,
                supplier TEXT NOT NULL DEFAULT '',
                invoice_date TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                attachment_name TEXT NOT NULL DEFAULT '',
                attachment_rel TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_inv_supplier ON invoices(supplier);
            CREATE INDEX IF NOT EXISTS idx_inv_date ON invoices(invoice_date);
            """
        )
        ensure_extended_schema(self._conn)
        self._set_meta("schema_version", SCHEMA_VERSION)
        self._conn.commit()

    def _set_meta(self, key: str, value: str) -> None:
        assert self._conn is not None
        self._conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    def get_meta(self, key: str, default: str = "") -> str:
        assert self._conn is not None
        row = self._conn.execute(
            "SELECT value FROM meta WHERE key=?", (key,)
        ).fetchone()
        return str(row["value"]) if row else default

    def set_meta(self, key: str, value: str) -> None:
        self._set_meta(key, value)
        self._persist()

    def item_count(self) -> int:
        assert self._conn is not None
        row = self._conn.execute("SELECT COUNT(*) AS c FROM items").fetchone()
        return int(row["c"])

    def needs_seed(self) -> bool:
        return self.item_count() == 0 and not self.get_meta("seed_imported_at")

    def _row_to_item(self, row: sqlite3.Row) -> Item:
        sys_sku = str(row["sys_sku"])
        keys = row.keys()
        return Item(
            sys_sku=sys_sku,
            sku=str(row["sku"] or ""),
            sku_alt=str(row["sku_alt"] or ""),
            description=str(row["description"] or ""),
            description_ar=str(row["description_ar"] or ""),
            cost=float(row["cost"] or 0),
            selling_price=float(row["selling_price"] or 0),
            qty_on_hand=int(row["qty_on_hand"] or 0),
            location=str(row["location"] or ""),
            item_type=str(row["item_type"] or ""),
            min_stock=int(row["min_stock"] or 0),
            row=abs(hash(sys_sku)) % (10**9),
            category_id=(
                int(row["category_id"])
                if "category_id" in keys and row["category_id"] is not None
                else None
            ),
            supplier_id=(
                int(row["supplier_id"])
                if "supplier_id" in keys and row["supplier_id"] is not None
                else None
            ),
            track_mode=str(row["track_mode"] or "none") if "track_mode" in keys else "none",
        )

    def list_all(self) -> list[Item]:
        assert self._conn is not None
        rows = self._conn.execute(
            "SELECT * FROM items ORDER BY sku COLLATE NOCASE"
        ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def list_by_location(self, location: str) -> list[Item]:
        assert self._conn is not None
        target = location.strip()
        if not target:
            return []
        rows = self._conn.execute(
            "SELECT * FROM items WHERE lower(location)=lower(?) ORDER BY sku COLLATE NOCASE",
            (target,),
        ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def list_locations(self) -> list[tuple[str, int]]:
        assert self._conn is not None
        rows = self._conn.execute(
            "SELECT location, COUNT(*) AS c FROM items "
            "WHERE location IS NOT NULL AND trim(location) != '' "
            "GROUP BY location ORDER BY location COLLATE NOCASE"
        ).fetchall()
        return [(str(r["location"]), int(r["c"])) for r in rows]

    def list_location_stock(self) -> list[LocationStockBreakdown]:
        assert self._conn is not None
        rows = self._conn.execute(
            "SELECT "
            "CASE WHEN location IS NULL OR trim(location) = '' THEN '(no location)' "
            "ELSE location END AS loc, "
            "COUNT(*) AS skus, "
            "COALESCE(SUM(qty_on_hand), 0) AS qty "
            "FROM items "
            "GROUP BY loc "
            "ORDER BY qty DESC, loc COLLATE NOCASE"
        ).fetchall()
        return [
            LocationStockBreakdown(
                location=str(r["loc"]),
                sku_count=int(r["skus"]),
                qty=int(r["qty"]),
            )
            for r in rows
        ]

    def list_stock_alerts(self, *, near_within: int = NEAR_MIN_WITHIN) -> list[StockAlert]:
        """Items at zero, at/below minimum, or within `near_within` units above minimum."""
        alerts: list[StockAlert] = []
        order = {"zero": 0, "below_min": 1, "near": 2}
        for item in self.list_all():
            level = stock_alert_level(item, near_within=near_within)
            if not level:
                continue
            alerts.append(
                StockAlert(
                    item=item,
                    level=level,
                    gap=int(item.qty_on_hand) - max(0, int(item.min_stock)),
                )
            )
        alerts.sort(
            key=lambda a: (
                order.get(a.level, 9),
                a.item.qty_on_hand,
                a.item.sku.lower(),
            )
        )
        return alerts

    def find_by_code(self, code: str) -> Item | None:
        """Match scanner barcodes to Sys SKU (primary warehouse id)."""
        assert self._conn is not None
        target = code.strip()
        if not target:
            return None
        # Exact Sys SKU match (scanner target)
        rows = self._conn.execute(
            "SELECT * FROM items WHERE sys_sku = ?", (target,)
        ).fetchall()
        if len(rows) == 1:
            return self._row_to_item(rows[0])
        if len(rows) > 1:
            raise InventoryError(
                f"Ambiguous Sys SKU '{target}' matches {len(rows)} items."
            )
        # Case-insensitive fallback for numeric/text sys codes
        rows = self._conn.execute(
            "SELECT * FROM items WHERE lower(sys_sku) = lower(?)", (target,)
        ).fetchall()
        if len(rows) == 1:
            return self._row_to_item(rows[0])
        if len(rows) > 1:
            raise InventoryError(
                f"Ambiguous Sys SKU '{target}' matches {len(rows)} items."
            )
        return None

    def find_sku(self, sku: str) -> Item | None:
        return self.find_by_code(sku)

    def get_by_sys_sku(self, sys_sku: str) -> Item | None:
        assert self._conn is not None
        row = self._conn.execute(
            "SELECT * FROM items WHERE sys_sku=?", (sys_sku,)
        ).fetchone()
        return self._row_to_item(row) if row else None

    def add_item(
        self,
        *,
        sku: str,
        sys_sku: str = "",
        sku_alt: str = "",
        description: str = "",
        description_ar: str = "",
        location: str = "",
        item_type: str = "",
        qty_on_hand: int | str = 0,
        cost: float | str = 0,
        selling_price: float | str = 0,
        min_stock: int | str = 0,
        overwrite: bool = False,
        category_id: int | None = None,
        supplier_id: int | None = None,
        track_mode: str = "none",
    ) -> Item:
        """Create (or optionally overwrite) a single warehouse SKU."""
        assert self._conn is not None
        sku = str(sku or "").strip()
        if not sku:
            raise InventoryError("SKU 1 is required.")
        sys_sku = str(sys_sku or "").strip()
        if not sys_sku:
            sys_sku = hashlib.sha1(sku.encode("utf-8")).hexdigest()[:12]

        existing = self.get_by_sys_sku(sys_sku)
        if existing and not overwrite:
            raise InventoryError(
                f"Sys SKU '{sys_sku}' already exists. Choose another code or edit that item."
            )

        qty = _as_int(qty_on_hand, "qty")
        if qty < 0:
            raise InventoryError("Opening qty cannot be negative.")
        unit_cost = _as_float(cost, "cost")
        price = _as_float(selling_price, "selling_price")
        if unit_cost < 0 or price < 0:
            raise InventoryError("Cost and selling price cannot be negative.")
        min_qty = _as_int(min_stock, "min_stock")
        if min_qty < 0:
            raise InventoryError("Minimum stock cannot be negative.")
        mode = str(track_mode or "none").strip().lower() or "none"
        if mode not in ("none", "lot", "serial"):
            raise InventoryError("track_mode must be none, lot, or serial.")

        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._conn.execute(
            "INSERT INTO items(sys_sku, sku, sku_alt, description, description_ar, "
            "location, item_type, qty_on_hand, cost, selling_price, min_stock, updated_at, "
            "category_id, supplier_id, track_mode) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(sys_sku) DO UPDATE SET "
            "sku=excluded.sku, sku_alt=excluded.sku_alt, description=excluded.description, "
            "description_ar=excluded.description_ar, location=excluded.location, "
            "item_type=excluded.item_type, qty_on_hand=excluded.qty_on_hand, "
            "cost=excluded.cost, selling_price=excluded.selling_price, "
            "min_stock=excluded.min_stock, updated_at=excluded.updated_at, "
            "category_id=excluded.category_id, supplier_id=excluded.supplier_id, "
            "track_mode=excluded.track_mode",
            (
                sys_sku,
                sku,
                str(sku_alt or "").strip(),
                str(description or "").strip(),
                str(description_ar or "").strip(),
                str(location or "").strip(),
                str(item_type or "").strip(),
                qty,
                unit_cost,
                price,
                min_qty,
                now,
                category_id,
                supplier_id,
                mode,
            ),
        )
        self._persist()
        item = self.get_by_sys_sku(sys_sku)
        if item is None:
            raise InventoryError("Failed to save SKU.")
        return item

    def location_exists(self, location: str) -> bool:
        assert self._conn is not None
        target = location.strip()
        if not target:
            return False
        row = self._conn.execute(
            "SELECT 1 FROM items WHERE lower(location)=lower(?) LIMIT 1",
            (target,),
        ).fetchone()
        return row is not None

    def _rows_to_movements(self, rows) -> list[MovementRecord]:
        records: list[MovementRecord] = []
        for r in rows:
            keys = r.keys()
            records.append(
                MovementRecord(
                    timestamp=str(r["timestamp"]),
                    sku=str(r["sku"]),
                    direction=str(r["direction"]),
                    reason=str(r["reason"]),
                    qty=int(r["qty"]),
                    qty_before=int(r["qty_before"]),
                    qty_after=int(r["qty_after"]),
                    location=str(r["location"] or ""),
                    row=int(r["id"]),
                    sys_sku=str(r["sys_sku"]),
                    invoice_no=str(r["invoice_no"] or ""),
                    note=str(r["note"] or ""),
                    supplier=str(r["supplier"] or "") if "supplier" in keys else "",
                )
            )
        return records

    _MOV_SELECT = (
        "SELECT m.*, COALESCE(i.supplier, '') AS supplier "
        "FROM movements m "
        "LEFT JOIN invoices i ON i.invoice_no = m.invoice_no "
    )

    def list_movements(self, *, sys_sku: str | None = None, limit: int = 5000) -> list[MovementRecord]:
        assert self._conn is not None
        if sys_sku:
            rows = self._conn.execute(
                self._MOV_SELECT
                + "WHERE m.sys_sku=? ORDER BY m.id DESC LIMIT ?",
                (sys_sku, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                self._MOV_SELECT + "ORDER BY m.id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return self._rows_to_movements(rows)

    def list_movements_for_date(self, day: str) -> list[MovementRecord]:
        """Return movements for a calendar day (YYYY-MM-DD)."""
        assert self._conn is not None
        day = day.strip()
        if len(day) < 10:
            raise InventoryError("Date must be YYYY-MM-DD.")
        day = day[:10]
        rows = self._conn.execute(
            self._MOV_SELECT
            + "WHERE substr(m.timestamp, 1, 10) = ? ORDER BY m.id DESC",
            (day,),
        ).fetchall()
        return self._rows_to_movements(rows)

    def daily_summary(self, day: str) -> DailySummary:
        movs = self.list_movements_for_date(day)
        by_reason: dict[str, int] = {}
        in_qty = out_qty = in_count = out_count = 0
        for m in movs:
            by_reason[m.reason] = by_reason.get(m.reason, 0) + m.qty
            if m.direction.upper() == "IN":
                in_qty += m.qty
                in_count += 1
            else:
                out_qty += m.qty
                out_count += 1
        return DailySummary(
            date=day[:10],
            in_qty=in_qty,
            out_qty=out_qty,
            in_count=in_count,
            out_count=out_count,
            by_reason=by_reason,
        )

    def monthly_movement_totals(self, *, limit_months: int = 12) -> list[MonthTotals]:
        """Aggregate IN/OUT by calendar month (YYYY-MM), newest first."""
        assert self._conn is not None
        limit_months = max(1, min(int(limit_months), 36))
        rows = self._conn.execute(
            "SELECT substr(timestamp, 1, 7) AS month, "
            "COALESCE(SUM(CASE WHEN upper(direction)='IN' THEN qty ELSE 0 END), 0) AS in_qty, "
            "COALESCE(SUM(CASE WHEN upper(direction)='OUT' THEN qty ELSE 0 END), 0) AS out_qty, "
            "COALESCE(SUM(CASE WHEN upper(direction)='IN' THEN 1 ELSE 0 END), 0) AS in_count, "
            "COALESCE(SUM(CASE WHEN upper(direction)='OUT' THEN 1 ELSE 0 END), 0) AS out_count "
            "FROM movements "
            "WHERE timestamp IS NOT NULL AND length(timestamp) >= 7 "
            "GROUP BY substr(timestamp, 1, 7) "
            "ORDER BY month DESC "
            "LIMIT ?",
            (limit_months,),
        ).fetchall()
        return [
            MonthTotals(
                month=str(r["month"]),
                in_qty=int(r["in_qty"]),
                out_qty=int(r["out_qty"]),
                in_count=int(r["in_count"]),
                out_count=int(r["out_count"]),
            )
            for r in rows
        ]

    def sku_monthly_out(self, months: list[str]) -> dict[str, list[int]]:
        """OUT qty per sys_sku aligned to the given month keys (same order)."""
        assert self._conn is not None
        if not months:
            return {}
        placeholders = ",".join("?" for _ in months)
        rows = self._conn.execute(
            "SELECT sys_sku, substr(timestamp, 1, 7) AS month, "
            "COALESCE(SUM(qty), 0) AS out_qty "
            "FROM movements "
            "WHERE upper(direction)='OUT' "
            f"AND substr(timestamp, 1, 7) IN ({placeholders}) "
            "GROUP BY sys_sku, substr(timestamp, 1, 7)",
            tuple(months),
        ).fetchall()
        by_sku: dict[str, dict[str, int]] = {}
        for r in rows:
            sys_sku = str(r["sys_sku"])
            by_sku.setdefault(sys_sku, {})[str(r["month"])] = int(r["out_qty"])
        out: dict[str, list[int]] = {}
        for sys_sku, month_map in by_sku.items():
            out[sys_sku] = [int(month_map.get(m, 0)) for m in months]
        return out

    def trend_forecast(self) -> TrendForecast:
        """Next-month outlook from the last 2–3 complete calendar months."""
        assert self._conn is not None
        today = date.today()
        current_key = _month_key(today)

        # Build complete-month keys ending at previous month (exclude partial current)
        keys: list[str] = []
        y, m = _prev_month_key(today.year, today.month)
        for _ in range(12):
            keys.append(f"{y:04d}-{m:02d}")
            y, m = _prev_month_key(y, m)

        all_monthly = {
            t.month: t for t in self.monthly_movement_totals(limit_months=18)
        }
        # Complete months that actually have movement activity
        active_complete = [
            all_monthly[k]
            for k in keys
            if k in all_monthly and (all_monthly[k].in_qty + all_monthly[k].out_qty) > 0
        ]

        history = [
            all_monthly[k]
            for k in keys[:6]
            if k in all_monthly
        ]
        # Present oldest→newest for charts
        history = list(reversed(history))

        if len(active_complete) < 2:
            return TrendForecast(
                ready=False,
                message=(
                    "Not enough history yet — need at least 2 full months of "
                    "In/Out movements before a next-month forecast unlocks."
                ),
                months_used=[],
                pred_in=0.0,
                pred_out=0.0,
                pred_net=0.0,
                history=history,
                sku_rows=[],
            )

        window = active_complete[:3]  # newest-first from keys walk
        months_used = [t.month for t in window]
        n = float(len(window))
        pred_in = sum(t.in_qty for t in window) / n
        pred_out = sum(t.out_qty for t in window) / n
        pred_net = pred_in - pred_out

        # SKU outlook on the same month window (chronological for averages)
        months_chrono = list(reversed(months_used))
        out_by_sku = self.sku_monthly_out(months_chrono)
        items = {i.sys_sku: i for i in self.list_all()}
        sku_rows: list[SkuTrendRow] = []
        for sys_sku, series in out_by_sku.items():
            avg_out = sum(series) / float(len(months_chrono))
            if avg_out <= 0:
                continue
            item = items.get(sys_sku)
            if item is None:
                continue
            cover = item.qty_on_hand / avg_out if avg_out > 0 else None
            if cover is None:
                risk = "ok"
            elif cover < 1:
                risk = "high"
            elif cover < 2:
                risk = "watch"
            else:
                risk = "ok"
            sku_rows.append(
                SkuTrendRow(
                    sys_sku=item.sys_sku,
                    sku=item.sku,
                    description=item.description,
                    on_hand=item.qty_on_hand,
                    avg_monthly_out=round(avg_out, 1),
                    pred_out_next_month=round(avg_out, 1),
                    months_cover=round(cover, 1) if cover is not None else None,
                    risk=risk,
                )
            )

        risk_rank = {"high": 0, "watch": 1, "ok": 2}
        sku_rows.sort(
            key=lambda r: (risk_rank.get(r.risk, 9), -r.avg_monthly_out, r.sku.lower())
        )
        sku_rows = sku_rows[:50]

        return TrendForecast(
            ready=True,
            message="",
            months_used=list(reversed(months_used)),  # oldest→newest for display
            pred_in=round(pred_in, 1),
            pred_out=round(pred_out, 1),
            pred_net=round(pred_net, 1),
            history=history,
            sku_rows=sku_rows,
        )

    def export_trend_forecast(self, path: Path) -> Path:
        """Write Outlook + Monthly History + SKU Forecast workbook."""
        from openpyxl import Workbook
        from openpyxl.styles import Font

        path = Path(path)
        forecast = self.trend_forecast()
        wb = Workbook()

        wo = wb.active
        wo.title = "Outlook"
        try:
            from brand import get_brand

            title = f"{get_brand().app_title} — trend outlook"
        except Exception:  # noqa: BLE001
            title = "Warehouse — trend outlook"
        wo.append([title])
        wo["A1"].font = Font(bold=True, size=14)
        wo.append(["Ready", "Yes" if forecast.ready else "No"])
        wo.append(["Months used", ", ".join(forecast.months_used) or "—"])
        if forecast.message:
            wo.append(["Note", forecast.message])
        wo.append([])
        wo.append(["Metric", "Predicted next month"])
        wo["A6"].font = Font(bold=True)
        wo["B6"].font = Font(bold=True)
        wo.append(["IN quantity", forecast.pred_in])
        wo.append(["OUT quantity", forecast.pred_out])
        wo.append(["Net (IN − OUT)", forecast.pred_net])

        wh = wb.create_sheet("Monthly History")
        wh.append(["Month", "IN qty", "OUT qty", "Net", "IN events", "OUT events"])
        for cell in wh[1]:
            cell.font = Font(bold=True)
        for m in forecast.history:
            wh.append([m.month, m.in_qty, m.out_qty, m.net, m.in_count, m.out_count])

        ws = wb.create_sheet("SKU Forecast")
        ws.append(
            [
                "Sys SKU",
                "SKU",
                "Description",
                "On hand",
                "Avg OUT / month",
                "Predicted OUT next month",
                "Months cover",
                "Risk",
            ]
        )
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in forecast.sku_rows:
            ws.append(
                [
                    row.sys_sku,
                    row.sku,
                    row.description,
                    row.on_hand,
                    row.avg_monthly_out,
                    row.pred_out_next_month,
                    row.months_cover if row.months_cover is not None else "",
                    row.risk.upper(),
                ]
            )

        path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(path)
        return path

    def export_daily_report(self, path: Path, day: str) -> Path:
        """Write an Excel report: summary + that day's movements + low-stock snapshot."""
        from openpyxl import Workbook
        from openpyxl.styles import Font

        path = Path(path)
        day = day.strip()[:10]
        summary = self.daily_summary(day)
        movs = self.list_movements_for_date(day)
        items = self.list_all()
        low = [i for i in items if i.qty_on_hand <= i.min_stock]

        wb = Workbook()
        ws = wb.active
        ws.title = "Daily Summary"
        try:
            from brand import get_brand

            title = f"{get_brand().app_title} — daily stock report"
        except Exception:  # noqa: BLE001
            title = "Warehouse — daily stock report"
        ws.append([title])
        ws["A1"].font = Font(bold=True, size=14)
        ws.append(["Date", summary.date])
        ws.append([])
        ws.append(["Metric", "Value"])
        ws["A4"].font = Font(bold=True)
        ws["B4"].font = Font(bold=True)
        ws.append(["IN events", summary.in_count])
        ws.append(["IN quantity", summary.in_qty])
        ws.append(["OUT events", summary.out_count])
        ws.append(["OUT quantity", summary.out_qty])
        ws.append(["Net quantity (IN − OUT)", summary.in_qty - summary.out_qty])
        ws.append([])
        ws.append(["Reason", "Quantity"])
        ws["A11"].font = Font(bold=True)
        for reason, qty in sorted(summary.by_reason.items()):
            ws.append([reason, qty])

        wm = wb.create_sheet("Movements")
        wm.append(
            [
                "Timestamp",
                "Sys SKU",
                "SKU",
                "Direction",
                "Reason",
                "Qty",
                "Before",
                "After",
                "Location",
                "Invoice",
                "Supplier",
            ]
        )
        for cell in wm[1]:
            cell.font = Font(bold=True)
        for m in movs:
            wm.append(
                [
                    m.timestamp,
                    m.sys_sku,
                    m.sku,
                    m.direction,
                    m.reason,
                    m.qty,
                    m.qty_before,
                    m.qty_after,
                    m.location,
                    m.invoice_no,
                    m.supplier,
                ]
            )

        wl = wb.create_sheet("Low Stock")
        wl.append(
            ["Sys SKU", "SKU", "Description", "On hand", "Min stock", "Location", "Type"]
        )
        for cell in wl[1]:
            cell.font = Font(bold=True)
        for i in low:
            wl.append(
                [
                    i.sys_sku,
                    i.sku,
                    i.description,
                    i.qty_on_hand,
                    i.min_stock,
                    i.location,
                    i.item_type,
                ]
            )

        ws2 = wb.create_sheet("Stock Snapshot")
        ws2.append(
            [
                "Sys SKU",
                "SKU",
                "Description",
                "On hand",
                "Location",
                "Type",
                "Cost",
                "Selling",
            ]
        )
        for cell in ws2[1]:
            cell.font = Font(bold=True)
        for i in items:
            ws2.append(
                [
                    i.sys_sku,
                    i.sku,
                    i.description,
                    i.qty_on_hand,
                    i.location,
                    i.item_type,
                    i.cost,
                    i.selling_price,
                ]
            )

        path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(path)
        return path

    def export_inventory(self, path: Path) -> Path:
        """Export full stock list to Excel (seed-compatible headers for Sync)."""
        from openpyxl import Workbook
        from openpyxl.styles import Font

        path = Path(path)
        items = self.list_all()
        wb = Workbook()
        ws = wb.active
        ws.title = "Inventory"
        headers = [
            "Sys SKU",
            "SKU 1",
            "SKU 2",
            "Description (English)",
            "Description (Arabic)",
            "Location",
            "Type",
            "Opening Qty (Confirmed Sheet Qty)",
            "Unit Cost",
            "Selling Price (Incl.)",
            "Minimum Stock",
            "Alert",
        ]
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)

        for i in items:
            if i.qty_on_hand <= 0:
                alert = "ZERO"
            elif i.qty_on_hand <= i.min_stock:
                alert = "BELOW MIN"
            elif i.qty_on_hand <= i.min_stock + NEAR_MIN_WITHIN:
                alert = "NEAR MIN"
            else:
                alert = ""
            ws.append(
                [
                    i.sys_sku,
                    i.sku,
                    i.sku_alt,
                    i.description,
                    i.description_ar,
                    i.location,
                    i.item_type,
                    i.qty_on_hand,
                    i.cost,
                    i.selling_price,
                    i.min_stock,
                    alert,
                ]
            )

        # Low-stock sheet for a quick filter view
        wl = wb.create_sheet("Low Stock")
        wl.append(
            [
                "Sys SKU",
                "SKU 1",
                "Description (English)",
                "On hand",
                "Minimum Stock",
                "Location",
                "Type",
                "Alert",
            ]
        )
        for cell in wl[1]:
            cell.font = Font(bold=True)
        for i in items:
            if i.qty_on_hand > i.min_stock + NEAR_MIN_WITHIN:
                continue
            if i.qty_on_hand <= 0:
                alert = "ZERO"
            elif i.qty_on_hand <= i.min_stock:
                alert = "BELOW MIN"
            else:
                alert = "NEAR MIN"
            wl.append(
                [
                    i.sys_sku,
                    i.sku,
                    i.description,
                    i.qty_on_hand,
                    i.min_stock,
                    i.location,
                    i.item_type,
                    alert,
                ]
            )

        path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(path)
        return path

    def backup_vault(self, dest: Path) -> Path:
        """Persist then copy the live vault into a timestamped zip at/under dest."""
        if self._conn is None:
            raise InventoryError("Warehouse is not open.")
        dest = Path(dest)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        if dest.suffix.lower() == ".zip":
            zip_path = dest
            zip_path.parent.mkdir(parents=True, exist_ok=True)
        else:
            dest.mkdir(parents=True, exist_ok=True)
            zip_path = dest / f"vault-backup-{stamp}.zip"

        # Record meta before the file copy so the backup includes the stamp.
        self._set_meta("last_backup_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        self._set_meta("last_backup_path", str(zip_path))
        self._persist()
        if self.plain and self._conn is not None:
            try:
                self._conn.execute("PRAGMA wal_checkpoint(FULL)")
                self._conn.commit()
            except sqlite3.Error:
                pass

        members: list[tuple[Path, str]] = []
        if not self.path.exists():
            raise InventoryError(f"Vault file missing: {self.path}")
        members.append((self.path, self.path.name))
        if self.plain:
            for suffix in ("-wal", "-shm"):
                side = Path(str(self.path) + suffix)
                if side.exists() and side.stat().st_size > 0:
                    members.append((side, side.name))
        else:
            salt = _salt_path()
            if salt.exists():
                members.append((salt, salt.name))

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for src, arc in members:
                zf.write(src, arcname=arc)
        return zip_path

    def restore_vault(self, src: Path) -> None:
        """Close the store, replace vault files from a backup folder/zip, then reopen."""
        src = Path(src)
        if not src.exists():
            raise InventoryError(f"Backup not found: {src}")

        extract_dir: Path | None = None
        try:
            if src.is_file() and src.suffix.lower() == ".zip":
                extract_dir = Path(tempfile.mkdtemp(prefix="cthulu_restore_"))
                with zipfile.ZipFile(src, "r") as zf:
                    zf.extractall(extract_dir)
                root = extract_dir
            elif src.is_dir():
                root = src
            else:
                raise InventoryError("Backup must be a .zip file or a folder.")

            vault_name = self.path.name
            candidates = list(root.rglob(vault_name))
            if not candidates:
                # Fall back to any .enc / .db vault-looking file
                candidates = [
                    p
                    for p in root.rglob("*")
                    if p.is_file()
                    and p.name
                    in ("warehouse.db.enc", "warehouse-lan.db", vault_name)
                ]
            if not candidates:
                raise InventoryError(
                    f"No vault file named {vault_name!r} found in backup."
                )
            vault_src = candidates[0]

            was_open = self._conn is not None
            if was_open:
                # Close without persisting over the files we are about to replace
                if self._conn is not None:
                    try:
                        self._conn.close()
                    except Exception:  # noqa: BLE001
                        pass
                self._conn = None
                if self._temp_db is not None:
                    try:
                        self._temp_db.unlink(missing_ok=True)
                    except OSError:
                        pass
                self._temp_db = None

            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Remove live sidecars before overwrite
            for suffix in ("-wal", "-shm"):
                side = Path(str(self.path) + suffix)
                try:
                    side.unlink(missing_ok=True)
                except OSError:
                    pass
            shutil.copy2(vault_src, self.path)
            if self.plain:
                for suffix in ("-wal", "-shm"):
                    side_name = vault_src.name + suffix
                    side_src = vault_src.parent / side_name
                    if side_src.exists():
                        shutil.copy2(side_src, Path(str(self.path) + suffix))
            else:
                salt_dst = _salt_path()
                salt_src = vault_src.parent / salt_dst.name
                if not salt_src.exists():
                    found = list(root.rglob(salt_dst.name))
                    salt_src = found[0] if found else salt_src
                if salt_src.exists():
                    salt_dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(salt_src, salt_dst)

            if was_open:
                self.open()
        finally:
            if extract_dir is not None:
                shutil.rmtree(extract_dir, ignore_errors=True)

    def dashboard_stats(self) -> DashboardStats:
        assert self._conn is not None
        items = self._conn.execute(
            "SELECT COUNT(*) AS c, "
            "COALESCE(SUM(qty_on_hand),0) AS qty, "
            "COALESCE(SUM(qty_on_hand * cost),0) AS value, "
            "COALESCE(SUM(CASE WHEN qty_on_hand <= min_stock THEN 1 ELSE 0 END),0) AS low "
            "FROM items"
        ).fetchone()
        mov = self._conn.execute("SELECT COUNT(*) AS c FROM movements").fetchone()
        locs = self._conn.execute(
            "SELECT COUNT(DISTINCT location) AS c FROM items "
            "WHERE location IS NOT NULL AND trim(location) != ''"
        ).fetchone()
        return DashboardStats(
            item_count=int(items["c"]),
            total_qty=int(items["qty"]),
            inventory_value=float(items["value"]),
            movement_count=int(mov["c"]),
            low_stock_count=int(items["low"]),
            location_count=int(locs["c"]),
        )

    def dashboard_overview(
        self, *, period: str = "today", day: str | None = None
    ) -> DashboardOverview:
        """Warehouse overview: KPIs + movement breakdown by reason/location."""
        assert self._conn is not None
        today = datetime.now().strftime("%Y-%m-%d")
        period_key = str(period or "today").lower().strip()
        stats = self.dashboard_stats()

        where = ""
        params: tuple = ()
        if period_key == "all":
            period = "all"
            day = (day or today)[:10]
        else:
            raw_day = (day or today).strip()[:10]
            try:
                parsed = datetime.strptime(raw_day, "%Y-%m-%d").date()
            except ValueError as exc:
                raise InventoryError("Date must be YYYY-MM-DD.") from exc
            day = parsed.isoformat()
            period = "today" if day == today else "day"
            where = "WHERE substr(timestamp, 1, 10) = ?"
            params = (day,)

        money_where = "WHERE substr(m.timestamp, 1, 10) = ?" if where else ""

        totals = self._conn.execute(
            f"SELECT "
            f"COALESCE(SUM(CASE WHEN upper(direction)='IN' THEN qty ELSE 0 END),0) AS in_qty, "
            f"COALESCE(SUM(CASE WHEN upper(direction)='OUT' THEN qty ELSE 0 END),0) AS out_qty, "
            f"COALESCE(SUM(CASE WHEN upper(direction)='IN' THEN 1 ELSE 0 END),0) AS in_count, "
            f"COALESCE(SUM(CASE WHEN upper(direction)='OUT' THEN 1 ELSE 0 END),0) AS out_count "
            f"FROM movements {where}",
            params,
        ).fetchone()

        money = self._conn.execute(
            f"SELECT "
            f"COALESCE(SUM(CASE WHEN upper(m.direction)='IN' "
            f"THEN m.qty * COALESCE(i.cost, 0) ELSE 0 END),0) AS receive_spend, "
            f"COALESCE(SUM(CASE WHEN upper(m.direction)='OUT' "
            f"THEN m.qty * COALESCE(i.cost, 0) ELSE 0 END),0) AS issued_cost "
            f"FROM movements m LEFT JOIN items i ON i.sys_sku = m.sys_sku {money_where}",
            params,
        ).fetchone()

        reason_rows = self._conn.execute(
            f"SELECT reason, direction, "
            f"COALESCE(SUM(qty),0) AS qty, COUNT(*) AS events "
            f"FROM movements {where} "
            f"GROUP BY reason, direction "
            f"ORDER BY qty DESC, reason COLLATE NOCASE",
            params,
        ).fetchall()
        reasons = [
            ReasonBreakdown(
                reason=str(r["reason"] or "—"),
                direction=str(r["direction"] or "").upper(),
                qty=int(r["qty"]),
                events=int(r["events"]),
            )
            for r in reason_rows
        ]

        loc_rows = self._conn.execute(
            f"SELECT "
            f"CASE WHEN location IS NULL OR trim(location) = '' THEN '(no location)' "
            f"ELSE location END AS loc, "
            f"COALESCE(SUM(CASE WHEN upper(direction)='IN' THEN qty ELSE 0 END),0) AS in_qty, "
            f"COALESCE(SUM(CASE WHEN upper(direction)='OUT' THEN qty ELSE 0 END),0) AS out_qty, "
            f"COUNT(*) AS events "
            f"FROM movements {where} "
            f"GROUP BY loc "
            f"ORDER BY (in_qty + out_qty) DESC, loc COLLATE NOCASE",
            params,
        ).fetchall()
        locations_moved = [
            LocationMoveBreakdown(
                location=str(r["loc"]),
                in_qty=int(r["in_qty"]),
                out_qty=int(r["out_qty"]),
                events=int(r["events"]),
            )
            for r in loc_rows
        ]

        recent_limit = 12
        if period == "all":
            recent = self.list_movements(limit=recent_limit)
        else:
            recent = self.list_movements_for_date(day)[:recent_limit]

        sell_row = self._conn.execute(
            "SELECT COALESCE(SUM(qty_on_hand * selling_price), 0) AS sell_value FROM items"
        ).fetchone()
        alerts = self.list_stock_alerts()
        zero_count = sum(1 for a in alerts if a.level == "zero")
        below_count = sum(1 for a in alerts if a.level == "below_min")
        near_count = sum(1 for a in alerts if a.level == "near")

        return DashboardOverview(
            stats=stats,
            period=period,
            day=day,
            in_qty=int(totals["in_qty"]),
            out_qty=int(totals["out_qty"]),
            in_count=int(totals["in_count"]),
            out_count=int(totals["out_count"]),
            reasons=reasons,
            locations_moved=locations_moved,
            locations_stock=self.list_location_stock(),
            recent=recent,
            stock_alerts=alerts,
            inventory_sell_value=float(sell_row["sell_value"]),
            zero_count=zero_count,
            below_min_count=below_count,
            near_min_count=near_count,
            receive_spend=float(money["receive_spend"] or 0),
            issued_cost=float(money["issued_cost"] or 0),
        )

    def sync_master_from_workbook(self, path: Path) -> int:
        """Refresh sheet master fields (descriptions, prices, min stock, etc.) without wiping qty/history."""
        path = Path(path)
        if not path.exists():
            raise InventoryError(f"Seed workbook not found: {path}")
        try:
            wb = load_workbook(path, read_only=True, data_only=True)
        except Exception as exc:  # noqa: BLE001
            raise InventoryError(f"Failed to open seed workbook: {exc}") from exc

        try:
            ws = wb[wb.sheetnames[0]]
            rows = ws.iter_rows(values_only=True)
            header = next(rows, None)
            if not header:
                raise InventoryError("Seed workbook is empty.")
            headers = {
                str(h).strip().lower(): i
                for i, h in enumerate(header)
                if h is not None and str(h).strip()
            }

            def col(*names: str) -> int | None:
                for name in names:
                    if name.lower() in headers:
                        return headers[name.lower()]
                return None

            i_sys = col("sys sku", "sys_sku")
            i_sku = col("sku 1", "sku")
            i_alt = col("sku 2", "sku 2 ", "sku_alt")
            i_en = col("description (english)", "description")
            i_ar = col("description (arabic)", "description_ar")
            i_loc = col("location")
            i_type = col("type", "item_type")
            i_cost = col("unit cost", "cost")
            i_price = col("selling price (incl.)", "sellingprice", "selling price")
            i_min = col("minimum stock", "min_stock")
            if i_sku is None:
                raise InventoryError("Seed sheet is missing a SKU 1 column.")

            assert self._conn is not None
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            updated = 0
            inserted = 0
            for row in rows:
                if not row or all(c is None or str(c).strip() == "" for c in row):
                    continue
                sku = str(_cell(row, i_sku) or "").strip()
                if not sku:
                    continue
                sys_raw = _cell(row, i_sys) if i_sys is not None else None
                sys_sku = str(sys_raw).strip() if sys_raw is not None else ""
                if not sys_sku:
                    sys_sku = hashlib.sha1(sku.encode("utf-8")).hexdigest()[:12]
                sku_alt = str(_cell(row, i_alt) or "").strip() if i_alt is not None else ""
                desc = str(_cell(row, i_en) or "").strip() if i_en is not None else ""
                desc_ar = str(_cell(row, i_ar) or "").strip() if i_ar is not None else ""
                loc = str(_cell(row, i_loc) or "").strip() if i_loc is not None else ""
                typ = str(_cell(row, i_type) or "").strip() if i_type is not None else ""
                cost = _as_float(_cell(row, i_cost) if i_cost is not None else 0, "cost")
                price = _as_float(
                    _cell(row, i_price) if i_price is not None else 0, "selling_price"
                )
                min_stock = _as_int(
                    _cell(row, i_min) if i_min is not None else 0, "min_stock"
                )
                existing = self.get_by_sys_sku(sys_sku)
                if existing is None:
                    self.add_item(
                        sys_sku=sys_sku,
                        sku=sku,
                        sku_alt=sku_alt,
                        description=desc,
                        description_ar=desc_ar,
                        location=loc,
                        item_type=typ,
                        qty_on_hand=0,
                        cost=cost,
                        selling_price=price,
                        min_stock=min_stock,
                    )
                    inserted += 1
                else:
                    self._conn.execute(
                        "UPDATE items SET sku=?, sku_alt=?, description=?, description_ar=?, "
                        "location=?, item_type=?, cost=?, selling_price=?, min_stock=?, updated_at=? "
                        "WHERE sys_sku=?",
                        (
                            sku,
                            sku_alt,
                            desc,
                            desc_ar,
                            loc,
                            typ,
                            cost,
                            price,
                            min_stock,
                            now,
                            sys_sku,
                        ),
                    )
                    updated += 1
            self._set_meta("master_synced_at", now)
            self._set_meta("master_source", str(path.resolve()))
            self._persist()
            return updated + inserted
        finally:
            wb.close()

    def _row_to_invoice(self, row, *, receive_count: int = 0) -> InvoiceRecord:
        return InvoiceRecord(
            invoice_no=str(row["invoice_no"]),
            supplier=str(row["supplier"] or ""),
            invoice_date=str(row["invoice_date"] or ""),
            notes=str(row["notes"] or ""),
            attachment_name=str(row["attachment_name"] or ""),
            attachment_rel=str(row["attachment_rel"] or ""),
            updated_at=str(row["updated_at"] or ""),
            receive_count=receive_count,
        )

    def get_invoice(self, invoice_no: str) -> InvoiceRecord | None:
        assert self._conn is not None
        key = invoice_no.strip()
        if not key:
            return None
        row = self._conn.execute(
            "SELECT * FROM invoices WHERE invoice_no=?", (key,)
        ).fetchone()
        if not row:
            return None
        count_row = self._conn.execute(
            "SELECT COUNT(*) AS c FROM movements "
            "WHERE invoice_no=? AND upper(direction)='IN'",
            (key,),
        ).fetchone()
        return self._row_to_invoice(row, receive_count=int(count_row["c"] if count_row else 0))

    def list_invoices(self, query: str = "") -> list[InvoiceRecord]:
        assert self._conn is not None
        q = query.strip().lower()
        rows = self._conn.execute(
            "SELECT i.*, "
            "COALESCE(("
            "  SELECT COUNT(*) FROM movements m "
            "  WHERE m.invoice_no = i.invoice_no AND upper(m.direction)='IN'"
            "), 0) AS receive_count "
            "FROM invoices i "
            "ORDER BY i.updated_at DESC, i.invoice_no COLLATE NOCASE"
        ).fetchall()
        out: list[InvoiceRecord] = []
        for row in rows:
            inv = self._row_to_invoice(row, receive_count=int(row["receive_count"] or 0))
            if not q:
                out.append(inv)
                continue
            blob = " ".join(
                [
                    inv.invoice_no,
                    inv.supplier,
                    inv.invoice_date,
                    inv.notes,
                    inv.attachment_name,
                ]
            ).lower()
            if q in blob:
                out.append(inv)
        return out

    def upsert_invoice(
        self,
        invoice_no: str,
        *,
        supplier: str = "",
        invoice_date: str = "",
        notes: str = "",
        keep_attachment: bool = True,
    ) -> InvoiceRecord:
        assert self._conn is not None
        key = invoice_no.strip()
        if not key:
            raise InventoryError("Invoice number is required.")
        date_text = str(invoice_date or "").strip()
        if date_text:
            try:
                datetime.strptime(date_text[:10], "%Y-%m-%d")
                date_text = date_text[:10]
            except ValueError as exc:
                raise InventoryError("Invoice date must be YYYY-MM-DD.") from exc
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        existing = self.get_invoice(key)
        attach_name = existing.attachment_name if existing and keep_attachment else ""
        attach_rel = existing.attachment_rel if existing and keep_attachment else ""
        # Prefer newly provided fields; empty string clears unless we keep prior non-empty
        # when caller intentionally passes values (including blanks) we store them.
        self._conn.execute(
            "INSERT INTO invoices(invoice_no, supplier, invoice_date, notes, "
            "attachment_name, attachment_rel, updated_at) "
            "VALUES (?,?,?,?,?,?,?) "
            "ON CONFLICT(invoice_no) DO UPDATE SET "
            "supplier=excluded.supplier, "
            "invoice_date=excluded.invoice_date, "
            "notes=excluded.notes, "
            "attachment_name=excluded.attachment_name, "
            "attachment_rel=excluded.attachment_rel, "
            "updated_at=excluded.updated_at",
            (
                key,
                str(supplier or "").strip(),
                date_text,
                str(notes or "").strip(),
                attach_name,
                attach_rel,
                now,
            ),
        )
        self._persist()
        inv = self.get_invoice(key)
        if inv is None:
            raise InventoryError("Failed to save invoice.")
        return inv

    def invoice_attachment_path(self, invoice_no: str) -> Path | None:
        inv = self.get_invoice(invoice_no)
        if not inv or not inv.attachment_rel:
            return None
        path = data_dir() / inv.attachment_rel
        return path if path.is_file() else None

    def attach_invoice_file(self, invoice_no: str, source_path: Path | str) -> InvoiceRecord:
        assert self._conn is not None
        key = invoice_no.strip()
        if not key:
            raise InventoryError("Invoice number is required before attaching a file.")
        src = Path(source_path)
        if not src.is_file():
            raise InventoryError(f"Attachment not found: {src}")
        # Ensure invoice row exists
        if self.get_invoice(key) is None:
            self.upsert_invoice(key, invoice_date=datetime.now().strftime("%Y-%m-%d"))

        folder = attachments_dir() / "invoices" / _safe_invoice_folder(key)
        folder.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(folder, 0o700)
        except OSError:
            pass

        # Remove previous attachment files in this invoice folder
        for old in folder.iterdir():
            if old.is_file():
                try:
                    old.unlink()
                except OSError:
                    pass

        dest_name = src.name
        dest = folder / dest_name
        # Avoid clobbering if somehow same name collision mid-copy
        if dest.exists():
            stem, suf = dest.stem, dest.suffix
            dest = folder / f"{stem}_{datetime.now().strftime('%H%M%S')}{suf}"
            dest_name = dest.name
        shutil.copy2(src, dest)
        try:
            os.chmod(dest, 0o600)
        except OSError:
            pass

        rel = str(dest.relative_to(data_dir())).replace("\\", "/")
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._conn.execute(
            "UPDATE invoices SET attachment_name=?, attachment_rel=?, updated_at=? "
            "WHERE invoice_no=?",
            (dest_name, rel, now, key),
        )
        self._persist()
        inv = self.get_invoice(key)
        if inv is None:
            raise InventoryError("Failed to attach file to invoice.")
        return inv

    def clear_invoice_attachment(self, invoice_no: str) -> InvoiceRecord:
        assert self._conn is not None
        inv = self.get_invoice(invoice_no)
        if inv is None:
            raise InventoryError(f"Unknown invoice: {invoice_no}")
        if inv.attachment_rel:
            path = data_dir() / inv.attachment_rel
            try:
                if path.is_file():
                    path.unlink()
            except OSError:
                pass
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._conn.execute(
            "UPDATE invoices SET attachment_name='', attachment_rel='', updated_at=? "
            "WHERE invoice_no=?",
            (now, inv.invoice_no),
        )
        self._persist()
        updated = self.get_invoice(inv.invoice_no)
        if updated is None:
            raise InventoryError("Failed to clear attachment.")
        return updated

    def export_invoices_template(self, path: Path) -> Path:
        """Write a blank Excel template for invoice header import."""
        from openpyxl import Workbook
        from openpyxl.styles import Font

        path = Path(path)
        wb = Workbook()
        ws = wb.active
        ws.title = "Invoices"
        headers = ["Invoice No", "Supplier", "Invoice Date", "Notes"]
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        ws.append(["INV-1001", "Example Supplier", datetime.now().strftime("%Y-%m-%d"), "Sample note"])
        path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(path)
        return path

    def import_invoices_workbook(self, path: Path) -> tuple[int, int]:
        """Import invoice headers from Excel/CSV. Returns (created, updated)."""
        path = Path(path)
        if not path.exists():
            raise InventoryError(f"Invoice file not found: {path}")

        rows_data: list[tuple] = []
        suffix = path.suffix.lower()
        if suffix == ".csv":
            with path.open("r", encoding="utf-8-sig", newline="") as fh:
                reader = csv.reader(fh)
                for row in reader:
                    rows_data.append(tuple(row))
        elif suffix in (".xlsx", ".xlsm"):
            try:
                wb = load_workbook(path, read_only=True, data_only=True)
            except Exception as exc:  # noqa: BLE001
                raise InventoryError(f"Failed to open invoice workbook: {exc}") from exc
            try:
                ws = wb[wb.sheetnames[0]]
                rows_data = [tuple(r) for r in ws.iter_rows(values_only=True)]
            finally:
                wb.close()
        else:
            raise InventoryError("Invoice import supports .xlsx or .csv files.")

        if not rows_data:
            raise InventoryError("Invoice file is empty.")
        header = rows_data[0]
        headers = {
            str(h).strip().lower(): i
            for i, h in enumerate(header)
            if h is not None and str(h).strip()
        }

        def col(*names: str) -> int | None:
            for name in names:
                if name.lower() in headers:
                    return headers[name.lower()]
            return None

        i_no = col("invoice no", "invoice number", "invoice", "invoice_no")
        i_sup = col("supplier", "vendor")
        i_date = col("invoice date", "date", "invoice_date")
        i_notes = col("notes", "note", "remarks")
        if i_no is None:
            raise InventoryError("Invoice file is missing an Invoice No column.")

        created = updated = 0
        for row in rows_data[1:]:
            if not row or all(c is None or str(c).strip() == "" for c in row):
                continue
            inv_no = str(_cell(row, i_no) or "").strip()
            if not inv_no:
                continue
            supplier = str(_cell(row, i_sup) or "").strip() if i_sup is not None else ""
            raw_date = _cell(row, i_date) if i_date is not None else ""
            if hasattr(raw_date, "strftime"):
                invoice_date = raw_date.strftime("%Y-%m-%d")  # type: ignore[union-attr]
            else:
                invoice_date = str(raw_date or "").strip()[:10]
            notes = str(_cell(row, i_notes) or "").strip() if i_notes is not None else ""
            existed = self.get_invoice(inv_no) is not None
            self.upsert_invoice(
                inv_no,
                supplier=supplier,
                invoice_date=invoice_date,
                notes=notes,
                keep_attachment=True,
            )
            if existed:
                updated += 1
            else:
                created += 1
        return created, updated

    def adjust_qty(
        self,
        sku: str,
        direction: Direction,
        reason: Reason,
        qty: int,
        *,
        invoice_no: str = "",
        note: str = "",
        supplier: str = "",
        invoice_date: str = "",
        invoice_notes: str = "",
        attachment_path: str | Path | None = None,
    ) -> MovementResult:
        if qty <= 0:
            raise InventoryError("Quantity must be a positive whole number.")
        if direction == "IN" and reason != "Receiving":
            raise InventoryError("IN movements must use reason Receiving.")
        if direction == "OUT" and reason not in ("Selling", "Workshop", "Garage"):
            raise InventoryError("OUT reason must be Selling, Workshop, or Garage.")
        if direction == "IN" and not str(invoice_no).strip():
            raise InventoryError("Invoice number is required for receiving.")

        # Accept Sys SKU (scanner) — also allow lookup by already-resolved item codes
        item = self.find_by_code(sku) or self.get_by_sys_sku(sku)
        if item is None:
            # Legacy callers may pass SKU 1 after resolving the item themselves
            row = self._conn.execute(
                "SELECT * FROM items WHERE sku = ? LIMIT 1", (sku.strip(),)
            ).fetchone()
            item = self._row_to_item(row) if row else None
        if item is None:
            raise InventoryError(f"Unknown Sys SKU: {sku}")

        assert self._conn is not None
        qty_before = item.qty_on_hand
        if direction == "IN":
            qty_after = qty_before + qty
        else:
            if qty > qty_before:
                raise InventoryError(
                    f"Insufficient stock for {item.sku}: on hand {qty_before}, requested {qty}."
                )
            qty_after = qty_before - qty

        inv_key = str(invoice_no).strip()
        mov_note = str(note or invoice_notes or "").strip()
        if direction == "IN" and inv_key:
            self.upsert_invoice(
                inv_key,
                supplier=supplier,
                invoice_date=invoice_date or datetime.now().strftime("%Y-%m-%d"),
                notes=invoice_notes if invoice_notes is not None else "",
                keep_attachment=True,
            )
            if attachment_path:
                self.attach_invoice_file(inv_key, attachment_path)

        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._conn.execute(
            "UPDATE items SET qty_on_hand=?, updated_at=? WHERE sys_sku=?",
            (qty_after, now, item.sys_sku),
        )
        self._conn.execute(
            "INSERT INTO movements(timestamp, sys_sku, sku, direction, reason, qty, "
            "qty_before, qty_after, location, invoice_no, note) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                now,
                item.sys_sku,
                item.sku,
                direction,
                reason,
                qty,
                qty_before,
                qty_after,
                item.location,
                inv_key,
                mov_note,
            ),
        )
        self._persist()

        updated = copy(item)
        updated.qty_on_hand = qty_after
        return MovementResult(
            item=updated,
            direction=direction,
            reason=reason,
            qty=qty,
            qty_before=qty_before,
            qty_after=qty_after,
            invoice_no=inv_key,
        )

    def clear_all(self) -> None:
        assert self._conn is not None
        for table in (
            "serials",
            "lots",
            "adjustments",
            "cycle_count_lines",
            "cycle_counts",
            "transfers",
            "po_lines",
            "purchase_orders",
            "movements",
            "items",
            "invoices",
        ):
            try:
                self._conn.execute(f"DELETE FROM {table}")
            except sqlite3.Error:
                pass
        self._conn.execute("DELETE FROM meta WHERE key='seed_imported_at'")
        self._persist()

    def import_seed_workbook(self, path: Path, *, replace: bool = False) -> int:
        """Import For qais.xlsx style sheet. Returns imported row count."""
        path = Path(path)
        if not path.exists():
            raise InventoryError(f"Seed workbook not found: {path}")
        if replace:
            self.clear_all()
        elif self.item_count() > 0:
            raise InventoryError("Warehouse already has items. Use re-import to replace.")

        try:
            wb = load_workbook(path, read_only=True, data_only=True)
        except Exception as exc:  # noqa: BLE001
            raise InventoryError(f"Failed to open seed workbook: {exc}") from exc

        try:
            ws = wb[wb.sheetnames[0]]
            rows = ws.iter_rows(values_only=True)
            header = next(rows, None)
            if not header:
                raise InventoryError("Seed workbook is empty.")
            # Flexible header map
            headers = {
                str(h).strip().lower(): i
                for i, h in enumerate(header)
                if h is not None and str(h).strip()
            }

            def col(*names: str) -> int | None:
                for name in names:
                    if name.lower() in headers:
                        return headers[name.lower()]
                return None

            i_sys = col("sys sku", "sys_sku")
            i_sku = col("sku 1", "sku")
            i_alt = col("sku 2", "sku 2 ", "sku_alt")
            i_en = col("description (english)", "description")
            i_ar = col("description (arabic)", "description_ar")
            i_loc = col("location")
            i_type = col("type", "item_type")
            i_qty = col("opening qty (confirmed sheet qty)", "qtyonhand", "qty")
            i_cost = col("unit cost", "cost")
            i_price = col("selling price (incl.)", "sellingprice", "selling price")
            i_min = col("minimum stock", "min_stock")

            if i_sku is None:
                raise InventoryError("Seed sheet is missing a SKU 1 column.")

            assert self._conn is not None
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            count = 0
            for row in rows:
                if not row or all(c is None or str(c).strip() == "" for c in row):
                    continue
                sku = str(_cell(row, i_sku) or "").strip()
                if not sku:
                    continue
                sys_raw = _cell(row, i_sys) if i_sys is not None else None
                sys_sku = str(sys_raw).strip() if sys_raw is not None else ""
                if not sys_sku:
                    sys_sku = hashlib.sha1(sku.encode("utf-8")).hexdigest()[:12]
                sku_alt = str(_cell(row, i_alt) or "").strip() if i_alt is not None else ""
                desc = str(_cell(row, i_en) or "").strip() if i_en is not None else ""
                desc_ar = str(_cell(row, i_ar) or "").strip() if i_ar is not None else ""
                loc = str(_cell(row, i_loc) or "").strip() if i_loc is not None else ""
                typ = str(_cell(row, i_type) or "").strip() if i_type is not None else ""
                qty = _as_int(_cell(row, i_qty) if i_qty is not None else 0, "qty")
                cost = _as_float(_cell(row, i_cost) if i_cost is not None else 0, "cost")
                price = _as_float(
                    _cell(row, i_price) if i_price is not None else 0, "selling_price"
                )
                min_stock = _as_int(
                    _cell(row, i_min) if i_min is not None else 0, "min_stock"
                )
                self._conn.execute(
                    "INSERT INTO items(sys_sku, sku, sku_alt, description, description_ar, "
                    "location, item_type, qty_on_hand, cost, selling_price, min_stock, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(sys_sku) DO UPDATE SET "
                    "sku=excluded.sku, sku_alt=excluded.sku_alt, description=excluded.description, "
                    "description_ar=excluded.description_ar, location=excluded.location, "
                    "item_type=excluded.item_type, qty_on_hand=excluded.qty_on_hand, "
                    "cost=excluded.cost, selling_price=excluded.selling_price, "
                    "min_stock=excluded.min_stock, updated_at=excluded.updated_at",
                    (
                        sys_sku,
                        sku,
                        sku_alt,
                        desc,
                        desc_ar,
                        loc,
                        typ,
                        qty,
                        cost,
                        price,
                        min_stock,
                        now,
                    ),
                )
                count += 1
            self._set_meta("seed_imported_at", now)
            self._set_meta("seed_source", str(path.resolve()))
            self._persist()
            return count
        finally:
            wb.close()


def _seed_candidates(seed_path: Path | None = None) -> list[Path]:
    """Resolve possible first-run seed workbooks (never used when vault already has data)."""
    candidates: list[Path] = []
    if seed_path:
        candidates.append(Path(seed_path))
    # Next to the running EXE (Windows Setup / portable install folder)
    try:
        if getattr(sys, "frozen", False):
            candidates.append(Path(sys.executable).resolve().parent / "For qais.xlsx")
    except Exception:  # noqa: BLE001
        pass
    here = Path(__file__).resolve().parent
    candidates.append(here / "For qais.xlsx")
    candidates.append(DEFAULT_SEED)
    # De-dupe while preserving order
    seen: set[str] = set()
    unique: list[Path] = []
    for path in candidates:
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    return unique


def open_warehouse(seed_path: Path | None = None) -> WarehouseStore:
    """Open encrypted DB; auto-seed only on a truly empty first-run vault.

    Setup upgrades replace the app binary only — brand vault folders are never wiped.
    Synergy may one-time-copy a legacy Cthulu-named vault into SynergyWarehouse.
    """
    maybe_migrate_synergy_vault_from_legacy()
    store = WarehouseStore()
    store.open()
    # Existing vault with SKUs or a prior seed marker: never re-import / wipe
    if not store.needs_seed():
        return store
    if store.item_count() > 0:
        return store

    imported = False
    last_err: InventoryError | None = None
    for cand in _seed_candidates(seed_path):
        if not cand.exists():
            continue
        try:
            store.import_seed_workbook(cand, replace=False)
            imported = True
            break
        except InventoryError as exc:
            last_err = exc
    if not imported and last_err:
        # leave empty DB; UI can prompt via Settings
        pass
    return store


def server_db_path() -> Path:
    """Plain SQLite path for LAN host mode."""
    return data_dir() / "warehouse-lan.db"


def open_server_warehouse() -> WarehouseStore:
    store = WarehouseStore(server_db_path(), plain=True)
    store.open()
    return store
