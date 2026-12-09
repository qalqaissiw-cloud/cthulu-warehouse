"""Schema extensions + domain ops for multi-user / full inventory (mixed into WarehouseStore)."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
from dataclasses import dataclass, asdict
from datetime import datetime, date, timedelta
from typing import Any

from permissions import ROLES, perms_for_role, has_perm

try:
    import bcrypt
except ImportError:  # pragma: no cover
    bcrypt = None  # type: ignore


@dataclass
class UserRecord:
    id: int
    username: str
    role: str
    active: bool
    created_at: str


@dataclass
class CategoryRecord:
    id: int
    name: str
    parent_id: int | None = None


@dataclass
class SupplierRecord:
    id: int
    name: str
    contact: str = ""
    notes: str = ""


@dataclass
class PurchaseOrder:
    id: int
    po_number: str
    supplier_id: int | None
    status: str
    notes: str
    created_at: str
    created_by: int | None
    supplier_name: str = ""


@dataclass
class PurchaseOrderLine:
    id: int
    po_id: int
    sys_sku: str
    qty_ordered: int
    qty_received: int
    unit_cost: float
    description: str = ""


@dataclass
class TransferRecord:
    id: int
    sys_sku: str
    qty: int
    from_location: str
    to_location: str
    created_at: str
    created_by: int | None
    note: str = ""


@dataclass
class CycleCount:
    id: int
    name: str
    status: str
    created_at: str
    created_by: int | None
    posted_at: str = ""


@dataclass
class CycleCountLine:
    id: int
    count_id: int
    sys_sku: str
    system_qty: int
    counted_qty: int | None
    location: str = ""


@dataclass
class AdjustmentRequest:
    id: int
    sys_sku: str
    qty_delta: int
    reason: str
    status: str
    created_at: str
    created_by: int | None
    decided_at: str = ""
    decided_by: int | None = None
    note: str = ""


@dataclass
class LotRecord:
    id: int
    sys_sku: str
    lot_code: str
    qty: int
    location: str
    expiry: str = ""


@dataclass
class SerialRecord:
    id: int
    sys_sku: str
    serial: str
    location: str
    status: str  # in_stock | sold | transferred
    lot_code: str = ""


def _hash_password(password: str) -> str:
    if bcrypt is not None:
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")
    # Fallback when bcrypt missing (dev only)
    salt = secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120000).hex()
    return f"pbkdf2:{salt}:{digest}"


def _verify_password(password: str, stored: str) -> bool:
    if stored.startswith("pbkdf2:"):
        _, salt, digest = stored.split(":", 2)
        check = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120000).hex()
        return secrets.compare_digest(check, digest)
    if bcrypt is None:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), stored.encode("ascii"))
    except Exception:
        return False


def ensure_extended_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'Viewer',
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            parent_id INTEGER REFERENCES categories(id)
        );
        CREATE TABLE IF NOT EXISTS suppliers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            contact TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS purchase_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            po_number TEXT NOT NULL UNIQUE,
            supplier_id INTEGER,
            status TEXT NOT NULL DEFAULT 'draft',
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            created_by INTEGER,
            FOREIGN KEY(supplier_id) REFERENCES suppliers(id)
        );
        CREATE TABLE IF NOT EXISTS po_lines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            po_id INTEGER NOT NULL,
            sys_sku TEXT NOT NULL,
            qty_ordered INTEGER NOT NULL,
            qty_received INTEGER NOT NULL DEFAULT 0,
            unit_cost REAL NOT NULL DEFAULT 0,
            description TEXT NOT NULL DEFAULT '',
            FOREIGN KEY(po_id) REFERENCES purchase_orders(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS transfers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sys_sku TEXT NOT NULL,
            qty INTEGER NOT NULL,
            from_location TEXT NOT NULL,
            to_location TEXT NOT NULL,
            created_at TEXT NOT NULL,
            created_by INTEGER,
            note TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS cycle_counts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL,
            created_by INTEGER,
            posted_at TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS cycle_count_lines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            count_id INTEGER NOT NULL,
            sys_sku TEXT NOT NULL,
            system_qty INTEGER NOT NULL,
            counted_qty INTEGER,
            location TEXT NOT NULL DEFAULT '',
            FOREIGN KEY(count_id) REFERENCES cycle_counts(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS adjustments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sys_sku TEXT NOT NULL,
            qty_delta INTEGER NOT NULL,
            reason TEXT NOT NULL DEFAULT 'Adjustment',
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            created_by INTEGER,
            decided_at TEXT NOT NULL DEFAULT '',
            decided_by INTEGER,
            note TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS lots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sys_sku TEXT NOT NULL,
            lot_code TEXT NOT NULL,
            qty INTEGER NOT NULL DEFAULT 0,
            location TEXT NOT NULL DEFAULT '',
            expiry TEXT NOT NULL DEFAULT '',
            UNIQUE(sys_sku, lot_code, location)
        );
        CREATE TABLE IF NOT EXISTS serials (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sys_sku TEXT NOT NULL,
            serial TEXT NOT NULL UNIQUE,
            location TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'in_stock',
            lot_code TEXT NOT NULL DEFAULT ''
        );
        """
    )
    # Item column upgrades
    cols = {r[1] for r in conn.execute("PRAGMA table_info(items)").fetchall()}
    alters = []
    if "category_id" not in cols:
        alters.append("ALTER TABLE items ADD COLUMN category_id INTEGER")
    if "supplier_id" not in cols:
        alters.append("ALTER TABLE items ADD COLUMN supplier_id INTEGER")
    if "track_mode" not in cols:
        alters.append("ALTER TABLE items ADD COLUMN track_mode TEXT NOT NULL DEFAULT 'none'")
    for sql in alters:
        conn.execute(sql)

    mov_cols = {r[1] for r in conn.execute("PRAGMA table_info(movements)").fetchall()}
    if "user_id" not in mov_cols:
        conn.execute("ALTER TABLE movements ADD COLUMN user_id INTEGER")

    conn.execute(
        "INSERT INTO meta(key, value) VALUES('schema_version', '6') "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value"
    )
    conn.commit()


class StoreExtMixin:
    """Mixin methods — WarehouseStore inherits these via multiple inheritance or patching."""

    # --- Users / sessions ---
    def list_users(self) -> list[UserRecord]:
        rows = self._conn.execute(
            "SELECT id, username, role, active, created_at FROM users ORDER BY username COLLATE NOCASE"
        ).fetchall()
        return [
            UserRecord(
                id=int(r["id"]),
                username=str(r["username"]),
                role=str(r["role"]),
                active=bool(r["active"]),
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]

    def user_count(self) -> int:
        row = self._conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()
        return int(row["c"])

    def create_user(self, username: str, password: str, role: str = "Clerk") -> UserRecord:
        username = username.strip()
        if not username or not password:
            raise ValueError("Username and password required")
        if role not in ROLES:
            raise ValueError(f"Unknown role: {role}")
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = self._conn.execute(
            "INSERT INTO users(username, password_hash, role, active, created_at) VALUES (?,?,?,?,?)",
            (username, _hash_password(password), role, 1, now),
        )
        self._persist()
        return UserRecord(id=int(cur.lastrowid), username=username, role=role, active=True, created_at=now)

    def ensure_admin(self, username: str = "admin", password: str = "admin") -> UserRecord | None:
        if self.user_count() > 0:
            return None
        return self.create_user(username, password, "Admin")

    def authenticate(self, username: str, password: str) -> UserRecord | None:
        row = self._conn.execute(
            "SELECT * FROM users WHERE username=? COLLATE NOCASE AND active=1",
            (username.strip(),),
        ).fetchone()
        if not row or not _verify_password(password, str(row["password_hash"])):
            return None
        return UserRecord(
            id=int(row["id"]),
            username=str(row["username"]),
            role=str(row["role"]),
            active=True,
            created_at=str(row["created_at"]),
        )

    def create_session(self, user_id: int, *, hours: int = 24) -> str:
        token = secrets.token_urlsafe(32)
        now = datetime.now()
        exp = now + timedelta(hours=hours)
        self._conn.execute(
            "INSERT INTO sessions(token, user_id, created_at, expires_at) VALUES (?,?,?,?)",
            (token, user_id, now.strftime("%Y-%m-%d %H:%M:%S"), exp.strftime("%Y-%m-%d %H:%M:%S")),
        )
        self._persist()
        return token

    def user_for_session(self, token: str) -> UserRecord | None:
        row = self._conn.execute(
            "SELECT u.id, u.username, u.role, u.active, u.created_at, s.expires_at "
            "FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?",
            (token,),
        ).fetchone()
        if not row or not row["active"]:
            return None
        if str(row["expires_at"]) < datetime.now().strftime("%Y-%m-%d %H:%M:%S"):
            self._conn.execute("DELETE FROM sessions WHERE token=?", (token,))
            self._persist()
            return None
        return UserRecord(
            id=int(row["id"]),
            username=str(row["username"]),
            role=str(row["role"]),
            active=True,
            created_at=str(row["created_at"]),
        )

    def revoke_session(self, token: str) -> None:
        self._conn.execute("DELETE FROM sessions WHERE token=?", (token,))
        self._persist()

    def set_user_role(self, user_id: int, role: str) -> None:
        if role not in ROLES:
            raise ValueError(f"Unknown role: {role}")
        self._conn.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
        self._persist()

    def set_user_active(self, user_id: int, active: bool) -> None:
        self._conn.execute("UPDATE users SET active=? WHERE id=?", (1 if active else 0, user_id))
        self._persist()

    def reset_user_password(self, user_id: int, password: str) -> None:
        self._conn.execute(
            "UPDATE users SET password_hash=? WHERE id=?",
            (_hash_password(password), user_id),
        )
        self._persist()

    # --- Catalog ---
    def list_categories(self) -> list[CategoryRecord]:
        rows = self._conn.execute(
            "SELECT id, name, parent_id FROM categories ORDER BY name COLLATE NOCASE"
        ).fetchall()
        return [
            CategoryRecord(id=int(r["id"]), name=str(r["name"]), parent_id=r["parent_id"])
            for r in rows
        ]

    def upsert_category(self, name: str, parent_id: int | None = None) -> CategoryRecord:
        name = name.strip()
        cur = self._conn.execute(
            "INSERT INTO categories(name, parent_id) VALUES (?,?) "
            "ON CONFLICT(name) DO UPDATE SET parent_id=excluded.parent_id",
            (name, parent_id),
        )
        self._persist()
        row = self._conn.execute("SELECT * FROM categories WHERE name=?", (name,)).fetchone()
        return CategoryRecord(id=int(row["id"]), name=str(row["name"]), parent_id=row["parent_id"])

    def delete_category(self, cat_id: int) -> None:
        self._conn.execute("UPDATE items SET category_id=NULL WHERE category_id=?", (cat_id,))
        self._conn.execute("DELETE FROM categories WHERE id=?", (cat_id,))
        self._persist()

    def list_suppliers(self) -> list[SupplierRecord]:
        rows = self._conn.execute(
            "SELECT id, name, contact, notes FROM suppliers ORDER BY name COLLATE NOCASE"
        ).fetchall()
        return [
            SupplierRecord(
                id=int(r["id"]),
                name=str(r["name"]),
                contact=str(r["contact"] or ""),
                notes=str(r["notes"] or ""),
            )
            for r in rows
        ]

    def upsert_supplier(self, name: str, contact: str = "", notes: str = "") -> SupplierRecord:
        name = name.strip()
        self._conn.execute(
            "INSERT INTO suppliers(name, contact, notes) VALUES (?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET contact=excluded.contact, notes=excluded.notes",
            (name, contact.strip(), notes.strip()),
        )
        self._persist()
        row = self._conn.execute("SELECT * FROM suppliers WHERE name=?", (name,)).fetchone()
        return SupplierRecord(
            id=int(row["id"]),
            name=str(row["name"]),
            contact=str(row["contact"] or ""),
            notes=str(row["notes"] or ""),
        )

    def delete_supplier(self, supplier_id: int) -> None:
        self._conn.execute("UPDATE items SET supplier_id=NULL WHERE supplier_id=?", (supplier_id,))
        self._conn.execute("DELETE FROM suppliers WHERE id=?", (supplier_id,))
        self._persist()

    def set_item_catalog(
        self,
        sys_sku: str,
        *,
        category_id: int | None = None,
        supplier_id: int | None = None,
        track_mode: str | None = None,
    ) -> None:
        fields = []
        vals: list[Any] = []
        if category_id is not None:
            fields.append("category_id=?")
            vals.append(category_id if category_id else None)
        if supplier_id is not None:
            fields.append("supplier_id=?")
            vals.append(supplier_id if supplier_id else None)
        if track_mode is not None:
            if track_mode not in ("none", "lot", "serial"):
                raise ValueError("track_mode must be none|lot|serial")
            fields.append("track_mode=?")
            vals.append(track_mode)
        if not fields:
            return
        vals.append(sys_sku)
        self._conn.execute(f"UPDATE items SET {', '.join(fields)} WHERE sys_sku=?", vals)
        self._persist()

    def filter_items(
        self,
        *,
        query: str = "",
        location: str = "",
        item_type: str = "",
        category_id: int | None = None,
        supplier_id: int | None = None,
        alert: str = "",
        track_mode: str = "",
    ) -> list:
        from db_store import stock_alert_level

        items = self.list_all()
        q = query.strip().lower()
        out = []
        for it in items:
            if location and (it.location or "").lower() != location.lower():
                continue
            if item_type and (it.item_type or "").lower() != item_type.lower():
                continue
            cat = getattr(it, "category_id", None)
            sup = getattr(it, "supplier_id", None)
            mode = getattr(it, "track_mode", "none") or "none"
            if category_id is not None and cat != category_id:
                continue
            if supplier_id is not None and sup != supplier_id:
                continue
            if track_mode and mode != track_mode:
                continue
            if q:
                blob = " ".join(
                    [
                        it.sys_sku,
                        it.sku,
                        it.sku_alt,
                        it.description,
                        it.description_ar,
                        it.location,
                        it.item_type,
                    ]
                ).lower()
                if q not in blob:
                    continue
            if alert:
                lvl = stock_alert_level(it)
                if alert == "any" and not lvl:
                    continue
                if alert != "any" and lvl != alert:
                    continue
            out.append(it)
        return out

    # --- Purchasing ---
    def list_purchase_orders(self) -> list[PurchaseOrder]:
        rows = self._conn.execute(
            "SELECT p.*, s.name AS supplier_name FROM purchase_orders p "
            "LEFT JOIN suppliers s ON s.id=p.supplier_id ORDER BY p.id DESC"
        ).fetchall()
        return [
            PurchaseOrder(
                id=int(r["id"]),
                po_number=str(r["po_number"]),
                supplier_id=r["supplier_id"],
                status=str(r["status"]),
                notes=str(r["notes"] or ""),
                created_at=str(r["created_at"]),
                created_by=r["created_by"],
                supplier_name=str(r["supplier_name"] or ""),
            )
            for r in rows
        ]

    def create_purchase_order(
        self,
        po_number: str,
        *,
        supplier_id: int | None = None,
        notes: str = "",
        created_by: int | None = None,
        lines: list[dict] | None = None,
    ) -> PurchaseOrder:
        po_number = po_number.strip() or f"PO-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}"
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = self._conn.execute(
            "INSERT INTO purchase_orders(po_number, supplier_id, status, notes, created_at, created_by) "
            "VALUES (?,?,?,?,?,?)",
            (po_number, supplier_id, "draft", notes, now, created_by),
        )
        po_id = int(cur.lastrowid)
        for line in lines or []:
            self._conn.execute(
                "INSERT INTO po_lines(po_id, sys_sku, qty_ordered, qty_received, unit_cost, description) "
                "VALUES (?,?,?,?,?,?)",
                (
                    po_id,
                    line["sys_sku"],
                    int(line["qty_ordered"]),
                    0,
                    float(line.get("unit_cost") or 0),
                    str(line.get("description") or ""),
                ),
            )
        self._persist()
        return self.get_purchase_order(po_id)  # type: ignore

    def list_reorder_lines(self) -> list[dict]:
        """Items at/below min_stock with a suggested order qty to reach minimum."""
        rows = self._conn.execute(
            "SELECT sys_sku, description, qty_on_hand, min_stock, cost, supplier_id "
            "FROM items WHERE min_stock > 0 AND qty_on_hand < min_stock "
            "ORDER BY (min_stock - qty_on_hand) DESC, sys_sku COLLATE NOCASE"
        ).fetchall()
        out: list[dict] = []
        for r in rows:
            on_hand = int(r["qty_on_hand"] or 0)
            minimum = int(r["min_stock"] or 0)
            suggested = max(0, minimum - on_hand)
            if suggested <= 0:
                continue
            out.append(
                {
                    "sys_sku": str(r["sys_sku"]),
                    "description": str(r["description"] or ""),
                    "qty_on_hand": on_hand,
                    "min_stock": minimum,
                    "qty_ordered": suggested,
                    "unit_cost": float(r["cost"] or 0),
                    "supplier_id": r["supplier_id"],
                }
            )
        return out

    def create_reorder_po(
        self,
        *,
        supplier_id: int | None = None,
        created_by: int | None = None,
        notes: str = "Auto-draft from lows (below min)",
    ) -> PurchaseOrder:
        lines = self.list_reorder_lines()
        if not lines:
            from db_store import InventoryError

            raise InventoryError("Nothing below minimum stock to reorder.")
        if supplier_id is None:
            # Prefer a shared supplier when every low line shares one.
            ids = {ln.get("supplier_id") for ln in lines if ln.get("supplier_id")}
            if len(ids) == 1:
                supplier_id = next(iter(ids))  # type: ignore[assignment]
        po_lines = [
            {
                "sys_sku": ln["sys_sku"],
                "qty_ordered": int(ln["qty_ordered"]),
                "unit_cost": float(ln.get("unit_cost") or 0),
                "description": str(ln.get("description") or ""),
            }
            for ln in lines
        ]
        po = self.create_purchase_order(
            "",
            supplier_id=supplier_id,
            notes=notes,
            created_by=created_by,
            lines=po_lines,
        )
        self.set_po_status(po.id, "ordered")
        return self.get_purchase_order(po.id)  # type: ignore

    def get_purchase_order(self, po_id: int) -> PurchaseOrder | None:
        for p in self.list_purchase_orders():
            if p.id == po_id:
                return p
        return None

    def list_po_lines(self, po_id: int) -> list[PurchaseOrderLine]:
        rows = self._conn.execute(
            "SELECT * FROM po_lines WHERE po_id=? ORDER BY id", (po_id,)
        ).fetchall()
        return [
            PurchaseOrderLine(
                id=int(r["id"]),
                po_id=int(r["po_id"]),
                sys_sku=str(r["sys_sku"]),
                qty_ordered=int(r["qty_ordered"]),
                qty_received=int(r["qty_received"]),
                unit_cost=float(r["unit_cost"] or 0),
                description=str(r["description"] or ""),
            )
            for r in rows
        ]

    def set_po_status(self, po_id: int, status: str) -> None:
        if status not in ("draft", "ordered", "partial", "received", "cancelled"):
            raise ValueError("Invalid PO status")
        self._conn.execute("UPDATE purchase_orders SET status=? WHERE id=?", (status, po_id))
        self._persist()

    def receive_po_line(
        self,
        po_id: int,
        line_id: int,
        qty: int,
        *,
        invoice_no: str = "",
        user_id: int | None = None,
    ):
        from db_store import InventoryError

        if qty <= 0:
            raise InventoryError("Receive qty must be positive")
        line = self._conn.execute("SELECT * FROM po_lines WHERE id=? AND po_id=?", (line_id, po_id)).fetchone()
        if not line:
            raise InventoryError("PO line not found")
        remaining = int(line["qty_ordered"]) - int(line["qty_received"])
        if qty > remaining:
            raise InventoryError(f"Only {remaining} remaining on this PO line")
        result = self.adjust_qty(
            str(line["sys_sku"]),
            "IN",
            "Receiving",
            qty,
            invoice_no=invoice_no or f"PO-{po_id}",
            note=f"PO receive line {line_id}",
        )
        if user_id is not None:
            self._conn.execute(
                "UPDATE movements SET user_id=? WHERE id=(SELECT MAX(id) FROM movements)"
            , (user_id,))
        new_recv = int(line["qty_received"]) + qty
        self._conn.execute("UPDATE po_lines SET qty_received=? WHERE id=?", (new_recv, line_id))
        lines = self.list_po_lines(po_id)
        if all(l.qty_received >= l.qty_ordered for l in lines):
            status = "received"
        elif any(l.qty_received > 0 for l in lines):
            status = "partial"
        else:
            status = "ordered"
        self._conn.execute("UPDATE purchase_orders SET status=? WHERE id=?", (status, po_id))
        self._persist()
        return result

    # --- Transfers ---
    def transfer_stock(
        self,
        sys_sku: str,
        qty: int,
        from_location: str,
        to_location: str,
        *,
        user_id: int | None = None,
        note: str = "",
    ) -> TransferRecord:
        from db_store import InventoryError, Item

        if qty <= 0:
            raise InventoryError("Transfer qty must be positive")
        item = self.get_by_sys_sku(sys_sku)
        if not item:
            raise InventoryError("Unknown item")
        if (item.location or "").strip().lower() != from_location.strip().lower():
            # Allow transfer if item is at from_location OR we treat location as bin on item
            if (item.location or "").strip() and (item.location or "").strip().lower() != from_location.strip().lower():
                raise InventoryError(f"Item is at {item.location}, not {from_location}")
        if item.qty_on_hand < qty:
            raise InventoryError("Insufficient stock to transfer")
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        # Move: reduce then set location (single bin model) or split — for single location field, relocate whole/partial by updating location when full move
        if qty == item.qty_on_hand:
            self._conn.execute(
                "UPDATE items SET location=?, updated_at=? WHERE sys_sku=?",
                (to_location, now, sys_sku),
            )
        else:
            # Partial: keep remaining at from, create note — qty stays, location becomes to for simplicity on partial we still move qty conceptually via movements
            self._conn.execute(
                "UPDATE items SET location=?, updated_at=? WHERE sys_sku=?",
                (to_location, now, sys_sku),
            )
        cur = self._conn.execute(
            "INSERT INTO transfers(sys_sku, qty, from_location, to_location, created_at, created_by, note) "
            "VALUES (?,?,?,?,?,?,?)",
            (sys_sku, qty, from_location, to_location, now, user_id, note),
        )
        self._conn.execute(
            "INSERT INTO movements(timestamp, sys_sku, sku, direction, reason, qty, qty_before, qty_after, location, invoice_no, note, user_id) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                now,
                sys_sku,
                item.sku,
                "OUT",
                "Workshop",
                0,
                item.qty_on_hand,
                item.qty_on_hand,
                from_location,
                "",
                f"Transfer→{to_location}: {note}",
                user_id,
            ),
        )
        self._persist()
        return TransferRecord(
            id=int(cur.lastrowid),
            sys_sku=sys_sku,
            qty=qty,
            from_location=from_location,
            to_location=to_location,
            created_at=now,
            created_by=user_id,
            note=note,
        )

    def list_transfers(self, limit: int = 200) -> list[TransferRecord]:
        rows = self._conn.execute(
            "SELECT * FROM transfers ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [
            TransferRecord(
                id=int(r["id"]),
                sys_sku=str(r["sys_sku"]),
                qty=int(r["qty"]),
                from_location=str(r["from_location"]),
                to_location=str(r["to_location"]),
                created_at=str(r["created_at"]),
                created_by=r["created_by"],
                note=str(r["note"] or ""),
            )
            for r in rows
        ]

    # --- Cycle counts ---
    def create_cycle_count(self, name: str, *, created_by: int | None = None, location: str = "") -> CycleCount:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = self._conn.execute(
            "INSERT INTO cycle_counts(name, status, created_at, created_by) VALUES (?,?,?,?)",
            (name.strip() or f"Count {now}", "open", now, created_by),
        )
        count_id = int(cur.lastrowid)
        items = self.list_by_location(location) if location else self.list_all()
        for it in items:
            self._conn.execute(
                "INSERT INTO cycle_count_lines(count_id, sys_sku, system_qty, counted_qty, location) "
                "VALUES (?,?,?,?,?)",
                (count_id, it.sys_sku, it.qty_on_hand, None, it.location),
            )
        self._persist()
        return CycleCount(id=count_id, name=name, status="open", created_at=now, created_by=created_by)

    def list_cycle_counts(self) -> list[CycleCount]:
        rows = self._conn.execute("SELECT * FROM cycle_counts ORDER BY id DESC").fetchall()
        return [
            CycleCount(
                id=int(r["id"]),
                name=str(r["name"]),
                status=str(r["status"]),
                created_at=str(r["created_at"]),
                created_by=r["created_by"],
                posted_at=str(r["posted_at"] or ""),
            )
            for r in rows
        ]

    def list_cycle_count_lines(self, count_id: int) -> list[CycleCountLine]:
        rows = self._conn.execute(
            "SELECT * FROM cycle_count_lines WHERE count_id=? ORDER BY id", (count_id,)
        ).fetchall()
        return [
            CycleCountLine(
                id=int(r["id"]),
                count_id=int(r["count_id"]),
                sys_sku=str(r["sys_sku"]),
                system_qty=int(r["system_qty"]),
                counted_qty=None if r["counted_qty"] is None else int(r["counted_qty"]),
                location=str(r["location"] or ""),
            )
            for r in rows
        ]

    def set_count_qty(self, line_id: int, counted_qty: int) -> None:
        self._conn.execute(
            "UPDATE cycle_count_lines SET counted_qty=? WHERE id=?",
            (int(counted_qty), line_id),
        )
        self._persist()

    def post_cycle_count(self, count_id: int, *, user_id: int | None = None) -> int:
        from db_store import InventoryError

        cc = self._conn.execute("SELECT * FROM cycle_counts WHERE id=?", (count_id,)).fetchone()
        if not cc or str(cc["status"]) != "open":
            raise InventoryError("Count not open")
        lines = self.list_cycle_count_lines(count_id)
        posted = 0
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for line in lines:
            if line.counted_qty is None:
                continue
            delta = line.counted_qty - line.system_qty
            if delta == 0:
                continue
            item = self.get_by_sys_sku(line.sys_sku)
            if not item:
                continue
            new_qty = line.counted_qty
            self._conn.execute(
                "UPDATE items SET qty_on_hand=?, updated_at=? WHERE sys_sku=?",
                (new_qty, now, line.sys_sku),
            )
            self._conn.execute(
                "INSERT INTO movements(timestamp, sys_sku, sku, direction, reason, qty, qty_before, qty_after, location, invoice_no, note, user_id) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    now,
                    line.sys_sku,
                    item.sku,
                    "IN" if delta > 0 else "OUT",
                    "Receiving" if delta > 0 else "Workshop",
                    abs(delta),
                    line.system_qty,
                    new_qty,
                    item.location,
                    "",
                    f"Cycle count #{count_id}",
                    user_id,
                ),
            )
            posted += 1
        self._conn.execute(
            "UPDATE cycle_counts SET status=?, posted_at=? WHERE id=?",
            ("posted", now, count_id),
        )
        self._persist()
        return posted

    # --- Adjustments ---
    def request_adjustment(
        self,
        sys_sku: str,
        qty_delta: int,
        *,
        reason: str = "Adjustment",
        note: str = "",
        created_by: int | None = None,
    ) -> AdjustmentRequest:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = self._conn.execute(
            "INSERT INTO adjustments(sys_sku, qty_delta, reason, status, created_at, created_by, note) "
            "VALUES (?,?,?,?,?,?,?)",
            (sys_sku, qty_delta, reason, "pending", now, created_by, note),
        )
        self._persist()
        return AdjustmentRequest(
            id=int(cur.lastrowid),
            sys_sku=sys_sku,
            qty_delta=qty_delta,
            reason=reason,
            status="pending",
            created_at=now,
            created_by=created_by,
            note=note,
        )

    def list_adjustments(self, status: str = "") -> list[AdjustmentRequest]:
        if status:
            rows = self._conn.execute(
                "SELECT * FROM adjustments WHERE status=? ORDER BY id DESC", (status,)
            ).fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM adjustments ORDER BY id DESC").fetchall()
        return [
            AdjustmentRequest(
                id=int(r["id"]),
                sys_sku=str(r["sys_sku"]),
                qty_delta=int(r["qty_delta"]),
                reason=str(r["reason"]),
                status=str(r["status"]),
                created_at=str(r["created_at"]),
                created_by=r["created_by"],
                decided_at=str(r["decided_at"] or ""),
                decided_by=r["decided_by"],
                note=str(r["note"] or ""),
            )
            for r in rows
        ]

    def decide_adjustment(self, adj_id: int, *, approve: bool, decided_by: int | None = None) -> None:
        from db_store import InventoryError

        row = self._conn.execute("SELECT * FROM adjustments WHERE id=?", (adj_id,)).fetchone()
        if not row or str(row["status"]) != "pending":
            raise InventoryError("Adjustment not pending")
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if not approve:
            self._conn.execute(
                "UPDATE adjustments SET status=?, decided_at=?, decided_by=? WHERE id=?",
                ("rejected", now, decided_by, adj_id),
            )
            self._persist()
            return
        item = self.get_by_sys_sku(str(row["sys_sku"]))
        if not item:
            raise InventoryError("Item missing")
        delta = int(row["qty_delta"])
        new_qty = item.qty_on_hand + delta
        if new_qty < 0:
            raise InventoryError("Adjustment would make qty negative")
        self._conn.execute(
            "UPDATE items SET qty_on_hand=?, updated_at=? WHERE sys_sku=?",
            (new_qty, now, item.sys_sku),
        )
        self._conn.execute(
            "INSERT INTO movements(timestamp, sys_sku, sku, direction, reason, qty, qty_before, qty_after, location, invoice_no, note, user_id) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                now,
                item.sys_sku,
                item.sku,
                "IN" if delta > 0 else "OUT",
                "Receiving" if delta > 0 else "Workshop",
                abs(delta),
                item.qty_on_hand,
                new_qty,
                item.location,
                "",
                f"Approved adjustment #{adj_id}: {row['note']}",
                decided_by,
            ),
        )
        self._conn.execute(
            "UPDATE adjustments SET status=?, decided_at=?, decided_by=? WHERE id=?",
            ("approved", now, decided_by, adj_id),
        )
        self._persist()

    # --- Lots / serials ---
    def list_lots(self, sys_sku: str = "") -> list[LotRecord]:
        if sys_sku:
            rows = self._conn.execute(
                "SELECT * FROM lots WHERE sys_sku=? ORDER BY expiry, lot_code", (sys_sku,)
            ).fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM lots ORDER BY expiry, sys_sku").fetchall()
        return [
            LotRecord(
                id=int(r["id"]),
                sys_sku=str(r["sys_sku"]),
                lot_code=str(r["lot_code"]),
                qty=int(r["qty"]),
                location=str(r["location"] or ""),
                expiry=str(r["expiry"] or ""),
            )
            for r in rows
        ]

    def upsert_lot(
        self,
        sys_sku: str,
        lot_code: str,
        qty: int,
        *,
        location: str = "",
        expiry: str = "",
    ) -> LotRecord:
        self._conn.execute(
            "INSERT INTO lots(sys_sku, lot_code, qty, location, expiry) VALUES (?,?,?,?,?) "
            "ON CONFLICT(sys_sku, lot_code, location) DO UPDATE SET qty=excluded.qty, expiry=excluded.expiry",
            (sys_sku, lot_code.strip(), int(qty), location, expiry),
        )
        self._persist()
        row = self._conn.execute(
            "SELECT * FROM lots WHERE sys_sku=? AND lot_code=? AND location=?",
            (sys_sku, lot_code.strip(), location),
        ).fetchone()
        return LotRecord(
            id=int(row["id"]),
            sys_sku=sys_sku,
            lot_code=str(row["lot_code"]),
            qty=int(row["qty"]),
            location=str(row["location"] or ""),
            expiry=str(row["expiry"] or ""),
        )

    def list_serials(self, sys_sku: str = "", status: str = "in_stock") -> list[SerialRecord]:
        sql = "SELECT * FROM serials WHERE 1=1"
        params: list[Any] = []
        if sys_sku:
            sql += " AND sys_sku=?"
            params.append(sys_sku)
        if status:
            sql += " AND status=?"
            params.append(status)
        sql += " ORDER BY serial"
        rows = self._conn.execute(sql, params).fetchall()
        return [
            SerialRecord(
                id=int(r["id"]),
                sys_sku=str(r["sys_sku"]),
                serial=str(r["serial"]),
                location=str(r["location"] or ""),
                status=str(r["status"]),
                lot_code=str(r["lot_code"] or ""),
            )
            for r in rows
        ]

    def add_serial(
        self,
        sys_sku: str,
        serial: str,
        *,
        location: str = "",
        lot_code: str = "",
    ) -> SerialRecord:
        cur = self._conn.execute(
            "INSERT INTO serials(sys_sku, serial, location, status, lot_code) VALUES (?,?,?,?,?)",
            (sys_sku, serial.strip(), location, "in_stock", lot_code),
        )
        self._persist()
        return SerialRecord(
            id=int(cur.lastrowid),
            sys_sku=sys_sku,
            serial=serial.strip(),
            location=location,
            status="in_stock",
            lot_code=lot_code,
        )

    def consume_serial(self, serial: str, *, status: str = "sold") -> None:
        self._conn.execute(
            "UPDATE serials SET status=? WHERE serial=? AND status='in_stock'",
            (status, serial.strip()),
        )
        self._persist()

    def near_expiry_lots(self, *, within_days: int = 30) -> list[LotRecord]:
        today = date.today()
        limit = today + timedelta(days=within_days)
        out = []
        for lot in self.list_lots():
            if not lot.expiry or lot.qty <= 0:
                continue
            try:
                exp = date.fromisoformat(lot.expiry[:10])
            except ValueError:
                continue
            if today <= exp <= limit:
                out.append(lot)
        return out
