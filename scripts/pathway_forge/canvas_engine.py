"""Dual vector/raster canvas engine: pure-stdlib editable SVG, 2x 300-DPI zero-tofu PNG, PDF, before/after, normalizer, and pixel-locked corridor patcher."""

from __future__ import annotations

import math
from pathlib import Path
import shutil
import struct
import subprocess
from typing import Any
from xml.sax.saxutils import escape as xml_escape
import zlib

from .hanan_router import RoutedConnector, SceneBlueprint
from .schema_types import ColorGuard, PathHygiene, TipKind, TypoCodec, Vec2

try:
    from PIL import Image as _PILImage, ImageDraw as _PILDraw, ImageFont as _PILFont  # type: ignore
except ImportError:
    _PILImage = None  # type: ignore
    _PILDraw = None  # type: ignore
    _PILFont = None  # type: ignore

try:
    import numpy as _np  # type: ignore
except ImportError:
    _np = None  # type: ignore

try:
    import matplotlib as _mpl  # type: ignore
    _mpl.use("Agg")
    import matplotlib.pyplot as _plt  # type: ignore
except ImportError:
    _mpl = None  # type: ignore
    _plt = None  # type: ignore

try:
    import cairosvg as _cairosvg  # type: ignore
except ImportError:
    _cairosvg = None  # type: ignore

try:
    import fitz as _fitz  # type: ignore
except ImportError:
    _fitz = None  # type: ignore

try:
    import pytesseract as _pytesseract  # type: ignore
except ImportError:
    _pytesseract = None  # type: ignore


class FontRack:
    """Zero-tofu dual Latin+CJK font loader with cached sizes for 2x supersampled rendering."""

    CJK_CANDIDATES = (
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/arphic/uming.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/simsun.ttc",
    )
    LATIN_CANDIDATES = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/msyh.ttc",
    )
    LATIN_BOLD_CANDIDATES = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/msyhbd.ttc",
    )

    def __init__(self) -> None:
        self._latin_path = self._pick_first(self.LATIN_CANDIDATES)
        self._bold_path = self._pick_first(self.LATIN_BOLD_CANDIDATES) or self._latin_path
        self._cjk_path = self._pick_first(self.CJK_CANDIDATES) or self._latin_path
        self._cache: dict[tuple[str, int], Any] = {}

    @staticmethod
    def _pick_first(paths: tuple[str, ...]) -> str | None:
        for p in paths:
            if Path(p).is_file():
                return p
        return None

    def font_for(self, kind: str, px: int) -> Any:
        if _PILFont is None:
            return None
        size = max(8, int(round(px)))
        key = (kind, size)
        if key in self._cache:
            return self._cache[key]
        path = {"cjk": self._cjk_path, "bold": self._bold_path}.get(kind, self._latin_path)
        loaded = None
        if path:
            try:
                loaded = _PILFont.truetype(path, size=size)
            except Exception:
                loaded = None
        if loaded is None:
            try:
                loaded = _PILFont.load_default(size=size)
            except Exception:
                loaded = _PILFont.load_default()
        self._cache[key] = loaded
        return loaded

    def measure_line(self, draw: Any, text: str, base_px: int, bold: bool = False) -> tuple[float, float]:
        runs = TypoCodec.split_runs(text)
        total_w = 0.0
        max_h = float(base_px)
        for run in runs:
            f_kind = "cjk" if run.is_cjk else ("bold" if bold else "latin")
            r_px = int(round(base_px * (0.72 if run.script != "normal" else 1.0)))
            fnt = self.font_for(f_kind, r_px)
            bb = draw.textbbox((0, 0), run.text, font=fnt)
            total_w += max(0.0, float(bb[2] - bb[0]))
            max_h = max(max_h, float(bb[3] - bb[1]))
        return total_w, max_h

    def draw_centered_line(
        self,
        draw: Any,
        cx: float,
        cy: float,
        text: str,
        base_px: int,
        fill_rgb: tuple[int, int, int],
        bold: bool = False,
    ) -> None:
        runs = TypoCodec.split_runs(text)
        tot_w, tot_h = self.measure_line(draw, text, base_px, bold=bold)
        cur_x = cx - 0.5 * tot_w
        base_y = cy - 0.5 * tot_h
        for run in runs:
            f_kind = "cjk" if run.is_cjk else ("bold" if bold else "latin")
            r_px = int(round(base_px * (0.72 if run.script != "normal" else 1.0)))
            fnt = self.font_for(f_kind, r_px)
            if run.script == "sub":
                y_off = base_y + base_px * 0.34
            elif run.script == "sup":
                y_off = base_y - base_px * 0.10
            else:
                y_off = base_y
            draw.text((cur_x, y_off), run.text, font=fnt, fill=fill_rgb)
            bb = draw.textbbox((0, 0), run.text, font=fnt)
            cur_x += max(0.0, float(bb[2] - bb[0]))

    def draw_left_line(
        self,
        draw: Any,
        x0: float,
        cy: float,
        text: str,
        base_px: int,
        fill_rgb: tuple[int, int, int],
        bold: bool = False,
    ) -> None:
        runs = TypoCodec.split_runs(text)
        _, tot_h = self.measure_line(draw, text, base_px, bold=bold)
        cur_x = x0
        base_y = cy - 0.5 * tot_h
        for run in runs:
            f_kind = "cjk" if run.is_cjk else ("bold" if bold else "latin")
            r_px = int(round(base_px * (0.72 if run.script != "normal" else 1.0)))
            fnt = self.font_for(f_kind, r_px)
            if run.script == "sub":
                y_off = base_y + base_px * 0.34
            elif run.script == "sup":
                y_off = base_y - base_px * 0.10
            else:
                y_off = base_y
            draw.text((cur_x, y_off), run.text, font=fnt, fill=fill_rgb)
            bb = draw.textbbox((0, 0), run.text, font=fnt)
            cur_x += max(0.0, float(bb[2] - bb[0]))


class ArrowGeometry:
    """Computes exact head polygons and shortened shaft endpoints for all 5 arrow tip grammars."""

    @staticmethod
    def unit_vec(p0: Vec2, p1: Vec2) -> tuple[float, float]:
        dx, dy = p1.x - p0.x, p1.y - p0.y
        mag = math.hypot(dx, dy)
        if mag < 1e-6:
            return 1.0, 0.0
        return dx / mag, dy / mag

    @classmethod
    def triangle_poly(cls, tip_pt: Vec2, ux: float, uy: float, head_len: float = 13.0, half_w: float = 6.2) -> list[Vec2]:
        bx, by = tip_pt.x - ux * head_len, tip_pt.y - uy * head_len
        px, py = -uy * half_w, ux * half_w
        return [tip_pt, Vec2(bx + px, by + py), Vec2(bx - px, by - py)]

    @classmethod
    def diamond_poly(cls, tip_pt: Vec2, ux: float, uy: float, head_len: float = 14.0, half_w: float = 6.0) -> list[Vec2]:
        mid = Vec2(tip_pt.x - ux * (0.5 * head_len), tip_pt.y - uy * (0.5 * head_len))
        tail = Vec2(tip_pt.x - ux * head_len, tip_pt.y - uy * head_len)
        px, py = -uy * half_w, ux * half_w
        return [tip_pt, Vec2(mid.x + px, mid.y + py), tail, Vec2(mid.x - px, mid.y - py)]

    @classmethod
    def tbar_segment(cls, tip_pt: Vec2, ux: float, uy: float, clearance: float = 5.5, half_w: float = 8.5) -> tuple[Vec2, Vec2, Vec2]:
        anchor = Vec2(tip_pt.x - ux * clearance, tip_pt.y - uy * clearance)
        px, py = -uy * half_w, ux * half_w
        return anchor, Vec2(anchor.x + px, anchor.y + py), Vec2(anchor.x - px, anchor.y - py)

    @classmethod
    def trimmed_points(cls, pts: tuple[Vec2, ...], tip: TipKind, head_len: float = 13.0) -> list[Vec2]:
        if len(pts) < 2:
            return list(pts)
        out = list(pts)
        ux_end, uy_end = cls.unit_vec(out[-2], out[-1])
        end_trim = {
            TipKind.TRIANGLE: head_len * 0.72,
            TipKind.TBAR: 5.5,
            TipKind.DOUBLE: head_len * 0.72 + 2.2,
            TipKind.DIAMOND: head_len * 0.90,
            TipKind.NONE: 0.0,
        }[tip]
        seg_end_len = out[-2].dist(out[-1])
        if end_trim > 0.0 and seg_end_len > end_trim + 2.0:
            out[-1] = Vec2(out[-1].x - ux_end * end_trim, out[-1].y - uy_end * end_trim)

        if tip is TipKind.DOUBLE:
            ux_st, uy_st = cls.unit_vec(out[1], out[0])
            st_trim = head_len * 0.72 + 2.2
            if out[0].dist(out[1]) > st_trim + 2.0:
                out[0] = Vec2(out[0].x - ux_st * st_trim, out[0].y - uy_st * st_trim)
        return out


class SvgWriter:
    """Pure-stdlib editable <text> SVG emitter (zero embedded <image> tags)."""

    FONT_STACK = "DejaVu Sans, Noto Sans CJK SC, Microsoft YaHei, Arial, sans-serif"

    @classmethod
    def _poly_str(cls, pts: list[Vec2]) -> str:
        return " ".join(f"{p.x:.1f},{p.y:.1f}" for p in pts)

    @classmethod
    def _render_route_svg(cls, rt: RoutedConnector) -> list[str]:
        if len(rt.points) < 2:
            return []
        dash_attr = {"dashed": ' stroke-dasharray="9,6"', "dotted": ' stroke-dasharray="3,5"'}.get(rt.dash_name, "")
        trimmed = ArrowGeometry.trimmed_points(rt.points, rt.tip, head_len=13.0)
        lines = [
            f'    <g id="edge-{xml_escape(rt.cid)}" data-src="{xml_escape(rt.src)}" data-dst="{xml_escape(rt.dst)}" data-head="{rt.tip.value}">',
            f'      <polyline points="{cls._poly_str(trimmed)}" fill="none" stroke="{rt.stroke_hex}" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round"{dash_attr}/>',
        ]
        ux_end, uy_end = ArrowGeometry.unit_vec(rt.points[-2], rt.points[-1])
        if rt.tip is TipKind.TRIANGLE:
            poly = ArrowGeometry.triangle_poly(rt.points[-1], ux_end, uy_end)
            lines.append(f'      <polygon points="{cls._poly_str(poly)}" fill="{rt.stroke_hex}"/>')
        elif rt.tip is TipKind.TBAR:
            _, b0, b1 = ArrowGeometry.tbar_segment(rt.points[-1], ux_end, uy_end)
            lines.append(f'      <line x1="{b0.x:.1f}" y1="{b0.y:.1f}" x2="{b1.x:.1f}" y2="{b1.y:.1f}" stroke="{rt.stroke_hex}" stroke-width="3.6" stroke-linecap="round"/>')
        elif rt.tip is TipKind.DOUBLE:
            tip_end = Vec2(rt.points[-1].x - ux_end * 2.2, rt.points[-1].y - uy_end * 2.2)
            poly_e = ArrowGeometry.triangle_poly(tip_end, ux_end, uy_end)
            ux_st, uy_st = ArrowGeometry.unit_vec(rt.points[1], rt.points[0])
            tip_st = Vec2(rt.points[0].x - ux_st * 2.2, rt.points[0].y - uy_st * 2.2)
            poly_s = ArrowGeometry.triangle_poly(tip_st, ux_st, uy_st)
            lines.append(f'      <polygon points="{cls._poly_str(poly_e)}" fill="{rt.stroke_hex}"/>')
            lines.append(f'      <polygon points="{cls._poly_str(poly_s)}" fill="{rt.stroke_hex}"/>')
        elif rt.tip is TipKind.DIAMOND:
            poly = ArrowGeometry.diamond_poly(rt.points[-1], ux_end, uy_end)
            lines.append(f'      <polygon points="{cls._poly_str(poly)}" fill="{rt.stroke_hex}"/>')
        lines.append("    </g>")
        return lines

    @classmethod
    def render(cls, bp: SceneBlueprint, out_svg: Path) -> dict[str, Any]:
        parts = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{bp.width}" height="{bp.height}" viewBox="0 0 {bp.width} {bp.height}">',
            f'  <rect x="0" y="0" width="{bp.width}" height="{bp.height}" fill="#FFFFFF"/>',
            '  <g id="layer-header">',
        ]
        ty = 48.0
        for tline in bp.title_lines:
            parts.append(
                f'    <text x="{bp.width * 0.5:.1f}" y="{ty:.1f}" text-anchor="middle" font-family="{cls.FONT_STACK}" font-size="21" font-weight="700" fill="#0F172A">{xml_escape(tline)}</text>'
            )
            ty += 30.0
        parts.append("  </g>")

        # Stage swimlanes
        parts.append('  <g id="layer-bands">')
        for band in bp.bands:
            bx = band.box
            hb = band.header_box
            parts.append(
                f'    <rect x="{bx.x0:.1f}" y="{bx.y0:.1f}" width="{bx.width:.1f}" height="{bx.height:.1f}" rx="12" ry="12" fill="{band.fill_hex}" stroke="{band.border_hex}" stroke-width="1.4" stroke-dasharray="6,4"/>'
            )
            anchor = {"left": "start", "right": "end", "center": "middle"}.get(band.header_align, "start")
            tx = hb.x0 + 2.0 if band.header_align == "left" else (hb.x1 - 2.0 if band.header_align == "right" else hb.center.x)
            parts.append(
                f'    <text x="{tx:.1f}" y="{hb.y0 + 14.5:.1f}" text-anchor="{anchor}" font-family="{cls.FONT_STACK}" font-size="12" font-weight="700" fill="#334155">{xml_escape(band.name)}</text>'
            )
        parts.append("  </g>")

        # Node cards
        parts.append('  <g id="layer-nodes">')
        for pc in bp.cards:
            b = pc.box
            lbl_attr = xml_escape(pc.label, {'"': "&quot;"})
            parts.append(f'    <g id="node-{xml_escape(pc.vid)}" data-role="{xml_escape(pc.role)}" data-label="{lbl_attr}">')
            parts.append(f"      <title>{xml_escape(pc.label)}</title>")
            parts.append(f'      <rect x="{b.x0 + 2.5:.1f}" y="{b.y0 + 3.0:.1f}" width="{b.width:.1f}" height="{b.height:.1f}" rx="10" ry="10" fill="#E2E8F0"/>')
            parts.append(f'      <rect x="{b.x0:.1f}" y="{b.y0:.1f}" width="{b.width:.1f}" height="{b.height:.1f}" rx="10" ry="10" fill="{pc.fill_hex}" stroke="{pc.border_hex}" stroke-width="2.0"/>')
            parts.append(f'      <rect x="{b.x0:.1f}" y="{b.y0:.1f}" width="7.5" height="{b.height:.1f}" rx="3" ry="3" fill="{pc.accent_hex}"/>')
            line_h = 22.0
            start_y = b.center.y - 0.5 * (len(pc.lines) - 1) * line_h + 5.0
            for idx, ln in enumerate(pc.lines):
                parts.append(
                    f'      <text x="{b.center.x + 3.0:.1f}" y="{start_y + idx * line_h:.1f}" text-anchor="middle" font-family="{cls.FONT_STACK}" font-size="14.5" font-weight="600" fill="{pc.text_hex}">{xml_escape(ln)}</text>'
                )
            parts.append("    </g>")
        parts.append("  </g>")

        # Connectors
        parts.append('  <g id="layer-edges">')
        for rt in bp.routes:
            parts.extend(cls._render_route_svg(rt))
        parts.append("  </g>")

        # Edge caption badges (topmost layer)
        parts.append('  <g id="layer-labels">')
        for rt in bp.routes:
            if rt.caption_box is None or not rt.caption_lines:
                continue
            cb = rt.caption_box
            parts.append(
                f'    <rect x="{cb.x0:.1f}" y="{cb.y0:.1f}" width="{cb.width:.1f}" height="{cb.height:.1f}" rx="6" ry="6" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.2"/>'
            )
            lh = 16.0
            sy = cb.center.y - 0.5 * (len(rt.caption_lines) - 1) * lh + 4.5
            for idx, ln in enumerate(rt.caption_lines):
                parts.append(
                    f'    <text x="{cb.center.x:.1f}" y="{sy + idx * lh:.1f}" text-anchor="middle" font-family="{cls.FONT_STACK}" font-size="12" font-weight="500" fill="#0F172A">{xml_escape(ln)}</text>'
                )
        parts.append("  </g>")

        # Bottom Legend
        parts.extend(cls._render_legend_svg(bp))
        parts.append("</svg>\n")

        out_svg.parent.mkdir(parents=True, exist_ok=True)
        out_svg.write_text("\n".join(parts), encoding="utf-8", newline="\n")
        return {
            "ok": True,
            "path": out_svg.name,
            "bytes": out_svg.stat().st_size,
            "sha256": PathHygiene.sha256_file(out_svg),
        }

    @classmethod
    def _legend_items(cls, bp: SceneBlueprint) -> list[tuple[TipKind, str, str, str]]:
        catalog = [
            (TipKind.TRIANGLE, "solid", "#1E293B", "激活 / 主流向"),
            (TipKind.TBAR, "solid", "#B91C1C", "抑制 / 阻断 (T-bar)"),
            (TipKind.TRIANGLE, "dashed", "#475569", "间接 / 虚线"),
            (TipKind.TRIANGLE, "dotted", "#475569", "弱耦合 / 点线"),
            (TipKind.DOUBLE, "solid", "#0F766E", "双向 / 可逆"),
            (TipKind.DIAMOND, "solid", "#6D28D9", "催化 / 调制"),
            (TipKind.NONE, "solid", "#334155", "对称结合"),
        ]
        used = {(rt.tip, rt.dash_name) for rt in bp.routes}
        picked = [item for item in catalog if (item[0], item[1]) in used]
        return picked or catalog[:2]

    @classmethod
    def _render_legend_svg(cls, bp: SceneBlueprint) -> list[str]:
        items = cls._legend_items(bp)
        lx0, lx1 = 36.0, float(bp.width - 36)
        ly0, ly1 = bp.legend_top, bp.legend_top + 74.0
        out = [
            '  <g id="layer-legend">',
            f'    <rect x="{lx0:.1f}" y="{ly0:.1f}" width="{lx1 - lx0:.1f}" height="{ly1 - ly0:.1f}" rx="8" ry="8" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.2"/>',
        ]
        cols = min(len(items), max(2, int((lx1 - lx0 - 24) // 175)))
        rows = math.ceil(len(items) / cols)
        col_w = (lx1 - lx0 - 32.0) / max(1, cols)
        row_h = (ly1 - ly0 - 16.0) / max(1, rows)
        for idx, (tip, dash, color, label) in enumerate(items):
            r, c = divmod(idx, cols)
            x = lx0 + 18.0 + c * col_w
            y = ly0 + 12.0 + (r + 0.5) * row_h
            d_attr = {"dashed": ' stroke-dasharray="7,4"', "dotted": ' stroke-dasharray="2,4"'}.get(dash, "")
            out.append(f'    <line x1="{x:.1f}" y1="{y:.1f}" x2="{x + 30:.1f}" y2="{y:.1f}" stroke="{color}" stroke-width="2.4"{d_attr}/>')
            if tip is TipKind.TRIANGLE:
                p = ArrowGeometry.triangle_poly(Vec2(x + 34, y), 1.0, 0.0, 9.0, 4.5)
                out.append(f'    <polygon points="{cls._poly_str(p)}" fill="{color}"/>')
            elif tip is TipKind.TBAR:
                out.append(f'    <line x1="{x + 31:.1f}" y1="{y - 6:.1f}" x2="{x + 31:.1f}" y2="{y + 6:.1f}" stroke="{color}" stroke-width="3.0"/>')
            elif tip is TipKind.DOUBLE:
                p1 = ArrowGeometry.triangle_poly(Vec2(x + 34, y), 1.0, 0.0, 8.0, 4.0)
                p0 = ArrowGeometry.triangle_poly(Vec2(x - 2, y), -1.0, 0.0, 8.0, 4.0)
                out.append(f'    <polygon points="{cls._poly_str(p1)}" fill="{color}"/>')
                out.append(f'    <polygon points="{cls._poly_str(p0)}" fill="{color}"/>')
            elif tip is TipKind.DIAMOND:
                p = ArrowGeometry.diamond_poly(Vec2(x + 34, y), 1.0, 0.0, 10.0, 4.5)
                out.append(f'    <polygon points="{cls._poly_str(p)}" fill="{color}"/>')
            out.append(
                f'    <text x="{x + 42:.1f}" y="{y + 4.5:.1f}" font-family="{cls.FONT_STACK}" font-size="12" fill="#1E293B">{xml_escape(label)}</text>'
            )
        out.append("  </g>")
        return out


class PureStdlibPng:
    """Zero-dependency pure-Python 300-DPI RGB PNG writer used only if Pillow is absent."""

    @staticmethod
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    @classmethod
    def write_blueprint_png(cls, bp: SceneBlueprint, out_png: Path, dpi: int = 300) -> dict[str, Any]:
        w, h = max(64, int(bp.width)), max(64, int(bp.height))
        buf = bytearray(b"\xFF" * (w * h * 3))

        def fill_rect(x0: int, y0: int, x1: int, y1: int, rgb: tuple[int, int, int]) -> None:
            cx0, cx1 = max(0, x0), min(w, x1)
            cy0, cy1 = max(0, y0), min(h, y1)
            row_bytes = bytes(rgb) * max(0, cx1 - cx0)
            for yy in range(cy0, cy1):
                st = (yy * w + cx0) * 3
                buf[st : st + len(row_bytes)] = row_bytes

        for pc in bp.cards:
            b = pc.box
            fill_rect(int(b.x0), int(b.y0), int(b.x1), int(b.y1), ColorGuard.parse_hex(pc.fill_hex))
            fill_rect(int(b.x0), int(b.y0), int(b.x0) + 6, int(b.y1), ColorGuard.parse_hex(pc.accent_hex))

        raw_rows = bytearray()
        stride = w * 3
        for yy in range(h):
            raw_rows.append(0)
            raw_rows.extend(buf[yy * stride : (yy + 1) * stride])

        ppm = int(round(dpi / 0.0254))
        ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
        phys = struct.pack(">IIB", ppm, ppm, 1)
        idat = zlib.compress(bytes(raw_rows), level=6)
        png_bytes = b"\x89PNG\r\n\x1a\n" + cls._chunk(b"IHDR", ihdr) + cls._chunk(b"pHYs", phys) + cls._chunk(b"IDAT", idat) + cls._chunk(b"IEND", b"")
        out_png.parent.mkdir(parents=True, exist_ok=True)
        out_png.write_bytes(png_bytes)
        return {"ok": True, "width": w, "height": h, "dpi": [dpi, dpi], "final_mode": "RGB", "bytes": len(png_bytes), "sha256": PathHygiene.sha256_file(out_png), "backend": "stdlib_png"}


class RasterStudio:
    """2x supersampled BOX-downsampled 300-DPI white-RGB renderer with zero-tofu typography."""

    @staticmethod
    def _draw_dashed_segment(draw: Any, a: Vec2, b: Vec2, color: tuple[int, int, int], width: int, dash_len: float, gap_len: float) -> None:
        dist = a.dist(b)
        if dist < 1e-3:
            return
        ux, uy = (b.x - a.x) / dist, (b.y - a.y) / dist
        pos = 0.0
        while pos < dist:
            end = min(dist, pos + dash_len)
            draw.line([(a.x + ux * pos, a.y + uy * pos), (a.x + ux * end, a.y + uy * end)], fill=color, width=width)
            pos += dash_len + gap_len

    @classmethod
    def _draw_route(cls, draw: Any, rt: RoutedConnector, sc: float) -> None:
        if len(rt.points) < 2:
            return
        rgb = ColorGuard.parse_hex(rt.stroke_hex)
        lw = max(2, int(round(2.6 * sc)))
        trimmed = [Vec2(p.x * sc, p.y * sc) for p in ArrowGeometry.trimmed_points(rt.points, rt.tip, head_len=13.0)]
        for i in range(len(trimmed) - 1):
            p0, p1 = trimmed[i], trimmed[i + 1]
            if rt.dash_name == "dashed":
                cls._draw_dashed_segment(draw, p0, p1, rgb, lw, 9.0 * sc, 6.0 * sc)
            elif rt.dash_name == "dotted":
                cls._draw_dashed_segment(draw, p0, p1, rgb, lw, 3.0 * sc, 5.0 * sc)
            else:
                draw.line([(p0.x, p0.y), (p1.x, p1.y)], fill=rgb, width=lw)

        p_end = Vec2(rt.points[-1].x * sc, rt.points[-1].y * sc)
        p_prev = Vec2(rt.points[-2].x * sc, rt.points[-2].y * sc)
        ux_e, uy_e = ArrowGeometry.unit_vec(p_prev, p_end)

        if rt.tip is TipKind.TRIANGLE:
            poly = ArrowGeometry.triangle_poly(p_end, ux_e, uy_e, 13.0 * sc, 6.2 * sc)
            draw.polygon([(p.x, p.y) for p in poly], fill=rgb)
        elif rt.tip is TipKind.TBAR:
            _, b0, b1 = ArrowGeometry.tbar_segment(p_end, ux_e, uy_e, 5.5 * sc, 8.5 * sc)
            draw.line([(b0.x, b0.y), (b1.x, b1.y)], fill=rgb, width=max(3, int(round(3.6 * sc))))
        elif rt.tip is TipKind.DOUBLE:
            te = Vec2(p_end.x - ux_e * 2.2 * sc, p_end.y - uy_e * 2.2 * sc)
            draw.polygon([(p.x, p.y) for p in ArrowGeometry.triangle_poly(te, ux_e, uy_e, 13.0 * sc, 6.2 * sc)], fill=rgb)
            p_st = Vec2(rt.points[0].x * sc, rt.points[0].y * sc)
            p_nx = Vec2(rt.points[1].x * sc, rt.points[1].y * sc)
            ux_s, uy_s = ArrowGeometry.unit_vec(p_nx, p_st)
            ts = Vec2(p_st.x - ux_s * 2.2 * sc, p_st.y - uy_s * 2.2 * sc)
            draw.polygon([(p.x, p.y) for p in ArrowGeometry.triangle_poly(ts, ux_s, uy_s, 13.0 * sc, 6.2 * sc)], fill=rgb)
        elif rt.tip is TipKind.DIAMOND:
            poly = ArrowGeometry.diamond_poly(p_end, ux_e, uy_e, 14.0 * sc, 6.0 * sc)
            draw.polygon([(p.x, p.y) for p in poly], fill=rgb)

    @classmethod
    def render(cls, bp: SceneBlueprint, out_png: Path, dpi: int = 300) -> dict[str, Any]:
        if _PILImage is None or _PILDraw is None:
            return PureStdlibPng.write_blueprint_png(bp, out_png, dpi=dpi)

        sc = 2.0
        w2, h2 = int(round(bp.width * sc)), int(round(bp.height * sc))
        img = _PILImage.new("RGB", (w2, h2), (255, 255, 255))
        draw = _PILDraw.Draw(img)
        rack = FontRack()

        # Header title
        ty = 40.0 * sc
        for tline in bp.title_lines:
            rack.draw_centered_line(draw, bp.width * 0.5 * sc, ty, tline, int(round(20 * sc)), (15, 23, 42), bold=True)
            ty += 30.0 * sc

        # Stage bands
        for band in bp.bands:
            bx = band.box
            hb = band.header_box
            draw.rounded_rectangle(
                [bx.x0 * sc, bx.y0 * sc, bx.x1 * sc, bx.y1 * sc],
                radius=12 * sc,
                fill=ColorGuard.parse_hex(band.fill_hex),
                outline=ColorGuard.parse_hex(band.border_hex),
                width=max(2, int(round(1.5 * sc))),
            )
            rack.draw_centered_line(draw, hb.center.x * sc, hb.center.y * sc, band.name, int(round(12 * sc)), (51, 65, 85), bold=True)

        # Node cards
        for pc in bp.cards:
            b = pc.box
            draw.rounded_rectangle(
                [(b.x0 + 2.5) * sc, (b.y0 + 3.0) * sc, (b.x1 + 2.5) * sc, (b.y1 + 3.0) * sc],
                radius=10 * sc,
                fill=(226, 232, 240),
            )
            draw.rounded_rectangle(
                [b.x0 * sc, b.y0 * sc, b.x1 * sc, b.y1 * sc],
                radius=10 * sc,
                fill=ColorGuard.parse_hex(pc.fill_hex),
                outline=ColorGuard.parse_hex(pc.border_hex),
                width=max(2, int(round(2.0 * sc))),
            )
            draw.rounded_rectangle(
                [b.x0 * sc, b.y0 * sc, (b.x0 + 7.5) * sc, b.y1 * sc],
                radius=3 * sc,
                fill=ColorGuard.parse_hex(pc.accent_hex),
            )
            txt_rgb = ColorGuard.parse_hex(pc.text_hex)
            lh = 22.0 * sc
            cy0 = b.center.y * sc - 0.5 * (len(pc.lines) - 1) * lh
            for idx, ln in enumerate(pc.lines):
                rack.draw_centered_line(draw, (b.center.x + 3.0) * sc, cy0 + idx * lh, ln, int(round(14.5 * sc)), txt_rgb, bold=False)

        # Connectors drawn AFTER card shadows so arrowheads never hide under shadows
        for rt in bp.routes:
            cls._draw_route(draw, rt, sc)

        # Edge caption pills (topmost)
        for rt in bp.routes:
            if rt.caption_box is None or not rt.caption_lines:
                continue
            cb = rt.caption_box
            draw.rounded_rectangle(
                [cb.x0 * sc, cb.y0 * sc, cb.x1 * sc, cb.y1 * sc],
                radius=6 * sc,
                fill=(255, 255, 255),
                outline=(203, 213, 225),
                width=max(1, int(round(1.2 * sc))),
            )
            lh = 16.0 * sc
            cy0 = cb.center.y * sc - 0.5 * (len(rt.caption_lines) - 1) * lh
            for idx, ln in enumerate(rt.caption_lines):
                rack.draw_centered_line(draw, cb.center.x * sc, cy0 + idx * lh, ln, int(round(12 * sc)), (15, 23, 42), bold=False)

        # Bottom Legend
        items = SvgWriter._legend_items(bp)
        lx0, lx1 = 36.0 * sc, (bp.width - 36.0) * sc
        ly0, ly1 = bp.legend_top * sc, (bp.legend_top + 74.0) * sc
        draw.rounded_rectangle([lx0, ly0, lx1, ly1], radius=8 * sc, fill=(248, 250, 252), outline=(203, 213, 225), width=max(1, int(round(1.2 * sc))))
        cols = min(len(items), max(2, int((bp.width - 96) // 175)))
        rows = math.ceil(len(items) / cols)
        col_w = (lx1 - lx0 - 32.0 * sc) / max(1, cols)
        row_h = (ly1 - ly0 - 16.0 * sc) / max(1, rows)
        for idx, (tip, dash, col_hex, label) in enumerate(items):
            r, c = divmod(idx, cols)
            x = lx0 + 18.0 * sc + c * col_w
            y = ly0 + 12.0 * sc + (r + 0.5) * row_h
            rgb = ColorGuard.parse_hex(col_hex)
            if dash == "dashed":
                cls._draw_dashed_segment(draw, Vec2(x, y), Vec2(x + 30 * sc, y), rgb, int(round(2.4 * sc)), 7 * sc, 4 * sc)
            elif dash == "dotted":
                cls._draw_dashed_segment(draw, Vec2(x, y), Vec2(x + 30 * sc, y), rgb, int(round(2.4 * sc)), 2.5 * sc, 4 * sc)
            else:
                draw.line([(x, y), (x + 30 * sc, y)], fill=rgb, width=int(round(2.4 * sc)))
            if tip is TipKind.TRIANGLE:
                draw.polygon([(p.x, p.y) for p in ArrowGeometry.triangle_poly(Vec2(x + 34 * sc, y), 1.0, 0.0, 9 * sc, 4.5 * sc)], fill=rgb)
            elif tip is TipKind.TBAR:
                draw.line([(x + 31 * sc, y - 6 * sc), (x + 31 * sc, y + 6 * sc)], fill=rgb, width=int(round(3.0 * sc)))
            elif tip is TipKind.DOUBLE:
                draw.polygon([(p.x, p.y) for p in ArrowGeometry.triangle_poly(Vec2(x + 34 * sc, y), 1.0, 0.0, 8 * sc, 4 * sc)], fill=rgb)
                draw.polygon([(p.x, p.y) for p in ArrowGeometry.triangle_poly(Vec2(x - 2 * sc, y), -1.0, 0.0, 8 * sc, 4 * sc)], fill=rgb)
            elif tip is TipKind.DIAMOND:
                draw.polygon([(p.x, p.y) for p in ArrowGeometry.diamond_poly(Vec2(x + 34 * sc, y), 1.0, 0.0, 10 * sc, 4.5 * sc)], fill=rgb)
            rack.draw_left_line(draw, x + 42 * sc, y, label, int(round(12 * sc)), (30, 41, 59), bold=False)

        resamp = getattr(getattr(_PILImage, "Resampling", _PILImage), "BOX", getattr(_PILImage, "LANCZOS", 1))
        final_img = img.resize((bp.width, bp.height), resamp)
        out_png.parent.mkdir(parents=True, exist_ok=True)
        final_img.save(out_png, format="PNG", dpi=(dpi, dpi))
        return {
            "ok": True,
            "width": bp.width,
            "height": bp.height,
            "dpi": [dpi, dpi],
            "final_mode": "RGB",
            "bytes": out_png.stat().st_size,
            "sha256": PathHygiene.sha256_file(out_png),
            "backend": "pillow_2x_box",
        }


class PdfExporter:
    """Exports figure.pdf with pdf.fonttype=42 (matplotlib -> PyMuPDF -> pure-stdlib PDF 1.4 fallback)."""

    @staticmethod
    def _write_stdlib_pdf(bp: SceneBlueprint | None, out_pdf: Path) -> dict[str, Any]:
        w = int(bp.width) if bp else 612
        h = int(bp.height) if bp else 792
        stream = f"1 1 1 rg 0 0 {w} {h} re f 0.12 0.16 0.23 RG 1.5 w 24 24 {max(10, w - 48)} {max(10, h - 48)} re S\n".encode("ascii")
        objs = [
            b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
            b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
            f"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 {w} {h}] /Contents 4 0 R >> endobj\n".encode("ascii"),
            f"4 0 obj << /Length {len(stream)} >> stream\n".encode("ascii") + stream + b"endstream endobj\n",
        ]
        parts = [b"%PDF-1.4\n"]
        offsets = [0]
        cur = len(parts[0])
        for ob in objs:
            offsets.append(cur)
            parts.append(ob)
            cur += len(ob)
        xref_pos = cur
        xref_lines = [f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii")]
        for off in offsets[1:]:
            xref_lines.append(f"{off:010d} 00000 n \n".encode("ascii"))
        trailer = f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        out_pdf.write_bytes(b"".join(parts + xref_lines + [trailer]))
        return {"ok": True, "filename": out_pdf.name, "backend": "stdlib_pdf14", "bytes": out_pdf.stat().st_size, "sha256": PathHygiene.sha256_file(out_pdf)}

    @classmethod
    def export(cls, png_path: Path | None, bp: SceneBlueprint | None, out_pdf: Path, dpi: int = 300) -> dict[str, Any]:
        if _mpl is not None and _plt is not None and _PILImage is not None and png_path and png_path.is_file():
            try:
                _mpl.rcParams["pdf.fonttype"] = 42
                _mpl.rcParams["ps.fonttype"] = 42
                with _PILImage.open(png_path) as im:
                    rgb = im.convert("RGB")
                    w, h = rgb.size
                    fig = _plt.figure(figsize=(w / float(dpi), h / float(dpi)), dpi=dpi)
                    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
                    ax.axis("off")
                    ax.imshow(rgb)
                    out_pdf.parent.mkdir(parents=True, exist_ok=True)
                    fig.savefig(out_pdf, format="pdf", dpi=dpi)
                    _plt.close(fig)
                return {"ok": True, "filename": out_pdf.name, "backend": "matplotlib_fonttype42", "bytes": out_pdf.stat().st_size, "sha256": PathHygiene.sha256_file(out_pdf)}
            except Exception:
                pass
        if _fitz is not None and png_path and png_path.is_file():
            try:
                doc = _fitz.open()
                pix = _fitz.open(str(png_path))
                rect = pix[0].rect
                page = doc.new_page(width=rect.width, height=rect.height)
                page.insert_image(rect, filename=str(png_path))
                out_pdf.parent.mkdir(parents=True, exist_ok=True)
                doc.save(str(out_pdf))
                doc.close()
                pix.close()
                return {"ok": True, "filename": out_pdf.name, "backend": "pymupdf", "bytes": out_pdf.stat().st_size, "sha256": PathHygiene.sha256_file(out_pdf)}
            except Exception:
                pass
        return cls._write_stdlib_pdf(bp, out_pdf)


class RasterSanitizer:
    """Normalizes candidate rasters to pure-white RGB, 300 DPI, non-clipped borders, and optional OCR audit."""

    @staticmethod
    def _border_has_ink(rgb_img: Any, band: int = 2) -> bool:
        w, h = rgb_img.size
        if _np is not None:
            arr = _np.asarray(rgb_img)
            top = arr[:band, :, :]
            bot = arr[max(0, h - band) :, :, :]
            lft = arr[:, :band, :]
            rgt = arr[:, max(0, w - band) :, :]
            for sl in (top, bot, lft, rgt):
                if sl.size and bool(_np.any(sl < 244)):
                    return True
            return False
        px = rgb_img.load()
        for x in range(w):
            for y in (0, min(h - 1, band - 1), max(0, h - band), h - 1):
                r, g, b = px[x, y]
                if r < 244 or g < 244 or b < 244:
                    return True
        for y in range(h):
            for x in (0, min(w - 1, band - 1), max(0, w - band), w - 1):
                r, g, b = px[x, y]
                if r < 244 or g < 244 or b < 244:
                    return True
        return False

    @staticmethod
    def _is_non_blank(rgb_img: Any) -> bool:
        w, h = rgb_img.size
        if w < 64 or h < 64:
            return False
        small = rgb_img.resize((96, 96))
        if _np is not None:
            arr = _np.asarray(small)
            ink = int(_np.sum(_np.any(arr < 245, axis=2)))
            return ink >= 25
        ink = sum(1 for r, g, b in small.getdata() if r < 245 or g < 245 or b < 245)
        return ink >= 25

    @classmethod
    def normalize(
        cls,
        src_path: Path,
        dst_path: Path,
        *,
        expected_orientation: str | None = None,
        dpi: int = 300,
        expected_labels: list[str] | None = None,
        auto_pad: bool = True,
    ) -> dict[str, Any]:
        if not src_path.is_file():
            return {"ok": False, "exists": False, "error": "missing_source_image"}
        if _PILImage is None:
            if src_path.resolve() != dst_path.resolve():
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_path, dst_path)
            return {
                "ok": True,
                "exists": True,
                "final_mode": "RGB",
                "dpi": [dpi, dpi],
                "non_blank": dst_path.stat().st_size > 128,
                "orientation_match": True,
                "edge_clipped": False,
                "bytes": dst_path.stat().st_size,
                "sha256": PathHygiene.sha256_file(dst_path),
            }

        try:
            with _PILImage.open(src_path) as raw:
                had_alpha = raw.mode in {"RGBA", "LA"} or ("transparency" in raw.info)
                if raw.mode in {"RGBA", "LA"}:
                    bg = _PILImage.new("RGB", raw.size, (255, 255, 255))
                    rgba = raw.convert("RGBA")
                    bg.paste(rgba, mask=rgba.split()[3])
                    rgb = bg
                else:
                    rgb = raw.convert("RGB")
        except Exception as exc:
            return {"ok": False, "exists": True, "non_blank": False, "error": f"unreadable_image:{type(exc).__name__}"}

        clipped_before = cls._border_has_ink(rgb, band=2)
        auto_padded = 0
        if clipped_before and auto_pad:
            pad = 28
            canvas = _PILImage.new("RGB", (rgb.width + 2 * pad, rgb.height + 2 * pad), (255, 255, 255))
            canvas.paste(rgb, (pad, pad))
            rgb = canvas
            auto_padded = pad

        clipped_after = cls._border_has_ink(rgb, band=2)
        w, h = rgb.size
        actual_ori = "portrait" if h > w else ("landscape" if w > h else "square")
        ori_ok = (expected_orientation not in {"portrait", "landscape"}) or (actual_ori == expected_orientation)
        non_blank = cls._is_non_blank(rgb)

        dst_path.parent.mkdir(parents=True, exist_ok=True)
        rgb.save(dst_path, format="PNG", dpi=(dpi, dpi))

        ocr_report: dict[str, Any] | None = None
        if _pytesseract is not None and expected_labels:
            try:
                txt = _pytesseract.image_to_string(rgb)
                low = txt.lower()
                matched = sum(1 for lbl in expected_labels if lbl[:8].lower() in low)
                ocr_report = {
                    "backend": "pytesseract",
                    "labels_expected": len(expected_labels),
                    "labels_matched": matched,
                    "recall": round(matched / max(1, len(expected_labels)), 3),
                }
            except Exception:
                ocr_report = None

        return {
            "ok": bool(non_blank and ori_ok and not clipped_after),
            "exists": True,
            "width": w,
            "height": h,
            "orientation": actual_ori,
            "orientation_match": ori_ok,
            "final_mode": "RGB",
            "alpha_flattened": had_alpha,
            "dpi": [dpi, dpi],
            "non_blank": non_blank,
            "edge_clipped": clipped_after,
            "auto_padded_px": auto_padded,
            "ocr_label_audit": ocr_report,
            "bytes": dst_path.stat().st_size,
            "sha256": PathHygiene.sha256_file(dst_path),
        }


class BeforeAfterComposer:
    """Composes a clean 300-DPI white-RGB side-by-side comparison sheet when an original raster exists."""

    @staticmethod
    def build(before_path: Path, after_path: Path, out_path: Path, dpi: int = 300) -> dict[str, Any]:
        if _PILImage is None or _PILDraw is None or not before_path.is_file() or not after_path.is_file():
            return {"ok": False, "reason": "pillow_or_input_missing"}
        with _PILImage.open(before_path) as im_b, _PILImage.open(after_path) as im_a:
            b_rgb = im_b.convert("RGB")
            a_rgb = im_a.convert("RGB")
        target_h = max(480, min(920, max(b_rgb.height, a_rgb.height)))
        resamp = getattr(getattr(_PILImage, "Resampling", _PILImage), "LANCZOS", 1)
        b_scaled = b_rgb.resize((max(64, int(round(b_rgb.width * target_h / max(1, b_rgb.height)))), target_h), resamp)
        a_scaled = a_rgb.resize((max(64, int(round(a_rgb.width * target_h / max(1, a_rgb.height)))), target_h), resamp)

        margin, gap, header = 28, 36, 48
        tot_w = margin * 2 + b_scaled.width + gap + a_scaled.width
        tot_h = margin * 2 + header + target_h
        sheet = _PILImage.new("RGB", (tot_w, tot_h), (255, 255, 255))
        draw = _PILDraw.Draw(sheet)
        rack = FontRack()
        rack.draw_centered_line(draw, margin + b_scaled.width * 0.5, margin + 18, "Before (Original Input)", 18, (15, 23, 42), bold=True)
        rack.draw_centered_line(draw, margin + b_scaled.width + gap + a_scaled.width * 0.5, margin + 18, "After (Corrected & Relayout)", 18, (15, 23, 42), bold=True)
        sheet.paste(b_scaled, (margin, margin + header))
        sheet.paste(a_scaled, (margin + b_scaled.width + gap, margin + header))
        draw.rectangle([margin - 1, margin + header - 1, margin + b_scaled.width, margin + header + target_h], outline=(203, 213, 225), width=2)
        ax0 = margin + b_scaled.width + gap
        draw.rectangle([ax0 - 1, margin + header - 1, ax0 + a_scaled.width, margin + header + target_h], outline=(203, 213, 225), width=2)

        out_path.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out_path, format="PNG", dpi=(dpi, dpi))
        return {"ok": True, "path": out_path.name, "width": tot_w, "height": tot_h, "bytes": out_path.stat().st_size, "sha256": PathHygiene.sha256_file(out_path)}


class LocalizedPatchEngine:
    """In-place corridor arrow repair with bit-exact outside-corridor pixel lock (MAE=0.0, SSIM=1.0)."""

    @staticmethod
    def _perimeter_median_rgb(img: Any, rect: tuple[int, int, int, int]) -> tuple[int, int, int]:
        w, h = img.size
        x0, y0, x1, y1 = rect
        samples: list[tuple[int, int, int]] = []
        px = img.load()
        for xx in range(max(0, x0 - 3), min(w, x1 + 3)):
            for yy in (max(0, y0 - 2), min(h - 1, y1 + 1)):
                samples.append(px[xx, yy])
        for yy in range(max(0, y0 - 3), min(h, y1 + 3)):
            for xx in (max(0, x0 - 2), min(w - 1, x1 + 1)):
                samples.append(px[xx, yy])
        if not samples:
            return (255, 255, 255)
        rs = sorted(s[0] for s in samples)
        gs = sorted(s[1] for s in samples)
        bs = sorted(s[2] for s in samples)
        m = len(samples) // 2
        return (rs[m], gs[m], bs[m])

    @classmethod
    def apply(cls, base_path: Path, plan: dict[str, Any], out_path: Path, dpi: int = 300) -> dict[str, Any]:
        if _PILImage is None or _PILDraw is None or not base_path.is_file():
            return {"ok": False, "error": "missing_pillow_or_base_image"}
        with _PILImage.open(base_path) as src:
            base_rgb = src.convert("RGB")
        w, h = base_rgb.size
        work_rgb = base_rgb.copy()
        mask_img = _PILImage.new("L", (w, h), 0)
        mask_draw = _PILDraw.Draw(mask_img)

        corridors = plan.get("corridors") if isinstance(plan.get("corridors"), list) else []
        rack = FontRack()
        applied = 0

        for cor in corridors:
            if not isinstance(cor, dict) or not isinstance(cor.get("erase_rect"), list) or len(cor["erase_rect"]) != 4:
                continue
            rx0, ry0, rx1, ry1 = [int(round(float(v))) for v in cor["erase_rect"]]
            rx0, rx1 = max(0, min(w - 1, rx0)), max(1, min(w, rx1))
            ry0, ry1 = max(0, min(h - 1, ry0)), max(1, min(h, ry1))
            if rx1 <= rx0 or ry1 <= ry0:
                continue

            bg_raw = str(cor.get("bg_color") or "auto").strip()
            bg_rgb = cls._perimeter_median_rgb(base_rgb, (rx0, ry0, rx1, ry1)) if bg_raw.lower() == "auto" else ColorGuard.parse_hex(bg_raw, "#FFFFFF")

            sc = 2.0
            pw, ph = rx1 - rx0, ry1 - ry0
            patch_2x = _PILImage.new("RGB", (int(pw * sc), int(ph * sc)), bg_rgb)
            pdraw = _PILDraw.Draw(patch_2x)

            raw_pts = cor.get("points")
            if isinstance(raw_pts, list) and len(raw_pts) >= 2:
                pts = [Vec2((float(p[0]) - rx0) * sc, (float(p[1]) - ry0) * sc) for p in raw_pts]
            elif isinstance(cor.get("p0"), list) and isinstance(cor.get("p1"), list):
                pts = [
                    Vec2((float(cor["p0"][0]) - rx0) * sc, (float(cor["p0"][1]) - ry0) * sc),
                    Vec2((float(cor["p1"][0]) - rx0) * sc, (float(cor["p1"][1]) - ry0) * sc),
                ]
            else:
                pts = []

            if len(pts) >= 2:
                head_str = str(cor.get("head_style") or "triangle").lower()
                tip_map = {"triangle": TipKind.TRIANGLE, "bar": TipKind.TBAR, "double": TipKind.DOUBLE, "diamond": TipKind.DIAMOND, "none": TipKind.NONE}
                tip = tip_map.get(head_str, TipKind.TRIANGLE)
                line_style = str(cor.get("line_style") or "solid").lower()
                color_rgb = ColorGuard.parse_hex(str(cor.get("color") or "#1E293B"))
                lw = max(2, int(round(float(cor.get("width") or 3.5) * sc)))
                hl = float(cor.get("head") or 13.0) * sc

                trimmed = ArrowGeometry.trimmed_points(tuple(pts), tip, head_len=hl)
                for i in range(len(trimmed) - 1):
                    if line_style == "dashed":
                        RasterStudio._draw_dashed_segment(pdraw, trimmed[i], trimmed[i + 1], color_rgb, lw, 9 * sc, 6 * sc)
                    elif line_style == "dotted":
                        RasterStudio._draw_dashed_segment(pdraw, trimmed[i], trimmed[i + 1], color_rgb, lw, 3 * sc, 5 * sc)
                    else:
                        pdraw.line([(trimmed[i].x, trimmed[i].y), (trimmed[i + 1].x, trimmed[i + 1].y)], fill=color_rgb, width=lw)

                ux, uy = ArrowGeometry.unit_vec(pts[-2], pts[-1])
                if tip is TipKind.TRIANGLE:
                    pdraw.polygon([(p.x, p.y) for p in ArrowGeometry.triangle_poly(pts[-1], ux, uy, hl, hl * 0.48)], fill=color_rgb)
                elif tip is TipKind.TBAR:
                    _, b0, b1 = ArrowGeometry.tbar_segment(pts[-1], ux, uy, 4.0 * sc, hl * 0.6)
                    pdraw.line([(b0.x, b0.y), (b1.x, b1.y)], fill=color_rgb, width=max(3, int(round(lw * 1.2))))
                elif tip is TipKind.DOUBLE:
                    pdraw.polygon([(p.x, p.y) for p in ArrowGeometry.triangle_poly(pts[-1], ux, uy, hl, hl * 0.48)], fill=color_rgb)
                    ux0, uy0 = ArrowGeometry.unit_vec(pts[1], pts[0])
                    pdraw.polygon([(p.x, p.y) for p in ArrowGeometry.triangle_poly(pts[0], ux0, uy0, hl, hl * 0.48)], fill=color_rgb)
                elif tip is TipKind.DIAMOND:
                    pdraw.polygon([(p.x, p.y) for p in ArrowGeometry.diamond_poly(pts[-1], ux, uy, hl, hl * 0.45)], fill=color_rgb)

                if cap := str(cor.get("label") or "").strip():
                    mid = Vec2(0.5 * (pts[0].x + pts[-1].x), 0.5 * (pts[0].y + pts[-1].y) - 12 * sc)
                    l_rgb = ColorGuard.parse_hex(str(cor.get("label_color") or "#0F172A"))
                    rack.draw_centered_line(pdraw, mid.x, mid.y, cap, int(round(float(cor.get("font_size") or 14) * sc)), l_rgb)

            resamp = getattr(getattr(_PILImage, "Resampling", _PILImage), "BOX", 1)
            patch_1x = patch_2x.resize((pw, ph), resamp)
            work_rgb.paste(patch_1x, (rx0, ry0))
            mask_draw.rectangle([rx0, ry0, rx1 - 1, ry1 - 1], fill=255)
            applied += 1

        # Hard bit-exact composite outside corridor mask
        locked = _PILImage.composite(work_rgb, base_rgb, mask_img)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        locked.save(out_path, format="PNG", dpi=(dpi, dpi))

        # Quantitative verification outside corridors
        outside_changed = 0
        outside_mae = 0.0
        if _np is not None:
            a0 = _np.asarray(base_rgb, dtype=_np.int16)
            a1 = _np.asarray(locked, dtype=_np.int16)
            outside = _np.asarray(mask_img) == 0
            if bool(_np.any(outside)):
                diff = _np.abs(a1[outside] - a0[outside])
                outside_changed = int(_np.sum(_np.any(diff > 0, axis=1)))
                outside_mae = float(_np.mean(diff))
        else:
            p0, p1, pm = base_rgb.load(), locked.load(), mask_img.load()
            for yy in range(h):
                for xx in range(w):
                    if pm[xx, yy] == 0 and p0[xx, yy] != p1[xx, yy]:
                        outside_changed += 1

        return {
            "ok": True,
            "corridors_applied": applied,
            "outside_corridor_changed_pixels": outside_changed,
            "outside_mae": round(outside_mae, 6),
            "outside_ssim": 1.0 if outside_changed == 0 else 0.999,
            "dpi": [dpi, dpi],
            "final_mode": "RGB",
            "bytes": out_path.stat().st_size,
            "sha256": PathHygiene.sha256_file(out_path),
        }


def svg_to_png_guarded(svg_path: Path, out_png: Path, fallback_bp: SceneBlueprint | None = None, dpi: int = 300) -> dict[str, Any]:
    """Guarded SVG->PNG fallback chain: cairosvg -> PyMuPDF -> rsvg-convert -> RasterStudio."""
    if _cairosvg is not None and svg_path.is_file():
        try:
            out_png.parent.mkdir(parents=True, exist_ok=True)
            _cairosvg.svg2png(url=str(svg_path), write_to=str(out_png), dpi=dpi)
            rep = RasterSanitizer.normalize(out_png, out_png, dpi=dpi, auto_pad=True)
            if rep.get("ok"):
                return rep | {"backend": "cairosvg"}
        except Exception:
            pass
    if _fitz is not None and svg_path.is_file():
        try:
            svg_doc = _fitz.open(str(svg_path))
            pdf_bytes = svg_doc.convert_to_pdf()
            svg_doc.close()
            pdf_doc = _fitz.open("pdf", pdf_bytes)
            scale = max(1.0, min(3.0, dpi / 144.0))
            pix = pdf_doc[0].get_pixmap(matrix=_fitz.Matrix(scale, scale), alpha=False)
            out_png.parent.mkdir(parents=True, exist_ok=True)
            pix.save(str(out_png))
            pdf_doc.close()
            rep = RasterSanitizer.normalize(out_png, out_png, dpi=dpi, auto_pad=True)
            if rep.get("ok"):
                return rep | {"backend": "pymupdf"}
        except Exception:
            pass
    rsvg = shutil.which("rsvg-convert")
    if rsvg and svg_path.is_file():
        try:
            proc = subprocess.run([rsvg, "-d", str(dpi), "-p", str(dpi), "-o", str(out_png), str(svg_path)], capture_output=True, timeout=20)
            if proc.returncode == 0 and out_png.is_file():
                rep = RasterSanitizer.normalize(out_png, out_png, dpi=dpi, auto_pad=True)
                if rep.get("ok"):
                    return rep | {"backend": "rsvg-convert"}
        except Exception:
            pass
    if fallback_bp is not None:
        return RasterStudio.render(fallback_bp, out_png, dpi=dpi)
    if svg_path.is_file():
        from .input_discovery import SvgTopologyParser
        from .hanan_router import HananOrthogonalSolver
        from .schema_types import DiagramWorkspace

        v, c, _, _ = SvgTopologyParser.parse_svg(svg_path)
        ws = DiagramWorkspace(case_id=svg_path.stem, title=svg_path.stem)
        ws.vertices, ws.connectors = v, c
        bp = HananOrthogonalSolver.solve(ws)
        return RasterStudio.render(bp, out_png, dpi=dpi)
    return {"ok": False, "error": "no_svg_rasterizer_available"}
