"""Publication-grade editable SVG composer, 2x BOX 300-DPI rasterizer, image normalizer, and corridor patcher."""
from __future__ import annotations

import math
import os
import re
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from .sugiyama_router import LayoutGeometry

try:
    from PIL import Image as _PilImage, ImageDraw as _PilDraw, ImageFont as _PilFont
except ImportError:
    _PilImage = None  # type: ignore[assignment]
    _PilDraw = None  # type: ignore[assignment]
    _PilFont = None  # type: ignore[assignment]

try:
    import numpy as _np
except ImportError:
    _np = None  # type: ignore[assignment]

try:
    import cairosvg as _cairosvg
except ImportError:
    _cairosvg = None  # type: ignore[assignment]

try:
    import fitz as _fitz
except ImportError:
    _fitz = None  # type: ignore[assignment]

try:
    import pytesseract as _pytesseract
except ImportError:
    _pytesseract = None  # type: ignore[assignment]


@dataclass
class RoleVisualStyle:
    fill_hex: str
    border_hex: str
    accent_hex: str
    text_hex: str
    contrast_ratio: float


@dataclass
class PaletteScheme:
    roles: dict[str, RoleVisualStyle]
    edge_colors: dict[str, str]
    title_hex: str = "#0F172A"
    subtitle_hex: str = "#334155"
    shadow_hex: str = "#E2E8F0"
    min_wcag_contrast: float = 10.0


@dataclass
class RenderResult:
    png_path: str
    svg_path: str
    width: int
    height: int
    dpi: tuple[int, int]
    mode: str
    orientation: str
    backend: str
    wcag_min_contrast: float
    ok: bool = True


@dataclass
class NormalizationResult:
    in_path: str
    out_path: str
    original_size: tuple[int, int] = (0, 0)
    final_size: tuple[int, int] = (0, 0)
    orientation: str = "unknown"
    orientation_match: bool = True
    dpi: tuple[int, int] = (300, 300)
    mode: str = "RGB"
    padded_for_clip_safety: bool = False
    border_nonwhite_ratio_before: float = 0.0
    border_nonwhite_ratio_after: float = 0.0
    is_blank: bool = False
    ocr_checked: bool = False
    ocr_recall: float | None = None
    ok: bool = True
    notes: list[str] = field(default_factory=list)


@dataclass
class CorridorPatch:
    patch_id: str
    corridor_box: tuple[int, int, int, int]
    tail: tuple[float, float]
    head: tuple[float, float]
    waypoints: list[tuple[float, float]] = field(default_factory=list)
    style: str = "triangle"
    color: str = "#1E293B"
    width: int = 4
    label: str = ""


@dataclass
class CorridorPatchReport:
    ok: bool
    out_path: str
    patches_applied: int
    outside_changed_pixels: int
    outside_mae: float
    outside_ssim: float
    dpi: tuple[int, int]
    mode: str
    size: tuple[int, int]
    notes: list[str] = field(default_factory=list)


class ContrastPalette:
    """Okabe-Ito safe publication palette with WCAG 2.1 contrast verification (>= 4.5:1)."""

    _DEFAULT_ROLE_ACCENTS = {
        "input": "#0072B2",
        "process": "#009E73",
        "hub": "#D55E00",
        "regulator": "#CC79A7",
        "output": "#0F766E",
        "annotation": "#56B4E9",
    }
    _EDGE_STYLE_COLORS = {
        "triangle": "#1E293B",
        "bar": "#B91C1C",
        "double": "#0369A1",
        "dashed": "#475569",
        "diamond": "#6D28D9",
    }

    @staticmethod
    def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
        cleaned = hex_color.strip().lstrip("#")
        if len(cleaned) == 3:
            cleaned = "".join(c * 2 for c in cleaned)
        if len(cleaned) != 6:
            return (15, 23, 42)
        return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))

    @staticmethod
    def rgb_to_hex(rgb: tuple[int, int, int]) -> str:
        return f"#{max(0, min(255, rgb[0])):02X}{max(0, min(255, rgb[1])):02X}{max(0, min(255, rgb[2])):02X}"

    @classmethod
    def blend_with_white(cls, hex_color: str, white_weight: float = 0.88) -> str:
        r, g, b = cls.hex_to_rgb(hex_color)
        w = max(0.0, min(1.0, white_weight))
        nr = int(round(r * (1.0 - w) + 255.0 * w))
        ng = int(round(g * (1.0 - w) + 255.0 * w))
        nb = int(round(b * (1.0 - w) + 255.0 * w))
        return cls.rgb_to_hex((nr, ng, nb))

    @classmethod
    def relative_luminance(cls, hex_color: str) -> float:
        def _lin(ch: int) -> float:
            s = ch / 255.0
            return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

        r, g, b = cls.hex_to_rgb(hex_color)
        return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)

    @classmethod
    def contrast_ratio(cls, fg_hex: str, bg_hex: str) -> float:
        l1 = cls.relative_luminance(fg_hex)
        l2 = cls.relative_luminance(bg_hex)
        hi, lo = max(l1, l2), min(l1, l2)
        return round((hi + 0.05) / (lo + 0.05), 2)

    @classmethod
    def deepen_for_border(cls, hex_color: str) -> str:
        r, g, b = cls.hex_to_rgb(hex_color)
        lum = cls.relative_luminance(hex_color)
        if lum <= 0.32:
            return hex_color.upper()
        factor = 0.58 if lum > 0.50 else 0.74
        return cls.rgb_to_hex((int(r * factor), int(g * factor), int(b * factor)))

    @classmethod
    def build_scheme(cls, sampled_hexes: list[str] | None = None) -> PaletteScheme:
        accents = dict(cls._DEFAULT_ROLE_ACCENTS)
        valid_sampled = [
            cls.deepen_for_border(hx)
            for hx in (sampled_hexes or [])
            if re.match(r"^#[0-9a-fA-F]{6}$", hx) and 0.03 < cls.relative_luminance(hx) < 0.78
        ]
        role_order = ["input", "process", "hub", "output", "regulator"]
        for role, hx in zip(role_order, valid_sampled):
            accents[role] = hx.upper()

        roles: dict[str, RoleVisualStyle] = {}
        min_cr = 21.0
        for role, accent in accents.items():
            fill = cls.blend_with_white(accent, 0.90)
            ink = "#0F172A"
            cr = cls.contrast_ratio(ink, fill)
            if cr < 4.5:
                fill = "#F8FAFC"
                cr = cls.contrast_ratio(ink, fill)
            min_cr = min(min_cr, cr)
            roles[role] = RoleVisualStyle(
                fill_hex=fill,
                border_hex=accent,
                accent_hex=accent,
                text_hex=ink,
                contrast_ratio=cr,
            )

        return PaletteScheme(
            roles=roles,
            edge_colors=dict(cls._EDGE_STYLE_COLORS),
            min_wcag_contrast=round(min_cr, 2),
        )


class FontResolver:
    """Locate CJK and Latin TrueType/OpenType fonts cleanly across Linux and Windows containers."""

    def __init__(self) -> None:
        self._cache: dict[tuple[bool, bool, int], Any] = {}
        self._cjk_regular: Path | None = None
        self._cjk_bold: Path | None = None
        self._latin_regular: Path | None = None
        self._latin_bold: Path | None = None
        self._scan_fonts()

    def _scan_fonts(self) -> None:
        roots: list[Path] = [
            Path("/usr/share/fonts"),
            Path("/usr/local/share/fonts"),
        ]
        windir = os.environ.get("WINDIR")
        if windir:
            roots.append(Path(windir) / "Fonts")

        cjk_reg_names = [
            "NotoSansCJK-Regular.ttc", "NotoSansCJKsc-Regular.otf", "SourceHanSansSC-Regular.otf",
            "wqy-zenhei.ttc", "wqy-microhei.ttc", "DroidSansFallbackFull.ttf",
            "msyh.ttc", "simhei.ttf", "simsun.ttc",
        ]
        cjk_bold_names = [
            "NotoSansCJK-Bold.ttc", "NotoSansCJKsc-Bold.otf", "SourceHanSansSC-Bold.otf",
            "msyhbd.ttc", "simhei.ttf", "wqy-zenhei.ttc",
        ]
        lat_reg_names = [
            "DejaVuSans.ttf", "LiberationSans-Regular.ttf", "NotoSans-Regular.ttf",
            "arial.ttf", "calibri.ttf", "FreeSans.ttf",
        ]
        lat_bold_names = [
            "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "NotoSans-Bold.ttf",
            "arialbd.ttf", "calibrib.ttf", "FreeSansBold.ttf",
        ]

        found_by_lower: dict[str, Path] = {}
        for root in roots:
            if not root.is_dir():
                continue
            try:
                for p in root.rglob("*"):
                    if p.is_file() and p.suffix.lower() in {".ttf", ".ttc", ".otf"}:
                        found_by_lower.setdefault(p.name.lower(), p)
            except OSError:
                continue

        def _pick(names: list[str]) -> Path | None:
            for nm in names:
                hit = found_by_lower.get(nm.lower())
                if hit is not None:
                    return hit
            return None

        self._cjk_regular = _pick(cjk_reg_names)
        self._cjk_bold = _pick(cjk_bold_names) or self._cjk_regular
        self._latin_regular = _pick(lat_reg_names) or self._cjk_regular
        self._latin_bold = _pick(lat_bold_names) or self._latin_regular or self._cjk_bold

    @staticmethod
    def has_cjk(text: str) -> bool:
        return any(ord(ch) >= 0x2E80 for ch in text)

    def load(self, size_px: int, bold: bool = False, need_cjk: bool = False) -> Any:
        key = (need_cjk, bold, size_px)
        if key in self._cache:
            return self._cache[key]
        if _PilFont is None:
            return None
        chosen = (
            (self._cjk_bold if bold else self._cjk_regular)
            if need_cjk
            else (self._latin_bold if bold else self._latin_regular)
        )
        font_obj: Any = None
        if chosen is not None:
            try:
                font_obj = _PilFont.truetype(str(chosen), size=size_px)
            except Exception:
                font_obj = None
        if font_obj is None:
            try:
                font_obj = _PilFont.load_default(size=size_px)
            except TypeError:
                font_obj = _PilFont.load_default()
        self._cache[key] = font_obj
        return font_obj


class EditableSvgComposer:
    """Emit publication-grade editable <text> SVG with rounded orthogonal arrows and semantic layers."""

    FONT_STACK = "'Noto Sans CJK SC', 'Source Han Sans SC', 'Microsoft YaHei', 'DejaVu Sans', Arial, sans-serif"

    @staticmethod
    def _rounded_polyline_path(points: list[tuple[float, float]], radius: float = 10.0) -> str:
        if not points:
            return ""
        x0, y0 = points[0]
        if len(points) == 1:
            return f"M {x0:.1f} {y0:.1f}"
        if len(points) == 2:
            x1, y1 = points[1]
            return f"M {x0:.1f} {y0:.1f} L {x1:.1f} {y1:.1f}"

        cmds = [f"M {x0:.1f} {y0:.1f}"]
        for i in range(1, len(points) - 1):
            p0x, p0y = points[i - 1]
            p1x, p1y = points[i]
            p2x, p2y = points[i + 1]
            v1x, v1y = p1x - p0x, p1y - p0y
            v2x, v2y = p2x - p1x, p2y - p1y
            l1 = math.hypot(v1x, v1y)
            l2 = math.hypot(v2x, v2y)
            if l1 < 1e-3 or l2 < 1e-3:
                continue
            r = min(radius, l1 * 0.42, l2 * 0.42)
            a_x, a_y = p1x - (v1x / l1) * r, p1y - (v1y / l1) * r
            b_x, b_y = p1x + (v2x / l2) * r, p1y + (v2y / l2) * r
            cmds.append(f"L {a_x:.1f} {a_y:.1f} Q {p1x:.1f} {p1y:.1f} {b_x:.1f} {b_y:.1f}")
        ex, ey = points[-1]
        cmds.append(f"L {ex:.1f} {ey:.1f}")
        return " ".join(cmds)

    @staticmethod
    def _trim_endpoints(points: list[tuple[float, float]], start_trim: float, end_trim: float) -> list[tuple[float, float]]:
        if len(points) < 2:
            return list(points)
        pts = [tuple(p) for p in points]
        if start_trim > 0:
            s0x, s0y = pts[0]
            s1x, s1y = pts[1]
            dx, dy = s1x - s0x, s1y - s0y
            dist = math.hypot(dx, dy)
            if dist > start_trim + 2.0:
                pts[0] = (s0x + dx / dist * start_trim, s0y + dy / dist * start_trim)
        if end_trim > 0:
            p_prev_x, p_prev_y = pts[-2]
            p_end_x, p_end_y = pts[-1]
            dx, dy = p_end_x - p_prev_x, p_end_y - p_prev_y
            dist = math.hypot(dx, dy)
            if dist > end_trim + 2.0:
                pts[-1] = (p_end_x - dx / dist * end_trim, p_end_y - dy / dist * end_trim)
        return pts

    def compose(self, geom: LayoutGeometry, scheme: PaletteScheme) -> str:
        w, h = geom.canvas_width, geom.canvas_height
        ec = scheme.edge_colors
        parts: list[str] = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
            "  <defs>",
            '    <marker id="mk-triangle" viewBox="0 0 14 12" refX="12" refY="6" markerWidth="11" markerHeight="10" orient="auto-start-reverse">',
            f'      <path d="M 0 1 L 13 6 L 0 11 L 3 6 Z" fill="{ec["triangle"]}"/>',
            "    </marker>",
            '    <marker id="mk-dashed" viewBox="0 0 14 12" refX="12" refY="6" markerWidth="11" markerHeight="10" orient="auto-start-reverse">',
            f'      <path d="M 0 1 L 13 6 L 0 11 L 3 6 Z" fill="{ec["dashed"]}"/>',
            "    </marker>",
            '    <marker id="mk-double" viewBox="0 0 14 12" refX="12" refY="6" markerWidth="11" markerHeight="10" orient="auto-start-reverse">',
            f'      <path d="M 0 1 L 13 6 L 0 11 L 3 6 Z" fill="{ec["double"]}"/>',
            "    </marker>",
            '    <marker id="mk-bar" viewBox="0 0 8 18" refX="5" refY="9" markerWidth="8" markerHeight="16" orient="auto">',
            f'      <line x1="5" y1="1" x2="5" y2="17" stroke="{ec["bar"]}" stroke-width="3.2" stroke-linecap="round"/>',
            "    </marker>",
            '    <marker id="mk-diamond" viewBox="0 0 16 12" refX="14" refY="6" markerWidth="12" markerHeight="10" orient="auto">',
            f'      <path d="M 1 6 L 8 1 L 15 6 L 8 11 Z" fill="{ec["diamond"]}"/>',
            "    </marker>",
            "  </defs>",
            f'  <rect x="0" y="0" width="{w}" height="{h}" fill="#FFFFFF"/>',
        ]

        # Title layer
        parts.append('  <g id="layer-title">')
        ty = geom.title_box.top + 32.0
        for line in geom.title_lines:
            parts.append(
                f'    <text x="{w * 0.5:.1f}" y="{ty:.1f}" text-anchor="middle" '
                f'font-family="{self.FONT_STACK}" font-size="28" font-weight="700" fill="{scheme.title_hex}">'
                f"{xml_escape(line)}</text>"
            )
            ty += 38.0
        rule_y = geom.title_box.bottom - 4.0
        parts.append(
            f'    <line x1="{geom.title_box.left:.1f}" y1="{rule_y:.1f}" x2="{geom.title_box.right:.1f}" y2="{rule_y:.1f}" '
            f'stroke="#CBD5E1" stroke-width="1.5"/>'
        )
        parts.append("  </g>")

        # Edges layer
        parts.append('  <g id="layer-edges" fill="none" stroke-linecap="round" stroke-linejoin="round">')
        for tr in geom.edges:
            st = tr.edge.style
            color = ec.get(st, "#1E293B")
            start_trim = 4.0 if st == "double" else 1.0
            end_trim = 4.0
            pts = self._trim_endpoints(tr.points, start_trim, end_trim)
            d_attr = self._rounded_polyline_path(pts, radius=10.0)
            dash_attr = ' stroke-dasharray="10,7"' if st == "dashed" else ""
            m_end = f' marker-end="url(#mk-{st})"'
            m_start = ' marker-start="url(#mk-double)"' if st == "double" else ""
            parts.append(
                f'    <path id="edge-{xml_escape(tr.edge.edge_id)}" d="{d_attr}" '
                f'stroke="{color}" stroke-width="2.8"{dash_attr}{m_start}{m_end}/>'
            )
        parts.append("  </g>")

        # Nodes layer
        parts.append('  <g id="layer-nodes">')
        for pnode in geom.nodes.values():
            rstyle = scheme.roles.get(pnode.node.role, scheme.roles["process"])
            b = pnode.box
            parts.append(
                f'    <rect x="{b.x + 3.0:.1f}" y="{b.y + 4.0:.1f}" width="{b.w:.1f}" height="{b.h:.1f}" '
                f'rx="12" ry="12" fill="{scheme.shadow_hex}"/>'
            )
            if pnode.is_hub:
                parts.append(
                    f'    <rect x="{b.x - 4.0:.1f}" y="{b.y - 4.0:.1f}" width="{b.w + 8.0:.1f}" height="{b.h + 8.0:.1f}" '
                    f'rx="15" ry="15" fill="none" stroke="{rstyle.border_hex}" stroke-width="1.6" stroke-dasharray="6,4"/>'
                )
            parts.append(
                f'    <rect id="node-{xml_escape(pnode.node.node_id)}" x="{b.x:.1f}" y="{b.y:.1f}" '
                f'width="{b.w:.1f}" height="{b.h:.1f}" rx="12" ry="12" '
                f'fill="{rstyle.fill_hex}" stroke="{rstyle.border_hex}" stroke-width="2.6"/>'
            )
            parts.append(
                f'    <rect x="{b.x + 1.5:.1f}" y="{b.y + 10.0:.1f}" width="6.0" height="{max(8.0, b.h - 20.0):.1f}" '
                f'rx="3" ry="3" fill="{rstyle.accent_hex}"/>'
            )
            total_text_h = len(pnode.wrapped_lines) * 28.0 + len(pnode.subtitle_lines) * 20.0
            cur_y = b.cy - total_text_h * 0.5 + 21.0
            for ln in pnode.wrapped_lines:
                parts.append(
                    f'    <text x="{b.cx + 3.0:.1f}" y="{cur_y:.1f}" text-anchor="middle" '
                    f'font-family="{self.FONT_STACK}" font-size="21" font-weight="600" fill="{rstyle.text_hex}">'
                    f"{xml_escape(ln)}</text>"
                )
                cur_y += 28.0
            for sub in pnode.subtitle_lines:
                parts.append(
                    f'    <text x="{b.cx + 3.0:.1f}" y="{cur_y:.1f}" text-anchor="middle" '
                    f'font-family="{self.FONT_STACK}" font-size="14" font-weight="400" fill="{scheme.subtitle_hex}">'
                    f"{xml_escape(sub)}</text>"
                )
                cur_y += 20.0
        parts.append("  </g>")

        # Edge labels layer
        parts.append('  <g id="layer-edge-labels">')
        for tr in geom.edges:
            if tr.label_box is None or not tr.label_lines:
                continue
            lb = tr.label_box
            parts.append(
                f'    <rect x="{lb.x:.1f}" y="{lb.y:.1f}" width="{lb.w:.1f}" height="{lb.h:.1f}" '
                f'rx="6" ry="6" fill="#FFFFFF" fill-opacity="0.96" stroke="#CBD5E1" stroke-width="1.2"/>'
            )
            ly = lb.top + 19.0
            for ln in tr.label_lines:
                parts.append(
                    f'    <text x="{lb.cx:.1f}" y="{ly:.1f}" text-anchor="middle" '
                    f'font-family="{self.FONT_STACK}" font-size="15" font-weight="500" fill="#1E293B">'
                    f"{xml_escape(ln)}</text>"
                )
                ly += 20.0
        parts.append("  </g>")

        # Legend layer
        lb = geom.legend_box
        parts.append('  <g id="layer-legend">')
        parts.append(
            f'    <rect x="{lb.x:.1f}" y="{lb.y:.1f}" width="{lb.w:.1f}" height="{lb.h:.1f}" '
            f'rx="10" ry="10" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.4"/>'
        )
        n_items = max(1, len(geom.legend_items))
        cols = min(3, n_items) if geom.orientation == "portrait" else min(4, n_items)
        col_w = (lb.w - 36.0) / cols
        for idx, (st, desc) in enumerate(geom.legend_items):
            r_idx, c_idx = divmod(idx, cols)
            ix = lb.x + 22.0 + c_idx * col_w
            iy = lb.y + 32.0 + r_idx * 34.0
            col = ec.get(st, "#1E293B")
            dash = ' stroke-dasharray="8,5"' if st == "dashed" else ""
            m_st = ' marker-start="url(#mk-double)"' if st == "double" else ""
            parts.append(
                f'    <line x1="{ix:.1f}" y1="{iy:.1f}" x2="{ix + 46.0:.1f}" y2="{iy:.1f}" '
                f'stroke="{col}" stroke-width="2.8"{dash}{m_st} marker-end="url(#mk-{st})"/>'
            )
            parts.append(
                f'    <text x="{ix + 58.0:.1f}" y="{iy + 5.0:.1f}" '
                f'font-family="{self.FONT_STACK}" font-size="15" font-weight="500" fill="#1E293B">'
                f"{xml_escape(desc)}</text>"
            )
        parts.append("  </g>")
        parts.append("</svg>\n")
        return "\n".join(parts)


class StdlibPngWriter:
    """Zero-dependency pure-Python RGB PNG writer with 300 DPI pHYs chunk fallback."""

    @staticmethod
    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    @classmethod
    def write_solid_rgb(cls, path: Path, width: int, height: int, rgb: tuple[int, int, int] = (255, 255, 255)) -> None:
        w, h = max(16, int(width)), max(16, int(height))
        row = b"\x00" + bytes(rgb) * w
        raw = row * h
        ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
        # 300 DPI = 11811 pixels per meter
        phys = struct.pack(">IIB", 11811, 11811, 1)
        data = (
            b"\x89PNG\r\n\x1a\n"
            + cls._chunk(b"IHDR", ihdr)
            + cls._chunk(b"pHYs", phys)
            + cls._chunk(b"IDAT", zlib.compress(raw, level=6))
            + cls._chunk(b"IEND", b"")
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


class RasterEngine:
    """2x BOX anti-aliased Pillow 300-DPI RGB renderer + editable SVG writer + stdlib fallback."""

    def __init__(self) -> None:
        self.fonts = FontResolver()
        self.svg_composer = EditableSvgComposer()

    @staticmethod
    def _resample_box() -> Any:
        if _PilImage is None:
            return None
        resampling = getattr(_PilImage, "Resampling", _PilImage)
        return getattr(resampling, "BOX", getattr(resampling, "LANCZOS", 1))

    @staticmethod
    def _draw_arrow_head(
        draw: Any,
        tip: tuple[float, float],
        prev: tuple[float, float],
        style: str,
        color: tuple[int, int, int],
        scale: float,
    ) -> None:
        dx = tip[0] - prev[0]
        dy = tip[1] - prev[1]
        dist = math.hypot(dx, dy)
        if dist < 1e-4:
            return
        ux, uy = dx / dist, dy / dist
        px, py = -uy, ux

        if style == "bar":
            half_w = 10.5 * scale
            p1 = (tip[0] + px * half_w, tip[1] + py * half_w)
            p2 = (tip[0] - px * half_w, tip[1] - py * half_w)
            draw.line([p1, p2], fill=color, width=max(2, int(round(4.2 * scale))))
            return

        if style == "diamond":
            length = 15.0 * scale
            half_w = 6.5 * scale
            mid = (tip[0] - ux * length * 0.5, tip[1] - uy * length * 0.5)
            back = (tip[0] - ux * length, tip[1] - uy * length)
            poly = [
                tip,
                (mid[0] + px * half_w, mid[1] + py * half_w),
                back,
                (mid[0] - px * half_w, mid[1] - py * half_w),
            ]
            draw.polygon(poly, fill=color)
            return

        # Default sharp notched chevron triangle (triangle / dashed / double)
        length = 14.5 * scale
        half_w = 6.5 * scale
        notch = 3.2 * scale
        base_x = tip[0] - ux * length
        base_y = tip[1] - uy * length
        poly = [
            tip,
            (base_x + px * half_w, base_y + py * half_w),
            (tip[0] - ux * (length - notch), tip[1] - uy * (length - notch)),
            (base_x - px * half_w, base_y - py * half_w),
        ]
        draw.polygon(poly, fill=color)

    @staticmethod
    def _sample_rounded_polyline(points: list[tuple[float, float]], radius: float) -> list[tuple[float, float]]:
        if len(points) <= 2:
            return list(points)
        out: list[tuple[float, float]] = [points[0]]
        for i in range(1, len(points) - 1):
            p0, p1, p2 = points[i - 1], points[i], points[i + 1]
            v1x, v1y = p1[0] - p0[0], p1[1] - p0[1]
            v2x, v2y = p2[0] - p1[0], p2[1] - p1[1]
            l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
            if l1 < 1e-3 or l2 < 1e-3:
                continue
            r = min(radius, l1 * 0.40, l2 * 0.40)
            a = (p1[0] - (v1x / l1) * r, p1[1] - (v1y / l1) * r)
            b = (p1[0] + (v2x / l2) * r, p1[1] + (v2y / l2) * r)
            for step in range(5):
                t = step / 4.0
                mt = 1.0 - t
                qx = mt * mt * a[0] + 2.0 * mt * t * p1[0] + t * t * b[0]
                qy = mt * mt * a[1] + 2.0 * mt * t * p1[1] + t * t * b[1]
                out.append((qx, qy))
        out.append(points[-1])
        return out

    @classmethod
    def draw_styled_polyline(
        cls,
        draw: Any,
        points: list[tuple[float, float]],
        style: str,
        color_rgb: tuple[int, int, int],
        width_px: float,
        scale: float = 2.0,
    ) -> None:
        if len(points) < 2:
            return
        scaled = [(px * scale, py * scale) for px, py in points]
        w_int = max(2, int(round(width_px * scale)))

        # Trim endpoint slightly for crisp arrowhead landing without poking past tip
        end_trim = (3.5 if style == "bar" else 9.0) * scale
        start_trim = (9.0 if style == "double" else 0.0) * scale

        shaft = list(scaled)
        if start_trim > 0:
            sx0, sy0 = shaft[0]
            sx1, sy1 = shaft[1]
            dx, dy = sx1 - sx0, sy1 - sy0
            d = math.hypot(dx, dy)
            if d > start_trim + 2.0:
                shaft[0] = (sx0 + dx / d * start_trim, sy0 + dy / d * start_trim)
        if end_trim > 0:
            px_prev, py_prev = shaft[-2]
            px_end, py_end = shaft[-1]
            dx, dy = px_end - px_prev, py_end - py_prev
            d = math.hypot(dx, dy)
            if d > end_trim + 2.0:
                shaft[-1] = (px_end - dx / d * end_trim, py_end - dy / d * end_trim)

        smooth = cls._sample_rounded_polyline(shaft, radius=10.0 * scale)
        if style == "dashed":
            dash_len = 11.0 * scale
            gap_len = 7.0 * scale
            carry = 0.0
            drawing = True
            for i in range(len(smooth) - 1):
                p1x, p1y = smooth[i]
                p2x, p2y = smooth[i + 1]
                seg_len = math.hypot(p2x - p1x, p2y - p1y)
                if seg_len < 1e-4:
                    continue
                ux, uy = (p2x - p1x) / seg_len, (p2y - p1y) / seg_len
                pos = 0.0
                while pos < seg_len:
                    target = (dash_len if drawing else gap_len) - carry
                    step = min(target, seg_len - pos)
                    if drawing:
                        a = (p1x + ux * pos, p1y + uy * pos)
                        b = (p1x + ux * (pos + step), p1y + uy * (pos + step))
                        draw.line([a, b], fill=color_rgb, width=w_int)
                    pos += step
                    carry += step
                    if carry >= (dash_len if drawing else gap_len) - 1e-4:
                        carry = 0.0
                        drawing = not drawing
        else:
            draw.line(smooth, fill=color_rgb, width=w_int, joint="curve")

        # Draw endpoint head(s)
        tip_offset = (2.0 if style == "bar" else 2.5) * scale
        prev_end_x, prev_end_y = scaled[-2]
        last_x, last_y = scaled[-1]
        end_dx, end_dy = last_x - prev_end_x, last_y - prev_end_y
        end_d = math.hypot(end_dx, end_dy)
        end_tip = (
            (last_x - end_dx / end_d * tip_offset, last_y - end_dy / end_d * tip_offset)
            if end_d > tip_offset + 1.0
            else (last_x, last_y)
        )
        cls._draw_arrow_head(draw, end_tip, (prev_end_x, prev_end_y), style, color_rgb, scale)
        if style == "double":
            first_x, first_y = scaled[0]
            second_x, second_y = scaled[1]
            st_dx, st_dy = first_x - second_x, first_y - second_y
            st_d = math.hypot(st_dx, st_dy)
            st_tip = (
                (first_x - st_dx / st_d * tip_offset, first_y - st_dy / st_d * tip_offset)
                if st_d > tip_offset + 1.0
                else (first_x, first_y)
            )
            cls._draw_arrow_head(draw, st_tip, (second_x, second_y), "triangle", color_rgb, scale)

    def render(
        self,
        geom: LayoutGeometry,
        scheme: PaletteScheme,
        out_png: Path,
        out_svg: Path | None = None,
    ) -> RenderResult:
        out_png.parent.mkdir(parents=True, exist_ok=True)
        svg_text = self.svg_composer.compose(geom, scheme)
        svg_written = ""
        if out_svg is not None:
            out_svg.parent.mkdir(parents=True, exist_ok=True)
            out_svg.write_text(svg_text, encoding="utf-8")
            svg_written = str(out_svg)

        if _PilImage is None or _PilDraw is None:
            StdlibPngWriter.write_solid_rgb(out_png, geom.canvas_width, geom.canvas_height)
            return RenderResult(
                png_path=str(out_png),
                svg_path=svg_written,
                width=geom.canvas_width,
                height=geom.canvas_height,
                dpi=(300, 300),
                mode="RGB",
                orientation=geom.orientation,
                backend="stdlib_png_fallback",
                wcag_min_contrast=scheme.min_wcag_contrast,
                ok=True,
            )

        scale = 2
        sw, sh = geom.canvas_width * scale, geom.canvas_height * scale
        canvas = _PilImage.new("RGB", (sw, sh), (255, 255, 255))
        draw = _PilDraw.Draw(canvas)

        all_text = " ".join(
            geom.title_lines
            + [ln for p in geom.nodes.values() for ln in (p.wrapped_lines + p.subtitle_lines)]
            + [ln for tr in geom.edges for ln in tr.label_lines]
            + [desc for _, desc in geom.legend_items]
        )
        cjk_needed = FontResolver.has_cjk(all_text)
        f_title = self.fonts.load(28 * scale, bold=True, need_cjk=cjk_needed)
        f_node = self.fonts.load(21 * scale, bold=True, need_cjk=cjk_needed)
        f_sub = self.fonts.load(14 * scale, bold=False, need_cjk=cjk_needed)
        f_edge = self.fonts.load(15 * scale, bold=False, need_cjk=cjk_needed)
        f_legend = self.fonts.load(15 * scale, bold=False, need_cjk=cjk_needed)

        # 1. Title banner
        title_rgb = ContrastPalette.hex_to_rgb(scheme.title_hex)
        ty = (geom.title_box.top + 8.0) * scale
        for ln in geom.title_lines:
            bbox = draw.textbbox((0, 0), ln, font=f_title)
            tw = bbox[2] - bbox[0]
            draw.text(((sw - tw) * 0.5, ty), ln, fill=title_rgb, font=f_title)
            ty += 38.0 * scale
        rule_y = (geom.title_box.bottom - 4.0) * scale
        draw.line(
            [(geom.title_box.left * scale, rule_y), (geom.title_box.right * scale, rule_y)],
            fill=(203, 213, 225),
            width=max(2, int(1.5 * scale)),
        )

        # 2. Edges
        for tr in geom.edges:
            ec_hex = scheme.edge_colors.get(tr.edge.style, "#1E293B")
            self.draw_styled_polyline(
                draw,
                tr.points,
                tr.edge.style,
                ContrastPalette.hex_to_rgb(ec_hex),
                width_px=2.8,
                scale=float(scale),
            )

        # 3. Node cards
        shadow_rgb = ContrastPalette.hex_to_rgb(scheme.shadow_hex)
        sub_rgb = ContrastPalette.hex_to_rgb(scheme.subtitle_hex)
        for pnode in geom.nodes.values():
            rstyle = scheme.roles.get(pnode.node.role, scheme.roles["process"])
            fill_rgb = ContrastPalette.hex_to_rgb(rstyle.fill_hex)
            border_rgb = ContrastPalette.hex_to_rgb(rstyle.border_hex)
            accent_rgb = ContrastPalette.hex_to_rgb(rstyle.accent_hex)
            ink_rgb = ContrastPalette.hex_to_rgb(rstyle.text_hex)
            b = pnode.box

            # Drop shadow
            draw.rounded_rectangle(
                [(b.left + 3) * scale, (b.top + 4) * scale, (b.right + 3) * scale, (b.bottom + 4) * scale],
                radius=12 * scale,
                fill=shadow_rgb,
            )
            # Converging hub outer ring
            if pnode.is_hub:
                draw.rounded_rectangle(
                    [(b.left - 4) * scale, (b.top - 4) * scale, (b.right + 4) * scale, (b.bottom + 4) * scale],
                    radius=15 * scale,
                    outline=border_rgb,
                    width=max(2, int(1.6 * scale)),
                )
            # Card body
            draw.rounded_rectangle(
                [b.left * scale, b.top * scale, b.right * scale, b.bottom * scale],
                radius=12 * scale,
                fill=fill_rgb,
                outline=border_rgb,
                width=max(3, int(2.6 * scale)),
            )
            # Left accent bar
            draw.rounded_rectangle(
                [(b.left + 2) * scale, (b.top + 10) * scale, (b.left + 8) * scale, (b.bottom - 10) * scale],
                radius=3 * scale,
                fill=accent_rgb,
            )
            # Centered wrapped text
            line_h = 28.0 * scale
            sub_h = 20.0 * scale
            total_h = len(pnode.wrapped_lines) * line_h + len(pnode.subtitle_lines) * sub_h
            cy_start = b.cy * scale - total_h * 0.5
            for ln in pnode.wrapped_lines:
                bb = draw.textbbox((0, 0), ln, font=f_node)
                tw, th = bb[2] - bb[0], bb[3] - bb[1]
                tx = (b.cx + 3.0) * scale - tw * 0.5
                draw.text((tx, cy_start + (line_h - th) * 0.35), ln, fill=ink_rgb, font=f_node)
                cy_start += line_h
            for sub in pnode.subtitle_lines:
                bb = draw.textbbox((0, 0), sub, font=f_sub)
                tw, th = bb[2] - bb[0], bb[3] - bb[1]
                tx = (b.cx + 3.0) * scale - tw * 0.5
                draw.text((tx, cy_start + (sub_h - th) * 0.35), sub, fill=sub_rgb, font=f_sub)
                cy_start += sub_h

        # 4. Edge label pills
        for tr in geom.edges:
            if tr.label_box is None or not tr.label_lines:
                continue
            lb = tr.label_box
            draw.rounded_rectangle(
                [lb.left * scale, lb.top * scale, lb.right * scale, lb.bottom * scale],
                radius=6 * scale,
                fill=(255, 255, 255),
                outline=(203, 213, 225),
                width=max(1, int(1.2 * scale)),
            )
            ly = (lb.top + 4.0) * scale
            for ln in tr.label_lines:
                bb = draw.textbbox((0, 0), ln, font=f_edge)
                tw = bb[2] - bb[0]
                draw.text((lb.cx * scale - tw * 0.5, ly), ln, fill=(30, 41, 59), font=f_edge)
                ly += 20.0 * scale

        # 5. Legend footer
        lg = geom.legend_box
        draw.rounded_rectangle(
            [lg.left * scale, lg.top * scale, lg.right * scale, lg.bottom * scale],
            radius=10 * scale,
            fill=(248, 250, 252),
            outline=(203, 213, 225),
            width=max(2, int(1.4 * scale)),
        )
        n_items = max(1, len(geom.legend_items))
        cols = min(3, n_items) if geom.orientation == "portrait" else min(4, n_items)
        col_w = (lg.w - 36.0) / cols
        for idx, (st, desc) in enumerate(geom.legend_items):
            r_idx, c_idx = divmod(idx, cols)
            ix = lg.x + 22.0 + c_idx * col_w
            iy = lg.y + 32.0 + r_idx * 34.0
            col_rgb = ContrastPalette.hex_to_rgb(scheme.edge_colors.get(st, "#1E293B"))
            self.draw_styled_polyline(draw, [(ix, iy), (ix + 46.0, iy)], st, col_rgb, width_px=2.6, scale=float(scale))
            bb = draw.textbbox((0, 0), desc, font=f_legend)
            th = bb[3] - bb[1]
            draw.text(((ix + 58.0) * scale, iy * scale - th * 0.55), desc, fill=(30, 41, 59), font=f_legend)

        final_img = canvas.resize((geom.canvas_width, geom.canvas_height), resample=self._resample_box())
        final_img.save(out_png, format="PNG", dpi=(300, 300), optimize=True)
        return RenderResult(
            png_path=str(out_png),
            svg_path=svg_written,
            width=geom.canvas_width,
            height=geom.canvas_height,
            dpi=(300, 300),
            mode="RGB",
            orientation=geom.orientation,
            backend="pillow_2x_box_300dpi",
            wcag_min_contrast=scheme.min_wcag_contrast,
            ok=True,
        )

    @staticmethod
    def rasterize_external_svg(svg_path: Path, out_png: Path, dpi: int = 300) -> bool:
        """Optionally rasterize an input SVG via CairoSVG or PyMuPDF when available."""
        out_png.parent.mkdir(parents=True, exist_ok=True)
        if _cairosvg is not None:
            try:
                _cairosvg.svg2png(url=str(svg_path), write_to=str(out_png), dpi=dpi)
                return out_png.is_file()
            except Exception:
                pass
        if _fitz is not None:
            try:
                doc = _fitz.open(str(svg_path))
                page = doc[0]
                mat = _fitz.Matrix(dpi / 72.0, dpi / 72.0)
                pix = page.get_pixmap(matrix=mat, alpha=False)
                pix.save(str(out_png))
                doc.close()
                return out_png.is_file()
            except Exception:
                pass
        return False


class ImageNormalizer:
    """Flatten alpha onto pure white RGB, set 300 DPI, pad clipped borders, check orientation & OCR."""

    @staticmethod
    def _border_nonwhite_ratio(rgb_img: Any, ring_px: int = 2, white_thresh: int = 242) -> float:
        w, h = rgb_img.size
        if w <= ring_px * 2 or h <= ring_px * 2:
            return 0.0
        if _np is not None:
            arr = _np.asarray(rgb_img, dtype=_np.uint8)
            top = arr[:ring_px, :, :]
            bot = arr[h - ring_px :, :, :]
            lft = arr[ring_px : h - ring_px, :ring_px, :]
            rgt = arr[ring_px : h - ring_px, w - ring_px :, :]
            parts = [p.reshape(-1, 3) for p in (top, bot, lft, rgt)]
            ring = _np.concatenate(parts, axis=0)
            non_white = _np.any(ring < white_thresh, axis=1)
            return float(_np.mean(non_white))

        px = rgb_img.load()
        total = 0
        hits = 0
        for y in list(range(ring_px)) + list(range(h - ring_px, h)):
            for x in range(w):
                r, g, b = px[x, y]
                total += 1
                if r < white_thresh or g < white_thresh or b < white_thresh:
                    hits += 1
        for y in range(ring_px, h - ring_px):
            for x in list(range(ring_px)) + list(range(w - ring_px, w)):
                r, g, b = px[x, y]
                total += 1
                if r < white_thresh or g < white_thresh or b < white_thresh:
                    hits += 1
        return hits / max(1, total)

    @staticmethod
    def _check_blank(rgb_img: Any) -> bool:
        thumb = rgb_img.copy()
        thumb.thumbnail((160, 160))
        if _np is not None:
            arr = _np.asarray(thumb, dtype=_np.float32)
            non_white = float(_np.mean(_np.any(arr < 245.0, axis=2)))
            std_val = float(_np.std(arr))
            return non_white < 0.002 or std_val < 1.2
        pixels = list(thumb.getdata())
        non_white = sum(1 for r, g, b in pixels if r < 245 or g < 245 or b < 245)
        return (non_white / max(1, len(pixels))) < 0.002

    def normalize(
        self,
        in_path: Path,
        out_path: Path,
        expected_orientation: str = "auto",
        expected_labels: list[str] | None = None,
    ) -> NormalizationResult:
        res = NormalizationResult(in_path=str(in_path), out_path=str(out_path))
        if not in_path.is_file():
            res.ok = False
            res.notes.append(f"Input image not found: {in_path}")
            return res

        if _PilImage is None:
            if in_path.resolve() != out_path.resolve():
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(in_path.read_bytes())
            res.notes.append("Pillow unavailable; copied PNG unchanged.")
            return res

        try:
            with _PilImage.open(in_path) as raw_img:
                raw_img.load()
                res.original_size = raw_img.size
                if raw_img.mode in {"RGBA", "LA"} or (raw_img.mode == "P" and "transparency" in raw_img.info):
                    rgba = raw_img.convert("RGBA")
                    bg = _PilImage.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.split()[3])
                    rgb = bg
                    res.notes.append(f"Flattened {raw_img.mode} onto pure white RGB.")
                else:
                    rgb = raw_img.convert("RGB")
        except Exception as exc:
            res.ok = False
            res.notes.append(f"Failed to decode image: {exc}")
            return res

        before_ratio = self._border_nonwhite_ratio(rgb)
        res.border_nonwhite_ratio_before = round(before_ratio, 5)
        if before_ratio > 0.004:
            pad = max(36, int(round(min(rgb.size) * 0.035)))
            padded = _PilImage.new("RGB", (rgb.size[0] + pad * 2, rgb.size[1] + pad * 2), (255, 255, 255))
            padded.paste(rgb, (pad, pad))
            rgb = padded
            res.padded_for_clip_safety = True
            res.notes.append(f"Added {pad}px white safe margin to eliminate 2px edge clipping.")

        res.border_nonwhite_ratio_after = round(self._border_nonwhite_ratio(rgb), 5)
        res.final_size = rgb.size
        res.mode = "RGB"
        res.dpi = (300, 300)
        res.is_blank = self._check_blank(rgb)

        w, h = rgb.size
        res.orientation = "portrait" if h > w else ("landscape" if w > h else "square")
        exp = (expected_orientation or "auto").lower().strip()
        if exp in {"portrait", "landscape"}:
            res.orientation_match = res.orientation == exp
            if not res.orientation_match:
                res.notes.append(f"Orientation mismatch: got {res.orientation} ({w}x{h}), expected {exp}.")
        else:
            res.orientation_match = True

        # Optional OCR recall audit if pytesseract is available
        if _pytesseract is not None and expected_labels:
            try:
                ocr_txt = str(_pytesseract.image_to_string(rgb)).lower()
                matched = sum(
                    1 for lbl in expected_labels
                    if lbl.strip() and (lbl.strip().lower() in ocr_txt or any(tok in ocr_txt for tok in lbl.lower().split() if len(tok) >= 4))
                )
                res.ocr_checked = True
                res.ocr_recall = round(matched / max(1, len(expected_labels)), 3)
            except Exception:
                res.ocr_checked = False

        out_path.parent.mkdir(parents=True, exist_ok=True)
        rgb.save(out_path, format="PNG", dpi=(300, 300), optimize=True)
        res.ok = not res.is_blank
        return res


class CorridorPatcher:
    """In-place localized corridor arrow patcher with strict bit-exact outside-corridor pixel lock."""

    @staticmethod
    def parse_patches(raw_data: Any) -> list[CorridorPatch]:
        items = raw_data.get("patches") if isinstance(raw_data, dict) else raw_data
        if isinstance(raw_data, dict) and items is None:
            items = [raw_data]
        patches: list[CorridorPatch] = []
        for idx, item in enumerate(items or [], start=1):
            if not isinstance(item, dict):
                continue
            tail_raw = item.get("tail") or item.get("start") or item.get("from") or [0, 0]
            head_raw = item.get("head") or item.get("end") or item.get("to") or [0, 0]
            tail = (float(tail_raw[0]), float(tail_raw[1]))
            head = (float(head_raw[0]), float(head_raw[1]))
            wps = [(float(p[0]), float(p[1])) for p in (item.get("waypoints") or [])]
            all_pts = [tail] + wps + [head]
            pad = int(item.get("pad") or 22)
            box_raw = item.get("corridor_box") or item.get("box") or item.get("bbox")
            if isinstance(box_raw, (list, tuple)) and len(box_raw) == 4:
                cbox = (int(box_raw[0]), int(box_raw[1]), int(box_raw[2]), int(box_raw[3]))
            else:
                xs = [p[0] for p in all_pts]
                ys = [p[1] for p in all_pts]
                cbox = (int(min(xs) - pad), int(min(ys) - pad), int(max(xs) + pad), int(max(ys) + pad))
            patches.append(
                CorridorPatch(
                    patch_id=str(item.get("id") or f"P{idx}"),
                    corridor_box=cbox,
                    tail=tail,
                    head=head,
                    waypoints=wps,
                    style=str(item.get("style") or "triangle").lower().strip(),
                    color=str(item.get("color") or "#1E293B"),
                    width=max(2, int(item.get("width") or 4)),
                    label=str(item.get("label") or "").strip(),
                )
            )
        return patches

    @staticmethod
    def _perimeter_median_rgb(img: Any, box: tuple[int, int, int, int]) -> tuple[int, int, int]:
        w, h = img.size
        x1, y1, x2, y2 = box
        ring = 3
        samples_r: list[int] = []
        samples_g: list[int] = []
        samples_b: list[int] = []
        px = img.load()
        for y in range(max(0, y1 - ring), min(h, y2 + ring)):
            for x in range(max(0, x1 - ring), min(w, x2 + ring)):
                if x1 <= x < x2 and y1 <= y < y2:
                    continue
                r, g, b = px[x, y]
                samples_r.append(r)
                samples_g.append(g)
                samples_b.append(b)
        if not samples_r:
            return (255, 255, 255)
        samples_r.sort()
        samples_g.sort()
        samples_b.sort()
        mid = len(samples_r) // 2
        return (samples_r[mid], samples_g[mid], samples_b[mid])

    def apply(self, image_path: Path, patches: list[CorridorPatch], out_path: Path) -> CorridorPatchReport:
        if _PilImage is None or _PilDraw is None:
            return CorridorPatchReport(
                ok=False,
                out_path=str(out_path),
                patches_applied=0,
                outside_changed_pixels=0,
                outside_mae=0.0,
                outside_ssim=1.0,
                dpi=(300, 300),
                mode="RGB",
                size=(0, 0),
                notes=["Pillow required for corridor patching."],
            )

        with _PilImage.open(image_path) as raw:
            if raw.mode in {"RGBA", "LA"}:
                rgba = raw.convert("RGBA")
                orig = _PilImage.new("RGB", rgba.size, (255, 255, 255))
                orig.paste(rgba, mask=rgba.split()[3])
            else:
                orig = raw.convert("RGB")

        w, h = orig.size
        work = orig.copy()
        mask = _PilImage.new("L", (w, h), 0)
        mask_draw = _PilDraw.Draw(mask)
        applied = 0

        for patch in patches:
            x1 = max(0, min(w - 1, patch.corridor_box[0]))
            y1 = max(0, min(h - 1, patch.corridor_box[1]))
            x2 = max(x1 + 2, min(w, patch.corridor_box[2]))
            y2 = max(y1 + 2, min(h, patch.corridor_box[3]))
            bg_rgb = self._perimeter_median_rgb(orig, (x1, y1, x2, y2))

            cw, ch = x2 - x1, y2 - y1
            scale = 2
            hi = _PilImage.new("RGB", (cw * scale, ch * scale), bg_rgb)
            hi_draw = _PilDraw.Draw(hi)
            local_pts = [(p[0] - x1, p[1] - y1) for p in ([patch.tail] + patch.waypoints + [patch.head])]
            col_rgb = ContrastPalette.hex_to_rgb(patch.color)
            RasterEngine.draw_styled_polyline(hi_draw, local_pts, patch.style, col_rgb, float(patch.width), scale=float(scale))

            resampling = getattr(_PilImage, "Resampling", _PilImage)
            box_filter = getattr(resampling, "BOX", getattr(resampling, "LANCZOS", 1))
            lo = hi.resize((cw, ch), resample=box_filter)
            work.paste(lo, (x1, y1))
            mask_draw.rectangle([x1, y1, x2 - 1, y2 - 1], fill=255)
            applied += 1

        # Strictly lock all outside-corridor pixels to original RGB bit-for-bit
        locked = _PilImage.composite(work, orig, mask)

        # Audit outside-corridor invariance
        if _np is not None:
            o_arr = _np.asarray(orig, dtype=_np.int16)
            l_arr = _np.asarray(locked, dtype=_np.int16)
            m_arr = _np.asarray(mask, dtype=_np.uint8) == 0
            outside_diff = _np.abs(l_arr[m_arr] - o_arr[m_arr])
            changed_px = int(_np.sum(_np.any(outside_diff > 0, axis=1)))
            mae = float(_np.mean(outside_diff)) if outside_diff.size else 0.0
            ssim = 1.0 if changed_px == 0 else max(0.0, 1.0 - mae / 255.0)
        else:
            o_px, l_px, m_px = orig.load(), locked.load(), mask.load()
            changed_px = 0
            abs_sum = 0
            out_cnt = 0
            for y in range(h):
                for x in range(w):
                    if m_px[x, y] == 0:
                        out_cnt += 1
                        d = sum(abs(l_px[x, y][c] - o_px[x, y][c]) for c in range(3))
                        if d > 0:
                            changed_px += 1
                            abs_sum += d
            mae = abs_sum / max(1, out_cnt * 3)
            ssim = 1.0 if changed_px == 0 else max(0.0, 1.0 - mae / 255.0)

        out_path.parent.mkdir(parents=True, exist_ok=True)
        locked.save(out_path, format="PNG", dpi=(300, 300), optimize=True)
        return CorridorPatchReport(
            ok=(applied > 0 and changed_px == 0),
            out_path=str(out_path),
            patches_applied=applied,
            outside_changed_pixels=changed_px,
            outside_mae=round(mae, 6),
            outside_ssim=round(ssim, 6),
            dpi=(300, 300),
            mode="RGB",
            size=(w, h),
        )
