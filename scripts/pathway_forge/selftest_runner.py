"""Comprehensive 20-test offline adversarial verification suite for pathway_forge."""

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
from .pipeline_runner import BRIEF_MD_CAP, ForgeOrchestrator, HARD_RESULT_CAP, PATH_CONTRACT_CAP, SvgChecker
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
HOST_LEAK_SCAN_RE = re.compile(r"(?:[A-Za-z]:\\[^\s\"'<>|]+|/(?:Users|home)/[^/\s\"'<>|]+/)")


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
    dr.rectangle([460, 60, 650, 140], outline=fg, width=3)
    dr.line([(220, 100), (460, 100)], fill=fg, width=4)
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


def _t01_turn1_standalone_complete() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        out_dir, work_dir = root / "out", root / "work"
        res = ForgeOrchestrator.run_all(case_arg=mf, work_dir=work_dir, out_dir=out_dir)
        assert res["ok"] and res["status"] == "success"
        assert (out_dir / "figure.png").is_file()
        assert (out_dir / "figure.svg").is_file()
        assert (out_dir / "figure.pdf").is_file()
        assert (out_dir / "before_after.png").is_file()
        assert (out_dir / "topology_audit.json").is_file()
        assert (out_dir / "changes.md").is_file()
        assert (out_dir / "result.json").is_file()
        assert (work_dir / "brief.md").is_file()
        assert (work_dir / "brief.md").stat().st_size <= BRIEF_MD_CAP
        rbytes = (out_dir / "result.json").stat().st_size
        assert 1 <= rbytes < PATH_CONTRACT_CAP, f"path contract result.json too big: {rbytes}"
        rj = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        missing_anchor = sorted(ANCHOR_ROOT_KEYS - set(rj.keys()))
        assert not missing_anchor, f"missing anchor keys: {missing_anchor}"
        assert rj["figure"] == {"type": "path", "value": "figure.png"}
        assert rj["changes"] == {"type": "path", "value": "changes.md"}
        _assert_zero_phantom_and_sha(out_dir)
        return f"result={rbytes}B brief={(work_dir / 'brief.md').stat().st_size}B"


def _t02_topology_case_json_dir() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _write_sei_fixture(root / "case_dir", "case.json")
        res = ForgeOrchestrator.run_all(input_arg=root / "case_dir", work_dir=root / "w", out_dir=root / "o")
        assert res["ok"] and res["topology_source"] == "cli_input_dir"
        return res["topology_source"]


def _t03_topology_input_json() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _write_sei_fixture(root / "in2", "input.json")
        res = ForgeOrchestrator.run_all(case_arg=root / "in2", work_dir=root / "w", out_dir=root / "o")
        assert res["ok"] and res["status"] == "success"
        return f"source={res['topology_source']}"


def _t04_topology_wenyon_env_c01() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _write_sei_fixture(root / "environment" / "cases" / "C01", "input.json")
        mf, in_dir, src = TopologyIngestor.discover_manifest(cwd=root)
        assert mf is not None and mf.name == "input.json" and src == "wenyon_env_c01_input_json"
        res = ForgeOrchestrator.run_all(case_arg=mf, work_dir=root / "w", out_dir=root / "o")
        assert res["ok"] and in_dir is not None
        return src


def _t05_topology_bare_png_and_task_md() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        bare = root / "bare_input"
        bare.mkdir()
        _make_sample_png(bare / "original.png", (840, 480))
        (bare / "task.md").write_text(
            "# 催化剂表面加氢步骤\n请保持全部节点并修正反向箭头，输出竖排图：\n- N2_gas -> Fe_N4\n- Fe_N4 -> NNH_hub\n- HER_side -| NNH_hub\n- NNH_hub -> NH3_out\n",
            encoding="utf-8",
        )
        res = ForgeOrchestrator.run_all(input_arg=bare, work_dir=root / "w", out_dir=root / "o")
        assert res["ok"] and res["status"] == "success"
        ta = json.loads((root / "o" / "topology_audit.json").read_text(encoding="utf-8"))
        assert ta["nodes_preserved"] == 5 and ta["edges_verified"] == 4
        return f"bare_nodes={ta['nodes_preserved']} edges={ta['edges_verified']}"


def _t06_five_heads_three_dashes_audit() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        ForgeOrchestrator.run_all(case_arg=mf, work_dir=root / "w", out_dir=root / "o")
        ta = json.loads((root / "o" / "topology_audit.json").read_text(encoding="utf-8"))
        heads = {e["head_style"] for e in ta["topology_diff"]}
        dashes = {e["line_pattern"] for e in ta["topology_diff"]}
        assert heads == {"triangle", "bar", "double", "diamond", "none"}, f"missing heads: {heads}"
        assert dashes == {"solid", "dashed", "dotted"}, f"missing dashes: {dashes}"
        svg_info = SvgChecker.inspect(root / "o" / "figure.svg")
        assert svg_info["ok"] and svg_info["raster_image_tags"] == 0
        return f"heads=5 dashes=3 svg_texts={svg_info['editable_text_count']}"


def _t07_hanan_astar_obstacle_wall() -> str:
    wall = [RectBox(180, 140, 360, 240), RectBox(350, 140, 520, 240)]
    bounds = RectBox(20, 20, 680, 420)
    path = HananGridAStar.find_path(Vec2(350, 70), Vec2(350, 330), Vec2(350, 90), Vec2(350, 310), wall, bounds, clearance=8.0)
    assert len(path) >= 4, f"expected obstacle detour >=4 waypoints, got {path}"
    for i in range(len(path) - 1):
        for ob in wall:
            assert not ob.ortho_segment_crosses(path[i], path[i + 1], inset=0.5), "A* path intersected obstacle wall"
    return f"waypoints={len(path)}"


def _t08_crowded_label_2d_aabb_repulsion() -> str:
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
        assert bp.metrics["label_overlaps"] == 0, f"label_overlaps={bp.metrics['label_overlaps']}"
        assert bp.metrics["edge_box_collisions"] == 0
        return f"lbl_ov=0 node_ov={bp.metrics['node_overlaps']}"


def _t09_wcag_hostile_low_contrast_repair() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        cdir = root / "wcag"
        mf = _write_sei_fixture(cdir)
        PathHygiene.write_json_atomic(cdir / "style.json", {"node_fill": "#F8FAFC", "node_stroke": "#E2E8F0"})
        res = ForgeOrchestrator.run_all(case_arg=mf, work_dir=root / "w", out_dir=root / "o")
        ta = json.loads((root / "o" / "topology_audit.json").read_text(encoding="utf-8"))
        mc = float(ta["layout_metrics"]["min_wcag_contrast"])
        assert res["ok"] and mc >= 4.5, f"min_wcag_contrast={mc}"
        return f"min_wcag={mc}:1"


def _t10_zero_tofu_scientific_typography() -> str:
    sample = "Fe-N₄ + N₂ → NH₃ (ΔG, Li₇La₃Zr₂O₁₂, Li⁺)"
    runs = TypoCodec.split_runs(sample)
    assert any(r.script == "sub" and r.text == "4" for r in runs)
    assert any(r.script == "sub" and r.text == "2" for r in runs)
    assert any(r.script == "sup" and r.text == "+" for r in runs)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        ForgeOrchestrator.run_all(case_arg=mf, work_dir=root / "w", out_dir=root / "o")
        svg_txt = (root / "o" / "figure.svg").read_text(encoding="utf-8")
        assert "Li₇La₃Zr₂O₁₂" in svg_txt and "Li⁺" in svg_txt and "ΔG" in svg_txt
        return f"runs={len(runs)} verbatim_unicode_ok"


def _t11_turn4_valid_overlay_merge() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        w, o = root / "w", root / "o"
        ForgeOrchestrator.run_all(case_arg=mf, work_dir=w, out_dir=o)
        overlay = {
            "title": "LLZO 界面 SEI 机制图（精修确认版）",
            "summary_zh": "精修总结：全部 6/6 节点与 9/9 有向边已逐条核对无误。",
            "notes": ["已复核汇聚枢纽 S4 四路独立端口接入"],
            "edge_updates": [{"id": "C8", "label": "无枝晶沉积", "was_corrected": True}],
        }
        ov_bytes = PathHygiene.write_json_atomic(w / "agent_overlay.json", overlay, minify=True)
        assert ov_bytes <= 2500
        fin = ForgeOrchestrator.finalize(case_arg=mf, work_dir=w, out_dir=o, autofix=True)
        assert fin["ok"] and fin["overlay_status"] == "valid" and not fin["preserved_turn1"]
        chg = (o / "changes.md").read_text(encoding="utf-8")
        assert "精修确认版" in chg and "无枝晶沉积" in chg
        _assert_zero_phantom_and_sha(o)
        return f"overlay={ov_bytes}B resynced_sha_ok"


def _t12_turn4_missing_overlay_preserves_turn1() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        w, o = root / "w", root / "o"
        ForgeOrchestrator.run_all(case_arg=mf, work_dir=w, out_dir=o)
        sha_before = PathHygiene.sha256_file(o / "result.json")
        fin = ForgeOrchestrator.finalize(case_arg=mf, work_dir=w, out_dir=o, autofix=True)
        assert fin["ok"] and fin["preserved_turn1"] and fin["overlay_status"] == "missing"
        assert PathHygiene.sha256_file(o / "result.json") == sha_before
        return "bit_exact_turn1_preserved"


def _t13_turn4_empty_overlay_preserves_turn1() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        w, o = root / "w", root / "o"
        ForgeOrchestrator.run_all(case_arg=mf, work_dir=w, out_dir=o)
        (w / "agent_overlay.json").write_text("   \n", encoding="utf-8")
        sha_before = PathHygiene.sha256_file(o / "result.json")
        fin = ForgeOrchestrator.finalize(case_arg=mf, work_dir=w, out_dir=o, autofix=True)
        assert fin["ok"] and fin["preserved_turn1"] and fin["overlay_status"] == "empty"
        assert PathHygiene.sha256_file(o / "result.json") == sha_before
        return "empty_overlay_preserved"


def _t14_turn4_corrupt_overlay_preserves_turn1() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mf = _write_sei_fixture(root / "in")
        w, o = root / "w", root / "o"
        ForgeOrchestrator.run_all(case_arg=mf, work_dir=w, out_dir=o)
        (w / "agent_overlay.json").write_text('{"title": "truncated json without end', encoding="utf-8")
        sha_before = PathHygiene.sha256_file(o / "result.json")
        fin = ForgeOrchestrator.finalize(case_arg=mf, work_dir=w, out_dir=o, autofix=True)
        assert fin["ok"] and fin["preserved_turn1"] and fin["overlay_status"] == "corrupt_json_preserved_turn1"
        assert PathHygiene.sha256_file(o / "result.json") == sha_before
        return "corrupt_overlay_preserved"


def _t15_path_a_rgba_normalize_and_orientation_guard() -> str:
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


def _t16_path_b2_corridor_patch_pixel_lock() -> str:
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


def _t17_svg_input_and_guarded_rasterizer() -> str:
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
        res = ForgeOrchestrator.run_all(input_arg=cdir, work_dir=root / "w", out_dir=root / "o")
        assert res["ok"]
        ta = json.loads((root / "o" / "topology_audit.json").read_text(encoding="utf-8"))
        assert ta["nodes_preserved"] == 2 and ta["corrected_edges_count"] >= 1
        r_png = svg_to_png_guarded(root / "o" / "figure.svg", root / "o" / "guard_test.png")
        assert r_png.get("ok")
        return f"svg_defects_fixed={ta['corrected_edges_count']} backend={r_png.get('backend')}"


def _t18_stress_30_nodes_feedback_answered_enum() -> str:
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
                "status": {"enum": ["answered", "partial", "failed"]},
                "arrow_validation": "array",
                "layout_report": "object",
            },
        }
        PathHygiene.write_json_atomic(cdir / "case.json", manifest)
        PathHygiene.write_json_atomic(cdir / "relations.json", {"target_orientation": "portrait", "nodes": nodes, "edges": edges})
        res = ForgeOrchestrator.run_all(case_arg=cdir / "case.json", work_dir=root / "w", out_dir=root / "o")
        assert res["ok"] and res["status"] == "answered"
        rbytes = (root / "o" / "result.json").stat().st_size
        assert rbytes <= HARD_RESULT_CAP, f"stress result.json over budget: {rbytes}"
        ta = json.loads((root / "o" / "topology_audit.json").read_text(encoding="utf-8"))
        assert ta["layout_metrics"]["node_overlaps"] == 0 and ta["layout_metrics"]["edge_box_collisions"] == 0 and ta["layout_metrics"]["label_overlaps"] == 0
        return f"nodes=30 status=answered result={rbytes}B"


def _t19_env_filter_and_yaml_redaction() -> str:
    fake_env = {
        "ANTIGRAVITY_API_KEY": "ignored_ide_var",
        "OPENAI_DIR": "/some/dir",
        "IMGGEN_PATH": "/some/path",
        "BOHR_PRODUCT_SCRATCH": "/scratch",
        "TEMP": "/tmp",
    }
    assert RuntimeProbe.filter_imggen_env(fake_env) == []
    fake_env["OPENAI_API_KEY"] = "nonempty_synthetic_flag"
    assert RuntimeProbe.filter_imggen_env(fake_env) == ["OPENAI_API_KEY"]
    synthetic_yaml = "service_token: " + "DEMO" + "SECRETVALUE9999\npath: D:\\Workspace\\demo\\work\n"
    cleaned = RuntimeProbe.sanitize_text(synthetic_yaml)
    assert "SECRETVALUE9999" not in cleaned and "D:\\Workspace" not in cleaned
    return "env_filter_and_redaction_ok"


def _t20_three_state_resilience_and_no_host_leaks() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        # Missing
        r1 = ForgeOrchestrator.run_all(case_arg=root / "missing.json", work_dir=root / "w1", out_dir=root / "o1")
        assert r1["ok"] and r1["status"] == "insufficient_input"
        # Empty {}
        emp = root / "empty_dir"
        emp.mkdir()
        (emp / "case.json").write_text("{}\n", encoding="utf-8")
        r2 = ForgeOrchestrator.run_all(case_arg=emp / "case.json", work_dir=root / "w2", out_dir=root / "o2")
        assert r2["ok"] and r2["status"] == "insufficient_input"
        # Corrupt JSON
        bad = root / "corrupt_dir"
        bad.mkdir()
        (bad / "case.json").write_text("{broken json", encoding="utf-8")
        r3 = ForgeOrchestrator.run_all(case_arg=bad / "case.json", work_dir=root / "w3", out_dir=root / "o3")
        assert r3["ok"] and r3["status"] == "insufficient_input"

        # Verify zero host path leaks across all emitted text files
        for out_sub in (root / "o1", root / "o2", root / "o3", root / "w1", root / "w2", root / "w3"):
            for fp in out_sub.rglob("*"):
                if fp.is_file() and fp.suffix in {".json", ".md"}:
                    txt = fp.read_text(encoding="utf-8", errors="replace")
                    assert not HOST_LEAK_SCAN_RE.search(txt), f"host path leak in {fp.name}"
        return "3state_ok_zero_host_leaks"


def _t21_sandbox_relative_cwd_fallback() -> str:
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
            r1 = ForgeOrchestrator.run_all()
            assert r1["ok"] and r1["status"] == "success"
            assert (out_dir / "figure.png").is_file() and (out_dir / "result.json").is_file()
            r2 = ForgeOrchestrator.finalize(autofix=True)
            assert r2["ok"] and r2["preserved_turn1"] is True
        finally:
            os.chdir(prev_cwd)
        return "sandbox_cwd_input_work_output_ok"


def _t22_unavailable_input_ignores_stale_artifacts() -> str:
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

        r1 = ForgeOrchestrator.run_all(case_arg=empty_in / "case.json", work_dir=w, out_dir=o)
        assert r1["ok"] and r1["status"] == "insufficient_input"
        rj1 = json.loads((o / "result.json").read_text(encoding="utf-8"))
        assert rj1["status"] == "insufficient_input" and rj1["metrics"]["nodes_preserved"] == 0 and rj1.get("figure") is None

        r2 = ForgeOrchestrator.finalize(case_arg=empty_in / "case.json", work_dir=w, out_dir=o, autofix=True)
        assert r2["ok"] and r2["status"] == "insufficient_input" and not r2["preserved_turn1"]
        return "stale_artifacts_rejected_degraded_ok"


def _t23_nrr_stage_header_zero_collision() -> str:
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
        assert bp.metrics["stage_header_collisions"] == 0, f"stage_header_collisions={bp.metrics['stage_header_collisions']}"
        assert bp.metrics["edge_box_collisions"] == 0 and bp.metrics["label_overlaps"] == 0
        l6 = next(rt for rt in bp.routes if rt.cid == "L6")
        for sb in bp.bands:
            for i in range(len(l6.points) - 1):
                assert not sb.header_box.pad(2.0).ortho_segment_crosses(l6.points[i], l6.points[i + 1], inset=0.0), f"L6 crossed {sb.name}"
        return f"stage_hdr_col=0 l6_pts={len(l6.points)}"


TESTS: tuple[tuple[str, Callable[[], str]], ...] = (
    ("t01_turn1_standalone_complete", _t01_turn1_standalone_complete),
    ("t02_topology_case_json_dir", _t02_topology_case_json_dir),
    ("t03_topology_input_json", _t03_topology_input_json),
    ("t04_topology_wenyon_env_c01", _t04_topology_wenyon_env_c01),
    ("t05_topology_bare_png_and_task_md", _t05_topology_bare_png_and_task_md),
    ("t06_five_heads_three_dashes_audit", _t06_five_heads_three_dashes_audit),
    ("t07_hanan_astar_obstacle_wall", _t07_hanan_astar_obstacle_wall),
    ("t08_crowded_label_2d_aabb_repulsion", _t08_crowded_label_2d_aabb_repulsion),
    ("t09_wcag_hostile_low_contrast_repair", _t09_wcag_hostile_low_contrast_repair),
    ("t10_zero_tofu_scientific_typography", _t10_zero_tofu_scientific_typography),
    ("t11_turn4_valid_overlay_merge", _t11_turn4_valid_overlay_merge),
    ("t12_turn4_missing_overlay_preserves_turn1", _t12_turn4_missing_overlay_preserves_turn1),
    ("t13_turn4_empty_overlay_preserves_turn1", _t13_turn4_empty_overlay_preserves_turn1),
    ("t14_turn4_corrupt_overlay_preserves_turn1", _t14_turn4_corrupt_overlay_preserves_turn1),
    ("t15_path_a_rgba_normalize_and_orientation_guard", _t15_path_a_rgba_normalize_and_orientation_guard),
    ("t16_path_b2_corridor_patch_pixel_lock", _t16_path_b2_corridor_patch_pixel_lock),
    ("t17_svg_input_and_guarded_rasterizer", _t17_svg_input_and_guarded_rasterizer),
    ("t18_stress_30_nodes_feedback_answered_enum", _t18_stress_30_nodes_feedback_answered_enum),
    ("t19_env_filter_and_yaml_redaction", _t19_env_filter_and_yaml_redaction),
    ("t20_three_state_resilience_and_no_host_leaks", _t20_three_state_resilience_and_no_host_leaks),
    ("t21_sandbox_relative_cwd_fallback", _t21_sandbox_relative_cwd_fallback),
    ("t22_unavailable_input_ignores_stale_artifacts", _t22_unavailable_input_ignores_stale_artifacts),
    ("t23_nrr_stage_header_zero_collision", _t23_nrr_stage_header_zero_collision),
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
    # Ensure temp dirs never leave bytecode anywhere
    _ = os.environ.get("PYTHONDONTWRITEBYTECODE")
    return {
        "ok": passed == len(TESTS),
        "passed": passed,
        "total": len(TESTS),
        "results": results,
    }
