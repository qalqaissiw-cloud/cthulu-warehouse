#!/usr/bin/env python3
"""Launch Cthulu offline, exercise must-haves, capture website screenshots."""

from __future__ import annotations

import os
import subprocess
import sys
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "website" / "assets"
SHOT_DIR = ROOT / "website" / "assets" / "_shots_raw"

# Must set before importing app/brand (import stamps WAREHOUSE_BRAND=synergy by default).
os.environ["WAREHOUSE_BRAND"] = "cthulu"
sys.argv = [sys.argv[0], "--cthulu"]
sys.path.insert(0, str(ROOT))


def capture_window(widget, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    top = widget.winfo_toplevel()
    top.update_idletasks()
    top.update()
    top.lift()
    try:
        top.attributes("-topmost", True)
    except Exception:
        pass
    top.update()
    wid = int(top.winfo_id())
    proc = subprocess.run(
        ["import", "-window", str(wid), str(dest)],
        capture_output=True,
        text=True,
    )
    try:
        top.attributes("-topmost", False)
    except Exception:
        pass
    if proc.returncode != 0 or not dest.exists() or dest.stat().st_size < 1000:
        raise RuntimeError(
            f"import failed for {dest.name}: rc={proc.returncode} "
            f"stderr={proc.stderr!r} size={dest.stat().st_size if dest.exists() else 0}"
        )


def to_website_jpg(src_png: Path, dest_jpg: Path, size: tuple[int, int] = (1920, 977)) -> None:
    subprocess.run(
        [
            "magick",
            str(src_png),
            "-resize",
            f"{size[0]}x{size[1]}^",
            "-gravity",
            "north",
            "-extent",
            f"{size[0]}x{size[1]}",
            "-strip",
            "-quality",
            "88",
            str(dest_jpg),
        ],
        check=True,
    )


def main() -> int:
    import tkinter as tk
    from tkinter import messagebox

    import app as app_mod
    import lan_pages
    from db_store import InventoryError
    from labels import render_item_label
    from PIL import ImageTk

    brand = app_mod.set_brand("cthulu")
    app_mod._BRAND = brand
    app_mod.APP_BRAND = brand.app_brand
    app_mod.APP_TITLE = brand.app_title
    app_mod.APP_SHORT = brand.app_short
    app_mod.C.clear()
    app_mod.C.update(brand.colors)
    print(f"brand={brand.id} title={brand.app_title}", flush=True)

    app_mod.show_connection_dialog = lambda _app: "offline"  # type: ignore[assignment]
    lan_pages.show_connection_dialog = lambda _app: "offline"  # type: ignore[assignment]
    messagebox.showinfo = lambda *a, **k: True  # type: ignore[assignment]
    messagebox.showerror = lambda *a, **k: True  # type: ignore[assignment]
    messagebox.askyesno = lambda *a, **k: True  # type: ignore[assignment]
    messagebox.showwarning = lambda *a, **k: True  # type: ignore[assignment]

    results: dict[str, str] = {}
    SHOT_DIR.mkdir(parents=True, exist_ok=True)

    app = app_mod.SynergyApp()
    app._maybe_first_run_wizard = lambda: None  # type: ignore[method-assign]
    app.geometry("1920x977+40+40")
    try:
        app.state("zoomed")
    except tk.TclError:
        pass

    def step_boot() -> None:
        if not app.store:
            app.after(150, step_boot)
            return
        print(f"store open · items={app.store.item_count()} · brand_ui={app.brand.id}", flush=True)
        try:
            app.store.set_meta(
                "first_run_done",
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            )
        except Exception:
            pass
        app.after(500, step_live_tests)

    def step_live_tests() -> None:
        assert app.store is not None
        try:
            bak = app.store.backup_vault(SHOT_DIR / f"live-backup-{datetime.now():%H%M%S}.zip")
            results["backup"] = f"ok {bak.name} ({bak.stat().st_size} bytes)"
        except Exception as exc:
            results["backup"] = f"FAIL {exc}"

        try:
            ov = app.store.dashboard_overview(period="all")
            results["money"] = (
                f"receive=${ov.receive_spend:,.2f} issued=${ov.issued_cost:,.2f} "
                f"stock=${ov.stats.inventory_value:,.2f} sell=${ov.inventory_sell_value:,.2f}"
            )
        except Exception as exc:
            results["money"] = f"FAIL {exc}"

        try:
            lows = app.store.list_reorder_lines()
            results["reorder"] = f"ok {len(lows)} low SKU(s) (preview only)"
        except Exception as exc:
            results["reorder"] = f"FAIL {exc}"

        print("live:", results, flush=True)
        app.after(200, step_dashboard)

    def step_dashboard() -> None:
        app._set_mode("Dashboard")
        # Prefer All time so money KPIs show non-dash values when history exists
        try:
            app.dash_period.set("all")
            app._reload_dashboard()
        except Exception:
            app._reload_dashboard()
        app.update_idletasks()
        app.after(900, _shot_dashboard)

    def _shot_dashboard() -> None:
        path = SHOT_DIR / "app-dashboard.png"
        capture_window(app, path)
        to_website_jpg(path, OUT_DIR / "app-dashboard.jpg")
        results["shot_dashboard"] = f"ok {path.stat().st_size}"
        print("captured dashboard", flush=True)
        app.after(200, step_inventory)

    def step_inventory() -> None:
        app._set_mode("Inventory")
        try:
            app._reload_table()
        except Exception:
            pass
        app.update_idletasks()
        app.after(1100, _shot_inventory)

    def _shot_inventory() -> None:
        # Select first row so detail panel is populated
        try:
            kids = app.tree.get_children()
            if kids:
                app.tree.selection_set(kids[0])
                app.tree.focus(kids[0])
                app.tree.see(kids[0])
                app.event_generate("<<TreeviewSelect>>")
                app.update_idletasks()
                app.update()
        except Exception as exc:
            print("select warn:", exc, flush=True)
        path = SHOT_DIR / "app-inventory.png"
        capture_window(app, path)
        to_website_jpg(path, OUT_DIR / "app-inventory.jpg")
        results["shot_inventory"] = f"ok {path.stat().st_size}"
        print("captured inventory", flush=True)
        app.after(300, step_label)

    def step_label() -> None:
        """Show label preview without modal grab (avoids wait_visibility hang)."""
        item = None
        try:
            item = app._selected_inventory_item()
        except Exception:
            item = None
        if item is None and app.store:
            try:
                items = app.store.list_all()
                item = items[0] if items else None
            except Exception:
                item = None
        if item is None:
            results["shot_label"] = "FAIL no item for label"
            app.after(100, finish)
            return

        try:
            image = render_item_label(item)
        except Exception as exc:
            results["shot_label"] = f"FAIL render: {exc}"
            app.after(100, finish)
            return

        from PIL import Image as PILImage
        from PIL import ImageFilter

        win = tk.Toplevel(app)
        win.title(f"Label · {item.sys_sku}")
        win.configure(bg=app_mod.C["surface"])
        app.update_idletasks()
        ww, wh = 520, 560
        ax, ay = app.winfo_rootx(), app.winfo_rooty()
        aw, ah = max(app.winfo_width(), 800), max(app.winfo_height(), 600)
        win.geometry(f"{ww}x{wh}+{ax + (aw - ww) // 2}+{ay + (ah - wh) // 2}")
        win.transient(app)
        tk.Label(
            win,
            text="SKU label",
            font=(app.font_ui, 16, "bold"),
            fg=app_mod.C["ink"],
            bg=app_mod.C["surface"],
        ).pack(anchor="w", padx=20, pady=(16, 4))
        tk.Label(
            win,
            text="Barcode encodes Sys SKU — scan it to look up this item.",
            font=(app.font_ui, 10),
            fg=app_mod.C["muted"],
            bg=app_mod.C["surface"],
            wraplength=460,
            justify="left",
            anchor="w",
        ).pack(anchor="w", padx=20, pady=(0, 10))
        max_w = 440
        preview = image
        if image.width > max_w:
            scale = max_w / image.width
            preview = image.resize(
                (max_w, max(1, int(image.height * scale))),
                PILImage.Resampling.LANCZOS,
            )
        photo = ImageTk.PhotoImage(preview)
        frame = tk.Frame(
            win,
            bg=app_mod.C["surface"],
            highlightthickness=1,
            highlightbackground=app_mod.C["line"],
        )
        frame.pack(fill=tk.BOTH, expand=True, padx=20)
        lbl = tk.Label(frame, image=photo, bg="#FFFFFF")
        lbl.image = photo  # type: ignore[attr-defined]
        lbl.pack(padx=10, pady=10)
        chip_row = tk.Frame(win, bg=app_mod.C["surface"])
        chip_row.pack(fill=tk.X, padx=20, pady=16)
        for text in ("Save PNG…", "Save PDF…", "Print…", "Close"):
            tk.Label(
                chip_row,
                text=text,
                font=(app.font_ui, 10),
                fg=app_mod.C["blue"] if text.startswith("Save PNG") else app_mod.C["ink"],
                bg=app_mod.C["surface_2"],
                padx=12,
                pady=7,
            ).pack(side=tk.LEFT, padx=(0, 8))

        app._label_preview_win = win  # keep ref
        win.update_idletasks()
        win.lift()
        try:
            win.attributes("-topmost", True)
        except Exception:
            pass
        app.after(700, lambda: _shot_label(win))

    def _shot_label(win: tk.Toplevel) -> None:
        from PIL import Image as PILImage
        from PIL import ImageFilter

        label_png = SHOT_DIR / "app-label-window.png"
        capture_window(win, label_png)
        bg = (
            PILImage.open(SHOT_DIR / "app-inventory.png")
            .convert("RGB")
            .resize((1920, 977), PILImage.Resampling.LANCZOS)
        )
        overlay = PILImage.new("RGB", bg.size, (0, 0, 0))
        bg = PILImage.blend(bg, overlay, 0.35)
        modal = PILImage.open(label_png).convert("RGBA")
        target_w = 560
        scale = target_w / modal.width
        modal = modal.resize(
            (target_w, max(1, int(modal.height * scale))),
            PILImage.Resampling.LANCZOS,
        )
        shadow = PILImage.new("RGBA", (modal.width + 24, modal.height + 24), (0, 0, 0, 0))
        sh = PILImage.new("RGBA", (modal.width, modal.height), (0, 0, 0, 90))
        shadow.paste(sh, (12, 12))
        shadow = shadow.filter(ImageFilter.GaussianBlur(10))
        composed = bg.convert("RGBA")
        x = (composed.width - modal.width) // 2
        y = (composed.height - modal.height) // 2
        composed.alpha_composite(shadow, (x - 6, y - 2))
        composed.alpha_composite(modal, (x, y))
        path = SHOT_DIR / "app-label.png"
        composed.convert("RGB").save(path, "PNG")
        to_website_jpg(path, OUT_DIR / "app-label.jpg")
        results["shot_label"] = f"ok {path.stat().st_size}"
        print("captured label", flush=True)
        try:
            win.destroy()
        except tk.TclError:
            pass
        app.after(150, finish)

    def finish() -> None:
        report = SHOT_DIR / "capture-report.txt"
        lines = [f"{k}: {v}" for k, v in results.items()]
        report.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("=== LIVE CAPTURE REPORT ===", flush=True)
        print("\n".join(lines), flush=True)
        for name in ("app-dashboard.jpg", "app-inventory.jpg", "app-label.jpg"):
            p = OUT_DIR / name
            print(f"website asset: {p} ({p.stat().st_size if p.exists() else 0} bytes)", flush=True)
        app.after(80, app.destroy)

    app.after(350, step_boot)
    app.mainloop()

    bad = [k for k, v in results.items() if str(v).startswith("FAIL")]
    if bad:
        print("FAILED:", bad)
        return 1
    needed = ("app-dashboard.jpg", "app-inventory.jpg", "app-label.jpg")
    if not all((OUT_DIR / n).exists() for n in needed):
        print("Missing website jpgs")
        return 1
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
