"""Cthulu — warehouse inventory with encrypted DB and Mate-style sidebar."""

from __future__ import annotations

import re
import sys
import tkinter as tk
import tkinter.font as tkfont
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import arabic_reshaper
from bidi.algorithm import get_display

from db_store import (
    DEFAULT_SEED,
    InventoryError,
    Item,
    MovementRecord,
    MovementResult,
    WarehouseStore,
    data_dir,
    default_db_path,
    is_location_code,
    open_warehouse,
    parse_location_code,
)

APP_TITLE = "Cthulu"
SIDEBAR_W = 232
SIDEBAR_W_COLLAPSED = 72

C = {
    "bg": "#F4F5F7",
    "surface": "#FFFFFF",
    "ink": "#111827",
    "muted": "#6B7280",
    "line": "#E5E7EB",
    "blue": "#1A73E8",
    "blue_soft": "#E8F0FE",
    "blue_hover": "#174EA6",
    "ok": "#188038",
    "err": "#D93025",
    "err_bg": "#FCE8E6",
    "row_alt": "#F9FAFB",
    "sidebar": "#1F1F23",
    "sidebar_elev": "#2A2A2F",
    "sidebar_text": "#A1A1AA",
    "sidebar_active": "#F4F4F5",
    "selling": "#1A73E8",
    "workshop": "#E37400",
    "garage": "#188038",
}

REASON_COLORS = {
    "Selling": C["selling"],
    "Workshop": C["workshop"],
    "Garage": C["garage"],
}

NAV_ITEMS = (
    ("Dashboard", "▦"),
    ("In", "↓"),
    ("Out", "↑"),
    ("Inventory", "☰"),
    ("Reports", "▥"),
    ("Audit", "◷"),
    ("Settings", "⚙"),
)


_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")


def pick_font(*candidates: str) -> str:
    available = {f.lower() for f in tkfont.families()}
    for name in candidates:
        if name.lower() in available:
            return name
    return "TkDefaultFont"


def contains_arabic(text: str) -> bool:
    return bool(text and _ARABIC_RE.search(text))


def display_text(text: str) -> str:
    """Reshape + bidi-reorder Arabic so Tk shows connected glyphs, not a jumble."""
    if not text or not contains_arabic(text):
        return text
    try:
        return get_display(arabic_reshaper.reshape(text))
    except Exception:  # noqa: BLE001
        return text


def play_error_sound(root: tk.Misc) -> None:
    """Audible alert for blocked / insufficient stock actions."""
    try:
        if sys.platform == "win32":
            import winsound

            winsound.MessageBeep(winsound.MB_ICONHAND)
            return
    except Exception:  # noqa: BLE001
        pass
    try:
        root.bell()
    except Exception:  # noqa: BLE001
        pass
    try:
        sys.stdout.write("\a")
        sys.stdout.flush()
    except Exception:  # noqa: BLE001
        pass


def _hex_to_rgb(color: str) -> tuple[int, int, int]:
    value = color.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _rgb_to_hex(r: float, g: float, b: float) -> str:
    return f"#{int(round(r)):02x}{int(round(g)):02x}{int(round(b)):02x}"


def _lerp_color(start: str, end: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = _hex_to_rgb(start)
    r2, g2, b2 = _hex_to_rgb(end)
    return _rgb_to_hex(r1 + (r2 - r1) * t, g1 + (g2 - g1) * t, b1 + (b2 - b1) * t)


def _ease_out(t: float) -> float:
    return 1.0 - (1.0 - t) ** 3


def _ease_in_out(t: float) -> float:
    t = max(0.0, min(1.0, t))
    if t < 0.5:
        return 2 * t * t
    return 1 - ((-2 * t + 2) ** 2) / 2


class CthuluApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1180x760")
        self.minsize(980, 640)
        self.configure(bg=C["bg"])

        self.font_ui = pick_font("Inter", "Open Sans", "Cantarell", "Segoe UI", "DejaVu Sans")
        self.font_mono = pick_font(
            "JetBrains Mono", "Roboto Mono", "Source Code Pro", "Consolas", "DejaVu Sans Mono"
        )
        # Prefer dedicated Arabic faces so letters connect and look correct
        self.font_ar = pick_font(
            "Noto Naskh Arabic",
            "Noto Sans Arabic",
            "Vazirmatn",
            "Amiri",
            "DejaVu Sans",
            "Segoe UI",
            self.font_ui,
        )

        self.store: WarehouseStore | None = None
        self.mode = tk.StringVar(value="Inventory")
        self.out_reason = tk.StringVar(value="Selling")
        self.qty_var = tk.StringVar(value="1")
        self.status_var = tk.StringVar(value="Starting…")
        self.table_filter = tk.StringVar(value="")
        self.audit_filter = tk.StringVar(value="")
        self.sidebar_search = tk.StringVar(value="")
        self.report_date = tk.StringVar(value=date.today().isoformat())
        self.report_summary_var = tk.StringVar(value="")
        self.page_title = tk.StringVar(value="Inventory")
        self.db_path_var = tk.StringVar(value=str(default_db_path()))
        self._report_movements: list[MovementRecord] = []

        self._location_filter: str | None = None
        self._items_cache: list[Item] = []
        self._movements_cache: list[MovementRecord] = []
        self._nav_buttons: dict[str, tk.Frame] = {}
        self._reason_buttons: dict[str, tk.Label] = {}
        self._pages: dict[str, tk.Frame] = {}
        self._modal_open = False
        self._sidebar_collapsed = False
        self._sidebar_animating = False
        self._selected_sys_sku: str | None = None
        self._anim_jobs: dict[str, str] = {}
        self._scroll_targets: list[tk.Misc] = []

        self._style_ttk()
        self._build_shell()
        self._bind_events()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(50, self._boot)
        self.after(120, self._animate_startup)

    # --- Boot / lifecycle ---
    def _boot(self) -> None:
        try:
            self.store = open_warehouse(DEFAULT_SEED if DEFAULT_SEED.exists() else None)
            count = self.store.item_count()
            if count == 0:
                self.status_var.set("Empty warehouse — import a seed workbook in Settings.")
            else:
                self.status_var.set(f"Ready · {count} items encrypted at rest")
            self.db_path_var.set(str(self.store.path))
        except InventoryError as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self)
            self.status_var.set("Failed to open warehouse database.")
        self._set_mode("Inventory")
        self._focus_scan()

    def _on_close(self) -> None:
        if self.store:
            try:
                self.store.close()
            except Exception:  # noqa: BLE001
                pass
        self.destroy()

    def _style_ttk(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        # Tree cells may contain Arabic locations/names — use an Arabic-capable face
        tree_font = self.font_ar if self.font_ar else self.font_ui
        style.configure(
            "Inventory.Treeview",
            background=C["surface"],
            fieldbackground=C["surface"],
            foreground=C["ink"],
            rowheight=34,
            borderwidth=0,
            font=(tree_font, 10),
        )
        style.configure(
            "Inventory.Treeview.Heading",
            background=C["bg"],
            foreground=C["muted"],
            relief="flat",
            font=(self.font_ui, 9, "bold"),
        )
        style.map(
            "Inventory.Treeview",
            background=[("selected", C["blue_soft"])],
            foreground=[("selected", C["ink"])],
        )
        style.configure(
            "Cthulu.Vertical.TScrollbar",
            background="#D1D5DB",
            troughcolor=C["bg"],
            borderwidth=0,
            relief="flat",
            arrowsize=13,
            width=12,
        )
        style.map(
            "Cthulu.Vertical.TScrollbar",
            background=[("active", "#9CA3AF"), ("pressed", "#6B7280")],
        )
        style.configure(
            "Cthulu.Horizontal.TScrollbar",
            background="#D1D5DB",
            troughcolor=C["bg"],
            borderwidth=0,
            relief="flat",
            arrowsize=13,
        )

    # --- Motion ---
    def _cancel_anim(self, key: str) -> None:
        job = self._anim_jobs.pop(key, None)
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:  # noqa: BLE001
                pass

    def _animate_color(
        self,
        key: str,
        apply,
        start: str,
        end: str,
        *,
        steps: int = 24,
        delay_ms: int = 22,
        ease=_ease_in_out,
        on_done=None,
    ) -> None:
        self._cancel_anim(key)

        def tick(i: int = 0) -> None:
            t = ease(i / max(1, steps - 1))
            apply(_lerp_color(start, end, t))
            if i + 1 < steps:
                self._anim_jobs[key] = self.after(delay_ms, lambda i=i: tick(i + 1))
            else:
                self._anim_jobs.pop(key, None)
                apply(end)
                if on_done:
                    on_done()

        tick(0)

    def _flash_widget(
        self,
        key: str,
        widget,
        *,
        flash: str = C["blue_soft"],
        rest: str = C["surface"],
        attr: str = "bg",
        steps: int = 26,
        delay_ms: int = 24,
    ) -> None:
        def apply(color: str) -> None:
            try:
                widget.configure(**{attr: color})
            except tk.TclError:
                pass

        self._animate_color(
            key, apply, flash, rest, steps=steps, delay_ms=delay_ms, ease=_ease_in_out
        )

    def _animate_startup(self) -> None:
        self._flash_widget(
            "startup_scan",
            self.scan_card,
            flash=C["blue_soft"],
            rest=C["surface"],
            steps=30,
            delay_ms=24,
        )
        self._pulse_scan_border()

    def _pulse_scan_border(self) -> None:
        colors = [C["line"], C["blue"], C["line"]]
        self._cancel_anim("scan_pulse")

        def apply(color: str) -> None:
            try:
                self.scan_entry.configure(highlightbackground=color)
            except tk.TclError:
                pass

        def run(idx: int = 0) -> None:
            if idx >= len(colors) - 1:
                apply(C["line"])
                self._anim_jobs.pop("scan_pulse", None)
                return
            self._animate_color(
                "scan_pulse",
                apply,
                colors[idx],
                colors[idx + 1],
                steps=16,
                delay_ms=26,
                ease=_ease_in_out,
                on_done=lambda idx=idx: run(idx + 1),
            )

        run(0)

    def _animate_page_switch(self, page: tk.Frame) -> None:
        # Soft, slower wash so mode changes don't feel sudden
        try:
            start = page.cget("bg") or C["bg"]
        except tk.TclError:
            start = C["bg"]
        mid = C["blue_soft"]
        rest = C["bg"]

        def apply(color: str) -> None:
            try:
                page.configure(bg=color)
            except tk.TclError:
                pass

        def go_rest() -> None:
            self._animate_color(
                "page_switch",
                apply,
                mid,
                rest,
                steps=28,
                delay_ms=24,
                ease=_ease_in_out,
            )

        apply(start)
        self._animate_color(
            "page_switch",
            apply,
            start,
            mid,
            steps=18,
            delay_ms=22,
            ease=_ease_in_out,
            on_done=go_rest,
        )

    def _panel_flash(self, panel: dict, *, error: bool = False) -> None:
        end = C["err_bg"] if error else C["bg"]
        flash = C["err_bg"] if error else C["blue_soft"]
        targets = [panel["shell"], panel["body"]]
        canvas = panel.get("canvas")
        if canvas is not None:
            targets.append(canvas)

        def apply(color: str) -> None:
            for widget in targets:
                try:
                    widget.configure(bg=color)
                except tk.TclError:
                    pass
            try:
                for child in panel["body"].winfo_children():
                    self._tint_tree(child, color)
            except tk.TclError:
                pass

        apply(flash)
        self._animate_color(
            panel.get("anim_key", "panel"),
            apply,
            flash,
            end,
            steps=26,
            delay_ms=24,
            ease=_ease_in_out,
        )

    def _tint_tree(self, widget, color: str) -> None:
        try:
            if isinstance(widget, (tk.Frame, tk.Label)):
                widget.configure(bg=color)
        except tk.TclError:
            pass
        for child in widget.winfo_children():
            self._tint_tree(child, color)

    # --- Shared scroll / tree chrome ---
    def _bind_mousewheel(self, widget: tk.Misc, target) -> None:
        """Scroll target when pointer is over widget (Linux + Windows/mac)."""

        def on_linux(event, tgt=target):
            if event.num == 4:
                tgt.yview_scroll(-3, "units")
            elif event.num == 5:
                tgt.yview_scroll(3, "units")
            return "break"

        def on_windows(event, tgt=target):
            tgt.yview_scroll(int(-1 * (event.delta / 120)), "units")
            return "break"

        def bind_all(_e=None, w=widget, linux=on_linux, win=on_windows):
            w.bind_all("<MouseWheel>", win)
            w.bind_all("<Button-4>", linux)
            w.bind_all("<Button-5>", linux)

        def unbind_all(_e=None, w=widget):
            w.unbind_all("<MouseWheel>")
            w.unbind_all("<Button-4>")
            w.unbind_all("<Button-5>")

        widget.bind("<Enter>", bind_all, add="+")
        widget.bind("<Leave>", unbind_all, add="+")
        widget.bind("<MouseWheel>", on_windows, add="+")
        widget.bind("<Button-4>", on_linux, add="+")
        widget.bind("<Button-5>", on_linux, add="+")

    def _wire_tree_scroll(self, wrap: tk.Frame, tree: ttk.Treeview, *, horizontal: bool = False) -> tk.Frame:
        """Uniform tree + scrollbar chrome. `tree` must already be a child of `wrap`."""
        yscroll = ttk.Scrollbar(
            wrap, orient="vertical", command=tree.yview, style="Cthulu.Vertical.TScrollbar"
        )
        tree.configure(yscrollcommand=yscroll.set)
        tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        if horizontal:
            xscroll = ttk.Scrollbar(
                wrap,
                orient="horizontal",
                command=tree.xview,
                style="Cthulu.Horizontal.TScrollbar",
            )
            tree.configure(xscrollcommand=xscroll.set)
            xscroll.grid(row=1, column=0, sticky="ew")
        wrap.rowconfigure(0, weight=1)
        wrap.columnconfigure(0, weight=1)
        self._bind_mousewheel(tree, tree)
        self._bind_mousewheel(wrap, tree)
        self._scroll_targets.append(tree)
        return wrap

    def _make_scroll_panel(self, parent: tk.Misc, *, anim_key: str) -> dict:
        """Scrollable result/detail body with matching scrollbar style."""
        shell = tk.Frame(
            parent, bg=C["bg"], highlightbackground=C["line"], highlightthickness=1
        )
        canvas = tk.Canvas(shell, bg=C["bg"], highlightthickness=0, bd=0)
        scroll = ttk.Scrollbar(
            shell, orient="vertical", command=canvas.yview, style="Cthulu.Vertical.TScrollbar"
        )
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        body = tk.Frame(canvas, bg=C["bg"], padx=14, pady=12)
        window = canvas.create_window((0, 0), window=body, anchor="nw")

        def _sync(_event=None) -> None:
            canvas.configure(scrollregion=canvas.bbox("all"))
            canvas.itemconfigure(window, width=max(1, canvas.winfo_width()))

        body.bind("<Configure>", _sync)
        canvas.bind("<Configure>", _sync)
        self._bind_mousewheel(canvas, canvas)
        self._bind_mousewheel(body, canvas)
        return {
            "shell": shell,
            "body": body,
            "canvas": canvas,
            "anim_key": anim_key,
            "sync": _sync,
        }

    def _panel_clear(self, panel: dict) -> None:
        for child in panel["body"].winfo_children():
            child.destroy()
        sync = panel.get("sync")
        if sync:
            self.after_idle(sync)

    # --- Shell ---
    def _build_shell(self) -> None:
        root = tk.Frame(self, bg=C["bg"])
        root.pack(fill=tk.BOTH, expand=True)

        self.sidebar = tk.Frame(root, bg=C["sidebar"], width=SIDEBAR_W)
        self.sidebar.pack(side=tk.LEFT, fill=tk.Y)
        self.sidebar.pack_propagate(False)
        self._build_sidebar(self.sidebar)

        main = tk.Frame(root, bg=C["bg"])
        main.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._main_header = tk.Frame(main, bg=C["bg"], padx=28, pady=18)
        self._main_header.pack(fill=tk.X)
        tk.Label(
            self._main_header,
            textvariable=self.page_title,
            font=(self.font_ui, 26, "bold"),
            fg=C["ink"],
            bg=C["bg"],
        ).pack(side=tk.LEFT)

        # Global scan strip (hidden on Inventory — table search is enough there)
        self.scan_bar = tk.Frame(main, bg=C["bg"], padx=28)
        self.scan_bar.pack(fill=tk.X, pady=(0, 8))
        self.scan_card = tk.Frame(
            self.scan_bar, bg=C["surface"], highlightbackground=C["line"], highlightthickness=1
        )
        self.scan_card.pack(fill=tk.X)
        scan_inner = tk.Frame(self.scan_card, bg=C["surface"], padx=14, pady=10)
        scan_inner.pack(fill=tk.X)
        tk.Label(
            scan_inner,
            text="Scan",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(anchor="w")
        self.scan_entry = tk.Entry(
            scan_inner,
            font=(self.font_mono, 14),
            bg=C["surface"],
            fg=C["ink"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=C["line"],
            highlightcolor=C["blue"],
            insertbackground=C["blue"],
        )
        self.scan_entry.pack(fill=tk.X, pady=(4, 0), ipady=7)
        tk.Label(
            scan_inner,
            text="Sys SKU barcode  ·  location or LOC:A9-7-3  ·  scanner presses Enter",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(anchor="w", pady=(4, 0))

        self.content_host = tk.Frame(main, bg=C["bg"], padx=28, pady=8)
        self.content_host.pack(fill=tk.BOTH, expand=True)

        self._pages["Dashboard"] = self._build_dashboard(self.content_host)
        self._pages["In"] = self._build_move_page(self.content_host, "In")
        self._pages["Out"] = self._build_move_page(self.content_host, "Out")
        self._pages["Inventory"] = self._build_inventory(self.content_host)
        self._pages["Reports"] = self._build_reports(self.content_host)
        self._pages["Audit"] = self._build_audit(self.content_host)
        self._pages["Settings"] = self._build_settings(self.content_host)

        status = tk.Frame(main, bg=C["surface"], highlightbackground=C["line"], highlightthickness=1)
        status.pack(fill=tk.X, side=tk.BOTTOM)
        tk.Label(
            status,
            textvariable=self.status_var,
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
            anchor="w",
            padx=16,
            pady=8,
        ).pack(fill=tk.X)

    def _build_sidebar(self, parent: tk.Frame) -> None:
        # Header: logo + dedicated collapse control (always reachable)
        top = tk.Frame(parent, bg=C["sidebar"], padx=12, pady=14)
        top.pack(fill=tk.X)
        self._sidebar_top = top

        brand_row = tk.Frame(top, bg=C["sidebar"])
        brand_row.pack(fill=tk.X)

        self.brand_mark = tk.Label(
            brand_row,
            text="⬡",
            font=(self.font_ui, 18),
            fg=C["sidebar_active"],
            bg=C["sidebar"],
            padx=4,
            cursor="hand2",
        )
        self.brand_mark.pack(side=tk.LEFT)
        self.brand_mark.bind("<Button-1>", lambda _e: self._set_mode("Dashboard"))

        self.brand_label = tk.Label(
            brand_row,
            text="Cthulu",
            font=(self.font_ui, 15, "bold"),
            fg=C["sidebar_active"],
            bg=C["sidebar"],
            padx=4,
            cursor="hand2",
        )
        self.brand_label.pack(side=tk.LEFT)
        self.brand_label.bind("<Button-1>", lambda _e: self._set_mode("Dashboard"))

        # Flat chevron — no box/border; sits clear of the brand text
        self.collapse_btn = tk.Label(
            brand_row,
            text="‹",
            font=(self.font_ui, 18),
            fg=C["sidebar_text"],
            bg=C["sidebar"],
            padx=6,
            pady=0,
            cursor="hand2",
        )
        self.collapse_btn.pack(side=tk.RIGHT)
        self.collapse_btn.bind("<Button-1>", self._on_collapse_click)
        self.collapse_btn.bind(
            "<Enter>",
            lambda _e: self.collapse_btn.configure(fg=C["sidebar_active"]),
        )
        self.collapse_btn.bind(
            "<Leave>",
            lambda _e: self.collapse_btn.configure(fg=C["sidebar_text"]),
        )

        self._sidebar_search_wrap = tk.Frame(parent, bg=C["sidebar"], padx=12, pady=8)
        self._sidebar_search_wrap.pack(fill=tk.X)
        self.sidebar_search_frame = tk.Frame(
            self._sidebar_search_wrap, bg=C["sidebar_elev"], highlightthickness=0
        )
        self.sidebar_search_frame.pack(fill=tk.X, ipady=2)
        tk.Label(
            self.sidebar_search_frame,
            text=" ⌕ ",
            font=(self.font_ui, 11),
            fg=C["sidebar_text"],
            bg=C["sidebar_elev"],
        ).pack(side=tk.LEFT, padx=(8, 0))
        self.sidebar_search_entry = tk.Entry(
            self.sidebar_search_frame,
            textvariable=self.sidebar_search,
            font=(self.font_ui, 10),
            bg=C["sidebar_elev"],
            fg=C["sidebar_active"],
            insertbackground=C["sidebar_active"],
            relief="flat",
            highlightthickness=0,
        )
        self.sidebar_search_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6, ipady=6)
        self.sidebar_search_entry.bind("<Return>", self._on_sidebar_search)

        nav = tk.Frame(parent, bg=C["sidebar"], padx=8)
        nav.pack(fill=tk.BOTH, expand=True)
        self._sidebar_nav = nav
        for name, icon in NAV_ITEMS:
            row = tk.Frame(nav, bg=C["sidebar"], cursor="hand2")
            row.pack(fill=tk.X, pady=2, padx=4)
            icon_l = tk.Label(
                row,
                text=icon,
                font=(self.font_ui, 12),
                fg=C["sidebar_text"],
                bg=C["sidebar"],
                width=3,
            )
            icon_l.pack(side=tk.LEFT, padx=(6, 0), pady=10)
            text_l = tk.Label(
                row,
                text=name,
                font=(self.font_ui, 11),
                fg=C["sidebar_text"],
                bg=C["sidebar"],
                anchor="w",
            )
            text_l.pack(side=tk.LEFT, fill=tk.X, expand=True, pady=10)
            for w in (row, icon_l, text_l):
                w.bind("<Button-1>", lambda _e, n=name: self._set_mode(n))
                w.bind("<Enter>", lambda _e, n=name: self._nav_hover(n, True))
                w.bind("<Leave>", lambda _e, n=name: self._nav_hover(n, False))
            self._nav_buttons[name] = row
            row._icon = icon_l  # type: ignore[attr-defined]
            row._text = text_l  # type: ignore[attr-defined]

        self._sidebar_bottom = tk.Frame(parent, bg=C["sidebar"], padx=14, pady=16)
        self._sidebar_bottom.pack(fill=tk.X, side=tk.BOTTOM)
        self._sidebar_bottom_title = tk.Label(
            self._sidebar_bottom,
            text="Encrypted warehouse",
            font=(self.font_ui, 8),
            fg=C["sidebar_text"],
            bg=C["sidebar"],
            anchor="w",
        )
        self._sidebar_bottom_title.pack(fill=tk.X)
        self._sidebar_bottom_path = tk.Label(
            self._sidebar_bottom,
            textvariable=self.db_path_var,
            font=(self.font_ui, 7),
            fg="#71717A",
            bg=C["sidebar"],
            anchor="w",
            wraplength=200,
            justify="left",
        )
        self._sidebar_bottom_path.pack(fill=tk.X, pady=(2, 0))

        self._sidebar_animating = False
        self.after(180, self._animate_logo)

    def _on_collapse_click(self, _event=None) -> None:
        if self._sidebar_animating:
            return
        self._toggle_sidebar()

    def _animate_logo(self, cycles: int = 2) -> None:
        """Gentle brand mark pulse — breathes in/out a few times on launch."""
        if not hasattr(self, "brand_mark"):
            return
        sequence = [C["sidebar_active"], C["blue"], C["sidebar_active"]]
        state = {"cycle": 0, "idx": 0}

        def step() -> None:
            if not self.winfo_exists():
                return
            idx = state["idx"]
            if idx >= len(sequence) - 1:
                state["cycle"] += 1
                state["idx"] = 0
                if state["cycle"] >= cycles:
                    try:
                        self.brand_mark.configure(fg=C["sidebar_active"], font=(self.font_ui, 18))
                    except tk.TclError:
                        pass
                    return
                self.after(120, step)
                return
            start, end = sequence[idx], sequence[idx + 1]

            def apply(color: str) -> None:
                try:
                    self.brand_mark.configure(fg=color)
                except tk.TclError:
                    pass

            def bump_font(grow: bool) -> None:
                try:
                    self.brand_mark.configure(font=(self.font_ui, 20 if grow else 18))
                except tk.TclError:
                    pass

            bump_font(True)

            def after_pulse(idx=idx) -> None:
                bump_font(False)
                state["idx"] = idx + 1
                self.after(40, step)

            self._animate_color(
                "logo_pulse",
                apply,
                start,
                end,
                steps=18,
                delay_ms=28,
                ease=_ease_in_out,
                on_done=after_pulse,
            )

        step()

    def _set_sidebar_expanded_chrome(self, expanded: bool) -> None:
        """Show/hide labels & search; keep collapse button + icons always visible."""
        if expanded:
            if not self.brand_label.winfo_ismapped():
                self.brand_label.pack(side=tk.LEFT, after=self.brand_mark)
            if not self._sidebar_search_wrap.winfo_ismapped():
                self._sidebar_search_wrap.pack(fill=tk.X, after=self._sidebar_top)
            for row in self._nav_buttons.values():
                text = row._text  # type: ignore[attr-defined]
                if not text.winfo_ismapped():
                    text.pack(side=tk.LEFT, fill=tk.X, expand=True, pady=10)
            if not self._sidebar_bottom_title.winfo_ismapped():
                self._sidebar_bottom_title.pack(fill=tk.X)
            if not self._sidebar_bottom_path.winfo_ismapped():
                self._sidebar_bottom_path.pack(fill=tk.X, pady=(2, 0))
            self.collapse_btn.configure(text="‹")
            self._sidebar_bottom_path.configure(wraplength=200)
        else:
            self.brand_label.pack_forget()
            self._sidebar_search_wrap.pack_forget()
            for row in self._nav_buttons.values():
                row._text.pack_forget()  # type: ignore[attr-defined]
            self._sidebar_bottom_title.pack_forget()
            self._sidebar_bottom_path.pack_forget()
            self.collapse_btn.configure(text="›")

    def _toggle_sidebar(self) -> None:
        # Instant snap — animating width reflows the whole main pane every frame (laggy in Tk).
        self._cancel_anim("sidebar_width")
        self._cancel_anim("logo_pulse")
        self._sidebar_animating = False
        collapsing = not self._sidebar_collapsed
        self._sidebar_collapsed = collapsing
        if collapsing:
            self._set_sidebar_expanded_chrome(False)
            self.sidebar.configure(width=SIDEBAR_W_COLLAPSED)
        else:
            self.sidebar.configure(width=SIDEBAR_W)
            self._set_sidebar_expanded_chrome(True)

    def _nav_hover(self, name: str, entering: bool) -> None:
        if name == self.mode.get():
            return
        row = self._nav_buttons.get(name)
        if row is None:
            return
        bg = C["sidebar_elev"] if entering else C["sidebar"]
        fg = C["sidebar_active"] if entering else C["sidebar_text"]
        row.configure(bg=bg)
        row._icon.configure(bg=bg, fg=fg)  # type: ignore[attr-defined]
        row._text.configure(bg=bg, fg=fg)  # type: ignore[attr-defined]

    def _refresh_nav(self) -> None:
        current = self.mode.get()
        for name, row in self._nav_buttons.items():
            active = name == current
            bg = C["sidebar_elev"] if active else C["sidebar"]
            fg = C["sidebar_active"] if active else C["sidebar_text"]
            row.configure(bg=bg)
            row._icon.configure(bg=bg, fg=fg)  # type: ignore[attr-defined]
            row._text.configure(
                bg=bg, fg=fg, font=(self.font_ui, 11, "bold" if active else "normal")
            )  # type: ignore[attr-defined]

    # --- Pages ---
    def _card(self, parent: tk.Misc) -> tuple[tk.Frame, tk.Frame]:
        outer = tk.Frame(
            parent, bg=C["surface"], highlightbackground=C["line"], highlightthickness=1
        )
        inner = tk.Frame(outer, bg=C["surface"], padx=16, pady=14)
        inner.pack(fill=tk.BOTH, expand=True)
        return outer, inner

    def _build_dashboard(self, parent: tk.Misc) -> tk.Frame:
        page = tk.Frame(parent, bg=C["bg"])
        self.dash_cards = tk.Frame(page, bg=C["bg"])
        self.dash_cards.pack(fill=tk.X)
        self._dash_vars = {
            "items": tk.StringVar(value="—"),
            "qty": tk.StringVar(value="—"),
            "value": tk.StringVar(value="—"),
            "low": tk.StringVar(value="—"),
            "locs": tk.StringVar(value="—"),
            "movs": tk.StringVar(value="—"),
        }
        specs = [
            ("Total SKUs", "items"),
            ("Units on hand", "qty"),
            ("Inventory cost value", "value"),
            ("Low stock", "low"),
            ("Locations", "locs"),
            ("Movements", "movs"),
        ]
        for i, (label, key) in enumerate(specs):
            card, inner = self._card(self.dash_cards)
            card.grid(row=i // 3, column=i % 3, sticky="nsew", padx=(0 if i % 3 == 0 else 8, 0), pady=(0, 8))
            tk.Label(inner, text=label, font=(self.font_ui, 9), fg=C["muted"], bg=C["surface"]).pack(
                anchor="w"
            )
            tk.Label(
                inner,
                textvariable=self._dash_vars[key],
                font=(self.font_ui, 22, "bold"),
                fg=C["ink"],
                bg=C["surface"],
            ).pack(anchor="w", pady=(6, 0))
        for c in range(3):
            self.dash_cards.columnconfigure(c, weight=1, uniform="dash")

        hint, hint_i = self._card(page)
        hint.pack(fill=tk.X, pady=(8, 0))
        tk.Label(
            hint_i,
            text="Scan a Sys SKU in In / Out, or browse locations in Inventory.",
            font=(self.font_ui, 11),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(anchor="w")
        return page

    def _build_move_page(self, parent: tk.Misc, kind: str) -> tk.Frame:
        page = tk.Frame(parent, bg=C["bg"])
        opts = tk.Frame(page, bg=C["bg"])
        opts.pack(fill=tk.X, pady=(0, 10))
        opts.columnconfigure(0, weight=1, uniform="m")
        opts.columnconfigure(1, weight=1, uniform="m")

        if kind == "Out":
            reason_box, reason_inner = self._card(opts)
            reason_box.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
            tk.Label(
                reason_inner,
                text="Out reason (after each scan)",
                font=(self.font_ui, 9),
                fg=C["muted"],
                bg=C["surface"],
            ).pack(anchor="w")
            row = tk.Frame(reason_inner, bg=C["surface"])
            row.pack(anchor="w", pady=(8, 0))
            for idx, label in enumerate(("Selling", "Workshop", "Garage"), start=1):
                btn = tk.Label(
                    row,
                    text=f"{idx}  {label}",
                    font=(self.font_ui, 10),
                    padx=12,
                    pady=6,
                    cursor="hand2",
                    bg=C["bg"],
                    fg=C["muted"],
                    highlightthickness=1,
                    highlightbackground=C["line"],
                )
                btn.pack(side=tk.LEFT, padx=(0, 6))
                btn.bind("<Button-1>", lambda _e, v=label: self._set_reason(v))
                self._reason_buttons[label] = btn
            tk.Label(
                reason_inner,
                text="Chosen in the modal after qty — 1 / 2 / 3 on numpad",
                font=(self.font_ui, 9),
                fg=C["blue"],
                bg=C["surface"],
            ).pack(anchor="w", pady=(8, 0))

        qty_box, qty_inner = self._card(opts)
        qty_box.grid(row=0, column=1 if kind == "Out" else 0, sticky="nsew", padx=(8 if kind == "Out" else 0, 0))
        if kind == "In":
            qty_box.grid(columnspan=2)
        tk.Label(
            qty_inner,
            text="Default qty (asked again after each scan)",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(anchor="w")
        self.qty_spin = tk.Spinbox(
            qty_inner,
            from_=1,
            to=9999,
            width=10,
            textvariable=self.qty_var,
            font=(self.font_ui, 14),
            relief="flat",
            highlightthickness=1,
            highlightbackground=C["line"],
            highlightcolor=C["blue"],
            bg=C["surface"],
            fg=C["ink"],
            buttonbackground=C["bg"],
        )
        # Only one spin — Out page overwrites; keep reference from last build. Fix: store per page.
        if kind == "In":
            self.qty_spin_in = self.qty_spin
        else:
            self.qty_spin_out = self.qty_spin
        self.qty_spin.pack(anchor="w", pady=(8, 0), ipady=6)
        extra = (
            "After scan: qty → invoice number"
            if kind == "In"
            else "After scan: qty → reason · oversell plays error sound"
        )
        tk.Label(
            qty_inner, text=extra, font=(self.font_ui, 9), fg=C["blue"], bg=C["surface"]
        ).pack(anchor="w", pady=(8, 0))

        result_card, result_inner = self._card(page)
        result_card.pack(fill=tk.BOTH, expand=True)
        tk.Label(
            result_inner, text="Result", font=(self.font_ui, 9), fg=C["muted"], bg=C["surface"]
        ).pack(anchor="w")
        panel = self._make_scroll_panel(result_inner, anim_key=f"result_{kind.lower()}")
        panel["shell"].pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        if kind == "In":
            self._result_in = panel
        else:
            self._result_out = panel
        return page

    def _build_inventory(self, parent: tk.Misc) -> tk.Frame:
        page = tk.Frame(parent, bg=C["bg"])
        page.columnconfigure(0, weight=3)
        page.columnconfigure(1, weight=2)
        page.rowconfigure(0, weight=1)

        left, left_i = self._card(page)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))

        filter_row = tk.Frame(left_i, bg=C["surface"])
        filter_row.pack(fill=tk.X, pady=(0, 8))
        tk.Label(
            filter_row, text="Search SKU, description, location", font=(self.font_ui, 9),
            fg=C["muted"], bg=C["surface"],
        ).pack(side=tk.LEFT)
        self.filter_entry = tk.Entry(
            filter_row,
            textvariable=self.table_filter,
            font=(self.font_ui, 11),
            bg=C["surface"],
            fg=C["ink"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=C["line"],
            highlightcolor=C["blue"],
            insertbackground=C["blue"],
        )
        self.filter_entry.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(12, 0), ipady=5)
        self.location_banner = tk.StringVar(value="")
        tk.Label(
            left_i,
            textvariable=self.location_banner,
            font=(self.font_ui, 10, "bold"),
            fg=C["blue"],
            bg=C["surface"],
            anchor="w",
        ).pack(fill=tk.X, pady=(0, 6))

        cols = ("sys_sku", "sku", "description", "qty", "location", "type", "price")
        tree_wrap = tk.Frame(left_i, bg=C["surface"])
        self.tree = ttk.Treeview(
            tree_wrap, columns=cols, show="headings", style="Inventory.Treeview", selectmode="browse"
        )
        headings = {
            "sys_sku": ("Sys SKU", 80),
            "sku": ("SKU 1", 120),
            "description": ("Description", 220),
            "qty": ("Qty", 60),
            "location": ("Location", 90),
            "type": ("Type", 90),
            "price": ("Selling", 80),
        }
        for key, (title, width) in headings.items():
            self.tree.heading(key, text=title, anchor="w")
            self.tree.column(key, width=width, minwidth=50, anchor="w")
        self._wire_tree_scroll(tree_wrap, self.tree).pack(fill=tk.BOTH, expand=True)
        self.tree.tag_configure("odd", background=C["surface"])
        self.tree.tag_configure("even", background=C["row_alt"])
        self.tree.tag_configure("low", foreground=C["err"])

        right, right_i = self._card(page)
        right.grid(row=0, column=1, sticky="nsew")
        tk.Label(
            right_i, text="Item details", font=(self.font_ui, 9), fg=C["muted"], bg=C["surface"]
        ).pack(anchor="w")
        self._detail_panel = self._make_scroll_panel(right_i, anim_key="detail")
        self._detail_panel["shell"].pack(fill=tk.BOTH, expand=False, pady=(8, 10))
        self._detail_panel["shell"].configure(height=220)
        self._detail_panel["shell"].pack_propagate(False)

        tk.Label(
            right_i, text="Movement history", font=(self.font_ui, 9), fg=C["muted"], bg=C["surface"]
        ).pack(anchor="w")
        hcols = ("timestamp", "dir", "reason", "qty", "invoice")
        hist_wrap = tk.Frame(right_i, bg=C["surface"])
        self.hist_tree = ttk.Treeview(
            hist_wrap,
            columns=hcols,
            show="headings",
            style="Inventory.Treeview",
            selectmode="browse",
            height=10,
        )
        for key, title, width in (
            ("timestamp", "When", 120),
            ("dir", "Dir", 40),
            ("reason", "Reason", 80),
            ("qty", "Qty", 40),
            ("invoice", "Invoice", 80),
        ):
            self.hist_tree.heading(key, text=title, anchor="w")
            self.hist_tree.column(key, width=width, minwidth=36, anchor="w")
        self._wire_tree_scroll(hist_wrap, self.hist_tree).pack(fill=tk.BOTH, expand=True, pady=(6, 0))
        return page

    def _build_reports(self, parent: tk.Misc) -> tk.Frame:
        page = tk.Frame(parent, bg=C["bg"])

        # Date controls + actions
        bar, bar_i = self._card(page)
        bar.pack(fill=tk.X, pady=(0, 10))
        top = tk.Frame(bar_i, bg=C["surface"])
        top.pack(fill=tk.X)
        tk.Label(
            top,
            text="Daily stock movements",
            font=(self.font_ui, 12, "bold"),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(side=tk.LEFT)
        self._secondary_btn(top, "Export Excel…", self._export_daily_report).pack(side=tk.RIGHT)
        self._secondary_btn(top, "Refresh", self._reload_reports).pack(side=tk.RIGHT, padx=(0, 8))

        date_row = tk.Frame(bar_i, bg=C["surface"])
        date_row.pack(fill=tk.X, pady=(12, 0))
        tk.Label(
            date_row, text="Date (YYYY-MM-DD)", font=(self.font_ui, 9), fg=C["muted"], bg=C["surface"]
        ).pack(side=tk.LEFT)
        self.report_date_entry = tk.Entry(
            date_row,
            textvariable=self.report_date,
            font=(self.font_mono, 12),
            bg=C["surface"],
            fg=C["ink"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=C["line"],
            highlightcolor=C["blue"],
            insertbackground=C["blue"],
            width=12,
        )
        self.report_date_entry.pack(side=tk.LEFT, padx=(10, 8), ipady=5)
        self.report_date_entry.bind("<Return>", lambda _e: self._reload_reports())
        self._secondary_btn(date_row, "Today", self._report_today).pack(side=tk.LEFT, padx=(0, 6))
        self._secondary_btn(date_row, "← Prev", lambda: self._report_shift_day(-1)).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        self._secondary_btn(date_row, "Next →", lambda: self._report_shift_day(1)).pack(side=tk.LEFT)

        # Summary chips
        self.report_stats = tk.Frame(page, bg=C["bg"])
        self.report_stats.pack(fill=tk.X, pady=(0, 10))
        self._report_stat_vars = {
            "in_qty": tk.StringVar(value="—"),
            "out_qty": tk.StringVar(value="—"),
            "net": tk.StringVar(value="—"),
            "events": tk.StringVar(value="—"),
            "reasons": tk.StringVar(value="—"),
        }
        chips = [
            ("Received (IN)", "in_qty", C["ok"]),
            ("Removed (OUT)", "out_qty", C["err"]),
            ("Net", "net", C["blue"]),
            ("Events", "events", C["ink"]),
        ]
        for i, (label, key, color) in enumerate(chips):
            card, inner = self._card(self.report_stats)
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            tk.Label(inner, text=label, font=(self.font_ui, 9), fg=C["muted"], bg=C["surface"]).pack(
                anchor="w"
            )
            tk.Label(
                inner,
                textvariable=self._report_stat_vars[key],
                font=(self.font_ui, 20, "bold"),
                fg=color,
                bg=C["surface"],
            ).pack(anchor="w", pady=(4, 0))
            self.report_stats.columnconfigure(i, weight=1, uniform="rep")

        reason_card, reason_i = self._card(page)
        reason_card.pack(fill=tk.X, pady=(0, 10))
        tk.Label(
            reason_i, text="By reason", font=(self.font_ui, 9), fg=C["muted"], bg=C["surface"]
        ).pack(anchor="w")
        tk.Label(
            reason_i,
            textvariable=self._report_stat_vars["reasons"],
            font=(self.font_ui, 11),
            fg=C["ink"],
            bg=C["surface"],
            anchor="w",
            justify="left",
            wraplength=900,
        ).pack(anchor="w", pady=(6, 0))

        # Movements table
        table_card, table_i = self._card(page)
        table_card.pack(fill=tk.BOTH, expand=True)
        head = tk.Frame(table_i, bg=C["surface"])
        head.pack(fill=tk.X, pady=(0, 8))
        tk.Label(
            head, text="Movements that day", font=(self.font_ui, 12, "bold"), fg=C["ink"], bg=C["surface"]
        ).pack(side=tk.LEFT)
        tk.Label(
            head,
            textvariable=self.report_summary_var,
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(side=tk.LEFT, padx=(10, 0))

        cols = (
            "timestamp",
            "sys_sku",
            "sku",
            "direction",
            "reason",
            "qty",
            "before",
            "after",
            "location",
            "invoice",
        )
        wrap = tk.Frame(table_i, bg=C["surface"])
        self.report_tree = ttk.Treeview(
            wrap, columns=cols, show="headings", style="Inventory.Treeview", selectmode="browse"
        )
        widths = {
            "timestamp": 140,
            "sys_sku": 70,
            "sku": 110,
            "direction": 50,
            "reason": 90,
            "qty": 50,
            "before": 60,
            "after": 60,
            "location": 80,
            "invoice": 90,
        }
        titles = {
            "timestamp": "When",
            "sys_sku": "Sys SKU",
            "sku": "SKU",
            "direction": "Dir",
            "reason": "Reason",
            "qty": "Qty",
            "before": "Before",
            "after": "After",
            "location": "Location",
            "invoice": "Invoice",
        }
        for key in cols:
            self.report_tree.heading(key, text=titles[key], anchor="w")
            self.report_tree.column(key, width=widths[key], minwidth=40, anchor="w")
        self._wire_tree_scroll(wrap, self.report_tree, horizontal=True).pack(fill=tk.BOTH, expand=True)
        self.report_tree.tag_configure("odd", background=C["surface"])
        self.report_tree.tag_configure("even", background=C["row_alt"])
        self.report_tree.tag_configure("in", foreground=C["ok"])
        self.report_tree.tag_configure("out", foreground=C["err"])
        return page

    def _build_audit(self, parent: tk.Misc) -> tk.Frame:
        page = tk.Frame(parent, bg=C["bg"])
        card, inner = self._card(page)
        card.pack(fill=tk.BOTH, expand=True)
        head = tk.Frame(inner, bg=C["surface"])
        head.pack(fill=tk.X, pady=(0, 8))
        tk.Label(head, text="Audit log", font=(self.font_ui, 12, "bold"), fg=C["ink"], bg=C["surface"]).pack(
            side=tk.LEFT
        )
        self.audit_count_var = tk.StringVar(value="")
        tk.Label(head, textvariable=self.audit_count_var, font=(self.font_ui, 9), fg=C["muted"], bg=C["surface"]).pack(
            side=tk.LEFT, padx=(10, 0)
        )
        self._secondary_btn(head, "Refresh", self._reload_audit).pack(side=tk.RIGHT)

        filter_row = tk.Frame(inner, bg=C["surface"])
        filter_row.pack(fill=tk.X, pady=(0, 8))
        tk.Label(filter_row, text="Search (SKU, reason, invoice, location)", font=(self.font_ui, 9), fg=C["muted"], bg=C["surface"]).pack(
            side=tk.LEFT
        )
        self.audit_filter_entry = tk.Entry(
            filter_row,
            textvariable=self.audit_filter,
            font=(self.font_ui, 11),
            bg=C["surface"],
            fg=C["ink"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=C["line"],
            highlightcolor=C["blue"],
            insertbackground=C["blue"],
        )
        self.audit_filter_entry.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(12, 0), ipady=5)

        cols = ("timestamp", "sku", "direction", "reason", "qty", "before", "after", "location", "invoice")
        audit_wrap = tk.Frame(inner, bg=C["surface"])
        self.audit_tree = ttk.Treeview(
            audit_wrap, columns=cols, show="headings", style="Inventory.Treeview", selectmode="browse"
        )
        widths = {
            "timestamp": 140, "sku": 110, "direction": 50, "reason": 90, "qty": 50,
            "before": 60, "after": 60, "location": 80, "invoice": 90,
        }
        titles = {
            "timestamp": "Timestamp",
            "sku": "SKU",
            "direction": "Dir",
            "reason": "Reason",
            "qty": "Qty",
            "before": "Before",
            "after": "After",
            "location": "Location",
            "invoice": "Invoice",
        }
        for key in cols:
            self.audit_tree.heading(key, text=titles[key], anchor="w")
            self.audit_tree.column(key, width=widths[key], minwidth=40, anchor="w")
        self._wire_tree_scroll(audit_wrap, self.audit_tree, horizontal=True).pack(
            fill=tk.BOTH, expand=True
        )
        self.audit_tree.tag_configure("odd", background=C["surface"])
        self.audit_tree.tag_configure("even", background=C["row_alt"])
        self.audit_tree.tag_configure("in", foreground=C["ok"])
        self.audit_tree.tag_configure("out", foreground=C["err"])
        return page

    def _build_settings(self, parent: tk.Misc) -> tk.Frame:
        page = tk.Frame(parent, bg=C["bg"])
        card, inner = self._card(page)
        card.pack(fill=tk.X)
        tk.Label(inner, text="Encrypted database", font=(self.font_ui, 12, "bold"), fg=C["ink"], bg=C["surface"]).pack(
            anchor="w"
        )
        tk.Label(
            inner,
            textvariable=self.db_path_var,
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
            wraplength=640,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(8, 12))
        tk.Label(
            inner,
            text="Data is AES-GCM encrypted at rest and only readable through Cthulu on this machine.",
            font=(self.font_ui, 10),
            fg=C["ink"],
            bg=C["surface"],
            wraplength=640,
            justify="left",
            anchor="w",
        ).pack(anchor="w")
        row = tk.Frame(inner, bg=C["surface"])
        row.pack(anchor="w", pady=(16, 0))
        self._primary_btn(row, "Re-import seed…", self._reimport_seed).pack(side=tk.LEFT, padx=(0, 8))
        self._secondary_btn(row, "Choose seed workbook…", self._choose_seed).pack(side=tk.LEFT)
        return page

    def _primary_btn(self, parent, text: str, command) -> tk.Label:
        btn = tk.Label(
            parent,
            text=text,
            font=(self.font_ui, 13, "bold"),
            bg=C["blue"],
            fg="#FFFFFF",
            padx=22,
            pady=12,
            cursor="hand2",
        )
        btn.bind("<Button-1>", lambda _e: command())
        btn.bind("<Enter>", lambda _e: btn.configure(bg=C["blue_hover"]))
        btn.bind("<Leave>", lambda _e: btn.configure(bg=C["blue"]))
        return btn

    def _secondary_btn(self, parent, text: str, command) -> tk.Label:
        btn = tk.Label(
            parent,
            text=text,
            font=(self.font_ui, 13),
            bg=C["surface"],
            fg=C["ink"],
            padx=22,
            pady=12,
            cursor="hand2",
            highlightthickness=1,
            highlightbackground=C["line"],
        )
        btn.bind("<Button-1>", lambda _e: command())
        btn.bind(
            "<Enter>",
            lambda _e: btn.configure(highlightbackground=C["blue"], fg=C["blue"]),
        )
        btn.bind(
            "<Leave>",
            lambda _e: btn.configure(highlightbackground=C["line"], fg=C["ink"]),
        )
        return btn

    # --- Events / navigation ---
    def _bind_events(self) -> None:
        self.scan_entry.bind("<Return>", self._on_scan)
        self.scan_entry.bind("<KP_Enter>", self._on_scan)
        self.table_filter.trace_add("write", lambda *_: self._apply_table_filter())
        self.audit_filter.trace_add("write", lambda *_: self._apply_audit_filter())
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.bind("<Escape>", self._on_escape)
        self.bind("<Control-1>", lambda _e: self._set_mode("Dashboard"))
        self.bind("<Control-2>", lambda _e: self._set_mode("In"))
        self.bind("<Control-3>", lambda _e: self._set_mode("Out"))
        self.bind("<Control-4>", lambda _e: self._set_mode("Inventory"))
        self.bind("<Control-5>", lambda _e: self._set_mode("Reports"))
        self.bind("<Control-6>", lambda _e: self._set_mode("Audit"))
        self.bind("<Control-7>", lambda _e: self._set_mode("Settings"))
        self.bind("<FocusIn>", lambda _e: self.after(40, self._refocus_if_needed))

    def _set_mode(self, value: str) -> None:
        self.mode.set(value)
        self.page_title.set(value)
        self._location_filter = None
        self.location_banner.set("")
        self._refresh_nav()
        self._sync_scan_bar(value)
        for name, page in self._pages.items():
            page.pack_forget()
        page = self._pages[value]
        page.pack(fill=tk.BOTH, expand=True)
        self._animate_page_switch(page)
        if value == "Dashboard":
            self._reload_dashboard()
        elif value == "Inventory":
            self._reload_table()
            self._show_detail_message(
                "No item selected",
                hint="Select a row or search the table.",
            )
        elif value == "Reports":
            if not self.report_date.get().strip():
                self.report_date.set(date.today().isoformat())
            self._reload_reports()
        elif value == "Audit":
            self.audit_filter.set("")
            self._reload_audit()
        elif value == "Out":
            self._refresh_reason_chrome()
            self._show_result_message("Ready to scan out stock", hint="Scan Sys SKU → qty → reason")
        elif value == "In":
            self._show_result_message("Ready to receive stock", hint="Scan Sys SKU → qty → invoice")
        self._focus_scan()

    def _sync_scan_bar(self, mode: str | None = None) -> None:
        mode = mode or self.mode.get()
        if mode in ("Inventory", "Reports"):
            self.scan_bar.pack_forget()
            return
        if not self.scan_bar.winfo_ismapped():
            self.scan_bar.pack(fill=tk.X, pady=(0, 8), after=self._main_header)

    def _set_reason(self, value: str) -> None:
        if self.mode.get() != "Out":
            return
        self.out_reason.set(value)
        self._refresh_reason_chrome()
        self._focus_scan()

    def _refresh_reason_chrome(self) -> None:
        current = self.out_reason.get()
        for label, btn in self._reason_buttons.items():
            active = label == current
            solid = REASON_COLORS.get(label, C["blue"])
            btn.configure(
                bg=C["bg"],
                fg=solid if active else C["ink"],
                highlightbackground=solid if active else C["line"],
                font=(self.font_ui, 10, "bold" if active else "normal"),
            )

    def _on_escape(self, _event=None) -> None:
        if self._modal_open:
            return
        self.scan_entry.delete(0, tk.END)
        if self._location_filter:
            self._location_filter = None
            self.location_banner.set("")
            self._apply_table_filter()
        self._focus_scan()

    def _focus_scan(self) -> None:
        try:
            if self.mode.get() == "Inventory":
                if hasattr(self, "filter_entry"):
                    self.filter_entry.focus_set()
                return
            if self.mode.get() == "Reports":
                if hasattr(self, "report_date_entry"):
                    self.report_date_entry.focus_set()
                return
            focused = self.focus_get()
            if focused in (
                getattr(self, "filter_entry", None),
                getattr(self, "audit_filter_entry", None),
                getattr(self, "qty_spin_in", None),
                getattr(self, "qty_spin_out", None),
                getattr(self, "sidebar_search_entry", None),
            ):
                return
            if not self.scan_bar.winfo_ismapped():
                return
            self.scan_entry.focus_set()
            self.scan_entry.selection_range(0, tk.END)
        except tk.TclError:
            pass

    def _refocus_if_needed(self) -> None:
        if self.mode.get() in ("Inventory", "Reports"):
            return
        focused = self.focus_get()
        keep = (
            getattr(self, "qty_spin_in", None),
            getattr(self, "qty_spin_out", None),
            self.scan_entry,
            getattr(self, "filter_entry", None),
            getattr(self, "audit_filter_entry", None),
            getattr(self, "report_date_entry", None),
            getattr(self, "tree", None),
            getattr(self, "audit_tree", None),
            getattr(self, "hist_tree", None),
            getattr(self, "report_tree", None),
            getattr(self, "sidebar_search_entry", None),
        )
        if focused in keep:
            return
        if isinstance(focused, (tk.Entry, tk.Spinbox, tk.Text)):
            return
        self._focus_scan()

    def _on_sidebar_search(self, _event=None) -> None:
        q = self.sidebar_search.get().strip()
        if not q:
            return
        self._set_mode("Inventory")
        self.table_filter.set(q)
        self.sidebar_search.set("")
        self._focus_scan()

    # --- Panel helpers ---
    def _active_result_panel(self) -> dict:
        return self._result_in if self.mode.get() == "In" else self._result_out

    def _finish_panel(self, panel: dict, *, error: bool = False) -> None:
        sync = panel.get("sync")
        if sync:
            self.after_idle(sync)
            canvas = panel.get("canvas")
            if canvas is not None:
                self.after_idle(lambda c=canvas: c.yview_moveto(0))
        self._panel_flash(panel, error=error)

    def _lbl(self, parent, text, *, size=11, weight="normal", fg=C["ink"], wrap=0) -> tk.Label:
        arabic = contains_arabic(text)
        shown = display_text(text)
        font_name = self.font_ar if arabic else self.font_ui
        # Tk "bold" often breaks Arabic glyph coverage — keep regular for Arabic
        font = (font_name, size) if arabic else (font_name, size, weight)
        return tk.Label(
            parent,
            text=shown,
            font=font,
            fg=fg,
            bg=C["bg"],
            anchor="e" if arabic else "w",
            justify="right" if arabic else "left",
            wraplength=wrap or 0,
        )

    def _show_result_message(self, text: str, *, error: bool = False, hint: str | None = None) -> None:
        if self.mode.get() not in ("In", "Out"):
            return
        panel = self._active_result_panel()
        self._panel_clear(panel)
        self._lbl(panel["body"], text, size=13, weight="bold", fg=C["err"] if error else C["ink"], wrap=520).pack(anchor="w")
        if hint:
            self._lbl(panel["body"], hint, size=10, fg=C["muted"], wrap=520).pack(anchor="w", pady=(8, 0))
        self._finish_panel(panel, error=error)
        if error:
            play_error_sound(self)

    def _show_result_item(self, item: Item, *, badge: str, tone: str = "blue", hint: str | None = None) -> None:
        panel = self._active_result_panel()
        self._render_item(panel, item, badge=badge, tone=tone, hint=hint)

    def _show_result_movement(self, result: MovementResult) -> None:
        panel = self._active_result_panel()
        self._panel_clear(panel)
        body = panel["body"]
        is_in = result.direction.upper() == "IN"
        if is_in:
            fg = C["ok"]
        else:
            fg = REASON_COLORS.get(result.reason, C["err"])
        badge = f"{result.direction}  ·  {result.reason}  ·  ×{result.qty}"
        if result.invoice_no:
            badge += f"  ·  INV {result.invoice_no}"
        self._lbl(body, badge, size=12, weight="bold", fg=fg).pack(anchor="w")
        self._lbl(body, "QTY CHANGE", size=8, fg=C["muted"]).pack(anchor="w", pady=(12, 0))
        self._lbl(body, f"{result.qty_before}   →   {result.qty_after}", size=18, weight="bold", fg=fg).pack(anchor="w", pady=(2, 0))
        self._lbl(
            body,
            f"Sys SKU  {result.item.sys_sku}",
            size=12,
            weight="bold",
            fg=C["blue"],
        ).pack(anchor="w", pady=(14, 0))
        self._lbl(body, result.item.description or "(no description)", size=14, weight="bold", wrap=520).pack(anchor="w", pady=(2, 0))
        self._field_grid(body, result.item)
        self._finish_panel(panel)

    def _show_detail_message(self, text: str, *, error: bool = False, hint: str | None = None) -> None:
        self._panel_clear(self._detail_panel)
        self._lbl(self._detail_panel["body"], text, size=12, weight="bold", fg=C["err"] if error else C["ink"], wrap=360).pack(anchor="w")
        if hint:
            self._lbl(self._detail_panel["body"], hint, size=10, fg=C["muted"], wrap=360).pack(anchor="w", pady=(8, 0))
        self.hist_tree.delete(*self.hist_tree.get_children())
        self._finish_panel(self._detail_panel, error=error)
        if error:
            play_error_sound(self)

    def _show_detail_item(self, item: Item) -> None:
        self._render_item(self._detail_panel, item)
        self._load_item_history(item.sys_sku)

    def _show_detail_location(self, location: str, items: list[Item]) -> None:
        self._panel_clear(self._detail_panel)
        body = self._detail_panel["body"]
        self._lbl(body, f"Location {location}", size=14, weight="bold").pack(anchor="w")
        self._lbl(body, f"{len(items)} SKU(s) in this bin", size=11, fg=C["muted"]).pack(anchor="w", pady=(4, 0))
        total = sum(i.qty_on_hand for i in items)
        self._lbl(body, f"Total units: {total}", size=12, weight="bold", fg=C["blue"]).pack(anchor="w", pady=(10, 0))
        self.hist_tree.delete(*self.hist_tree.get_children())
        self._finish_panel(self._detail_panel)

    def _render_item(
        self, panel: dict, item: Item, *, badge: str | None = None, tone: str = "blue", hint: str | None = None
    ) -> None:
        self._panel_clear(panel)
        body = panel["body"]
        tones = {"blue": C["blue"], "ok": C["ok"], "err": C["err"], "warn": C["workshop"]}
        if badge:
            self._lbl(body, badge, size=11, weight="bold", fg=tones.get(tone, C["blue"])).pack(anchor="w")
        self._lbl(
            body,
            f"Sys SKU  {item.sys_sku}",
            size=12,
            weight="bold",
            fg=C["blue"],
        ).pack(anchor="w", pady=(8 if badge else 0, 0))
        self._lbl(body, f"SKU 1  {item.sku}", size=10, fg=C["muted"]).pack(anchor="w", pady=(2, 0))
        if item.sku_alt and item.sku_alt != item.sku:
            self._lbl(body, f"SKU 2  {item.sku_alt}", size=9, fg=C["muted"]).pack(anchor="w")
        self._lbl(body, item.description or "(no description)", size=14, weight="bold", wrap=360).pack(anchor="w", pady=(4, 0))
        if item.description_ar:
            self._lbl(body, item.description_ar, size=11, fg=C["muted"], wrap=360).pack(anchor="w", pady=(2, 0))
        self._field_grid(body, item)
        if hint:
            self._lbl(body, hint, size=10, fg=C["muted"], wrap=360).pack(anchor="w", pady=(4, 0))
        self._finish_panel(panel)

    def _field_grid(self, parent: tk.Misc, item: Item) -> None:
        grid = tk.Frame(parent, bg=C["bg"])
        grid.pack(fill=tk.X, pady=(10, 0))
        fields = [
            ("On hand", str(item.qty_on_hand)),
            ("Min stock", str(item.min_stock)),
            ("Location", item.location or "—"),
            ("Type", item.item_type or "—"),
            ("Cost", f"{item.cost:g}"),
            ("Selling", f"{item.selling_price:g}"),
        ]
        for i in range(3):
            grid.columnconfigure(i, weight=1, uniform="f")
        for idx, (label, value) in enumerate(fields):
            r, c = divmod(idx, 3)
            cell = tk.Frame(grid, bg=C["bg"])
            cell.grid(row=r, column=c, sticky="nsew", padx=(0, 8), pady=(0, 8))
            self._lbl(cell, label.upper(), size=8, fg=C["muted"]).pack(anchor="w")
            self._lbl(cell, value, size=12, weight="bold").pack(anchor="w", pady=(2, 0))

    def _load_item_history(self, sys_sku: str) -> None:
        self.hist_tree.delete(*self.hist_tree.get_children())
        if not self.store:
            return
        for mov in self.store.list_movements(sys_sku=sys_sku, limit=200):
            self.hist_tree.insert(
                "",
                tk.END,
                values=(mov.timestamp, mov.direction, mov.reason, mov.qty, mov.invoice_no or "—"),
            )

    # --- Data views ---
    def _reload_dashboard(self) -> None:
        if not self.store:
            return
        s = self.store.dashboard_stats()
        self._dash_vars["items"].set(f"{s.item_count:,}")
        self._dash_vars["qty"].set(f"{s.total_qty:,}")
        self._dash_vars["value"].set(f"{s.inventory_value:,.2f}")
        self._dash_vars["low"].set(f"{s.low_stock_count:,}")
        self._dash_vars["locs"].set(f"{s.location_count:,}")
        self._dash_vars["movs"].set(f"{s.movement_count:,}")

    def _reload_table(self) -> None:
        if not self.store:
            self._items_cache = []
        else:
            try:
                self._items_cache = self.store.list_all()
            except InventoryError as exc:
                self._items_cache = []
                self._show_detail_message(str(exc), error=True)
        self._apply_table_filter()

    def _apply_table_filter(self) -> None:
        query = self.table_filter.get().strip().lower()
        self.tree.delete(*self.tree.get_children())
        rows = self._items_cache
        if self._location_filter:
            loc = self._location_filter.lower()
            rows = [i for i in rows if (i.location or "").lower() == loc]
        if query:
            rows = [
                i
                for i in rows
                if query in i.sku.lower()
                or query in (i.sku_alt or "").lower()
                or query in i.description.lower()
                or query in (i.description_ar or "").lower()
                or query in (i.location or "").lower()
                or query in (i.item_type or "").lower()
                or query in i.sys_sku.lower()
            ]
        for idx, item in enumerate(rows):
            tags = ["even" if idx % 2 else "odd"]
            if item.qty_on_hand <= item.min_stock:
                tags.append("low")
            # Prefer English in the grid; fall back to shaped Arabic if EN missing
            desc = item.description.strip() or display_text(item.description_ar)
            loc = display_text(item.location) if contains_arabic(item.location) else item.location
            typ = display_text(item.item_type) if contains_arabic(item.item_type) else item.item_type
            self.tree.insert(
                "",
                tk.END,
                iid=item.sys_sku,
                values=(
                    item.sys_sku,
                    item.sku,
                    desc,
                    item.qty_on_hand,
                    loc,
                    typ,
                    f"{item.selling_price:g}",
                ),
                tags=tuple(tags),
            )

    def _on_tree_select(self, _event=None) -> None:
        selected = self.tree.selection()
        if not selected or not self.store:
            return
        item = self.store.get_by_sys_sku(selected[0])
        if item:
            self._selected_sys_sku = item.sys_sku
            self._show_detail_item(item)
            self.status_var.set(f"Selected · Sys {item.sys_sku}")

    def _select_item(self, item: Item) -> None:
        self._location_filter = None
        self.location_banner.set("")
        if item.sys_sku not in self.tree.get_children():
            self.table_filter.set("")
            self._apply_table_filter()
        if item.sys_sku in self.tree.get_children():
            self.tree.selection_set(item.sys_sku)
            self.tree.see(item.sys_sku)
            self.tree.focus(item.sys_sku)
        self._selected_sys_sku = item.sys_sku
        self._show_detail_item(item)

    # --- Reports ---
    def _parse_report_date(self) -> str:
        raw = self.report_date.get().strip()
        if not raw:
            raw = date.today().isoformat()
            self.report_date.set(raw)
        try:
            parsed = datetime.strptime(raw[:10], "%Y-%m-%d").date()
        except ValueError as exc:
            raise InventoryError("Date must be YYYY-MM-DD.") from exc
        return parsed.isoformat()

    def _report_today(self) -> None:
        self.report_date.set(date.today().isoformat())
        self._reload_reports()

    def _report_shift_day(self, delta: int) -> None:
        try:
            current = datetime.strptime(self._parse_report_date(), "%Y-%m-%d").date()
        except InventoryError:
            current = date.today()
        self.report_date.set((current + timedelta(days=delta)).isoformat())
        self._reload_reports()

    def _reload_reports(self) -> None:
        if not self.store:
            return
        try:
            day = self._parse_report_date()
            summary = self.store.daily_summary(day)
            movs = self.store.list_movements_for_date(day)
        except InventoryError as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self)
            return

        self._report_movements = movs
        self._report_stat_vars["in_qty"].set(f"{summary.in_qty:,}")
        self._report_stat_vars["out_qty"].set(f"{summary.out_qty:,}")
        net = summary.in_qty - summary.out_qty
        self._report_stat_vars["net"].set(f"{net:+,}" if net else "0")
        self._report_stat_vars["events"].set(f"{summary.in_count + summary.out_count:,}")
        if summary.by_reason:
            parts = [f"{reason}: {qty}" for reason, qty in sorted(summary.by_reason.items())]
            self._report_stat_vars["reasons"].set("  ·  ".join(parts))
        else:
            self._report_stat_vars["reasons"].set("No movements for this date.")

        self.report_tree.delete(*self.report_tree.get_children())
        for idx, mov in enumerate(movs):
            parity = "even" if idx % 2 else "odd"
            direction_tag = "in" if mov.direction.upper() == "IN" else "out"
            self.report_tree.insert(
                "",
                tk.END,
                iid=f"r{mov.row}",
                values=(
                    mov.timestamp,
                    mov.sys_sku,
                    mov.sku,
                    mov.direction,
                    mov.reason,
                    mov.qty,
                    mov.qty_before,
                    mov.qty_after,
                    mov.location,
                    mov.invoice_no or "—",
                ),
                tags=(parity, direction_tag),
            )
        if not movs:
            self.report_summary_var.set(f"No movements on {day}")
        else:
            self.report_summary_var.set(
                f"{len(movs)} movement(s) on {day}  ·  IN {summary.in_qty}  ·  OUT {summary.out_qty}"
            )
        self.status_var.set(f"Reports · {day}")

    def _export_daily_report(self) -> None:
        if not self.store:
            return
        try:
            day = self._parse_report_date()
        except InventoryError as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self)
            return
        path = filedialog.asksaveasfilename(
            title=f"{APP_TITLE} — export daily report",
            defaultextension=".xlsx",
            filetypes=[("Excel workbooks", "*.xlsx"), ("All files", "*.*")],
            initialfile=f"Cthulu-report-{day}.xlsx",
            parent=self,
        )
        if not path:
            return
        try:
            out = self.store.export_daily_report(Path(path), day)
            self.status_var.set(f"Report saved · {out.name}")
            messagebox.showinfo(APP_TITLE, f"Report saved:\n{out}", parent=self)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"Export failed:\n{exc}", parent=self)

    def _reload_audit(self) -> None:
        if not self.store:
            self._movements_cache = []
        else:
            try:
                self._movements_cache = self.store.list_movements()
            except InventoryError as exc:
                self._movements_cache = []
                self.status_var.set(f"Audit load failed · {exc}")
        self._apply_audit_filter()

    def _apply_audit_filter(self) -> None:
        query = self.audit_filter.get().strip().lower()
        self.audit_tree.delete(*self.audit_tree.get_children())
        rows = self._movements_cache
        if query:
            rows = [
                m
                for m in rows
                if query in m.timestamp.lower()
                or query in m.sku.lower()
                or query in m.direction.lower()
                or query in m.reason.lower()
                or query in m.location.lower()
                or query in (m.invoice_no or "").lower()
            ]
        for idx, mov in enumerate(rows):
            parity = "even" if idx % 2 else "odd"
            direction_tag = "in" if mov.direction.upper() == "IN" else "out"
            self.audit_tree.insert(
                "",
                tk.END,
                iid=f"m{mov.row}",
                values=(
                    mov.timestamp, mov.sku, mov.direction, mov.reason, mov.qty,
                    mov.qty_before, mov.qty_after, mov.location, mov.invoice_no or "—",
                ),
                tags=(parity, direction_tag),
            )
        total = len(self._movements_cache)
        shown = len(rows)
        if total == 0:
            self.audit_count_var.set("No movements yet")
        elif shown == total:
            self.audit_count_var.set(f"{total} event(s)")
        else:
            self.audit_count_var.set(f"Showing {shown} of {total}")

    # --- Settings actions ---
    def _choose_seed(self) -> None:
        path = filedialog.askopenfilename(
            title=f"{APP_TITLE} — seed workbook",
            filetypes=[("Excel workbooks", "*.xlsx"), ("All files", "*.*")],
            initialdir=str(Path.home() / "Downloads"),
            parent=self,
        )
        if path:
            self._do_reimport(Path(path))

    def _reimport_seed(self) -> None:
        if not messagebox.askyesno(
            APP_TITLE,
            "Re-import will REPLACE all items and clear movement history.\nContinue?",
            parent=self,
        ):
            return
        seed = DEFAULT_SEED if DEFAULT_SEED.exists() else None
        if seed is None:
            self._choose_seed()
            return
        self._do_reimport(seed)

    def _do_reimport(self, path: Path) -> None:
        if not self.store:
            return
        try:
            n = self.store.import_seed_workbook(path, replace=True)
            self.status_var.set(f"Imported {n} items from {path.name}")
            self._reload_dashboard()
            self._reload_table()
            messagebox.showinfo(APP_TITLE, f"Imported {n} items.", parent=self)
        except InventoryError as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self)

    # --- Scan / move flows ---
    def _on_scan(self, _event=None) -> None:
        code = self.scan_entry.get().strip()
        self.scan_entry.delete(0, tk.END)
        if not code:
            self._focus_scan()
            return
        if not self.store:
            self.status_var.set("Warehouse not open.")
            play_error_sound(self)
            self._focus_scan()
            return

        mode = self.mode.get()
        try:
            # Location handling
            location = None
            if is_location_code(code):
                location = parse_location_code(code)
            elif self.store.location_exists(code):
                location = code.strip()

            if location is not None:
                if mode == "Audit":
                    self.audit_filter.set(location)
                    self.status_var.set(f"Audit filtered · {location}")
                elif mode in ("Inventory", "Dashboard"):
                    if mode == "Dashboard":
                        self._set_mode("Inventory")
                    self._location_filter = location
                    self.table_filter.set("")
                    self._apply_table_filter()
                    items = self.store.list_by_location(location)
                    self.location_banner.set(f"Location filter: {location}  ·  {len(items)} SKU(s)")
                    self._show_detail_location(location, items)
                    self.status_var.set(f"Shelf · {location}")
                else:
                    items = self.store.list_by_location(location)
                    if not items:
                        self._show_result_message(f"No SKUs on shelf '{location}'.", error=True)
                    else:
                        lines = [f"{i.sku:<16} {i.qty_on_hand:>4}  {i.description}" for i in items]
                        self._show_result_message(
                            f"Shelf {location}  ·  {len(items)} SKU(s)",
                            hint="\n".join(lines[:12]) + ("\n…" if len(lines) > 12 else ""),
                        )
                    self.status_var.set(f"Shelf · {location}")
            else:
                self._handle_sku(code)
        except InventoryError as exc:
            play_error_sound(self)
            if mode == "Inventory":
                self._show_detail_message(str(exc), error=True)
            elif mode in ("In", "Out"):
                self._show_result_message(str(exc), error=True)
            else:
                messagebox.showerror(APP_TITLE, str(exc), parent=self)
            self.status_var.set("Scan failed")
        finally:
            if not self._modal_open:
                self._pulse_scan_border()
                self._flash_widget(
                    "scan_card",
                    self.scan_card,
                    flash=C["blue_soft"],
                    rest=C["surface"],
                    steps=28,
                    delay_ms=24,
                )
                self._focus_scan()

    def _handle_sku(self, sku: str) -> None:
        assert self.store is not None
        mode = self.mode.get()
        item = self.store.find_by_code(sku)
        if item is None:
            raise InventoryError(f"Unknown SKU: {sku}")

        if mode == "Audit":
            self.audit_filter.set(item.sys_sku)
            self.status_var.set(f"Audit filtered · Sys {item.sys_sku}")
            return

        # If In/Out not selected yet, ask before moving stock
        if mode not in ("In", "Out"):
            choice = self._prompt_in_or_out(item)
            if choice is None:
                self.status_var.set("Scan cancelled")
                return
            if choice == "View":
                self._set_mode("Inventory")
                self._select_item(item)
                self.status_var.set(f"Lookup · Sys {item.sys_sku}")
                return
            self._set_mode(choice)
            mode = choice

        if mode == "In":
            self._run_in_flow(item)
            return

        if mode == "Out":
            self._run_out_flow(item)
            return

    def _run_in_flow(self, item: Item) -> None:
        assert self.store is not None
        self._show_result_item(
            item, badge="Receiving", tone="ok", hint="Enter quantity, then invoice number."
        )
        qty = self._prompt_qty(item, direction="IN")
        if qty is None:
            self._show_result_message("In cancelled — no stock change.")
            self.status_var.set("In cancelled")
            return
        self.qty_var.set(str(qty))
        invoice = self._prompt_invoice(item, qty)
        if invoice is None:
            self._show_result_message("In cancelled — no stock change.")
            self.status_var.set("In cancelled")
            return
        result = self.store.adjust_qty(
            item.sys_sku, "IN", "Receiving", qty, invoice_no=invoice
        )
        self._show_result_movement(result)
        self.status_var.set(f"IN {qty} × Sys {item.sys_sku} · INV {invoice}")

    def _run_out_flow(self, item: Item) -> None:
        assert self.store is not None
        self._show_result_item(
            item, badge="Removing stock", tone="warn", hint="Enter quantity, then reason."
        )
        qty = self._prompt_qty(item, direction="OUT")
        if qty is None:
            self._show_result_message("Out cancelled — no stock change.")
            self.status_var.set("Out cancelled")
            return
        if qty > item.qty_on_hand:
            play_error_sound(self)
            self._show_result_message(
                f"Insufficient stock for Sys SKU {item.sys_sku}",
                error=True,
                hint=f"On hand {item.qty_on_hand}, requested {qty}.",
            )
            self.status_var.set("Out blocked · insufficient stock")
            return
        self.qty_var.set(str(qty))
        self._show_result_item(
            item,
            badge=f"Qty ×{qty} — choose reason",
            tone="warn",
            hint="1 Selling · 2 Workshop · 3 Garage  (Esc cancels)",
        )
        reason = self._prompt_out_reason(item, qty)
        if reason is None:
            self._show_result_message("Out cancelled — no stock change.")
            self.status_var.set("Out cancelled")
            return
        self.out_reason.set(reason)
        self._refresh_reason_chrome()
        try:
            result = self.store.adjust_qty(item.sys_sku, "OUT", reason, qty)
        except InventoryError as exc:
            play_error_sound(self)
            self._show_result_message(str(exc), error=True)
            self.status_var.set("Out blocked")
            return
        self._show_result_movement(result)
        self.status_var.set(f"OUT/{reason} {qty} × Sys {item.sys_sku}")

    # --- Modals ---
    def _fade_modal(self, win: tk.Toplevel, *, w: int, h: int, x: int, y: int) -> None:
        try:
            win.attributes("-alpha", 0.0)
        except tk.TclError:
            return

        def tick(step: int = 0) -> None:
            alpha = _ease_in_out(min(1.0, step / 16))
            try:
                win.attributes("-alpha", alpha)
            except tk.TclError:
                return
            rise = y - int(22 * _ease_out(alpha))
            win.geometry(f"{w}x{h}+{max(0, x)}+{max(0, rise)}")
            if step < 16:
                win.after(22, lambda: tick(step + 1))

        win.after(10, tick)

    def _prompt_in_or_out(self, item: Item) -> str | None:
        """Ask for In / Out when the user hasn't selected a move mode yet."""
        self._modal_open = True
        chosen: dict[str, str | None] = {"value": None}
        win = tk.Toplevel(self)
        win.title("Choose action")
        win.configure(bg=C["surface"])
        win.transient(self)
        win.grab_set()
        win.resizable(False, False)
        self.update_idletasks()
        w, h = 440, 380
        x = self.winfo_rootx() + (self.winfo_width() - w) // 2
        y = self.winfo_rooty() + (self.winfo_height() - h) // 2
        win.geometry(f"{w}x{h}+{max(0, x)}+{max(0, y)}")
        self._fade_modal(win, w=w, h=h, x=x, y=y)

        pad = tk.Frame(win, bg=C["surface"], padx=24, pady=20)
        pad.pack(fill=tk.BOTH, expand=True)
        tk.Label(
            pad,
            text="In or Out?",
            font=(self.font_ui, 18, "bold"),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(anchor="w")
        desc = item.description or ""
        if contains_arabic(desc):
            desc = display_text(desc)
        tk.Label(
            pad,
            text=f"Sys {item.sys_sku}  ·  {item.sku}  ·  {desc}",
            font=(self.font_ui, 11),
            fg=C["muted"],
            bg=C["surface"],
            wraplength=380,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(6, 4))
        if item.description_ar:
            tk.Label(
                pad,
                text=display_text(item.description_ar),
                font=(self.font_ar, 11),
                fg=C["muted"],
                bg=C["surface"],
                anchor="e",
                justify="right",
                wraplength=380,
            ).pack(anchor="e", pady=(0, 8))
        tk.Label(
            pad,
            text=f"On hand {item.qty_on_hand}  ·  {item.location or 'no location'}",
            font=(self.font_ui, 10),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(anchor="w", pady=(0, 16))

        def pick(value: str) -> None:
            chosen["value"] = value
            win.destroy()

        def cancel(_event=None) -> None:
            chosen["value"] = None
            win.destroy()

        buttons = tk.Frame(pad, bg=C["surface"])
        buttons.pack(fill=tk.X)
        options = (
            ("1", "In", "Receive stock", C["ok"]),
            ("2", "Out", "Remove stock", C["workshop"]),
            ("3", "View", "Details only — no stock change", C["blue"]),
        )
        for key, value, subtitle, color in options:
            btn = tk.Label(
                buttons,
                text=f"{key}    {value}\n{subtitle}",
                font=(self.font_ui, 14, "bold"),
                fg=color,
                bg=C["surface"],
                anchor="w",
                justify="left",
                padx=12,
                pady=12,
                cursor="hand2",
                highlightthickness=1,
                highlightbackground=C["line"],
            )
            btn.pack(fill=tk.X, pady=(0, 10))
            btn.bind("<Button-1>", lambda _e, v=value: pick(v))
            btn.bind(
                "<Enter>",
                lambda _e, b=btn, c=color: b.configure(highlightbackground=c),
            )
            btn.bind(
                "<Leave>",
                lambda _e, b=btn: b.configure(highlightbackground=C["line"]),
            )

        tk.Label(
            pad,
            text="Numpad / keys:  1 In   2 Out   3 View   ·   Esc cancel",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(anchor="w", pady=(4, 0))

        key_map = {
            "1": "In",
            "2": "Out",
            "3": "View",
            "KP_1": "In",
            "KP_2": "Out",
            "KP_3": "View",
        }

        def on_key(event) -> str | None:
            if event.keysym in ("Escape", "0", "KP_0"):
                cancel()
                return "break"
            value = key_map.get(event.keysym) or key_map.get(event.char or "")
            if value:
                pick(value)
                return "break"
            return "break"

        win.bind("<Key>", on_key)
        win.protocol("WM_DELETE_WINDOW", cancel)
        win.after(40, win.focus_force)
        self.wait_window(win)
        self._modal_open = False
        return chosen["value"]

    def _prompt_qty(self, item: Item, *, direction: str) -> int | None:
        self._modal_open = True
        result: dict[str, int | None] = {"value": None}
        win = tk.Toplevel(self)
        win.title("Quantity — Receiving" if direction == "IN" else "Quantity — Out")
        win.configure(bg=C["surface"])
        win.transient(self)
        win.grab_set()
        win.resizable(False, False)
        self.update_idletasks()
        w, h = 440, 340
        x = self.winfo_rootx() + (self.winfo_width() - w) // 2
        y = self.winfo_rooty() + (self.winfo_height() - h) // 2
        win.geometry(f"{w}x{h}+{max(0, x)}+{max(0, y)}")
        self._fade_modal(win, w=w, h=h, x=x, y=y)

        pad = tk.Frame(win, bg=C["surface"], padx=24, pady=20)
        pad.pack(fill=tk.BOTH, expand=True)
        action = "receive" if direction == "IN" else "remove"
        tk.Label(pad, text=f"How many to {action}?", font=(self.font_ui, 16, "bold"), fg=C["ink"], bg=C["surface"]).pack(anchor="w")
        tk.Label(
            pad, text=f"Sys {item.sys_sku}  ·  {item.sku}  ·  {item.description}", font=(self.font_ui, 11),
            fg=C["muted"], bg=C["surface"], wraplength=360, justify="left", anchor="w",
        ).pack(anchor="w", pady=(6, 0))
        tk.Label(
            pad, text=f"On hand: {item.qty_on_hand}  ·  {item.location or 'no location'}",
            font=(self.font_ui, 10), fg=C["ink"], bg=C["surface"],
        ).pack(anchor="w", pady=(4, 14))

        qty_var = tk.StringVar(value=self.qty_var.get().strip() or "1")
        entry = tk.Entry(
            pad, textvariable=qty_var, font=(self.font_mono, 22), bg=C["surface"], fg=C["ink"],
            relief="flat", highlightthickness=2, highlightbackground=C["blue"], highlightcolor=C["blue"],
            insertbackground=C["blue"], justify="center",
        )
        entry.pack(fill=tk.X, ipady=10)
        err_var = tk.StringVar(value="")
        tk.Label(pad, textvariable=err_var, font=(self.font_ui, 9), fg=C["err"], bg=C["surface"]).pack(anchor="w", pady=(6, 0))

        def confirm(_event=None) -> None:
            raw = qty_var.get().strip()
            try:
                qty = int(raw)
            except ValueError:
                err_var.set("Enter a whole number.")
                play_error_sound(self)
                return
            if qty <= 0:
                err_var.set("Quantity must be at least 1.")
                play_error_sound(self)
                return
            if direction == "OUT" and qty > item.qty_on_hand:
                err_var.set(f"Not enough stock (on hand {item.qty_on_hand}).")
                play_error_sound(self)
                return
            result["value"] = qty
            win.destroy()

        def cancel(_event=None) -> None:
            result["value"] = None
            win.destroy()

        btns = tk.Frame(pad, bg=C["surface"])
        btns.pack(fill=tk.X, pady=(14, 0))
        self._primary_btn(btns, "Confirm", confirm).pack(side=tk.LEFT)
        self._secondary_btn(btns, "Cancel", cancel).pack(side=tk.LEFT, padx=(10, 0))
        tk.Label(
            pad,
            text="Enter confirms  ·  Esc cancels",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(anchor="w", pady=(10, 0))
        entry.bind("<Return>", confirm)
        entry.bind("<KP_Enter>", confirm)
        win.bind("<Escape>", cancel)
        win.protocol("WM_DELETE_WINDOW", cancel)
        win.after(30, lambda: (entry.focus_force(), entry.selection_range(0, tk.END)))
        self.wait_window(win)
        self._modal_open = False
        return result["value"]

    def _prompt_invoice(self, item: Item, qty: int) -> str | None:
        self._modal_open = True
        result: dict[str, str | None] = {"value": None}
        win = tk.Toplevel(self)
        win.title("Invoice number")
        win.configure(bg=C["surface"])
        win.transient(self)
        win.grab_set()
        win.resizable(False, False)
        self.update_idletasks()
        w, h = 440, 320
        x = self.winfo_rootx() + (self.winfo_width() - w) // 2
        y = self.winfo_rooty() + (self.winfo_height() - h) // 2
        win.geometry(f"{w}x{h}+{max(0, x)}+{max(0, y)}")
        self._fade_modal(win, w=w, h=h, x=x, y=y)

        pad = tk.Frame(win, bg=C["surface"], padx=24, pady=20)
        pad.pack(fill=tk.BOTH, expand=True)
        tk.Label(pad, text="Invoice number", font=(self.font_ui, 16, "bold"), fg=C["ink"], bg=C["surface"]).pack(anchor="w")
        tk.Label(
            pad, text=f"Receiving ×{qty}  ·  Sys {item.sys_sku}", font=(self.font_ui, 11),
            fg=C["muted"], bg=C["surface"],
        ).pack(anchor="w", pady=(6, 14))
        inv_var = tk.StringVar(value="")
        entry = tk.Entry(
            pad, textvariable=inv_var, font=(self.font_mono, 16), bg=C["surface"], fg=C["ink"],
            relief="flat", highlightthickness=2, highlightbackground=C["blue"], highlightcolor=C["blue"],
            insertbackground=C["blue"],
        )
        entry.pack(fill=tk.X, ipady=8)
        err_var = tk.StringVar(value="")
        tk.Label(pad, textvariable=err_var, font=(self.font_ui, 9), fg=C["err"], bg=C["surface"]).pack(anchor="w", pady=(6, 0))

        def confirm(_event=None) -> None:
            inv = inv_var.get().strip()
            if not inv:
                err_var.set("Invoice number is required.")
                play_error_sound(self)
                return
            result["value"] = inv
            win.destroy()

        def cancel(_event=None) -> None:
            result["value"] = None
            win.destroy()

        btns = tk.Frame(pad, bg=C["surface"])
        btns.pack(fill=tk.X, pady=(14, 0))
        self._primary_btn(btns, "Confirm", confirm).pack(side=tk.LEFT)
        self._secondary_btn(btns, "Cancel", cancel).pack(side=tk.LEFT, padx=(10, 0))
        tk.Label(
            pad,
            text="Enter confirms  ·  Esc cancels",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(anchor="w", pady=(10, 0))
        entry.bind("<Return>", confirm)
        entry.bind("<KP_Enter>", confirm)
        win.bind("<Escape>", cancel)
        win.protocol("WM_DELETE_WINDOW", cancel)
        win.after(30, lambda: entry.focus_force())
        self.wait_window(win)
        self._modal_open = False
        return result["value"]

    def _prompt_out_reason(self, item: Item, qty: int) -> str | None:
        self._modal_open = True
        chosen: dict[str, str | None] = {"value": None}
        win = tk.Toplevel(self)
        win.title("Choose Out reason")
        win.configure(bg=C["surface"])
        win.transient(self)
        win.grab_set()
        win.resizable(False, False)
        self.update_idletasks()
        w, h = 400, 360
        x = self.winfo_rootx() + (self.winfo_width() - w) // 2
        y = self.winfo_rooty() + (self.winfo_height() - h) // 2
        win.geometry(f"{w}x{h}+{max(0, x)}+{max(0, y)}")
        self._fade_modal(win, w=w, h=h, x=x, y=y)

        pad = tk.Frame(win, bg=C["surface"], padx=24, pady=20)
        pad.pack(fill=tk.BOTH, expand=True)
        tk.Label(pad, text="Why is stock leaving?", font=(self.font_ui, 16, "bold"), fg=C["ink"], bg=C["surface"]).pack(anchor="w")
        tk.Label(
            pad, text=f"Sys {item.sys_sku}  ·  remove ×{qty}", font=(self.font_ui, 11),
            fg=C["muted"], bg=C["surface"],
        ).pack(anchor="w", pady=(6, 16))

        def pick(reason: str) -> None:
            chosen["value"] = reason
            win.destroy()

        def cancel(_event=None) -> None:
            chosen["value"] = None
            win.destroy()

        buttons = tk.Frame(pad, bg=C["surface"])
        buttons.pack(fill=tk.X)
        for idx, reason in enumerate(("Selling", "Workshop", "Garage"), start=1):
            fg = REASON_COLORS[reason]
            btn = tk.Label(
                buttons, text=f"{idx}    {reason}", font=(self.font_ui, 16, "bold"),
                bg=C["surface"], fg=fg, padx=8, pady=14, cursor="hand2",
                highlightthickness=1, highlightbackground=C["line"], anchor="w",
            )
            btn.pack(fill=tk.X, pady=(0, 10))
            btn.bind("<Button-1>", lambda _e, r=reason: pick(r))
            btn.bind("<Enter>", lambda _e, b=btn, c=fg: b.configure(highlightbackground=c))
            btn.bind("<Leave>", lambda _e, b=btn: b.configure(highlightbackground=C["line"]))

        key_map = {
            "1": "Selling", "2": "Workshop", "3": "Garage",
            "KP_1": "Selling", "KP_2": "Workshop", "KP_3": "Garage",
        }

        def on_key(event) -> str | None:
            if event.keysym in ("Escape", "0", "KP_0"):
                cancel()
                return "break"
            reason = key_map.get(event.keysym) or key_map.get(event.char or "")
            if reason:
                pick(reason)
                return "break"
            return "break"

        win.bind("<Key>", on_key)
        win.protocol("WM_DELETE_WINDOW", cancel)
        win.focus_force()
        self.wait_window(win)
        self._modal_open = False
        return chosen["value"]


def main() -> int:
    app = CthuluApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
