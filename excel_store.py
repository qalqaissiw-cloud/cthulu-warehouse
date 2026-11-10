"""Excel-backed inventory store for the scanner app."""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, Alignment
from openpyxl.worksheet.worksheet import Worksheet

Direction = Literal["IN", "OUT"]
Reason = Literal["Receiving", "Selling", "Workshop", "Garage"]

INVENTORY_HEADERS = [
    "SKU",
    "Description",
    "Cost",
    "SellingPrice",
    "QtyOnHand",
    "Location",
]
MOVEMENT_HEADERS = [
    "Timestamp",
    "SKU",
    "Direction",
    "Reason",
    "Qty",
    "QtyBefore",
    "QtyAfter",
    "Location",
]

LOC_PREFIX = "LOC:"


@dataclass
class Item:
    sku: str
    description: str
    cost: float
    selling_price: float
    qty_on_hand: int
    location: str
    row: int


@dataclass
class MovementResult:
    item: Item
    direction: Direction
    reason: Reason
    qty: int
    qty_before: int
    qty_after: int


@dataclass
class MovementRecord:
    """One row from the Movements audit sheet."""

    timestamp: str
    sku: str
    direction: str
    reason: str
    qty: int
    qty_before: int
    qty_after: int
    location: str
    row: int


class InventoryError(Exception):
    """User-facing inventory / workbook error."""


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


def _header_map(ws: Worksheet) -> dict[str, int]:
    headers: dict[str, int] = {}
    for col in range(1, ws.max_column + 1):
        value = ws.cell(1, col).value
        if value is None:
            continue
        headers[str(value).strip()] = col
    return headers


def _require_headers(ws: Worksheet, required: list[str], sheet_name: str) -> dict[str, int]:
    headers = _header_map(ws)
    missing = [h for h in required if h not in headers]
    if missing:
        raise InventoryError(
            f"Sheet '{sheet_name}' is missing columns: {', '.join(missing)}"
        )
    return headers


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


def create_template_workbook(path: Path) -> None:
    """Create a fresh workbook with Inventory + Movements sheets."""
    wb = Workbook()
    inv = wb.active
    inv.title = "Inventory"
    inv.append(INVENTORY_HEADERS)
    for col in range(1, len(INVENTORY_HEADERS) + 1):
        cell = inv.cell(1, col)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center")

    mov = wb.create_sheet("Movements")
    mov.append(MOVEMENT_HEADERS)
    for col in range(1, len(MOVEMENT_HEADERS) + 1):
        cell = mov.cell(1, col)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center")

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


class ExcelStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._wb = None
        self._inv: Worksheet | None = None
        self._mov: Worksheet | None = None
        self._inv_headers: dict[str, int] = {}
        self._mov_headers: dict[str, int] = {}

    def open(self) -> None:
        if not self.path.exists():
            raise InventoryError(f"Workbook not found: {self.path}")
        try:
            self._wb = load_workbook(self.path)
        except PermissionError as exc:
            raise InventoryError(
                "Cannot open the workbook. Close it in Excel and try again."
            ) from exc
        except Exception as exc:  # noqa: BLE001 - surface as clear UI error
            raise InventoryError(f"Failed to open workbook: {exc}") from exc

        if "Inventory" not in self._wb.sheetnames:
            raise InventoryError("Workbook is missing an 'Inventory' sheet.")
        if "Movements" not in self._wb.sheetnames:
            raise InventoryError("Workbook is missing a 'Movements' sheet.")

        self._inv = self._wb["Inventory"]
        self._mov = self._wb["Movements"]
        self._inv_headers = _require_headers(self._inv, INVENTORY_HEADERS, "Inventory")
        self._mov_headers = _require_headers(self._mov, MOVEMENT_HEADERS, "Movements")

    def close(self) -> None:
        if self._wb is not None:
            self._wb.close()
        self._wb = None
        self._inv = None
        self._mov = None

    def reload(self) -> None:
        self.close()
        self.open()

    def save(self) -> None:
        if self._wb is None:
            raise InventoryError("Workbook is not open.")
        try:
            self._wb.save(self.path)
        except PermissionError as exc:
            raise InventoryError(
                "Cannot save the workbook. Close it in Excel and try again."
            ) from exc

    def _row_to_item(self, row: int) -> Item:
        assert self._inv is not None
        h = self._inv_headers
        sku = self._inv.cell(row, h["SKU"]).value
        if sku is None or str(sku).strip() == "":
            raise InventoryError(f"Empty SKU on Inventory row {row}.")
        return Item(
            sku=str(sku).strip(),
            description=str(self._inv.cell(row, h["Description"]).value or "").strip(),
            cost=_as_float(self._inv.cell(row, h["Cost"]).value, "Cost"),
            selling_price=_as_float(
                self._inv.cell(row, h["SellingPrice"]).value, "SellingPrice"
            ),
            qty_on_hand=_as_int(self._inv.cell(row, h["QtyOnHand"]).value, "QtyOnHand"),
            location=str(self._inv.cell(row, h["Location"]).value or "").strip(),
            row=row,
        )

    def find_sku(self, sku: str) -> Item | None:
        assert self._inv is not None
        target = sku.strip()
        if not target:
            return None
        h = self._inv_headers
        for row in range(2, self._inv.max_row + 1):
            value = self._inv.cell(row, h["SKU"]).value
            if value is None:
                continue
            if str(value).strip() == target:
                return self._row_to_item(row)
        return None

    def list_by_location(self, location: str) -> list[Item]:
        assert self._inv is not None
        target = location.strip()
        if not target:
            return []
        h = self._inv_headers
        items: list[Item] = []
        for row in range(2, self._inv.max_row + 1):
            value = self._inv.cell(row, h["Location"]).value
            if value is None:
                continue
            if str(value).strip().upper() == target.upper():
                items.append(self._row_to_item(row))
        return items

    def list_all(self) -> list[Item]:
        """Return every inventory row with a SKU."""
        assert self._inv is not None
        h = self._inv_headers
        items: list[Item] = []
        for row in range(2, self._inv.max_row + 1):
            value = self._inv.cell(row, h["SKU"]).value
            if value is None or str(value).strip() == "":
                continue
            items.append(self._row_to_item(row))
        return items

    def list_movements(self) -> list[MovementRecord]:
        """Return movement/audit rows, newest first."""
        assert self._mov is not None
        h = self._mov_headers
        records: list[MovementRecord] = []
        for row in range(2, self._mov.max_row + 1):
            sku = self._mov.cell(row, h["SKU"]).value
            ts = self._mov.cell(row, h["Timestamp"]).value
            if (sku is None or str(sku).strip() == "") and (
                ts is None or str(ts).strip() == ""
            ):
                continue
            if isinstance(ts, datetime):
                timestamp = ts.strftime("%Y-%m-%d %H:%M:%S")
            else:
                timestamp = str(ts or "").strip()
            records.append(
                MovementRecord(
                    timestamp=timestamp,
                    sku=str(sku or "").strip(),
                    direction=str(self._mov.cell(row, h["Direction"]).value or "").strip(),
                    reason=str(self._mov.cell(row, h["Reason"]).value or "").strip(),
                    qty=_as_int(self._mov.cell(row, h["Qty"]).value, "Qty"),
                    qty_before=_as_int(
                        self._mov.cell(row, h["QtyBefore"]).value, "QtyBefore"
                    ),
                    qty_after=_as_int(
                        self._mov.cell(row, h["QtyAfter"]).value, "QtyAfter"
                    ),
                    location=str(self._mov.cell(row, h["Location"]).value or "").strip(),
                    row=row,
                )
            )
        records.reverse()
        return records

    def _append_movement(
        self,
        *,
        sku: str,
        direction: Direction,
        reason: Reason,
        qty: int,
        qty_before: int,
        qty_after: int,
        location: str,
    ) -> None:
        assert self._mov is not None
        h = self._mov_headers
        # Find next empty row (after header), allowing sparse sheets
        next_row = self._mov.max_row + 1
        # If sheet only has header, max_row is 1 → next is 2
        if self._mov.max_row == 1 and self._mov.cell(1, 1).value is None:
            next_row = 1

        values = {
            "Timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "SKU": sku,
            "Direction": direction,
            "Reason": reason,
            "Qty": qty,
            "QtyBefore": qty_before,
            "QtyAfter": qty_after,
            "Location": location,
        }
        for name, value in values.items():
            self._mov.cell(next_row, h[name], value)

    def adjust_qty(
        self,
        sku: str,
        direction: Direction,
        reason: Reason,
        qty: int,
    ) -> MovementResult:
        if qty <= 0:
            raise InventoryError("Quantity must be a positive whole number.")
        if direction == "IN" and reason != "Receiving":
            raise InventoryError("IN movements must use reason Receiving.")
        if direction == "OUT" and reason not in ("Selling", "Workshop", "Garage"):
            raise InventoryError("OUT reason must be Selling, Workshop, or Garage.")

        item = self.find_sku(sku)
        if item is None:
            raise InventoryError(f"Unknown SKU: {sku}")

        assert self._inv is not None
        qty_before = item.qty_on_hand
        if direction == "IN":
            qty_after = qty_before + qty
        else:
            if qty > qty_before:
                raise InventoryError(
                    f"Insufficient stock for {sku}: on hand {qty_before}, requested {qty}."
                )
            qty_after = qty_before - qty

        self._inv.cell(item.row, self._inv_headers["QtyOnHand"], qty_after)
        self._append_movement(
            sku=item.sku,
            direction=direction,
            reason=reason,
            qty=qty,
            qty_before=qty_before,
            qty_after=qty_after,
            location=item.location,
        )
        self.save()

        updated = copy(item)
        updated.qty_on_hand = qty_after
        return MovementResult(
            item=updated,
            direction=direction,
            reason=reason,
            qty=qty,
            qty_before=qty_before,
            qty_after=qty_after,
        )
