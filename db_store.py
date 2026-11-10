"""Encrypted SQLite warehouse store for Cthulu."""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import sys
import tempfile
from copy import copy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
from openpyxl import load_workbook

Direction = Literal["IN", "OUT"]
Reason = Literal["Receiving", "Selling", "Workshop", "Garage"]

SCHEMA_VERSION = "1"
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


@dataclass
class DashboardStats:
    item_count: int
    total_qty: int
    inventory_value: float
    movement_count: int
    low_stock_count: int
    location_count: int


@dataclass
class DailySummary:
    date: str
    in_qty: int
    out_qty: int
    in_count: int
    out_count: int
    by_reason: dict[str, int]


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


def data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        path = base / "Cthulu"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        path = base / "cthulu"
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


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
        raise InventoryError("Warehouse database is not a valid Cthulu encrypted file.")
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


class WarehouseStore:
    """AES-GCM encrypted SQLite warehouse."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else default_db_path()
        self._conn: sqlite3.Connection | None = None
        self._temp_db: Path | None = None

    @property
    def is_open(self) -> bool:
        return self._conn is not None

    def open(self) -> None:
        if self._conn is not None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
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
        if self._conn is None or self._temp_db is None:
            return
        self._conn.commit()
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
            """
        )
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

    def item_count(self) -> int:
        assert self._conn is not None
        row = self._conn.execute("SELECT COUNT(*) AS c FROM items").fetchone()
        return int(row["c"])

    def needs_seed(self) -> bool:
        return self.item_count() == 0 and not self.get_meta("seed_imported_at")

    def _row_to_item(self, row: sqlite3.Row) -> Item:
        sys_sku = str(row["sys_sku"])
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
                )
            )
        return records

    def list_movements(self, *, sys_sku: str | None = None, limit: int = 5000) -> list[MovementRecord]:
        assert self._conn is not None
        if sys_sku:
            rows = self._conn.execute(
                "SELECT * FROM movements WHERE sys_sku=? ORDER BY id DESC LIMIT ?",
                (sys_sku, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM movements ORDER BY id DESC LIMIT ?",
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
            "SELECT * FROM movements WHERE substr(timestamp, 1, 10) = ? ORDER BY id DESC",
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
        ws.append(["Cthulu daily stock report"])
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

    def adjust_qty(
        self,
        sku: str,
        direction: Direction,
        reason: Reason,
        qty: int,
        *,
        invoice_no: str = "",
        note: str = "",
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
                str(invoice_no).strip(),
                note,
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
            invoice_no=str(invoice_no).strip(),
        )

    def clear_all(self) -> None:
        assert self._conn is not None
        self._conn.execute("DELETE FROM movements")
        self._conn.execute("DELETE FROM items")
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


def open_warehouse(seed_path: Path | None = None) -> WarehouseStore:
    """Open encrypted DB and seed from Excel on first run."""
    store = WarehouseStore()
    store.open()
    if store.needs_seed():
        candidates = []
        if seed_path:
            candidates.append(Path(seed_path))
        candidates.append(DEFAULT_SEED)
        # bundled next to app
        here = Path(__file__).resolve().parent
        candidates.append(here / "For qais.xlsx")
        candidates.append(Path("/home/cipher/Downloads/For qais.xlsx"))
        imported = False
        last_err = None
        for cand in candidates:
            if cand.exists():
                try:
                    store.import_seed_workbook(cand)
                    imported = True
                    break
                except InventoryError as exc:
                    last_err = exc
        if not imported and last_err:
            # leave empty DB; UI can prompt
            pass
    return store
