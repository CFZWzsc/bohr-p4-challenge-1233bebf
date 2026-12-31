"""Core value types, WCAG 2.1 contrast guard, and zero-tofu scientific typography helpers."""

from __future__ import annotations

from enum import Enum
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any, NamedTuple


class TipKind(Enum):
    TRIANGLE = "triangle"
    TBAR = "bar"
    DOUBLE = "double"
    DIAMOND = "diamond"
    NONE = "none"


class StrokeDash(Enum):
    SOLID = "solid"
    DASHED = "dashed"
    DOTTED = "dotted"


class FlowAxis(Enum):
    PORTRAIT = "portrait"
    LANDSCAPE = "landscape"
    PRESERVE = "preserve"


class SourceChannel(Enum):
    RASTER_AND_GRAPH = "raster_plus_relations"
    SVG_VECTOR = "svg_vector"
    GRAPH_ONLY = "structured_json"
    RASTER_ONLY = "raster_only"
    UNAVAILABLE = "empty"


class AuditTag(Enum):
    REVERSED = "reversed_arrow"
    MISSING_TIP = "missing_arrowhead"
    REDUNDANT_DOUBLE = "redundant_double_arrow"
    DETACHED_ENDPOINT = "disconnected_or_wrong_endpoint"
    DUPLICATE_LINK = "duplicate_edge"
    HUB_CONVERGENCE = "converging_hub"


class Vec2(NamedTuple):
    x: float
    y: float

    def shift(self, dx: float, dy: float) -> "Vec2":
        return Vec2(self.x + dx, self.y + dy)

    def dist(self, other: "Vec2") -> float:
        return math.hypot(self.x - other.x, self.y - other.y)

    def l1(self, other: "Vec2") -> float:
        return abs(self.x - other.x) + abs(self.y - other.y)


class RectBox(NamedTuple):
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(0.0, self.y1 - self.y0)

    @property
    def center(self) -> Vec2:
        return Vec2(0.5 * (self.x0 + self.x1), 0.5 * (self.y0 + self.y1))

    def pad(self, margin: float) -> "RectBox":
        return RectBox(self.x0 - margin, self.y0 - margin, self.x1 + margin, self.y1 + margin)

    def overlaps(self, other: "RectBox", gap: float = 0.0) -> bool:
        return not (
            self.x1 + gap <= other.x0
            or other.x1 + gap <= self.x0
            or self.y1 + gap <= other.y0
            or other.y1 + gap <= self.y0
        )

    def contains(self, pt: Vec2, margin: float = 0.0) -> bool:
        return (self.x0 - margin) <= pt.x <= (self.x1 + margin) and (self.y0 - margin) <= pt.y <= (self.y1 + margin)

    def ortho_segment_crosses(self, a: Vec2, b: Vec2, inset: float = 0.0) -> bool:
        bx0, by0, bx1, by1 = self.x0 + inset, self.y0 + inset, self.x1 - inset, self.y1 - inset
        if bx1 <= bx0 or by1 <= by0:
            return False
        if abs(a.x - b.x) < 1e-4:
            lo_y, hi_y = (a.y, b.y) if a.y <= b.y else (b.y, a.y)
            return bx0 < a.x < bx1 and hi_y > by0 and lo_y < by1
        if abs(a.y - b.y) < 1e-4:
            lo_x, hi_x = (a.x, b.x) if a.x <= b.x else (b.x, a.x)
            return by0 < a.y < by1 and hi_x > bx0 and lo_x < bx1
        min_x, max_x = min(a.x, b.x), max(a.x, b.x)
        min_y, max_y = min(a.y, b.y), max(a.y, b.y)
        return not (max_x <= bx0 or min_x >= bx1 or max_y <= by0 or min_y >= by1)


class TextRun(NamedTuple):
    text: str
    script: str
    is_cjk: bool


class VertexRecord:
    __slots__ = ("vid", "label", "role", "stage", "hint_pos", "fill_hex", "stroke_hex")

    def __init__(
        self,
        vid: str,
        label: str,
        role: str = "process",
        stage: str = "",
        hint_pos: tuple[float, float] | None = None,
        fill_hex: str | None = None,
        stroke_hex: str | None = None,
    ) -> None:
        self.vid = vid
        self.label = label
        self.role = role
        self.stage = stage
        self.hint_pos = hint_pos
        self.fill_hex = fill_hex
        self.stroke_hex = stroke_hex

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.vid,
            "label": self.label,
            "role": self.role,
            "stage": self.stage,
        }


class ConnectorRecord:
    __slots__ = (
        "cid",
        "src",
        "dst",
        "semantic",
        "tip",
        "dash",
        "caption",
        "symmetric",
        "prior_src",
        "prior_dst",
        "observed_state",
        "evidence",
        "verdict",
        "severity",
        "corrected",
    )

    def __init__(
        self,
        cid: str,
        src: str,
        dst: str,
        semantic: str = "activation",
        tip: TipKind = TipKind.TRIANGLE,
        dash: StrokeDash = StrokeDash.SOLID,
        caption: str = "",
        symmetric: bool = False,
        prior_src: str = "",
        prior_dst: str = "",
        observed_state: str = "target",
        evidence: str = "relations_spec",
        verdict: str = "verified",
        severity: str = "info",
        corrected: bool = False,
    ) -> None:
        self.cid = cid
        self.src = src
        self.dst = dst
        self.semantic = semantic
        self.tip = tip
        self.dash = dash
        self.caption = caption
        self.symmetric = symmetric
        self.prior_src = prior_src or src
        self.prior_dst = prior_dst or dst
        self.observed_state = observed_state
        self.evidence = evidence
        self.verdict = verdict
        self.severity = severity
        self.corrected = corrected

    @property
    def is_dashed(self) -> bool:
        return self.dash is not StrokeDash.SOLID

    def to_diff_dict(self) -> dict[str, Any]:
        return {
            "edge_id": self.cid,
            "before": f"{self.prior_src}->{self.prior_dst} ({self.observed_state})",
            "after": f"{self.src}--{self.dst}" if self.symmetric else f"{self.src}->{self.dst}",
            "source": self.src,
            "target": self.dst,
            "semantic": self.semantic,
            "head_style": self.tip.value,
            "line_pattern": self.dash.value,
            "dashed": self.is_dashed,
            "caption": self.caption,
            "observed_arrow": self.observed_state,
            "evidence": self.evidence,
            "verdict": self.verdict,
            "severity": self.severity,
            "was_corrected": self.corrected,
        }


class AuditItem:
    __slots__ = ("tag", "detail", "connector_id", "target_vid", "severity")

    def __init__(
        self,
        tag: AuditTag,
        detail: str,
        connector_id: str = "",
        target_vid: str = "",
        severity: str = "major",
    ) -> None:
        self.tag = tag
        self.detail = detail
        self.connector_id = connector_id
        self.target_vid = target_vid
        self.severity = severity

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.tag.value,
            "detail": self.detail,
            "edge_id": self.connector_id,
            "target": self.target_vid,
            "severity": self.severity,
        }


class ContractField:
    __slots__ = ("key", "raw_spec", "is_path", "rel_path", "required", "wants_path_obj")

    def __init__(
        self,
        key: str,
        raw_spec: Any,
        is_path: bool = False,
        rel_path: str = "",
        required: bool = True,
        wants_path_obj: bool = False,
    ) -> None:
        self.key = key
        self.raw_spec = raw_spec
        self.is_path = is_path
        self.rel_path = rel_path
        self.required = required
        self.wants_path_obj = wants_path_obj


class DiagramWorkspace:
    __slots__ = (
        "case_id",
        "title",
        "axis",
        "channel",
        "topology_source",
        "input_root",
        "manifest_path",
        "original_image",
        "source_svg",
        "task_text",
        "scope_rules",
        "style_rules",
        "font_rules",
        "palette_hexes",
        "vertices",
        "connectors",
        "audit_items",
        "contract_fields",
        "raw_contract",
        "baseline_stats",
        "runtime_env",
        "notices",
    )

    def __init__(self, case_id: str = "unknown-case", title: str = "Scientific Pathway Diagram") -> None:
        self.case_id = case_id
        self.title = title
        self.axis = FlowAxis.PORTRAIT
        self.channel = SourceChannel.UNAVAILABLE
        self.topology_source = "auto"
        self.input_root: Path | None = None
        self.manifest_path: Path | None = None
        self.original_image: Path | None = None
        self.source_svg: Path | None = None
        self.task_text = ""
        self.scope_rules: dict[str, Any] = {}
        self.style_rules: dict[str, Any] = {}
        self.font_rules: dict[str, Any] = {}
        self.palette_hexes: list[str] = []
        self.vertices: list[VertexRecord] = []
        self.connectors: list[ConnectorRecord] = []
        self.audit_items: list[AuditItem] = []
        self.contract_fields: list[ContractField] = []
        self.raw_contract: dict[str, Any] = {}
        self.baseline_stats: dict[str, Any] = {}
        self.runtime_env: dict[str, Any] = {}
        self.notices: list[str] = []


class ColorGuard:
    """WCAG 2.1 luminance & contrast verifier with deterministic contrast repair."""

    ROLE_THEME: dict[str, tuple[str, str, str, str]] = {
        "input": ("#EFF6FF", "#1D4ED8", "#1E3A8A", "#0F172A"),
        "source": ("#EFF6FF", "#1D4ED8", "#1E3A8A", "#0F172A"),
        "catalyst": ("#F5F3FF", "#6D28D9", "#4C1D95", "#0F172A"),
        "hub": ("#FFFBEB", "#B45309", "#92400E", "#0F172A"),
        "interphase": ("#ECFEFF", "#0E7490", "#155E75", "#0F172A"),
        "regulator": ("#FEF2F2", "#B91C1C", "#991B1B", "#0F172A"),
        "inhibitor": ("#FEF2F2", "#B91C1C", "#991B1B", "#0F172A"),
        "process": ("#F8FAFC", "#334155", "#1E293B", "#0F172A"),
        "intermediate": ("#F8FAFC", "#475569", "#1E293B", "#0F172A"),
        "output": ("#ECFDF5", "#047857", "#065F46", "#0F172A"),
        "product": ("#ECFDF5", "#047857", "#065F46", "#0F172A"),
    }

    TIP_STROKE: dict[TipKind, str] = {
        TipKind.TRIANGLE: "#1E293B",
        TipKind.TBAR: "#B91C1C",
        TipKind.DOUBLE: "#0F766E",
        TipKind.DIAMOND: "#6D28D9",
        TipKind.NONE: "#334155",
    }

    DASH_STROKE: dict[StrokeDash, str] = {
        StrokeDash.SOLID: "#1E293B",
        StrokeDash.DASHED: "#475569",
        StrokeDash.DOTTED: "#475569",
    }

    @staticmethod
    def parse_hex(raw: str, fallback: str = "#1E293B") -> tuple[int, int, int]:
        token = (raw or "").strip()
        if token.startswith("rgb"):
            nums = [int(v) for v in re.findall(r"\d+", token)[:3]]
            if len(nums) == 3:
                return tuple(max(0, min(255, n)) for n in nums)  # type: ignore[return-value]
        cleaned = token.lstrip("#")
        if len(cleaned) == 3 and all(c in "0123456789abcdefABCDEF" for c in cleaned):
            cleaned = "".join(c * 2 for c in cleaned)
        if len(cleaned) == 6 and all(c in "0123456789abcdefABCDEF" for c in cleaned):
            return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
        fb = fallback.lstrip("#")
        return (int(fb[0:2], 16), int(fb[2:4], 16), int(fb[4:6], 16))

    @staticmethod
    def to_hex(rgb: tuple[int, int, int]) -> str:
        return "#{:02X}{:02X}{:02X}".format(
            max(0, min(255, int(rgb[0]))),
            max(0, min(255, int(rgb[1]))),
            max(0, min(255, int(rgb[2]))),
        )

    @classmethod
    def relative_luminance(cls, color_hex: str) -> float:
        r, g, b = cls.parse_hex(color_hex)
        channels = []
        for c in (r / 255.0, g / 255.0, b / 255.0):
            channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    @classmethod
    def contrast_ratio(cls, fg_hex: str, bg_hex: str) -> float:
        l1 = cls.relative_luminance(fg_hex)
        l2 = cls.relative_luminance(bg_hex)
        bright, dark = (l1, l2) if l1 >= l2 else (l2, l1)
        return (bright + 0.05) / (dark + 0.05)

    @classmethod
    def repair_contrast(cls, fg_hex: str, bg_hex: str, min_ratio: float = 4.5) -> tuple[str, float]:
        cur_rgb = cls.parse_hex(fg_hex)
        cur_hex = cls.to_hex(cur_rgb)
        cur_ratio = cls.contrast_ratio(cur_hex, bg_hex)
        if cur_ratio >= min_ratio:
            return cur_hex, round(cur_ratio, 2)

        bg_lum = cls.relative_luminance(bg_hex)
        target_dark = bg_lum >= 0.35
        step = 1
        while step <= 28:
            alpha = step / 28.0
            if target_dark:
                cand = (
                    int(round(cur_rgb[0] * (1.0 - alpha))),
                    int(round(cur_rgb[1] * (1.0 - alpha))),
                    int(round(cur_rgb[2] * (1.0 - alpha))),
                )
            else:
                cand = (
                    int(round(cur_rgb[0] + (255 - cur_rgb[0]) * alpha)),
                    int(round(cur_rgb[1] + (255 - cur_rgb[1]) * alpha)),
                    int(round(cur_rgb[2] + (255 - cur_rgb[2]) * alpha)),
                )
            c_hex = cls.to_hex(cand)
            c_ratio = cls.contrast_ratio(c_hex, bg_hex)
            if c_ratio >= min_ratio:
                return c_hex, round(c_ratio, 2)
            step += 1

        fallback = "#0F172A" if target_dark else "#FFFFFF"
        return fallback, round(cls.contrast_ratio(fallback, bg_hex), 2)

    @classmethod
    def card_colors(cls, role: str, fill_override: str | None = None, stroke_override: str | None = None) -> tuple[str, str, str, str, float]:
        base_fill, base_accent, base_border, base_text = cls.ROLE_THEME.get(role.lower(), cls.ROLE_THEME["process"])
        fill = cls.to_hex(cls.parse_hex(fill_override, base_fill)) if fill_override else base_fill
        accent = cls.to_hex(cls.parse_hex(stroke_override, base_accent)) if stroke_override else base_accent
        text_hex, text_ratio = cls.repair_contrast(base_text, fill, 4.5)
        border_hex, border_ratio = cls.repair_contrast(stroke_override or base_border, "#FFFFFF", 4.5)
        accent_hex, accent_ratio = cls.repair_contrast(accent, "#FFFFFF", 4.5)
        return fill, accent_hex, border_hex, text_hex, min(text_ratio, border_ratio, accent_ratio)

    @classmethod
    def connector_color(cls, tip: TipKind, dash: StrokeDash, custom_hex: str | None = None) -> tuple[str, float]:
        base = custom_hex or (cls.DASH_STROKE[dash] if (tip is TipKind.TRIANGLE and dash is not StrokeDash.SOLID) else cls.TIP_STROKE[tip])
        return cls.repair_contrast(base, "#FFFFFF", 4.5)


class TypoCodec:
    """Zero-tofu scientific typography: sub/superscript run splitter and token-safe CJK/formula wrapper."""

    SUB_MAP: dict[str, str] = {
        "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4",
        "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9",
        "₊": "+", "₋": "-", "₌": "=", "₍": "(", "₎": ")",
        "ₐ": "a", "ₑ": "e", "ₒ": "o", "ₓ": "x", "ₙ": "n",
    }
    SUP_MAP: dict[str, str] = {
        "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
        "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
        "⁺": "+", "⁻": "-", "⁼": "=", "⁽": "(", "⁾": ")",
        "ⁿ": "n",
    }
    SAFE_SYMBOL_FALLBACK: dict[str, str] = {
        "≥": ">=",
        "≤": "<=",
        "→": "->",
        "←": "<-",
        "↔": "<->",
        "·": ".",
        "–": "-",
        "—": "-",
    }

    @staticmethod
    def is_cjk_char(ch: str) -> bool:
        code = ord(ch)
        return (
            0x4E00 <= code <= 0x9FFF
            or 0x3400 <= code <= 0x4DBF
            or 0x3000 <= code <= 0x303F
            or 0xFF00 <= code <= 0xFFEF
        )

    @classmethod
    def split_runs(cls, text: str) -> list[TextRun]:
        """Split a string into (text, script='normal'|'sub'|'sup', is_cjk) runs for tofu-free raster drawing."""
        runs: list[TextRun] = []
        buf: list[str] = []
        cur_script = "normal"
        cur_cjk = False

        for ch in text:
            if ch in cls.SUB_MAP:
                sc, mapped, cjk = "sub", cls.SUB_MAP[ch], False
            elif ch in cls.SUP_MAP:
                sc, mapped, cjk = "sup", cls.SUP_MAP[ch], False
            else:
                sc, mapped, cjk = "normal", ch, cls.is_cjk_char(ch)
            if buf and (sc != cur_script or cjk != cur_cjk):
                runs.append(TextRun("".join(buf), cur_script, cur_cjk))
                buf = [mapped]
                cur_script, cur_cjk = sc, cjk
            else:
                if not buf:
                    cur_script, cur_cjk = sc, cjk
                buf.append(mapped)

        if buf:
            runs.append(TextRun("".join(buf), cur_script, cur_cjk))
        return runs

    @classmethod
    def visual_width_em(cls, text: str) -> float:
        total = 0.0
        for ch in text:
            if cls.is_cjk_char(ch):
                total += 1.02
            elif ch in cls.SUB_MAP or ch in cls.SUP_MAP:
                total += 0.44
            elif ch.isupper():
                total += 0.66
            elif ch in " ilI.,:;!'|()[]":
                total += 0.34
            else:
                total += 0.56
        return total

    @classmethod
    def tokenize_formula_safe(cls, text: str) -> list[str]:
        """Tokenize text while keeping formulas (Fe-N₄, Li₇La₃Zr₂O₁₂) and short parentheticals ((FE ≥ 94%)) intact."""
        s = text.strip()
        tokens: list[str] = []
        buf: list[str] = []
        idx = 0
        n = len(s)
        while idx < n:
            ch = s[idx]
            if ch in "(（":
                close_ch = ")" if ch == "(" else "）"
                end_pos = s.find(close_ch, idx + 1)
                if end_pos != -1 and (end_pos - idx) <= 22 and ch not in s[idx + 1 : end_pos]:
                    if buf:
                        tokens.append("".join(buf))
                        buf = []
                    tokens.append(s[idx : end_pos + 1])
                    idx = end_pos + 1
                    continue
            if ch.isspace():
                if buf:
                    tokens.append("".join(buf))
                    buf = []
                tokens.append(" ")
            elif cls.is_cjk_char(ch):
                if buf:
                    tokens.append("".join(buf))
                    buf = []
                tokens.append(ch)
            else:
                buf.append(ch)
            idx += 1
        if buf:
            tokens.append("".join(buf))
        return tokens

    @classmethod
    def wrap_lines(cls, text: str, max_em: float, max_lines: int = 4) -> list[str]:
        cleaned = " ".join((text or "").split())
        if not cleaned:
            return [""]
        if cls.visual_width_em(cleaned) <= max_em:
            return [cleaned]

        tokens = cls.tokenize_formula_safe(cleaned)
        lines: list[str] = []
        cur = ""
        for tok in tokens:
            if tok == " " and not cur:
                continue
            cand = (cur + tok).strip() if not cur else (cur + tok)
            if cls.visual_width_em(cand.strip()) <= max_em or not cur:
                cur = cand
            else:
                lines.append(cur.strip())
                cur = "" if tok == " " else tok
                if len(lines) >= max_lines - 1:
                    break

        consumed_idx = len(lines)
        if cur.strip():
            if len(lines) < max_lines:
                lines.append(cur.strip())
            else:
                lines[-1] = (lines[-1] + " " + cur.strip()).strip()
        if consumed_idx >= max_lines - 1 and len(lines) == max_lines:
            # Ensure zero characters are lost from scientific labels!
            joined_prefix = "".join(lines).replace(" ", "")
            orig_compact = cleaned.replace(" ", "")
            if len(joined_prefix) < len(orig_compact):
                # Re-wrap with wider budget instead of truncating scientific text
                return cls.wrap_lines(cleaned, max_em * 1.35, max_lines=max_lines + 2)
        return [ln for ln in lines if ln] or [cleaned]


class PathHygiene:
    """Atomic JSON I/O, SHA-256 verification, and strict host-path redaction."""

    HOST_PATTERNS = (
        re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:\\(?![ntr\"\\])[^\s\"'<>|]+"),
        re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:\\\\[^\s\"'<>|]+"),
        re.compile(r"/(?:Users|home|mnt|Volumes)/[^/\s\"'<>|]+/[^\s\"'<>|]*"),
    )

    @staticmethod
    def sha256_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            chunk = stream.read(65536)
            while chunk:
                digest.update(chunk)
                chunk = stream.read(65536)
        return digest.hexdigest()

    @staticmethod
    def read_json_safe(path: Path) -> tuple[Any | None, str | None]:
        if not path.is_file():
            return None, "file_not_found"
        try:
            raw = path.read_text(encoding="utf-8-sig", errors="replace")
            if not raw.strip():
                return None, "empty_json"
            return json.loads(raw), None
        except Exception as exc:
            return None, f"json_error:{type(exc).__name__}"

    @classmethod
    def _scrub_obj(cls, value: Any) -> Any:
        if isinstance(value, str):
            return cls.redact_host_paths(value)
        if isinstance(value, dict):
            return {k: cls._scrub_obj(v) for k, v in value.items()}
        if isinstance(value, list):
            return [cls._scrub_obj(v) for v in value]
        if isinstance(value, tuple):
            return [cls._scrub_obj(v) for v in value]
        return value

    @classmethod
    def write_json_atomic(cls, path: Path, data: Any, *, minify: bool = False) -> int:
        path.parent.mkdir(parents=True, exist_ok=True)
        clean = cls._scrub_obj(data)
        body = (
            json.dumps(clean, ensure_ascii=False, separators=(",", ":"), default=str)
            if minify
            else json.dumps(clean, ensure_ascii=False, indent=2, default=str)
        ) + "\n"
        encoded = body.encode("utf-8")
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(encoded)
        tmp.replace(path)
        return len(encoded)

    @classmethod
    def redact_host_paths(cls, text: str) -> str:
        out = text
        for pat in cls.HOST_PATTERNS:
            out = pat.sub(lambda m: Path(m.group(0).replace("\\", "/")).name or "<redacted>", out)
        return out

    @staticmethod
    def safe_rel(path: Path | None, root: Path | None = None, prefix: str = "") -> str:
        if path is None:
            return ""
        if root is not None:
            try:
                rel = path.resolve().relative_to(root.resolve()).as_posix()
                return f"{prefix}{rel}" if prefix else rel
            except Exception:
                pass
        return f"{prefix}{path.name}" if prefix else path.name
