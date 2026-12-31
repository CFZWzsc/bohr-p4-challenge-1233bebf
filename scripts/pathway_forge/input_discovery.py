"""Four-topology input discovery, graph/SVG/task ingestion, and filtered runtime capability probe."""

from __future__ import annotations

from collections import Counter
import os
from pathlib import Path
import re
import struct
from typing import Any
import xml.etree.ElementTree as ET

from .schema_types import (
    AuditItem,
    AuditTag,
    ColorGuard,
    ConnectorRecord,
    ContractField,
    DiagramWorkspace,
    FlowAxis,
    PathHygiene,
    SourceChannel,
    StrokeDash,
    TipKind,
    VertexRecord,
)

try:
    from PIL import Image as _PILImage  # type: ignore
except ImportError:
    _PILImage = None  # type: ignore


class RuntimeProbe:
    """Safely inspects mounted runtime resources and actively sniffs multimodal/image-gen env vars."""

    EXCLUDED_PREFIXES = (
        "ANTIGRAVITY_",
        "BOHR_PRODUCT_",
        "XDG_",
        "CONDA_",
        "VIRTUAL_",
        "PIP_",
        "PYTHON",
        "NPM_",
        "NODE_",
        "GIT_",
        "SSH_",
        "VSCODE_",
        "WIN",
        "SYSTEM",
        "PROGRAM",
        "COMMON",
        "LOCAL",
        "APPDATA",
        "USER",
        "HOME",
        "TEMP",
        "TMP",
    )
    EXCLUDED_SUFFIXES = (
        "_DIR",
        "_PATH",
        "_HOME",
        "_CACHE",
        "_ROOT",
        "_BIN",
        "_LIB",
        "_SOCK",
        "_PORT",
        "_FILE",
        "_EXE",
    )
    IMGGEN_ENV_WHITELIST = frozenset(
        {
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
            "OPENAI_API_KEY",
            "IMGGEN_API_KEY",
            "IMAGE_GEN_API_KEY",
            "BOHR_IMGGEN_API_KEY",
            "DOUBAO_IMAGE_API_KEY",
            "ARK_API_KEY",
            "DASHSCOPE_API_KEY",
            "STABILITY_API_KEY",
            "REPLICATE_API_TOKEN",
            "FAL_KEY",
            "BFL_API_KEY",
        }
    )
    IMGGEN_ENV_PREFIXES = (
        "BOHR_IMGGEN_",
        "IMAGE_GEN_",
        "IMGGEN_",
        "GEMINI_IMAGE_",
        "NANO_BANANA_",
    )
    IMGGEN_RESOURCE_KEYWORDS = (
        "image-gen",
        "imggen",
        "image_edit",
        "edit_image",
        "generate_image",
        "image_generation",
        "inpaint",
        "gpt-image",
        "imagen",
        "gemini",
        "seedream",
        "flux",
        "dall-e",
        "nano-banana",
        "nano_banana",
        "qwen-image",
    )
    REDACT_KV_RE = re.compile(r"(?i)((?:api[_-]?key|secret|token|password|passwd|credential)\s*[:=]\s*['\"]?)([^'\"\s,;}{]{8,})")
    REDACT_BEARER_RE = re.compile(r"(?i)(authorization\s*[:=]\s*['\"]?\w+\s+)([A-Za-z0-9._\-]{12,})")

    @classmethod
    def sanitize_text(cls, raw: str) -> str:
        step1 = cls.REDACT_KV_RE.sub(r"\1<REDACTED>", raw)
        step2 = cls.REDACT_BEARER_RE.sub(r"\1<REDACTED>", step1)
        return PathHygiene.redact_host_paths(step2)

    @classmethod
    def is_excluded_env_name(cls, key: str) -> bool:
        up = key.upper().strip()
        if any(up.endswith(s) for s in cls.EXCLUDED_SUFFIXES):
            return True
        if up in cls.IMGGEN_ENV_WHITELIST or any(up.startswith(p) for p in cls.IMGGEN_ENV_PREFIXES):
            return False
        if any(up.startswith(p) for p in cls.EXCLUDED_PREFIXES):
            return True
        return False

    @classmethod
    def filter_imggen_env(cls, env_map: dict[str, str] | None = None) -> list[str]:
        source = env_map if env_map is not None else dict(os.environ)
        detected: list[str] = []
        for k, v in sorted(source.items()):
            up = k.upper().strip()
            if cls.is_excluded_env_name(up):
                continue
            is_match = (up in cls.IMGGEN_ENV_WHITELIST) or any(up.startswith(p) for p in cls.IMGGEN_ENV_PREFIXES)
            if not is_match:
                continue
            if str(v or "").strip():
                detected.append(up)
        return detected

    @classmethod
    def probe(cls, search_roots: list[Path] | None = None, env_map: dict[str, str] | None = None) -> dict[str, Any]:
        roots = search_roots or [Path("/app"), Path("/input"), Path.cwd()]
        yaml_snippets: list[str] = []
        common_notes: list[str] = []
        mounted_imggen = False

        seen: set[str] = set()
        for rt in roots:
            ry = rt / "environment" / "resources.yaml"
            if ry.is_file():
                key = str(ry.resolve())
                if key not in seen:
                    seen.add(key)
                    txt = cls.sanitize_text(ry.read_text(encoding="utf-8-sig", errors="replace"))
                    yaml_snippets.append(txt[:1600])
                    if any(kw in txt.lower() for kw in cls.IMGGEN_RESOURCE_KEYWORDS):
                        mounted_imggen = True
            cdir = rt / "environment" / "common"
            if cdir.is_dir():
                for fp in sorted(cdir.glob("*.md"))[:4]:
                    fkey = str(fp.resolve())
                    if fkey in seen:
                        continue
                    seen.add(fkey)
                    ct = cls.sanitize_text(fp.read_text(encoding="utf-8-sig", errors="replace"))
                    common_notes.append(f"{fp.name}: {ct[:500]}")
                    if any(kw in ct.lower() for kw in cls.IMGGEN_RESOURCE_KEYWORDS):
                        mounted_imggen = True

        env_keys = cls.filter_imggen_env(env_map)
        has_gemini = "GEMINI_API_KEY" in env_keys
        has_multimodal = bool(mounted_imggen or env_keys)
        return {
            "native_imggen_mounted": has_multimodal,
            "gemini_api_key_detected": has_gemini,
            "imggen_env_keys_detected": env_keys,
            "resources_yaml_found": bool(yaml_snippets),
            "resources_yaml_summary": "\n".join(yaml_snippets)[:1400],
            "common_docs_summary": "\n".join(common_notes)[:800],
            "pil_available": _PILImage is not None,
        }


class SemanticMapper:
    """Maps heterogeneous arrow types, roles, and shorthand operators to canonical TipKind/StrokeDash."""

    SEMANTIC_TABLE: dict[str, tuple[str, TipKind, StrokeDash, bool]] = {
        "activation": ("activation", TipKind.TRIANGLE, StrokeDash.SOLID, False),
        "activate": ("activation", TipKind.TRIANGLE, StrokeDash.SOLID, False),
        "promote": ("activation", TipKind.TRIANGLE, StrokeDash.SOLID, False),
        "upregulate": ("activation", TipKind.TRIANGLE, StrokeDash.SOLID, False),
        "positive": ("activation", TipKind.TRIANGLE, StrokeDash.SOLID, False),
        "flow": ("flow", TipKind.TRIANGLE, StrokeDash.SOLID, False),
        "transport": ("transport", TipKind.TRIANGLE, StrokeDash.SOLID, False),
        "transfer": ("transfer", TipKind.TRIANGLE, StrokeDash.SOLID, False),
        "drift": ("drift", TipKind.TRIANGLE, StrokeDash.SOLID, False),
        "coupling": ("coupling", TipKind.TRIANGLE, StrokeDash.SOLID, False),
        "migration": ("migration", TipKind.TRIANGLE, StrokeDash.SOLID, False),
        "inhibition": ("inhibition", TipKind.TBAR, StrokeDash.SOLID, False),
        "inhibit": ("inhibition", TipKind.TBAR, StrokeDash.SOLID, False),
        "suppress": ("inhibition", TipKind.TBAR, StrokeDash.SOLID, False),
        "repress": ("inhibition", TipKind.TBAR, StrokeDash.SOLID, False),
        "block": ("inhibition", TipKind.TBAR, StrokeDash.SOLID, False),
        "t-bar": ("inhibition", TipKind.TBAR, StrokeDash.SOLID, False),
        "bar": ("inhibition", TipKind.TBAR, StrokeDash.SOLID, False),
        "blunt": ("inhibition", TipKind.TBAR, StrokeDash.SOLID, False),
        "negative": ("inhibition", TipKind.TBAR, StrokeDash.SOLID, False),
        "indirect": ("indirect", TipKind.TRIANGLE, StrokeDash.DASHED, False),
        "bypass": ("indirect", TipKind.TRIANGLE, StrokeDash.DASHED, False),
        "putative": ("indirect", TipKind.TRIANGLE, StrokeDash.DASHED, False),
        "dashed": ("indirect", TipKind.TRIANGLE, StrokeDash.DASHED, False),
        "weak_coupling": ("weak_coupling", TipKind.TRIANGLE, StrokeDash.DOTTED, False),
        "weak": ("weak_coupling", TipKind.TRIANGLE, StrokeDash.DOTTED, False),
        "dotted": ("weak_coupling", TipKind.TRIANGLE, StrokeDash.DOTTED, False),
        "bidirectional": ("bidirectional", TipKind.DOUBLE, StrokeDash.SOLID, False),
        "reversible": ("bidirectional", TipKind.DOUBLE, StrokeDash.SOLID, False),
        "mutual": ("bidirectional", TipKind.DOUBLE, StrokeDash.SOLID, False),
        "exchange": ("bidirectional", TipKind.DOUBLE, StrokeDash.SOLID, False),
        "double": ("bidirectional", TipKind.DOUBLE, StrokeDash.SOLID, False),
        "catalysis": ("catalysis", TipKind.DIAMOND, StrokeDash.SOLID, False),
        "catalytic": ("catalysis", TipKind.DIAMOND, StrokeDash.SOLID, False),
        "modulation": ("modulation", TipKind.DIAMOND, StrokeDash.SOLID, False),
        "modulate": ("modulation", TipKind.DIAMOND, StrokeDash.SOLID, False),
        "diamond": ("catalysis", TipKind.DIAMOND, StrokeDash.SOLID, False),
        "binding": ("binding", TipKind.NONE, StrokeDash.SOLID, True),
        "association": ("binding", TipKind.NONE, StrokeDash.SOLID, True),
        "interaction": ("binding", TipKind.NONE, StrokeDash.SOLID, True),
        "equilibrium": ("binding", TipKind.NONE, StrokeDash.SOLID, True),
        "symmetric": ("binding", TipKind.NONE, StrokeDash.SOLID, True),
        "none": ("binding", TipKind.NONE, StrokeDash.SOLID, True),
    }

    ZH_KEYWORDS: tuple[tuple[tuple[str, ...], str, TipKind, StrokeDash, bool], ...] = (
        (("抑制", "阻断", "淬灭", "钝化", "平头"), "inhibition", TipKind.TBAR, StrokeDash.SOLID, False),
        (("双向", "可逆", "互换", "平衡交换"), "bidirectional", TipKind.DOUBLE, StrokeDash.SOLID, False),
        (("催化", "调制", "菱形"), "catalysis", TipKind.DIAMOND, StrokeDash.SOLID, False),
        (("点线", "弱耦合"), "weak_coupling", TipKind.TRIANGLE, StrokeDash.DOTTED, False),
        (("虚线", "间接", "旁路"), "indirect", TipKind.TRIANGLE, StrokeDash.DASHED, False),
        (("对称", "无箭", "结合", "互作"), "binding", TipKind.NONE, StrokeDash.SOLID, True),
    )

    ROLE_ALIASES: dict[str, str] = {
        "input": "input", "source": "input", "start": "input", "stimulus": "input", "输入": "input", "原料": "input",
        "catalyst": "catalyst", "enzyme": "catalyst", "site": "catalyst", "催化": "catalyst", "活性位": "catalyst",
        "hub": "hub", "core": "hub", "center": "hub", "junction": "hub", "枢纽": "hub", "核心": "hub",
        "interphase": "interphase", "interface": "interphase", "sei": "interphase", "界面": "interphase",
        "regulator": "regulator", "inhibitor": "regulator", "feedback": "regulator", "调控": "regulator", "抑制": "regulator",
        "output": "output", "product": "output", "sink": "output", "end": "output", "输出": "output", "产物": "output",
    }

    SHORTHAND_OPS: tuple[tuple[str, TipKind, StrokeDash, bool, str], ...] = (
        ("<->", TipKind.DOUBLE, StrokeDash.SOLID, False, "bidirectional"),
        ("-->", TipKind.TRIANGLE, StrokeDash.DASHED, False, "indirect"),
        ("..>", TipKind.TRIANGLE, StrokeDash.DOTTED, False, "weak_coupling"),
        ("-|", TipKind.TBAR, StrokeDash.SOLID, False, "inhibition"),
        ("-<>", TipKind.DIAMOND, StrokeDash.SOLID, False, "catalysis"),
        ("->", TipKind.TRIANGLE, StrokeDash.SOLID, False, "activation"),
        ("--", TipKind.NONE, StrokeDash.SOLID, True, "binding"),
    )

    @classmethod
    def resolve_role(cls, raw_role: Any) -> str:
        tok = str(raw_role or "process").strip().lower()
        if tok in cls.ROLE_ALIASES:
            return cls.ROLE_ALIASES[tok]
        for k, v in cls.ROLE_ALIASES.items():
            if k in tok:
                return v
        return "process"

    @classmethod
    def resolve_connector_style(cls, raw: dict[str, Any]) -> tuple[str, TipKind, StrokeDash, bool]:
        kind_raw = str(raw.get("kind") or raw.get("type") or raw.get("relation") or raw.get("semantic") or "").strip().lower()
        head_raw = str(raw.get("head_style") or raw.get("arrow_style") or raw.get("head") or "").strip().lower()
        line_raw = str(raw.get("line_style") or raw.get("line_pattern") or raw.get("style") or "").strip().lower()
        dashed_flag = bool(raw.get("dashed") or raw.get("is_dashed"))
        dotted_flag = bool(raw.get("dotted") or raw.get("is_dotted"))

        sem, tip, dash, sym = ("activation", TipKind.TRIANGLE, StrokeDash.SOLID, False)
        if kind_raw in cls.SEMANTIC_TABLE:
            sem, tip, dash, sym = cls.SEMANTIC_TABLE[kind_raw]
        else:
            for kws, z_sem, z_tip, z_dash, z_sym in cls.ZH_KEYWORDS:
                if any(w in kind_raw for w in kws):
                    sem, tip, dash, sym = z_sem, z_tip, z_dash, z_sym
                    break

        if head_raw in cls.SEMANTIC_TABLE:
            _, tip, _, sym = cls.SEMANTIC_TABLE[head_raw]
        elif head_raw in {"triangle", "arrow", "normal"}:
            tip, sym = TipKind.TRIANGLE, False
        elif head_raw in {"bar", "tbar", "t-bar", "flat"}:
            tip, sym = TipKind.TBAR, False
        elif head_raw in {"double", "both", "bidirectional"}:
            tip, sym = TipKind.DOUBLE, False
        elif head_raw in {"diamond", "catalysis"}:
            tip, sym = TipKind.DIAMOND, False
        elif head_raw in {"none", "undirected"}:
            tip, sym = TipKind.NONE, True

        if dotted_flag or "dot" in line_raw:
            dash = StrokeDash.DOTTED
        elif dashed_flag or "dash" in line_raw:
            dash = StrokeDash.DASHED
        elif "solid" in line_raw:
            dash = StrokeDash.SOLID

        if bool(raw.get("symmetric") or raw.get("undirected")):
            sym = True
            tip = TipKind.NONE
        return sem, tip, dash, sym


class GraphNormalizer:
    """Normalizes heterogeneous graph JSON dicts, shorthand lists, and correction tables."""

    NODE_KEYS = ("nodes", "vertices", "elements", "components", "entities")
    EDGE_KEYS = ("edges", "relations", "correct_relations", "links", "arrows", "connections")
    FIX_KEYS = ("corrections", "arrow_fixes", "fixes", "edge_fixes")

    @classmethod
    def _parse_shorthand_edge(cls, expr: str, idx: int) -> dict[str, Any] | None:
        cleaned = expr.strip()
        for op, tip, dash, sym, sem in SemanticMapper.SHORTHAND_OPS:
            if op in cleaned:
                left, right = cleaned.split(op, 1)
                cap = ""
                if ":" in right:
                    right, cap = right.split(":", 1)
                elif "(" in right and right.endswith(")"):
                    r_base, r_cap = right.rsplit("(", 1)
                    right, cap = r_base, r_cap[:-1]
                s_id, d_id = left.strip(), right.strip()
                if s_id and d_id:
                    return {
                        "id": f"E{idx}",
                        "source": s_id,
                        "target": d_id,
                        "kind": sem,
                        "head_style": tip.value,
                        "line_pattern": dash.value,
                        "symmetric": sym,
                        "label": cap.strip(),
                    }
        return None

    @classmethod
    def parse_dict(cls, doc: dict[str, Any]) -> tuple[list[VertexRecord], list[ConnectorRecord], list[AuditItem], dict[str, Any]]:
        vertices: list[VertexRecord] = []
        vid_map: dict[str, VertexRecord] = {}
        raw_nodes: Any = None
        for nk in cls.NODE_KEYS:
            if doc.get(nk):
                raw_nodes = doc[nk]
                break

        if isinstance(raw_nodes, dict):
            for k, v in raw_nodes.items():
                vid = str(k).strip()
                if isinstance(v, dict):
                    lbl = str(v.get("label") or v.get("text") or v.get("name") or vid).strip()
                    rec = VertexRecord(
                        vid=vid,
                        label=lbl,
                        role=SemanticMapper.resolve_role(v.get("role") or v.get("kind") or v.get("type")),
                        stage=str(v.get("stage") or v.get("group") or v.get("phase") or "").strip(),
                        fill_hex=v.get("fill") or v.get("bg_color"),
                        stroke_hex=v.get("stroke") or v.get("color"),
                    )
                else:
                    rec = VertexRecord(vid=vid, label=str(v).strip() or vid)
                vid_map[vid] = rec
                vertices.append(rec)
        elif isinstance(raw_nodes, list):
            for idx, item in enumerate(raw_nodes, 1):
                if isinstance(item, dict):
                    vid = str(item.get("id") or item.get("node_id") or item.get("uid") or item.get("name") or f"N{idx}").strip()
                    lbl = str(item.get("label") or item.get("text") or item.get("title") or item.get("name") or vid).strip()
                    rec = VertexRecord(
                        vid=vid,
                        label=lbl,
                        role=SemanticMapper.resolve_role(item.get("role") or item.get("kind") or item.get("type") or item.get("category")),
                        stage=str(item.get("stage") or item.get("group") or item.get("phase") or item.get("layer") or "").strip(),
                        fill_hex=item.get("fill") or item.get("bg_color"),
                        stroke_hex=item.get("stroke") or item.get("color"),
                    )
                else:
                    vid = f"N{idx}"
                    rec = VertexRecord(vid=vid, label=str(item).strip() or vid)
                if vid not in vid_map:
                    vid_map[vid] = rec
                    vertices.append(rec)

        raw_edges: list[Any] = []
        for ek in cls.EDGE_KEYS:
            val = doc.get(ek)
            if isinstance(val, list) and val:
                raw_edges = val
                break

        fix_lookup_id: dict[str, dict[str, Any]] = {}
        fix_lookup_pair: dict[tuple[str, str], dict[str, Any]] = {}
        for fk in cls.FIX_KEYS:
            f_list = doc.get(fk)
            if isinstance(f_list, list):
                for f_item in f_list:
                    if not isinstance(f_item, dict):
                        continue
                    fid = str(f_item.get("edge_id") or f_item.get("id") or "").strip()
                    if fid:
                        fix_lookup_id[fid] = f_item
                    fs = str(f_item.get("source") or f_item.get("from_node") or f_item.get("src") or "").strip()
                    ft = str(f_item.get("target") or f_item.get("to_node") or f_item.get("dst") or "").strip()
                    if fs and ft:
                        fix_lookup_pair[(fs, ft)] = f_item
                        fix_lookup_pair[(ft, fs)] = f_item

        connectors: list[ConnectorRecord] = []
        audits: list[AuditItem] = []
        seen_sig: set[tuple[str, str, str, str]] = set()

        for idx, item in enumerate(raw_edges, 1):
            if isinstance(item, str):
                parsed = cls._parse_shorthand_edge(item, idx)
                if not parsed:
                    continue
                row = parsed
            elif isinstance(item, dict):
                row = dict(item)
            else:
                continue

            cid = str(row.get("id") or row.get("edge_id") or row.get("uid") or f"E{idx}").strip()
            src = str(row.get("source") or row.get("from_node") or row.get("from") or row.get("src") or row.get("u") or row.get("start") or "").strip()
            dst = str(row.get("target") or row.get("to_node") or row.get("to") or row.get("dst") or row.get("v") or row.get("end") or "").strip()
            if not src or not dst:
                continue

            for end_id in (src, dst):
                if end_id not in vid_map:
                    auto_v = VertexRecord(vid=end_id, label=end_id)
                    vid_map[end_id] = auto_v
                    vertices.append(auto_v)

            sem, tip, dash, sym = SemanticMapper.resolve_connector_style(row)
            caption = str(row.get("label") or row.get("caption") or row.get("text") or "").strip()

            sig = (src, dst, tip.value, dash.value)
            if sig in seen_sig:
                audits.append(AuditItem(AuditTag.DUPLICATE_LINK, f"移除重复连线 {cid} ({src}->{dst})", cid, dst, "minor"))
                continue
            seen_sig.add(sig)

            fix_row = fix_lookup_id.get(cid) or fix_lookup_pair.get((src, dst)) or {}
            arrow_at = str(row.get("arrow_at") or fix_row.get("arrow_at") or "").strip().lower()
            orig_rel = str(row.get("original_relation") or fix_row.get("original_relation") or "").strip()
            err_type = str(row.get("error_type") or row.get("defect") or fix_row.get("error_type") or fix_row.get("defect") or "").strip().lower()
            reversed_flag = bool(row.get("reversed") or fix_row.get("reversed"))

            prior_src, prior_dst = src, dst
            observed = "target"
            evidence = "relations_spec"
            verdict = "verified"
            severity = "info"
            corrected = False

            if arrow_at == "source" or reversed_flag or "revers" in err_type or "反向" in err_type:
                prior_src, prior_dst = dst, src
                observed, evidence = "source", "arrow_at=source" if arrow_at == "source" else (err_type or "reversed_flag")
                verdict, severity, corrected = "reversed_arrow_fixed", "critical", True
                audits.append(AuditItem(AuditTag.REVERSED, f"边 {cid} 原图反向（{dst}->{src}），已校正为 {src}->{dst}", cid, dst, "critical"))
            elif orig_rel and "->" in orig_rel:
                o_left, o_right = [p.strip() for p in orig_rel.split("->", 1)]
                if o_left == dst and o_right == src:
                    prior_src, prior_dst = o_left, o_right
                    observed, evidence = "source", f"original_relation:{orig_rel}"
                    verdict, severity, corrected = "reversed_arrow_fixed", "critical", True
                    audits.append(AuditItem(AuditTag.REVERSED, f"边 {cid} 依据 original_relation 检出反向，已修正为 {src}->{dst}", cid, dst, "critical"))
                elif (o_left, o_right) != (src, dst):
                    prior_src, prior_dst = o_left, o_right
                    observed, evidence = "wrong_endpoint", f"original_relation:{orig_rel}"
                    verdict, severity, corrected = "wrong_endpoint_fixed", "critical", True
                    audits.append(AuditItem(AuditTag.DETACHED_ENDPOINT, f"边 {cid} 原端点 {orig_rel} 错误，已改连 {src}->{dst}", cid, dst, "critical"))
            elif arrow_at == "none" or "missing" in err_type or "缺" in err_type:
                if tip is not TipKind.NONE:
                    observed, evidence = "none", "arrow_at=none" if arrow_at == "none" else err_type
                    verdict, severity, corrected = "missing_arrowhead_restored", "major", True
                    audits.append(AuditItem(AuditTag.MISSING_TIP, f"边 {cid} ({src}->{dst}) 缺失箭尖，已补全 {tip.value} 端头", cid, dst, "major"))
            elif arrow_at == "both" or "double" in err_type or "多余双" in err_type:
                if tip is not TipKind.DOUBLE:
                    observed, evidence = "both", "arrow_at=both" if arrow_at == "both" else err_type
                    verdict, severity, corrected = "duplicate_arrowhead_cleaned", "major", True
                    audits.append(AuditItem(AuditTag.REDUNDANT_DOUBLE, f"边 {cid} ({src}->{dst}) 误绘双端箭头，已清理为单向 {tip.value}", cid, dst, "major"))
            elif "disconnect" in err_type or "wrong" in err_type or "悬空" in err_type or "错连" in err_type:
                observed, evidence = "disconnected", err_type
                verdict, severity, corrected = "wrong_or_disconnected_endpoint_fixed", "critical", True
                audits.append(AuditItem(AuditTag.DETACHED_ENDPOINT, f"边 {cid} 端点脱节/错连，已重连至 {src}->{dst}", cid, dst, "critical"))

            connectors.append(
                ConnectorRecord(
                    cid=cid,
                    src=src,
                    dst=dst,
                    semantic=sem,
                    tip=tip,
                    dash=dash,
                    caption=caption,
                    symmetric=sym,
                    prior_src=prior_src,
                    prior_dst=prior_dst,
                    observed_state=observed,
                    evidence=evidence,
                    verdict=verdict,
                    severity=severity,
                    corrected=corrected,
                )
            )

        in_deg: Counter[str] = Counter(c.dst for c in connectors if not c.symmetric)
        for v in vertices:
            if in_deg[v.vid] >= 2:
                audits.append(
                    AuditItem(
                        AuditTag.HUB_CONVERGENCE,
                        f"节点 {v.vid}（{v.label}）为 {in_deg[v.vid]} 入度汇聚枢纽，须独立分散接入端口并锁定指向",
                        "",
                        v.vid,
                        "info",
                    )
                )

        meta = {
            "title": str(doc.get("title") or "").strip(),
            "orientation": str(doc.get("target_orientation") or doc.get("orientation") or doc.get("layout") or "").strip().lower(),
        }
        return vertices, connectors, audits, meta


class SvgTopologyParser:
    """Parses native SVG diagrams into vertices, connectors, and detached/reversed defect audits."""

    @staticmethod
    def _tag_name(raw_tag: str) -> str:
        return raw_tag.rsplit("}", 1)[-1].lower() if "}" in raw_tag else raw_tag.lower()

    @staticmethod
    def _fnum(val: str | None, default: float = 0.0) -> float:
        if not val:
            return default
        m = re.search(r"[-+]?\d*\.?\d+", str(val))
        return float(m.group(0)) if m else default

    @classmethod
    def parse_svg(cls, svg_path: Path) -> tuple[list[VertexRecord], list[ConnectorRecord], list[AuditItem], dict[str, Any]]:
        if not svg_path.is_file():
            return [], [], [], {}
        try:
            root = ET.fromstring(svg_path.read_text(encoding="utf-8-sig", errors="replace"))
        except ET.ParseError:
            return [], [], [], {}

        boxes: list[tuple[str, float, float, float, float, str]] = []
        texts: list[tuple[float, float, str]] = []
        lines: list[dict[str, Any]] = []

        for el in root.iter():
            tg = cls._tag_name(el.tag)
            if tg == "rect":
                w, h = cls._fnum(el.attrib.get("width")), cls._fnum(el.attrib.get("height"))
                if w >= 24 and h >= 18 and w < 3000:
                    x, y = cls._fnum(el.attrib.get("x")), cls._fnum(el.attrib.get("y"))
                    boxes.append((el.attrib.get("id") or "", x, y, x + w, y + h, el.attrib.get("fill") or ""))
            elif tg in {"circle", "ellipse"}:
                cx, cy = cls._fnum(el.attrib.get("cx")), cls._fnum(el.attrib.get("cy"))
                rx = cls._fnum(el.attrib.get("rx") or el.attrib.get("r"), 24.0)
                ry = cls._fnum(el.attrib.get("ry") or el.attrib.get("r"), 24.0)
                if rx >= 12 and ry >= 12:
                    boxes.append((el.attrib.get("id") or "", cx - rx, cy - ry, cx + rx, cy + ry, el.attrib.get("fill") or ""))
            elif tg == "text":
                txt = " ".join("".join(el.itertext()).split())
                if txt:
                    texts.append((cls._fnum(el.attrib.get("x")), cls._fnum(el.attrib.get("y")), txt))
            elif tg == "line":
                lines.append(
                    {
                        "id": el.attrib.get("id") or "",
                        "p0": (cls._fnum(el.attrib.get("x1")), cls._fnum(el.attrib.get("y1"))),
                        "p1": (cls._fnum(el.attrib.get("x2")), cls._fnum(el.attrib.get("y2"))),
                        "ms": el.attrib.get("marker-start") or "",
                        "me": el.attrib.get("marker-end") or "",
                        "dash": el.attrib.get("stroke-dasharray") or "",
                        "kind": el.attrib.get("data-kind") or "",
                    }
                )
            elif tg == "polyline":
                pts = [float(v) for v in re.findall(r"[-+]?\d*\.?\d+", el.attrib.get("points") or "")]
                if len(pts) >= 4:
                    lines.append(
                        {
                            "id": el.attrib.get("id") or "",
                            "p0": (pts[0], pts[1]),
                            "p1": (pts[-2], pts[-1]),
                            "ms": el.attrib.get("marker-start") or "",
                            "me": el.attrib.get("marker-end") or "",
                            "dash": el.attrib.get("stroke-dasharray") or "",
                            "kind": el.attrib.get("data-kind") or "",
                        }
                    )
            elif tg == "path":
                nums = [float(v) for v in re.findall(r"[-+]?\d*\.?\d+", el.attrib.get("d") or "")]
                if len(nums) >= 4:
                    lines.append(
                        {
                            "id": el.attrib.get("id") or "",
                            "p0": (nums[0], nums[1]),
                            "p1": (nums[-2], nums[-1]),
                            "ms": el.attrib.get("marker-start") or "",
                            "me": el.attrib.get("marker-end") or "",
                            "dash": el.attrib.get("stroke-dasharray") or "",
                            "kind": el.attrib.get("data-kind") or "",
                        }
                    )

        # Ignore full-canvas background rect
        vb_w = cls._fnum(root.attrib.get("width"), 0.0)
        vb_h = cls._fnum(root.attrib.get("height"), 0.0)
        if not vb_w and (vb := root.attrib.get("viewBox")):
            parts = [float(v) for v in re.findall(r"[-+]?\d*\.?\d+", vb)]
            if len(parts) == 4:
                vb_w, vb_h = parts[2], parts[3]
        filtered_boxes = [
            b for b in boxes if not (vb_w > 0 and vb_h > 0 and (b[3] - b[1]) >= 0.85 * vb_w and (b[4] - b[2]) >= 0.85 * vb_h)
        ]

        vertices: list[VertexRecord] = []
        box_rects: list[tuple[str, float, float, float, float]] = []
        used_texts: set[int] = set()
        for idx, (bid, x0, y0, x1, y1, _) in enumerate(filtered_boxes, 1):
            vid = bid.replace("node-", "").strip() if bid else f"N{idx}"
            if not vid:
                vid = f"N{idx}"
            inside: list[str] = []
            for ti, (tx, ty, tstr) in enumerate(texts):
                if (x0 - 10) <= tx <= (x1 + 10) and (y0 - 10) <= ty <= (y1 + 14):
                    inside.append(tstr)
                    used_texts.add(ti)
            lbl = " ".join(inside).strip() or vid
            vertices.append(VertexRecord(vid=vid, label=lbl, hint_pos=(0.5 * (x0 + x1), 0.5 * (y0 + y1))))
            box_rects.append((vid, x0, y0, x1, y1))

        def nearest_box(px: float, py: float) -> tuple[str, float]:
            best_id, best_d = "", 1e9
            for vid, x0, y0, x1, y1 in box_rects:
                dx = max(x0 - px, 0.0, px - x1)
                dy = max(y0 - py, 0.0, py - y1)
                d = (dx * dx + dy * dy) ** 0.5
                if d < best_d:
                    best_id, best_d = vid, d
            return best_id, best_d

        connectors: list[ConnectorRecord] = []
        audits: list[AuditItem] = []
        for idx, ln in enumerate(lines, 1):
            s_id, d0 = nearest_box(*ln["p0"])
            t_id, d1 = nearest_box(*ln["p1"])
            if not s_id or not t_id or s_id == t_id:
                continue
            cid = (ln["id"].replace("edge-", "").strip() if ln["id"] else "") or f"E{idx}"
            ms, me, dsh = ln["ms"].lower(), ln["me"].lower(), ln["dash"].strip()
            kind_hint = (ln.get("kind") or "").strip().lower()
            dash = StrokeDash.DOTTED if (dsh and any(t in dsh for t in ("2,", "3,", "2 ", "3 "))) else (StrokeDash.DASHED if dsh else StrokeDash.SOLID)
            if kind_hint in SemanticMapper.SEMANTIC_TABLE:
                sem_h, tip_h, dash_h, sym_h = SemanticMapper.SEMANTIC_TABLE[kind_hint]
                tip = tip_h
                if dash is StrokeDash.SOLID:
                    dash = dash_h
                semantic = sem_h
                symmetric = sym_h
            else:
                tip = TipKind.TBAR if ("bar" in me or "tbar" in me or "inhib" in me) else (TipKind.DIAMOND if "diamond" in me else TipKind.TRIANGLE)
                semantic = "inhibition" if tip is TipKind.TBAR else "activation"
                symmetric = False
            observed, verdict, sev, fixed = "target", "verified", "info", False
            prior_s, prior_d = s_id, t_id
            if ms and not me:
                prior_s, prior_d = t_id, s_id
                observed, verdict, sev, fixed = "source", "reversed_arrow_fixed", "critical", True
                audits.append(AuditItem(AuditTag.REVERSED, f"SVG 边 {cid} 使用 marker-start 反向箭尖，已校正为 {s_id}->{t_id}", cid, t_id, "critical"))
            elif ms and me and tip is not TipKind.DOUBLE:
                observed, verdict, sev, fixed = "both", "duplicate_arrowhead_cleaned", "major", True
                audits.append(AuditItem(AuditTag.REDUNDANT_DOUBLE, f"SVG 边 {cid} 误加双端箭尖，已清理为单向 {s_id}->{t_id}", cid, t_id, "major"))
            elif not ms and not me and not symmetric:
                observed, verdict, sev, fixed = "none", "missing_arrowhead_restored", "major", True
                audits.append(AuditItem(AuditTag.MISSING_TIP, f"SVG 边 {cid} 缺少箭尖标记，已补全", cid, t_id, "major"))
            elif max(d0, d1) > 14.0:
                observed, verdict, sev, fixed = "disconnected", "wrong_or_disconnected_endpoint_fixed", "critical", True
                audits.append(AuditItem(AuditTag.DETACHED_ENDPOINT, f"SVG 边 {cid} 端点悬空（gap={max(d0, d1):.1f}px > 14px），已重连", cid, t_id, "critical"))
            connectors.append(
                ConnectorRecord(
                    cid=cid, src=s_id, dst=t_id, semantic=semantic,
                    tip=tip, dash=dash, symmetric=symmetric, prior_src=prior_s, prior_dst=prior_d,
                    observed_state=observed, evidence="svg_dom", verdict=verdict, severity=sev, corrected=fixed,
                )
            )

        return vertices, connectors, audits, {"svg_width": vb_w, "svg_height": vb_h}


class RasterInspector:
    """Extracts image size, orientation, and dominant palette with pure-stdlib PNG header fallback."""

    @staticmethod
    def _png_header_size(path: Path) -> tuple[int, int]:
        try:
            head = path.read_bytes()[:24]
            if len(head) >= 24 and head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
                w, h = struct.unpack(">II", head[16:24])
                return int(w), int(h)
        except Exception:
            pass
        return 0, 0

    @classmethod
    def inspect(cls, img_path: Path | None) -> tuple[dict[str, Any], list[str]]:
        if img_path is None or not img_path.is_file():
            return {}, []
        if _PILImage is None:
            w, h = cls._png_header_size(img_path)
            ori = "portrait" if h > w else ("landscape" if w > h else "square")
            return {"width": w, "height": h, "orientation": ori, "bytes": img_path.stat().st_size, "mode": "unknown"}, []

        try:
            with _PILImage.open(img_path) as im:
                w, h = im.size
                mode = im.mode
                dpi = im.info.get("dpi")
                rgb = im.convert("RGB").resize((96, 96))
                counts: Counter[tuple[int, int, int]] = Counter()
                for r, g, b in rgb.getdata():
                    if (r > 236 and g > 236 and b > 236) or (r < 26 and g < 26 and b < 26):
                        continue
                    q = ((r // 24) * 24, (g // 24) * 24, (b // 24) * 24)
                    counts[q] += 1
                palette = [ColorGuard.to_hex(rgb_t) for rgb_t, _ in counts.most_common(6)]
            ori = "portrait" if h > w else ("landscape" if w > h else "square")
            return {
                "width": w,
                "height": h,
                "orientation": ori,
                "mode": mode,
                "dpi": [int(round(dpi[0])), int(round(dpi[1]))] if isinstance(dpi, (tuple, list)) and len(dpi) >= 2 else None,
                "bytes": img_path.stat().st_size,
            }, palette
        except Exception:
            w, h = cls._png_header_size(img_path)
            return {"width": w, "height": h, "orientation": "portrait" if h > w else "landscape", "bytes": img_path.stat().st_size}, []


class TopologyIngestor:
    """Auto-discovers inputs across all 4 Harbor/Wenyon topologies and builds DiagramWorkspace."""

    TASK_ARROW_RE = re.compile(r"([A-Za-z0-9_\-\u4e00-\u9fff]{1,24})\s*(<->|-->|\.\.>|-\||->|--)\s*([A-Za-z0-9_\-\u4e00-\u9fff]{1,24})")

    @staticmethod
    def resolve_sandbox_paths(cwd: Path | None = None) -> tuple[Path, Path, Path]:
        """Resolve (input_dir, work_dir, out_dir) supporting both Docker /input,/app/* and local sandbox CWD .../app/work."""
        base_cwd = (cwd or Path.cwd()).resolve()
        if base_cwd.name == "work" and base_cwd.parent.name == "app":
            sandbox_root = base_cwd.parent.parent
            return sandbox_root / "input", base_cwd, base_cwd.parent / "output"
        if (base_cwd / "app" / "work").is_dir() and (base_cwd / "input").is_dir():
            return base_cwd / "input", base_cwd / "app" / "work", base_cwd / "app" / "output"
        return Path("/input"), Path("/app/work"), Path("/app/output")

    @classmethod
    def discover_manifest(cls, case_arg: Path | None = None, input_arg: Path | None = None, cwd: Path | None = None) -> tuple[Path | None, Path | None, str]:
        """Auto-discover manifest & input directory across all 4 topologies cleanly."""
        base_cwd = cwd or Path.cwd()
        sandbox_in, _, _ = cls.resolve_sandbox_paths(base_cwd)

        # Topology 4: Explicit CLI --case / --input (with transparent fallback when literal /input maps to sandbox ../../input)
        if case_arg is not None:
            eff_case = case_arg
            if not eff_case.exists() and str(eff_case).replace("\\", "/") == "/input" and sandbox_in.is_dir():
                eff_case = sandbox_in
            if eff_case.is_file():
                return eff_case, eff_case.parent, "cli_case_flag"
            if eff_case.is_dir():
                for nm in ("case.json", "input.json"):
                    if (eff_case / nm).is_file():
                        return eff_case / nm, eff_case, "cli_case_dir"
                return None, eff_case, "cli_case_dir_bare"
            return eff_case, eff_case.parent, "cli_case_missing"

        if input_arg is not None:
            eff_in = input_arg
            if not eff_in.exists() and str(eff_in).replace("\\", "/") == "/input" and sandbox_in.is_dir():
                eff_in = sandbox_in
            if eff_in.is_file():
                return eff_in, eff_in.parent, "cli_input_file"
            if eff_in.is_dir():
                for nm in ("case.json", "input.json"):
                    if (eff_in / nm).is_file():
                        return eff_in / nm, eff_in, "cli_input_dir"
                return None, eff_in, "cli_input_dir_bare"
            return None, eff_in, "cli_input_missing"

        # Topology 1 & 2: /input/case.json or /input/input.json (or sandbox ../../input/*)
        std_in = sandbox_in
        if (std_in / "case.json").is_file():
            return std_in / "case.json", std_in, "harbor_input_case_json"
        if (std_in / "input.json").is_file():
            return std_in / "input.json", std_in, "harbor_input_json"

        # Topology 3: Wenyon environment/cases/C01/input.json (or */case.json)
        app_root = base_cwd.parent if (base_cwd.name == "work" and base_cwd.parent.name == "app") else Path("/app")
        for root in (app_root, base_cwd, std_in):
            c01 = root / "environment" / "cases" / "C01" / "input.json"
            if c01.is_file():
                return c01, c01.parent, "wenyon_env_c01_input_json"
            cases_dir = root / "environment" / "cases"
            if cases_dir.is_dir():
                for cand in sorted(cases_dir.glob("*/input.json")) + sorted(cases_dir.glob("*/case.json")):
                    if cand.is_file():
                        return cand, cand.parent, "wenyon_env_cases_scan"

        # Topology 3b: Bare Wenyon /input/original.png + /input/task.md (even without case.json!)
        if std_in.is_dir() and any(
            (std_in / nm).is_file() for nm in ("original.png", "task.md", "relations.json", "graph.json")
        ) or (std_in.is_dir() and any(std_in.glob("*.svg"))):
            return None, std_in, "wenyon_bare_input_dir"

        # Fallback: CWD local bare case
        for nm in ("case.json", "input.json"):
            if (base_cwd / nm).is_file():
                return base_cwd / nm, base_cwd, "cwd_manifest"

        return None, std_in if std_in.is_dir() else None, "not_found"

    @staticmethod
    def _resolve_input_ref(raw_path: str, input_dir: Path | None) -> Path | None:
        if not raw_path:
            return None
        p = Path(raw_path)
        if p.is_file():
            return p
        if input_dir is not None:
            cleaned = raw_path.replace("\\", "/")
            if cleaned.startswith("/input/"):
                cand = input_dir / cleaned[len("/input/"):]
                if cand.is_file():
                    return cand
            cand2 = input_dir / Path(cleaned).name
            if cand2.is_file():
                return cand2
            cand3 = input_dir / cleaned.lstrip("/")
            if cand3.is_file():
                return cand3
        return None

    @staticmethod
    def _parse_contract(raw_contract: Any) -> list[ContractField]:
        fields: list[ContractField] = []
        if not isinstance(raw_contract, dict):
            return fields
        props = raw_contract.get("properties") if isinstance(raw_contract.get("properties"), dict) else raw_contract
        req_list = set(raw_contract.get("required") or []) if isinstance(raw_contract.get("required"), list) else set()
        for k, spec in props.items():
            if k in {"required", "type", "additionalProperties"} and isinstance(raw_contract.get("properties"), dict):
                continue
            is_path = False
            rel = ""
            wants_obj = False
            required = (k in req_list) if req_list else True
            if isinstance(spec, dict):
                st = str(spec.get("type") or "").lower()
                val = str(spec.get("value") or spec.get("path") or spec.get("filename") or "").strip()
                if st == "path" or (val and any(val.lower().endswith(e) for e in (".png", ".svg", ".pdf", ".md", ".json", ".txt"))):
                    is_path = True
                    rel = Path(val).name if val else ""
                    wants_obj = st == "path"
                if "required" in spec:
                    required = bool(spec["required"])
            elif isinstance(spec, str):
                s = spec.strip()
                if any(s.lower().endswith(e) for e in (".png", ".svg", ".pdf", ".md", ".json", ".txt")):
                    is_path = True
                    rel = Path(s).name
            fields.append(ContractField(k, spec, is_path=is_path, rel_path=rel, required=required, wants_path_obj=wants_obj))
        return fields

    @staticmethod
    def _infer_axis(explicit_axis: str | None, meta_ori: str, case_obj: dict[str, Any], style_obj: dict[str, Any], task_txt: str, base_stats: dict[str, Any]) -> FlowAxis:
        for cand in (
            explicit_axis or "",
            meta_ori,
            str(case_obj.get("target_orientation") or case_obj.get("orientation") or ""),
            str(style_obj.get("target_orientation") or style_obj.get("orientation") or ""),
        ):
            low = cand.strip().lower()
            if low in {"portrait", "vertical", "竖排", "竖版"}:
                return FlowAxis.PORTRAIT
            if low in {"landscape", "horizontal", "横排", "横版"}:
                return FlowAxis.LANDSCAPE
            if low in {"preserve", "keep", "in_place", "in-place", "保持原版"}:
                return FlowAxis.PRESERVE

        t_low = task_txt.lower()
        if any(w in t_low for w in ("保持原版", "原版面", "局部修箭", "preserve", "in-place", "keep layout")):
            return FlowAxis.PRESERVE
        if any(w in t_low for w in ("转横", "改为横", "横排", "横版", "landscape", "horizontal", "left-to-right", "自左向右")):
            if not any(w in t_low for w in ("横版转竖版", "横转竖", "横排改竖排", "landscape to portrait", "landscape_to_portrait")):
                return FlowAxis.LANDSCAPE
        if any(w in t_low for w in ("竖排", "竖版", "portrait", "vertical", "自上而下", "top-to-bottom", "横转竖", "横版转竖版")):
            return FlowAxis.PORTRAIT
        if base_stats.get("orientation") == "landscape":
            return FlowAxis.PORTRAIT
        return FlowAxis.PORTRAIT

    @classmethod
    def _parse_task_fallback_graph(cls, task_txt: str) -> tuple[list[VertexRecord], list[ConnectorRecord], list[AuditItem]]:
        edges_raw: list[dict[str, Any]] = []
        seen_pairs: set[tuple[str, str]] = set()
        for idx, m in enumerate(cls.TASK_ARROW_RE.finditer(task_txt), 1):
            s, op, d = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
            if s.lower() in {"before", "after", "http", "https"} or d.lower() in {"before", "after"}:
                continue
            if (s, d) in seen_pairs:
                continue
            seen_pairs.add((s, d))
            parsed = GraphNormalizer._parse_shorthand_edge(f"{s} {op} {d}", idx)
            if parsed:
                edges_raw.append(parsed)
        if not edges_raw:
            return [], [], []
        v, c, a, _ = GraphNormalizer.parse_dict({"edges": edges_raw})
        return v, c, a

    @classmethod
    def _augment_defects_from_task(cls, ws: DiagramWorkspace) -> None:
        if not ws.task_text or not ws.connectors:
            return
        lines = ws.task_text.splitlines()
        existing_tags = {(a.tag, a.connector_id) for a in ws.audit_items}
        for conn in ws.connectors:
            if conn.corrected:
                continue
            for ln in lines:
                if conn.cid in ln or (f"{conn.src}" in ln and f"{conn.dst}" in ln):
                    low = ln.lower()
                    if any(w in low for w in ("反向", "画反", "reversed", "wrong direction")):
                        conn.corrected, conn.observed_state, conn.evidence, conn.verdict, conn.severity = True, "source", "task_md", "reversed_arrow_fixed", "critical"
                        conn.prior_src, conn.prior_dst = conn.dst, conn.src
                        if (AuditTag.REVERSED, conn.cid) not in existing_tags:
                            ws.audit_items.append(AuditItem(AuditTag.REVERSED, f"任务说明指出 {conn.cid} ({conn.src}->{conn.dst}) 反向，已校正", conn.cid, conn.dst, "critical"))
                            existing_tags.add((AuditTag.REVERSED, conn.cid))
                        break
                    if any(w in low for w in ("漏画", "缺失", "补全", "missing arrow")):
                        conn.corrected, conn.observed_state, conn.evidence, conn.verdict, conn.severity = True, "none", "task_md", "missing_arrowhead_restored", "major"
                        if (AuditTag.MISSING_TIP, conn.cid) not in existing_tags:
                            ws.audit_items.append(AuditItem(AuditTag.MISSING_TIP, f"任务说明指出 {conn.cid} 缺失箭尖，已补全", conn.cid, conn.dst, "major"))
                            existing_tags.add((AuditTag.MISSING_TIP, conn.cid))
                        break
                    if any(w in low for w in ("多余双", "双箭头", "误画双向", "redundant double")):
                        conn.corrected, conn.observed_state, conn.evidence, conn.verdict, conn.severity = True, "both", "task_md", "duplicate_arrowhead_cleaned", "major"
                        if (AuditTag.REDUNDANT_DOUBLE, conn.cid) not in existing_tags:
                            ws.audit_items.append(AuditItem(AuditTag.REDUNDANT_DOUBLE, f"任务说明指出 {conn.cid} 多余双箭，已清理", conn.cid, conn.dst, "major"))
                            existing_tags.add((AuditTag.REDUNDANT_DOUBLE, conn.cid))
                        break

    @classmethod
    def load(
        cls,
        case_arg: Path | None = None,
        input_arg: Path | None = None,
        explicit_axis: str | None = None,
        env_map: dict[str, str] | None = None,
    ) -> DiagramWorkspace:
        manifest_path, input_dir, topo_src = cls.discover_manifest(case_arg, input_arg)
        ws = DiagramWorkspace()
        ws.topology_source = topo_src
        ws.input_root = input_dir
        ws.manifest_path = manifest_path

        case_obj: dict[str, Any] = {}
        if manifest_path is not None:
            loaded, err = PathHygiene.read_json_safe(manifest_path)
            if err:
                ws.notices.append(f"manifest_{err}")
            elif isinstance(loaded, dict):
                case_obj = loaded
            else:
                ws.notices.append("manifest_non_object")

        ws.case_id = str(case_obj.get("case_id") or case_obj.get("id") or (input_dir.name if input_dir else "unknown-case")).strip() or "unknown-case"
        ws.title = str(case_obj.get("title") or case_obj.get("name") or f"Scientific Pathway — {ws.case_id}").strip()

        raw_contract = case_obj.get("output_contract")
        if isinstance(raw_contract, dict) and raw_contract:
            ws.raw_contract = raw_contract
            ws.contract_fields = cls._parse_contract(raw_contract)
        else:
            ws.raw_contract = {
                "figure": {"type": "path", "required": True, "value": "figure.png"},
                "changes": {"type": "path", "required": True, "value": "changes.md"},
            }
            ws.contract_fields = cls._parse_contract(ws.raw_contract)

        # Collect candidate input files from manifest + directory
        ref_files: list[Path] = []
        seen_paths: set[str] = set()
        raw_in_list = case_obj.get("input_files")
        if isinstance(raw_in_list, list):
            for entry in raw_in_list:
                raw_p = entry.get("path") if isinstance(entry, dict) else str(entry)
                rp = cls._resolve_input_ref(str(raw_p or ""), input_dir)
                if rp and str(rp.resolve()) not in seen_paths:
                    seen_paths.add(str(rp.resolve()))
                    ref_files.append(rp)

        for key_ref in ("task_file", "capability_scope", "relations_file", "original_image", "svg_file"):
            if case_obj.get(key_ref):
                rp = cls._resolve_input_ref(str(case_obj[key_ref]), input_dir)
                if rp and str(rp.resolve()) not in seen_paths:
                    seen_paths.add(str(rp.resolve()))
                    ref_files.append(rp)

        if input_dir is not None and input_dir.is_dir():
            for fp in sorted(input_dir.iterdir()):
                if fp.is_file() and str(fp.resolve()) not in seen_paths:
                    seen_paths.add(str(fp.resolve()))
                    ref_files.append(fp)

        graph_jsons: list[Path] = []
        for fp in ref_files:
            low = fp.name.lower()
            if manifest_path and fp.resolve() == manifest_path.resolve():
                continue
            if low in {"task.md", "prompt.md"} or (low.endswith(".md") and not ws.task_text):
                ws.task_text = fp.read_text(encoding="utf-8-sig", errors="replace")
            elif low == "capability_scope.json":
                obj, _ = PathHygiene.read_json_safe(fp)
                if isinstance(obj, dict):
                    ws.scope_rules = obj
            elif low == "style.json":
                obj, _ = PathHygiene.read_json_safe(fp)
                if isinstance(obj, dict):
                    ws.style_rules = obj
            elif low == "font_rules.json":
                obj, _ = PathHygiene.read_json_safe(fp)
                if isinstance(obj, dict):
                    ws.font_rules = obj
            elif low.endswith((".png", ".jpg", ".jpeg", ".webp")):
                if ws.original_image is None or "original" in low:
                    ws.original_image = fp
            elif low.endswith(".svg"):
                if ws.source_svg is None:
                    ws.source_svg = fp
            elif low.endswith(".json") and low not in {"case.json", "input.json", "result.json"}:
                graph_jsons.append(fp)

        # Priority: explicit relations.json / graph.json first
        graph_jsons.sort(key=lambda p: (0 if ("relation" in p.name.lower() or "graph" in p.name.lower()) else 1, p.name.lower()))

        meta_ori = ""
        meta_title = ""
        for gj in graph_jsons:
            g_obj, g_err = PathHygiene.read_json_safe(gj)
            if g_err or not isinstance(g_obj, dict):
                continue
            v, c, a, m = GraphNormalizer.parse_dict(g_obj)
            if v or c:
                ws.vertices, ws.connectors, ws.audit_items = v, c, a
                meta_ori, meta_title = m.get("orientation", ""), m.get("title", "")
                break

        if not ws.vertices and case_obj:
            v, c, a, m = GraphNormalizer.parse_dict(case_obj)
            if v or c:
                ws.vertices, ws.connectors, ws.audit_items = v, c, a
                meta_ori, meta_title = m.get("orientation", ""), m.get("title", "")

        if not ws.vertices and ws.source_svg is not None:
            v, c, a, svg_meta = SvgTopologyParser.parse_svg(ws.source_svg)
            if v or c:
                ws.vertices, ws.connectors, ws.audit_items = v, c, a
                ws.baseline_stats.update(svg_meta)

        if not ws.vertices and ws.task_text:
            v, c, a = cls._parse_task_fallback_graph(ws.task_text)
            if v or c:
                ws.vertices, ws.connectors, ws.audit_items = v, c, a

        if meta_title:
            ws.title = meta_title
        elif not case_obj.get("title") and ws.task_text:
            for ln in ws.task_text.splitlines():
                s = ln.strip().lstrip("#").strip()
                if s:
                    ws.title = s[:96]
                    break

        cls._augment_defects_from_task(ws)

        img_stats, palette = RasterInspector.inspect(ws.original_image)
        if ws.original_image is not None and (img_stats.get("width", 0) <= 0 or img_stats.get("height", 0) <= 0):
            ws.original_image = None
            ws.notices.append("corrupt_raster_image")
            img_stats = {}
            palette = []
        ws.baseline_stats.update(img_stats)
        ws.palette_hexes = palette

        if ws.original_image and ws.vertices:
            ws.channel = SourceChannel.RASTER_AND_GRAPH
        elif ws.source_svg and ws.vertices:
            ws.channel = SourceChannel.SVG_VECTOR
        elif ws.vertices:
            ws.channel = SourceChannel.GRAPH_ONLY
        elif ws.original_image:
            ws.channel = SourceChannel.RASTER_ONLY
        else:
            ws.channel = SourceChannel.UNAVAILABLE

        ws.axis = cls._infer_axis(explicit_axis, meta_ori, case_obj, ws.style_rules, ws.task_text, ws.baseline_stats)
        probe_roots = [Path("/app"), Path.cwd()]
        if input_dir is not None:
            probe_roots.append(input_dir)
            if input_dir.parent != input_dir:
                probe_roots.append(input_dir.parent)
        ws.runtime_env = RuntimeProbe.probe(probe_roots, env_map=env_map)
        return ws
