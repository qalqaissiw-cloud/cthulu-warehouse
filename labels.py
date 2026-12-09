"""Warehouse SKU label rendering — Code128 of Sys SKU for wedge scanners."""

from __future__ import annotations

import os
import re
import tempfile
from io import BytesIO
from pathlib import Path

import arabic_reshaper
from barcode import Code128
from barcode.writer import ImageWriter
from bidi.algorithm import get_display
from PIL import Image, ImageDraw, ImageFont

from db_store import Item

# ~4×2" at 203 dpi (common desktop / thermal-ish preview size)
LABEL_W = 812
LABEL_H = 406

_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")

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

_ARABIC_FONT_FILES = (
    "/usr/share/fonts/paktype-naskh-basic-fonts/PakTypeNaskhBasic.ttf",
    "/usr/share/fonts/google-droid-sans-fonts/DroidKufi-Regular.ttf",
    "/usr/share/fonts/google-noto-vf/NotoNaskhArabic[wght].ttf",
    "/usr/share/fonts/google-noto-vf/NotoSansArabic[wght].ttf",
    "/usr/share/fonts/vazirmatn-vf-fonts/Vazirmatn[wght].ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/tahoma.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
)

_LATIN_FONT_FILES = (
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
)


def _contains_arabic(text: str) -> bool:
    return bool(text and _ARABIC_RE.search(text))


def _truncate(text: str, max_chars: int) -> str:
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max(0, max_chars - 1)].rstrip() + "…"


def _font_from(candidates: tuple[str, ...], size: int) -> ImageFont.ImageFont:
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _latin_font(size: int, *, bold: bool = False) -> ImageFont.ImageFont:
    if bold:
        bold_first = tuple(p for p in _LATIN_FONT_FILES if "Bold" in p or "bd" in p.lower())
        return _font_from(bold_first + _LATIN_FONT_FILES + _ARABIC_FONT_FILES, size)
    return _font_from(_LATIN_FONT_FILES + _ARABIC_FONT_FILES, size)


def _arabic_font(size: int) -> ImageFont.ImageFont:
    return _font_from(_ARABIC_FONT_FILES + _LATIN_FONT_FILES, size)


def _reshape_bidi(text: str) -> str:
    """Fallback shaper when Pango is unavailable (e.g. frozen Windows builds)."""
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


def _pango_available() -> bool:
    try:
        import gi

        gi.require_version("Pango", "1.0")
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import Pango, PangoCairo  # noqa: F401
        import cairo  # noqa: F401

        return True
    except Exception:  # noqa: BLE001
        return False


def _render_arabic_pango(text: str, *, max_width: int, font_size: int = 22) -> Image.Image | None:
    """Render logical Arabic with Pango/HarfBuzz (correct joining + RTL)."""
    try:
        import gi

        gi.require_version("Pango", "1.0")
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import Pango, PangoCairo
        import cairo
    except Exception:  # noqa: BLE001
        return None

    # Pad so glyphs aren't clipped
    height = max(36, int(font_size * 1.8))
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, max_width, height)
    ctx = cairo.Context(surface)
    ctx.set_source_rgba(0, 0, 0, 0)
    ctx.set_operator(cairo.OPERATOR_SOURCE)
    ctx.paint()
    ctx.set_operator(cairo.OPERATOR_OVER)
    ctx.set_source_rgb(0.1, 0.1, 0.1)

    layout = PangoCairo.create_layout(ctx)
    layout.set_font_description(
        Pango.FontDescription(
            f"PakType Naskh Basic, Noto Naskh Arabic, Noto Sans Arabic, "
            f"Droid Arabic Kufi, Vazirmatn, Tahoma, Arial, Sans {font_size}"
        )
    )
    layout.set_text(text, -1)
    layout.set_width(max_width * Pango.SCALE)
    # auto_dir + RIGHT puts RTL runs on the physical left; keep auto_dir off so
    # Alignment.RIGHT pins Arabic to the label's right edge.
    try:
        layout.set_auto_dir(False)
    except Exception:  # noqa: BLE001
        pass
    layout.set_alignment(Pango.Alignment.RIGHT)

    _ink, logical = layout.get_pixel_extents()
    y = max(0, (height - logical.height) // 2)
    ctx.move_to(0, y)
    PangoCairo.show_layout(ctx, layout)

    buf = bytes(surface.get_data())
    rgba = Image.frombuffer("RGBA", (max_width, height), buf, "raw", "BGRa", 0, 1).copy()
    # Crop leftover transparent padding above/below while keeping full width
    bbox = rgba.getbbox()
    if bbox:
        top = max(0, bbox[1] - 2)
        bottom = min(height, bbox[3] + 2)
        rgba = rgba.crop((0, top, max_width, bottom))
    return rgba


def _draw_arabic(
    canvas: Image.Image,
    text: str,
    *,
    y: int,
    margin: int,
    font_size: int = 22,
) -> int:
    """Draw an Arabic line right-aligned. Returns next y."""
    text = " ".join((text or "").split())
    if not text:
        return y
    max_w = LABEL_W - 2 * margin
    strip = None
    if _pango_available():
        strip = _render_arabic_pango(text, max_width=max_w, font_size=font_size)
    if strip is not None:
        canvas.paste(strip, (margin, y), strip)
        return y + strip.height + 4

    # Fallback: presentation-form reshape for Pillow LTR draw
    visual = _reshape_bidi(text)
    draw = ImageDraw.Draw(canvas)
    font = _arabic_font(font_size)
    bbox = draw.textbbox((0, 0), visual, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text((LABEL_W - margin - tw, y), visual, fill="#222222", font=font)
    return y + th + 10


def _draw_latin(
    draw: ImageDraw.ImageDraw,
    text: str,
    *,
    xy: tuple[int, int],
    font: ImageFont.ImageFont,
    fill: str = "#111111",
) -> None:
    draw.text(xy, text, fill=fill, font=font)


def _barcode_image(sys_sku: str, *, max_width: int, max_height: int) -> Image.Image:
    buf = BytesIO()
    Code128(sys_sku, writer=ImageWriter()).write(
        buf,
        options={
            "module_height": 14.0,
            "module_width": 0.35,
            "quiet_zone": 1.5,
            "font_size": 0,
            "text_distance": 1.0,
            "write_text": False,
            "background": "white",
            "foreground": "black",
        },
    )
    buf.seek(0)
    bar = Image.open(buf).convert("RGB")
    bw, bh = bar.size
    scale = min(max_width / bw, max_height / bh, 1.0)
    if scale < 1.0:
        bar = bar.resize(
            (max(1, int(bw * scale)), max(1, int(bh * scale))),
            Image.Resampling.NEAREST,
        )
    if bar.width > max_width or bar.height > max_height:
        bar = bar.resize((max_width, max_height), Image.Resampling.NEAREST)
    return bar


def render_item_label(item: Item) -> Image.Image:
    """Render a scannable warehouse label. Barcode payload = Sys SKU."""
    sys_sku = str(item.sys_sku or "").strip()
    if not sys_sku:
        raise ValueError("Sys SKU is required to render a label.")

    img = Image.new("RGB", (LABEL_W, LABEL_H), "white")
    draw = ImageDraw.Draw(img)
    margin = 28
    draw.rectangle([1, 1, LABEL_W - 2, LABEL_H - 2], outline="#1A1A1A", width=2)

    font_title = _latin_font(22, bold=True)
    font_body = _latin_font(18)
    font_code = _latin_font(22, bold=True)

    y = margin
    sku1 = _truncate(item.sku or "", 42)
    _draw_latin(draw, f"SKU 1  {sku1}", xy=(margin, y), font=font_title)
    y += 32

    # Location: Latin label LTR; Arabic value on its own RTL line
    loc_raw = _truncate(item.location or "—", 40)
    if _contains_arabic(loc_raw):
        _draw_latin(draw, "Location", xy=(margin, y), font=font_body, fill="#555555")
        y += 24
        y = _draw_arabic(img, loc_raw, y=y, margin=margin, font_size=22)
    else:
        _draw_latin(draw, f"Location  {loc_raw}", xy=(margin, y), font=font_body, fill="#333333")
        y += 26

    desc_raw = _truncate(item.description or "", 52)
    if desc_raw:
        if _contains_arabic(desc_raw):
            y = _draw_arabic(img, desc_raw, y=y, margin=margin, font_size=20)
        else:
            _draw_latin(draw, desc_raw, xy=(margin, y), font=font_body, fill="#222222")
            y += 26

    ar_raw = _truncate(item.description_ar or "", 48)
    if ar_raw:
        y = _draw_arabic(img, ar_raw, y=y, margin=margin, font_size=22)

    band_top = max(y + 6, 150)
    band_bottom = LABEL_H - 70
    band_h = max(80, band_bottom - band_top)
    band_w = LABEL_W - 2 * margin
    bar = _barcode_image(sys_sku, max_width=band_w, max_height=band_h)
    bx = margin + (band_w - bar.width) // 2
    by = band_top + (band_h - bar.height) // 2
    img.paste(bar, (bx, by))

    bbox = draw.textbbox((0, 0), sys_sku, font=font_code)
    tw = bbox[2] - bbox[0]
    _draw_latin(
        draw,
        sys_sku,
        xy=((LABEL_W - tw) // 2, LABEL_H - margin - 28),
        font=font_code,
    )
    return img


def save_png(image: Image.Image, path: Path | str) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out, format="PNG")
    return out


def save_pdf(image: Image.Image, path: Path | str) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    rgb = image.convert("RGB")
    rgb.save(out, format="PDF", resolution=203.0)
    return out


def write_temp_png(image: Image.Image, *, prefix: str = "sku-label-") -> Path:
    fd, name = tempfile.mkstemp(prefix=prefix, suffix=".png")
    os.close(fd)
    path = Path(name)
    image.save(path, format="PNG")
    return path
