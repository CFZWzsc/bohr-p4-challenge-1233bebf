"""Topology intake, container resource discovery, palette sampling, and dual-anchor brief builder."""
from __future__ import annotations

import json
import os
import re
import struct
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

try:
    from PIL import Image as _PilImage
except ImportError:
    _PilImage = None  # type: ignore[assignment]


VALID_STYLES = ("triangle", "bar", "double", "dashed", "diamond")
VALID_ROLES = ("input", "process", "hub", "regulator", "output", "annotation")
_HOST_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")


def sanitize_display_path(raw_path: str | Path | None, virtual_prefix: str = "/input") -> str:
    """Return a clean container-relative display path, stripping host drive/temp paths."""
    if raw_path is None:
        return ""
    text = str(raw_path).strip()
    if not text:
        return ""
    norm = text.replace("\\", "/")
    for allowed_root in ("/input/", "/app/work/", "/app/output/", "/app/environment/", "/environment/", "/workspace/", "/skills/"):
        if norm.startswith(allowed_root):
            return norm
    name = Path(text).name
    if not name:
        return ""
    if _HOST_DRIVE_RE.match(text) or norm.startswith(("/tmp/", "/var/", "/Users/", "/home/")) or "scratch" in norm.lower():
        prefix = virtual_prefix.rstrip("/")
        return f"{prefix}/{name}" if prefix else name
    return norm


@dataclass
class NodeSpec:
    node_id: str
    label: str
    role: str = "process"
    subtitle: str = ""
    hint_layer: int | None = None
    preferred_color: str = ""
    raw_meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class EdgeSpec:
    edge_id: str
    source: str
    target: str
    style: str = "triangle"
    label: str = ""
    meaning: str = ""
    issue_kind: str = "verified"
    before_desc: str = ""
    after_desc: str = ""
    is_feedback: bool = False
    raw_meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class ScopePolicy:
    allowed: list[str] = field(default_factory=list)
    forbidden: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    raw_path: str = ""


@dataclass
class RuntimeEnvironmentReport:
    scanned_paths: list[str] = field(default_factory=list)
    found_resources_yaml: list[str] = field(default_factory=list)
    found_common_docs: list[str] = field(default_factory=list)
    redacted_snippets: dict[str, str] = field(default_factory=dict)
    env_hints_present: list[str] = field(default_factory=list)
    imggen_discovery_status: str = "check_agent_tools"
    recommended_primary_path: str = "path_a_check_tools_first"


@dataclass
class SourceImageMeta:
    path: str = ""
    exists: bool = False
    format_kind: str = ""
    width: int = 0
    height: int = 0
    mode: str = ""
    dpi: tuple[float, float] = (0.0, 0.0)
    orientation: str = "unknown"
    dominant_palette: list[str] = field(default_factory=list)
    is_valid: bool = False
    error: str = ""


@dataclass
class TopologyDossier:
    case_id: str = "unknown-case"
    title: str = "Scientific Mechanism Diagram"
    case_path: str = ""
    input_dir: str = ""
    output_root: str = "/app/output"
    output_contract: dict[str, Any] = field(default_factory=dict)
    target_orientation: str = "portrait"
    source_image: SourceImageMeta = field(default_factory=SourceImageMeta)
    relations_path: str = ""
    task_md_path: str = ""
    task_excerpt: str = ""
    scope: ScopePolicy = field(default_factory=ScopePolicy)
    nodes: list[NodeSpec] = field(default_factory=list)
    edges: list[EdgeSpec] = field(default_factory=list)
    converging_hubs: list[dict[str, Any]] = field(default_factory=list)
    flagged_edges: list[dict[str, Any]] = field(default_factory=list)
    dangling_refs: list[str] = field(default_factory=list)
    runtime_env: RuntimeEnvironmentReport = field(default_factory=RuntimeEnvironmentReport)
    input_health: str = "ok"
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SecretRedactor:
    """Scrub secret credentials while retaining service names, URLs, and tool invocation syntax."""

    _KV_SECRET_RE = re.compile(
        r"(?im)^(\s*['\"]?(?:api[_-]?key|access[_-]?token|auth[_-]?token|secret[_-]?key|"
        r"bearer[_-]?token|password|passwd|private[_-]?key|client[_-]?secret|token|authorization)"
        r"['\"]?\s*[:=]\s*)(.+)$"
    )
    _INLINE_TOKEN_RE = re.compile(
        r"(?:Bearer\s+[A-Za-z0-9._\-]{12,}|"
        r"(?:sk|asp|cpk|ghp|gho|github_pat|AIza)[A-Za-z0-9_\-]{10,}|"
        r"eyJ[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{12,}\.[A-Za-z0-9_\-]{8,})"
    )

    @classmethod
    def redact(cls, text: str) -> str:
        def _mask_kv(match: re.Match[str]) -> str:
            prefix = match.group(1)
            val = match.group(2).strip()
            if val.startswith(("$", "${", "<", "[")) and len(val) < 48:
                return f"{prefix}{val}"
            return f"{prefix}[REDACTED]"

        cleaned = cls._KV_SECRET_RE.sub(_mask_kv, text)
        return cls._INLINE_TOKEN_RE.sub("[REDACTED]", cleaned)


class EnvironmentProbe:
    """Discover container-mounted environment/resources.yaml and environment/common docs safely."""

    _ENV_EXCLUDE_RE = re.compile(
        r"^(?:ANTIGRAVITY_|CONDA_|PYTHON|PIP_|UV_|NPM_|NODE_|CARGO_|RUST|JAVA_|GO|PROCESSOR_|PROGRAM|WINDIR|SYSTEM|TEMP|TMP|USER|HOME|LOCALAPPDATA|APPDATA)"
        r"|(?:_DIR|_PATH|_HOME|_ROOT|_BIN|_CACHE|_TMP|_TEMP|_LOG|_PID|_PORT|_VERSION|_REVISION)$",
        re.IGNORECASE,
    )
    _ENV_KEY_RE = re.compile(
        r"^(?:[A-Z0-9]+_)*(?:IMAGE|IMGGEN|IMG_GEN|IMAGE_GEN|IMAGE_EDIT|GENAI|GEMINI|IMAGEN|OPENAI|DALLE|"
        r"FLUX|WANX|SEEDREAM|NANOBANANA|QWEN_IMAGE|IDEOGRAM|STABILITY|MIDJOURNEY|REPLICATE|FAL|COMFYUI|SDXL|DRAW)"
        r"(?:_[A-Z0-9]+)*_(?:API_KEY|KEY|TOKEN|ENDPOINT|BASE_URL|URL|MODEL)$",
        re.IGNORECASE,
    )
    _IMGGEN_HINT_RE = re.compile(
        r"(image[_ -]?(?:gen|edit|model|api|service)|imggen|generate[_-]?image|edit[_-]?image|"
        r"diffusion|flux|dall[- ]?e|gemini|imagen|wanx|seedream|nanobanana|qwen[- ]?image|生图|改图|图像编辑)",
        re.IGNORECASE,
    )

    def __init__(self, extra_roots: list[Path] | None = None) -> None:
        self.extra_roots = extra_roots or []

    @classmethod
    def is_authentic_imggen_env_key(cls, key: str) -> bool:
        if not key or cls._ENV_EXCLUDE_RE.search(key):
            return False
        return bool(cls._ENV_KEY_RE.search(key))

    def inspect(self, target_orientation: str = "portrait", has_source_raster: bool = False) -> RuntimeEnvironmentReport:
        report = RuntimeEnvironmentReport()
        candidate_yaml: list[Path] = [
            Path("/app/environment/resources.yaml"),
            Path("/environment/resources.yaml"),
            Path("/input/environment/resources.yaml"),
            Path("/workspace/environment/resources.yaml"),
        ]
        candidate_common_dirs: list[Path] = [
            Path("/app/environment/common"),
            Path("/environment/common"),
            Path("/workspace/environment/common"),
        ]
        for root in self.extra_roots:
            candidate_yaml.append(root / "environment" / "resources.yaml")
            candidate_common_dirs.append(root / "environment" / "common")

        seen_files: set[str] = set()
        imggen_hint_found = False

        for yp in candidate_yaml:
            display_key = sanitize_display_path(yp, virtual_prefix="/environment")
            if display_key not in report.scanned_paths:
                report.scanned_paths.append(display_key)
            if yp.is_file():
                resolved = str(yp.resolve())
                if resolved in seen_files:
                    continue
                seen_files.add(resolved)
                report.found_resources_yaml.append(display_key)
                raw_txt = yp.read_text(encoding="utf-8", errors="replace")
                redacted = SecretRedactor.redact(raw_txt)[:2800]
                report.redacted_snippets[display_key] = redacted
                if self._IMGGEN_HINT_RE.search(redacted):
                    imggen_hint_found = True

        for cdir in candidate_common_dirs:
            dkey = sanitize_display_path(cdir, virtual_prefix="/environment")
            if dkey not in report.scanned_paths:
                report.scanned_paths.append(dkey)
            if not cdir.is_dir():
                continue
            for item in sorted(cdir.rglob("*")):
                if not item.is_file():
                    continue
                if item.suffix.lower() not in {".md", ".txt", ".yaml", ".yml", ".json", ".py", ".sh"}:
                    continue
                resolved = str(item.resolve())
                if resolved in seen_files:
                    continue
                seen_files.add(resolved)
                ikey = sanitize_display_path(item, virtual_prefix="/environment/common")
                report.found_common_docs.append(ikey)
                if len(report.redacted_snippets) < 6:
                    try:
                        raw_txt = item.read_text(encoding="utf-8", errors="replace")
                        redacted = SecretRedactor.redact(raw_txt)[:1600]
                        report.redacted_snippets[ikey] = redacted
                        if self._IMGGEN_HINT_RE.search(redacted):
                            imggen_hint_found = True
                    except OSError:
                        pass

        env_names = sorted(k for k, v in os.environ.items() if v and self.is_authentic_imggen_env_key(k))
        report.env_hints_present = env_names[:20]
        if env_names:
            imggen_hint_found = True

        report.imggen_discovery_status = "detected_in_env" if imggen_hint_found else "check_agent_tools"
        if imggen_hint_found and has_source_raster:
            report.recommended_primary_path = "path_a_check_tools_first"
        elif has_source_raster:
            report.recommended_primary_path = "path_a_check_tools_first"
        else:
            report.recommended_primary_path = "path_b1_orthogonal_relayout"
        return report


class PaletteSampler:
    """Inspect source raster or SVG metadata and extract dominant scientific accent colors."""

    @staticmethod
    def _parse_png_ihdr(path: Path) -> tuple[int, int]:
        try:
            head = path.read_bytes()[:32]
            if len(head) >= 24 and head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
                w, h = struct.unpack(">II", head[16:24])
                return int(w), int(h)
        except OSError:
            pass
        return 0, 0

    @staticmethod
    def _parse_svg_dims(path: Path) -> tuple[int, int]:
        try:
            tree = ET.parse(path)
            root = tree.getroot()
            vb = root.attrib.get("viewBox", "").strip()
            if vb:
                parts = re.split(r"[\s,]+", vb)
                if len(parts) == 4:
                    return max(1, int(float(parts[2]))), max(1, int(float(parts[3])))
            w_raw = re.sub(r"[^0-9.]", "", root.attrib.get("width", ""))
            h_raw = re.sub(r"[^0-9.]", "", root.attrib.get("height", ""))
            if w_raw and h_raw:
                return max(1, int(float(w_raw))), max(1, int(float(h_raw)))
        except Exception:
            pass
        return 0, 0

    @staticmethod
    def _orientation_label(w: int, h: int) -> str:
        if w <= 0 or h <= 0:
            return "unknown"
        if h > w:
            return "portrait"
        if w > h:
            return "landscape"
        return "square"

    def inspect(self, path: Path | None) -> SourceImageMeta:
        meta = SourceImageMeta()
        if path is None or not path.is_file():
            return meta
        meta.path = str(path)
        meta.exists = True
        ext = path.suffix.lower().lstrip(".")
        meta.format_kind = ext

        if ext == "svg":
            w, h = self._parse_svg_dims(path)
            meta.width, meta.height = w, h
            meta.mode = "SVG"
            meta.orientation = self._orientation_label(w, h)
            meta.dominant_palette = self._extract_svg_colors(path)
            meta.is_valid = w > 0 and h > 0
            return meta

        if _PilImage is not None:
            try:
                with _PilImage.open(path) as img:
                    meta.width, meta.height = img.size
                    meta.mode = img.mode
                    raw_dpi = img.info.get("dpi")
                    if isinstance(raw_dpi, (tuple, list)) and len(raw_dpi) >= 2:
                        meta.dpi = (round(float(raw_dpi[0]), 1), round(float(raw_dpi[1]), 1))
                    meta.orientation = self._orientation_label(meta.width, meta.height)
                    meta.dominant_palette = self._sample_pil_palette(img)
                    meta.is_valid = meta.width > 0 and meta.height > 0
                    return meta
            except Exception as exc:
                meta.error = f"PIL open error: {exc}"

        if ext == "png":
            w, h = self._parse_png_ihdr(path)
            meta.width, meta.height = w, h
            meta.mode = "PNG"
            meta.orientation = self._orientation_label(w, h)
            meta.is_valid = w > 0 and h > 0
            if not meta.is_valid and not meta.error:
                meta.error = "Invalid PNG header"
        return meta

    @staticmethod
    def _extract_svg_colors(path: Path) -> list[str]:
        try:
            txt = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        found = re.findall(r"#([0-9a-fA-F]{6})\b", txt)
        counts: Counter[str] = Counter()
        for hx in found:
            up = hx.upper()
            r, g, b = int(up[0:2], 16), int(up[2:4], 16), int(up[4:6], 16)
            if (r > 238 and g > 238 and b > 238) or (r < 25 and g < 25 and b < 25):
                continue
            counts[f"#{up}"] += 1
        return [c for c, _ in counts.most_common(6)]

    @staticmethod
    def _sample_pil_palette(img: Any) -> list[str]:
        rgb = img.convert("RGB")
        thumb = rgb.copy()
        thumb.thumbnail((160, 160))
        pixels = list(thumb.getdata())
        buckets: Counter[tuple[int, int, int]] = Counter()
        for r, g, b in pixels:
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            sat = max(r, g, b) - min(r, g, b)
            if lum > 235 or lum < 25 or sat < 24:
                continue
            qr = min(255, (r // 24) * 24 + 12)
            qg = min(255, (g // 24) * 24 + 12)
            qb = min(255, (b // 24) * 24 + 12)
            buckets[(qr, qg, qb)] += 1

        chosen: list[tuple[int, int, int]] = []
        for col, _ in buckets.most_common(40):
            if all(sum(abs(col[i] - ex[i]) for i in range(3)) >= 68 for ex in chosen):
                chosen.append(col)
            if len(chosen) >= 6:
                break
        return [f"#{r:02X}{g:02X}{b:02X}" for r, g, b in chosen]


class GraphParser:
    """Ingest case.json, relations.json, capability_scope.json, task.md, and SVG fallbacks."""

    _STYLE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
        ("bar", re.compile(r"(bar|t[-_ ]?bar|inhibit|suppress|block|repress|negative|blunt|抑制|阻断|负调控|平头|t型)", re.I)),
        ("double", re.compile(r"(double|bidir|bi[-_]?direct|two[-_]?way|reversible|mutual|双向|可逆|互作)", re.I)),
        ("dashed", re.compile(r"(dash|dot|indirect|aux|weak|putative|虚线|间接|辅助)", re.I)),
        ("diamond", re.compile(r"(diamond|cataly|modulat|bind|complex|菱形|催化|调控|结合)", re.I)),
        ("triangle", re.compile(r"(tri|arrow|activat|promot|flow|solid|direct|stimulat|激活|促进|正调控|实线|传导)", re.I)),
    ]
    _ROLE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
        ("input", re.compile(r"(input|source|stimulus|driver|trigger|upstream|entry|输入|源|上游|激励|驱动)", re.I)),
        ("output", re.compile(r"(output|sink|product|result|target|endpoint|downstream|phenotype|输出|终产物|下游|结果|终端)", re.I)),
        ("hub", re.compile(r"(hub|converg|integrat|core|center|central|junction|merge|汇聚|枢纽|核心|中心|整合)", re.I)),
        ("regulator", re.compile(r"(regulat|inhibit|modulat|feedback|control|switch|sensor|调控|抑制|反馈|控制)", re.I)),
    ]

    def __init__(self, case_path: Path | None, orientation_override: str = "auto") -> None:
        self.case_path = case_path
        self.orientation_override = (orientation_override or "auto").strip().lower()

    def _resolve_input_ref(self, ref: str, base_dir: Path) -> Path | None:
        if not ref:
            return None
        cand = Path(ref)
        if cand.is_file():
            return cand
        local = base_dir / cand.name
        if local.is_file():
            return local
        rel = base_dir / ref.lstrip("/\\")
        if rel.is_file():
            return rel
        return None

    @classmethod
    def normalize_style(cls, *candidates: Any) -> str:
        joined = " ".join(str(c) for c in candidates if c is not None).strip()
        if not joined:
            return "triangle"
        low = joined.lower()
        if low in VALID_STYLES:
            return low
        for style, pat in cls._STYLE_PATTERNS:
            if pat.search(joined):
                return style
        return "triangle"

    @classmethod
    def normalize_role(cls, *candidates: Any) -> str:
        joined = " ".join(str(c) for c in candidates if c is not None).strip()
        if not joined:
            return "process"
        low = joined.lower()
        if low in VALID_ROLES:
            return low
        for role, pat in cls._ROLE_PATTERNS:
            if pat.search(joined):
                return role
        return "process"

    @staticmethod
    def _detect_orientation_from_text(text: str) -> str:
        if not text:
            return ""
        if re.search(r"(landscape_to_portrait|竖排|竖版|纵向|从上到下|portrait|vertical\s+layout|top[- ]to[- ]bottom)", text, re.I):
            return "portrait"
        if re.search(r"(portrait_to_landscape|横排|横版|横向|从左到右|landscape|horizontal\s+layout|left[- ]to[- ]right)", text, re.I):
            return "landscape"
        if re.search(r"(preserve_orientation|保持原版式|保持原方向|原位修改|原位修补|preserve\s+orientation|in[- ]place\s+only)", text, re.I):
            return "preserve"
        return ""

    def parse(self) -> TopologyDossier:
        dossier = TopologyDossier()
        if self.case_path is None:
            dossier.input_health = "missing_case"
            dossier.warnings.append("No case path provided.")
            return dossier

        case_file = self.case_path
        if case_file.is_dir():
            case_file = case_file / "case.json"
        dossier.case_path = str(case_file)
        input_dir = case_file.parent if case_file.parent.exists() else Path(".")
        dossier.input_dir = str(input_dir)

        case_data: dict[str, Any] = {}
        if not case_file.is_file():
            dossier.input_health = "missing_case"
            dossier.warnings.append(f"Case manifest not found: {case_file}")
            dossier.runtime_env = EnvironmentProbe([input_dir]).inspect()
            return dossier

        try:
            raw_case = case_file.read_text(encoding="utf-8")
            parsed_obj = json.loads(raw_case)
            if not isinstance(parsed_obj, dict):
                raise ValueError("case.json root must be a JSON object")
            case_data = parsed_obj
        except Exception as exc:
            dossier.input_health = "corrupt_case"
            dossier.warnings.append(f"Failed to parse case.json: {exc}")
            dossier.runtime_env = EnvironmentProbe([input_dir]).inspect()
            return dossier

        dossier.case_id = str(case_data.get("case_id") or case_data.get("id") or "case-01").strip()
        dossier.title = str(case_data.get("title") or case_data.get("name") or dossier.case_id).strip()
        dossier.output_root = str(case_data.get("output_root") or "/app/output")
        contract = case_data.get("output_contract")
        dossier.output_contract = contract if isinstance(contract, dict) else {}

        # Discover referenced and co-located input files
        referenced_paths: list[Path] = []
        for entry in case_data.get("input_files") or []:
            raw_ref = entry.get("path") if isinstance(entry, dict) else str(entry)
            resolved = self._resolve_input_ref(str(raw_ref or ""), input_dir)
            if resolved is not None:
                referenced_paths.append(resolved)

        for direct_key in ("task_file", "capability_scope", "relations_file", "image_file", "original_image"):
            val = case_data.get(direct_key)
            if isinstance(val, str):
                res = self._resolve_input_ref(val, input_dir)
                if res is not None and res not in referenced_paths:
                    referenced_paths.append(res)

        if input_dir.is_dir():
            for child in sorted(input_dir.iterdir()):
                if child.is_file() and child.name != case_file.name and child not in referenced_paths:
                    referenced_paths.append(child)

        # Classify discovered input files
        img_path: Path | None = None
        svg_path: Path | None = None
        rel_path: Path | None = None
        scope_path: Path | None = None
        task_path: Path | None = None

        for p in referenced_paths:
            low = p.name.lower()
            ext = p.suffix.lower()
            if ext in {".png", ".jpg", ".jpeg", ".webp", ".bmp"} and img_path is None:
                img_path = p
            elif ext == ".svg" and svg_path is None:
                svg_path = p
            elif low == "capability_scope.json" or "scope" in low and ext == ".json":
                scope_path = p
            elif ext == ".json" and ("relation" in low or "graph" in low or "topology" in low or "diagram" in low):
                rel_path = p
            elif low == "task.md" or (ext == ".md" and task_path is None):
                task_path = p

        if rel_path is None:
            for p in referenced_paths:
                if p.suffix.lower() == ".json" and p not in {case_file, scope_path}:
                    rel_path = p
                    break

        primary_visual = img_path or svg_path
        dossier.source_image = PaletteSampler().inspect(primary_visual)
        if task_path is not None and task_path.is_file():
            dossier.task_md_path = str(task_path)
            dossier.task_excerpt = task_path.read_text(encoding="utf-8", errors="replace").strip()[:2400]
        if scope_path is not None and scope_path.is_file():
            dossier.scope = self._parse_scope(scope_path)

        rel_orientation = ""
        rel_title = ""
        if rel_path is not None and rel_path.is_file():
            dossier.relations_path = str(rel_path)
            rel_title, rel_orientation, nodes, edges = self._parse_relations_json(rel_path, dossier.warnings)
            dossier.nodes = nodes
            dossier.edges = edges
        elif isinstance(case_data.get("nodes"), list) or isinstance(case_data.get("edges"), list):
            rel_title, rel_orientation, nodes, edges = self._extract_graph_from_dict(case_data, dossier.warnings)
            dossier.nodes = nodes
            dossier.edges = edges
        elif svg_path is not None and svg_path.is_file():
            nodes, edges = self._extract_graph_from_svg(svg_path, dossier.warnings)
            dossier.nodes = nodes
            dossier.edges = edges
        elif dossier.task_excerpt:
            nodes, edges = self._extract_graph_from_markdown(dossier.task_excerpt)
            dossier.nodes = nodes
            dossier.edges = edges

        if rel_title and (dossier.title == dossier.case_id or not dossier.title):
            dossier.title = rel_title
        elif rel_title and len(rel_title) > len(dossier.title):
            dossier.title = rel_title

        # Synthesize missing nodes referenced by edges and detect dangling refs
        known_ids = {n.node_id for n in dossier.nodes}
        for edge in dossier.edges:
            for ep in (edge.source, edge.target):
                if ep and ep not in known_ids:
                    dossier.dangling_refs.append(f"{edge.edge_id}:{ep}")
                    dossier.nodes.append(NodeSpec(node_id=ep, label=ep, role="process"))
                    known_ids.add(ep)

        # Annotate converging hubs and edge issue flags
        self._annotate_hubs_and_issues(dossier)

        # Resolve target orientation
        dossier.target_orientation = self._resolve_orientation(dossier, case_data, rel_orientation)

        # Runtime environment probe (redacted)
        has_raster = dossier.source_image.exists and dossier.source_image.format_kind in {"png", "jpg", "jpeg", "webp"}
        dossier.runtime_env = EnvironmentProbe([input_dir]).inspect(
            target_orientation=dossier.target_orientation,
            has_source_raster=has_raster,
        )

        # Determine overall input health
        if not dossier.nodes and not dossier.edges and not dossier.source_image.is_valid:
            dossier.input_health = "missing_source_and_graph"
        elif not dossier.nodes and not dossier.edges:
            dossier.input_health = "empty_topology"
        else:
            dossier.input_health = "ok"
        return dossier

    def _parse_scope(self, scope_path: Path) -> ScopePolicy:
        policy = ScopePolicy(raw_path=str(scope_path))
        try:
            raw = json.loads(scope_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key in ("allowed_operations", "allowed", "allow", "permitted"):
                    val = raw.get(key)
                    if isinstance(val, list):
                        policy.allowed.extend(str(x) for x in val if x)
                for key in ("forbidden_operations", "forbidden", "disallowed", "prohibited", "do_not"):
                    val = raw.get(key)
                    if isinstance(val, list):
                        policy.forbidden.extend(str(x) for x in val if x)
                for key in ("notes", "constraints", "rules", "boundaries"):
                    val = raw.get(key)
                    if isinstance(val, list):
                        policy.notes.extend(str(x) for x in val if x)
                    elif isinstance(val, str) and val.strip():
                        policy.notes.append(val.strip())
        except Exception:
            policy.notes.append("Could not parse capability_scope.json cleanly.")
        return policy

    def _parse_relations_json(
        self, rel_path: Path, warnings: list[str]
    ) -> tuple[str, str, list[NodeSpec], list[EdgeSpec]]:
        try:
            raw = json.loads(rel_path.read_text(encoding="utf-8"))
        except Exception as exc:
            warnings.append(f"Invalid relations JSON ({rel_path.name}): {exc}")
            return "", "", [], []
        if isinstance(raw, list):
            return self._extract_graph_from_dict({"edges": raw}, warnings)
        if not isinstance(raw, dict):
            warnings.append(f"Unsupported relations JSON root type: {type(raw).__name__}")
            return "", "", [], []
        return self._extract_graph_from_dict(raw, warnings)

    def _extract_graph_from_dict(
        self, data: dict[str, Any], warnings: list[str]
    ) -> tuple[str, str, list[NodeSpec], list[EdgeSpec]]:
        title = str(
            data.get("title") or data.get("diagram_title") or data.get("caption") or data.get("name") or ""
        ).strip()
        ori_raw = " ".join(
            str(data.get(k) or "")
            for k in ("target_orientation", "orientation", "layout", "layout_direction", "direction", "aspect")
        )
        orientation = self._detect_orientation_from_text(ori_raw)

        raw_nodes = None
        for nk in ("nodes", "entities", "vertices", "elements", "items", "boxes"):
            if isinstance(data.get(nk), list):
                raw_nodes = data[nk]
                break
        nodes: list[NodeSpec] = []
        id_by_label: dict[str, str] = {}

        for idx, item in enumerate(raw_nodes or [], start=1):
            if isinstance(item, str):
                nid = item.strip() or f"N{idx}"
                spec = NodeSpec(node_id=nid, label=nid)
            elif isinstance(item, dict):
                nid = str(
                    item.get("id")
                    or item.get("node_id")
                    or item.get("key")
                    or item.get("name")
                    or item.get("label")
                    or f"N{idx}"
                ).strip()
                label = str(
                    item.get("label")
                    or item.get("text")
                    or item.get("display_name")
                    or item.get("title")
                    or item.get("name")
                    or nid
                ).strip()
                role = self.normalize_role(
                    item.get("role"),
                    item.get("kind"),
                    item.get("type"),
                    item.get("category"),
                    item.get("group"),
                )
                subtitle = str(item.get("subtitle") or item.get("sub_label") or item.get("unit") or "").strip()
                hint_layer = item.get("layer") if isinstance(item.get("layer"), int) else (
                    item.get("rank") if isinstance(item.get("rank"), int) else None
                )
                color = str(item.get("color") or item.get("accent") or "").strip()
                spec = NodeSpec(
                    node_id=nid,
                    label=label,
                    role=role,
                    subtitle=subtitle,
                    hint_layer=hint_layer,
                    preferred_color=color if re.match(r"^#[0-9a-fA-F]{6}$", color) else "",
                    raw_meta={k: v for k, v in item.items() if k not in {"id", "label", "role", "kind"}},
                )
            else:
                continue
            nodes.append(spec)
            id_by_label[spec.label] = spec.node_id
            id_by_label[spec.node_id] = spec.node_id

        # Collect top-level issues/corrections lookup map
        issue_lookup: dict[str, dict[str, Any]] = {}
        for ik in ("issues", "errors", "corrections", "fixes", "wrong_arrows", "reversed_edges", "arrow_fixes"):
            raw_iss = data.get(ik)
            if isinstance(raw_iss, list):
                for entry in raw_iss:
                    if isinstance(entry, str):
                        issue_lookup[entry.strip()] = {"issue_kind": "reversed", "note": entry.strip()}
                    elif isinstance(entry, dict):
                        eid = str(entry.get("edge_id") or entry.get("id") or "").strip()
                        pair = (
                            str(entry.get("source") or entry.get("from") or "").strip(),
                            str(entry.get("target") or entry.get("to") or "").strip(),
                        )
                        if eid:
                            issue_lookup[eid] = entry
                        if pair[0] and pair[1]:
                            issue_lookup[f"{pair[0]}->{pair[1]}"] = entry
                            issue_lookup[f"{pair[1]}->{pair[0]}"] = entry

        raw_edges = None
        for ek in ("edges", "relations", "links", "arrows", "connections", "interactions"):
            if isinstance(data.get(ek), list):
                raw_edges = data[ek]
                break

        edges: list[EdgeSpec] = []
        for idx, item in enumerate(raw_edges or [], start=1):
            if isinstance(item, str):
                parsed_str = self._parse_arrow_expression(item, idx)
                if parsed_str is not None:
                    edges.append(parsed_str)
                continue
            if not isinstance(item, dict):
                continue
            eid = str(item.get("id") or item.get("edge_id") or f"E{idx}").strip()
            src_raw = str(
                item.get("source")
                or item.get("from")
                or item.get("src")
                or item.get("start")
                or item.get("tail")
                or item.get("origin")
                or ""
            ).strip()
            dst_raw = str(
                item.get("target")
                or item.get("to")
                or item.get("dst")
                or item.get("end")
                or item.get("head")
                or item.get("dest")
                or ""
            ).strip()
            if not src_raw or not dst_raw:
                warnings.append(f"Skipped incomplete edge {eid}: missing source or target.")
                continue
            src = id_by_label.get(src_raw, src_raw)
            dst = id_by_label.get(dst_raw, dst_raw)
            label = str(item.get("label") or item.get("text") or item.get("relation") or "").strip()
            meaning = str(item.get("meaning") or item.get("effect") or item.get("description") or "").strip()
            style = self.normalize_style(
                item.get("style"),
                item.get("arrow_style"),
                item.get("arrow_type"),
                item.get("head_style"),
                item.get("line_style"),
                item.get("polarity"),
                item.get("kind"),
                label,
                meaning,
            )
            if (item.get("dashed") is True or item.get("is_dashed") is True) and style != "bar":
                style = "dashed"

            extra_iss = issue_lookup.get(eid) or issue_lookup.get(f"{src}->{dst}") or {}
            issue_kind, before_desc = self._classify_edge_issue(item, extra_iss, src, dst, style)
            is_fb = bool(
                item.get("feedback")
                or item.get("is_feedback")
                or re.search(r"(feedback|return|loop|负反馈|反馈)", f"{label} {meaning} {item.get('kind', '')}", re.I)
            )
            edges.append(
                EdgeSpec(
                    edge_id=eid,
                    source=src,
                    target=dst,
                    style=style,
                    label=label,
                    meaning=meaning,
                    issue_kind=issue_kind,
                    before_desc=before_desc,
                    after_desc=f"{src} -> {dst} ({style})",
                    is_feedback=is_fb,
                    raw_meta={k: v for k, v in item.items() if k not in {"id", "source", "target", "from", "to"}},
                )
            )

        return title, orientation, nodes, edges

    @staticmethod
    def _classify_edge_issue(
        item: dict[str, Any],
        extra_iss: dict[str, Any],
        src: str,
        dst: str,
        resolved_style: str = "triangle",
    ) -> tuple[str, str]:
        merged = {**extra_iss, **item}
        if merged.get("reversed") is True or merged.get("was_reversed") is True or merged.get("is_reversed") is True:
            return "reversed", f"{dst} -> {src} (原图反向)"

        arrow_at_raw = (
            merged.get("arrow_at")
            or merged.get("current_arrow_at")
            or merged.get("raw_arrow_at")
            or merged.get("original_arrow_at")
            or merged.get("observed_arrow_at")
            or ""
        )
        arrow_at = str(arrow_at_raw).strip().lower()
        if arrow_at in {"source", "start", "tail", "from", "origin", "src"}:
            return "reversed", f"{dst} -> {src} (原图箭头反向指向起点 arrow_at={arrow_at})"
        if arrow_at in {"none", "missing", "null", "empty", "no_arrow", "headless"}:
            return "missing_arrowhead", f"原图连线缺失箭头端 (arrow_at={arrow_at})"
        if arrow_at in {"both", "bidirectional", "two_way", "double", "start_and_end"} and resolved_style != "double":
            return "spurious_double", f"原图误画双端箭头，应清理为单向 {src} -> {dst} (arrow_at={arrow_at})"

        orig_dir = str(
            merged.get("original_direction")
            or merged.get("wrong_direction")
            or merged.get("current_direction")
            or merged.get("before")
            or ""
        ).strip()
        issue_text = " ".join(
            str(merged.get(k) or "")
            for k in ("issue", "issue_kind", "error", "error_type", "status", "fix_action", "correction", "note")
        ).strip()

        if orig_dir:
            low_dir = orig_dir.lower()
            if "revers" in low_dir or "opposite" in low_dir or "反向" in low_dir or low_dir.startswith(f"{dst.lower()}"):
                return "reversed", orig_dir
            if "missing" in low_dir or "none" in low_dir or "缺失" in low_dir or "无箭头" in low_dir:
                return "missing_arrowhead", orig_dir
            if orig_dir != f"{src}->{dst}" and orig_dir != f"{src} -> {dst}":
                return "misdirected", orig_dir

        if issue_text:
            if re.search(r"(revers|flip|invert|backward|wrong[_ ]?dir|反向|画反|倒置)", issue_text, re.I):
                return "reversed", f"{dst} -> {src} ({issue_text[:60]})"
            if re.search(r"(missing|absent|no[_ ]?head|lost|缺失|漏画|无箭头)", issue_text, re.I):
                return "missing_arrowhead", issue_text[:80]
            if re.search(r"(spurious|double|both|双端|双向误画)", issue_text, re.I) and resolved_style != "double":
                return "spurious_double", issue_text[:80]
            if re.search(r"(misdirect|wrong[_ ]?target|wrong[_ ]?node|错连|连错)", issue_text, re.I):
                return "misdirected", issue_text[:80]
            if re.search(r"(wrong[_ ]?style|style|样式|平头|虚线)", issue_text, re.I):
                return "wrong_style", issue_text[:80]
        return "verified", ""

    def _parse_arrow_expression(self, line: str, idx: int) -> EdgeSpec | None:
        m = re.search(r"([^\-\s<=>→←]+(?:\s+[^\-\s<=>→←]+)*)\s*(<->|↔|-\||⊣|-->|⇢|->|→)\s*([^\-\s<=>→←]+(?:\s+[^\-\s<=>→←]+)*)", line)
        if not m:
            return None
        src, op, dst = m.group(1).strip(), m.group(2), m.group(3).strip()
        style = "triangle"
        if op in {"-|", "⊣"}:
            style = "bar"
        elif op in {"<->", "↔"}:
            style = "double"
        elif op in {"-->", "⇢"}:
            style = "dashed"
        return EdgeSpec(edge_id=f"E{idx}", source=src, target=dst, style=style, after_desc=f"{src} -> {dst} ({style})")

    def _extract_graph_from_markdown(self, md_text: str) -> tuple[list[NodeSpec], list[EdgeSpec]]:
        edges: list[EdgeSpec] = []
        nodes_seen: list[str] = []
        for raw_line in md_text.splitlines():
            cleaned = re.sub(r"^[\s\-\*\d\.]+", "", raw_line).strip()
            if not cleaned or len(cleaned) > 160:
                continue
            edge = self._parse_arrow_expression(cleaned, len(edges) + 1)
            if edge is not None:
                edges.append(edge)
                for ep in (edge.source, edge.target):
                    if ep not in nodes_seen:
                        nodes_seen.append(ep)
        nodes = [NodeSpec(node_id=f"N{i}", label=lbl) for i, lbl in enumerate(nodes_seen, start=1)]
        id_map = {n.label: n.node_id for n in nodes}
        for e in edges:
            e.source = id_map.get(e.source, e.source)
            e.target = id_map.get(e.target, e.target)
            e.after_desc = f"{e.source} -> {e.target} ({e.style})"
        return nodes, edges

    def _extract_graph_from_svg(self, svg_path: Path, warnings: list[str]) -> tuple[list[NodeSpec], list[EdgeSpec]]:
        nodes: list[NodeSpec] = []
        edges: list[EdgeSpec] = []
        try:
            tree = ET.parse(svg_path)
            root = tree.getroot()
        except Exception as exc:
            warnings.append(f"SVG parse failed ({svg_path.name}): {exc}")
            return nodes, edges

        def _local_tag(el: ET.Element) -> str:
            return el.tag.split("}", 1)[-1].lower()

        rects: list[tuple[float, float, float, float, str]] = []
        texts: list[tuple[float, float, str]] = []
        lines: list[tuple[float, float, float, float, str]] = []

        for el in root.iter():
            tag = _local_tag(el)
            if tag == "rect":
                try:
                    x = float(el.attrib.get("x", "0"))
                    y = float(el.attrib.get("y", "0"))
                    w = float(el.attrib.get("width", "0"))
                    h = float(el.attrib.get("height", "0"))
                    if 25 <= w <= 800 and 18 <= h <= 400:
                        rects.append((x, y, w, h, el.attrib.get("id", "")))
                except ValueError:
                    pass
            elif tag == "text":
                txt = "".join(el.itertext()).strip()
                if txt:
                    try:
                        tx = float(el.attrib.get("x", "0"))
                        ty = float(el.attrib.get("y", "0"))
                        texts.append((tx, ty, txt))
                    except ValueError:
                        pass
            elif tag == "line":
                try:
                    x1 = float(el.attrib.get("x1", "0"))
                    y1 = float(el.attrib.get("y1", "0"))
                    x2 = float(el.attrib.get("x2", "0"))
                    y2 = float(el.attrib.get("y2", "0"))
                    style_hint = f"{el.attrib.get('stroke-dasharray', '')} {el.attrib.get('marker-end', '')}"
                    lines.append((x1, y1, x2, y2, style_hint))
                except ValueError:
                    pass

        centers: list[tuple[str, float, float, float, float]] = []
        for idx, (rx, ry, rw, rh, rid) in enumerate(rects, start=1):
            inside = [t for tx, ty, t in texts if (rx - 8) <= tx <= (rx + rw + 8) and (ry - 8) <= ty <= (ry + rh + 16)]
            label = " ".join(inside).strip() or rid or f"Node {idx}"
            nid = rid or f"N{idx}"
            nodes.append(NodeSpec(node_id=nid, label=label))
            centers.append((nid, rx, ry, rw, rh))

        def _nearest_box(px: float, py: float) -> str:
            best_id = ""
            best_dist = 1e9
            for nid, rx, ry, rw, rh in centers:
                cx, cy = rx + rw / 2.0, ry + rh / 2.0
                dx = max(0.0, abs(px - cx) - rw / 2.0)
                dy = max(0.0, abs(py - cy) - rh / 2.0)
                dist = (dx * dx + dy * dy) ** 0.5
                if dist < best_dist:
                    best_dist = dist
                    best_id = nid
            return best_id if best_dist <= 75.0 else ""

        for idx, (x1, y1, x2, y2, hint) in enumerate(lines, start=1):
            src = _nearest_box(x1, y1)
            dst = _nearest_box(x2, y2)
            if src and dst and src != dst:
                style = "dashed" if re.search(r"\d", hint) else self.normalize_style(hint)
                edges.append(EdgeSpec(edge_id=f"E{idx}", source=src, target=dst, style=style, after_desc=f"{src} -> {dst} ({style})"))
        return nodes, edges

    def _annotate_hubs_and_issues(self, dossier: TopologyDossier) -> None:
        in_edges: dict[str, list[EdgeSpec]] = {n.node_id: [] for n in dossier.nodes}
        out_edges: dict[str, list[EdgeSpec]] = {n.node_id: [] for n in dossier.nodes}
        node_map = {n.node_id: n for n in dossier.nodes}

        for e in dossier.edges:
            in_edges.setdefault(e.target, []).append(e)
            out_edges.setdefault(e.source, []).append(e)

        for n in dossier.nodes:
            ins = in_edges.get(n.node_id, [])
            outs = out_edges.get(n.node_id, [])
            if len(ins) >= 2:
                if n.role == "process":
                    n.role = "hub"
                dossier.converging_hubs.append(
                    {
                        "node_id": n.node_id,
                        "label": n.label,
                        "in_degree": len(ins),
                        "out_degree": len(outs),
                        "incoming_sources": [e.source for e in ins],
                    }
                )
            elif len(ins) == 0 and len(outs) >= 1 and n.role == "process":
                n.role = "input"
            elif len(outs) == 0 and len(ins) >= 1 and n.role == "process":
                n.role = "output"

        hub_ids = {h["node_id"] for h in dossier.converging_hubs}
        for e in dossier.edges:
            src_lbl = node_map[e.source].label if e.source in node_map else e.source
            dst_lbl = node_map[e.target].label if e.target in node_map else e.target
            if not e.after_desc:
                e.after_desc = f"{e.source} ({src_lbl}) -> {e.target} ({dst_lbl}) [{e.style}]"
            if e.issue_kind != "verified":
                dossier.flagged_edges.append(
                    {
                        "edge_id": e.edge_id,
                        "source": e.source,
                        "source_label": src_lbl,
                        "target": e.target,
                        "target_label": dst_lbl,
                        "style": e.style,
                        "label": e.label,
                        "issue_kind": e.issue_kind,
                        "converges_to_hub": e.target in hub_ids,
                        "before": e.before_desc or "待校正箭头方向",
                        "after": f"{e.source} -> {e.target} ({e.style})",
                    }
                )

    def _resolve_orientation(self, dossier: TopologyDossier, case_data: dict[str, Any], rel_ori: str) -> str:
        if self.orientation_override in {"portrait", "landscape", "preserve"}:
            return self.orientation_override
        if rel_ori in {"portrait", "landscape", "preserve"}:
            return rel_ori
        scope_ori = self._detect_orientation_from_text(" ".join(dossier.scope.allowed + dossier.scope.notes))
        if scope_ori:
            return scope_ori
        case_text = " ".join(
            str(case_data.get(k) or "") for k in ("title", "task_instruction", "target_orientation", "description")
        )
        case_ori = self._detect_orientation_from_text(case_text)
        if case_ori:
            return case_ori
        task_ori = self._detect_orientation_from_text(dossier.task_excerpt)
        if task_ori:
            return task_ori
        return "portrait"


class PromptBriefComposer:
    """Compose a concise, surgical Dual-Anchor native image-edit brief at /app/work/imggen_brief.md."""

    @staticmethod
    def compose(dossier: TopologyDossier, guide_png: Path | None, guide_svg: Path | None) -> str:
        node_map = {n.node_id: n for n in dossier.nodes}
        src_disp = sanitize_display_path(dossier.source_image.path, virtual_prefix="/input") or "无"
        guide_png_disp = sanitize_display_path(guide_png, virtual_prefix="/app/work") if guide_png else "未生成"
        guide_svg_disp = sanitize_display_path(guide_svg, virtual_prefix="/app/work") if guide_svg else ""
        lines: list[str] = [
            f"# 双锚点生图编辑与拓扑校正简报 — {dossier.case_id}",
            "",
            "## 1. 任务与版面目标",
            f"- **图题**: {dossier.title}",
            f"- **目标版式**: `{dossier.target_orientation}`"
            + ("（严格竖版 H > W，从上到下分层流动）" if dossier.target_orientation == "portrait" else
               "（严格横版 W > H，从左到右分层流动）" if dossier.target_orientation == "landscape" else
               "（保持原图方向，原位修正错误箭头）"),
            f"- **原图信息**: `{src_disp}`"
            + (f" ({dossier.source_image.width}x{dossier.source_image.height}, {dossier.source_image.orientation}, "
               f"主色板: {', '.join(dossier.source_image.dominant_palette) or '默认科研配色'})"
               if dossier.source_image.is_valid else "（未检测到有效光栅原图）"),
            f"- **结构引导图 (Anchor 2)**: `{guide_png_disp}`"
            + (f"（矢量备份: `{guide_svg_disp}`）" if guide_svg_disp else ""),
            f"- **输出契约**: `{json.dumps(dossier.output_contract, ensure_ascii=False)}`",
            f"- **待校正边数**: `{len(dossier.flagged_edges)}` 条（总有向边 `{len(dossier.edges)}` 条，节点 `{len(dossier.nodes)}` 个）",
            "",
            "## 2. 容器原生生图/改图资源探测（已脱敏）",
            f"- **探测状态**: `{dossier.runtime_env.imggen_discovery_status}`（请优先检查当前会话已挂载的生图/改图工具，以及下方资源清单）",
            f"- **发现的 resources.yaml**: `{dossier.runtime_env.found_resources_yaml or ['未挂载']}`",
            f"- **发现的 environment/common 文档**: `{dossier.runtime_env.found_common_docs or ['未挂载']}`",
            f"- **已配置的模型相关环境变量名**: `{dossier.runtime_env.env_hints_present or ['无']}`",
        ]
        for path_key, snippet in list(dossier.runtime_env.redacted_snippets.items())[:3]:
            lines.append(f"\n### 脱敏摘要：`{path_key}`")
            lines.append("```text")
            lines.append(snippet.strip()[:1200])
            lines.append("```")

        lines.extend(
            [
                "",
                "## 3. 节点与标签 100% 原样保留清单（禁止删减、缩写或改写）",
                "| 编号 | 原样标签（必须逐字保留） | 角色 | 备注 |",
                "|---|---|---|---|",
            ]
        )
        for n in dossier.nodes:
            hub_note = "多入度汇聚枢纽" if any(h["node_id"] == n.node_id for h in dossier.converging_hubs) else (n.subtitle or "-")
            lines.append(f"| `{n.node_id}` | {n.label} | `{n.role}` | {hub_note} |")

        lines.extend(
            [
                "",
                "## 4. 有向边与 BEFORE -> AFTER 箭头校正清单（重点核查汇聚枢纽）",
                "| 边号 | 起点 -> 终点 | 箭头样式 | 边标注 | 状态 | BEFORE（原图问题） -> AFTER（校正目标） |",
                "|---|---|---|---|---|---|",
            ]
        )
        for e in dossier.edges:
            s_lbl = node_map[e.source].label if e.source in node_map else e.source
            t_lbl = node_map[e.target].label if e.target in node_map else e.target
            status_tag = f"**{e.issue_kind.upper()}**" if e.issue_kind != "verified" else "keep"
            diff = (
                f"BEFORE: {e.before_desc or '反向/待确认'} -> AFTER: **{e.source}({s_lbl}) ---> {e.target}({t_lbl}) [{e.style}]**"
                if e.issue_kind != "verified"
                else f"保持 {e.source} ---> {e.target} [{e.style}]"
            )
            lines.append(f"| `{e.edge_id}` | `{e.source}` -> `{e.target}` | `{e.style}` | {e.label or '-'} | {status_tag} | {diff} |")

        if dossier.converging_hubs:
            lines.append("")
            lines.append("### 多入度汇聚枢纽特别提醒")
            for hub in dossier.converging_hubs:
                srcs = ", ".join(f"`{s}`({node_map[s].label})" if s in node_map else f"`{s}`" for s in hub["incoming_sources"])
                lines.append(
                    f"- 枢纽 **`{hub['node_id']}` ({hub['label']})** 有 {hub['in_degree']} 条入边来自 {srcs}："
                    "所有汇聚箭头的尖端必须**明确指向该枢纽框边缘的分散锚点**，严禁箭头背离枢纽或叠在同一点！"
                )

        if dossier.scope.allowed or dossier.scope.forbidden:
            lines.extend(
                [
                    "",
                    "## 5. 允许与禁止边界（capability_scope）",
                    f"- **允许操作**: {', '.join(dossier.scope.allowed) or '箭头校正与版面重排'}",
                    f"- **严禁操作**: {', '.join(dossier.scope.forbidden) or '删除节点或篡改科学标签'}",
                ]
            )

        palette_hint = ", ".join(dossier.source_image.dominant_palette) if dossier.source_image.dominant_palette else "沿用原图科研配色"
        anchor1_ref = src_disp if src_disp != "无" else "/input/original.png"
        anchor2_ref = guide_png_disp if guide_png_disp != "未生成" else "/app/work/structure_guide.png"
        lines.extend(
            [
                "",
                "## 6. 路径 A 双锚点生图编辑提示词模板（首选）",
                "若当前会话或容器资源暴露了生图/改图模型，请按以下双锚点策略调用：",
                f"1. **参考图 1（视觉与风格锚点）**：`{anchor1_ref}` — 完整继承原图的科研视觉风格、图标质感、配色方案（{palette_hint}）与学术严谨度。",
                f"2. **参考图 2（拓扑与版式锚点）**：`{anchor2_ref}` — 严格遵循该图的目标版式（`{dossier.target_orientation}`）、节点层级、留白间距与每条箭头的精确指向。",
                "3. **指令要点**：纯白底色（#FFFFFF），四周保留安全留白防裁切；所有节点标签逐字清晰渲染无乱码无截断；每条反向/缺失箭头严格按第 4 节 `AFTER` 方向重绘，T 形抑制端 (`bar`) 画清晰垂直平头，虚线 (`dashed`) 与实线明确区分。",
                "4. **生成后必检**：运行 `normalize-image` 统一纯白 RGB / 300 DPI / 边缘防裁切，若视觉核查发现关键箭头仍反向或文字错乱则针对缺陷重试 1 次；若无生图工具或重试后仍不达标，立即执行路径 B1 `build-layout` 交付确定性成品。",
                "",
            ]
        )
        return "\n".join(lines)
