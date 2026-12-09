"""FastAPI LAN warehouse server."""

from __future__ import annotations

import socket
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field

from db_store import InventoryError, Item, open_server_warehouse
from permissions import has_perm, perms_for_role

MOBILE_DIR = Path(__file__).resolve().parent / "mobile"

_store = None
_app = FastAPI(title="CUTHULU Warehouse LAN", version="1.5.0")
_app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_store():
    global _store
    if _store is None:
        _store = open_server_warehouse()
        _store.ensure_admin("admin", "admin")
    return _store


def current_user(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Login required")
    token = authorization.split(" ", 1)[1].strip()
    user = get_store().user_for_session(token)
    if not user:
        raise HTTPException(401, "Invalid or expired session")
    return user


def require_perm(perm: str):
    def _dep(user=Depends(current_user)):
        if not has_perm(user.role, perm):
            raise HTTPException(403, f"Missing permission: {perm}")
        return user

    return _dep


class LoginIn(BaseModel):
    username: str
    password: str


class UserIn(BaseModel):
    username: str
    password: str
    role: str = "Clerk"


class PasswordIn(BaseModel):
    password: str


class RoleIn(BaseModel):
    role: str


class ActiveIn(BaseModel):
    active: bool


class CategoryIn(BaseModel):
    name: str
    parent_id: int | None = None


class SupplierIn(BaseModel):
    name: str
    contact: str = ""
    notes: str = ""


class CatalogIn(BaseModel):
    category_id: int | None = None
    supplier_id: int | None = None
    track_mode: str | None = None


class PoIn(BaseModel):
    po_number: str = ""
    supplier_id: int | None = None
    notes: str = ""
    lines: list[dict[str, Any]] = Field(default_factory=list)


class ReceiveIn(BaseModel):
    qty: int
    invoice_no: str = ""


class TransferIn(BaseModel):
    sys_sku: str
    qty: int
    from_location: str
    to_location: str
    note: str = ""


class CountIn(BaseModel):
    name: str = ""
    location: str = ""


class CountQtyIn(BaseModel):
    counted_qty: int


class AdjustIn(BaseModel):
    sys_sku: str
    qty_delta: int
    reason: str = "Adjustment"
    note: str = ""


class DecideIn(BaseModel):
    approve: bool


class LotIn(BaseModel):
    sys_sku: str
    lot_code: str
    qty: int
    location: str = ""
    expiry: str = ""


class SerialIn(BaseModel):
    sys_sku: str
    serial: str
    location: str = ""
    lot_code: str = ""


class MoveIn(BaseModel):
    sku: str
    direction: str
    reason: str
    qty: int
    invoice_no: str = ""
    note: str = ""
    supplier: str = ""


class ItemIn(BaseModel):
    sys_sku: str = ""
    sku: str
    sku_alt: str = ""
    description: str = ""
    description_ar: str = ""
    location: str = ""
    item_type: str = ""
    qty_on_hand: int = 0
    cost: float = 0
    selling_price: float = 0
    min_stock: int = 0
    category_id: int | None = None
    supplier_id: int | None = None
    track_mode: str = "none"


def _item_dict(item: Item) -> dict:
    return asdict(item)


@_app.get("/api/health")
def health():
    store = get_store()
    return {
        "ok": True,
        "items": store.item_count(),
        "users": store.user_count(),
        "host": socket.gethostname(),
    }


@_app.post("/api/login")
def login(body: LoginIn):
    store = get_store()
    user = store.authenticate(body.username, body.password)
    if not user:
        raise HTTPException(401, "Invalid username or password")
    token = store.create_session(user.id)
    return {
        "token": token,
        "user": asdict(user),
        "permissions": sorted(perms_for_role(user.role)),
    }


@_app.post("/api/logout")
def logout(authorization: str | None = Header(default=None), user=Depends(current_user)):
    if authorization and authorization.lower().startswith("bearer "):
        get_store().revoke_session(authorization.split(" ", 1)[1].strip())
    return {"ok": True}


@_app.get("/api/me")
def me(user=Depends(current_user)):
    return {"user": asdict(user), "permissions": sorted(perms_for_role(user.role))}


# ---- Users ----
@_app.get("/api/users")
def users_list(_user=Depends(require_perm("users"))):
    return {"users": [asdict(u) for u in get_store().list_users()]}


@_app.post("/api/users")
def users_create(body: UserIn, _user=Depends(require_perm("users"))):
    try:
        u = get_store().create_user(body.username, body.password, body.role)
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc
    return asdict(u)


@_app.post("/api/users/{user_id}/role")
def users_role(user_id: int, body: RoleIn, _user=Depends(require_perm("users"))):
    get_store().set_user_role(user_id, body.role)
    return {"ok": True}


@_app.post("/api/users/{user_id}/active")
def users_active(user_id: int, body: ActiveIn, _user=Depends(require_perm("users"))):
    get_store().set_user_active(user_id, body.active)
    return {"ok": True}


@_app.post("/api/users/{user_id}/password")
def users_password(user_id: int, body: PasswordIn, _user=Depends(require_perm("users"))):
    get_store().reset_user_password(user_id, body.password)
    return {"ok": True}


# ---- Inventory core ----
@_app.get("/api/items")
def items_list(
    query: str = "",
    location: str = "",
    item_type: str = "",
    category_id: int | None = None,
    supplier_id: int | None = None,
    alert: str = "",
    track_mode: str = "",
    _user=Depends(require_perm("inventory")),
):
    items = get_store().filter_items(
        query=query,
        location=location,
        item_type=item_type,
        category_id=category_id,
        supplier_id=supplier_id,
        alert=alert,
        track_mode=track_mode,
    )
    return {"items": [_item_dict(i) for i in items]}


@_app.get("/api/items/lookup")
def items_lookup(code: str = "", user=Depends(current_user)):
    """Resolve a scanned/typed code to one item (Sys SKU, SKU, or SKU alt)."""
    if not (
        has_perm(user.role, "in")
        or has_perm(user.role, "out")
        or has_perm(user.role, "inventory")
    ):
        raise HTTPException(403, "Missing permission to look up items")
    target = (code or "").strip()
    if not target:
        raise HTTPException(400, "code is required")
    store = get_store()
    try:
        item = store.find_by_code(target)
    except InventoryError as exc:
        raise HTTPException(400, str(exc)) from exc
    if item is None:
        assert store._conn is not None
        row = store._conn.execute(
            "SELECT * FROM items WHERE lower(sku)=lower(?) OR lower(sku_alt)=lower(?) LIMIT 2",
            (target, target),
        ).fetchall()
        if len(row) > 1:
            raise HTTPException(400, f"Ambiguous code '{target}' matches multiple SKUs.")
        if len(row) == 1:
            item = store._row_to_item(row[0])
    if item is None:
        raise HTTPException(404, f"Unknown code: {target}")
    return _item_dict(item)


@_app.get("/api/items/{sys_sku}")
def item_get(sys_sku: str, _user=Depends(require_perm("inventory"))):
    item = get_store().get_by_sys_sku(sys_sku)
    if not item:
        raise HTTPException(404, "Not found")
    return _item_dict(item)


@_app.post("/api/items")
def item_add(body: ItemIn, _user=Depends(require_perm("inventory_edit"))):
    try:
        item = get_store().add_item(
            sys_sku=body.sys_sku or "",
            sku=body.sku,
            sku_alt=body.sku_alt,
            description=body.description,
            description_ar=body.description_ar,
            location=body.location,
            item_type=body.item_type,
            qty_on_hand=body.qty_on_hand,
            cost=body.cost,
            selling_price=body.selling_price,
            min_stock=body.min_stock,
            category_id=body.category_id,
            supplier_id=body.supplier_id,
            track_mode=body.track_mode or "none",
        )
    except InventoryError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _item_dict(item)


@_app.post("/api/items/{sys_sku}/catalog")
def item_catalog(sys_sku: str, body: CatalogIn, _user=Depends(require_perm("catalog"))):
    get_store().set_item_catalog(
        sys_sku,
        category_id=body.category_id,
        supplier_id=body.supplier_id,
        track_mode=body.track_mode,
    )
    return {"ok": True}


@_app.post("/api/move")
def move(body: MoveIn, user=Depends(require_perm("in"))):
    # OUT also allowed for clerks with out perm — check direction
    if body.direction == "OUT" and not has_perm(user.role, "out"):
        raise HTTPException(403, "Missing permission: out")
    if body.direction == "IN" and not has_perm(user.role, "in"):
        raise HTTPException(403, "Missing permission: in")
    try:
        result = get_store().adjust_qty(
            body.sku,
            body.direction,  # type: ignore
            body.reason,  # type: ignore
            body.qty,
            invoice_no=body.invoice_no,
            note=body.note,
            supplier=body.supplier,
        )
        get_store()._conn.execute(
            "UPDATE movements SET user_id=? WHERE id=(SELECT MAX(id) FROM movements)",
            (user.id,),
        )
        get_store()._persist()
    except InventoryError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {
        "item": _item_dict(result.item),
        "direction": result.direction,
        "reason": result.reason,
        "qty": result.qty,
        "qty_before": result.qty_before,
        "qty_after": result.qty_after,
        "invoice_no": result.invoice_no,
    }


@_app.get("/api/dashboard")
def dashboard(period: str = "today", day: str = "", _user=Depends(require_perm("dashboard"))):
    ov = get_store().dashboard_overview(period=period, day=day or None)
    return {
        "stats": asdict(ov.stats),
        "period": ov.period,
        "day": ov.day,
        "in_qty": ov.in_qty,
        "out_qty": ov.out_qty,
        "in_count": ov.in_count,
        "out_count": ov.out_count,
        "inventory_sell_value": ov.inventory_sell_value,
        "zero_count": ov.zero_count,
        "below_min_count": ov.below_min_count,
        "near_min_count": ov.near_min_count,
        "receive_spend": ov.receive_spend,
        "issued_cost": ov.issued_cost,
        "reasons": [asdict(r) for r in ov.reasons],
        "locations_moved": [asdict(r) for r in ov.locations_moved],
        "locations_stock": [asdict(r) for r in ov.locations_stock],
        "recent": [asdict(m) for m in ov.recent],
        "stock_alerts": [
            {"level": a.level, "gap": a.gap, "item": _item_dict(a.item)} for a in ov.stock_alerts
        ],
        "near_expiry": [asdict(l) for l in get_store().near_expiry_lots()],
    }


@_app.get("/api/lots/near-expiry")
def lots_near_expiry(within_days: int = 30, _user=Depends(require_perm("dashboard"))):
    return {"lots": [asdict(l) for l in get_store().near_expiry_lots(within_days=within_days)]}


@_app.get("/api/movements")
def movements(sys_sku: str | None = None, limit: int = 500, _user=Depends(require_perm("audit"))):
    rows = get_store().list_movements(sys_sku=sys_sku, limit=limit)
    return {"movements": [asdict(m) for m in rows]}


# ---- Catalog ----
@_app.get("/api/categories")
def categories(_user=Depends(require_perm("catalog"))):
    return {"categories": [asdict(c) for c in get_store().list_categories()]}


@_app.post("/api/categories")
def categories_add(body: CategoryIn, _user=Depends(require_perm("catalog"))):
    return asdict(get_store().upsert_category(body.name, body.parent_id))


@_app.delete("/api/categories/{cat_id}")
def categories_del(cat_id: int, _user=Depends(require_perm("catalog"))):
    get_store().delete_category(cat_id)
    return {"ok": True}


@_app.get("/api/suppliers")
def suppliers(_user=Depends(require_perm("catalog"))):
    return {"suppliers": [asdict(s) for s in get_store().list_suppliers()]}


@_app.post("/api/suppliers")
def suppliers_add(body: SupplierIn, _user=Depends(require_perm("catalog"))):
    return asdict(get_store().upsert_supplier(body.name, body.contact, body.notes))


@_app.delete("/api/suppliers/{sid}")
def suppliers_del(sid: int, _user=Depends(require_perm("catalog"))):
    get_store().delete_supplier(sid)
    return {"ok": True}


# ---- Purchasing ----
@_app.get("/api/purchase-orders")
def po_list(_user=Depends(require_perm("purchasing"))):
    return {"orders": [asdict(p) for p in get_store().list_purchase_orders()]}


@_app.post("/api/purchase-orders")
def po_create(body: PoIn, user=Depends(require_perm("purchasing"))):
    po = get_store().create_purchase_order(
        body.po_number,
        supplier_id=body.supplier_id,
        notes=body.notes,
        created_by=user.id,
        lines=body.lines,
    )
    return asdict(po)


@_app.get("/api/reorder-lines")
def reorder_lines(_user=Depends(require_perm("purchasing"))):
    return {"lines": get_store().list_reorder_lines()}


@_app.post("/api/purchase-orders/from-reorder")
def po_from_reorder(
    supplier_id: int | None = None,
    user=Depends(require_perm("purchasing")),
):
    try:
        po = get_store().create_reorder_po(supplier_id=supplier_id, created_by=user.id)
    except InventoryError as exc:
        raise HTTPException(400, str(exc)) from exc
    return asdict(po)


@_app.get("/api/purchase-orders/{po_id}/lines")
def po_lines(po_id: int, _user=Depends(require_perm("purchasing"))):
    return {"lines": [asdict(l) for l in get_store().list_po_lines(po_id)]}


@_app.post("/api/purchase-orders/{po_id}/status")
def po_status(po_id: int, status: str, _user=Depends(require_perm("purchasing"))):
    get_store().set_po_status(po_id, status)
    return {"ok": True}


@_app.post("/api/purchase-orders/{po_id}/lines/{line_id}/receive")
def po_receive(po_id: int, line_id: int, body: ReceiveIn, user=Depends(require_perm("receive_po"))):
    try:
        result = get_store().receive_po_line(
            po_id, line_id, body.qty, invoice_no=body.invoice_no, user_id=user.id
        )
    except InventoryError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"item": _item_dict(result.item), "qty_after": result.qty_after}


# ---- Transfers / counts / adjustments ----
@_app.get("/api/transfers")
def transfers(_user=Depends(require_perm("transfers"))):
    return {"transfers": [asdict(t) for t in get_store().list_transfers()]}


@_app.post("/api/transfers")
def transfers_add(body: TransferIn, user=Depends(require_perm("transfers"))):
    try:
        t = get_store().transfer_stock(
            body.sys_sku,
            body.qty,
            body.from_location,
            body.to_location,
            user_id=user.id,
            note=body.note,
        )
    except InventoryError as exc:
        raise HTTPException(400, str(exc)) from exc
    return asdict(t)


@_app.get("/api/counts")
def counts(_user=Depends(require_perm("counts"))):
    return {"counts": [asdict(c) for c in get_store().list_cycle_counts()]}


@_app.post("/api/counts")
def counts_create(body: CountIn, user=Depends(require_perm("counts"))):
    return asdict(
        get_store().create_cycle_count(body.name, created_by=user.id, location=body.location)
    )


@_app.get("/api/counts/{count_id}/lines")
def counts_lines(count_id: int, _user=Depends(require_perm("counts"))):
    return {"lines": [asdict(l) for l in get_store().list_cycle_count_lines(count_id)]}


@_app.post("/api/counts/lines/{line_id}")
def counts_set(line_id: int, body: CountQtyIn, _user=Depends(require_perm("counts"))):
    get_store().set_count_qty(line_id, body.counted_qty)
    return {"ok": True}


@_app.post("/api/counts/{count_id}/post")
def counts_post(count_id: int, user=Depends(require_perm("approve"))):
    n = get_store().post_cycle_count(count_id, user_id=user.id)
    return {"posted_lines": n}


@_app.get("/api/adjustments")
def adjustments(status: str = "", _user=Depends(require_perm("approve"))):
    return {"adjustments": [asdict(a) for a in get_store().list_adjustments(status)]}


@_app.post("/api/adjustments")
def adjustments_add(body: AdjustIn, user=Depends(require_perm("inventory_edit"))):
    return asdict(
        get_store().request_adjustment(
            body.sys_sku,
            body.qty_delta,
            reason=body.reason,
            note=body.note,
            created_by=user.id,
        )
    )


@_app.post("/api/adjustments/{adj_id}/decide")
def adjustments_decide(adj_id: int, body: DecideIn, user=Depends(require_perm("approve"))):
    try:
        get_store().decide_adjustment(adj_id, approve=body.approve, decided_by=user.id)
    except InventoryError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True}


# ---- Lots / serials ----
@_app.get("/api/lots")
def lots(sys_sku: str = "", _user=Depends(require_perm("inventory"))):
    return {"lots": [asdict(l) for l in get_store().list_lots(sys_sku)]}


@_app.post("/api/lots")
def lots_add(body: LotIn, _user=Depends(require_perm("inventory_edit"))):
    return asdict(
        get_store().upsert_lot(
            body.sys_sku,
            body.lot_code,
            body.qty,
            location=body.location,
            expiry=body.expiry,
        )
    )


@_app.get("/api/serials")
def serials(sys_sku: str = "", status: str = "in_stock", _user=Depends(require_perm("inventory"))):
    return {"serials": [asdict(s) for s in get_store().list_serials(sys_sku, status)]}


@_app.post("/api/serials")
def serials_add(body: SerialIn, _user=Depends(require_perm("inventory_edit"))):
    try:
        return asdict(
            get_store().add_serial(
                body.sys_sku, body.serial, location=body.location, lot_code=body.lot_code
            )
        )
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc


@_app.get("/m", include_in_schema=False)
def mobile_root():
    """Phone In/Out scan app entry."""
    index = MOBILE_DIR / "index.html"
    if not index.is_file():
        raise HTTPException(404, "Mobile scan page not installed")
    return FileResponse(index)


@_app.get("/m/", include_in_schema=False)
def mobile_root_slash():
    return RedirectResponse("/m", status_code=307)


@_app.get("/m/{asset_path:path}", include_in_schema=False)
def mobile_asset(asset_path: str):
    if not asset_path or asset_path.endswith("/"):
        return RedirectResponse("/m", status_code=307)
    target = (MOBILE_DIR / asset_path).resolve()
    root = MOBILE_DIR.resolve()
    if not str(target).startswith(str(root)) or not target.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(target)


def create_app():
    get_store()
    return _app


app = _app
