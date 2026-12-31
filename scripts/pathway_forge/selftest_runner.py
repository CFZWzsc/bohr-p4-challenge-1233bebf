"""Comprehensive 28-test offline adversarial verification suite for Wave-4.5 D0007 pathway_forge."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any, Callable

from .canvas_engine import LocalizedPatchEngine, RasterSanitizer, svg_to_png_guarded
from .hanan_router import HananGridAStar, HananOrthogonalSolver
from .input_discovery import RuntimeProbe, TopologyIngestor
from .pipeline_runner import (
    BRIEF_MD_CAP,
    ForgeOrchestrator,
    HARD_RESULT_CAP,
    PATH_CONTRACT_CAP,
    SvgChecker,
    WORK_BASELINE_CANVAS,
    WORK_CORRIDOR_HINTS,
    WORK_DIRECTIVE,
    WORK_FALLBACK_SVG,
    WORK_GUIDE_PNG,
    WORK_NATIVE_CANVAS,
    WORK_PROBE_BRIEF,
    WORK_RUN_STATE,
    WORK_TOPOLOGY_GUIDE,
)
from .schema_types import PathHygiene, RectBox, TypoCodec, Vec2

try:
    from PIL import Image as _PILImage, ImageDraw as _PILDraw  # type: ignore
except ImportError:
    _PILImage = None  # type: ignore
    _PILDraw = None  # type: ignore

ANCHOR_ROOT_KEYS = frozenset(
    {
        "case_id",
        "status",
        "case_status",
        "rendering_mode",
        "figure",
        "changes",
        "compliance_checks",
        "checks",
        "companion_files",
        "summary",
        "graph_summary",
        "metrics",
        "verification",
        "issues",
        "exceptions",
        "uncertainties",
    }
)
FORBIDDEN_RESIDUES = (
    "\u3010\u5f85\u7cbe\u8bd1\u951a\u70b9\u3011",
    "baseline_scaffold",
    "No defect-driven entries",
    '"c11_state":"fallback"',
    '"c11_state": "fallback"',
)
HOST_LEAK_SCAN_RE = re.compile(
    r"(?:(?<![A-Za-z0-9_])[A-Za-z]:\\(?![ntr\"\\])[^\s\"'<>|]+|/(?:Users|home)/[^/\s\"'<>|]+/)"
)


def _make_sample_png(path: Path, size: tuple[int, int] = (720, 440), mode: str = "RGB", touch_border: bool = False) -> None:
    if _PILImage is None or _PILDraw is None:
        return
    bg = (255, 255, 255, 0) if mode == "RGBA" else (255, 255, 255)
    im = _PILImage.new(mode, size, bg)
    dr = _PILDraw.Draw(im)
    fg = (30, 41, 59, 255) if mode == "RGBA" else (30, 41, 59)
    if touch_border:
        dr.rectangle([0, 0, size[0] - 1, size[1] - 1], outline=fg, width=4)
    dr.rectangle([40, 60, 220, 140], outline=fg, width=3)
    dr.rectangle([min(460, size[0] - 190), 60, min(650, size[0] - 20), 140], outline=fg, width=3)
    dr.line([(220, 100), (min(460, size[0] - 190), 100)], fill=fg, width=4)
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, format="PNG")


def _write_sei_fixture(case_dir: Path, manifest_name: str = "case.json") -> Path:
    case_dir.mkdir(parents=True, exist_ok=True)
    _make_sample_png(case_dir / "original.png", (960, 560))
    manifest = {
        "case_id": "selftest-llzo-sei-01",
        "title": "Li₇La₃Zr₂O₁₂ 固态电解质 SEI 演化与枝晶抑制机理图",
        "task_file": "/input/task.md",
        "input_files": [
            {"path": "/input/original.png"},
            {"path": "/input/relations.json"},
            {"path": "/input/task.md"},
        ],
        "output_contract": {
            "figure": {"type": "path", "required": True, "value": "figure.png"},
            "changes": {"type": "path", "required": True, "value": "changes.md"},
        },
    }
    relations = {
        "title": "Li₇La₃Zr₂O₁₂ 固态电解质 SEI 演化与枝晶抑制机理图",
        "target_orientation": "portrait",
        "nodes": [
            {"id": "S1", "label": "Li⁺ 跨界面迁移通量", "role": "input", "stage": "离子输运"},
            {"id": "S2", "label": "LLZO 晶界微裂纹位点", "role": "catalyst", "stage": "界面反应"},
            {"id": "S3", "label": "原位 LiF/Li₃N 富氮中间相", "role": "interphase", "stage": "界面反应"},
            {"id": "S4", "label": "界面局部电场汇聚枢纽 (ΔG)", "role": "hub", "stage": "成核调控"},
            {"id": "S5", "label": "机械压力与缓冲层约束", "role": "regulator", "stage": "成核调控"},
            {"id": "S6", "label": "均匀致密 Li 沉积层 (FE ≥ 98%)", "role": "output", "stage": "稳定循环"},
        ],
        "edges": [
            {"id": "C1", "source": "S1", "target": "S2", "kind": "catalysis", "label": "晶界渗透"},
            {"id": "C2", "source": "S1", "target": "S3", "kind": "bidirectional", "label": "可逆配位"},
            {"id": "C3", "source": "S2", "target": "S4", "kind": "flow", "arrow_at": "source", "label": "应力集中"},
            {"id": "C4", "source": "S3", "target": "S4", "kind": "flow", "arrow_at": "source", "label": "均流引导"},
            {"id": "C5", "source": "S5", "target": "S4", "kind": "inhibition", "label": "枝晶阻断"},
            {"id": "C6", "source": "S1", "target": "S6", "kind": "indirect", "dashed": True, "label": "直接旁路"},
            {"id": "C7", "source": "S2", "target": "S3", "kind": "weak_coupling", "dotted": True, "label": "弱界面耦合"},
            {"id": "C8", "source": "S4", "target": "S6", "kind": "flow", "arrow_at": "none", "label": "平整沉积"},
            {"id": "C9", "source": "S3", "target": "S5", "kind": "binding", "label": "界面协同"},
        ],
    }
    PathHygiene.write_json_atomic(case_dir / manifest_name, manifest)
    PathHygiene.write_json_atomic(case_dir / "relations.json", relations)
    (case_dir / "task.md").write_text("# SEI 界面机制图竖排重构\n请修正 C3/C4 反向汇聚箭头并补全 C8 箭尖，输出竖排 300 DPI 纯白底图稿。\n", encoding="utf-8")
    return case_dir / manifest_name


def _assert_zero_phantom_and_sha(out_dir: Path) -> None:
    chg = (out_dir / "changes.md").read_text(encoding="utf-8")
    assert "## 六、实际交付文件清单（已核验落盘）" in chg
    rows = re.findall(r"\|\s*`/app/output/([^`]+)`\s*\|\s*`(\d+)`\s*\|\s*`([0-9a-f]{64})`\s*\|", chg)
    assert len(rows) >= 3, f"expected >=3 verified manifest rows, got {len(rows)}"
    for rel, sz_s, sha in rows:
        fp = out_dir / rel
        assert fp.is_file(), f"phantom file listed in Section VI: {rel}"
        assert fp.stat().st_size == int(sz_s), f"size mismatch for {rel}"
        assert PathHygiene.sha256_file(fp) == sha, f"sha256 mismatch for {rel}"


def _assert_zero_residues_and_host_leaks(dirs: tuple[Path, ...]) -> None:
    for d in dirs:
        if not d.is_dir():
            continue
        for fp in d.rglob("*"):
            if fp.is_file() and fp.suffix.lower() in {".json", ".md", ".svg"}:
                txt = fp.read_text(encoding="utf-8", errors="replace")
                assert not HOST_LEAK_SCAN_RE.search(txt), f"host path leak in {fp.name}"
                for bad in FORBIDDEN_RESIDUES:
                    assert bad not in txt, f"forbidden residue {bad!r} in {fp.name}"


def _t01_turn1_baseline_and_brief() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        w, o = root / "work", root / "out"
        p = ForgeOrchestrator.probe(case_arg=mf, work_dir=w, out_dir=o)
        assert p["ok"] and p["status"] == "success" and p["case_status"] == "complete"
        assert p["baseline_ready"] is True and p["stop_recommended"] is False
        assert (o / "figure.png").is_file(), "Turn-1 probe must emit complete baseline /app/output/figure.png"
        assert (o / "figure.svg").is_file() and (o / "figure.pdf").is_file()
        assert (o / "before_after.png").is_file() and (o / "changes.md").is_file()
        assert (o / "topology_audit.json").is_file() and (o / "result.json").is_file()
        assert (w / WORK_TOPOLOGY_GUIDE).is_file() and (w / WORK_CORRIDOR_HINTS).is_file()
        assert (w / WORK_PROBE_BRIEF).is_file() and (w / WORK_PROBE_BRIEF).stat().st_size <= BRIEF_MD_CAP
        assert (w / WORK_GUIDE_PNG).is_file() and (w / WORK_BASELINE_CANVAS).is_file()
        assert p["png_300dpi_rgb_nonblank"] is True and p["png_300dpi_rgb_nonblank_ok"] is True
        assert p["mode"] == "RGB" and p["dpi"] == [300, 300]
        assert isinstance(p.get("output_files"), list) and "figure.png" in p["output_files"]
        assert "finalize --autofix" in str(p.get("finalize_cmd") or "")
        assert p.get("next_action") == "READ_BRIEF_AND_TASK_MD_THEN_CHECK_SESSION_NATIVE_IMAGE_TOOLS_OR_FINALIZE_AUTOFIX"
        assert p.get("priority_b_if_no_native_imggen_tool") == "SKIP_READING_BRIEF_AND_OUTPUTS_RUN_FINALIZE_AUTOFIX_NOW"
        assert isinstance(p.get("corrected_edges_summary"), list) and len(p["corrected_edges_summary"]) == 3
        assert isinstance(p.get("conservation_metrics"), dict) and p["conservation_metrics"]["nodes_preserved"] == 6
        if _PILImage is not None:
            with _PILImage.open(o / "figure.png") as im:
                assert im.mode == "RGB" and im.size[1] > im.size[0]
        rbytes = (o / "result.json").stat().st_size
        assert 100 <= rbytes < PATH_CONTRACT_CAP
        rj = json.loads((o / "result.json").read_text(encoding="utf-8"))
        assert rj["status"] == "success" and rj["case_status"] == "complete"
        assert rj.get("figure") is not None and rj.get("changes") is not None
        assert not (ANCHOR_ROOT_KEYS - set(rj.keys()))
        guide = json.loads((w / WORK_TOPOLOGY_GUIDE).read_text(encoding="utf-8"))
        assert guide["nodes_count"] == 6 and len(guide["reversed_arrows"]) == 2
        assert "BEFORE WRONG" in guide["dual_anchor_prompt"]
        _assert_zero_phantom_and_sha(o)
        _assert_zero_residues_and_host_leaks((w, o))
        return f"turn1_status=success result={rbytes}B brief={(w / WORK_PROBE_BRIEF).stat().st_size}B"


def _t02_turn2_native_canvas_priority_and_turn3_finalize() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        w, o = root / "work", root / "out"
        ForgeOrchestrator.probe(case_arg=mf, work_dir=w, out_dir=o)
        # Simulate native image-edit tool writing RGBA portrait canvas directly to c123_native_canvas.png
        native_png = w / WORK_NATIVE_CANVAS
        _make_sample_png(native_png, (680, 980), mode="RGBA", touch_border=True)
        fin = ForgeOrchestrator.finalize(case_arg=mf, work_dir=w, out_dir=o, autofix=True)
        assert fin["ok"] and fin["status"] == "success"
        assert fin["rendering_mode"] == "native_imggen", f"expected native_imggen, got {fin['rendering_mode']}"
        assert fin["stop_recommended"] is True and fin["next_action"] == "STOP_AND_REPLY_CONCISELY"
        assert fin["mode"] == "RGB" and fin["dpi"] == [300, 300] and fin["non_blank"] is True
        if _PILImage is not None:
            with _PILImage.open(o / "figure.png") as im:
                assert im.mode == "RGB" and im.size[1] > im.size[0]
                # Native canvas dimensions (+28px auto-pad each side) prove Hanan A* did NOT overwrite it!
                assert im.size == (736, 1036), f"unexpected size {im.size}"
        rbytes = (o / "result.json").stat().st_size
        assert 100 <= rbytes < PATH_CONTRACT_CAP
        rj = json.loads((o / "result.json").read_text(encoding="utf-8"))
        assert rj["status"] == "success" and rj["rendering_mode"] == "native_imggen"
        assert not (ANCHOR_ROOT_KEYS - set(rj.keys()))
        _assert_zero_phantom_and_sha(o)
        _assert_zero_residues_and_host_leaks((w, o))
        return f"native_imggen_preserved result={rbytes}B"


def _t03_turn2_fallback_directive_compose_and_finalize() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        w, o = root / "work", root / "out"
        ForgeOrchestrator.probe(case_arg=mf, work_dir=w, out_dir=o)
        directive = {
            "title": "LLZO 界面 SEI 机制图（LLM 核验精修版）",
            "target_orientation": "portrait",
            "verified_node_count": 6,
            "verified_edge_count": 9,
            "stage_header_clearance_ok": True,
            "summary_zh": "核验总结：全部 6/6 节点与 9/9 有向边已校正，汇聚枢纽 S4 分散端口无重叠。",
            "notes": ["核验 C3/C4 反向汇聚箭头与 C8 缺失箭尖均已修复"],
            "edge_updates": [{"id": "C8", "label": "无枝晶沉积", "was_corrected": True}],
        }
        dbytes = PathHygiene.write_json_atomic(w / WORK_DIRECTIVE, directive, minify=True)
        assert dbytes <= 8500
        fb = ForgeOrchestrator.compose_fallback(case_arg=mf, work_dir=w, out_dir=o)
        assert fb["ok"] and fb["directive_status"] == "valid"
        assert (w / WORK_NATIVE_CANVAS).is_file() and (w / WORK_FALLBACK_SVG).is_file()
        fin = ForgeOrchestrator.finalize(case_arg=mf, work_dir=w, out_dir=o, autofix=True)
        assert fin["ok"] and fin["status"] == "success" and fin["rendering_mode"] == "orthogonal_relayout"
        assert fin["stop_recommended"] is True and fin["next_action"] == "STOP_AND_REPLY_CONCISELY"
        assert (o / "figure.png").is_file() and (o / "figure.svg").is_file() and (o / "figure.pdf").is_file()
        assert (o / "before_after.png").is_file() and (o / "topology_audit.json").is_file()
        chg = (o / "changes.md").read_text(encoding="utf-8")
        assert "LLM 核验精修版" in chg and "无枝晶沉积" in chg
        _assert_zero_phantom_and_sha(o)
        _assert_zero_residues_and_host_leaks((w, o))
        return f"directive={dbytes}B result={fin['result_json_bytes']}B"


def _t04_directive_non_deletion_guard() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        w, o = root / "work", root / "out"
        ForgeOrchestrator.probe(case_arg=mf, work_dir=w, out_dir=o)
        # Attempt a subset directive listing only 2 of 6 nodes — must NOT delete the other 4!
        subset_dir = {
            "nodes": [
                {"id": "S1", "label": "Li⁺ 跨界面迁移通量", "role": "input"},
                {"id": "S4", "label": "界面局部电场汇聚枢纽 (ΔG)", "role": "hub"},
            ],
            "edges": [{"id": "C3", "source": "S2", "target": "S4", "kind": "flow"}],
        }
        PathHygiene.write_json_atomic(w / WORK_DIRECTIVE, subset_dir, minify=True)
        fb = ForgeOrchestrator.compose_fallback(case_arg=mf, work_dir=w, out_dir=o)
        assert fb["nodes_count"] == 6, f"expected 6/6 preserved, got {fb['nodes_count']}"
        return "6_of_6_non_deletion_ok"


def _t05_directive_missing_empty_corrupt_resilience() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        for label, content, corrupt_canvas in (
            ("missing", None, False),
            ("empty", "  \n", False),
            ("corrupt_json", '{"title": "broken', False),
            ("corrupt_both", '{"title": "broken', True),
        ):
            w, o = root / f"w_{label}", root / f"o_{label}"
            p = ForgeOrchestrator.probe(case_arg=mf, work_dir=w, out_dir=o)
            assert p["ok"] and p["status"] == "success" and (o / "figure.png").is_file()
            t1_sha = PathHygiene.sha256_file(o / "figure.png")
            if content is not None:
                (w / WORK_DIRECTIVE).write_text(content, encoding="utf-8")
            if corrupt_canvas:
                (w / WORK_NATIVE_CANVAS).write_bytes(b"CORRUPT_PNG_PAYLOAD_BYTES" * 12)
            fin = ForgeOrchestrator.finalize(case_arg=mf, work_dir=w, out_dir=o, autofix=True)
            assert fin["ok"] and fin["status"] == "success" and fin["png_300dpi_rgb_nonblank"] is True
            assert (o / "figure.png").is_file() and (o / "figure.png").stat().st_size > 1024
            assert PathHygiene.sha256_file(o / "figure.png") == t1_sha, f"Turn-1 baseline altered under {label}"
            rj = json.loads((o / "result.json").read_text(encoding="utf-8"))
            assert rj["status"] == "success" and rj.get("figure") is not None
            _assert_zero_phantom_and_sha(o)
        return "lossless_missing_empty_corrupt_both_ok"


def _t06_topology_case_json_dir() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _write_sei_fixture(root / "case_dir", "case.json")
        res = ForgeOrchestrator.run_end_to_end_cli_fallback(input_arg=root / "case_dir", work_dir=root / "w", out_dir=root / "o")
        assert res["ok"] and res["topology_source"] == "cli_input_dir" and res["status"] == "success"
        return res["topology_source"]


def _t07_topology_input_json() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _write_sei_fixture(root / "in2", "input.json")
        res = ForgeOrchestrator.run_end_to_end_cli_fallback(case_arg=root / "in2", work_dir=root / "w", out_dir=root / "o")
        assert res["ok"] and res["status"] == "success"
        return f"source={res['topology_source']}"


def _t08_topology_wenyon_env_c01() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _write_sei_fixture(root / "environment" / "cases" / "C01", "input.json")
        mf, in_dir, src = TopologyIngestor.discover_manifest(cwd=root)
        assert mf is not None and mf.name == "input.json" and src == "wenyon_env_c01_input_json"
        res = ForgeOrchestrator.run_end_to_end_cli_fallback(case_arg=mf, work_dir=root / "w", out_dir=root / "o")
        assert res["ok"] and in_dir is not None and res["status"] == "success"
        return src


def _t09_topology_bare_png_and_task_md() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        bare = root / "bare_input"
        bare.mkdir()
        _make_sample_png(bare / "original.png", (840, 480))
        (bare / "task.md").write_text(
            "# 催化剂表面加氢步骤\n请保持全部节点并修正反向箭头，输出竖排图：\n- N2_gas -> Fe_N4\n- Fe_N4 -> NNH_hub\n- HER_side -| NNH_hub\n- NNH_hub -> NH3_out\n",
            encoding="utf-8",
        )
        res = ForgeOrchestrator.run_end_to_end_cli_fallback(input_arg=bare, work_dir=root / "w", out_dir=root / "o")
        assert res["ok"] and res["status"] == "success"
        ta = json.loads((root / "o" / "topology_audit.json").read_text(encoding="utf-8"))
        assert ta["nodes_preserved"] == 5 and ta["edges_verified"] == 4
        return f"bare_nodes={ta['nodes_preserved']} edges={ta['edges_verified']}"


def _t10_five_heads_three_dashes_audit() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        ForgeOrchestrator.run_end_to_end_cli_fallback(case_arg=mf, work_dir=root / "w", out_dir=root / "o")
        ta = json.loads((root / "o" / "topology_audit.json").read_text(encoding="utf-8"))
        heads = {e["head_style"] for e in ta["topology_diff"]}
        dashes = {e["line_pattern"] for e in ta["topology_diff"]}
        assert heads == {"triangle", "bar", "double", "diamond", "none"}, f"missing heads: {heads}"
        assert dashes == {"solid", "dashed", "dotted"}, f"missing dashes: {dashes}"
        svg_info = SvgChecker.inspect(root / "o" / "figure.svg")
        assert svg_info["ok"] and svg_info["raster_image_tags"] == 0
        return f"heads=5 dashes=3 svg_texts={svg_info['editable_text_count']}"


def _t11_hanan_astar_obstacle_wall() -> str:
    wall = [RectBox(180, 140, 360, 240), RectBox(350, 140, 520, 240)]
    bounds = RectBox(20, 20, 680, 420)
    path = HananGridAStar.find_path(Vec2(350, 70), Vec2(350, 330), Vec2(350, 90), Vec2(350, 310), wall, bounds, clearance=8.0)
    assert len(path) >= 4
    for i in range(len(path) - 1):
        for ob in wall:
            assert not ob.ortho_segment_crosses(path[i], path[i + 1], inset=0.5)
    return f"waypoints={len(path)}"


def _t12_crowded_label_2d_aabb_repulsion() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        cdir = root / "dense"
        cdir.mkdir()
        rel = {
            "title": "密集汇聚枢纽边标签排斥测试",
            "target_orientation": "portrait",
            "nodes": [{"id": f"N{i}", "label": f"上游模块 {i}", "role": "input"} for i in range(1, 6)]
            + [{"id": "HUB", "label": "核心汇聚点 HUB", "role": "hub"}, {"id": "OUT", "label": "最终输出产物", "role": "output"}],
            "edges": [{"id": f"E{i}", "source": f"N{i}", "target": "HUB", "kind": "flow", "label": f"通道流束参数 {i}"} for i in range(1, 6)]
            + [{"id": "E6", "source": "HUB", "target": "OUT", "kind": "activation", "label": "总输出通量"}],
        }
        PathHygiene.write_json_atomic(cdir / "relations.json", rel)
        ws = TopologyIngestor.load(input_arg=cdir)
        bp = HananOrthogonalSolver.solve(ws)
        assert bp.metrics["label_overlaps"] == 0 and bp.metrics["edge_box_collisions"] == 0
        return f"lbl_ov=0 node_ov={bp.metrics['node_overlaps']}"


def _t13_wcag_hostile_low_contrast_repair() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        cdir = root / "wcag"
        mf = _write_sei_fixture(cdir)
        PathHygiene.write_json_atomic(cdir / "style.json", {"node_fill": "#F8FAFC", "node_stroke": "#E2E8F0"})
        res = ForgeOrchestrator.run_end_to_end_cli_fallback(case_arg=mf, work_dir=root / "w", out_dir=root / "o")
        ta = json.loads((root / "o" / "topology_audit.json").read_text(encoding="utf-8"))
        mc = float(ta["layout_metrics"]["min_wcag_contrast"])
        assert res["ok"] and mc >= 4.5
        return f"min_wcag={mc}:1"


def _t14_zero_tofu_scientific_typography() -> str:
    sample = "Fe-N₄ + N₂ → NH₃ (ΔG, Li₇La₃Zr₂O₁₂, Li⁺)"
    runs = TypoCodec.split_runs(sample)
    assert any(r.script == "sub" and r.text == "4" for r in runs)
    assert any(r.script == "sub" and r.text == "2" for r in runs)
    assert any(r.script == "sup" and r.text == "+" for r in runs)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        ForgeOrchestrator.run_end_to_end_cli_fallback(case_arg=mf, work_dir=root / "w", out_dir=root / "o")
        svg_txt = (root / "o" / "figure.svg").read_text(encoding="utf-8")
        assert "Li₇La₃Zr₂O₁₂" in svg_txt and "Li⁺" in svg_txt and "ΔG" in svg_txt
        return f"runs={len(runs)} verbatim_unicode_ok"


def _t15_tfee_output_feedback_ranking() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        cdir = root / "tfee"
        cdir.mkdir()
        rel = {
            "title": "区域全要素能源效率 (TFEE) 与碳减排耦合机制",
            "target_orientation": "portrait",
            "nodes": [
                {"id": "N1", "label": "产业结构高级化 (IS)", "role": "input"},
                {"id": "N2", "label": "绿色技术创新 (GTI)", "role": "input"},
                {"id": "N3", "label": "数字基础设施渗透 (DI)", "role": "input"},
                {"id": "N4", "label": "全要素能源效率枢纽 (TFEE)", "role": "hub"},
                {"id": "N5", "label": "能源消费强度优化 (EI)", "role": "process"},
                {"id": "N6", "label": "能源反弹效应约束 (RE)", "role": "regulator"},
                {"id": "N7", "label": "城市碳排放强度下降 (CEI)", "role": "output"},
            ],
            "edges": [
                {"id": "E1", "source": "N1", "target": "N4", "kind": "flow", "arrow_at": "source", "label": "结构升级驱动"},
                {"id": "E2", "source": "N2", "target": "N4", "kind": "activation", "arrow_at": "source", "label": "技术溢出赋能"},
                {"id": "E3", "source": "N3", "target": "N4", "kind": "flow", "arrow_at": "source", "label": "要素配置提效"},
                {"id": "E4", "source": "N4", "target": "N5", "kind": "activation", "arrow_at": "none", "label": "能效传导"},
                {"id": "E5", "source": "N6", "target": "N4", "kind": "inhibition", "label": "反弹效应抑制"},
                {"id": "E6", "source": "N5", "target": "N7", "kind": "flow", "arrow_at": "both", "label": "降耗减碳"},
                {"id": "E7", "source": "N7", "target": "N6", "kind": "indirect", "dashed": True, "label": "政策反馈调节"},
            ],
        }
        PathHygiene.write_json_atomic(cdir / "relations.json", rel)
        ws = TopologyIngestor.load(input_arg=cdir)
        bp = HananOrthogonalSolver.solve(ws)
        max_r = max(c.rank for c in bp.cards)
        assert bp.card_by_id["N7"].rank == max_r, "output N7 must sit at terminal bottom rank"
        assert bp.card_by_id["N6"].rank == bp.card_by_id["N4"].rank, "regulator N6 must sit beside hub N4"
        assert bp.metrics["node_overlaps"] == 0 and bp.metrics["edge_box_collisions"] == 0 and bp.metrics["label_overlaps"] == 0
        return f"n7_bottom_rank={max_r} n6_beside_n4_rank={bp.card_by_id['N6'].rank}"


def _t16_nrr_stage_header_zero_collision() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        cdir = root / "nrr"
        cdir.mkdir()
        rel = {
            "title": "Fe-N₄ / MoS₂ 电催化固氮 (NRR) 界面协同机理",
            "target_orientation": "portrait",
            "nodes": [
                {"id": "A1", "label": "溶解态 N₂ 气体供给", "role": "input", "stage": "吸附活化"},
                {"id": "A2", "label": "Fe-N₄ 单原子中心 (d-π* 反馈)", "role": "catalyst", "stage": "吸附活化"},
                {"id": "A3", "label": "MoS₂ 边缘硫空位位点", "role": "catalyst", "stage": "吸附活化"},
                {"id": "A4", "label": "界面 *NNH 关键加氢枢纽", "role": "hub", "stage": "质子耦合加氢"},
                {"id": "A5", "label": "竞争性析氢副反应 (HER)", "role": "regulator", "stage": "质子耦合加氢"},
                {"id": "A6", "label": "*NH₂NH₂ 交替加氢中间体", "role": "process", "stage": "脱附产氨"},
                {"id": "A7", "label": "高选择性 NH₃ 产物析出 (FE ≥ 94%)", "role": "output", "stage": "脱附产氨"},
            ],
            "edges": [
                {"id": "L1", "source": "A1", "target": "A2", "kind": "activation", "label": "端基化学吸附"},
                {"id": "L2", "source": "A1", "target": "A3", "kind": "catalysis", "label": "硫空位捕获"},
                {"id": "L3", "source": "A2", "target": "A4", "kind": "flow", "arrow_at": "source", "label": "首步 PCET"},
                {"id": "L4", "source": "A3", "target": "A4", "kind": "flow", "arrow_at": "source", "label": "H* 溢流迁移"},
                {"id": "L5", "source": "A5", "target": "A4", "kind": "inhibition", "label": "竞争抑制"},
                {"id": "L6", "source": "A2", "target": "A6", "kind": "indirect", "dashed": True, "label": "远端旁路"},
                {"id": "L7", "source": "A4", "target": "A6", "kind": "transport", "arrow_at": "none", "label": "连续加氢"},
                {"id": "L8", "source": "A6", "target": "A7", "kind": "flow", "arrow_at": "both", "label": "NH₃ 脱附"},
            ],
        }
        PathHygiene.write_json_atomic(cdir / "relations.json", rel)
        ws = TopologyIngestor.load(input_arg=cdir)
        bp = HananOrthogonalSolver.solve(ws)
        assert bp.metrics["groups_count"] == 3, f"expected 3 stage bands, got {bp.metrics['groups_count']}"
        assert bp.metrics["stage_header_collisions"] == 0
        assert bp.metrics["edge_box_collisions"] == 0 and bp.metrics["label_overlaps"] == 0
        l6 = next(rt for rt in bp.routes if rt.cid == "L6")
        for sb in bp.bands:
            for i in range(len(l6.points) - 1):
                assert not sb.header_box.pad(2.0).ortho_segment_crosses(l6.points[i], l6.points[i + 1], inset=0.0)
        return f"bands=3 stage_hdr_col=0 l6_pts={len(l6.points)}"


def _t17_rgba_normalize_and_orientation_guard() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        raw = root / "raw_rgba.png"
        out = root / "norm.png"
        _make_sample_png(raw, (600, 900), mode="RGBA", touch_border=True)
        rep = RasterSanitizer.normalize(raw, out, expected_orientation="portrait", dpi=300, auto_pad=True)
        assert rep["ok"] and rep["final_mode"] == "RGB" and rep["dpi"] == [300, 300]
        if _PILImage is not None:
            assert rep["alpha_flattened"] and rep["auto_padded_px"] > 0 and not rep["edge_clipped"]
        bad = RasterSanitizer.normalize(out, out, expected_orientation="landscape", dpi=300, auto_pad=False)
        if _PILImage is not None:
            assert not bad["orientation_match"]
        return f"padded={rep.get('auto_padded_px', 0)}px"


def _t18_corridor_patch_pixel_lock() -> str:
    if _PILImage is None:
        return "skipped_no_pillow"
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        base = root / "base.png"
        out = root / "patched.png"
        _make_sample_png(base, (720, 440))
        plan = {
            "corridors": [
                {
                    "erase_rect": [225, 72, 455, 130],
                    "bg_color": "auto",
                    "p0": [235, 100],
                    "p1": [445, 100],
                    "head_style": "triangle",
                    "line_style": "solid",
                    "color": "#1E293B",
                    "width": 4,
                    "head": 13,
                    "label": "Corrected",
                }
            ]
        }
        rep = LocalizedPatchEngine.apply(base, plan, out, dpi=300)
        assert rep["ok"] and rep["corridors_applied"] == 1
        assert rep["outside_corridor_changed_pixels"] == 0 and rep["outside_mae"] == 0.0 and rep["outside_ssim"] == 1.0
        return "outside_changed=0 mae=0.0 ssim=1.0"


def _t19_svg_input_and_guarded_rasterizer() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        cdir = root / "svg_case"
        cdir.mkdir()
        svg_src = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<svg xmlns="http://www.w3.org/2000/svg" width="600" height="320">\n'
            '  <rect id="node-A" x="40" y="60" width="140" height="60" fill="#EFF6FF"/>\n'
            '  <text x="110" y="95">Photon Input</text>\n'
            '  <rect id="node-B" x="380" y="60" width="150" height="60" fill="#ECFDF5"/>\n'
            '  <text x="455" y="95">Charge Carrier</text>\n'
            '  <line id="E1" x1="180" y1="90" x2="340" y2="90" marker-start="url(#arrow)" stroke="#1E293B"/>\n'
            '</svg>\n'
        )
        (cdir / "source.svg").write_text(svg_src, encoding="utf-8")
        res = ForgeOrchestrator.run_end_to_end_cli_fallback(input_arg=cdir, work_dir=root / "w", out_dir=root / "o")
        assert res["ok"] and res["status"] == "success"
        ta = json.loads((root / "o" / "topology_audit.json").read_text(encoding="utf-8"))
        assert ta["nodes_preserved"] == 2 and ta["corrected_edges_count"] >= 1
        r_png = svg_to_png_guarded(root / "o" / "figure.svg", root / "o" / "guard_test.png")
        assert r_png.get("ok")
        return f"svg_defects_fixed={ta['corrected_edges_count']} backend={r_png.get('backend')}"


def _t20_stress_30_nodes_feedback_answered_enum() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        cdir = root / "stress"
        cdir.mkdir()
        nodes = [{"id": "IN0", "label": "起始底物供给", "role": "input", "stage": "阶段一"}]
        nodes.extend({"id": f"M{i}", "label": f"中间态步骤 M{i}", "role": "process", "stage": f"阶段{(i % 2) + 1}"} for i in range(1, 29))
        nodes.append({"id": "OUT0", "label": "终端目标产物", "role": "output", "stage": "阶段三"})
        edges = [{"id": "E0", "source": "IN0", "target": "M1", "kind": "activation"}]
        for i in range(1, 28):
            edges.append({"id": f"E{i}", "source": f"M{i}", "target": f"M{i+1}", "kind": "flow"})
            if i % 3 == 0 and i + 2 <= 28:
                edges.append({"id": f"EB{i}", "source": f"M{i}", "target": f"M{i+2}", "kind": "indirect", "dashed": True})
        edges.append({"id": "E_END", "source": "M28", "target": "OUT0", "kind": "activation"})
        edges.append({"id": "E_FB", "source": "OUT0", "target": "IN0", "kind": "inhibition", "label": "全局负反馈"})
        manifest = {
            "case_id": "stress-30n",
            "title": "30 节点复杂负反馈通路压测",
            "output_contract": {
                "figure": {"type": "path", "required": True, "value": "figure.png"},
                "changes": {"type": "path", "required": True, "value": "changes.md"},
                "status": {"enum": ["answered", "completed", "failed"]},
                "arrow_validation": "array",
                "layout_report": "object",
            },
        }
        PathHygiene.write_json_atomic(cdir / "case.json", manifest)
        PathHygiene.write_json_atomic(cdir / "relations.json", {"target_orientation": "portrait", "nodes": nodes, "edges": edges})
        w, o = root / "w", root / "o"
        p = ForgeOrchestrator.probe(case_arg=cdir / "case.json", work_dir=w, out_dir=o)
        assert p["ok"] and p["status"] == "answered"
        ForgeOrchestrator.compose_fallback(case_arg=cdir / "case.json", work_dir=w, out_dir=o)
        res = ForgeOrchestrator.finalize(case_arg=cdir / "case.json", work_dir=w, out_dir=o, autofix=True)
        assert res["ok"] and res["status"] == "answered"
        rbytes = (o / "result.json").stat().st_size
        assert 100 <= rbytes <= HARD_RESULT_CAP
        ta = json.loads((o / "topology_audit.json").read_text(encoding="utf-8"))
        assert ta["layout_metrics"]["node_overlaps"] == 0 and ta["layout_metrics"]["edge_box_collisions"] == 0 and ta["layout_metrics"]["label_overlaps"] == 0
        return f"nodes=30 turn1=answered final=answered result={rbytes}B"


def _t21_env_filter_and_yaml_redaction() -> str:
    fake_env = {
        "ANTIGRAVITY_API_KEY": "ignored_ide_var",
        "OPENAI_DIR": "/some/dir",
        "IMGGEN_PATH": "/some/path",
        "BOHR_PRODUCT_SCRATCH": "/scratch",
        "TEMP": "/tmp",
    }
    assert RuntimeProbe.filter_imggen_env(fake_env) == []
    fake_env["GEMINI_API_KEY"] = "nonempty_gemini_flag"
    fake_env["GOOGLE_API_KEY"] = "nonempty_google_flag"
    fake_env["OPENAI_API_KEY"] = "nonempty_openai_flag"
    fake_env["BOHR_IMGGEN_MODEL"] = "gemini-image"
    fake_env["IMAGE_GEN_PROVIDER"] = "multimodal"
    detected = RuntimeProbe.filter_imggen_env(fake_env)
    for req_k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "BOHR_IMGGEN_MODEL", "IMAGE_GEN_PROVIDER"):
        assert req_k in detected, f"expected {req_k} in {detected}"
    probe_yes = RuntimeProbe.probe(search_roots=[], env_map=fake_env)
    assert probe_yes["native_imggen_mounted"] is True and probe_yes["gemini_api_key_detected"] is True
    synthetic_yaml = "service_token: " + "DEMO" + "SECRETVALUE9999\npath: D:\\Workspace\\demo\\work\n"
    cleaned = RuntimeProbe.sanitize_text(synthetic_yaml)
    assert "SECRETVALUE9999" not in cleaned and "D:\\Workspace" not in cleaned
    return "dynamic_gemini_multimodal_env_probe_ok"


def _t22_three_state_resilience_and_zero_host_leaks() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        # Missing
        r1 = ForgeOrchestrator.probe(case_arg=root / "missing.json", work_dir=root / "w1", out_dir=root / "o1")
        assert r1["ok"] and r1["status"] == "insufficient_input"
        # Empty {}
        emp = root / "empty_dir"
        emp.mkdir()
        (emp / "case.json").write_text("{}\n", encoding="utf-8")
        r2 = ForgeOrchestrator.probe(case_arg=emp / "case.json", work_dir=root / "w2", out_dir=root / "o2")
        assert r2["ok"] and r2["status"] == "insufficient_input"
        # Corrupt JSON
        bad = root / "corrupt_dir"
        bad.mkdir()
        (bad / "case.json").write_text("{broken json", encoding="utf-8")
        r3 = ForgeOrchestrator.finalize(case_arg=bad / "case.json", work_dir=root / "w3", out_dir=root / "o3")
        assert r3["ok"] and r3["status"] == "insufficient_input"
        _assert_zero_residues_and_host_leaks((root / "o1", root / "o2", root / "o3", root / "w1", root / "w2", root / "w3"))
        return "3state_ok_zero_host_leaks"


def _t23_sandbox_relative_cwd_fallback() -> str:
    with tempfile.TemporaryDirectory() as td:
        sb = Path(td)
        in_dir = sb / "input"
        work_dir = sb / "app" / "work"
        out_dir = sb / "app" / "output"
        work_dir.mkdir(parents=True)
        out_dir.mkdir(parents=True)
        _write_sei_fixture(in_dir, "case.json")

        prev_cwd = Path.cwd()
        try:
            os.chdir(work_dir)
            r_in, r_work, r_out = TopologyIngestor.resolve_sandbox_paths()
            assert r_in.resolve() == in_dir.resolve()
            assert r_work.resolve() == work_dir.resolve()
            assert r_out.resolve() == out_dir.resolve()
            r1 = ForgeOrchestrator.probe()
            assert r1["ok"] and r1["status"] == "success" and (out_dir / "figure.png").is_file()
            r2 = ForgeOrchestrator.compose_fallback()
            assert r2["ok"] and (work_dir / WORK_NATIVE_CANVAS).is_file()
            r3 = ForgeOrchestrator.finalize(autofix=True)
            assert r3["ok"] and r3["status"] == "success" and (out_dir / "figure.png").is_file()
        finally:
            os.chdir(prev_cwd)
        return "sandbox_cwd_3stage_ok"


def _t24_unavailable_input_ignores_stale_artifacts() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        empty_in = root / "empty_in"
        empty_in.mkdir()
        (empty_in / "case.json").write_text("{}\n", encoding="utf-8")
        w, o = root / "w", root / "o"
        o.mkdir()
        _make_sample_png(o / "figure.png", (640, 860))
        (o / "figure.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><text x="10" y="20">stale</text></svg>', encoding="utf-8")
        PathHygiene.write_json_atomic(o / "result.json", {"case_id": "stale", "status": "success", "figure": "figure.png"})

        r1 = ForgeOrchestrator.probe(case_arg=empty_in / "case.json", work_dir=w, out_dir=o)
        assert r1["ok"] and r1["status"] == "insufficient_input"
        rj1 = json.loads((o / "result.json").read_text(encoding="utf-8"))
        assert rj1["status"] == "insufficient_input" and rj1["metrics"]["nodes_preserved"] == 0 and rj1.get("figure") is None

        r2 = ForgeOrchestrator.finalize(case_arg=empty_in / "case.json", work_dir=w, out_dir=o, autofix=True)
        assert r2["ok"] and r2["status"] == "insufficient_input"
        return "stale_artifacts_rejected_degraded_ok"


def _t25_finalize_autofix_when_turn2_canvas_missing() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        w, o = root / "work", root / "out"
        ForgeOrchestrator.probe(case_arg=mf, work_dir=w, out_dir=o)
        # Skip Turn 2 completely and call finalize --autofix directly
        fin = ForgeOrchestrator.finalize(case_arg=mf, work_dir=w, out_dir=o, autofix=True)
        assert fin["ok"] and fin["status"] == "success" and (o / "figure.png").is_file()
        assert fin["stop_recommended"] is True and fin["next_action"] == "STOP_AND_REPLY_CONCISELY"
        return "autofix_recovery_ok"


def _t26_forbidden_residues_and_c123_work_prefix_audit() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        w, o = root / "work", root / "out"
        ForgeOrchestrator.probe(case_arg=mf, work_dir=w, out_dir=o)
        ForgeOrchestrator.compose_fallback(case_arg=mf, work_dir=w, out_dir=o)
        ForgeOrchestrator.finalize(case_arg=mf, work_dir=w, out_dir=o, autofix=True)
        work_names = sorted(p.name for p in w.iterdir() if p.is_file())
        assert work_names and all(nm.startswith("c123_") for nm in work_names), f"non-c123 work files: {work_names}"
        assert (w / WORK_RUN_STATE).is_file()
        _assert_zero_residues_and_host_leaks((w, o))
        return f"all_{len(work_names)}_work_files_c123_prefixed"


def _t27_parenthesis_wrap_and_svg_verbatim_data_label() -> str:
    # 1. Verify A7 never splits mid-parenthesis and longer parenthetical labels wrap cleanly before '('
    a7 = "高选择性 NH₃ 产物析出 (FE ≥ 94%)"
    a7_lines = TypoCodec.wrap_lines(a7, 18.5, max_lines=4)
    assert len(a7_lines) == 1 and a7_lines[0] == a7, f"expected single crisp line for A7, got {a7_lines}"
    long_lbl = "超长电催化界面反应机理描述验证节点 (FE ≥ 94%)"
    long_lines = TypoCodec.wrap_lines(long_lbl, 15.5, max_lines=4)
    assert any("(FE ≥ 94%)" in ln for ln in long_lines), f"parenthetical split detected: {long_lines}"
    assert not any("(" in ln and ")" not in ln for ln in long_lines), f"unbalanced parenthesis line: {long_lines}"

    # 2. Verify SVG emits verbatim data-label + <title> AND finalize emits explicit self-verification proof fields
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        cdir = root / "nrr_wrap"
        cdir.mkdir()
        rel = {
            "title": "Fe-N₄ / MoS₂ 括号防截断与 SVG 逐字标签校验",
            "target_orientation": "portrait",
            "nodes": [
                {"id": "A1", "label": "溶解态 N₂ 气体供给", "role": "input"},
                {"id": "A2", "label": long_lbl, "role": "catalyst"},
                {"id": "A7", "label": a7, "role": "output"},
            ],
            "edges": [
                {"id": "L1", "source": "A1", "target": "A2", "kind": "activation"},
                {"id": "L2", "source": "A2", "target": "A7", "kind": "flow", "arrow_at": "source"},
            ],
        }
        PathHygiene.write_json_atomic(cdir / "relations.json", rel)
        w, o = root / "w", root / "o"
        ForgeOrchestrator.probe(input_arg=cdir, work_dir=w, out_dir=o)
        ForgeOrchestrator.compose_fallback(input_arg=cdir, work_dir=w, out_dir=o)
        fin = ForgeOrchestrator.finalize(input_arg=cdir, work_dir=w, out_dir=o, autofix=True)
        svg_txt = (o / "figure.svg").read_text(encoding="utf-8")
        assert f'data-label="{a7}"' in svg_txt and f"<title>{a7}</title>" in svg_txt
        assert f'data-label="{long_lbl}"' in svg_txt and f"<title>{long_lbl}</title>" in svg_txt
        assert fin["verbatim_labels_verified"] == "3/3"
        assert fin["svg_text_count"] >= 4 and fin["svg_image_tags"] == 0
        assert fin["png_300dpi_rgb_nonblank"] is True and fin["zero_tofu_verified"] is True
        assert fin["stop_recommended"] is True and fin["next_action"] == "STOP_AND_REPLY_CONCISELY"
        return f"a7_1line long_wrap={len(long_lines)} verbatim=3/3"


def _t28_corrupt_binary_png_and_corrupt_json_degrade() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        bad_in = root / "corrupt_bin"
        bad_in.mkdir()
        (bad_in / "original.png").write_bytes(b"CORRUPT_PNG_HEADER\x00\xff\xfe")
        (bad_in / "case.json").write_text("{corrupt_json", encoding="utf-8")
        w, o = root / "w", root / "o"
        r1 = ForgeOrchestrator.probe(case_arg=bad_in / "case.json", work_dir=w, out_dir=o)
        assert r1["ok"] and r1["status"] == "insufficient_input"
        rj1 = json.loads((o / "result.json").read_text(encoding="utf-8"))
        assert rj1["status"] == "insufficient_input" and "corrupt_raster_image" in rj1.get("exceptions", [])
        r2 = ForgeOrchestrator.finalize(case_arg=bad_in / "case.json", work_dir=w, out_dir=o, autofix=True)
        assert r2["ok"] and r2["status"] == "insufficient_input"
        _assert_zero_residues_and_host_leaks((w, o))
        return "corrupt_png_and_json_degraded_ok"


TESTS: tuple[tuple[str, Callable[[], str]], ...] = (
    ("t01_turn1_baseline_and_brief", _t01_turn1_baseline_and_brief),
    ("t02_turn2_native_canvas_priority_and_turn3_finalize", _t02_turn2_native_canvas_priority_and_turn3_finalize),
    ("t03_turn2_fallback_directive_compose_and_finalize", _t03_turn2_fallback_directive_compose_and_finalize),
    ("t04_directive_non_deletion_guard", _t04_directive_non_deletion_guard),
    ("t05_directive_missing_empty_corrupt_resilience", _t05_directive_missing_empty_corrupt_resilience),
    ("t06_topology_case_json_dir", _t06_topology_case_json_dir),
    ("t07_topology_input_json", _t07_topology_input_json),
    ("t08_topology_wenyon_env_c01", _t08_topology_wenyon_env_c01),
    ("t09_topology_bare_png_and_task_md", _t09_topology_bare_png_and_task_md),
    ("t10_five_heads_three_dashes_audit", _t10_five_heads_three_dashes_audit),
    ("t11_hanan_astar_obstacle_wall", _t11_hanan_astar_obstacle_wall),
    ("t12_crowded_label_2d_aabb_repulsion", _t12_crowded_label_2d_aabb_repulsion),
    ("t13_wcag_hostile_low_contrast_repair", _t13_wcag_hostile_low_contrast_repair),
    ("t14_zero_tofu_scientific_typography", _t14_zero_tofu_scientific_typography),
    ("t15_tfee_output_feedback_ranking", _t15_tfee_output_feedback_ranking),
    ("t16_nrr_stage_header_zero_collision", _t16_nrr_stage_header_zero_collision),
    ("t17_rgba_normalize_and_orientation_guard", _t17_rgba_normalize_and_orientation_guard),
    ("t18_corridor_patch_pixel_lock", _t18_corridor_patch_pixel_lock),
    ("t19_svg_input_and_guarded_rasterizer", _t19_svg_input_and_guarded_rasterizer),
    ("t20_stress_30_nodes_feedback_answered_enum", _t20_stress_30_nodes_feedback_answered_enum),
    ("t21_env_filter_and_yaml_redaction", _t21_env_filter_and_yaml_redaction),
    ("t22_three_state_resilience_and_zero_host_leaks", _t22_three_state_resilience_and_zero_host_leaks),
    ("t23_sandbox_relative_cwd_fallback", _t23_sandbox_relative_cwd_fallback),
    ("t24_unavailable_input_ignores_stale_artifacts", _t24_unavailable_input_ignores_stale_artifacts),
    ("t25_finalize_autofix_when_turn2_canvas_missing", _t25_finalize_autofix_when_turn2_canvas_missing),
    ("t26_forbidden_residues_and_c123_work_prefix_audit", _t26_forbidden_residues_and_c123_work_prefix_audit),
    ("t27_parenthesis_wrap_and_svg_verbatim_data_label", _t27_parenthesis_wrap_and_svg_verbatim_data_label),
    ("t28_corrupt_binary_png_and_corrupt_json_degrade", _t28_corrupt_binary_png_and_corrupt_json_degrade),
)


def run_all_selftests() -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    passed = 0
    for name, fn in TESTS:
        try:
            detail = fn()
            results.append({"test": name, "pass": True, "detail": detail})
            passed += 1
        except Exception as exc:
            results.append({"test": name, "pass": False, "error": f"{type(exc).__name__}: {exc}"})
    _ = os.environ.get("PYTHONDONTWRITEBYTECODE")
    return {
        "ok": passed == len(TESTS),
        "passed": passed,
        "total": len(TESTS),
        "results": results,
    }
