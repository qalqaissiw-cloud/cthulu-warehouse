"""HTTP client + RemoteStore for LAN multi-user mode."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from db_store import (
    DashboardOverview,
    DashboardStats,
    InventoryError,
    Item,
    MovementRecord,
    StockAlert,
)
from store_ext import (
    AdjustmentRequest,
    CategoryRecord,
    CycleCount,
    CycleCountLine,
    LotRecord,
    PurchaseOrder,
    PurchaseOrderLine,
    SerialRecord,
    SupplierRecord,
    TransferRecord,
    UserRecord,
)


@dataclass
class SessionInfo:
    token: str
    user: UserRecord
    permissions: set[str]
    base_url: str


def _lan_httpx_kwargs(base_url: str | None = None) -> dict[str, Any]:
    """LAN hosts use a self-signed cert; skip CA verify for https:// URLs only."""
    kwargs: dict[str, Any] = {"timeout": 30.0}
    if base_url and base_url.lower().startswith("https://"):
        kwargs["verify"] = False
    return kwargs


class RemoteStore:
    """Subset of WarehouseStore operations over HTTP."""

    def __init__(self, base_url: str, token: str, user: UserRecord, permissions: set[str]):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.user = user
        self.permissions = permissions
        self.path = f"LAN:{self.base_url}"
        self.plain = True
        self._client = httpx.Client(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {self.token}"},
            **_lan_httpx_kwargs(self.base_url),
        )

    def close(self) -> None:
        try:
            self._client.post("/api/logout")
        except Exception:
            pass
        self._client.close()

    def _get(self, path: str, **params) -> dict:
        r = self._client.get(path, params={k: v for k, v in params.items() if v is not None and v != ""})
        if r.status_code >= 400:
            raise InventoryError(r.json().get("detail", r.text) if r.headers.get("content-type", "").startswith("application/json") else r.text)
        return r.json()

    def _post(self, path: str, json: dict | None = None, **params) -> dict:
        r = self._client.post(path, json=json or {}, params=params)
        if r.status_code >= 400:
            detail = r.text
            try:
                detail = r.json().get("detail", detail)
            except Exception:
                pass
            raise InventoryError(str(detail))
        return r.json()

    def _delete(self, path: str) -> dict:
        r = self._client.delete(path)
        if r.status_code >= 400:
            raise InventoryError(r.text)
        return r.json() if r.content else {"ok": True}

    @staticmethod
    def _item(d: dict) -> Item:
        return Item(
            sys_sku=str(d.get("sys_sku") or ""),
            sku=str(d.get("sku") or ""),
            sku_alt=str(d.get("sku_alt") or ""),
            description=str(d.get("description") or ""),
            description_ar=str(d.get("description_ar") or ""),
            cost=float(d.get("cost") or 0),
            selling_price=float(d.get("selling_price") or 0),
            qty_on_hand=int(d.get("qty_on_hand") or 0),
            location=str(d.get("location") or ""),
            item_type=str(d.get("item_type") or ""),
            min_stock=int(d.get("min_stock") or 0),
            row=int(d.get("row") or 0),
            category_id=d.get("category_id"),
            supplier_id=d.get("supplier_id"),
            track_mode=str(d.get("track_mode") or "none"),
        )

    def item_count(self) -> int:
        return int(self._get("/api/health").get("items") or 0)

    def list_all(self) -> list[Item]:
        return [self._item(i) for i in self._get("/api/items").get("items", [])]

    def filter_items(self, **kwargs) -> list[Item]:
        return [self._item(i) for i in self._get("/api/items", **kwargs).get("items", [])]

    def get_by_sys_sku(self, sys_sku: str) -> Item | None:
        try:
            return self._item(self._get(f"/api/items/{sys_sku}"))
        except InventoryError:
            return None

    def find_by_code(self, code: str) -> Item | None:
        items = self.filter_items(query=code)
        for it in items:
            if it.sys_sku == code or it.sku == code or it.sku_alt == code:
                return it
        return items[0] if len(items) == 1 else None

    def list_stock_alerts(self, **_kwargs):
        data = self._get("/api/dashboard")
        return [
            StockAlert(item=self._item(a["item"]), level=a["level"], gap=a["gap"])
            for a in data.get("stock_alerts", [])
        ]

    def dashboard_overview(self, period: str = "today", day: str | None = None):
        from db_store import (
            LocationMoveBreakdown,
            LocationStockBreakdown,
            ReasonBreakdown,
        )

        data = self._get("/api/dashboard", period=period, day=day or "")
        stats = DashboardStats(**data["stats"])
        alerts = [
            StockAlert(item=self._item(a["item"]), level=a["level"], gap=a["gap"])
            for a in data.get("stock_alerts", [])
        ]
        recent = []
        for m in data.get("recent") or []:
            try:
                recent.append(MovementRecord(**{k: m.get(k) for k in MovementRecord.__dataclass_fields__}))
            except Exception:
                pass
        return DashboardOverview(
            stats=stats,
            period=data.get("period") or period,
            day=data.get("day") or "",
            in_qty=int(data.get("in_qty") or 0),
            out_qty=int(data.get("out_qty") or 0),
            in_count=int(data.get("in_count") or 0),
            out_count=int(data.get("out_count") or 0),
            reasons=[ReasonBreakdown(**r) for r in data.get("reasons") or []],
            locations_moved=[LocationMoveBreakdown(**r) for r in data.get("locations_moved") or []],
            locations_stock=[LocationStockBreakdown(**r) for r in data.get("locations_stock") or []],
            recent=recent,
            stock_alerts=alerts,
            inventory_sell_value=float(data.get("inventory_sell_value") or 0),
            zero_count=int(data.get("zero_count") or 0),
            below_min_count=int(data.get("below_min_count") or 0),
            near_min_count=int(data.get("near_min_count") or 0),
            receive_spend=float(data.get("receive_spend") or 0),
            issued_cost=float(data.get("issued_cost") or 0),
        )

    def list_movements(self, *, sys_sku: str | None = None, limit: int = 5000):
        data = self._get("/api/movements", sys_sku=sys_sku, limit=limit)
        out = []
        for m in data.get("movements", []):
            out.append(MovementRecord(**{k: m.get(k) for k in MovementRecord.__dataclass_fields__}))
        return out

    def adjust_qty(self, sku, direction, reason, qty, **kwargs):
        from db_store import MovementResult

        data = self._post(
            "/api/move",
            {
                "sku": sku,
                "direction": direction,
                "reason": reason,
                "qty": qty,
                "invoice_no": kwargs.get("invoice_no", ""),
                "note": kwargs.get("note", ""),
                "supplier": kwargs.get("supplier", ""),
            },
        )
        return MovementResult(
            item=self._item(data["item"]),
            direction=data["direction"],
            reason=data["reason"],
            qty=data["qty"],
            qty_before=data["qty_before"],
            qty_after=data["qty_after"],
            invoice_no=data.get("invoice_no", ""),
        )

    # passthroughs used by UI — raise clear errors if missing remotely
    def list_users(self) -> list[UserRecord]:
        return [UserRecord(**u) for u in self._get("/api/users")["users"]]

    def create_user(self, username, password, role="Clerk"):
        return UserRecord(**self._post("/api/users", {"username": username, "password": password, "role": role}))

    def list_categories(self):
        return [CategoryRecord(**c) for c in self._get("/api/categories")["categories"]]

    def upsert_category(self, name, parent_id=None):
        return CategoryRecord(**self._post("/api/categories", {"name": name, "parent_id": parent_id}))

    def delete_category(self, cat_id):
        self._delete(f"/api/categories/{cat_id}")

    def list_suppliers(self):
        return [SupplierRecord(**s) for s in self._get("/api/suppliers")["suppliers"]]

    def upsert_supplier(self, name, contact="", notes=""):
        return SupplierRecord(**self._post("/api/suppliers", {"name": name, "contact": contact, "notes": notes}))

    def delete_supplier(self, sid):
        self._delete(f"/api/suppliers/{sid}")

    def list_purchase_orders(self):
        return [PurchaseOrder(**p) for p in self._get("/api/purchase-orders")["orders"]]

    def create_purchase_order(self, po_number="", **kwargs):
        return PurchaseOrder(
            **self._post(
                "/api/purchase-orders",
                {
                    "po_number": po_number,
                    "supplier_id": kwargs.get("supplier_id"),
                    "notes": kwargs.get("notes", ""),
                    "lines": kwargs.get("lines") or [],
                },
            )
        )

    def list_reorder_lines(self):
        return self._get("/api/reorder-lines").get("lines") or []

    def create_reorder_po(self, *, supplier_id=None, created_by=None, notes=""):
        params = {}
        if supplier_id is not None:
            params["supplier_id"] = supplier_id
        return PurchaseOrder(**self._post("/api/purchase-orders/from-reorder", None, **params))

    def list_po_lines(self, po_id):
        return [PurchaseOrderLine(**l) for l in self._get(f"/api/purchase-orders/{po_id}/lines")["lines"]]

    def receive_po_line(self, po_id, line_id, qty, **kwargs):
        return self._post(
            f"/api/purchase-orders/{po_id}/lines/{line_id}/receive",
            {"qty": qty, "invoice_no": kwargs.get("invoice_no", "")},
        )

    def list_transfers(self):
        return [TransferRecord(**t) for t in self._get("/api/transfers")["transfers"]]

    def transfer_stock(self, *args, **kwargs):
        sys_sku, qty, from_location, to_location = args[:4]
        return TransferRecord(
            **self._post(
                "/api/transfers",
                {
                    "sys_sku": sys_sku,
                    "qty": qty,
                    "from_location": from_location,
                    "to_location": to_location,
                    "note": kwargs.get("note", ""),
                },
            )
        )

    def list_cycle_counts(self):
        return [CycleCount(**c) for c in self._get("/api/counts")["counts"]]

    def create_cycle_count(self, name="", **kwargs):
        return CycleCount(**self._post("/api/counts", {"name": name, "location": kwargs.get("location", "")}))

    def list_cycle_count_lines(self, count_id):
        return [CycleCountLine(**l) for l in self._get(f"/api/counts/{count_id}/lines")["lines"]]

    def set_count_qty(self, line_id, counted_qty):
        self._post(f"/api/counts/lines/{line_id}", {"counted_qty": counted_qty})

    def post_cycle_count(self, count_id, **_kwargs):
        return int(self._post(f"/api/counts/{count_id}/post").get("posted_lines") or 0)

    def list_adjustments(self, status=""):
        return [AdjustmentRequest(**a) for a in self._get("/api/adjustments", status=status)["adjustments"]]

    def request_adjustment(self, sys_sku, qty_delta, **kwargs):
        return AdjustmentRequest(
            **self._post(
                "/api/adjustments",
                {
                    "sys_sku": sys_sku,
                    "qty_delta": qty_delta,
                    "reason": kwargs.get("reason", "Adjustment"),
                    "note": kwargs.get("note", ""),
                },
            )
        )

    def decide_adjustment(self, adj_id, *, approve, **_kwargs):
        self._post(f"/api/adjustments/{adj_id}/decide", {"approve": approve})

    def list_lots(self, sys_sku=""):
        return [LotRecord(**l) for l in self._get("/api/lots", sys_sku=sys_sku)["lots"]]

    def upsert_lot(self, *args, **kwargs):
        sys_sku, lot_code, qty = args[:3]
        return LotRecord(
            **self._post(
                "/api/lots",
                {
                    "sys_sku": sys_sku,
                    "lot_code": lot_code,
                    "qty": qty,
                    "location": kwargs.get("location", ""),
                    "expiry": kwargs.get("expiry", ""),
                },
            )
        )

    def list_serials(self, sys_sku="", status="in_stock"):
        return [SerialRecord(**s) for s in self._get("/api/serials", sys_sku=sys_sku, status=status)["serials"]]

    def add_serial(self, *args, **kwargs):
        sys_sku, serial = args[:2]
        return SerialRecord(
            **self._post(
                "/api/serials",
                {
                    "sys_sku": sys_sku,
                    "serial": serial,
                    "location": kwargs.get("location", ""),
                    "lot_code": kwargs.get("lot_code", ""),
                },
            )
        )

    def near_expiry_lots(self, **kwargs):
        within = int(kwargs.get("within_days") or 30)
        data = self._get("/api/lots/near-expiry", within_days=within)
        return [LotRecord(**l) for l in data.get("lots", [])]

    def set_item_catalog(self, sys_sku, **kwargs):
        self._post(f"/api/items/{sys_sku}/catalog", kwargs)

    def list_by_location(self, location: str):
        return self.filter_items(location=location)

    def list_locations(self):
        locs: dict[str, int] = {}
        for it in self.list_all():
            if it.location:
                locs[it.location] = locs.get(it.location, 0) + 1
        return sorted(locs.items())

    def needs_seed(self) -> bool:
        return self.item_count() == 0

    def get_meta(self, key: str, default: str = "") -> str:
        return default

    def list_movements_for_date(self, day: str):
        return [m for m in self.list_movements(limit=2000) if (m.timestamp or "").startswith(day)]

    def daily_summary(self, day: str):
        from db_store import DailySummary

        movs = self.list_movements_for_date(day)
        in_qty = sum(m.qty for m in movs if m.direction == "IN")
        out_qty = sum(m.qty for m in movs if m.direction == "OUT")
        return DailySummary(
            date=day,
            in_qty=in_qty,
            out_qty=out_qty,
            in_count=sum(1 for m in movs if m.direction == "IN"),
            out_count=sum(1 for m in movs if m.direction == "OUT"),
            by_reason={},
        )

    def trend_forecast(self):
        from db_store import TrendForecast

        return TrendForecast(
            ready=False,
            message="Trends use the host offline vault history — open Reports on the host for full charts.",
            months_used=[],
            pred_in=0,
            pred_out=0,
            pred_net=0,
            history=[],
            sku_rows=[],
        )

    def list_invoices(self, query: str = ""):
        return []

    def get_invoice(self, invoice_no: str):
        return None

    def export_inventory(self, path):
        raise InventoryError("Export from the host offline session for now.")

    def export_daily_report(self, path, day):
        raise InventoryError("Export from the host offline session for now.")

    def backup_vault(self, dest):
        raise InventoryError("Run backup on the host PC (offline or while hosting).")

    def restore_vault(self, src):
        raise InventoryError("Run restore on the host PC (offline or while hosting).")

    def get_meta(self, key, default=""):
        return default

    def set_meta(self, key, value):
        raise InventoryError("Meta updates require the host offline session.")

    def add_item(self, **kwargs):
        data = self._post(
            "/api/items",
            {
                "sys_sku": kwargs.get("sys_sku", ""),
                "sku": kwargs.get("sku", ""),
                "sku_alt": kwargs.get("sku_alt", ""),
                "description": kwargs.get("description", ""),
                "description_ar": kwargs.get("description_ar", ""),
                "location": kwargs.get("location", ""),
                "item_type": kwargs.get("item_type", ""),
                "qty_on_hand": int(kwargs.get("qty_on_hand") or 0),
                "cost": float(kwargs.get("cost") or 0),
                "selling_price": float(kwargs.get("selling_price") or 0),
                "min_stock": int(kwargs.get("min_stock") or 0),
                "category_id": kwargs.get("category_id"),
                "supplier_id": kwargs.get("supplier_id"),
                "track_mode": kwargs.get("track_mode", "none"),
            },
        )
        return self._item(data)

    def set_user_role(self, user_id, role):
        self._post(f"/api/users/{user_id}/role", {"role": role})

    def set_user_active(self, user_id, active):
        self._post(f"/api/users/{user_id}/active", {"active": active})

    def reset_user_password(self, user_id, password):
        self._post(f"/api/users/{user_id}/password", {"password": password})

    def set_po_status(self, po_id, status):
        self._post(f"/api/purchase-orders/{po_id}/status", status=status)


def login_remote(base_url: str, username: str, password: str) -> SessionInfo:
    base = base_url.rstrip("/")
    kwargs = _lan_httpx_kwargs(base)
    kwargs["timeout"] = 20.0
    with httpx.Client(base_url=base, **kwargs) as client:
        r = client.post("/api/login", json={"username": username, "password": password})
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except Exception:
                detail = r.text
            raise InventoryError(str(detail))
        data = r.json()
    user = UserRecord(**data["user"])
    return SessionInfo(
        token=data["token"],
        user=user,
        permissions=set(data.get("permissions") or []),
        base_url=base,
    )


def probe_server(base_url: str) -> dict[str, Any]:
    base = base_url.rstrip("/")
    kwargs = _lan_httpx_kwargs(base)
    kwargs["timeout"] = 5.0
    with httpx.Client(**kwargs) as client:
        r = client.get(base + "/api/health")
        r.raise_for_status()
        return r.json()
