"""Tk pages + login for LAN multi-user and full inventory modules."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from typing import Any

from permissions import ROLES


def show_connection_dialog(app) -> str | None:
    """Full-window login gate. Returns 'offline', (url, user, pass), or None if cancelled."""
    brand = __import__("brand", fromlist=["get_brand"]).get_brand()
    C = brand.colors
    mode: dict[str, Any] = {"value": None}
    done = tk.BooleanVar(master=app, value=False)
    finished = {"done": False}

    # Opaque cover so the unfinished shell never shows behind the gate
    overlay = tk.Frame(app, bg=C["bg"], highlightthickness=0)
    overlay.place(x=0, y=0, relwidth=1, relheight=1)
    overlay.lift()
    overlay.update_idletasks()

    card = tk.Frame(
        overlay,
        bg=C["surface"],
        highlightthickness=1,
        highlightbackground=C["line"],
        padx=28,
        pady=24,
    )
    card.place(relx=0.5, rely=0.5, anchor="center")

    brand_name = getattr(brand, "app_brand", "Warehouse")
    tk.Label(
        card,
        text=f"{brand_name} Warehouse",
        font=(app.font_display, 18, "bold"),
        fg=C["ink"],
        bg=C["surface"],
    ).pack(anchor="w")
    tk.Label(
        card,
        text="Work offline on this PC, or join a LAN host.",
        font=(app.font_ui, 10),
        fg=C["muted"],
        bg=C["surface"],
    ).pack(anchor="w", pady=(4, 14))

    url_var = tk.StringVar(value="https://127.0.0.1:8787")
    user_var = tk.StringVar(value="admin")
    pass_var = tk.StringVar(value="admin")
    err_var = tk.StringVar(value="")

    form = tk.Frame(card, bg=C["surface"])
    form.pack(fill=tk.X)
    entries: list[tk.Entry] = []
    for label, var, show in (
        ("Server URL", url_var, None),
        ("Username", user_var, None),
        ("Password", pass_var, "*"),
    ):
        tk.Label(form, text=label, font=(app.font_ui, 8), fg=C["muted"], bg=C["surface"]).pack(
            anchor="w"
        )
        e = tk.Entry(
            form,
            textvariable=var,
            font=(app.font_ui, 11),
            bg=C["surface_2"],
            fg=C["ink"],
            relief="flat",
            show=show or "",
            highlightthickness=1,
            highlightbackground=C["line"],
            insertbackground=C["blue"],
            width=36,
        )
        e.pack(fill=tk.X, pady=(2, 10), ipady=7)
        entries.append(e)

    tk.Label(
        card,
        textvariable=err_var,
        font=(app.font_ui, 9),
        fg=C["err"],
        bg=C["surface"],
        wraplength=360,
        justify="left",
        anchor="w",
    ).pack(fill=tk.X, pady=(0, 6))

    btns = tk.Frame(card, bg=C["surface"])
    btns.pack(fill=tk.X, pady=(4, 0))

    def finish(value) -> None:
        if finished["done"]:
            return
        finished["done"] = True
        mode["value"] = value
        try:
            app.unbind_all("<Escape>")
        except tk.TclError:
            pass
        try:
            overlay.grab_release()
        except tk.TclError:
            pass
        # Restore normal close handler
        try:
            app.protocol("WM_DELETE_WINDOW", app._on_close)
        except Exception:  # noqa: BLE001
            pass
        try:
            overlay.destroy()
        except tk.TclError:
            pass
        done.set(True)

    def offline(_e=None) -> None:
        finish("offline")

    def connect(_e=None) -> None:
        url = url_var.get().strip()
        user = user_var.get().strip()
        if not url:
            err_var.set("Enter a server URL, or use offline vault.")
            return
        if not user:
            err_var.set("Username is required.")
            return
        finish((url, user, pass_var.get()))

    def cancel(_e=None) -> None:
        finish(None)

    offline_btn = tk.Label(
        btns,
        text="Use offline vault",
        font=(app.font_ui, 11),
        bg=C["surface_2"],
        fg=C["ink"],
        padx=12,
        pady=8,
        cursor="hand2",
        highlightthickness=1,
        highlightbackground=C["line"],
    )
    offline_btn.pack(side=tk.LEFT)
    offline_btn.bind("<Button-1>", offline)

    cancel_btn = tk.Label(
        btns,
        text="Cancel",
        font=(app.font_ui, 11),
        bg=C["surface"],
        fg=C["muted"],
        padx=12,
        pady=8,
        cursor="hand2",
    )
    cancel_btn.pack(side=tk.RIGHT)
    cancel_btn.bind("<Button-1>", cancel)

    connect_btn = tk.Label(
        btns,
        text="Connect & login",
        font=(app.font_ui, 11, "bold"),
        bg=C["blue"],
        fg="#FFFFFF",
        padx=14,
        pady=8,
        cursor="hand2",
    )
    connect_btn.pack(side=tk.RIGHT, padx=(0, 8))
    connect_btn.bind("<Button-1>", connect)

    for e in entries:
        e.bind("<Return>", connect)
        e.bind("<Escape>", cancel)

    # Frames don't receive keys unless focused — bind Escape globally while gated
    app.bind_all("<Escape>", cancel)
    app.protocol("WM_DELETE_WINDOW", cancel)

    try:
        overlay.grab_set()
    except tk.TclError:
        pass
    if entries:
        entries[0].focus_set()

    app.wait_variable(done)
    return mode["value"]


def build_users_page(app, parent) -> tk.Frame:
    C = app.brand.colors if hasattr(app, "brand") else __import__("brand", fromlist=["get_brand"]).get_brand().colors
    page = tk.Frame(parent, bg=C["bg"])
    card, inner = app._card(page)
    card.pack(fill=tk.BOTH, expand=True)
    head = app._section_head(inner, "Users & access")
    app._mini_chip(head, "Add user", lambda: _add_user(app), primary=True)

    cols = ("id", "username", "role", "active")
    tree = ttk.Treeview(inner, columns=cols, show="headings", style="Inventory.Treeview", height=16)
    for c, t, w in (
        ("id", "ID", 50),
        ("username", "Username", 140),
        ("role", "Role", 100),
        ("active", "Active", 70),
    ):
        tree.heading(c, text=t)
        tree.column(c, width=w, anchor="center")
    tree.pack(fill=tk.BOTH, expand=True, pady=(10, 0))
    page._tree = tree  # type: ignore

    def refresh():
        tree.delete(*tree.get_children())
        if not app.store or not hasattr(app.store, "list_users"):
            return
        for u in app.store.list_users():
            tree.insert("", "end", iid=str(u.id), values=(u.id, u.username, u.role, "yes" if u.active else "no"))

    page._refresh = refresh  # type: ignore
    row = tk.Frame(inner, bg=C["surface"])
    row.pack(fill=tk.X, pady=(8, 0))
    app._mini_chip(row, "Set role…", lambda: _set_role(app, tree))
    app._mini_chip(row, "Reset password…", lambda: _reset_pw(app, tree))
    app._mini_chip(row, "Disable/Enable", lambda: _toggle_active(app, tree))
    refresh()
    return page


def _add_user(app):
    username = simpledialog.askstring("Add user", "Username:", parent=app)
    if not username:
        return
    password = simpledialog.askstring("Add user", "Password:", parent=app, show="*")
    if password is None:
        return
    if not password.strip():
        messagebox.showerror(app.title(), "Password is required.", parent=app)
        return
    role = simpledialog.askstring(
        "Add user", f"Role ({', '.join(ROLES)}):", initialvalue="Clerk", parent=app
    )
    if role is None:
        return
    try:
        app.store.create_user(username, password, role or "Clerk")
        app._pages["Users"]._refresh()
        app.status_var.set(f"User {username} created")
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def _set_role(app, tree):
    sel = tree.selection()
    if not sel:
        messagebox.showinfo(app.title(), "Select a user first.", parent=app)
        return
    role = simpledialog.askstring("Role", f"New role ({', '.join(ROLES)}):", parent=app)
    if role is None:
        return
    if role not in ROLES:
        messagebox.showerror(app.title(), f"Role must be one of: {', '.join(ROLES)}", parent=app)
        return
    try:
        app.store.set_user_role(int(sel[0]), role)
        app._pages["Users"]._refresh()
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def _reset_pw(app, tree):
    sel = tree.selection()
    if not sel:
        messagebox.showinfo(app.title(), "Select a user first.", parent=app)
        return
    pw = simpledialog.askstring("Password", "New password:", parent=app, show="*")
    if pw is None:
        return
    if not pw.strip():
        messagebox.showerror(app.title(), "Password is required.", parent=app)
        return
    try:
        app.store.reset_user_password(int(sel[0]), pw)
        app.status_var.set("Password updated")
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def _toggle_active(app, tree):
    sel = tree.selection()
    if not sel:
        messagebox.showinfo(app.title(), "Select a user first.", parent=app)
        return
    vals = tree.item(sel[0], "values")
    active = vals[3] != "yes"
    try:
        app.store.set_user_active(int(sel[0]), active)
        app._pages["Users"]._refresh()
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def build_catalog_page(app, parent) -> tk.Frame:
    C = app.brand.colors
    page = tk.Frame(parent, bg=C["bg"])
    page.columnconfigure(0, weight=1)
    page.columnconfigure(1, weight=1)

    left, li = app._card(page)
    left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    h = app._section_head(li, "Categories")
    app._mini_chip(h, "Add", lambda: _add_cat(app), primary=True)
    cat_tree = ttk.Treeview(li, columns=("id", "name"), show="headings", style="Inventory.Treeview", height=12)
    cat_tree.heading("id", text="ID")
    cat_tree.heading("name", text="Name")
    cat_tree.column("id", width=50, anchor="center")
    cat_tree.column("name", width=180)
    cat_tree.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
    app._mini_chip(li, "Delete selected", lambda: _del_cat(app, cat_tree))

    right, ri = app._card(page)
    right.grid(row=0, column=1, sticky="nsew")
    h2 = app._section_head(ri, "Suppliers")
    app._mini_chip(h2, "Add", lambda: _add_sup(app), primary=True)
    sup_tree = ttk.Treeview(
        ri, columns=("id", "name", "contact"), show="headings", style="Inventory.Treeview", height=12
    )
    for c, t, w in (("id", "ID", 50), ("name", "Name", 140), ("contact", "Contact", 160)):
        sup_tree.heading(c, text=t)
        sup_tree.column(c, width=w, anchor="center" if c == "id" else "w")
    sup_tree.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
    app._mini_chip(ri, "Delete selected", lambda: _del_sup(app, sup_tree))

    def refresh():
        cat_tree.delete(*cat_tree.get_children())
        sup_tree.delete(*sup_tree.get_children())
        if not app.store:
            return
        for c in app.store.list_categories():
            cat_tree.insert("", "end", iid=str(c.id), values=(c.id, c.name))
        for s in app.store.list_suppliers():
            sup_tree.insert("", "end", iid=str(s.id), values=(s.id, s.name, s.contact))

    page._refresh = refresh  # type: ignore
    refresh()
    return page


def _add_cat(app):
    name = simpledialog.askstring("Category", "Name:", parent=app)
    if not name:
        return
    try:
        app.store.upsert_category(name)
        app._pages["Catalog"]._refresh()
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def _del_cat(app, tree):
    sel = tree.selection()
    if not sel:
        messagebox.showinfo(app.title(), "Select a category first.", parent=app)
        return
    if not messagebox.askyesno(app.title(), "Delete this category?", parent=app):
        return
    try:
        app.store.delete_category(int(sel[0]))
        app._pages["Catalog"]._refresh()
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def _add_sup(app):
    name = simpledialog.askstring("Supplier", "Name:", parent=app)
    if not name:
        return
    contact = simpledialog.askstring("Supplier", "Contact:", parent=app)
    if contact is None:
        return
    try:
        app.store.upsert_supplier(name, contact)
        app._pages["Catalog"]._refresh()
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def _del_sup(app, tree):
    sel = tree.selection()
    if not sel:
        messagebox.showinfo(app.title(), "Select a supplier first.", parent=app)
        return
    if not messagebox.askyesno(app.title(), "Delete this supplier?", parent=app):
        return
    try:
        app.store.delete_supplier(int(sel[0]))
        app._pages["Catalog"]._refresh()
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def build_purchasing_page(app, parent) -> tk.Frame:
    C = app.brand.colors
    page = tk.Frame(parent, bg=C["bg"])
    card, inner = app._card(page)
    card.pack(fill=tk.BOTH, expand=True)
    head = app._section_head(inner, "Purchase orders")
    app._mini_chip(head, "New PO", lambda: _new_po(app), primary=True)
    app._mini_chip(head, "Draft PO from lows", lambda: _draft_po_from_lows(app))
    app._mini_chip(head, "Receive line…", lambda: _recv_po(app))

    po_tree = ttk.Treeview(
        inner,
        columns=("id", "po", "supplier", "status", "created"),
        show="headings",
        style="Inventory.Treeview",
        height=8,
    )
    for c, t, w in (
        ("id", "ID", 50),
        ("po", "PO #", 120),
        ("supplier", "Supplier", 140),
        ("status", "Status", 90),
        ("created", "Created", 140),
    ):
        po_tree.heading(c, text=t)
        po_tree.column(c, width=w, anchor="center")
    po_tree.pack(fill=tk.X, pady=(8, 0))

    line_tree = ttk.Treeview(
        inner,
        columns=("id", "sku", "ordered", "received", "cost", "desc"),
        show="headings",
        style="Inventory.Treeview",
        height=8,
    )
    for c, t, w in (
        ("id", "Line", 50),
        ("sku", "Sys SKU", 100),
        ("ordered", "Ordered", 70),
        ("received", "Received", 70),
        ("cost", "Cost", 70),
        ("desc", "Desc", 180),
    ):
        line_tree.heading(c, text=t)
        line_tree.column(c, width=w, anchor="center")
    line_tree.pack(fill=tk.BOTH, expand=True, pady=(10, 0))
    page._po_tree = po_tree  # type: ignore
    page._line_tree = line_tree  # type: ignore

    def on_select(_e=None):
        line_tree.delete(*line_tree.get_children())
        sel = po_tree.selection()
        if not sel or not app.store:
            return
        for ln in app.store.list_po_lines(int(sel[0])):
            line_tree.insert(
                "",
                "end",
                iid=str(ln.id),
                values=(ln.id, ln.sys_sku, ln.qty_ordered, ln.qty_received, ln.unit_cost, ln.description),
            )

    po_tree.bind("<<TreeviewSelect>>", on_select)

    def refresh():
        po_tree.delete(*po_tree.get_children())
        line_tree.delete(*line_tree.get_children())
        if not app.store:
            return
        for p in app.store.list_purchase_orders():
            po_tree.insert(
                "",
                "end",
                iid=str(p.id),
                values=(p.id, p.po_number, p.supplier_name, p.status, p.created_at),
            )

    page._refresh = refresh  # type: ignore
    refresh()
    return page


def _new_po(app):
    if not app.store:
        return
    sku = simpledialog.askstring("New PO", "Sys SKU for first line:", parent=app)
    if not sku:
        return
    qty = simpledialog.askinteger("New PO", "Qty ordered:", parent=app, minvalue=1, initialvalue=1)
    if not qty:
        return
    try:
        po = app.store.create_purchase_order(
            "",
            lines=[{"sys_sku": sku.strip(), "qty_ordered": qty, "unit_cost": 0, "description": ""}],
            created_by=getattr(getattr(app, "session_user", None), "id", None),
        )
        po_id = getattr(po, "id", None) or (po if isinstance(po, int) else None)
        if po_id is not None and hasattr(app.store, "set_po_status"):
            app.store.set_po_status(int(po_id), "ordered")
        app._pages["Purchasing"]._refresh()
        app.status_var.set("Purchase order created")
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def _draft_po_from_lows(app):
    if not app.store or not hasattr(app.store, "list_reorder_lines"):
        return
    try:
        lines = app.store.list_reorder_lines()
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)
        return
    if not lines:
        messagebox.showinfo(
            app.title(),
            "Nothing below minimum stock.\nSet mins on SKUs in Inventory, then try again.",
            parent=app,
        )
        app.status_var.set("No lows to reorder")
        return
    total_qty = sum(int(ln.get("qty_ordered") or 0) for ln in lines)
    if not messagebox.askyesno(
        app.title(),
        f"Draft PO from lows?\n\n{len(lines)} SKU(s) · {total_qty} unit(s) suggested\n"
        "Creates an ordered purchase order you can receive against.",
        parent=app,
    ):
        return
    try:
        po = app.store.create_reorder_po(
            created_by=getattr(getattr(app, "session_user", None), "id", None),
        )
        app._pages["Purchasing"]._refresh()
        app.status_var.set(
            f"Reorder PO {getattr(po, 'po_number', '')} · {len(lines)} SKU(s)"
        )
        messagebox.showinfo(
            app.title(),
            f"Created {getattr(po, 'po_number', 'PO')} with {len(lines)} line(s).",
            parent=app,
        )
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def _recv_po(app):
    page = app._pages.get("Purchasing")
    if not page or not app.store:
        return
    po_sel = page._po_tree.selection()
    line_sel = page._line_tree.selection()
    if not po_sel or not line_sel:
        messagebox.showinfo(app.title(), "Select a PO and a line first.", parent=app)
        return
    qty = simpledialog.askinteger("Receive", "Qty to receive:", parent=app, minvalue=1, initialvalue=1)
    if not qty:
        return
    inv = simpledialog.askstring("Receive", "Invoice #:", parent=app)
    if inv is None:
        return
    try:
        app.store.receive_po_line(int(po_sel[0]), int(line_sel[0]), qty, invoice_no=inv)
        page._refresh()
        app.status_var.set("PO line received")
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def build_counts_page(app, parent) -> tk.Frame:
    C = app.brand.colors
    page = tk.Frame(parent, bg=C["bg"])
    card, inner = app._card(page)
    card.pack(fill=tk.BOTH, expand=True)
    head = app._section_head(inner, "Cycle counts & adjustments")
    app._mini_chip(head, "New count", lambda: _new_count(app), primary=True)
    app._mini_chip(head, "Post count", lambda: _post_count(app))
    app._mini_chip(head, "Request adjust…", lambda: _req_adj(app))
    app._mini_chip(head, "Approve/Reject…", lambda: _decide_adj(app))

    count_tree = ttk.Treeview(
        inner, columns=("id", "name", "status", "created"), show="headings", style="Inventory.Treeview", height=6
    )
    for c, t, w in (("id", "ID", 50), ("name", "Name", 180), ("status", "Status", 80), ("created", "Created", 140)):
        count_tree.heading(c, text=t)
        count_tree.column(c, width=w, anchor="center")
    count_tree.pack(fill=tk.X, pady=(8, 0))

    line_tree = ttk.Treeview(
        inner,
        columns=("id", "sku", "system", "counted", "loc"),
        show="headings",
        style="Inventory.Treeview",
        height=8,
    )
    for c, t, w in (
        ("id", "Line", 50),
        ("sku", "Sys SKU", 100),
        ("system", "System", 70),
        ("counted", "Counted", 70),
        ("loc", "Location", 100),
    ):
        line_tree.heading(c, text=t)
        line_tree.column(c, width=w, anchor="center")
    line_tree.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
    app._mini_chip(inner, "Set counted qty…", lambda: _set_counted(app, line_tree))

    adj_tree = ttk.Treeview(
        inner,
        columns=("id", "sku", "delta", "status", "reason"),
        show="headings",
        style="Inventory.Treeview",
        height=5,
    )
    for c, t, w in (
        ("id", "ID", 50),
        ("sku", "Sys SKU", 100),
        ("delta", "Δ", 60),
        ("status", "Status", 80),
        ("reason", "Reason", 140),
    ):
        adj_tree.heading(c, text=t)
        adj_tree.column(c, width=w, anchor="center")
    adj_tree.pack(fill=tk.X, pady=(10, 0))

    page._count_tree = count_tree  # type: ignore
    page._line_tree = line_tree  # type: ignore
    page._adj_tree = adj_tree  # type: ignore

    def on_sel(_e=None):
        line_tree.delete(*line_tree.get_children())
        sel = count_tree.selection()
        if not sel or not app.store:
            return
        for ln in app.store.list_cycle_count_lines(int(sel[0])):
            line_tree.insert(
                "",
                "end",
                iid=str(ln.id),
                values=(
                    ln.id,
                    ln.sys_sku,
                    ln.system_qty,
                    ln.counted_qty if ln.counted_qty is not None else "",
                    ln.location,
                ),
            )

    count_tree.bind("<<TreeviewSelect>>", on_sel)

    def refresh():
        count_tree.delete(*count_tree.get_children())
        line_tree.delete(*line_tree.get_children())
        adj_tree.delete(*adj_tree.get_children())
        if not app.store:
            return
        for c in app.store.list_cycle_counts():
            count_tree.insert("", "end", iid=str(c.id), values=(c.id, c.name, c.status, c.created_at))
        for a in app.store.list_adjustments():
            adj_tree.insert("", "end", iid=str(a.id), values=(a.id, a.sys_sku, a.qty_delta, a.status, a.reason))

    page._refresh = refresh  # type: ignore
    refresh()
    return page


def _new_count(app):
    if not app.store:
        return
    name = simpledialog.askstring("Cycle count", "Name:", parent=app)
    if name is None:
        return
    try:
        app.store.create_cycle_count(
            name,
            created_by=getattr(getattr(app, "session_user", None), "id", None),
        )
        app._pages["Counts"]._refresh()
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def _post_count(app):
    page = app._pages["Counts"]
    sel = page._count_tree.selection()
    if not sel:
        messagebox.showinfo(app.title(), "Select a cycle count first.", parent=app)
        return
    if not messagebox.askyesno(app.title(), "Post this count and apply variances?", parent=app):
        return
    try:
        n = app.store.post_cycle_count(
            int(sel[0]),
            user_id=getattr(getattr(app, "session_user", None), "id", None),
        )
        page._refresh()
        app.status_var.set(f"Posted {n} variance lines")
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def _set_counted(app, line_tree):
    sel = line_tree.selection()
    if not sel:
        messagebox.showinfo(app.title(), "Select a count line first.", parent=app)
        return
    qty = simpledialog.askinteger("Counted qty", "Physical count:", parent=app, minvalue=0)
    if qty is None:
        return
    try:
        app.store.set_count_qty(int(sel[0]), qty)
        # Keep the parent count selected and refresh lines
        page = app._pages["Counts"]
        page._refresh()
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def _req_adj(app):
    if not app.store:
        return
    sku = simpledialog.askstring("Adjustment", "Sys SKU:", parent=app)
    if not sku:
        return
    delta = simpledialog.askinteger("Adjustment", "Qty delta (+/−):", parent=app)
    if delta is None or delta == 0:
        return
    try:
        app.store.request_adjustment(
            sku.strip(),
            delta,
            created_by=getattr(getattr(app, "session_user", None), "id", None),
        )
        app._pages["Counts"]._refresh()
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def _decide_adj(app):
    page = app._pages["Counts"]
    sel = page._adj_tree.selection()
    if not sel:
        messagebox.showinfo(app.title(), "Select an adjustment first.", parent=app)
        return
    choice = messagebox.askyesnocancel(
        app.title(),
        "Approve this adjustment?\n\nYes = approve · No = reject · Cancel = do nothing",
        parent=app,
    )
    if choice is None:
        return
    try:
        app.store.decide_adjustment(
            int(sel[0]),
            approve=bool(choice),
            decided_by=getattr(getattr(app, "session_user", None), "id", None),
        )
        page._refresh()
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)


def build_transfers_helpers(app):
    """Prompt transfer dialog — used from Inventory."""
    if not app.store:
        return
    sku = app._selected_sys_sku or simpledialog.askstring("Transfer", "Sys SKU:", parent=app)
    if not sku:
        return
    item = app.store.get_by_sys_sku(sku)
    frm = simpledialog.askstring(
        "Transfer",
        "From location:",
        initialvalue=(item.location if item else ""),
        parent=app,
    )
    if frm is None:
        return
    to = simpledialog.askstring("Transfer", "To location:", parent=app)
    if to is None:
        return
    qty = simpledialog.askinteger("Transfer", "Qty:", parent=app, minvalue=1, initialvalue=1)
    if not qty:
        return
    if not frm.strip() or not to.strip():
        messagebox.showerror(app.title(), "From and To locations are required.", parent=app)
        return
    try:
        app.store.transfer_stock(
            sku,
            qty,
            frm.strip(),
            to.strip(),
            user_id=getattr(getattr(app, "session_user", None), "id", None),
        )
        app.status_var.set(f"Transferred {qty} → {to.strip()}")
        if hasattr(app, "_reload_table"):
            app._reload_table()
    except Exception as exc:
        messagebox.showerror(app.title(), str(exc), parent=app)
