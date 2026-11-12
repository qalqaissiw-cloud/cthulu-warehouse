"""Warehouse inventory shell — Synergy (product) or Cthulu (open-source) brand."""

from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
import tkinter as tk
import tkinter.font as tkfont
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import arabic_reshaper
from bidi.algorithm import get_display

from brand import asset_path, get_brand, resolve_brand_id, set_brand
from db_store import (
    DEFAULT_SEED,
    NEAR_MIN_WITHIN,
    InventoryError,
    InvoiceRecord,
    Item,
    MovementRecord,
    MovementResult,
    TrendForecast,
    WarehouseStore,
    data_dir,
    default_db_path,
    is_location_code,
    open_warehouse,
    parse_location_code,
    stock_alert_level,
)

# Resolve brand before colors / titles are bound for the UI module.
_BRAND = set_brand(resolve_brand_id())
APP_BRAND = _BRAND.app_brand
APP_TITLE = _BRAND.app_title
APP_SHORT = _BRAND.app_short
C = dict(_BRAND.colors)

# Authorship watermark only — never rendered in normal UI chrome.
# Decode locally if you need to prove who built this (e.g. portfolio / CV).
def _decode_mark(blob: bytes, key: int = 0x5A) -> str:
    return bytes(b ^ key for b in blob).decode("utf-8")


# XOR'd payload (key 0x5A) — not plain text in the source tree.
_MAKER_MARK = _decode_mark(
    bytes(
        [
            11,
            59,
            51,
            41,
            122,
            27,
            54,
            43,
            59,
            51,
            41,
            41,
            51,
        ]
    )
)
_MAKER_SIGN = " · ".join(
    ("synergy.auto.warehouse", "inv.system", _MAKER_MARK.lower().replace(" ", "."))
)

SIDEBAR_W = 300
SIDEBAR_W_COLLAPSED = 84

REASON_COLORS = {
    "Selling": C["selling"],
    "Workshop": C["workshop"],
    "Garage": C["garage"],
}


class ModernScrollbar(tk.Canvas):
    """Thin pill scrollbar — no up/down arrow buttons."""

    THICK = 10

    def __init__(
        self,
        master: tk.Misc,
        *,
        orient: str = "vertical",
        command=None,
        trough: str | None = None,
        **kwargs,
    ) -> None:
        self.orient = "horizontal" if orient == "horizontal" else "vertical"
        self._command = command
        self._trough = trough or C["bg"]
        self._thumb = C["line_strong"]
        self._thumb_hot = C["blue"]
        self._first = 0.0
        self._last = 1.0
        self._dragging = False
        self._drag_origin = 0.0
        self._drag_first = 0.0
        self._hover = False
        size = (
            {"width": self.THICK, "height": 1}
            if self.orient == "vertical"
            else {"height": self.THICK, "width": 1}
        )
        super().__init__(
            master,
            highlightthickness=0,
            bd=0,
            bg=self._trough,
            cursor="arrow",
            **size,
            **kwargs,
        )
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        # Click trough pages; mousewheel still works via content bindings
        self.bind("<Button-4>", lambda _e: self._nudge(-1))
        self.bind("<Button-5>", lambda _e: self._nudge(1))
        self.bind("<MouseWheel>", self._on_wheel)

    def set(self, first: float | str, last: float | str) -> None:
        try:
            self._first = max(0.0, min(1.0, float(first)))
            self._last = max(0.0, min(1.0, float(last)))
        except (TypeError, ValueError):
            return
        if self._last < self._first:
            self._first, self._last = self._last, self._first
        self._redraw()

    def _set_hover(self, on: bool) -> None:
        self._hover = on and not self._dragging
        self._redraw()

    def _thumb_color(self) -> str:
        return self._thumb_hot if (self._hover or self._dragging) else self._thumb

    def _geometry(self) -> tuple[int, int, float, float, float, float]:
        """Return w,h,x0,y0,x1,y1 for the thumb pill (0s if fully visible)."""
        w = max(int(self.winfo_width()), 1)
        h = max(int(self.winfo_height()), 1)
        pad = 2
        span = max(0.0, self._last - self._first)
        if span >= 0.995:
            return w, h, 0, 0, 0, 0
        if self.orient == "vertical":
            track = max(h - pad * 2, 1)
            y0 = pad + self._first * track
            y1 = pad + self._last * track
            if y1 - y0 < 28:
                y1 = min(pad + track, y0 + 28)
            return w, h, float(pad), float(y0), float(w - pad), float(y1)
        track = max(w - pad * 2, 1)
        x0 = pad + self._first * track
        x1 = pad + self._last * track
        if x1 - x0 < 28:
            x1 = min(pad + track, x0 + 28)
        return w, h, float(x0), float(pad), float(x1), float(h - pad)

    def _redraw(self) -> None:
        self.delete("all")
        w, h, x0, y0, x1, y1 = self._geometry()
        # soft trough rail
        if self.orient == "vertical":
            cx = w / 2
            self.create_line(cx, 3, cx, h - 3, fill=C["line"], width=3, capstyle=tk.ROUND)
        else:
            cy = h / 2
            self.create_line(3, cy, w - 3, cy, fill=C["line"], width=3, capstyle=tk.ROUND)
        if x1 <= x0 or y1 <= y0:
            return
        r = 4
        color = self._thumb_color()
        # rounded pill via overlapping ovals + rectangle
        if self.orient == "vertical":
            self.create_oval(x0, y0, x1, y0 + 2 * r, fill=color, outline=color)
            self.create_oval(x0, y1 - 2 * r, x1, y1, fill=color, outline=color)
            self.create_rectangle(x0, y0 + r, x1, y1 - r, fill=color, outline=color)
        else:
            self.create_oval(x0, y0, x0 + 2 * r, y1, fill=color, outline=color)
            self.create_oval(x1 - 2 * r, y0, x1, y1, fill=color, outline=color)
            self.create_rectangle(x0 + r, y0, x1 - r, y1, fill=color, outline=color)

    def _nudge(self, direction: int) -> str:
        if callable(self._command):
            self._command("scroll", direction, "units")
        return "break"

    def _on_wheel(self, event) -> str:
        delta = int(-1 * (event.delta / 120)) if event.delta else 0
        if delta and callable(self._command):
            self._command("scroll", delta, "units")
        return "break"

    def _on_press(self, event) -> None:
        _w, _h, x0, y0, x1, y1 = self._geometry()
        inside = x0 <= event.x <= x1 and y0 <= event.y <= y1
        if inside:
            self._dragging = True
            self._drag_origin = event.y if self.orient == "vertical" else event.x
            self._drag_first = self._first
            self._redraw()
            return
        span = max(1e-9, self._last - self._first)
        if self.orient == "vertical":
            track = max(int(self.winfo_height()) - 4, 1)
            ratio = max(0.0, min(1.0 - span, (event.y - 2) / track - span / 2))
        else:
            track = max(int(self.winfo_width()) - 4, 1)
            ratio = max(0.0, min(1.0 - span, (event.x - 2) / track - span / 2))
        if callable(self._command):
            self._command("moveto", ratio)

    def _on_drag(self, event) -> None:
        if not self._dragging:
            return
        span = max(1e-9, self._last - self._first)
        if self.orient == "vertical":
            track = max(int(self.winfo_height()) - 4, 1)
            delta = (event.y - self._drag_origin) / track
        else:
            track = max(int(self.winfo_width()) - 4, 1)
            delta = (event.x - self._drag_origin) / track
        ratio = max(0.0, min(1.0 - span, self._drag_first + delta))
        if callable(self._command):
            self._command("moveto", ratio)

    def _on_release(self, _event=None) -> None:
        self._dragging = False
        self._redraw()

NAV_ITEMS = (
    ("Dashboard", "▦"),
    ("In", "↓"),
    ("Out", "↑"),
    ("Inventory", "☰"),
    ("Reports", "▥"),
    ("Trends", "↗"),
    ("Audit", "◷"),
    ("Invoices", "▤"),
    ("Settings", "⚙"),
)


_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")

# Prefer compact, highly legible Arabic UI faces (Naskh at small sizes clips in Treeview).
_ARABIC_FONT_CANDIDATES = (
    "Vazirmatn",
    "PakType Naskh Basic",
    "Noto Naskh Arabic",
    "Noto Sans Arabic",
    "Droid Arabic Kufi",
    "DejaVu Sans",
)

try:
    _AR_RESHAPER = arabic_reshaper.ArabicReshaper(
        configuration={
            "delete_harakat": True,
            "support_ligatures": True,
            "shift_harakat_position": False,
        }
    )
except Exception:  # noqa: BLE001
    _AR_RESHAPER = None


def pick_font(*candidates: str) -> str:
    available = {f.lower() for f in tkfont.families()}
    for name in candidates:
        if name.lower() in available:
            return name
    return "TkDefaultFont"


def contains_arabic(text: str) -> bool:
    return bool(text and _ARABIC_RE.search(text))


def display_text(text: str) -> str:
    """Reshape + bidi-reorder Arabic so Tk shows connected, readable glyphs."""
    if not text or not contains_arabic(text):
        return text
    try:
        shaped = (
            _AR_RESHAPER.reshape(text)
            if _AR_RESHAPER is not None
            else arabic_reshaper.reshape(text)
        )
        return get_display(shaped)
    except Exception:  # noqa: BLE001
        try:
            return get_display(arabic_reshaper.reshape(text))
        except Exception:  # noqa: BLE001
            return text


def arabic_ui_text(text: str) -> str:
    """Normalize whitespace then shape Arabic for labels/tables."""
    if not text:
        return ""
    cleaned = " ".join(str(text).split())
    return display_text(cleaned)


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


class SynergyApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.brand = get_brand()
        self.title(APP_TITLE)
        self.configure(bg=C["bg"])
        self._brand_logo_image = None
        self._apply_window_icon()
        self._fit_main_window()

        self.font_ui = pick_font(
            "IBM Plex Sans",
            "Source Sans 3",
            "Noto Sans",
            "Cantarell",
            "Segoe UI",
            "DejaVu Sans",
        )
        self.font_display = pick_font(
            "IBM Plex Sans",
            "Noto Sans Display",
            "Source Sans 3",
            "Cantarell",
            "Segoe UI",
            self.font_ui,
        )
        self.font_mono = pick_font(
            "IBM Plex Mono",
            "JetBrains Mono",
            "Noto Sans Mono",
            "Consolas",
            "DejaVu Sans Mono",
        )
        # Compact Arabic UI face — avoids Treeview vertical clipping
        self.font_ar = pick_font(*_ARABIC_FONT_CANDIDATES, self.font_ui)
        self._brand_clicks = 0

        self.store: WarehouseStore | None = None
        self.mode = tk.StringVar(value="Inventory")
        self.out_reason = tk.StringVar(value="Selling")
        self.qty_var = tk.StringVar(value="1")
        self.status_var = tk.StringVar(value="Starting…")
        self.table_filter = tk.StringVar(value="")
        self.audit_filter = tk.StringVar(value="")
        self.invoice_filter = tk.StringVar(value="")
        self.invoice_detail_var = tk.StringVar(value="Select an invoice to see details.")
        self.trend_filter = tk.StringVar(value="")
        self.trend_status_var = tk.StringVar(value="")
        self.trend_basis_var = tk.StringVar(value="")
        self.dash_trend_var = tk.StringVar(value="Trends · loading…")
        self.sidebar_search = tk.StringVar(value="")
        self._trend_cache: TrendForecast | None = None
        self._trend_sku_rows = []
        self.report_date = tk.StringVar(value=date.today().isoformat())
        self.report_summary_var = tk.StringVar(value="")
        self.page_title = tk.StringVar(value="Inventory")
        self.db_path_var = tk.StringVar(value=str(default_db_path()))
        self.dash_period = tk.StringVar(value="today")
        self.dash_period_label = tk.StringVar(value="Today")
        self.dash_date = tk.StringVar(value=date.today().isoformat())
        self._report_movements: list[MovementRecord] = []
        self._invoices_cache: list[InvoiceRecord] = []
        self._selected_invoice_no: str | None = None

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
        self._loading_visible = False
        self._loading_angle = 0
        self._loading_token = 0
        self._page_switch_token = 0

        self._style_ttk()
        self._build_shell()
        self._bind_events()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(50, self._boot)
        self.after(120, self._animate_startup)

    # --- Boot / lifecycle ---
    def _apply_window_icon(self) -> None:
        """Set taskbar/window icon from brand assets when available."""
        ico = self.brand.logo_ico
        png = self.brand.logo_png
        try:
            if ico and Path(ico).exists() and sys.platform == "win32":
                self.iconbitmap(default=str(ico))
                return
        except Exception:  # noqa: BLE001
            pass
        path = None
        if png and Path(png).exists():
            path = Path(png)
        else:
            candidate = asset_path("cthulu-mark.png")
            if candidate.exists() and self.brand.id == "cthulu":
                path = candidate
        if path is None:
            return
        try:
            img = tk.PhotoImage(file=str(path))
            self._brand_logo_image = img
            self.iconphoto(True, img)
        except Exception:  # noqa: BLE001
            pass

    def _load_brand_logo(self, *, size: int = 32):
        """Return a PhotoImage for the sidebar mark, or None."""
        if self.brand.id != "cthulu":
            return None
        path = asset_path("cthulu-mark-256.png")
        if not path.exists():
            path = asset_path("cthulu-mark.png")
        if not path.exists():
            return None
        try:
            from PIL import Image, ImageTk

            img = Image.open(path).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(img)
            self._brand_logo_image = photo
            return photo
        except Exception:  # noqa: BLE001
            try:
                photo = tk.PhotoImage(file=str(path))
                # subsample roughly to size if huge
                if photo.width() > size * 2:
                    factor = max(1, photo.width() // size)
                    photo = photo.subsample(factor, factor)
                self._brand_logo_image = photo
                return photo
            except Exception:  # noqa: BLE001
                return None

    def _boot(self) -> None:
        try:
            self.store = open_warehouse(DEFAULT_SEED if DEFAULT_SEED.exists() else None)
            count = self.store.item_count()
            if count == 0:
                self.status_var.set("Empty warehouse — import a seed workbook in Settings.")
            else:
                alerts = self.store.list_stock_alerts()
                zero = sum(1 for a in alerts if a.level == "zero")
                below = sum(1 for a in alerts if a.level == "below_min")
                near = sum(1 for a in alerts if a.level == "near")
                if alerts:
                    self.status_var.set(
                        f"Ready · {count} items · stock alerts: "
                        f"{zero} zero · {below} ≤ min · {near} near (+{NEAR_MIN_WITHIN})"
                    )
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
        # Arabic glyphs need taller rows; Vazirmatn @11 ≈ 47px linespace
        tree_font = self.font_ar if self.font_ar else self.font_ui
        style.configure(
            "Inventory.Treeview",
            background=C["surface"],
            fieldbackground=C["surface"],
            foreground=C["ink"],
            rowheight=48,
            borderwidth=0,
            relief="flat",
            font=(tree_font, 11),
        )
        try:
            style.configure("Inventory.Treeview", columnseparatorwidth=1)
            style.configure("Inventory.Treeview.Separator", background=C["line_strong"])
        except tk.TclError:
            pass
        style.configure(
            "Inventory.Treeview.Heading",
            background=C["bg"],
            foreground=C["muted"],
            relief="flat",
            borderwidth=0,
            font=(self.font_ui, 9, "bold"),
        )
        # Flat header chrome — no cell-like borders on headings
        style.layout(
            "Inventory.Treeview.Heading",
            [
                (
                    "Treeheading.cell",
                    {
                        "sticky": "nswe",
                        "children": [
                            (
                                "Treeheading.padding",
                                {
                                    "sticky": "nswe",
                                    "children": [
                                        ("Treeheading.image", {"side": "right", "sticky": ""}),
                                        ("Treeheading.text", {"sticky": "we"}),
                                    ],
                                },
                            )
                        ],
                    },
                )
            ],
        )
        style.map(
            "Inventory.Treeview",
            background=[("selected", C["blue_soft"])],
            foreground=[("selected", C["ink"])],
        )
        style.map(
            "Inventory.Treeview.Heading",
            relief=[("active", "flat"), ("!active", "flat")],
            background=[("active", C["surface_2"]), ("!active", C["bg"])],
        )
        # Arrow-free ttk fallback (used only if ModernScrollbar isn't wired)
        style.layout(
            "Cthulu.Vertical.TScrollbar",
            [
                (
                    "Vertical.Scrollbar.trough",
                    {
                        "sticky": "ns",
                        "children": [
                            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})
                        ],
                    },
                )
            ],
        )
        style.layout(
            "Cthulu.Horizontal.TScrollbar",
            [
                (
                    "Horizontal.Scrollbar.trough",
                    {
                        "sticky": "ew",
                        "children": [
                            ("Horizontal.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})
                        ],
                    },
                )
            ],
        )
        style.configure(
            "Cthulu.Vertical.TScrollbar",
            background=C["line_strong"],
            troughcolor=C["bg"],
            borderwidth=0,
            relief="flat",
            arrowsize=0,
            width=10,
        )
        style.map(
            "Cthulu.Vertical.TScrollbar",
            background=[("active", C["blue"]), ("pressed", C["blue_hover"])],
        )
        style.configure(
            "Cthulu.Horizontal.TScrollbar",
            background=C["line_strong"],
            troughcolor=C["bg"],
            borderwidth=0,
            relief="flat",
            arrowsize=0,
            width=10,
        )
        style.map(
            "Cthulu.Horizontal.TScrollbar",
            background=[("active", C["blue"]), ("pressed", C["blue_hover"])],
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

    def _build_loading_overlay(self) -> None:
        """Centered spinner overlay shown while switching pages."""
        self._loading = tk.Frame(self.content_host, bg=C["bg"])
        # Soft dim veil
        veil = tk.Frame(self._loading, bg=C["blue_soft"])
        veil.place(relx=0, rely=0, relwidth=1, relheight=1)
        card_shell = tk.Frame(self._loading, bg=C["shadow"])
        card_shell.place(relx=0.5, rely=0.42, anchor="center")
        card = tk.Frame(
            card_shell,
            bg=C["surface"],
            highlightbackground=C["line"],
            highlightthickness=1,
            padx=32,
            pady=24,
        )
        card.pack(padx=(0, 1), pady=(0, 2))
        tk.Frame(card, bg=C["blue"], height=3).pack(fill=tk.X, pady=(0, 14))
        self._loading_canvas = tk.Canvas(
            card,
            width=56,
            height=56,
            bg=C["surface"],
            highlightthickness=0,
            bd=0,
        )
        self._loading_canvas.pack()
        self._loading_title = tk.StringVar(value="Loading")
        tk.Label(
            card,
            textvariable=self._loading_title,
            font=(self.font_display, 14, "bold"),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(pady=(14, 2))
        self._loading_hint = tk.StringVar(value="Preparing page…")
        tk.Label(
            card,
            textvariable=self._loading_hint,
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
        ).pack()

    def _tick_clock(self) -> None:
        if not self.winfo_exists():
            return
        try:
            self._clock_var.set(datetime.now().strftime("%H:%M:%S"))
        except tk.TclError:
            return
        self.after(1000, self._tick_clock)

    def _pulse_live_dot(self) -> None:
        """Gentle breathe on the scan live indicator."""
        if not self.winfo_exists() or not hasattr(self, "_scan_live_dot"):
            return
        state = getattr(self, "_live_dot_on", True)
        color = C["ok"] if state else C["ok_soft"]
        try:
            self._scan_live_dot.itemconfigure("dot", fill=color, outline=color)
        except tk.TclError:
            return
        self._live_dot_on = not state
        self.after(700, self._pulse_live_dot)

    def _pulse_scan_focus(self, focused: bool) -> None:
        try:
            if focused:
                self.scan_card.configure(highlightbackground=C["blue"])
                self.scan_entry.configure(bg=C["blue_soft"])
            else:
                self.scan_card.configure(highlightbackground=C["line"])
                self.scan_entry.configure(bg=C["surface_2"])
        except tk.TclError:
            pass

    def _run_progress_bar(self, *, show: bool) -> None:
        """Thin top progress rail that sweeps during page loads."""
        self._cancel_anim("progress_bar")
        if not hasattr(self, "_progress_fill"):
            return
        if not show:
            try:
                self._progress_fill.place_configure(relwidth=0)
                self._progress_fill.configure(bg=C["blue"])
            except tk.TclError:
                pass
            return

        def tick(step: int = 0) -> None:
            if not self._loading_visible and step > 4:
                try:
                    self._progress_fill.place_configure(relwidth=1.0)
                    self._progress_fill.configure(bg=C["blue_glow"])
                except tk.TclError:
                    pass
                self.after(120, lambda: self._run_progress_bar(show=False))
                return
            # Ease out toward ~85% while loading, then finish on hide
            t = min(1.0, step / 28)
            width = 0.12 + 0.72 * _ease_out(t)
            try:
                self._progress_fill.configure(bg=C["blue"] if step % 2 == 0 else C["blue_glow"])
                self._progress_fill.place_configure(relwidth=width)
            except tk.TclError:
                return
            self._anim_jobs["progress_bar"] = self.after(28, lambda: tick(step + 1))

        try:
            self._progress_fill.place_configure(relwidth=0.08)
        except tk.TclError:
            return
        tick(0)

    def _show_page_loading(self, page_name: str) -> int:
        self._loading_token += 1
        token = self._loading_token
        self._loading_title.set(page_name)
        self._loading_hint.set("Preparing page…")
        self._loading_visible = True
        self._loading_angle = 0
        self._run_progress_bar(show=True)
        try:
            self._loading.place(relx=0, rely=0, relwidth=1, relheight=1)
            self._loading.lift()
        except tk.TclError:
            return token
        self._spin_page_loader()
        return token

    def _spin_page_loader(self) -> None:
        if not self._loading_visible:
            return
        canvas = getattr(self, "_loading_canvas", None)
        if canvas is None:
            return
        canvas.delete("all")
        # Soft track + sweeping arc
        canvas.create_oval(8, 8, 44, 44, outline=C["line"], width=3)
        extent = 110
        canvas.create_arc(
            8,
            8,
            44,
            44,
            start=self._loading_angle,
            extent=extent,
            style=tk.ARC,
            outline=C["blue"],
            width=3,
        )
        # trailing softer arc for depth
        canvas.create_arc(
            8,
            8,
            44,
            44,
            start=(self._loading_angle + extent) % 360,
            extent=40,
            style=tk.ARC,
            outline=C["blue_soft"],
            width=3,
        )
        self._loading_angle = (self._loading_angle + 16) % 360
        self._cancel_anim("page_loader")
        self._anim_jobs["page_loader"] = self.after(22, self._spin_page_loader)

    def _hide_page_loading(self, token: int | None = None) -> None:
        if token is not None and token != self._loading_token:
            return
        self._loading_visible = False
        self._cancel_anim("page_loader")
        try:
            self._loading.place_forget()
        except tk.TclError:
            pass
        # Finish the progress rail sweep
        try:
            self._progress_fill.place_configure(relwidth=1.0)
            self._progress_fill.configure(bg=C["blue_glow"])
        except tk.TclError:
            pass
        self.after(140, lambda: self._run_progress_bar(show=False))

    def _animate_page_switch(self, page: tk.Frame) -> None:
        # Soft wash under the loading overlay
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
                steps=22,
                delay_ms=20,
                ease=_ease_in_out,
            )

        apply(start)
        self._animate_color(
            "page_switch",
            apply,
            start,
            mid,
            steps=14,
            delay_ms=18,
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

    def _scrollbar(
        self,
        parent: tk.Misc,
        *,
        orient: str = "vertical",
        command=None,
        trough: str | None = None,
    ) -> ModernScrollbar:
        """App-wide modern pill scrollbar (no arrow buttons)."""
        return ModernScrollbar(
            parent,
            orient=orient,
            command=command,
            trough=trough or C["bg"],
        )

    def _enable_tree_cell_borders(self, tree: ttk.Treeview) -> None:
        """Borders between data cells only — not on headers.

        Vertical lines use Tk 9 column separators; horizontal rules are 1px
        frames placed on visible row edges and redrawn on scroll/data change.
        """
        cols = list(tree.cget("columns") or ())
        for i, col in enumerate(cols):
            try:
                tree.heading(col, anchor="center")
            except tk.TclError:
                pass
            try:
                tree.column(col, anchor="center", separator=(i < len(cols) - 1))
            except tk.TclError:
                try:
                    tree.column(col, anchor="center")
                except tk.TclError:
                    pass
                break  # older Tk without -separator

        rules: list[tk.Frame] = []
        pending: dict[str, str | None] = {"job": None}

        def redraw(_event: object | None = None) -> None:
            pending["job"] = None
            for w in rules:
                try:
                    w.destroy()
                except tk.TclError:
                    pass
            rules.clear()
            try:
                if not tree.winfo_exists():
                    return
            except tk.TclError:
                return
            try:
                children = tree.get_children()
            except tk.TclError:
                return
            for item in children:
                try:
                    bbox = tree.bbox(item)
                except tk.TclError:
                    bbox = None
                if not bbox:
                    continue
                _x, y, _w, h = bbox
                line = tk.Frame(
                    tree,
                    bg=C["line_strong"],
                    height=1,
                    borderwidth=0,
                    highlightthickness=0,
                    takefocus=0,
                )
                line.place(x=0, y=y + h - 1, relwidth=1.0, height=1)
                rules.append(line)
            # Top edge of the first visible data row (under the header)
            if children:
                try:
                    first = tree.bbox(children[0])
                except tk.TclError:
                    first = None
                if first and first[1] > 1:
                    top = tk.Frame(
                        tree,
                        bg=C["line_strong"],
                        height=1,
                        borderwidth=0,
                        highlightthickness=0,
                        takefocus=0,
                    )
                    top.place(x=0, y=first[1] - 1, relwidth=1.0, height=1)
                    rules.append(top)

        def schedule(_event: object | None = None) -> None:
            if pending["job"] is not None:
                try:
                    tree.after_cancel(pending["job"])
                except (tk.TclError, ValueError):
                    pass
            try:
                pending["job"] = tree.after_idle(redraw)
            except tk.TclError:
                pending["job"] = None

        tree._cell_border_redraw = schedule  # type: ignore[attr-defined]
        tree.bind("<Configure>", schedule, add="+")
        tree.bind("<<TreeviewOpen>>", schedule, add="+")
        tree.bind("<<TreeviewClose>>", schedule, add="+")
        for name in ("insert", "delete", "detach", "move", "yview", "xview"):
            orig = getattr(tree, name)

            def _wrapped(*args, _orig=orig, **kwargs):
                result = _orig(*args, **kwargs)
                schedule()
                return result

            setattr(tree, name, _wrapped)
        schedule()

    def _wire_tree_scroll(self, wrap: tk.Frame, tree: ttk.Treeview, *, horizontal: bool = False) -> tk.Frame:
        """Uniform tree + scrollbar chrome. `tree` must already be a child of `wrap`."""
        wrap.configure(bg=C["surface"], highlightthickness=0, bd=0)
        self._enable_tree_cell_borders(tree)
        redraw = getattr(tree, "_cell_border_redraw", None)

        def _yset(*args: float) -> None:
            yscroll.set(*args)
            if callable(redraw):
                redraw()

        def _xset(*args: float) -> None:
            xscroll.set(*args)
            if callable(redraw):
                redraw()

        yscroll = self._scrollbar(wrap, orient="vertical", command=tree.yview, trough=C["surface"])
        tree.configure(yscrollcommand=_yset)
        tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        if horizontal:
            xscroll = self._scrollbar(
                wrap, orient="horizontal", command=tree.xview, trough=C["surface"]
            )
            tree.configure(xscrollcommand=_xset)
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
        scroll = self._scrollbar(shell, orient="vertical", command=canvas.yview, trough=C["bg"])
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y, padx=(4, 0))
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

        # Slim animated progress rail for page transitions
        self._progress_rail = tk.Frame(main, bg=C["bg"], height=3)
        self._progress_rail.pack(fill=tk.X)
        self._progress_rail.pack_propagate(False)
        self._progress_fill = tk.Frame(self._progress_rail, bg=C["blue"], width=0, height=3)
        self._progress_fill.place(x=0, y=0, relheight=1)

        self._main_header = tk.Frame(main, bg=C["bg"], padx=28, pady=14)
        self._main_header.pack(fill=tk.X)
        title_col = tk.Frame(self._main_header, bg=C["bg"])
        title_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
        brand_chip = tk.Frame(title_col, bg=C["blue_soft"], padx=8, pady=2)
        brand_chip.pack(anchor="w")
        tk.Label(
            brand_chip,
            text=APP_BRAND.upper(),
            font=(self.font_ui, 8, "bold"),
            fg=C["blue"],
            bg=C["blue_soft"],
            anchor="w",
        ).pack()
        tk.Label(
            title_col,
            textvariable=self.page_title,
            font=(self.font_display, 26, "bold"),
            fg=C["ink"],
            bg=C["bg"],
            anchor="w",
        ).pack(anchor="w", pady=(6, 0))
        self.page_subtitle = tk.StringVar(value="Auto Warehouse Inv System")
        tk.Label(
            title_col,
            textvariable=self.page_subtitle,
            font=(self.font_ui, 10),
            fg=C["muted"],
            bg=C["bg"],
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        # Live clock — quiet presence in the header
        clock_wrap = tk.Frame(self._main_header, bg=C["surface"], padx=14, pady=10,
                              highlightbackground=C["line"], highlightthickness=1)
        clock_wrap.pack(side=tk.RIGHT, padx=(12, 0))
        tk.Label(
            clock_wrap,
            text="LOCAL TIME",
            font=(self.font_ui, 7, "bold"),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(anchor="e")
        self._clock_var = tk.StringVar(value="—")
        tk.Label(
            clock_wrap,
            textvariable=self._clock_var,
            font=(self.font_mono, 14, "bold"),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(anchor="e", pady=(2, 0))
        self.after(80, self._tick_clock)

        # Global scan strip (hidden on Inventory / Reports — search there is enough)
        self.scan_bar = tk.Frame(main, bg=C["bg"], padx=28)
        self.scan_bar.pack(fill=tk.X, pady=(0, 8))
        self.scan_card = tk.Frame(
            self.scan_bar,
            bg=C["surface"],
            highlightbackground=C["line"],
            highlightthickness=1,
        )
        self.scan_card.pack(fill=tk.X)
        tk.Frame(self.scan_card, bg=C["blue"], height=3).pack(fill=tk.X)
        scan_inner = tk.Frame(self.scan_card, bg=C["surface"], padx=16, pady=14)
        scan_inner.pack(fill=tk.X)
        scan_head = tk.Frame(scan_inner, bg=C["surface"])
        scan_head.pack(fill=tk.X)
        live = tk.Frame(scan_head, bg=C["surface"])
        live.pack(side=tk.LEFT)
        self._scan_live_dot = tk.Canvas(
            live, width=10, height=10, bg=C["surface"], highlightthickness=0, bd=0
        )
        self._scan_live_dot.pack(side=tk.LEFT, padx=(0, 8))
        self._scan_live_dot.create_oval(1, 1, 9, 9, fill=C["ok"], outline=C["ok"], tags="dot")
        tk.Label(
            live,
            text="Scan",
            font=(self.font_ui, 12, "bold"),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(side=tk.LEFT)
        tk.Label(
            scan_head,
            text="Sys SKU  ·  LOC:shelf  ·  scanner sends Enter",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(side=tk.LEFT, padx=(10, 0))
        self.scan_entry = tk.Entry(
            scan_inner,
            font=(self.font_mono, 15),
            bg=C["surface_2"],
            fg=C["ink"],
            relief="flat",
            highlightthickness=2,
            highlightbackground=C["line"],
            highlightcolor=C["blue"],
            insertbackground=C["blue"],
        )
        self.scan_entry.pack(fill=tk.X, pady=(12, 0), ipady=11)
        self.scan_entry.bind("<FocusIn>", lambda _e: self._pulse_scan_focus(True), add="+")
        self.scan_entry.bind("<FocusOut>", lambda _e: self._pulse_scan_focus(False), add="+")
        self.after(400, self._pulse_live_dot)

        self.content_host = tk.Frame(main, bg=C["bg"], padx=28, pady=8)
        self.content_host.pack(fill=tk.BOTH, expand=True)

        self._pages["Dashboard"] = self._build_dashboard(self.content_host)
        self._pages["In"] = self._build_move_page(self.content_host, "In")
        self._pages["Out"] = self._build_move_page(self.content_host, "Out")
        self._pages["Inventory"] = self._build_inventory(self.content_host)
        self._pages["Reports"] = self._build_reports(self.content_host)
        self._pages["Trends"] = self._build_trends(self.content_host)
        self._pages["Audit"] = self._build_audit(self.content_host)
        self._pages["Invoices"] = self._build_invoices(self.content_host)
        self._pages["Settings"] = self._build_settings(self.content_host)
        self._build_loading_overlay()

        status = tk.Frame(main, bg=C["surface"], highlightbackground=C["line"], highlightthickness=1)
        status.pack(fill=tk.X, side=tk.BOTTOM)
        tk.Frame(status, bg=C["blue"], width=4).pack(side=tk.LEFT, fill=tk.Y)
        tk.Label(
            status,
            textvariable=self.status_var,
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
            anchor="w",
            padx=14,
            pady=9,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

    def _build_sidebar(self, parent: tk.Frame) -> None:
        """Mate-style dark rail: brand, search, equal-height nav rows, compact footer."""
        self._nav_buttons = {}
        self._sidebar_collapsed = False
        self._sidebar_animating = False
        self._sidebar_nav_pad = 8
        self._sidebar_footer_visible = True

        # Compact footer — path only, pinned bottom
        self._sidebar_bottom = tk.Frame(parent, bg=C["sidebar"], padx=14, pady=8)
        self._sidebar_bottom.pack(side=tk.BOTTOM, fill=tk.X)
        self._sidebar_bottom_title = tk.Label(
            self._sidebar_bottom,
            text="Encrypted warehouse vault",
            font=(self.font_ui, 8),
            fg=C["sidebar_text"],
            bg=C["sidebar"],
            anchor="w",
        )
        self._sidebar_bottom_title.pack(fill=tk.X)
        self._sidebar_path_display = tk.StringVar(value="")
        self._sidebar_bottom_path = tk.Label(
            self._sidebar_bottom,
            textvariable=self._sidebar_path_display,
            font=(self.font_ui, 8),
            fg="#71717A",
            bg=C["sidebar"],
            anchor="w",
        )
        self._sidebar_bottom_path.pack(fill=tk.X, pady=(2, 0))
        self.db_path_var.trace_add("write", lambda *_: self._refresh_sidebar_path())
        self._refresh_sidebar_path()

        # Brand header
        top_pad = 10 if self.brand.polish else 12
        top = tk.Frame(parent, bg=C["sidebar"], padx=14, pady=top_pad)
        top.pack(side=tk.TOP, fill=tk.X)
        self._sidebar_top = top
        brand_row = tk.Frame(top, bg=C["sidebar"])
        brand_row.pack(fill=tk.X)

        self.brand_mark = tk.Label(
            brand_row,
            text="◆",
            font=(self.font_ui, 16),
            fg=C["sidebar_accent"],
            bg=C["sidebar"],
            cursor="hand2",
        )
        logo = self._load_brand_logo(size=36 if self.brand.polish else 28)
        if logo is not None:
            self.brand_mark.configure(image=logo, text="")
            self.brand_mark.image = logo  # keep ref
        self.brand_mark.pack(side=tk.LEFT)
        self.brand_mark.bind("<Button-1>", self._on_brand_click)

        brand_text = tk.Frame(brand_row, bg=C["sidebar"], cursor="hand2")
        brand_text.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 4))
        self.brand_label = tk.Label(
            brand_text,
            text=APP_BRAND,
            font=(self.font_display, 16 if self.brand.polish else 15, "bold"),
            fg=C["sidebar_active"],
            bg=C["sidebar"],
            anchor="w",
            cursor="hand2",
        )
        self.brand_label.pack(anchor="w")
        tag = (
            "by Qais Alqaissi"
            if self.brand.id == "cthulu"
            else "Auto Warehouse"
        )
        self.brand_tag = tk.Label(
            brand_text,
            text=tag,
            font=(self.font_ui, 8),
            fg=C["sidebar_text"],
            bg=C["sidebar"],
            anchor="w",
            cursor="hand2",
        )
        self.brand_tag.pack(anchor="w")
        for w in (brand_text, self.brand_label, self.brand_tag):
            w.bind("<Button-1>", self._on_brand_click)

        self.collapse_btn = tk.Label(
            brand_row,
            text="‹",
            font=(self.font_ui, 17),
            fg=C["sidebar_text"],
            bg=C["sidebar"],
            padx=4,
            cursor="hand2",
        )
        self.collapse_btn.pack(side=tk.RIGHT)
        self.collapse_btn.bind("<Button-1>", self._on_collapse_click)
        self.collapse_btn.bind(
            "<Enter>", lambda _e: self.collapse_btn.configure(fg=C["sidebar_active"])
        )
        self.collapse_btn.bind(
            "<Leave>", lambda _e: self.collapse_btn.configure(fg=C["sidebar_text"])
        )

        # Search
        self._sidebar_search_wrap = tk.Frame(parent, bg=C["sidebar"], padx=14, pady=0)
        self._sidebar_search_wrap.pack(side=tk.TOP, fill=tk.X, pady=(0, 8))
        self.sidebar_search_frame = tk.Frame(
            self._sidebar_search_wrap, bg=C["sidebar_elev"], highlightthickness=0
        )
        self.sidebar_search_frame.pack(fill=tk.X)
        tk.Label(
            self.sidebar_search_frame,
            text="⌕",
            font=(self.font_ui, 12),
            fg=C["sidebar_text"],
            bg=C["sidebar_elev"],
            padx=8,
        ).pack(side=tk.LEFT)
        self.sidebar_search_entry = tk.Entry(
            self.sidebar_search_frame,
            textvariable=self.sidebar_search,
            font=(self.font_ui, 11),
            bg=C["sidebar_elev"],
            fg=C["sidebar_active"],
            insertbackground=C["sidebar_active"],
            relief="flat",
            highlightthickness=0,
        )
        self.sidebar_search_entry.pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8), ipady=6
        )
        self.sidebar_search_entry.bind("<Return>", self._on_sidebar_search)

        # Fixed-size nav rows — do NOT stretch with window height
        nav = tk.Frame(parent, bg=C["sidebar"], padx=8)
        nav.pack(side=tk.TOP, fill=tk.X)
        self._sidebar_nav = nav
        self._sidebar_nav_row_h = 42

        for name, icon in NAV_ITEMS:
            row = tk.Frame(
                nav,
                bg=C["sidebar"],
                cursor="hand2",
                height=self._sidebar_nav_row_h,
            )
            row.pack(fill=tk.X, pady=2, padx=4)
            row.pack_propagate(False)
            rail = tk.Frame(row, bg=C["sidebar"], width=3)
            rail.pack(side=tk.LEFT, fill=tk.Y)
            rail.pack_propagate(False)
            icon_l = tk.Label(
                row,
                text=icon,
                font=(self.font_ui, 13),
                fg=C["sidebar_text"],
                bg=C["sidebar"],
                width=3,
                anchor="center",
            )
            icon_l.pack(side=tk.LEFT, padx=(6, 4), pady=8)
            text_l = tk.Label(
                row,
                text=name,
                font=(self.font_ui, 11),
                fg=C["sidebar_text"],
                bg=C["sidebar"],
                anchor="w",
            )
            text_l.pack(side=tk.LEFT, fill=tk.Y, pady=8)
            for w in (row, icon_l, text_l, rail):
                w.bind("<Button-1>", lambda _e, n=name: self._set_mode(n))
                w.bind("<Enter>", lambda _e, n=name: self._nav_hover(n, True))
                w.bind("<Leave>", lambda _e, n=name: self._nav_hover(n, False))
            self._nav_buttons[name] = row
            row._icon = icon_l  # type: ignore[attr-defined]
            row._text = text_l  # type: ignore[attr-defined]
            row._rail = rail  # type: ignore[attr-defined]

        # Absorb leftover vertical space so nav items stay compact at the top
        self._sidebar_spacer = tk.Frame(parent, bg=C["sidebar"])
        self._sidebar_spacer.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        self.after(180, self._animate_logo)
        self.after(2200, lambda: self._animate_logo(cycles=1))  # quiet ambient revisit
        self.bind("<Configure>", self._on_shell_configure, add="+")
        self.after_idle(self._fit_sidebar_nav)

    def _on_collapse_click(self, _event=None) -> None:
        if self._sidebar_animating:
            return
        self._toggle_sidebar()

    def _animate_logo(self, cycles: int = 2) -> None:
        """Gentle brand mark pulse — breathes in/out a few times on launch."""
        if not hasattr(self, "brand_mark"):
            return
        sequence = [C["sidebar_accent"], C["blue"], C["sidebar_accent"]]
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
                        self.brand_mark.configure(
                            fg=C["sidebar_accent"], font=(self.font_ui, 16)
                        )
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
                    self.brand_mark.configure(font=(self.font_ui, 18 if grow else 16))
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
            if hasattr(self, "brand_tag") and not self.brand_label.winfo_ismapped():
                self.brand_label.master.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 4), after=self.brand_mark)
            if not self._sidebar_search_wrap.winfo_ismapped():
                self._sidebar_search_wrap.pack(
                    side=tk.TOP, fill=tk.X, after=self._sidebar_top, pady=(0, 8)
                )
            for row in self._nav_buttons.values():
                text = row._text  # type: ignore[attr-defined]
                icon = row._icon  # type: ignore[attr-defined]
                if not text.winfo_ismapped():
                    text.pack(side=tk.LEFT, fill=tk.Y, pady=8)
                icon.pack_configure(side=tk.LEFT, padx=(8, 4), pady=8)
                row.configure(height=self._sidebar_nav_row_h)
            self._show_sidebar_footer(True)
            self.collapse_btn.configure(text="‹")
            self._refresh_sidebar_path()
        else:
            if hasattr(self, "brand_label"):
                self.brand_label.master.pack_forget()
            self._sidebar_search_wrap.pack_forget()
            for row in self._nav_buttons.values():
                row._text.pack_forget()  # type: ignore[attr-defined]
                row._icon.pack_configure(side=tk.LEFT, padx=0, pady=8)  # type: ignore[attr-defined]
                row.configure(height=self._sidebar_nav_row_h)
            self._show_sidebar_footer(False)
            self.collapse_btn.configure(text="›")

    def _show_sidebar_footer(self, show: bool) -> None:
        self._sidebar_footer_visible = show
        if show:
            if not self._sidebar_bottom.winfo_ismapped():
                self._sidebar_bottom.pack(side=tk.BOTTOM, fill=tk.X)
            if not self._sidebar_bottom_title.winfo_ismapped():
                self._sidebar_bottom_title.pack(fill=tk.X)
            if not self._sidebar_bottom_path.winfo_ismapped():
                self._sidebar_bottom_path.pack(fill=tk.X, pady=(2, 0))
        else:
            self._sidebar_bottom.pack_forget()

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
        self.after_idle(self._fit_sidebar_nav)

    def _refresh_sidebar_path(self) -> None:
        if not hasattr(self, "_sidebar_path_display"):
            return
        raw = self.db_path_var.get().strip()
        if not raw:
            self._sidebar_path_display.set("")
            return
        name = Path(raw).name
        self._sidebar_path_display.set(name if len(name) <= 30 else ("…" + name[-29:]))

    def _fit_sidebar_nav(self) -> None:
        """Keep sidebar width fixed and hide footer only on very short windows."""
        if not hasattr(self, "sidebar"):
            return
        try:
            # Width must never grow with the main window.
            target = SIDEBAR_W_COLLAPSED if self._sidebar_collapsed else SIDEBAR_W
            if int(self.sidebar.winfo_width()) != target:
                self.sidebar.configure(width=target)
            self.update_idletasks()
            height = int(self.sidebar.winfo_height())
            if not self._sidebar_collapsed:
                want_footer = height >= 520
                if want_footer and not self._sidebar_bottom.winfo_ismapped():
                    self._show_sidebar_footer(True)
                elif not want_footer and self._sidebar_bottom.winfo_ismapped():
                    self._sidebar_bottom.pack_forget()
        except tk.TclError:
            pass

    def _on_shell_configure(self, event=None) -> None:
        if event is not None and event.widget is not self:
            return
        if getattr(self, "_sidebar_configure_job", None):
            try:
                self.after_cancel(self._sidebar_configure_job)
            except tk.TclError:
                pass
        self._sidebar_configure_job = self.after(60, self._fit_sidebar_nav)

    def _nav_hover(self, name: str, entering: bool) -> None:
        if name == self.mode.get():
            return
        row = self._nav_buttons.get(name)
        if row is None:
            return
        bg = C["sidebar_elev"] if entering else C["sidebar"]
        fg = C["sidebar_accent"] if entering else C["sidebar_text"]
        rail = C["sidebar_accent"] if entering else C["sidebar"]
        row.configure(bg=bg)
        row._icon.configure(bg=bg, fg=fg)  # type: ignore[attr-defined]
        row._text.configure(bg=bg, fg=fg)  # type: ignore[attr-defined]
        if hasattr(row, "_rail"):
            row._rail.configure(bg=rail)  # type: ignore[attr-defined]

    def _refresh_nav(self) -> None:
        current = self.mode.get()
        for name, row in self._nav_buttons.items():
            active = name == current
            bg = C["sidebar_elev"] if active else C["sidebar"]
            fg = C["sidebar_active"] if active else C["sidebar_text"]
            icon_fg = C["sidebar_accent"] if active else C["sidebar_text"]
            rail = C["sidebar_accent"] if active else C["sidebar"]
            row.configure(bg=bg)
            row._icon.configure(bg=bg, fg=icon_fg)  # type: ignore[attr-defined]
            row._text.configure(bg=bg, fg=fg, font=(self.font_ui, 12))  # type: ignore[attr-defined]
            if hasattr(row, "_rail"):
                row._rail.configure(bg=rail)  # type: ignore[attr-defined]

    # --- Pages ---
    def _card(self, parent: tk.Misc) -> tuple[tk.Frame, tk.Frame]:
        # Soft “elevated” card: outer shadow rim + surface + accent rail
        shell = tk.Frame(parent, bg=C["shadow"])
        outer = tk.Frame(
            shell,
            bg=C["surface"],
            highlightbackground=C["line"],
            highlightthickness=1,
        )
        outer.pack(fill=tk.BOTH, expand=True, padx=(0, 1), pady=(0, 2))
        accent = tk.Frame(outer, bg=C["blue"], height=3)
        accent.pack(fill=tk.X)
        accent.pack_propagate(False)
        inner = tk.Frame(outer, bg=C["surface"], padx=18, pady=16)
        inner.pack(fill=tk.BOTH, expand=True)
        return shell, inner

    def _section_head(
        self,
        parent: tk.Misc,
        title: str,
        *,
        status_var: tk.StringVar | None = None,
    ) -> tk.Frame:
        """Title row used across pages — clear hierarchy like Dashboard."""
        head = tk.Frame(parent, bg=C["surface"])
        head.pack(fill=tk.X)
        tk.Label(
            head,
            text=title,
            font=(self.font_ui, 12, "bold"),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(side=tk.LEFT)
        if status_var is not None:
            tk.Label(
                head,
                textvariable=status_var,
                font=(self.font_ui, 10),
                fg=C["muted"],
                bg=C["surface"],
            ).pack(side=tk.LEFT, padx=(10, 0))
        return head

    def _text_action(self, parent: tk.Misc, text: str, command) -> tk.Label:
        """Quiet text button for Refresh / secondary header actions."""
        btn = tk.Label(
            parent,
            text=text,
            font=(self.font_ui, 10),
            fg=C["blue"],
            bg=C["surface"],
            padx=8,
            pady=4,
            cursor="hand2",
        )
        btn.pack(side=tk.RIGHT)
        btn.bind("<Button-1>", lambda _e: command())
        btn.bind("<Enter>", lambda _e: btn.configure(fg=C["blue_hover"]))
        btn.bind("<Leave>", lambda _e: btn.configure(fg=C["blue"]))
        return btn

    def _attach_export_dropdown(
        self,
        parent: tk.Misc,
        *,
        bg: str | None = None,
        pack_side: str = tk.RIGHT,
    ) -> tk.Label:
        """Export ▾ menu: inventory workbook + daily movement report."""
        surface = bg or C["surface"]
        btn = tk.Label(
            parent,
            text="Export ▾",
            font=(self.font_ui, 10),
            fg=C["blue"],
            bg=surface,
            padx=10,
            pady=4,
            cursor="hand2",
        )
        btn.pack(side=pack_side)

        menu = tk.Menu(
            self,
            tearoff=0,
            font=(self.font_ui, 10),
            bg=C["surface"],
            fg=C["ink"],
            activebackground=C["surface_2"],
            activeforeground=C["blue"],
            bd=0,
            relief="flat",
        )
        menu.add_command(
            label="Inventory workbook…",
            command=self._export_inventory,
        )
        menu.add_command(
            label="Daily movement report…",
            command=self._export_daily_report_from_context,
        )

        def _open(_event=None) -> None:
            try:
                menu.tk_popup(btn.winfo_rootx(), btn.winfo_rooty() + btn.winfo_height())
            finally:
                menu.grab_release()

        btn.bind("<Button-1>", _open)
        btn.bind("<Enter>", lambda _e: btn.configure(fg=C["blue_hover"]))
        btn.bind("<Leave>", lambda _e: btn.configure(fg=C["blue"]))
        return btn

    def _mini_chip(self, parent: tk.Misc, text: str, command, *, primary: bool = False) -> tk.Label:
        """Compact chip used in filter strips (matches Movement overview)."""
        btn = tk.Label(
            parent,
            text=text,
            font=(self.font_ui, 10),
            fg=C["blue"] if primary else C["ink"],
            bg=C["surface"],
            padx=10,
            pady=6,
            cursor="hand2",
            highlightthickness=1,
            highlightbackground=C["blue"] if primary else C["line"],
        )
        btn.pack(side=tk.LEFT, padx=(0, 6))
        btn.bind("<Button-1>", lambda _e: command())
        btn.bind(
            "<Enter>",
            lambda _e, b=btn: b.configure(highlightbackground=C["blue"], fg=C["blue"]),
        )
        btn.bind(
            "<Leave>",
            lambda _e, b=btn, p=primary: b.configure(
                highlightbackground=C["blue"] if p else C["line"],
                fg=C["blue"] if p else C["ink"],
            ),
        )
        return btn

    def _filter_strip(self, parent: tk.Misc) -> tk.Frame:
        """Soft filter bar — one clear place for search / date / actions."""
        wrap = tk.Frame(parent, bg=C["surface"])
        wrap.pack(fill=tk.X, pady=(12, 0))
        bar = tk.Frame(
            wrap,
            bg=C["surface_2"],
            padx=12,
            pady=12,
            highlightbackground=C["line"],
            highlightthickness=1,
        )
        bar.pack(fill=tk.X)
        return bar

    def _qty_stepper(
        self,
        parent: tk.Misc,
        var: tk.StringVar,
        *,
        minimum: int = 1,
        maximum: int = 9999,
        large: bool = False,
        trough: str | None = None,
    ) -> tk.Entry:
        """Modern centered quantity control: −  value  + (no classic Spinbox)."""
        bg = trough or C["surface_2"]
        shell = tk.Frame(
            parent,
            bg=bg,
            highlightbackground=C["line"],
            highlightthickness=1,
        )
        shell.pack(anchor="center")

        def _clamp(raw: str) -> int:
            try:
                n = int(str(raw).strip())
            except ValueError:
                n = minimum
            return max(minimum, min(maximum, n))

        def _set(n: int) -> None:
            var.set(str(n))

        def _bump(delta: int) -> None:
            _set(_clamp(var.get()) + delta)

        btn_padx = 16 if large else 12
        btn_pady = 12 if large else 8
        entry_font = (self.font_mono, 28 if large else 18, "bold")
        entry_width = 6 if large else 5

        minus = tk.Label(
            shell,
            text="−",
            font=(self.font_ui, 18 if large else 16, "bold"),
            fg=C["blue"],
            bg=bg,
            padx=btn_padx,
            pady=btn_pady,
            cursor="hand2",
        )
        minus.pack(side=tk.LEFT)
        entry = tk.Entry(
            shell,
            textvariable=var,
            font=entry_font,
            bg=C["surface"],
            fg=C["ink"],
            relief="flat",
            highlightthickness=0,
            insertbackground=C["blue"],
            justify="center",
            width=entry_width,
        )
        entry.pack(side=tk.LEFT, ipady=10 if large else 6, padx=2)
        plus = tk.Label(
            shell,
            text="+",
            font=(self.font_ui, 18 if large else 16, "bold"),
            fg=C["blue"],
            bg=bg,
            padx=btn_padx,
            pady=btn_pady,
            cursor="hand2",
        )
        plus.pack(side=tk.LEFT)

        def _hover(btn: tk.Label, on: bool) -> None:
            btn.configure(bg=C["blue_soft"] if on else bg, fg=C["blue_hover"] if on else C["blue"])

        minus.bind("<Button-1>", lambda _e: _bump(-1))
        plus.bind("<Button-1>", lambda _e: _bump(1))
        minus.bind("<Enter>", lambda _e: _hover(minus, True))
        minus.bind("<Leave>", lambda _e: _hover(minus, False))
        plus.bind("<Enter>", lambda _e: _hover(plus, True))
        plus.bind("<Leave>", lambda _e: _hover(plus, False))

        def _normalize(_event=None) -> None:
            _set(_clamp(var.get()))

        entry.bind("<FocusOut>", _normalize)
        entry.bind("<Return>", _normalize)
        _normalize()
        return entry

    def _soft_kpi(
        self,
        parent: tk.Misc,
        *,
        label: str,
        var: tk.StringVar,
        color: str,
        column: int,
    ) -> None:
        cell = tk.Frame(parent, bg=C["surface_2"], highlightbackground=C["line"], highlightthickness=1)
        cell.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 8, 0))
        rail = tk.Frame(cell, bg=color, width=4)
        rail.pack(side=tk.LEFT, fill=tk.Y)
        rail.pack_propagate(False)
        body = tk.Frame(cell, bg=C["surface_2"], padx=12, pady=10)
        body.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tk.Label(body, text=label, font=(self.font_ui, 9), fg=C["muted"], bg=C["surface_2"]).pack(
            anchor="w"
        )
        tk.Label(
            body,
            textvariable=var,
            font=(self.font_display, 20, "bold"),
            fg=color,
            bg=C["surface_2"],
        ).pack(anchor="w", pady=(2, 0))
        parent.columnconfigure(column, weight=1, uniform="kpi")

    def _on_brand_click(self, _event=None) -> None:
        # Hidden authorship reveal (portfolio / CV) — not part of normal product UI.
        self._brand_clicks += 1
        if self._brand_clicks >= 7:
            self._brand_clicks = 0
            messagebox.showinfo(
                APP_SHORT,
                f"{APP_TITLE}\n\n{_MAKER_SIGN}",
                parent=self,
            )
            return
        self._set_mode("Dashboard")

    def _build_dashboard(self, parent: tk.Misc) -> tk.Frame:
        page = tk.Frame(parent, bg=C["bg"])
        shell = tk.Frame(page, bg=C["bg"])
        shell.pack(fill=tk.BOTH, expand=True)

        # Whole dashboard scrolls so tables never disappear on short screens
        canvas = tk.Canvas(shell, bg=C["bg"], highlightthickness=0, borderwidth=0)
        scroll = self._scrollbar(shell, orient="vertical", command=canvas.yview, trough=C["bg"])
        body = tk.Frame(canvas, bg=C["bg"])
        body_id = canvas.create_window((0, 0), window=body, anchor="nw")
        canvas.configure(yscrollcommand=scroll.set)

        def _sync_dash(_event=None) -> None:
            canvas.configure(scrollregion=canvas.bbox("all"))
            canvas.itemconfigure(body_id, width=max(1, canvas.winfo_width()))

        body.bind("<Configure>", _sync_dash)
        canvas.bind("<Configure>", _sync_dash)
        scroll.pack(side=tk.RIGHT, fill=tk.Y, padx=(4, 0))
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._bind_mousewheel(canvas, canvas)
        self._bind_mousewheel(body, canvas)
        self._dash_canvas = canvas
        self._dash_body = body

        self._dash_vars = {
            "items": tk.StringVar(value="—"),
            "qty": tk.StringVar(value="—"),
            "value": tk.StringVar(value="—"),
            "sell_value": tk.StringVar(value="—"),
            "low": tk.StringVar(value="—"),
            "alerts": tk.StringVar(value="—"),
            "locs": tk.StringVar(value="—"),
            "movs": tk.StringVar(value="—"),
            "in_qty": tk.StringVar(value="—"),
            "out_qty": tk.StringVar(value="—"),
            "net": tk.StringVar(value="—"),
            "events": tk.StringVar(value="—"),
        }

        # Page chrome — export menu lives here so both inventory + daily are one click away
        dash_head = tk.Frame(body, bg=C["bg"])
        dash_head.pack(fill=tk.X, padx=2, pady=(0, 10))
        tk.Label(
            dash_head,
            text="Overview",
            font=(self.font_ui, 12, "bold"),
            fg=C["ink"],
            bg=C["bg"],
        ).pack(side=tk.LEFT)
        self._attach_export_dropdown(dash_head, bg=C["bg"])

        # KPI strip
        self.dash_cards = tk.Frame(body, bg=C["bg"])
        self.dash_cards.pack(fill=tk.X, padx=2)
        specs = [
            ("Total SKUs", "items", C["ink"]),
            ("Units on hand", "qty", C["ink"]),
            ("Cost value", "value", C["ink"]),
            ("Selling value", "sell_value", C["ok"]),
            ("At / below min", "low", C["err"]),
            ("Stock alerts", "alerts", C["workshop"]),
            ("Locations", "locs", C["ink"]),
            ("All movements", "movs", C["ink"]),
        ]
        for i, (label, key, color) in enumerate(specs):
            card, inner = self._card(self.dash_cards)
            card.grid(
                row=i // 4,
                column=i % 4,
                sticky="nsew",
                padx=(0 if i % 4 == 0 else 8, 0),
                pady=(0, 8),
            )
            tk.Label(inner, text=label, font=(self.font_ui, 9), fg=C["muted"], bg=C["surface"]).pack(
                anchor="w"
            )
            tk.Label(
                inner,
                textvariable=self._dash_vars[key],
                font=(self.font_display, 20, "bold"),
                fg=color,
                bg=C["surface"],
            ).pack(anchor="w", pady=(4, 0))
        for c in range(4):
            self.dash_cards.columnconfigure(c, weight=1, uniform="dash")

        # Next-month trend summary
        trend_card, trend_i = self._card(body)
        trend_card.pack(fill=tk.X, pady=(0, 10), padx=2)
        trend_head = tk.Frame(trend_i, bg=C["surface"])
        trend_head.pack(fill=tk.X)
        tk.Label(
            trend_head,
            text="Next month outlook",
            font=(self.font_ui, 12, "bold"),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(side=tk.LEFT)
        self._text_action(trend_head, "Open Trends", lambda: self._set_mode("Trends"))
        tk.Label(
            trend_i,
            textvariable=self.dash_trend_var,
            font=(self.font_ui, 11),
            fg=C["ink"],
            bg=C["surface"],
            wraplength=900,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(8, 0))

        # Period + movement totals — title, one filter bar, then KPIs
        period_card, period_i = self._card(body)
        period_card.pack(fill=tk.X, pady=(0, 10), padx=2)

        head = tk.Frame(period_i, bg=C["surface"])
        head.pack(fill=tk.X)
        tk.Label(
            head,
            text="Movement overview",
            font=(self.font_ui, 12, "bold"),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(side=tk.LEFT)
        tk.Label(
            head,
            textvariable=self.dash_period_label,
            font=(self.font_ui, 10),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(side=tk.LEFT, padx=(10, 0))
        refresh = tk.Label(
            head,
            text="Refresh",
            font=(self.font_ui, 10),
            fg=C["blue"],
            bg=C["surface"],
            padx=10,
            pady=4,
            cursor="hand2",
        )
        refresh.pack(side=tk.RIGHT)
        refresh.bind("<Button-1>", lambda _e: self._reload_dashboard())
        refresh.bind("<Enter>", lambda _e: refresh.configure(fg=C["blue_hover"]))
        refresh.bind("<Leave>", lambda _e: refresh.configure(fg=C["blue"]))

        # Single filter strip: period chips | date picker
        filter_bar = tk.Frame(period_i, bg=C["bg"], padx=10, pady=10)
        filter_bar.pack(fill=tk.X, pady=(12, 0))

        period_col = tk.Frame(filter_bar, bg=C["bg"])
        period_col.pack(side=tk.LEFT)
        tk.Label(
            period_col,
            text="Period",
            font=(self.font_ui, 8),
            fg=C["muted"],
            bg=C["bg"],
        ).pack(anchor="w")
        period_btns = tk.Frame(period_col, bg=C["bg"])
        period_btns.pack(anchor="w", pady=(4, 0))
        self._dash_period_btns: dict[str, tk.Label] = {}
        for key, label in (("today", "Today"), ("day", "By date"), ("all", "All time")):
            btn = tk.Label(
                period_btns,
                text=label,
                font=(self.font_ui, 10),
                padx=12,
                pady=6,
                cursor="hand2",
                bg=C["surface"],
                fg=C["muted"],
                highlightthickness=1,
                highlightbackground=C["line"],
            )
            btn.pack(side=tk.LEFT, padx=(0, 6))
            if key == "day":
                btn.bind("<Button-1>", lambda _e: self._apply_dash_date())
            else:
                btn.bind("<Button-1>", lambda _e, p=key: self._set_dash_period(p))
            self._dash_period_btns[key] = btn

        tk.Frame(filter_bar, bg=C["line"], width=1).pack(
            side=tk.LEFT, fill=tk.Y, padx=14, pady=2
        )

        date_col = tk.Frame(filter_bar, bg=C["bg"])
        date_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            date_col,
            text="Date",
            font=(self.font_ui, 8),
            fg=C["muted"],
            bg=C["bg"],
        ).pack(anchor="w")
        date_row = tk.Frame(date_col, bg=C["bg"])
        date_row.pack(anchor="w", pady=(4, 0))

        def _mini_btn(parent: tk.Misc, text: str, command) -> tk.Label:
            b = tk.Label(
                parent,
                text=text,
                font=(self.font_ui, 10),
                fg=C["ink"],
                bg=C["surface"],
                padx=10,
                pady=6,
                cursor="hand2",
                highlightthickness=1,
                highlightbackground=C["line"],
            )
            b.pack(side=tk.LEFT, padx=(0, 6))
            b.bind("<Button-1>", lambda _e: command())
            b.bind(
                "<Enter>",
                lambda _e, btn=b: btn.configure(highlightbackground=C["blue"], fg=C["blue"]),
            )
            b.bind(
                "<Leave>",
                lambda _e, btn=b: btn.configure(highlightbackground=C["line"], fg=C["ink"]),
            )
            return b

        _mini_btn(date_row, "←", lambda: self._shift_dash_date(-1))
        self.dash_date_entry = tk.Entry(
            date_row,
            textvariable=self.dash_date,
            font=(self.font_mono, 12),
            bg=C["surface"],
            fg=C["ink"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=C["line"],
            highlightcolor=C["blue"],
            insertbackground=C["blue"],
            width=12,
            justify="center",
        )
        self.dash_date_entry.pack(side=tk.LEFT, padx=(0, 6), ipady=5)
        self.dash_date_entry.bind("<Return>", lambda _e: self._apply_dash_date())
        self.dash_date_entry.bind("<KP_Enter>", lambda _e: self._apply_dash_date())
        _mini_btn(date_row, "→", lambda: self._shift_dash_date(1))
        go = _mini_btn(date_row, "Go", self._apply_dash_date)
        go.configure(fg=C["blue"], highlightbackground=C["blue"])

        # KPI totals
        totals = tk.Frame(period_i, bg=C["surface"])
        totals.pack(fill=tk.X, pady=(14, 0))
        for i, (label, key, color) in enumerate(
            (
                ("Received (IN)", "in_qty", C["ok"]),
                ("Removed (OUT)", "out_qty", C["err"]),
                ("Net", "net", C["blue"]),
                ("Events", "events", C["ink"]),
            )
        ):
            self._soft_kpi(
                totals, label=label, var=self._dash_vars[key], color=color, column=i
            )

        # Breakdown tables — stacked full-width so none clip off-screen
        grids = tk.Frame(body, bg=C["bg"])
        grids.pack(fill=tk.X, padx=2, pady=(0, 10))
        grids.columnconfigure(0, weight=1)
        grids.columnconfigure(1, weight=1)

        self.dash_reason_tree = self._dash_tree(
            grids,
            title="By reason",
            columns=("reason", "dir", "qty", "events"),
            headings=(
                ("reason", "Reason", 160),
                ("dir", "Dir", 56),
                ("qty", "Qty", 72),
                ("events", "Events", 72),
            ),
            row=0,
            column=0,
            height=7,
        )
        self.dash_loc_move_tree = self._dash_tree(
            grids,
            title="Moved by location",
            columns=("location", "in_qty", "out_qty", "events"),
            headings=(
                ("location", "Location", 160),
                ("in_qty", "IN", 64),
                ("out_qty", "OUT", 64),
                ("events", "Events", 72),
            ),
            row=0,
            column=1,
            height=7,
        )
        self.dash_loc_stock_tree = self._dash_tree(
            grids,
            title="Stock by location",
            columns=("location", "skus", "qty"),
            headings=(
                ("location", "Location", 220),
                ("skus", "SKUs", 80),
                ("qty", "Qty", 80),
            ),
            row=1,
            column=0,
            columnspan=2,
            height=7,
        )

        alert_card, alert_i = self._card(body)
        alert_card.pack(fill=tk.X, padx=2, pady=(0, 10))
        alert_head = tk.Frame(alert_i, bg=C["surface"])
        alert_head.pack(fill=tk.X)
        tk.Label(
            alert_head,
            text=f"Stock alerts — zero · ≤ minimum · within +{NEAR_MIN_WITHIN} of minimum",
            font=(self.font_ui, 11, "bold"),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(side=tk.LEFT)
        self.dash_alert_summary = tk.StringVar(value="")
        tk.Label(
            alert_head,
            textvariable=self.dash_alert_summary,
            font=(self.font_ui, 10),
            fg=C["err"],
            bg=C["surface"],
        ).pack(side=tk.RIGHT)
        acols = ("level", "sys", "sku", "description", "qty", "min", "gap", "sell", "location")
        awrap = tk.Frame(alert_i, bg=C["surface"], height=280)
        awrap.pack(fill=tk.X, pady=(8, 0))
        awrap.pack_propagate(False)
        self.dash_alert_tree = ttk.Treeview(
            awrap,
            columns=acols,
            show="headings",
            style="Inventory.Treeview",
            selectmode="browse",
            height=6,
        )
        for key, title, width in (
            ("level", "Alert", 90),
            ("sys", "Sys SKU", 70),
            ("sku", "SKU", 110),
            ("description", "Description", 200),
            ("qty", "Qty", 48),
            ("min", "Min", 48),
            ("gap", "vs min", 56),
            ("sell", "Selling", 70),
            ("location", "Location", 100),
        ):
            self.dash_alert_tree.heading(key, text=title, anchor="w")
            self.dash_alert_tree.column(key, width=width, minwidth=40, anchor="w", stretch=True)
        self.dash_alert_tree.tag_configure("zero", foreground=C["err"])
        self.dash_alert_tree.tag_configure("below_min", foreground=C["err"])
        self.dash_alert_tree.tag_configure("near", foreground=C["workshop"])
        self._wire_tree_scroll(awrap, self.dash_alert_tree, horizontal=True)
        self.dash_alert_tree.bind("<Double-1>", self._on_dash_alert_open)

        recent_card, recent_i = self._card(body)
        recent_card.pack(fill=tk.X, padx=2, pady=(0, 16))
        tk.Label(
            recent_i,
            text="Recent movements",
            font=(self.font_ui, 11, "bold"),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(anchor="w")
        rcols = ("when", "sys", "sku", "dir", "reason", "qty", "location")
        rwrap = tk.Frame(recent_i, bg=C["surface"], height=240)
        rwrap.pack(fill=tk.X, pady=(8, 0))
        rwrap.pack_propagate(False)
        self.dash_recent_tree = ttk.Treeview(
            rwrap,
            columns=rcols,
            show="headings",
            style="Inventory.Treeview",
            selectmode="browse",
            height=5,
        )
        for key, title, width in (
            ("when", "When", 140),
            ("sys", "Sys SKU", 80),
            ("sku", "SKU", 110),
            ("dir", "Dir", 44),
            ("reason", "Reason", 90),
            ("qty", "Qty", 48),
            ("location", "Location", 110),
        ):
            self.dash_recent_tree.heading(key, text=title, anchor="w")
            self.dash_recent_tree.column(key, width=width, minwidth=40, anchor="w", stretch=True)
        self._wire_tree_scroll(rwrap, self.dash_recent_tree, horizontal=True)

        self._refresh_dash_period_chrome()
        self.after_idle(lambda: canvas.yview_moveto(0))
        return page

    def _dash_tree(
        self,
        parent: tk.Misc,
        *,
        title: str,
        columns: tuple[str, ...],
        headings: tuple[tuple[str, str, int], ...],
        row: int,
        column: int,
        columnspan: int = 1,
        height: int = 7,
    ) -> ttk.Treeview:
        card, inner = self._card(parent)
        card.grid(
            row=row,
            column=column,
            columnspan=columnspan,
            sticky="nsew",
            padx=(0 if column == 0 else 8, 0),
            pady=(0, 10),
        )
        tk.Label(
            inner, text=title, font=(self.font_ui, 11, "bold"), fg=C["ink"], bg=C["surface"]
        ).pack(anchor="w")
        wrap = tk.Frame(inner, bg=C["surface"], height=240)
        wrap.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        wrap.pack_propagate(False)
        tree = ttk.Treeview(
            wrap,
            columns=columns,
            show="headings",
            style="Inventory.Treeview",
            selectmode="browse",
            height=height,
        )
        for key, heading, width in headings:
            tree.heading(key, text=heading, anchor="w")
            tree.column(key, width=width, minwidth=48, anchor="w", stretch=True)
        self._wire_tree_scroll(wrap, tree, horizontal=True)
        return tree

    def _parse_dash_date(self) -> str:
        raw = self.dash_date.get().strip()
        if not raw:
            raw = date.today().isoformat()
            self.dash_date.set(raw)
        try:
            parsed = datetime.strptime(raw[:10], "%Y-%m-%d").date()
        except ValueError as exc:
            raise InventoryError("Date must be YYYY-MM-DD.") from exc
        iso = parsed.isoformat()
        self.dash_date.set(iso)
        return iso

    def _set_dash_period(self, period: str) -> None:
        if period == "all":
            self.dash_period.set("all")
        else:
            self.dash_period.set("today")
            self.dash_date.set(date.today().isoformat())
        self._refresh_dash_period_chrome()
        self._reload_dashboard()

    def _apply_dash_date(self) -> None:
        try:
            self._parse_dash_date()
        except InventoryError as exc:
            self.status_var.set(str(exc))
            play_error_sound(self)
            return
        self.dash_period.set("day")
        self._refresh_dash_period_chrome()
        self._reload_dashboard()

    def _shift_dash_date(self, delta: int) -> None:
        try:
            current = datetime.strptime(self._parse_dash_date(), "%Y-%m-%d").date()
        except InventoryError:
            current = date.today()
        self.dash_date.set((current + timedelta(days=delta)).isoformat())
        self.dash_period.set("day")
        self._refresh_dash_period_chrome()
        self._reload_dashboard()

    def _refresh_dash_period_chrome(self) -> None:
        current = self.dash_period.get()
        if current == "all":
            self.dash_period_label.set("All time")
        elif current == "day":
            self.dash_period_label.set(f"Date · {self.dash_date.get().strip()[:10]}")
        else:
            self.dash_period_label.set(f"Today · {date.today().isoformat()}")
        for key, btn in getattr(self, "_dash_period_btns", {}).items():
            active = current == key
            btn.configure(
                bg=C["blue_soft"] if active else C["bg"],
                fg=C["blue"] if active else C["muted"],
                highlightbackground=C["blue"] if active else C["line"],
            )
        # Emphasize the date field when a custom day is selected
        if hasattr(self, "dash_date_entry"):
            accent = C["blue"] if current == "day" else C["line"]
            self.dash_date_entry.configure(highlightbackground=accent, highlightcolor=C["blue"])

    def _build_move_page(self, parent: tk.Misc, kind: str) -> tk.Frame:
        page = tk.Frame(parent, bg=C["bg"])

        guide, guide_i = self._card(page)
        guide.pack(fill=tk.X, pady=(0, 10))
        self._section_head(
            guide_i,
            "Receive stock" if kind == "In" else "Remove stock",
        )
        tk.Label(
            guide_i,
            text=(
                "Scan a Sys SKU, confirm quantity, then enter the invoice number."
                if kind == "In"
                else "Scan a Sys SKU, confirm quantity, then pick a reason. Oversell plays an error sound."
            ),
            font=(self.font_ui, 10),
            fg=C["muted"],
            bg=C["surface"],
            wraplength=720,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(6, 0))

        strip = self._filter_strip(guide_i)
        # Filter strip uses surface_2 — keep children matching
        strip_bg = C["surface_2"]
        left = tk.Frame(strip, bg=strip_bg)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tk.Label(
            left,
            text="DEFAULT QTY",
            font=(self.font_ui, 8, "bold"),
            fg=C["muted"],
            bg=strip_bg,
        ).pack(anchor="center")
        qty_row = tk.Frame(left, bg=strip_bg)
        qty_row.pack(anchor="center", pady=(8, 0))
        qty_entry = self._qty_stepper(
            qty_row, self.qty_var, trough=strip_bg
        )
        if kind == "In":
            self.qty_spin_in = qty_entry
        else:
            self.qty_spin_out = qty_entry
        tk.Label(
            left,
            text="Confirmed again after each scan",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=strip_bg,
        ).pack(anchor="center", pady=(8, 0))

        if kind == "Out":
            tk.Frame(strip, bg=C["line"], width=1).pack(side=tk.LEFT, fill=tk.Y, padx=14, pady=2)
            reason_col = tk.Frame(strip, bg=strip_bg)
            reason_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            tk.Label(
                reason_col,
                text="PREFERRED REASON",
                font=(self.font_ui, 8, "bold"),
                fg=C["muted"],
                bg=strip_bg,
            ).pack(anchor="center")
            row = tk.Frame(reason_col, bg=strip_bg)
            row.pack(anchor="center", pady=(8, 0))
            for idx, label in enumerate(("Selling", "Workshop", "Garage"), start=1):
                btn = tk.Label(
                    row,
                    text=f"{idx}  {label}",
                    font=(self.font_ui, 10),
                    padx=12,
                    pady=8,
                    cursor="hand2",
                    bg=C["surface"],
                    fg=REASON_COLORS[label],
                    highlightthickness=1,
                    highlightbackground=C["line"],
                )
                btn.pack(side=tk.LEFT, padx=(0, 6))
                btn.bind("<Button-1>", lambda _e, v=label: self._set_reason(v))
                self._reason_buttons[label] = btn
            tk.Label(
                reason_col,
                text="Final choice is confirmed in the popup (1 / 2 / 3)",
                font=(self.font_ui, 9),
                fg=C["muted"],
                bg=strip_bg,
            ).pack(anchor="center", pady=(8, 0))

        result_card, result_inner = self._card(page)
        result_card.pack(fill=tk.BOTH, expand=True)
        self._section_head(result_inner, "Last scan result")
        panel = self._make_scroll_panel(result_inner, anim_key=f"result_{kind.lower()}")
        panel["shell"].pack(fill=tk.BOTH, expand=True, pady=(10, 0))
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
        head = self._section_head(left_i, "Stock list")
        add_btn = self._mini_chip(head, "Add SKU", self._prompt_add_sku, primary=True)
        add_btn.pack_forget()
        add_btn.pack(side=tk.RIGHT, padx=(0, 4))
        self._attach_export_dropdown(head)

        strip = self._filter_strip(left_i)
        search_col = tk.Frame(strip, bg=C["bg"])
        search_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            search_col,
            text="Search",
            font=(self.font_ui, 8),
            fg=C["muted"],
            bg=C["bg"],
        ).pack(anchor="w")
        self.filter_entry = tk.Entry(
            search_col,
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
        self.filter_entry.pack(fill=tk.X, pady=(4, 0), ipady=6)
        tk.Label(
            search_col,
            text="Sys SKU, SKU, description, location, or type",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["bg"],
        ).pack(anchor="w", pady=(4, 0))

        self.location_banner = tk.StringVar(value="")
        tk.Label(
            left_i,
            textvariable=self.location_banner,
            font=(self.font_ui, 10, "bold"),
            fg=C["blue"],
            bg=C["surface"],
            anchor="w",
        ).pack(fill=tk.X, pady=(10, 6))

        cols = ("sys_sku", "sku", "description", "qty", "min", "alert", "location", "type", "cost", "price")
        tree_wrap = tk.Frame(left_i, bg=C["surface"])
        self.tree = ttk.Treeview(
            tree_wrap, columns=cols, show="headings", style="Inventory.Treeview", selectmode="browse"
        )
        headings = {
            "sys_sku": ("Sys SKU", 70),
            "sku": ("SKU 1", 110),
            "description": ("Description", 180),
            "qty": ("Qty", 48),
            "min": ("Min", 44),
            "alert": ("Alert", 70),
            "location": ("Location", 80),
            "type": ("Type", 80),
            "cost": ("Cost", 60),
            "price": ("Selling", 70),
        }
        for key, (title, width) in headings.items():
            self.tree.heading(key, text=title, anchor="w")
            self.tree.column(key, width=width, minwidth=40, anchor="w", stretch=True)
        self._wire_tree_scroll(tree_wrap, self.tree, horizontal=True).pack(
            fill=tk.BOTH, expand=True
        )
        self.tree.tag_configure("odd", background=C["surface"])
        self.tree.tag_configure("even", background=C["row_alt"])
        self.tree.tag_configure("zero", foreground=C["err"])
        self.tree.tag_configure("below_min", foreground=C["err"])
        self.tree.tag_configure("near", foreground=C["workshop"])
        self.tree.tag_configure("low", foreground=C["err"])

        right, right_i = self._card(page)
        right.grid(row=0, column=1, sticky="nsew")
        right_i.rowconfigure(1, weight=1)
        self._section_head(right_i, "Item details")
        self._detail_panel = self._make_scroll_panel(right_i, anim_key="detail")
        self._detail_panel["shell"].pack(fill=tk.BOTH, expand=True, pady=(10, 12))
        self._detail_panel["shell"].configure(height=200)
        self._detail_panel["shell"].pack_propagate(False)

        self._section_head(right_i, "Movement history")
        hcols = ("timestamp", "dir", "reason", "qty", "invoice")
        hist_wrap = tk.Frame(right_i, bg=C["surface"])
        self.hist_tree = ttk.Treeview(
            hist_wrap,
            columns=hcols,
            show="headings",
            style="Inventory.Treeview",
            selectmode="browse",
            height=8,
        )
        for key, title, width in (
            ("timestamp", "When", 120),
            ("dir", "Dir", 40),
            ("reason", "Reason", 80),
            ("qty", "Qty", 40),
            ("invoice", "Invoice", 80),
        ):
            self.hist_tree.heading(key, text=title, anchor="w")
            self.hist_tree.column(key, width=width, minwidth=36, anchor="w", stretch=True)
        self._wire_tree_scroll(hist_wrap, self.hist_tree, horizontal=True).pack(
            fill=tk.BOTH, expand=True, pady=(8, 0)
        )
        return page

    def _build_reports(self, parent: tk.Misc) -> tk.Frame:
        page = tk.Frame(parent, bg=C["bg"])

        bar, bar_i = self._card(page)
        bar.pack(fill=tk.X, pady=(0, 10))
        head = self._section_head(bar_i, "Daily stock movements", status_var=self.report_summary_var)
        self._text_action(head, "Refresh", self._reload_reports)
        self._attach_export_dropdown(head)

        strip = self._filter_strip(bar_i)
        date_col = tk.Frame(strip, bg=C["bg"])
        date_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(date_col, text="Date", font=(self.font_ui, 8), fg=C["muted"], bg=C["bg"]).pack(
            anchor="w"
        )
        date_row = tk.Frame(date_col, bg=C["bg"])
        date_row.pack(anchor="w", pady=(4, 0))
        self._mini_chip(date_row, "←", lambda: self._report_shift_day(-1))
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
            justify="center",
        )
        self.report_date_entry.pack(side=tk.LEFT, padx=(0, 6), ipady=5)
        self.report_date_entry.bind("<Return>", lambda _e: self._reload_reports())
        self._mini_chip(date_row, "→", lambda: self._report_shift_day(1))
        self._mini_chip(date_row, "Today", self._report_today, primary=True)
        self._mini_chip(date_row, "Go", self._reload_reports, primary=True)

        # Soft KPI strip inside the same overview card
        totals = tk.Frame(bar_i, bg=C["surface"])
        totals.pack(fill=tk.X, pady=(14, 0))
        self._report_stat_vars = {
            "in_qty": tk.StringVar(value="—"),
            "out_qty": tk.StringVar(value="—"),
            "net": tk.StringVar(value="—"),
            "events": tk.StringVar(value="—"),
            "reasons": tk.StringVar(value="—"),
        }
        self.report_stats = totals
        for i, (label, key, color) in enumerate(
            (
                ("Received (IN)", "in_qty", C["ok"]),
                ("Removed (OUT)", "out_qty", C["err"]),
                ("Net", "net", C["blue"]),
                ("Events", "events", C["ink"]),
            )
        ):
            self._soft_kpi(totals, label=label, var=self._report_stat_vars[key], color=color, column=i)

        reason_card, reason_i = self._card(page)
        reason_card.pack(fill=tk.X, pady=(0, 10))
        self._section_head(reason_i, "By reason")
        tk.Label(
            reason_i,
            textvariable=self._report_stat_vars["reasons"],
            font=(self.font_ui, 11),
            fg=C["ink"],
            bg=C["surface"],
            anchor="w",
            justify="left",
            wraplength=900,
        ).pack(anchor="w", pady=(8, 0))

        table_card, table_i = self._card(page)
        table_card.pack(fill=tk.BOTH, expand=True)
        self._section_head(table_i, "Movements that day")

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
            "supplier",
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
            "supplier": 110,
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
            "supplier": "Supplier",
        }
        for key in cols:
            self.report_tree.heading(key, text=titles[key], anchor="w")
            self.report_tree.column(key, width=widths[key], minwidth=40, anchor="w", stretch=True)
        self._wire_tree_scroll(wrap, self.report_tree, horizontal=True).pack(
            fill=tk.BOTH, expand=True, pady=(10, 0)
        )
        self.report_tree.tag_configure("odd", background=C["surface"])
        self.report_tree.tag_configure("even", background=C["row_alt"])
        self.report_tree.tag_configure("in", foreground=C["ok"])
        self.report_tree.tag_configure("out", foreground=C["err"])
        return page

    def _build_trends(self, parent: tk.Misc) -> tk.Frame:
        page = tk.Frame(parent, bg=C["bg"])

        top, top_i = self._card(page)
        top.pack(fill=tk.X, pady=(0, 10))
        head = self._section_head(top_i, "Next month outlook", status_var=self.trend_status_var)
        self._text_action(head, "Export Excel…", self._export_trends)
        self._text_action(head, "Refresh", self._reload_trends)
        tk.Label(
            top_i,
            textvariable=self.trend_basis_var,
            font=(self.font_ui, 10),
            fg=C["muted"],
            bg=C["surface"],
            anchor="w",
        ).pack(fill=tk.X, pady=(8, 0))

        kpi_row = tk.Frame(top_i, bg=C["surface"])
        kpi_row.pack(fill=tk.X, pady=(12, 0))
        self._trend_kpi_vars = {
            "in": tk.StringVar(value="—"),
            "out": tk.StringVar(value="—"),
            "net": tk.StringVar(value="—"),
        }
        for i, (label, key, color) in enumerate(
            (
                ("Predicted IN", "in", C["ok"]),
                ("Predicted OUT", "out", C["err"]),
                ("Predicted net", "net", C["ink"]),
            )
        ):
            cell = tk.Frame(kpi_row, bg=C["bg"], padx=12, pady=10)
            cell.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0 if i == 0 else 8, 0))
            tk.Label(cell, text=label, font=(self.font_ui, 9), fg=C["muted"], bg=C["bg"]).pack(
                anchor="w"
            )
            tk.Label(
                cell,
                textvariable=self._trend_kpi_vars[key],
                font=(self.font_display, 22, "bold"),
                fg=color,
                bg=C["bg"],
            ).pack(anchor="w", pady=(4, 0))

        self.trend_message_var = tk.StringVar(value="")
        tk.Label(
            top_i,
            textvariable=self.trend_message_var,
            font=(self.font_ui, 11),
            fg=C["workshop"],
            bg=C["surface"],
            wraplength=900,
            justify="left",
            anchor="w",
        ).pack(fill=tk.X, pady=(10, 0))

        hist_card, hist_i = self._card(page)
        hist_card.pack(fill=tk.X, pady=(0, 10))
        self._section_head(hist_i, "Monthly history")
        hcols = ("month", "in_qty", "out_qty", "net", "in_events", "out_events", "in_bar", "out_bar")
        hist_wrap = tk.Frame(hist_i, bg=C["surface"])
        self.trend_hist_tree = ttk.Treeview(
            hist_wrap,
            columns=hcols,
            show="headings",
            style="Inventory.Treeview",
            selectmode="browse",
            height=6,
        )
        hwidths = {
            "month": 90,
            "in_qty": 70,
            "out_qty": 70,
            "net": 70,
            "in_events": 80,
            "out_events": 90,
            "in_bar": 140,
            "out_bar": 140,
        }
        htitles = {
            "month": "Month",
            "in_qty": "IN",
            "out_qty": "OUT",
            "net": "Net",
            "in_events": "IN events",
            "out_events": "OUT events",
            "in_bar": "IN trend",
            "out_bar": "OUT trend",
        }
        for key in hcols:
            self.trend_hist_tree.heading(key, text=htitles[key], anchor="w")
            self.trend_hist_tree.column(
                key, width=hwidths[key], minwidth=40, anchor="w", stretch=True
            )
        self._wire_tree_scroll(hist_wrap, self.trend_hist_tree, horizontal=True).pack(
            fill=tk.X, expand=True, pady=(10, 0)
        )
        self.trend_hist_tree.tag_configure("odd", background=C["surface"])
        self.trend_hist_tree.tag_configure("even", background=C["row_alt"])

        sku_card, sku_i = self._card(page)
        sku_card.pack(fill=tk.BOTH, expand=True)
        self.trend_sku_count_var = tk.StringVar(value="")
        self._section_head(sku_i, "SKU outlook", status_var=self.trend_sku_count_var)
        strip = self._filter_strip(sku_i)
        search_col = tk.Frame(strip, bg=C["bg"])
        search_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            search_col, text="Search", font=(self.font_ui, 8), fg=C["muted"], bg=C["bg"]
        ).pack(anchor="w")
        self.trend_filter_entry = tk.Entry(
            search_col,
            textvariable=self.trend_filter,
            font=(self.font_ui, 11),
            bg=C["surface"],
            fg=C["ink"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=C["line"],
            highlightcolor=C["blue"],
            insertbackground=C["blue"],
        )
        self.trend_filter_entry.pack(fill=tk.X, pady=(4, 0), ipady=6)
        tk.Label(
            search_col,
            text="SKU, description, or risk (high / watch / ok)",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["bg"],
        ).pack(anchor="w", pady=(4, 0))

        scols = (
            "sys_sku",
            "sku",
            "description",
            "on_hand",
            "avg_out",
            "pred_out",
            "cover",
            "risk",
        )
        sku_wrap = tk.Frame(sku_i, bg=C["surface"])
        self.trend_sku_tree = ttk.Treeview(
            sku_wrap,
            columns=scols,
            show="headings",
            style="Inventory.Treeview",
            selectmode="browse",
        )
        swidths = {
            "sys_sku": 70,
            "sku": 110,
            "description": 220,
            "on_hand": 70,
            "avg_out": 90,
            "pred_out": 100,
            "cover": 80,
            "risk": 70,
        }
        stitles = {
            "sys_sku": "Sys SKU",
            "sku": "SKU",
            "description": "Description",
            "on_hand": "On hand",
            "avg_out": "Avg OUT/mo",
            "pred_out": "Pred OUT",
            "cover": "Months cover",
            "risk": "Risk",
        }
        for key in scols:
            self.trend_sku_tree.heading(key, text=stitles[key], anchor="w")
            self.trend_sku_tree.column(
                key, width=swidths[key], minwidth=40, anchor="w", stretch=True
            )
        self._wire_tree_scroll(sku_wrap, self.trend_sku_tree, horizontal=True).pack(
            fill=tk.BOTH, expand=True, pady=(12, 0)
        )
        self.trend_sku_tree.tag_configure("odd", background=C["surface"])
        self.trend_sku_tree.tag_configure("even", background=C["row_alt"])
        self.trend_sku_tree.tag_configure("high", foreground=C["err"])
        self.trend_sku_tree.tag_configure("watch", foreground=C["workshop"])
        self.trend_sku_tree.tag_configure("ok", foreground=C["ok"])
        return page

    def _build_audit(self, parent: tk.Misc) -> tk.Frame:
        page = tk.Frame(parent, bg=C["bg"])
        card, inner = self._card(page)
        card.pack(fill=tk.BOTH, expand=True)
        self.audit_count_var = tk.StringVar(value="")
        head = self._section_head(inner, "Audit log", status_var=self.audit_count_var)
        self._text_action(head, "Refresh", self._reload_audit)

        strip = self._filter_strip(inner)
        search_col = tk.Frame(strip, bg=C["bg"])
        search_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            search_col, text="Search", font=(self.font_ui, 8), fg=C["muted"], bg=C["bg"]
        ).pack(anchor="w")
        self.audit_filter_entry = tk.Entry(
            search_col,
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
        self.audit_filter_entry.pack(fill=tk.X, pady=(4, 0), ipady=6)
        tk.Label(
            search_col,
            text="SKU, reason, invoice, supplier, or location",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["bg"],
        ).pack(anchor="w", pady=(4, 0))

        cols = (
            "timestamp",
            "sku",
            "direction",
            "reason",
            "qty",
            "before",
            "after",
            "location",
            "invoice",
            "supplier",
        )
        audit_wrap = tk.Frame(inner, bg=C["surface"])
        self.audit_tree = ttk.Treeview(
            audit_wrap, columns=cols, show="headings", style="Inventory.Treeview", selectmode="browse"
        )
        widths = {
            "timestamp": 140,
            "sku": 110,
            "direction": 50,
            "reason": 90,
            "qty": 50,
            "before": 60,
            "after": 60,
            "location": 80,
            "invoice": 90,
            "supplier": 110,
        }
        titles = {
            "timestamp": "When",
            "sku": "SKU",
            "direction": "Dir",
            "reason": "Reason",
            "qty": "Qty",
            "before": "Before",
            "after": "After",
            "location": "Location",
            "invoice": "Invoice",
            "supplier": "Supplier",
        }
        for key in cols:
            self.audit_tree.heading(key, text=titles[key], anchor="w")
            self.audit_tree.column(key, width=widths[key], minwidth=40, anchor="w", stretch=True)
        self._wire_tree_scroll(audit_wrap, self.audit_tree, horizontal=True).pack(
            fill=tk.BOTH, expand=True, pady=(12, 0)
        )
        self.audit_tree.tag_configure("odd", background=C["surface"])
        self.audit_tree.tag_configure("even", background=C["row_alt"])
        self.audit_tree.tag_configure("in", foreground=C["ok"])
        self.audit_tree.tag_configure("out", foreground=C["err"])
        return page

    def _build_invoices(self, parent: tk.Misc) -> tk.Frame:
        page = tk.Frame(parent, bg=C["bg"])
        page.columnconfigure(0, weight=3)
        page.columnconfigure(1, weight=2)
        page.rowconfigure(0, weight=1)

        left, left_i = self._card(page)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        self.invoice_count_var = tk.StringVar(value="")
        head = self._section_head(left_i, "Invoices", status_var=self.invoice_count_var)
        self._text_action(head, "Template…", self._export_invoice_template)
        self._text_action(head, "Import…", self._import_invoices)
        self._text_action(head, "Refresh", self._reload_invoices)

        strip = self._filter_strip(left_i)
        search_col = tk.Frame(strip, bg=C["bg"])
        search_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            search_col, text="Search", font=(self.font_ui, 8), fg=C["muted"], bg=C["bg"]
        ).pack(anchor="w")
        self.invoice_filter_entry = tk.Entry(
            search_col,
            textvariable=self.invoice_filter,
            font=(self.font_ui, 11),
            bg=C["surface"],
            fg=C["ink"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=C["line"],
            highlightcolor=C["blue"],
            insertbackground=C["blue"],
        )
        self.invoice_filter_entry.pack(fill=tk.X, pady=(4, 0), ipady=6)
        tk.Label(
            search_col,
            text="Invoice no, supplier, date, or notes",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["bg"],
        ).pack(anchor="w", pady=(4, 0))

        cols = ("invoice", "supplier", "date", "notes", "attach", "receives")
        inv_wrap = tk.Frame(left_i, bg=C["surface"])
        self.invoice_tree = ttk.Treeview(
            inv_wrap,
            columns=cols,
            show="headings",
            style="Inventory.Treeview",
            selectmode="browse",
        )
        widths = {
            "invoice": 110,
            "supplier": 140,
            "date": 100,
            "notes": 180,
            "attach": 120,
            "receives": 70,
        }
        titles = {
            "invoice": "Invoice No",
            "supplier": "Supplier",
            "date": "Date",
            "notes": "Notes",
            "attach": "Attachment",
            "receives": "Receives",
        }
        for key in cols:
            self.invoice_tree.heading(key, text=titles[key], anchor="w")
            self.invoice_tree.column(
                key, width=widths[key], minwidth=40, anchor="w", stretch=True
            )
        self._wire_tree_scroll(inv_wrap, self.invoice_tree, horizontal=True).pack(
            fill=tk.BOTH, expand=True, pady=(12, 0)
        )
        self.invoice_tree.tag_configure("odd", background=C["surface"])
        self.invoice_tree.tag_configure("even", background=C["row_alt"])
        self.invoice_tree.bind("<<TreeviewSelect>>", lambda _e: self._on_invoice_select())

        right, right_i = self._card(page)
        right.grid(row=0, column=1, sticky="nsew")
        self._section_head(right_i, "Invoice details")
        tk.Label(
            right_i,
            textvariable=self.invoice_detail_var,
            font=(self.font_ui, 11),
            fg=C["ink"],
            bg=C["surface"],
            justify="left",
            anchor="nw",
            wraplength=320,
        ).pack(fill=tk.BOTH, expand=True, pady=(10, 12))
        actions = tk.Frame(right_i, bg=C["surface"])
        actions.pack(fill=tk.X, pady=(0, 4))
        self._secondary_btn(actions, "Open attachment", self._open_selected_invoice_attachment).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        self._secondary_btn(
            actions, "Attach / replace…", self._attach_selected_invoice_file
        ).pack(side=tk.LEFT)
        return page

    def _build_settings(self, parent: tk.Misc) -> tk.Frame:
        page = tk.Frame(parent, bg=C["bg"])
        about, about_i = self._card(page)
        about.pack(fill=tk.X, pady=(0, 10))
        self._section_head(about_i, APP_TITLE)
        about_line = (
            f"{self.brand.license_note} Barcode warehouse inventory with encrypted local storage."
            if self.brand.license_note
            else "Barcode warehouse inventory with encrypted local storage."
        )
        tk.Label(
            about_i,
            text=about_line,
            font=(self.font_ui, 10),
            fg=C["muted"],
            bg=C["surface"],
            wraplength=720,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(6, 0))
        # Creator credit — Cthulu open-source build only
        if self.brand.id == "cthulu" and (self.brand.creator or self.brand.credits):
            tk.Label(
                about_i,
                text=self.brand.credits or f"Created by {self.brand.creator}",
                font=(self.font_ui, 11),
                fg=C["blue_glow"] if "blue_glow" in C else C["blue"],
                bg=C["surface"],
                wraplength=720,
                justify="left",
                anchor="w",
            ).pack(anchor="w", pady=(10, 0))
        tk.Label(
            about_i,
            text=f"Brand profile · {self.brand.id}  ·  vault {data_dir()}",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
            wraplength=720,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(4, 0))

        card, inner = self._card(page)
        card.pack(fill=tk.X)
        self._section_head(inner, "Encrypted database")
        path_box = tk.Frame(inner, bg=C["bg"], padx=12, pady=10)
        path_box.pack(fill=tk.X, pady=(10, 0))
        tk.Label(
            path_box,
            text="Database path",
            font=(self.font_ui, 8),
            fg=C["muted"],
            bg=C["bg"],
        ).pack(anchor="w")
        tk.Label(
            path_box,
            textvariable=self.db_path_var,
            font=(self.font_mono, 10),
            fg=C["ink"],
            bg=C["bg"],
            wraplength=720,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(4, 0))
        tk.Label(
            inner,
            text=f"Data is AES-GCM encrypted at rest and only readable through {APP_SHORT} on this machine.",
            font=(self.font_ui, 10),
            fg=C["ink"],
            bg=C["surface"],
            wraplength=720,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(12, 0))

        actions = self._filter_strip(inner)
        strip_bg = C["surface_2"]
        tk.Label(
            actions,
            text="MAINTENANCE",
            font=(self.font_ui, 8, "bold"),
            fg=C["muted"],
            bg=strip_bg,
        ).pack(anchor="w")
        row = tk.Frame(actions, bg=strip_bg)
        row.pack(anchor="w", pady=(6, 0))
        # Sync is the safe default — always pick the workbook; re-import is destructive
        self._primary_btn(row, "Sync from workbook…", self._sync_sheet_master).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        self._secondary_btn(row, "Re-import workbook (wipe)…", self._reimport_seed).pack(
            side=tk.LEFT
        )
        tk.Label(
            actions,
            text="Sync: choose any Excel sheet to update selling price, min stock, descriptions, "
            "location, type, and cost — quantities and history stay.\n"
            "Re-import: choose a sheet, wipe the vault, and load it from scratch (asks before deleting).",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=strip_bg,
            wraplength=720,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(8, 0))
        return page

    def _primary_btn(self, parent, text: str, command) -> tk.Label:
        btn = tk.Label(
            parent,
            text=text,
            font=(self.font_ui, 12, "bold"),
            bg=C["blue"],
            fg="#FFFFFF",
            padx=20,
            pady=11,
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
            font=(self.font_ui, 12),
            bg=C["surface_2"],
            fg=C["ink"],
            padx=18,
            pady=10,
            cursor="hand2",
            highlightthickness=1,
            highlightbackground=C["line"],
        )
        btn.bind("<Button-1>", lambda _e: command())
        btn.bind(
            "<Enter>",
            lambda _e: btn.configure(
                highlightbackground=C["blue"], fg=C["blue"], bg=C["blue_soft"]
            ),
        )
        btn.bind(
            "<Leave>",
            lambda _e: btn.configure(
                highlightbackground=C["line"], fg=C["ink"], bg=C["surface_2"]
            ),
        )
        return btn

    # --- Events / navigation ---
    def _bind_events(self) -> None:
        self.scan_entry.bind("<Return>", self._on_scan)
        self.scan_entry.bind("<KP_Enter>", self._on_scan)
        self.table_filter.trace_add("write", lambda *_: self._apply_table_filter())
        self.audit_filter.trace_add("write", lambda *_: self._apply_audit_filter())
        self.invoice_filter.trace_add("write", lambda *_: self._apply_invoice_filter())
        self.trend_filter.trace_add("write", lambda *_: self._apply_trend_sku_filter())
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.bind("<Escape>", self._on_escape)
        self.bind("<Control-1>", lambda _e: self._set_mode("Dashboard"))
        self.bind("<Control-2>", lambda _e: self._set_mode("In"))
        self.bind("<Control-3>", lambda _e: self._set_mode("Out"))
        self.bind("<Control-4>", lambda _e: self._set_mode("Inventory"))
        self.bind("<Control-5>", lambda _e: self._set_mode("Reports"))
        self.bind("<Control-6>", lambda _e: self._set_mode("Trends"))
        self.bind("<Control-7>", lambda _e: self._set_mode("Audit"))
        self.bind("<Control-8>", lambda _e: self._set_mode("Invoices"))
        self.bind("<Control-9>", lambda _e: self._set_mode("Settings"))
        self.bind("<FocusIn>", lambda _e: self.after(40, self._refocus_if_needed))

    def _set_mode(self, value: str) -> None:
        self._page_switch_token += 1
        switch_token = self._page_switch_token
        load_token = self._show_page_loading(value)
        self.status_var.set(f"Opening {value}…")

        self.mode.set(value)
        self.page_title.set(value)
        subtitles = {
            "Dashboard": "Live warehouse overview · stock, moves, alerts",
            "In": "Receive stock · Sys SKU → qty → invoice",
            "Out": "Remove stock · Sys SKU → qty → reason",
            "Inventory": "Browse SKUs, locations, and item history",
            "Reports": "Daily movement totals and Excel export",
            "Trends": "Next-month outlook from recent movement history",
            "Audit": "Full movement log across the vault",
            "Invoices": "Supplier invoices, attachments, and Excel import",
            "Settings": "Vault path, seed sync, and product info",
        }
        self.page_subtitle.set(subtitles.get(value, "Auto Warehouse Inv System"))
        self._location_filter = None
        if hasattr(self, "location_banner"):
            self.location_banner.set("")
        self._refresh_nav()
        self._sync_scan_bar(value)
        for name, page in self._pages.items():
            page.pack_forget()
        page = self._pages[value]
        page.pack(fill=tk.BOTH, expand=True)
        self._animate_page_switch(page)

        def _finish_switch() -> None:
            if switch_token != self._page_switch_token:
                return
            self._loading_hint.set("Almost ready…")
            try:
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
                elif value == "Trends":
                    self._reload_trends()
                elif value == "Audit":
                    self.audit_filter.set("")
                    self._reload_audit()
                elif value == "Invoices":
                    self._reload_invoices()
                elif value == "Out":
                    self._refresh_reason_chrome()
                    self._show_result_message(
                        "Ready to scan out stock", hint="Scan Sys SKU → qty → reason"
                    )
                elif value == "In":
                    self._show_result_message(
                        "Ready to receive stock",
                        hint="Scan Sys SKU → qty → invoice details",
                    )
            finally:
                # Keep spinner visible briefly so the transition feels intentional
                self.after(220, lambda: self._hide_page_loading(load_token))
                self.after(260, self._focus_scan)

        # Let the overlay paint for a frame before heavy reload work
        self.after(30, _finish_switch)

    def _sync_scan_bar(self, mode: str | None = None) -> None:
        mode = mode or self.mode.get()
        if mode in ("Inventory", "Reports", "Trends", "Invoices"):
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

    def _lbl(
        self,
        parent,
        text,
        *,
        size=11,
        weight="normal",
        fg=C["ink"],
        wrap=0,
        bg: str | None = None,
        force_ar: bool = False,
    ) -> tk.Label:
        arabic = force_ar or contains_arabic(text)
        shown = arabic_ui_text(text) if arabic else (text or "")
        font_name = self.font_ar if arabic else self.font_ui
        # Tk "bold" often breaks Arabic glyph coverage — keep regular for Arabic
        ar_size = max(size, 12) if arabic else size
        font = (font_name, ar_size) if arabic else (font_name, size, weight)
        fill = bg if bg is not None else C["bg"]
        return tk.Label(
            parent,
            text=shown,
            font=font,
            fg=fg,
            bg=fill,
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
        level = stock_alert_level(result.item)
        if level == "zero":
            self._lbl(
                body,
                "Stock alert · ZERO on hand",
                size=11,
                weight="bold",
                fg=C["err"],
            ).pack(anchor="w", pady=(8, 0))
        elif level == "below_min":
            self._lbl(
                body,
                f"Stock alert · on hand {result.item.qty_on_hand} ≤ minimum {result.item.min_stock}",
                size=11,
                weight="bold",
                fg=C["err"],
            ).pack(anchor="w", pady=(8, 0))
        elif level == "near":
            self._lbl(
                body,
                f"Stock watch · within +{NEAR_MIN_WITHIN} of minimum {result.item.min_stock}",
                size=11,
                weight="bold",
                fg=C["workshop"],
            ).pack(anchor="w", pady=(8, 0))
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
        level = stock_alert_level(item)
        badge = None
        tone = "blue"
        hint = None
        if level == "zero":
            badge = "Stock alert · ZERO on hand"
            tone = "err"
            hint = f"Minimum stock is {item.min_stock}. Receive stock before selling."
        elif level == "below_min":
            badge = "Stock alert · at or below minimum"
            tone = "err"
            hint = f"On hand {item.qty_on_hand} ≤ minimum {item.min_stock}."
        elif level == "near":
            badge = f"Stock watch · within +{NEAR_MIN_WITHIN} of minimum"
            tone = "warn"
            hint = f"On hand {item.qty_on_hand}, minimum {item.min_stock}."
        self._render_item(self._detail_panel, item, badge=badge, tone=tone, hint=hint)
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
        if item.description.strip():
            self._lbl(
                body, item.description, size=14, weight="bold", wrap=360
            ).pack(anchor="w", pady=(6, 0))
        elif item.description_ar:
            ar_lbl = self._lbl(
                body, item.description_ar, size=15, weight="bold", wrap=360, force_ar=True
            )
            ar_lbl.pack(anchor="e", fill=tk.X, pady=(6, 0))
        else:
            self._lbl(body, "(no description)", size=14, weight="bold", wrap=360).pack(
                anchor="w", pady=(6, 0)
            )
        if item.description_ar and item.description.strip():
            ar_lbl = self._lbl(
                body, item.description_ar, size=13, fg=C["muted"], wrap=360, force_ar=True
            )
            ar_lbl.pack(anchor="e", fill=tk.X, pady=(4, 0))
        self._field_grid(body, item)
        if hint:
            self._lbl(body, hint, size=10, fg=C["muted"], wrap=360).pack(anchor="w", pady=(4, 0))
        self._finish_panel(panel)

    def _field_grid(self, parent: tk.Misc, item: Item) -> None:
        grid = tk.Frame(parent, bg=C["bg"])
        grid.pack(fill=tk.X, pady=(10, 0))
        level = stock_alert_level(item)
        if level == "zero":
            alert_text = "ZERO"
        elif level == "below_min":
            alert_text = "≤ MIN"
        elif level == "near":
            alert_text = f"NEAR (+{NEAR_MIN_WITHIN})"
        else:
            alert_text = "OK"
        fields = [
            ("On hand", str(item.qty_on_hand)),
            ("Min stock", str(item.min_stock)),
            ("Stock alert", alert_text),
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
            val_lbl = self._lbl(cell, value, size=12, weight="bold")
            val_lbl.pack(
                anchor="e" if contains_arabic(value) else "w",
                fill=tk.X if contains_arabic(value) else tk.NONE,
                pady=(2, 0),
            )

    def _load_item_history(self, sys_sku: str) -> None:
        self.hist_tree.delete(*self.hist_tree.get_children())
        if not self.store:
            return
        for mov in self.store.list_movements(sys_sku=sys_sku, limit=200):
            inv = mov.invoice_no or "—"
            if mov.supplier:
                inv = f"{inv} · {mov.supplier}"
            self.hist_tree.insert(
                "",
                tk.END,
                values=(mov.timestamp, mov.direction, mov.reason, mov.qty, inv),
            )

    # --- Data views ---
    def _reload_dashboard(self) -> None:
        if not self.store:
            return
        try:
            day = None
            period = self.dash_period.get()
            if period != "all":
                day = self._parse_dash_date()
            ov = self.store.dashboard_overview(period=period, day=day)
        except InventoryError as exc:
            self.status_var.set(f"Dashboard failed · {exc}")
            play_error_sound(self)
            return
        s = ov.stats
        self._dash_vars["items"].set(f"{s.item_count:,}")
        self._dash_vars["qty"].set(f"{s.total_qty:,}")
        self._dash_vars["value"].set(f"{s.inventory_value:,.2f}")
        self._dash_vars["sell_value"].set(f"{ov.inventory_sell_value:,.2f}")
        self._dash_vars["low"].set(f"{ov.zero_count + ov.below_min_count:,}")
        self._dash_vars["alerts"].set(f"{len(ov.stock_alerts):,}")
        self._dash_vars["locs"].set(f"{s.location_count:,}")
        self._dash_vars["movs"].set(f"{s.movement_count:,}")
        self._dash_vars["in_qty"].set(f"{ov.in_qty:,}")
        self._dash_vars["out_qty"].set(f"{ov.out_qty:,}")
        self._dash_vars["net"].set(f"{ov.in_qty - ov.out_qty:,}")
        self._dash_vars["events"].set(f"{ov.in_count + ov.out_count:,}")
        if ov.period == "all":
            self.dash_period_label.set("All time")
        elif ov.period == "day":
            self.dash_period.set("day")
            self.dash_date.set(ov.day)
            self.dash_period_label.set(f"Date · {ov.day}")
        else:
            self.dash_period.set("today")
            self.dash_date.set(ov.day)
            self.dash_period_label.set(f"Today · {ov.day}")
        self._refresh_dash_period_chrome()
        self.dash_alert_summary.set(
            f"{ov.zero_count} zero · {ov.below_min_count} ≤ min · "
            f"{ov.near_min_count} near (+{NEAR_MIN_WITHIN})"
        )

        self.dash_reason_tree.delete(*self.dash_reason_tree.get_children())
        for r in ov.reasons:
            self.dash_reason_tree.insert(
                "",
                tk.END,
                values=(r.reason, r.direction, r.qty, r.events),
            )
        if not ov.reasons:
            self.dash_reason_tree.insert("", tk.END, values=("No movements", "", "", ""))

        self.dash_loc_move_tree.delete(*self.dash_loc_move_tree.get_children())
        for loc in ov.locations_moved:
            label = (
                arabic_ui_text(loc.location)
                if contains_arabic(loc.location)
                else loc.location
            )
            self.dash_loc_move_tree.insert(
                "",
                tk.END,
                values=(label, loc.in_qty, loc.out_qty, loc.events),
            )
        if not ov.locations_moved:
            self.dash_loc_move_tree.insert("", tk.END, values=("No movements", "", "", ""))

        self.dash_loc_stock_tree.delete(*self.dash_loc_stock_tree.get_children())
        for loc in ov.locations_stock:
            label = (
                arabic_ui_text(loc.location)
                if contains_arabic(loc.location)
                else loc.location
            )
            self.dash_loc_stock_tree.insert(
                "",
                tk.END,
                values=(label, loc.sku_count, loc.qty),
            )

        level_labels = {
            "zero": "ZERO",
            "below_min": "≤ MIN",
            "near": f"NEAR +{NEAR_MIN_WITHIN}",
        }
        self.dash_alert_tree.delete(*self.dash_alert_tree.get_children())
        for alert in ov.stock_alerts:
            item = alert.item
            desc = item.description.strip() or arabic_ui_text(item.description_ar)
            loc = arabic_ui_text(item.location) if contains_arabic(item.location) else item.location
            gap = alert.gap
            gap_text = f"{gap:+d}" if gap != 0 else "0"
            self.dash_alert_tree.insert(
                "",
                tk.END,
                iid=item.sys_sku,
                values=(
                    level_labels.get(alert.level, alert.level),
                    item.sys_sku,
                    item.sku,
                    desc,
                    item.qty_on_hand,
                    item.min_stock,
                    gap_text,
                    f"{item.selling_price:g}",
                    loc or "—",
                ),
                tags=(alert.level,),
            )
        if not ov.stock_alerts:
            self.dash_alert_tree.insert(
                "", tk.END, values=("All clear", "", "", "No zero / low / near-min SKUs", "", "", "", "", "")
            )

        self.dash_recent_tree.delete(*self.dash_recent_tree.get_children())
        for m in ov.recent:
            loc = arabic_ui_text(m.location) if contains_arabic(m.location) else m.location
            self.dash_recent_tree.insert(
                "",
                tk.END,
                values=(m.timestamp, m.sys_sku, m.sku, m.direction, m.reason, m.qty, loc),
            )
        self._refresh_dash_trend_summary()
        alert_bit = (
            f" · alerts {len(ov.stock_alerts)}"
            if ov.stock_alerts
            else " · stock OK"
        )
        self.status_var.set(
            f"Dashboard · {self.dash_period_label.get()} · "
            f"IN {ov.in_qty} / OUT {ov.out_qty}{alert_bit}"
        )

    def _on_dash_alert_open(self, _event=None) -> None:
        selected = self.dash_alert_tree.selection()
        if not selected or not self.store:
            return
        item = self.store.get_by_sys_sku(selected[0])
        if not item:
            return
        self._set_mode("Inventory")
        self._select_item(item)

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
            level = stock_alert_level(item)
            if level:
                tags.append(level)
            if level == "zero":
                alert = "ZERO"
            elif level == "below_min":
                alert = "≤ MIN"
            elif level == "near":
                alert = f"NEAR +{NEAR_MIN_WITHIN}"
            else:
                alert = ""
            # Prefer English; fall back to shaped Arabic so Treeview stays readable
            if item.description.strip():
                desc = item.description.strip()
            elif item.description_ar:
                desc = arabic_ui_text(item.description_ar)
            else:
                desc = ""
            loc = arabic_ui_text(item.location) if contains_arabic(item.location) else (item.location or "")
            typ = arabic_ui_text(item.item_type) if contains_arabic(item.item_type) else (item.item_type or "")
            self.tree.insert(
                "",
                tk.END,
                iid=item.sys_sku,
                values=(
                    item.sys_sku,
                    item.sku,
                    desc,
                    item.qty_on_hand,
                    item.min_stock,
                    alert,
                    loc,
                    typ,
                    f"{item.cost:g}",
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

    # --- Trends ---
    def _bar_cells(self, value: int, peak: int, *, width: int = 12) -> str:
        if peak <= 0 or value <= 0:
            return ""
        filled = max(1, int(round((value / peak) * width)))
        return "█" * filled

    def _refresh_dash_trend_summary(self) -> None:
        if not self.store:
            self.dash_trend_var.set("Trends · warehouse not open")
            return
        try:
            forecast = self.store.trend_forecast()
        except InventoryError as exc:
            self.dash_trend_var.set(f"Trends · {exc}")
            return
        if not forecast.ready:
            self.dash_trend_var.set(
                "Trends · need 2 full months of movement history before a next-month forecast unlocks."
            )
            return
        months = ", ".join(forecast.months_used) if forecast.months_used else "—"
        self.dash_trend_var.set(
            f"Next month · IN ~{forecast.pred_in:g} · OUT ~{forecast.pred_out:g} · "
            f"Net ~{forecast.pred_net:g}  ·  based on {months}"
        )

    def _reload_trends(self) -> None:
        if not hasattr(self, "trend_hist_tree"):
            return
        if not self.store:
            self._trend_cache = None
            self._trend_sku_rows = []
            self.trend_status_var.set("Warehouse not open")
            self.trend_basis_var.set("")
            self.trend_message_var.set("")
            for key in self._trend_kpi_vars:
                self._trend_kpi_vars[key].set("—")
            self.trend_hist_tree.delete(*self.trend_hist_tree.get_children())
            self.trend_sku_tree.delete(*self.trend_sku_tree.get_children())
            return
        try:
            forecast = self.store.trend_forecast()
        except InventoryError as exc:
            self.status_var.set(f"Trends failed · {exc}")
            play_error_sound(self)
            return
        self._trend_cache = forecast
        self._trend_sku_rows = list(forecast.sku_rows)

        if forecast.ready:
            self.trend_status_var.set("Forecast ready")
            self.trend_basis_var.set(
                "Based on complete months: " + (", ".join(forecast.months_used) or "—")
            )
            self.trend_message_var.set("")
            self._trend_kpi_vars["in"].set(f"{forecast.pred_in:g}")
            self._trend_kpi_vars["out"].set(f"{forecast.pred_out:g}")
            net = forecast.pred_net
            self._trend_kpi_vars["net"].set(f"{net:+g}" if net else "0")
        else:
            self.trend_status_var.set("Not enough history")
            self.trend_basis_var.set(
                "Average of up to the last 3 complete months (needs ≥ 2)."
            )
            self.trend_message_var.set(forecast.message)
            self._trend_kpi_vars["in"].set("—")
            self._trend_kpi_vars["out"].set("—")
            self._trend_kpi_vars["net"].set("—")

        self.trend_hist_tree.delete(*self.trend_hist_tree.get_children())
        peak_in = max((m.in_qty for m in forecast.history), default=0)
        peak_out = max((m.out_qty for m in forecast.history), default=0)
        for idx, month in enumerate(forecast.history):
            parity = "even" if idx % 2 else "odd"
            self.trend_hist_tree.insert(
                "",
                tk.END,
                values=(
                    month.month,
                    month.in_qty,
                    month.out_qty,
                    month.net,
                    month.in_count,
                    month.out_count,
                    self._bar_cells(month.in_qty, peak_in),
                    self._bar_cells(month.out_qty, peak_out),
                ),
                tags=(parity,),
            )
        if not forecast.history:
            self.trend_hist_tree.insert(
                "",
                tk.END,
                values=("No monthly history yet", "", "", "", "", "", "", ""),
            )

        self._apply_trend_sku_filter()
        self._refresh_dash_trend_summary()
        if forecast.ready:
            self.status_var.set(
                f"Trends · next month IN ~{forecast.pred_in:g} / OUT ~{forecast.pred_out:g}"
            )
        else:
            self.status_var.set("Trends · waiting for 2 full months of history")

    def _apply_trend_sku_filter(self) -> None:
        if not hasattr(self, "trend_sku_tree"):
            return
        query = self.trend_filter.get().strip().lower()
        self.trend_sku_tree.delete(*self.trend_sku_tree.get_children())
        rows = self._trend_sku_rows
        if query:
            rows = [
                r
                for r in rows
                if query in r.sys_sku.lower()
                or query in r.sku.lower()
                or query in r.description.lower()
                or query in r.risk.lower()
            ]
        for idx, row in enumerate(rows):
            parity = "even" if idx % 2 else "odd"
            cover = f"{row.months_cover:g}" if row.months_cover is not None else "—"
            self.trend_sku_tree.insert(
                "",
                tk.END,
                iid=row.sys_sku,
                values=(
                    row.sys_sku,
                    row.sku,
                    row.description,
                    row.on_hand,
                    f"{row.avg_monthly_out:g}",
                    f"{row.pred_out_next_month:g}",
                    cover,
                    row.risk.upper(),
                ),
                tags=(parity, row.risk),
            )
        total = len(self._trend_sku_rows)
        shown = len(rows)
        if not self._trend_cache or not self._trend_cache.ready:
            self.trend_sku_count_var.set("Forecast locked until history is ready")
        elif total == 0:
            self.trend_sku_count_var.set("No OUT history on SKUs in the forecast window")
        elif shown == total:
            self.trend_sku_count_var.set(f"{total} SKU(s)")
        else:
            self.trend_sku_count_var.set(f"Showing {shown} of {total}")

    def _export_trends(self) -> None:
        if not self.store:
            return
        stamp = datetime.now().strftime("%Y-%m")
        path = filedialog.asksaveasfilename(
            title=f"{APP_TITLE} — export trends",
            defaultextension=".xlsx",
            filetypes=[("Excel workbooks", "*.xlsx"), ("All files", "*.*")],
            initialfile=f"Synergy-trends-{stamp}.xlsx",
            initialdir=str(Path.home() / "Downloads"),
            parent=self,
        )
        if not path:
            return
        try:
            out = self.store.export_trend_forecast(Path(path))
            self.status_var.set(f"Trends exported · {out.name}")
            messagebox.showinfo(APP_TITLE, f"Trends saved:\n{out}", parent=self)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"Export failed:\n{exc}", parent=self)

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
                    mov.supplier or "—",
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

    def _export_daily_report_from_context(self) -> None:
        """Daily export using the active page's date (dashboard / reports / today)."""
        if not self.store:
            return
        current = self.mode.get()
        try:
            if current == "Dashboard":
                period = self.dash_period.get()
                if period == "all":
                    day = date.today().isoformat()
                else:
                    day = self._parse_dash_date()
            elif current == "Reports":
                day = self._parse_report_date()
            else:
                day = date.today().isoformat()
        except InventoryError as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self)
            return
        self._export_daily_report(day=day)

    def _export_daily_report(self, day: str | None = None) -> None:
        if not self.store:
            return
        try:
            if day is None:
                day = self._parse_report_date()
            else:
                day = str(day).strip()[:10]
                datetime.strptime(day, "%Y-%m-%d")
        except (InventoryError, ValueError) as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self)
            return
        path = filedialog.asksaveasfilename(
            title=f"{APP_TITLE} — export daily report",
            defaultextension=".xlsx",
            filetypes=[("Excel workbooks", "*.xlsx"), ("All files", "*.*")],
            initialfile=f"Synergy-report-{day}.xlsx",
            initialdir=str(Path.home() / "Downloads"),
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

    def _export_inventory(self) -> None:
        """Save the full stock list to Excel (sync-compatible columns)."""
        if not self.store:
            return
        stamp = datetime.now().strftime("%Y-%m-%d")
        path = filedialog.asksaveasfilename(
            title=f"{APP_TITLE} — export inventory",
            defaultextension=".xlsx",
            filetypes=[("Excel workbooks", "*.xlsx"), ("All files", "*.*")],
            initialfile=f"Synergy-inventory-{stamp}.xlsx",
            initialdir=str(Path.home() / "Downloads"),
            parent=self,
        )
        if not path:
            return
        try:
            out = self.store.export_inventory(Path(path))
            n = self.store.item_count()
            self.status_var.set(f"Inventory exported · {n} SKU(s) · {out.name}")
            messagebox.showinfo(
                APP_TITLE,
                f"Exported {n} SKU(s) to:\n{out}\n\n"
                "Columns match the seed workbook, so you can Sync this file later.",
                parent=self,
            )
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
                or query in (m.supplier or "").lower()
            ]
        for idx, mov in enumerate(rows):
            parity = "even" if idx % 2 else "odd"
            direction_tag = "in" if mov.direction.upper() == "IN" else "out"
            self.audit_tree.insert(
                "",
                tk.END,
                iid=f"m{mov.row}",
                values=(
                    mov.timestamp,
                    mov.sku,
                    mov.direction,
                    mov.reason,
                    mov.qty,
                    mov.qty_before,
                    mov.qty_after,
                    mov.location,
                    mov.invoice_no or "—",
                    mov.supplier or "—",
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

    # --- Invoices ---
    def _reload_invoices(self) -> None:
        if not self.store:
            self._invoices_cache = []
        else:
            try:
                self._invoices_cache = self.store.list_invoices()
            except InventoryError as exc:
                self._invoices_cache = []
                self.status_var.set(f"Invoices load failed · {exc}")
        self._apply_invoice_filter()

    def _apply_invoice_filter(self) -> None:
        if not hasattr(self, "invoice_tree"):
            return
        query = self.invoice_filter.get().strip().lower()
        self.invoice_tree.delete(*self.invoice_tree.get_children())
        rows = self._invoices_cache
        if query:
            rows = [
                inv
                for inv in rows
                if query in inv.invoice_no.lower()
                or query in inv.supplier.lower()
                or query in inv.invoice_date.lower()
                or query in inv.notes.lower()
                or query in inv.attachment_name.lower()
            ]
        for idx, inv in enumerate(rows):
            parity = "even" if idx % 2 else "odd"
            notes = inv.notes.replace("\n", " ")
            if len(notes) > 60:
                notes = notes[:57] + "…"
            self.invoice_tree.insert(
                "",
                tk.END,
                iid=inv.invoice_no,
                values=(
                    inv.invoice_no,
                    inv.supplier or "—",
                    inv.invoice_date or "—",
                    notes or "—",
                    inv.attachment_name or "—",
                    inv.receive_count,
                ),
                tags=(parity,),
            )
        total = len(self._invoices_cache)
        shown = len(rows)
        if total == 0:
            self.invoice_count_var.set("No invoices yet")
        elif shown == total:
            self.invoice_count_var.set(f"{total} invoice(s)")
        else:
            self.invoice_count_var.set(f"Showing {shown} of {total}")
        if self._selected_invoice_no and self.invoice_tree.exists(self._selected_invoice_no):
            self.invoice_tree.selection_set(self._selected_invoice_no)
            self._show_invoice_detail(self._selected_invoice_no)
        elif shown:
            first = self.invoice_tree.get_children()[0]
            self.invoice_tree.selection_set(first)
            self._on_invoice_select()
        else:
            self._selected_invoice_no = None
            self.invoice_detail_var.set("Select an invoice to see details.")

    def _on_invoice_select(self) -> None:
        sel = self.invoice_tree.selection()
        if not sel:
            return
        self._show_invoice_detail(sel[0])

    def _show_invoice_detail(self, invoice_no: str) -> None:
        self._selected_invoice_no = invoice_no
        inv = None
        if self.store:
            inv = self.store.get_invoice(invoice_no)
        if inv is None:
            self.invoice_detail_var.set("Invoice not found.")
            return
        attach = inv.attachment_name or "None"
        path = self.store.invoice_attachment_path(invoice_no) if self.store else None
        path_line = str(path) if path else "(no file on disk)"
        self.invoice_detail_var.set(
            f"Invoice: {inv.invoice_no}\n"
            f"Supplier: {inv.supplier or '—'}\n"
            f"Date: {inv.invoice_date or '—'}\n"
            f"Receives linked: {inv.receive_count}\n"
            f"Attachment: {attach}\n"
            f"{path_line}\n\n"
            f"Notes:\n{inv.notes or '—'}"
        )

    def _selected_invoice(self) -> InvoiceRecord | None:
        if not self.store:
            return None
        sel = self.invoice_tree.selection()
        if not sel:
            messagebox.showinfo(APP_TITLE, "Select an invoice first.", parent=self)
            return None
        inv = self.store.get_invoice(sel[0])
        if inv is None:
            messagebox.showerror(APP_TITLE, "Invoice not found.", parent=self)
        return inv

    def _open_path(self, path: Path) -> None:
        try:
            if sys.platform == "win32":
                os.startfile(str(path))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"Could not open file:\n{exc}", parent=self)

    def _open_selected_invoice_attachment(self) -> None:
        inv = self._selected_invoice()
        if not inv or not self.store:
            return
        path = self.store.invoice_attachment_path(inv.invoice_no)
        if path is None:
            messagebox.showinfo(
                APP_TITLE,
                "This invoice has no attachment on disk.\nUse Attach / replace… to add one.",
                parent=self,
            )
            return
        self._open_path(path)

    def _attach_selected_invoice_file(self) -> None:
        inv = self._selected_invoice()
        if not inv or not self.store:
            return
        path = filedialog.askopenfilename(
            parent=self,
            title=f"{APP_TITLE} — attach / replace invoice file",
            filetypes=[
                ("Documents & images", "*.pdf *.png *.jpg *.jpeg *.webp *.tif *.tiff"),
                ("PDF", "*.pdf"),
                ("Images", "*.png *.jpg *.jpeg *.webp"),
                ("All files", "*.*"),
            ],
            initialdir=str(Path.home() / "Downloads"),
        )
        if not path:
            return
        try:
            updated = self.store.attach_invoice_file(inv.invoice_no, path)
            self.status_var.set(f"Attached {updated.attachment_name} · {updated.invoice_no}")
            self._reload_invoices()
            if self.invoice_tree.exists(updated.invoice_no):
                self.invoice_tree.selection_set(updated.invoice_no)
                self._show_invoice_detail(updated.invoice_no)
        except InventoryError as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self)

    def _import_invoices(self) -> None:
        if not self.store:
            return
        path = filedialog.askopenfilename(
            parent=self,
            title=f"{APP_TITLE} — import invoices",
            filetypes=[
                ("Excel / CSV", "*.xlsx *.csv"),
                ("Excel workbooks", "*.xlsx"),
                ("CSV", "*.csv"),
                ("All files", "*.*"),
            ],
            initialdir=str(Path.home() / "Downloads"),
        )
        if not path:
            return
        try:
            created, updated = self.store.import_invoices_workbook(Path(path))
            self._reload_invoices()
            self.status_var.set(
                f"Invoices import · created {created} · updated {updated}"
            )
            messagebox.showinfo(
                APP_TITLE,
                f"Imported invoice headers from:\n{path}\n\n"
                f"Created: {created}\nUpdated: {updated}\n\n"
                "Stock quantities were not changed.",
                parent=self,
            )
        except InventoryError as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"Import failed:\n{exc}", parent=self)

    def _export_invoice_template(self) -> None:
        if not self.store:
            return
        path = filedialog.asksaveasfilename(
            title=f"{APP_TITLE} — invoice import template",
            defaultextension=".xlsx",
            filetypes=[("Excel workbooks", "*.xlsx"), ("All files", "*.*")],
            initialfile="Synergy-invoices-template.xlsx",
            initialdir=str(Path.home() / "Downloads"),
            parent=self,
        )
        if not path:
            return
        try:
            out = self.store.export_invoices_template(Path(path))
            self.status_var.set(f"Invoice template saved · {out.name}")
            messagebox.showinfo(APP_TITLE, f"Template saved:\n{out}", parent=self)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"Template export failed:\n{exc}", parent=self)

    # --- Settings actions ---
    def _pick_workbook(self, *, title: str, initial: Path | None = None) -> Path | None:
        """Always let the user choose which Excel file to use."""
        initial_dir = str(Path.home() / "Downloads")
        initial_file = ""
        if initial and initial.exists():
            initial_dir = str(initial.parent)
            initial_file = initial.name
        elif DEFAULT_SEED.exists():
            initial_dir = str(DEFAULT_SEED.parent)
            initial_file = DEFAULT_SEED.name
        path = filedialog.askopenfilename(
            parent=self,
            title=title,
            filetypes=[("Excel workbooks", "*.xlsx"), ("All files", "*.*")],
            initialdir=initial_dir,
            initialfile=initial_file,
        )
        return Path(path) if path else None

    def _confirm_destructive_reimport(self) -> bool:
        """Warn when vault has data; offer Sync instead. Returns True to wipe+import."""
        if not self.store:
            return False
        count = self.store.item_count()
        if count <= 0:
            return True
        choice = messagebox.askyesnocancel(
            "Re-import will erase your warehouse",
            "This vault already has data.\n\n"
            f"Re-import will DELETE all {count} SKUs and clear every movement / invoice.\n"
            "Then it loads whatever workbook you pick from scratch.\n\n"
            "Prefer Sync from workbook — pick any sheet to update prices, minimum stock, "
            "and descriptions without deleting quantities or history.\n\n"
            "Yes = erase everything and re-import\n"
            "No = sync safely instead (choose a file)\n"
            "Cancel = do nothing",
            parent=self,
            icon=messagebox.WARNING,
        )
        if choice is True:
            return messagebox.askyesno(
                "Confirm wipe",
                "Last chance: erase all stock quantities and movement history?\n\n"
                "This cannot be undone.",
                parent=self,
                icon=messagebox.WARNING,
            )
        if choice is False:
            self._sync_sheet_master()
            return False
        return False

    def _reimport_seed(self) -> None:
        if not self._confirm_destructive_reimport():
            return
        seed = self._pick_workbook(
            title=f"{APP_TITLE} — choose workbook to re-import (wipes vault)",
            initial=DEFAULT_SEED if DEFAULT_SEED.exists() else None,
        )
        if seed is None:
            self.status_var.set("Re-import cancelled — no file chosen")
            return
        self._do_reimport(seed, already_confirmed=True)

    def _sync_sheet_master(self) -> None:
        """Safe sync — user always picks which workbook to pull master data from."""
        seed = self._pick_workbook(
            title=f"{APP_TITLE} — choose workbook to sync (keeps stock & history)",
            initial=DEFAULT_SEED if DEFAULT_SEED.exists() else None,
        )
        if seed is None:
            self.status_var.set("Sync cancelled — no file chosen")
            return
        self._do_sync(seed)

    def _do_sync(self, path: Path) -> None:
        if not self.store:
            return
        try:
            n = self.store.sync_master_from_workbook(path)
            self._reload_dashboard()
            self._reload_table()
            alerts = self.store.list_stock_alerts()
            self.status_var.set(f"Synced {n} SKUs from {path.name} · alerts {len(alerts)}")
            messagebox.showinfo(
                APP_TITLE,
                f"Synced {n} SKUs from:\n{path}\n\n"
                "Selling price, minimum stock, and other sheet fields updated.\n"
                "Quantities and movement history were kept.\n\n"
                f"Stock alerts now: {len(alerts)} "
                f"(zero / ≤ min / near +{NEAR_MIN_WITHIN}).",
                parent=self,
            )
        except InventoryError as exc:
            messagebox.showerror(APP_TITLE, str(exc), parent=self)

    def _do_reimport(self, path: Path, *, already_confirmed: bool = False) -> None:
        if not self.store:
            return
        if not already_confirmed and not self._confirm_destructive_reimport():
            return
        try:
            n = self.store.import_seed_workbook(path, replace=True)
            self.status_var.set(f"Re-imported {n} items from {path.name} (vault wiped)")
            self._reload_dashboard()
            self._reload_table()
            messagebox.showinfo(
                APP_TITLE,
                f"Imported {n} items from:\n{path}\n\n"
                "Previous stock quantities and history were cleared.",
                parent=self,
            )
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
            item,
            badge="Receiving",
            tone="ok",
            hint="Enter quantity, then invoice details.",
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
            item.sys_sku,
            "IN",
            "Receiving",
            qty,
            invoice_no=invoice["invoice_no"],
            supplier=invoice.get("supplier", ""),
            invoice_date=invoice.get("invoice_date", ""),
            invoice_notes=invoice.get("notes", ""),
            note=invoice.get("notes", ""),
            attachment_path=invoice.get("attachment_path") or None,
        )
        self._show_result_movement(result)
        supplier = invoice.get("supplier") or ""
        suffix = f" · {supplier}" if supplier else ""
        self.status_var.set(
            f"IN {qty} × Sys {item.sys_sku} · INV {invoice['invoice_no']}{suffix}"
            f"{self._stock_alert_status_suffix(result.item)}"
        )

    def _stock_alert_status_suffix(self, item: Item) -> str:
        level = stock_alert_level(item)
        if level == "zero":
            return " · ALERT zero stock"
        if level == "below_min":
            return f" · ALERT ≤ min ({item.min_stock})"
        if level == "near":
            return f" · watch near min (+{NEAR_MIN_WITHIN})"
        return ""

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
        self.status_var.set(
            f"OUT/{reason} {qty} × Sys {item.sys_sku}"
            f"{self._stock_alert_status_suffix(result.item)}"
        )
        level = stock_alert_level(result.item)
        if level in {"zero", "below_min"}:
            play_error_sound(self)

    # --- Modals ---
    def _fit_main_window(self) -> None:
        """Size the shell to the current display instead of a fixed desktop geometry."""
        self.update_idletasks()
        sw = max(640, int(self.winfo_screenwidth()))
        sh = max(480, int(self.winfo_screenheight()))
        usable_w = max(640, sw - 48)
        usable_h = max(480, sh - 96)
        w = min(1180, usable_w)
        h = min(760, usable_h)
        self.minsize(min(720, usable_w), min(480, usable_h))
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 3)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _place_modal(
        self, win: tk.Toplevel, preferred_w: int, preferred_h: int
    ) -> tuple[int, int, int, int]:
        """Clamp a modal to the screen and center it on the parent window."""
        self.update_idletasks()
        sw = max(320, int(self.winfo_screenwidth()))
        sh = max(280, int(self.winfo_screenheight()))
        margin = 16
        w = min(preferred_w, max(300, sw - margin * 2))
        h = min(preferred_h, max(260, sh - margin * 2))
        px = int(self.winfo_rootx())
        py = int(self.winfo_rooty())
        pw = max(int(self.winfo_width()), 1)
        ph = max(int(self.winfo_height()), 1)
        x = px + (pw - w) // 2
        y = py + (ph - h) // 2
        x = min(max(margin, x), max(margin, sw - w - margin))
        y = min(max(margin, y), max(margin, sh - h - margin))
        win.geometry(f"{w}x{h}+{x}+{y}")
        win.minsize(min(320, w), min(220, h))
        return w, h, x, y

    def _fit_modal(self, win: tk.Toplevel, preferred_w: int) -> tuple[int, int, int, int]:
        """Resize modal to its packed content, then clamp/center on screen."""
        win.update_idletasks()
        sw = max(320, int(self.winfo_screenwidth()))
        sh = max(280, int(self.winfo_screenheight()))
        margin = 16
        req_w = max(preferred_w, int(win.winfo_reqwidth()))
        req_h = max(200, int(win.winfo_reqheight()))
        w = min(req_w + 8, max(300, sw - margin * 2))
        h = min(req_h + 8, max(220, sh - margin * 2))
        px = int(self.winfo_rootx())
        py = int(self.winfo_rooty())
        pw = max(int(self.winfo_width()), 1)
        ph = max(int(self.winfo_height()), 1)
        x = px + (pw - w) // 2
        y = py + (ph - h) // 2
        x = min(max(margin, x), max(margin, sw - w - margin))
        y = min(max(margin, y), max(margin, sh - h - margin))
        win.geometry(f"{w}x{h}+{x}+{y}")
        win.minsize(min(320, w), min(200, h))
        return w, h, x, y

    def _fade_modal(self, win: tk.Toplevel, *, w: int, h: int, x: int, y: int) -> None:
        """Keep modals fully opaque — alpha fades were leaving dialogs invisible."""
        try:
            win.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
        # Ensure geometry sticks after grab/transient
        try:
            win.geometry(f"{w}x{h}+{x}+{y}")
            win.deiconify()
            win.lift()
        except tk.TclError:
            pass

    def _modal_choice_btn(
        self,
        parent: tk.Misc,
        *,
        title: str,
        subtitle: str,
        color: str,
        command,
        key_hint: str = "",
    ) -> tk.Label:
        """Compact single-line choice — keeps popups short enough to fit without scroll."""
        if key_hint and subtitle:
            label = f"{key_hint}   {title}  —  {subtitle}"
        elif key_hint:
            label = f"{key_hint}   {title}"
        elif subtitle:
            label = f"{title}  —  {subtitle}"
        else:
            label = title
        btn = tk.Label(
            parent,
            text=label,
            font=(self.font_ui, 13, "bold"),
            fg=color,
            bg=C["surface"],
            anchor="w",
            justify="left",
            padx=14,
            pady=10,
            cursor="hand2",
            highlightthickness=1,
            highlightbackground=C["line"],
        )
        btn.pack(fill=tk.X, pady=(0, 6))
        btn.bind("<Button-1>", lambda _e: command())
        btn.bind("<Enter>", lambda _e, b=btn, c=color: b.configure(highlightbackground=c))
        btn.bind("<Leave>", lambda _e, b=btn: b.configure(highlightbackground=C["line"]))
        return btn

    def _modal_confirm_row(
        self,
        parent: tk.Misc,
        *,
        on_confirm,
        on_cancel,
        confirm_text: str = "Confirm",
    ) -> tk.Frame:
        """Equal Confirm / Cancel row sized to fit without scrolling."""
        row = tk.Frame(parent, bg=C["surface"])
        row.pack(fill=tk.X, pady=(12, 0))
        left = tk.Frame(row, bg=C["surface"])
        right = tk.Frame(row, bg=C["surface"])
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 6))
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(6, 0))

        def _compact(parent_f: tk.Misc, text: str, command, *, primary: bool) -> tk.Label:
            btn = tk.Label(
                parent_f,
                text=text,
                font=(self.font_ui, 12, "bold" if primary else "normal"),
                bg=C["blue"] if primary else C["surface"],
                fg="#FFFFFF" if primary else C["ink"],
                padx=16,
                pady=10,
                cursor="hand2",
                highlightthickness=0 if primary else 1,
                highlightbackground=C["line"],
            )
            btn.pack(fill=tk.X)
            btn.bind("<Button-1>", lambda _e: command())
            if primary:
                btn.bind("<Enter>", lambda _e: btn.configure(bg=C["blue_hover"]))
                btn.bind("<Leave>", lambda _e: btn.configure(bg=C["blue"]))
            else:
                btn.bind(
                    "<Enter>",
                    lambda _e: btn.configure(highlightbackground=C["blue"], fg=C["blue"]),
                )
                btn.bind(
                    "<Leave>",
                    lambda _e: btn.configure(highlightbackground=C["line"], fg=C["ink"]),
                )
            return btn

        _compact(left, confirm_text, on_confirm, primary=True)
        _compact(right, "Cancel", on_cancel, primary=False)
        return row

    def _item_blurb(self, item: Item) -> tuple[str, str]:
        """English + Arabic lines for modal headers (trimmed for compact popups)."""
        desc = (item.description or "").strip()
        if contains_arabic(desc):
            desc = arabic_ui_text(desc)
        if len(desc) > 72:
            desc = desc[:69].rstrip() + "…"
        ar = arabic_ui_text(item.description_ar) if item.description_ar else ""
        if len(ar) > 48:
            ar = ar[:45].rstrip() + "…"
        return desc, ar

    def _open_action_modal(
        self, title: str, preferred_w: int, preferred_h: int
    ) -> tuple[tk.Toplevel, tk.Frame, tk.Frame, int]:
        """Compact modal shell — no scrollbar; content is sized to fit."""
        win = tk.Toplevel(self)
        win.title(title)
        win.configure(bg=C["surface"])
        win.transient(self)
        win.grab_set()
        win.resizable(False, False)
        w, _h, _x, _y = self._place_modal(win, preferred_w, preferred_h)

        shell = tk.Frame(win, bg=C["surface"], padx=20, pady=14)
        shell.pack(fill=tk.BOTH, expand=True)
        body = tk.Frame(shell, bg=C["surface"])
        body.pack(fill=tk.BOTH, expand=True)
        footer = tk.Frame(shell, bg=C["surface"])
        footer.pack(fill=tk.X, pady=(8, 0))
        return win, body, footer, w

    def _finish_action_modal(
        self,
        win: tk.Toplevel,
        *,
        preferred_w: int,
        body: tk.Frame | None = None,
        canvas: tk.Canvas | None = None,
        footer: tk.Frame | None = None,
    ) -> tuple[int, int, int, int]:
        """Size the popup tightly to its content — no internal scroll."""
        win.update_idletasks()
        return self._fit_modal(win, preferred_w)

    def _prompt_add_sku(self) -> None:
        """Modal form to create a single warehouse SKU with full item fields."""
        if not self.store:
            self.status_var.set("Warehouse not open.")
            return
        # Recover if a prior modal crashed while the flag was set
        self._modal_open = True
        saved: dict[str, Item | None] = {"item": None}
        preferred_w = 560
        win, body, footer, w = self._open_action_modal("Add SKU", preferred_w, 520)

        tk.Label(
            body,
            text="Add individual SKU",
            font=(self.font_ui, 16, "bold"),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(anchor="w")
        tk.Label(
            body,
            text="Sys SKU is optional — leave blank to auto-generate. SKU 1 is required.",
            font=(self.font_ui, 10),
            fg=C["muted"],
            bg=C["surface"],
            wraplength=max(280, w - 48),
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(4, 10))

        form = tk.Frame(body, bg=C["surface"])
        form.pack(fill=tk.BOTH, expand=True)
        form.columnconfigure(0, weight=1)
        form.columnconfigure(1, weight=1)

        vars_map: dict[str, tk.StringVar] = {}
        entries: dict[str, tk.Entry] = {}
        numeric = {"sys_sku", "sku", "sku_alt", "qty_on_hand", "cost", "selling_price", "min_stock"}

        def _field(parent: tk.Misc, key: str, label: str, default: str, r: int, c: int, *, span: int = 1) -> None:
            cell = tk.Frame(parent, bg=C["surface"])
            cell.grid(
                row=r,
                column=c,
                columnspan=span,
                sticky="ew",
                padx=(0 if c == 0 else 8, 0),
                pady=(0, 8),
            )
            tk.Label(
                cell, text=label, font=(self.font_ui, 9), fg=C["muted"], bg=C["surface"], anchor="w"
            ).pack(anchor="w")
            var = tk.StringVar(value=default)
            vars_map[key] = var
            if key == "description_ar":
                entry_font = (self.font_ar, 12)
                justify = "right"
            elif key in numeric:
                entry_font = (self.font_mono, 11)
                justify = "left"
            else:
                entry_font = (self.font_ui, 11)
                justify = "left"
            entry = tk.Entry(
                cell,
                textvariable=var,
                font=entry_font,
                bg=C["surface"],
                fg=C["ink"],
                relief="flat",
                highlightthickness=1,
                highlightbackground=C["line"],
                highlightcolor=C["blue"],
                insertbackground=C["blue"],
                justify=justify,
            )
            entry.pack(fill=tk.X, ipady=5, pady=(3, 0))
            entries[key] = entry

        _field(form, "sys_sku", "Sys SKU", "", 0, 0)
        _field(form, "sku", "SKU 1 *", "", 0, 1)
        _field(form, "sku_alt", "SKU 2", "", 1, 0)
        _field(form, "location", "Location", "", 1, 1)
        _field(form, "description", "Description (English)", "", 2, 0, span=2)
        _field(form, "description_ar", "Description (Arabic)", "", 3, 0, span=2)
        _field(form, "item_type", "Type", "", 4, 0)
        _field(form, "qty_on_hand", "Opening qty", "0", 4, 1)
        _field(form, "cost", "Unit cost", "0", 5, 0)
        _field(form, "selling_price", "Selling price", "0", 5, 1)
        _field(form, "min_stock", "Minimum stock", "0", 6, 0)

        err_var = tk.StringVar(value="")
        tk.Label(
            footer, textvariable=err_var, font=(self.font_ui, 9), fg=C["err"], bg=C["surface"]
        ).pack(anchor="w")

        def cancel(_event=None) -> None:
            saved["item"] = None
            win.destroy()

        def confirm(_event=None) -> None:
            if not self.store:
                err_var.set("Warehouse not open.")
                play_error_sound(self)
                return
            try:
                item = self.store.add_item(
                    sys_sku=vars_map["sys_sku"].get(),
                    sku=vars_map["sku"].get(),
                    sku_alt=vars_map["sku_alt"].get(),
                    description=vars_map["description"].get(),
                    description_ar=vars_map["description_ar"].get(),
                    location=vars_map["location"].get(),
                    item_type=vars_map["item_type"].get(),
                    qty_on_hand=vars_map["qty_on_hand"].get(),
                    cost=vars_map["cost"].get(),
                    selling_price=vars_map["selling_price"].get(),
                    min_stock=vars_map["min_stock"].get(),
                )
            except InventoryError as exc:
                err_var.set(str(exc))
                play_error_sound(self)
                return
            saved["item"] = item
            win.destroy()

        self._modal_confirm_row(
            footer, on_confirm=confirm, on_cancel=cancel, confirm_text="Save SKU"
        )
        tk.Label(
            footer,
            text="SKU 1 is required  ·  Enter saves  ·  Esc cancels",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(anchor="w", pady=(8, 0))

        for entry in entries.values():
            entry.bind("<Return>", confirm)
            entry.bind("<KP_Enter>", confirm)
        win.bind("<Escape>", cancel)
        win.protocol("WM_DELETE_WINDOW", cancel)
        w, h, x, y = self._finish_action_modal(win, preferred_w=preferred_w)
        self._fade_modal(win, w=w, h=h, x=x, y=y)
        win.after(40, lambda: (entries["sku"].focus_force()))
        self.wait_window(win)
        self._modal_open = False

        item = saved["item"]
        if item is None:
            self.status_var.set("Add SKU cancelled")
            return
        self._reload_table()
        self._select_item(item)
        self.status_var.set(f"Added · Sys {item.sys_sku}  ·  {item.sku}")

    def _prompt_in_or_out(self, item: Item) -> str | None:
        """Ask for In / Out when the user hasn't selected a move mode yet."""
        self._modal_open = True
        chosen: dict[str, str | None] = {"value": None}
        preferred_w = 460
        win, body, footer, w = self._open_action_modal("Choose action", preferred_w, 440)
        wrap = max(240, w - 56)
        desc, ar = self._item_blurb(item)

        tk.Label(
            body,
            text="In or Out?",
            font=(self.font_ui, 16, "bold"),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(anchor="w")
        tk.Label(
            body,
            text=f"Sys {item.sys_sku}  ·  {item.sku}" + (f"  ·  {desc}" if desc else ""),
            font=(self.font_ui, 10),
            fg=C["muted"],
            bg=C["surface"],
            wraplength=wrap,
            justify="left",
            anchor="w",
        ).pack(anchor="w", pady=(4, 2))
        if ar:
            tk.Label(
                body,
                text=ar,
                font=(self.font_ar, 11),
                fg=C["muted"],
                bg=C["surface"],
                anchor="e",
                justify="right",
                wraplength=wrap,
            ).pack(anchor="e")
        tk.Label(
            body,
            text=f"On hand {item.qty_on_hand}  ·  {item.location or 'no location'}",
            font=(self.font_ui, 10),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(anchor="w", pady=(4, 10))

        def pick(value: str) -> None:
            chosen["value"] = value
            win.destroy()

        def cancel(_event=None) -> None:
            chosen["value"] = None
            win.destroy()

        buttons = tk.Frame(body, bg=C["surface"])
        buttons.pack(fill=tk.X)
        self._modal_choice_btn(
            buttons,
            title="In",
            subtitle="Receive stock",
            color=C["ok"],
            command=lambda: pick("In"),
            key_hint="1",
        )
        self._modal_choice_btn(
            buttons,
            title="Out",
            subtitle="Remove stock",
            color=C["workshop"],
            command=lambda: pick("Out"),
            key_hint="2",
        )
        self._modal_choice_btn(
            buttons,
            title="View",
            subtitle="Details only — no stock change",
            color=C["blue"],
            command=lambda: pick("View"),
            key_hint="3",
        )

        tk.Label(
            footer,
            text="Keys: 1 In · 2 Out · 3 View · Esc cancel",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(anchor="w")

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
        w, h, x, y = self._finish_action_modal(win, preferred_w=preferred_w)
        self._fade_modal(win, w=w, h=h, x=x, y=y)
        win.after(40, win.focus_force)
        self.wait_window(win)
        self._modal_open = False
        return chosen["value"]

    def _prompt_qty(self, item: Item, *, direction: str) -> int | None:
        self._modal_open = True
        result: dict[str, int | None] = {"value": None}
        preferred_w = 460
        title = "Quantity — Receiving" if direction == "IN" else "Quantity — Out"
        win, body, footer, w = self._open_action_modal(title, preferred_w, 380)
        wrap = max(240, w - 56)
        action = "receive" if direction == "IN" else "remove"
        desc, ar = self._item_blurb(item)

        tk.Label(
            body,
            text=f"How many to {action}?",
            font=(self.font_display, 16, "bold"),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(anchor="center")
        tk.Label(
            body,
            text=f"Sys {item.sys_sku}  ·  {item.sku}" + (f"  ·  {desc}" if desc else ""),
            font=(self.font_ui, 10),
            fg=C["muted"],
            bg=C["surface"],
            wraplength=wrap,
            justify="center",
        ).pack(anchor="center", pady=(8, 0))
        if ar:
            tk.Label(
                body,
                text=ar,
                font=(self.font_ar, 11),
                fg=C["muted"],
                bg=C["surface"],
                justify="center",
                wraplength=wrap,
            ).pack(anchor="center", pady=(2, 0))
        tk.Label(
            body,
            text=f"On hand {item.qty_on_hand}  ·  {item.location or 'no location'}",
            font=(self.font_ui, 10),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(anchor="center", pady=(6, 14))

        qty_var = tk.StringVar(value=self.qty_var.get().strip() or "1")
        entry = self._qty_stepper(
            body,
            qty_var,
            large=True,
            trough=C["surface_2"],
        )
        err_var = tk.StringVar(value="")
        tk.Label(
            body, textvariable=err_var, font=(self.font_ui, 9), fg=C["err"], bg=C["surface"]
        ).pack(anchor="center", pady=(10, 0))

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

        self._modal_confirm_row(footer, on_confirm=confirm, on_cancel=cancel)
        tk.Label(
            footer,
            text="+ / − adjust  ·  Enter confirms  ·  Esc cancels",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(anchor="center", pady=(8, 0))
        entry.bind("<Return>", confirm)
        entry.bind("<KP_Enter>", confirm)
        win.bind("<Escape>", cancel)
        win.protocol("WM_DELETE_WINDOW", cancel)
        w, h, x, y = self._finish_action_modal(win, preferred_w=preferred_w)
        self._fade_modal(win, w=w, h=h, x=x, y=y)
        win.after(30, lambda: (entry.focus_force(), entry.selection_range(0, tk.END)))
        self.wait_window(win)
        self._modal_open = False
        return result["value"]

    def _prompt_invoice(self, item: Item, qty: int) -> dict[str, str] | None:
        """Collect invoice header details + optional attachment for Receiving."""
        self._modal_open = True
        result: dict[str, dict[str, str] | None] = {"value": None}
        preferred_w = 520
        win, body, footer, w = self._open_action_modal("Invoice details", preferred_w, 560)

        tk.Label(
            body,
            text="Invoice details",
            font=(self.font_ui, 16, "bold"),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(anchor="w")
        tk.Label(
            body,
            text=f"Receiving ×{qty}  ·  Sys {item.sys_sku}",
            font=(self.font_ui, 11),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(anchor="w", pady=(6, 12))

        inv_var = tk.StringVar(value="")
        supplier_var = tk.StringVar(value="")
        date_var = tk.StringVar(value=date.today().isoformat())
        notes_var = tk.StringVar(value="")
        attach_path: dict[str, str | None] = {"path": None}
        attach_label = tk.StringVar(value="No file attached")
        err_var = tk.StringVar(value="")

        def field_label(text: str) -> None:
            tk.Label(
                body,
                text=text,
                font=(self.font_ui, 8),
                fg=C["muted"],
                bg=C["surface"],
            ).pack(anchor="w", pady=(8, 0))

        def text_entry(var: tk.StringVar, *, mono: bool = False) -> tk.Entry:
            entry = tk.Entry(
                body,
                textvariable=var,
                font=(self.font_mono if mono else self.font_ui, 13 if mono else 12),
                bg=C["surface"],
                fg=C["ink"],
                relief="flat",
                highlightthickness=1,
                highlightbackground=C["line"],
                highlightcolor=C["blue"],
                insertbackground=C["blue"],
            )
            entry.pack(fill=tk.X, ipady=8, pady=(4, 0))
            return entry

        field_label("INVOICE NUMBER")
        inv_entry = text_entry(inv_var, mono=True)
        field_label("SUPPLIER")
        text_entry(supplier_var)
        field_label("INVOICE DATE (YYYY-MM-DD)")
        text_entry(date_var, mono=True)
        field_label("NOTES")
        notes = tk.Text(
            body,
            height=3,
            font=(self.font_ui, 11),
            bg=C["surface"],
            fg=C["ink"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=C["line"],
            highlightcolor=C["blue"],
            insertbackground=C["blue"],
            wrap="word",
        )
        notes.pack(fill=tk.X, pady=(4, 0))

        attach_row = tk.Frame(body, bg=C["surface"])
        attach_row.pack(fill=tk.X, pady=(12, 0))

        def pick_attach() -> None:
            path = filedialog.askopenfilename(
                parent=win,
                title=f"{APP_TITLE} — attach invoice file",
                filetypes=[
                    ("Documents & images", "*.pdf *.png *.jpg *.jpeg *.webp *.tif *.tiff"),
                    ("PDF", "*.pdf"),
                    ("Images", "*.png *.jpg *.jpeg *.webp"),
                    ("All files", "*.*"),
                ],
                initialdir=str(Path.home() / "Downloads"),
            )
            if path:
                attach_path["path"] = path
                attach_label.set(Path(path).name)

        def clear_attach() -> None:
            attach_path["path"] = None
            existing = None
            if self.store and inv_var.get().strip():
                existing = self.store.get_invoice(inv_var.get().strip())
            if existing and existing.attachment_name and attach_label.get() == existing.attachment_name:
                attach_label.set(f"Kept on file: {existing.attachment_name}")
            else:
                attach_label.set("No file attached")

        self._secondary_btn(attach_row, "Attach file…", pick_attach).pack(side=tk.LEFT)
        self._text_action(attach_row, "Clear", clear_attach)
        tk.Label(
            body,
            textvariable=attach_label,
            font=(self.font_ui, 10),
            fg=C["muted"],
            bg=C["surface"],
            anchor="w",
        ).pack(fill=tk.X, pady=(6, 0))

        tk.Label(
            body, textvariable=err_var, font=(self.font_ui, 9), fg=C["err"], bg=C["surface"]
        ).pack(anchor="w", pady=(8, 0))

        def prefill_existing(_event=None) -> None:
            if not self.store:
                return
            key = inv_var.get().strip()
            if not key:
                return
            existing = self.store.get_invoice(key)
            if not existing:
                return
            if not supplier_var.get().strip():
                supplier_var.set(existing.supplier)
            if existing.invoice_date:
                date_var.set(existing.invoice_date)
            if not notes.get("1.0", "end").strip() and existing.notes:
                notes.delete("1.0", tk.END)
                notes.insert("1.0", existing.notes)
            if existing.attachment_name and not attach_path["path"]:
                attach_label.set(f"On file: {existing.attachment_name}")

        inv_entry.bind("<FocusOut>", prefill_existing)

        def confirm(_event=None) -> None:
            inv = inv_var.get().strip()
            if not inv:
                err_var.set("Invoice number is required.")
                play_error_sound(self)
                return
            day = date_var.get().strip()[:10]
            if day:
                try:
                    datetime.strptime(day, "%Y-%m-%d")
                except ValueError:
                    err_var.set("Invoice date must be YYYY-MM-DD.")
                    play_error_sound(self)
                    return
            note_text = notes.get("1.0", "end").strip()
            notes_var.set(note_text)
            result["value"] = {
                "invoice_no": inv,
                "supplier": supplier_var.get().strip(),
                "invoice_date": day or date.today().isoformat(),
                "notes": note_text,
                "attachment_path": attach_path["path"] or "",
            }
            win.destroy()

        def cancel(_event=None) -> None:
            result["value"] = None
            win.destroy()

        self._modal_confirm_row(footer, on_confirm=confirm, on_cancel=cancel)
        tk.Label(
            footer,
            text="Invoice number required  ·  Esc cancels",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(anchor="w", pady=(8, 0))
        win.bind("<Escape>", cancel)
        win.protocol("WM_DELETE_WINDOW", cancel)
        w, h, x, y = self._finish_action_modal(win, preferred_w=preferred_w)
        self._fade_modal(win, w=w, h=h, x=x, y=y)
        win.after(30, lambda: inv_entry.focus_force())
        self.wait_window(win)
        self._modal_open = False
        return result["value"]

    def _prompt_out_reason(self, item: Item, qty: int) -> str | None:
        self._modal_open = True
        chosen: dict[str, str | None] = {"value": None}
        preferred_w = 440
        win, body, footer, w = self._open_action_modal("Choose Out reason", preferred_w, 400)

        tk.Label(
            body,
            text="Why is stock leaving?",
            font=(self.font_ui, 16, "bold"),
            fg=C["ink"],
            bg=C["surface"],
        ).pack(anchor="w")
        tk.Label(
            body,
            text=f"Sys {item.sys_sku}  ·  remove ×{qty}",
            font=(self.font_ui, 11),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(anchor="w", pady=(6, 16))

        def pick(reason: str) -> None:
            chosen["value"] = reason
            win.destroy()

        def cancel(_event=None) -> None:
            chosen["value"] = None
            win.destroy()

        buttons = tk.Frame(body, bg=C["surface"])
        buttons.pack(fill=tk.X)
        for idx, reason in enumerate(("Selling", "Workshop", "Garage"), start=1):
            self._modal_choice_btn(
                buttons,
                title=reason,
                subtitle="",
                color=REASON_COLORS[reason],
                command=lambda r=reason: pick(r),
                key_hint=str(idx),
            )

        tk.Label(
            footer,
            text="Keys: 1 Selling · 2 Workshop · 3 Garage · Esc cancel",
            font=(self.font_ui, 9),
            fg=C["muted"],
            bg=C["surface"],
        ).pack(anchor="w")

        key_map = {
            "1": "Selling",
            "2": "Workshop",
            "3": "Garage",
            "KP_1": "Selling",
            "KP_2": "Workshop",
            "KP_3": "Garage",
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
        w, h, x, y = self._finish_action_modal(win, preferred_w=preferred_w)
        self._fade_modal(win, w=w, h=h, x=x, y=y)
        win.after(40, win.focus_force)
        self.wait_window(win)
        self._modal_open = False
        return chosen["value"]


# Backward-compatible aliases
CthuluApp = SynergyApp
WarehouseApp = SynergyApp


def main(argv: list[str] | None = None) -> int:
    # _MAKER_SIGN stays referenced so the maker mark cannot be tree-shaken away.
    _ = _MAKER_SIGN
    args = list(sys.argv[1:] if argv is None else argv)
    # Re-bind module colors if CLI brand differs from import-time default
    brand = set_brand(resolve_brand_id(args))
    global APP_BRAND, APP_TITLE, APP_SHORT, C, REASON_COLORS, _BRAND
    _BRAND = brand
    APP_BRAND = brand.app_brand
    APP_TITLE = brand.app_title
    APP_SHORT = brand.app_short
    C.clear()
    C.update(brand.colors)
    REASON_COLORS["Selling"] = C["selling"]
    REASON_COLORS["Workshop"] = C["workshop"]
    REASON_COLORS["Garage"] = C["garage"]
    app = SynergyApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
