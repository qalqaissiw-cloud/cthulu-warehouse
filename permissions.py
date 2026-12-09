"""Role and permission flags for LAN multi-user access."""

from __future__ import annotations

from typing import Iterable

# Page / feature permissions
PERM_DASHBOARD = "dashboard"
PERM_INVENTORY = "inventory"
PERM_INVENTORY_EDIT = "inventory_edit"
PERM_IN = "in"
PERM_OUT = "out"
PERM_REPORTS = "reports"
PERM_TRENDS = "trends"
PERM_AUDIT = "audit"
PERM_INVOICES = "invoices"
PERM_SETTINGS = "settings"
PERM_USERS = "users"
PERM_CATALOG = "catalog"
PERM_PURCHASING = "purchasing"
PERM_RECEIVE_PO = "receive_po"
PERM_TRANSFERS = "transfers"
PERM_COUNTS = "counts"
PERM_APPROVE = "approve"
PERM_HOST = "host"

ALL_PERMS: tuple[str, ...] = (
    PERM_DASHBOARD,
    PERM_INVENTORY,
    PERM_INVENTORY_EDIT,
    PERM_IN,
    PERM_OUT,
    PERM_REPORTS,
    PERM_TRENDS,
    PERM_AUDIT,
    PERM_INVOICES,
    PERM_SETTINGS,
    PERM_USERS,
    PERM_CATALOG,
    PERM_PURCHASING,
    PERM_RECEIVE_PO,
    PERM_TRANSFERS,
    PERM_COUNTS,
    PERM_APPROVE,
    PERM_HOST,
)

ROLE_PERMS: dict[str, frozenset[str]] = {
    "Admin": frozenset(ALL_PERMS),
    "Manager": frozenset(
        {
            PERM_DASHBOARD,
            PERM_INVENTORY,
            PERM_INVENTORY_EDIT,
            PERM_IN,
            PERM_OUT,
            PERM_REPORTS,
            PERM_TRENDS,
            PERM_AUDIT,
            PERM_INVOICES,
            PERM_SETTINGS,
            PERM_CATALOG,
            PERM_PURCHASING,
            PERM_RECEIVE_PO,
            PERM_TRANSFERS,
            PERM_COUNTS,
            PERM_APPROVE,
        }
    ),
    "Clerk": frozenset(
        {
            PERM_DASHBOARD,
            PERM_INVENTORY,
            PERM_IN,
            PERM_OUT,
            PERM_REPORTS,
            PERM_INVOICES,
            PERM_RECEIVE_PO,
            PERM_TRANSFERS,
            PERM_COUNTS,
        }
    ),
    "Viewer": frozenset(
        {
            PERM_DASHBOARD,
            PERM_INVENTORY,
            PERM_REPORTS,
            PERM_TRENDS,
            PERM_AUDIT,
            PERM_INVOICES,
        }
    ),
}

ROLES = tuple(ROLE_PERMS.keys())

# Nav page → required permission
PAGE_PERMS: dict[str, str] = {
    "Dashboard": PERM_DASHBOARD,
    "In": PERM_IN,
    "Out": PERM_OUT,
    "Inventory": PERM_INVENTORY,
    "Catalog": PERM_CATALOG,
    "Purchasing": PERM_PURCHASING,
    "Counts": PERM_COUNTS,
    "Reports": PERM_REPORTS,
    "Trends": PERM_TRENDS,
    "Audit": PERM_AUDIT,
    "Invoices": PERM_INVOICES,
    "Users": PERM_USERS,
    "Settings": PERM_SETTINGS,
}


def perms_for_role(role: str) -> frozenset[str]:
    return ROLE_PERMS.get(role, ROLE_PERMS["Viewer"])


def has_perm(role: str, perm: str) -> bool:
    return perm in perms_for_role(role)


def can_open_page(role: str, page: str) -> bool:
    need = PAGE_PERMS.get(page)
    if not need:
        return True
    return has_perm(role, need)


def filter_pages(role: str, pages: Iterable[str]) -> list[str]:
    return [p for p in pages if can_open_page(role, p)]
