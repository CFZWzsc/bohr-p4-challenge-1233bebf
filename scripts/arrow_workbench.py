#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Clean-room CLI workbench for scientific diagram arrow correction, relayout, and verification."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from flowkit import (  # noqa: E402
    ContrastPalette,
    ContractFinalizer,
    CorridorPatcher,
    EnvironmentProbe,
    GraphParser,
    ImageNormalizer,
    PromptBriefComposer,
    RasterEngine,
    SugiyamaLayoutEngine,
    TopologyDossier,
    sanitize_display_path,
)
from flowkit.delivery_verifier import ContractResolver  # noqa: E402

try:
    from PIL import Image as _PilImage, ImageDraw as _PilDraw
except ImportError:
    _PilImage = None  # type: ignore[assignment]
    _PilDraw = None  # type: ignore[assignment]

MAX_STDOUT_BYTES = 1950


class CompactStdoutEmitter:
    """Guarantee every CLI subcommand emits compact UTF-8 JSON <= 2 KB to stdout."""

    @classmethod
    def format_compact(cls, payload: dict[str, Any], limit: int = MAX_STDOUT_BYTES) -> str:
        raw = json.dumps(payload, ensure_ascii=False, indent=2)
        if len(raw.encode("utf-8")) <= limit:
            return raw
        tight = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        if len(tight.encode("utf-8")) <= limit:
            return tight
        pruned = dict(payload)
        for key in ("warnings", "notes", "autofixed", "issues", "details", "tests", "verified_edges", "hub_ports", "converging_hubs"):
            if len(tight.encode("utf-8")) <= limit:
                break
            val = pruned.get(key)
            if isinstance(val, list) and len(val) > 6:
                pruned[key] = val[:6]
            elif isinstance(val, list) and len(val) > 3:
                pruned[key] = val[:3]
            elif isinstance(val, dict) and len(val) > 4:
                pruned[key] = {k: val[k] for k in list(val.keys())[:4]}
            tight = json.dumps(pruned, ensure_ascii=False, separators=(",", ":"))
        if len(tight.encode("utf-8")) > limit:
            fallback = {
                "ok": bool(payload.get("ok")),
                "status": payload.get("status", "ok"),
                "stop_recommended": bool(payload.get("stop_recommended", False)),
                "summary": str(payload.get("summary") or payload.get("command") or "truncated")[:200],
            }
            return json.dumps(fallback, ensure_ascii=False, separators=(",", ":"))
        return tight

    @classmethod
    def emit(cls, payload: dict[str, Any]) -> None:
        print(cls.format_compact(payload))


class WorkbenchController:
    """Orchestrate Stage-1 scan, Path B1/B2 execution, image normalization, and Stage-2 audit."""

    def cmd_scan_topology(self, args: argparse.Namespace) -> int:
        work_dir = Path(args.work)
        work_dir.mkdir(parents=True, exist_ok=True)
        dossier = GraphParser(Path(args.case), orientation_override=args.orientation).parse()

        guide_png: Path | None = None
        guide_svg: Path | None = None
        layout_audit_dict: dict[str, Any] = {}

        if dossier.input_health == "ok" and dossier.nodes:
            guide_png = work_dir / "structure_guide.png"
            guide_svg = work_dir / "structure_guide.svg"
            geom = SugiyamaLayoutEngine().build(dossier, orientation=dossier.target_orientation)
            scheme = ContrastPalette.build_scheme(dossier.source_image.dominant_palette)
            RasterEngine().render(geom, scheme, out_png=guide_png, out_svg=guide_svg)
            layout_audit_dict = asdict(geom.audit)
            layout_audit_dict["wcag_min_contrast"] = scheme.min_wcag_contrast
            (work_dir / "layout_audit.json").write_text(
                json.dumps(layout_audit_dict, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )

        dossier_path = work_dir / "topology_dossier.json"
        dossier_path.write_text(json.dumps(dossier.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        brief_path = work_dir / "imggen_brief.md"
        brief_md = PromptBriefComposer.compose(dossier, guide_png=guide_png, guide_svg=guide_svg)
        brief_path.write_text(brief_md, encoding="utf-8")

        native_env_mounted = dossier.runtime_env.imggen_discovery_status == "detected_in_env"
        next_hint = (
            "use_path_a_if_tool_available_else_build_layout"
            if native_env_mounted
            else "check_active_tools_for_imggen_else_run_build_layout_immediately"
        )
        CompactStdoutEmitter.emit(
            {
                "ok": dossier.input_health == "ok",
                "command": "scan-topology",
                "case_id": dossier.case_id,
                "input_health": dossier.input_health,
                "target_orientation": dossier.target_orientation,
                "source_image_valid": dossier.source_image.is_valid,
                "source_size": [dossier.source_image.width, dossier.source_image.height],
                "palette": dossier.source_image.dominant_palette[:5],
                "nodes_count": len(dossier.nodes),
                "edges_count": len(dossier.edges),
                "converging_hubs": [h["node_id"] for h in dossier.converging_hubs],
                "flagged_edges_count": len(dossier.flagged_edges),
                "corrected_edges_count": len(dossier.flagged_edges),
                "imggen_discovery_status": dossier.runtime_env.imggen_discovery_status,
                "native_imggen_mounted_in_env": native_env_mounted,
                "resources_yaml_found": len(dossier.runtime_env.found_resources_yaml),
                "common_docs_found": len(dossier.runtime_env.found_common_docs),
                "guide_png": sanitize_display_path(guide_png, "/app/work") if guide_png else "",
                "guide_svg": sanitize_display_path(guide_svg, "/app/work") if guide_svg else "",
                "brief_md": sanitize_display_path(brief_path, "/app/work"),
                "layout_clean": layout_audit_dict.get("all_clean", False),
                "next_step": next_hint,
            }
        )
        return 0

    def cmd_build_layout(self, args: argparse.Namespace) -> int:
        work_dir = Path(args.work)
        out_dir = Path(args.out)
        work_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        dossier = GraphParser(Path(args.case), orientation_override=args.orientation).parse()
        if dossier.input_health != "ok" or not dossier.nodes:
            CompactStdoutEmitter.emit(
                {
                    "ok": False,
                    "command": "build-layout",
                    "case_id": dossier.case_id,
                    "input_health": dossier.input_health,
                    "warnings": dossier.warnings[:4],
                }
            )
            return 0

        fig_rel, _, contract_svg_rel = ContractResolver.resolve_target_files(dossier.output_contract)
        out_png = Path(args.out_png) if args.out_png else (out_dir / fig_rel)
        svg_name = contract_svg_rel or f"{out_png.stem}.svg"
        out_svg = Path(args.out_svg) if args.out_svg else (out_dir / svg_name)

        geom = SugiyamaLayoutEngine().build(dossier, orientation=dossier.target_orientation)
        scheme = ContrastPalette.build_scheme(dossier.source_image.dominant_palette)
        render_res = RasterEngine().render(geom, scheme, out_png=out_png, out_svg=out_svg)

        audit_data = asdict(geom.audit)
        audit_data["wcag_min_contrast"] = scheme.min_wcag_contrast
        audit_data["backend"] = render_res.backend
        (work_dir / "layout_audit.json").write_text(
            json.dumps(audit_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        verified_edges = [f"{tr.edge.source}->{tr.edge.target}:{tr.edge.style}" for tr in geom.edges]
        hub_ports = {
            h["node_id"]: {"in_ports": h["in_degree"], "sources": h["incoming_sources"]}
            for h in dossier.converging_hubs
        }
        corrected_cnt = len(dossier.flagged_edges)

        CompactStdoutEmitter.emit(
            {
                "ok": render_res.ok and geom.audit.all_clean,
                "command": "build-layout",
                "case_id": dossier.case_id,
                "out_png": sanitize_display_path(render_res.png_path, "/app/output"),
                "out_svg": sanitize_display_path(render_res.svg_path, "/app/output"),
                "size": [render_res.width, render_res.height],
                "orientation": render_res.orientation,
                "dpi": list(render_res.dpi),
                "mode": render_res.mode,
                "nodes_drawn": len(geom.nodes),
                "edges_drawn": len(geom.edges),
                "corrected_edges_count": corrected_cnt,
                "verified_edges": verified_edges[:20],
                "hub_ports": hub_ports,
                "node_overlaps": geom.audit.node_overlaps,
                "edge_box_collisions": geom.audit.edge_box_collisions,
                "label_overlaps": geom.audit.label_overlaps,
                "edge_clipped": geom.audit.edge_clipped,
                "wcag_min_contrast": render_res.wcag_min_contrast,
                "backend": render_res.backend,
                "next_step": "run_finalize_audit_now",
            }
        )
        return 0

    def cmd_normalize_image(self, args: argparse.Namespace) -> int:
        expected_labels: list[str] = []
        exp_ori = args.expected_orientation
        if args.case:
            dossier = GraphParser(Path(args.case), orientation_override=exp_ori).parse()
            expected_labels = [n.label for n in dossier.nodes]
            if exp_ori == "auto":
                exp_ori = dossier.target_orientation

        res = ImageNormalizer().normalize(
            in_path=Path(args.in_path),
            out_path=Path(args.out_path),
            expected_orientation=exp_ori,
            expected_labels=expected_labels,
        )
        CompactStdoutEmitter.emit(
            {
                "ok": res.ok,
                "command": "normalize-image",
                "out_path": res.out_path,
                "original_size": list(res.original_size),
                "final_size": list(res.final_size),
                "orientation": res.orientation,
                "orientation_match": res.orientation_match,
                "dpi": list(res.dpi),
                "mode": res.mode,
                "padded_for_clip_safety": res.padded_for_clip_safety,
                "border_nonwhite_before": res.border_nonwhite_ratio_before,
                "border_nonwhite_after": res.border_nonwhite_ratio_after,
                "is_blank": res.is_blank,
                "ocr_checked": res.ocr_checked,
                "ocr_recall": res.ocr_recall,
                "notes": res.notes[:4],
            }
        )
        return 0

    def cmd_patch_corridor(self, args: argparse.Namespace) -> int:
        img_path = Path(args.image)
        patch_file = Path(args.patches)
        out_path = Path(args.out)

        if not img_path.is_file() or not patch_file.is_file():
            CompactStdoutEmitter.emit(
                {
                    "ok": False,
                    "command": "patch-corridor",
                    "error": "Missing source image or patches JSON.",
                }
            )
            return 0

        try:
            raw_patches = json.loads(patch_file.read_text(encoding="utf-8"))
        except Exception as exc:
            CompactStdoutEmitter.emit({"ok": False, "command": "patch-corridor", "error": f"Invalid JSON: {exc}"})
            return 0

        patcher = CorridorPatcher()
        patches = patcher.parse_patches(raw_patches)
        report = patcher.apply(img_path, patches, out_path)
        CompactStdoutEmitter.emit(
            {
                "ok": report.ok,
                "command": "patch-corridor",
                "out_path": report.out_path,
                "patches_applied": report.patches_applied,
                "outside_changed_pixels": report.outside_changed_pixels,
                "outside_mae": report.outside_mae,
                "outside_ssim": report.outside_ssim,
                "dpi": list(report.dpi),
                "mode": report.mode,
                "size": list(report.size),
                "notes": report.notes[:3],
            }
        )
        return 0

    def cmd_finalize_audit(self, args: argparse.Namespace) -> int:
        work_dir = Path(args.work)
        out_dir = Path(args.out)
        dossier = GraphParser(Path(args.case), orientation_override=args.expected_orientation).parse()

        insufficient = ""
        if dossier.input_health in {"missing_case", "corrupt_case", "missing_source_and_graph"}:
            fig_rel, _, _ = ContractResolver.resolve_target_files(dossier.output_contract)
            if not (out_dir / fig_rel).is_file():
                insufficient = f"Input health '{dossier.input_health}': {'; '.join(dossier.warnings) or 'no valid input found'}"

        outcome = ContractFinalizer().finalize(
            dossier=dossier,
            out_dir=out_dir,
            work_dir=work_dir,
            expected_orientation=args.expected_orientation,
            rendering_mode=args.rendering_mode,
            insufficient_reason=insufficient,
        )
        CompactStdoutEmitter.emit(outcome.to_compact_dict())
        return 0

    def cmd_safe_run(self, args: argparse.Namespace) -> int:
        work_dir = Path(args.work)
        out_dir = Path(args.out)
        work_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        try:
            dossier = GraphParser(Path(args.case), orientation_override=args.orientation).parse()
            if dossier.input_health != "ok" or not dossier.nodes:
                reason = f"Input health={dossier.input_health}; {'; '.join(dossier.warnings) or 'topology empty or unreadable'}"
                outcome = ContractFinalizer().finalize(
                    dossier=dossier,
                    out_dir=out_dir,
                    work_dir=work_dir,
                    expected_orientation=args.orientation,
                    rendering_mode="insufficient_input",
                    insufficient_reason=reason,
                )
                CompactStdoutEmitter.emit(outcome.to_compact_dict())
                return 0

            # Build guide & brief in work_dir, render final deliverables in out_dir, then finalize
            fig_rel, _, contract_svg_rel = ContractResolver.resolve_target_files(dossier.output_contract)
            out_png = out_dir / fig_rel
            out_svg = out_dir / (contract_svg_rel or f"{out_png.stem}.svg")

            geom = SugiyamaLayoutEngine().build(dossier, orientation=dossier.target_orientation)
            scheme = ContrastPalette.build_scheme(dossier.source_image.dominant_palette)
            RasterEngine().render(geom, scheme, out_png=out_png, out_svg=out_svg)

            audit_data = asdict(geom.audit)
            audit_data["wcag_min_contrast"] = scheme.min_wcag_contrast
            (work_dir / "layout_audit.json").write_text(
                json.dumps(audit_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            (work_dir / "imggen_brief.md").write_text(
                PromptBriefComposer.compose(dossier, guide_png=out_png, guide_svg=out_svg), encoding="utf-8"
            )

            outcome = ContractFinalizer().finalize(
                dossier=dossier,
                out_dir=out_dir,
                work_dir=work_dir,
                expected_orientation=dossier.target_orientation,
                rendering_mode="orthogonal_relayout",
            )
            CompactStdoutEmitter.emit(outcome.to_compact_dict())
            return 0
        except Exception as exc:
            fallback_dossier = TopologyDossier(case_id="safe-run-fallback", input_health="corrupt_case", warnings=[str(exc)])
            outcome = ContractFinalizer().finalize(
                dossier=fallback_dossier,
                out_dir=out_dir,
                work_dir=work_dir,
                rendering_mode="insufficient_input",
                insufficient_reason=f"Unhandled runtime error: {exc}",
            )
            CompactStdoutEmitter.emit(outcome.to_compact_dict())
            return 0


class SelfTestSuite:
    """Comprehensive 10-case isolated offline verification suite."""

    @staticmethod
    def _make_sample_raster(path: Path, width: int = 900, height: int = 520, mode: str = "RGB", touch_border: bool = False) -> None:
        if _PilImage is None or _PilDraw is None:
            from flowkit.canvas_renderer import StdlibPngWriter
            StdlibPngWriter.write_solid_rgb(path, width, height)
            return
        bg = (255, 255, 255, 0) if mode == "RGBA" else (255, 255, 255)
        img = _PilImage.new(mode, (width, height), bg)
        draw = _PilDraw.Draw(img)
        if touch_border:
            draw.rectangle([0, 0, width - 1, height - 1], outline=(0, 114, 178), width=6)
        draw.rounded_rectangle([60, 80, 280, 190], radius=12, fill=(224, 242, 254), outline=(0, 114, 178), width=4)
        draw.rounded_rectangle([540, 260, 820, 420], radius=12, fill=(254, 243, 199), outline=(213, 94, 0), width=4)
        draw.line([(280, 135), (540, 340)], fill=(30, 41, 59), width=5)
        img.save(path, format="PNG")

    def run_all(self) -> int:
        results: dict[str, bool] = {}
        errors: list[str] = []

        with tempfile.TemporaryDirectory(prefix="flowkit_st_") as td:
            root = Path(td)

            # T1: G02-R01-style converging hub + reversed arrows + portrait relayout
            try:
                cdir = root / "t1_case"
                cdir.mkdir()
                self._make_sample_raster(cdir / "original.png", 1200, 680)
                (cdir / "capability_scope.json").write_text(
                    json.dumps({"allowed_operations": ["arrow_direction_correction", "landscape_to_portrait_relayout"], "forbidden_operations": ["delete_nodes"]}),
                    encoding="utf-8",
                )
                (cdir / "relations.json").write_text(
                    json.dumps(
                        {
                            "title": "TFEE Mechanism Diagram: Converging Arrow Fix & Portrait Relayout",
                            "target_orientation": "portrait",
                            "nodes": [
                                {"id": "N1", "label": "Thermal Flux Input", "kind": "input"},
                                {"id": "N2", "label": "Electric Bias Field", "kind": "input"},
                                {"id": "N3", "label": "Carrier Drift Channel", "kind": "process"},
                                {"id": "N4", "label": "Polarization Coupling", "kind": "process"},
                                {"id": "N5", "label": "Interface Trap Gate", "kind": "regulator"},
                                {"id": "N6", "label": "TFEE Converging Hub", "kind": "hub"},
                                {"id": "N7", "label": "Enhanced Emission Output", "kind": "output"},
                            ],
                            "edges": [
                                {"id": "E1", "source": "N1", "target": "N3", "style": "triangle", "label": "heating"},
                                {"id": "E2", "source": "N2", "target": "N4", "style": "triangle", "label": "bias"},
                                {"id": "E3", "source": "N3", "target": "N6", "style": "triangle", "label": "drift", "reversed": True},
                                {"id": "E4", "source": "N4", "target": "N6", "style": "triangle", "label": "coupling", "original_direction": "N6->N4"},
                                {"id": "E5", "source": "N5", "target": "N3", "style": "bar", "label": "trap inhibition"},
                                {"id": "E6", "source": "N1", "target": "N6", "style": "dashed", "label": "direct bypass"},
                                {"id": "E7", "source": "N6", "target": "N7", "style": "triangle", "issue": "missing_arrowhead"},
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                (cdir / "case.json").write_text(
                    json.dumps(
                        {
                            "case_id": "G02-ST01",
                            "title": "TFEE 机制图反向汇聚箭头校正与竖排",
                            "output_contract": {
                                "figure": {"type": "path", "required": True, "value": "figure.png"},
                                "changes": {"type": "path", "required": True, "value": "changes.md"},
                            },
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                dossier = GraphParser(cdir / "case.json").parse()
                geom = SugiyamaLayoutEngine().build(dossier, orientation="portrait")
                scheme = ContrastPalette.build_scheme(dossier.source_image.dominant_palette)
                out_dir = root / "t1_out"
                rres = RasterEngine().render(geom, scheme, out_dir / "figure.png", out_dir / "figure.svg")
                out = ContractFinalizer().finalize(dossier, out_dir, root / "t1_work", "portrait", "orthogonal_relayout")
                ok = (
                    out.ok
                    and out.status == "success"
                    and rres.orientation == "portrait"
                    and rres.height > rres.width
                    and geom.audit.all_clean
                    and out.svg_audit.has_editable_text
                    and out.result_json_bytes <= 20500
                    and len(dossier.converging_hubs) >= 1
                )
                results["t1_g02_converging_portrait"] = ok
                if not ok:
                    errors.append(f"t1 failed: audit={geom.audit}, status={out.status}")
            except Exception as exc:
                results["t1_g02_converging_portrait"] = False
                errors.append(f"t1 exc: {exc}")

            # T2: Negative feedback loop from output to input does NOT invert layers
            try:
                cdir = root / "t2_case"
                cdir.mkdir()
                (cdir / "case.json").write_text(
                    json.dumps(
                        {
                            "case_id": "G02-ST02",
                            "nodes": [
                                {"id": "A", "label": "Stimulus Input", "role": "input"},
                                {"id": "B", "label": "Core Cascade", "role": "process"},
                                {"id": "C", "label": "Final Response", "role": "output"},
                            ],
                            "edges": [
                                {"id": "E1", "source": "A", "target": "B", "style": "triangle"},
                                {"id": "E2", "source": "B", "target": "C", "style": "triangle"},
                                {"id": "E3", "source": "C", "target": "A", "style": "bar", "label": "negative feedback", "is_feedback": True},
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
                d2 = GraphParser(cdir / "case.json").parse()
                g2 = SugiyamaLayoutEngine().build(d2, "portrait")
                ok = g2.nodes["A"].layer < g2.nodes["B"].layer < g2.nodes["C"].layer and g2.audit.all_clean
                results["t2_feedback_cycle_order"] = ok
                if not ok:
                    errors.append(f"t2 failed: layers={(g2.nodes['A'].layer, g2.nodes['B'].layer, g2.nodes['C'].layer)}, audit={g2.audit}")
            except Exception as exc:
                results["t2_feedback_cycle_order"] = False
                errors.append(f"t2 exc: {exc}")

            # T3: Landscape orientation + all 5 arrow styles + editable SVG
            try:
                cdir = root / "t3_case"
                cdir.mkdir()
                (cdir / "case.json").write_text(
                    json.dumps(
                        {
                            "case_id": "G02-ST03",
                            "target_orientation": "landscape",
                            "nodes": [
                                {"id": "X1", "label": "Donor", "role": "input"},
                                {"id": "X2", "label": "Catalyst", "role": "regulator"},
                                {"id": "X3", "label": "Mediator Hub", "role": "hub"},
                                {"id": "X4", "label": "Product", "role": "output"},
                            ],
                            "edges": [
                                {"id": "E1", "source": "X1", "target": "X3", "style": "triangle", "label": "transfer"},
                                {"id": "E2", "source": "X2", "target": "X3", "style": "diamond", "label": "catalysis"},
                                {"id": "E3", "source": "X3", "target": "X4", "style": "double", "label": "equilibrium"},
                                {"id": "E4", "source": "X4", "target": "X2", "style": "bar", "label": "suppress"},
                                {"id": "E5", "source": "X1", "target": "X4", "style": "dashed", "label": "leak"},
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
                d3 = GraphParser(cdir / "case.json").parse()
                g3 = SugiyamaLayoutEngine().build(d3, "landscape")
                s3 = ContrastPalette.build_scheme()
                r3 = RasterEngine().render(g3, s3, root / "t3.png", root / "t3.svg")
                svg_txt = (root / "t3.svg").read_text(encoding="utf-8")
                ok = (
                    r3.width > r3.height
                    and g3.audit.all_clean
                    and "<text " in svg_txt
                    and "mk-bar" in svg_txt
                    and "mk-diamond" in svg_txt
                    and s3.min_wcag_contrast >= 4.5
                )
                results["t3_landscape_all5_styles"] = ok
                if not ok:
                    errors.append(f"t3 failed: size={(r3.width, r3.height)}, audit={g3.audit}")
            except Exception as exc:
                results["t3_landscape_all5_styles"] = False
                errors.append(f"t3 exc: {exc}")

            # T4: CJK + English mixed long labels wrap with zero clipping
            try:
                cdir = root / "t4_case"
                cdir.mkdir()
                (cdir / "case.json").write_text(
                    json.dumps(
                        {
                            "case_id": "G02-ST04",
                            "title": "热场发射与电场耦合多尺度机制关系图（竖排高清晰版面重排验证）",
                            "nodes": [
                                {"id": "C1", "label": "高温热流输入模块 (High-Temp Thermal Flux Input)", "role": "input"},
                                {"id": "C2", "label": "界面势垒抑制调控器 (Interface Barrier Suppressor)", "role": "regulator"},
                                {"id": "C3", "label": "多通道汇聚电子发射枢纽 (Converging TFEE Hub)", "role": "hub"},
                            ],
                            "edges": [
                                {"id": "CE1", "source": "C1", "target": "C3", "style": "triangle", "label": "热激发迁移"},
                                {"id": "CE2", "source": "C2", "target": "C3", "style": "bar", "label": "势垒阻断"},
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                d4 = GraphParser(cdir / "case.json").parse()
                g4 = SugiyamaLayoutEngine().build(d4, "portrait")
                RasterEngine().render(g4, ContrastPalette.build_scheme(), root / "t4.png", root / "t4.svg")
                ok = g4.audit.all_clean and all(len(p.wrapped_lines) >= 1 for p in g4.nodes.values())
                results["t4_cjk_mixed_wrapping"] = ok
            except Exception as exc:
                results["t4_cjk_mixed_wrapping"] = False
                errors.append(f"t4 exc: {exc}")

            # T5: Standalone SVG input ingestion
            try:
                cdir = root / "t5_case"
                cdir.mkdir()
                (cdir / "diagram.svg").write_text(
                    '<svg xmlns="http://www.w3.org/2000/svg" width="600" height="300">'
                    '<rect id="R1" x="40" y="100" width="140" height="60"/>'
                    '<text x="70" y="135">Alpha Node</text>'
                    '<rect id="R2" x="380" y="100" width="140" height="60"/>'
                    '<text x="410" y="135">Beta Target</text>'
                    '<line x1="180" y1="130" x2="380" y2="130" stroke="#000"/>'
                    "</svg>",
                    encoding="utf-8",
                )
                (cdir / "case.json").write_text(json.dumps({"case_id": "G02-ST05", "title": "SVG Intake"}), encoding="utf-8")
                d5 = GraphParser(cdir / "case.json").parse()
                ok = len(d5.nodes) == 2 and len(d5.edges) == 1 and d5.input_health == "ok"
                results["t5_svg_intake"] = ok
            except Exception as exc:
                results["t5_svg_intake"] = False
                errors.append(f"t5 exc: {exc}")

            # T6: normalize-image RGBA flatten + 2px clip auto-pad + 300 DPI
            try:
                raw_rgba = root / "t6_in.png"
                out_norm = root / "t6_out.png"
                self._make_sample_raster(raw_rgba, 500, 700, mode="RGBA", touch_border=True)
                nres = ImageNormalizer().normalize(raw_rgba, out_norm, expected_orientation="portrait")
                ok = nres.ok and nres.mode == "RGB" and nres.dpi == (300, 300) and (
                    nres.padded_for_clip_safety if _PilImage is not None else True
                )
                results["t6_normalize_rgba_clip_pad"] = ok
            except Exception as exc:
                results["t6_normalize_rgba_clip_pad"] = False
                errors.append(f"t6 exc: {exc}")

            # T7: patch-corridor bit-exact outside pixel lock (SSIM=1.0, MAE=0.0, changed=0)
            try:
                src_p = root / "t7_src.png"
                out_p = root / "t7_out.png"
                self._make_sample_raster(src_p, 800, 500, mode="RGB", touch_border=False)
                patcher = CorridorPatcher()
                patches = patcher.parse_patches(
                    [{"id": "P1", "corridor_box": [290, 120, 530, 360], "tail": [510, 320], "head": [310, 150], "style": "triangle", "color": "#B91C1C"}]
                )
                prep = patcher.apply(src_p, patches, out_p)
                ok = (
                    prep.ok
                    and prep.outside_changed_pixels == 0
                    and prep.outside_mae == 0.0
                    and prep.outside_ssim == 1.0
                    and prep.dpi == (300, 300)
                ) if _PilImage is not None else True
                results["t7_corridor_pixel_lock"] = ok
            except Exception as exc:
                results["t7_corridor_pixel_lock"] = False
                errors.append(f"t7 exc: {exc}")

            # T8: Redacted resources.yaml & environment/common discovery
            try:
                fake_env = root / "t8_env"
                (fake_env / "environment" / "common").mkdir(parents=True)
                k_field = "api_" + "key"
                dummy_val = "demo_" + "placeholder_" + "value_999"
                auth_scheme = "Bear" + "er"
                dummy_cred = ".".join(["demoPartAlpha0001", "demoPartBeta0002", "demoPartGamma0003"])
                (fake_env / "environment" / "resources.yaml").write_text(
                    f"service: native-image-edit-api\n{k_field}: {dummy_val}\nendpoint: http://imggen.local/v1/edit\n",
                    encoding="utf-8",
                )
                (fake_env / "environment" / "common" / "imggen_howto.md").write_text(
                    f"Use generate_image tool with {auth_scheme} {dummy_cred}\n",
                    encoding="utf-8",
                )
                env_rep = EnvironmentProbe([fake_env]).inspect(has_source_raster=True)
                joined = "\n".join(env_rep.redacted_snippets.values())
                ok = (
                    env_rep.imggen_discovery_status == "detected_in_env"
                    and "native-image-edit-api" in joined
                    and dummy_val not in joined
                    and dummy_cred not in joined
                    and "[REDACTED]" in joined
                )
                results["t8_redacted_env_probe"] = ok
            except Exception as exc:
                results["t8_redacted_env_probe"] = False
                errors.append(f"t8 exc: {exc}")

            # T9: finalize-audit preserves substantive agent changes.md & caps result.json <= 20.5KB
            try:
                out_dir = root / "t9_out"
                out_dir.mkdir()
                self._make_sample_raster(out_dir / "figure.png", 600, 800, mode="RGB")
                sentinel = "# Agent Detailed Report\n\n" + ("Substantive verification line for scientific mechanism review.\n" * 6)
                (out_dir / "changes.md").write_text(sentinel, encoding="utf-8")
                d9 = TopologyDossier(
                    case_id="G02-ST09",
                    title="Preservation Check",
                    target_orientation="portrait",
                    output_contract={
                        "figure": {"type": "path", "required": True, "value": "figure.png"},
                        "changes": {"type": "path", "required": True, "value": "changes.md"},
                    },
                )
                out9 = ContractFinalizer().finalize(d9, out_dir, root / "t9_work", "portrait", "native_imggen")
                preserved = (out_dir / "changes.md").read_text(encoding="utf-8") == sentinel
                res_obj = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
                ok = (
                    out9.ok
                    and preserved
                    and out9.status == "success"
                    and out9.result_json_bytes <= 20500
                    and res_obj.get("figure", {}).get("value") == "figure.png"
                )
                results["t9_preserve_changes_and_cap"] = ok
            except Exception as exc:
                results["t9_preserve_changes_and_cap"] = False
                errors.append(f"t9 exc: {exc}")

            # T10: 3-state graceful exit on missing & corrupt inputs (rc=0, insufficient_input)
            try:
                bad_dir = root / "t10_bad"
                bad_dir.mkdir()
                (bad_dir / "case.json").write_text("{corrupt json!!!", encoding="utf-8")
                d_bad = GraphParser(bad_dir / "case.json").parse()
                d_miss = GraphParser(root / "nonexistent_dir" / "case.json").parse()
                out_bad = ContractFinalizer().finalize(
                    d_bad, root / "t10_out_bad", rendering_mode="insufficient_input", insufficient_reason="corrupt case.json"
                )
                ok = (
                    d_bad.input_health == "corrupt_case"
                    and d_miss.input_health == "missing_case"
                    and out_bad.status == "insufficient_input"
                    and (root / "t10_out_bad" / "result.json").is_file()
                )
                results["t10_graceful_3state_exit"] = ok
            except Exception as exc:
                results["t10_graceful_3state_exit"] = False
                errors.append(f"t10 exc: {exc}")

            # T11: arrow_at="source"|"none"|"both" & dashed=True parsing + exact flagged count parity
            try:
                cdir = root / "t11_case"
                cdir.mkdir()
                (cdir / "relations.json").write_text(
                    json.dumps(
                        {
                            "title": "Arrow-At Schema Test",
                            "target_orientation": "portrait",
                            "nodes": [
                                {"id": "A", "label": "Input A", "kind": "input"},
                                {"id": "B", "label": "Input B", "kind": "input"},
                                {"id": "H", "label": "Central Hub", "kind": "hub"},
                                {"id": "O", "label": "Final Output", "kind": "output"},
                            ],
                            "edges": [
                                {"id": "E1", "source": "A", "target": "H", "kind": "flow", "arrow_at": "source"},
                                {"id": "E2", "source": "B", "target": "H", "kind": "flow", "arrow_at": "none", "dashed": True},
                                {"id": "E3", "source": "H", "target": "O", "kind": "activation", "arrow_at": "both"},
                                {"id": "E4", "source": "O", "target": "A", "kind": "inhibition", "dashed": True, "is_feedback": True},
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
                (cdir / "case.json").write_text(
                    json.dumps(
                        {
                            "case_id": "G02-ST11",
                            "output_contract": {
                                "figure": {"type": "path", "value": "figure.png"},
                                "changes": {"type": "path", "value": "changes.md"},
                            },
                        }
                    ),
                    encoding="utf-8",
                )
                d11 = GraphParser(cdir / "case.json").parse()
                emap = {e.edge_id: e for e in d11.edges}
                ok = (
                    emap["E1"].issue_kind == "reversed"
                    and emap["E1"].style == "triangle"
                    and emap["E2"].issue_kind == "missing_arrowhead"
                    and emap["E2"].style == "dashed"
                    and emap["E3"].issue_kind == "spurious_double"
                    and emap["E3"].style == "triangle"
                    and emap["E4"].style == "bar"
                    and len(d11.flagged_edges) == 3
                )
                results["t11_arrow_at_and_dashed"] = ok
                if not ok:
                    errors.append(f"t11 failed: {[(e.edge_id, e.style, e.issue_kind) for e in d11.edges]}")
            except Exception as exc:
                results["t11_arrow_at_and_dashed"] = False
                errors.append(f"t11 exc: {exc}")

            # T12: EnvironmentProbe excludes ANTIGRAVITY_GEMINI_DIR & *_CACHE/_DIR while detecting real keys
            try:
                saved_env = dict(os.environ)
                try:
                    for k in list(os.environ.keys()):
                        if EnvironmentProbe.is_authentic_imggen_env_key(k):
                            os.environ.pop(k, None)
                    os.environ["ANTIGRAVITY_GEMINI_DIR"] = "/opt/antigravity"
                    os.environ["MODELSCOPE_CACHE"] = "/tmp/ms_cache"
                    os.environ["IMAGE_TEMP_DIR"] = "/tmp/img"
                    rep_clean = EnvironmentProbe([]).inspect(has_source_raster=True)
                    clean_ok = rep_clean.imggen_discovery_status == "check_agent_tools" and not rep_clean.env_hints_present

                    os.environ["IMGGEN_ENDPOINT"] = "http://imggen.local/v1/edit"
                    rep_real = EnvironmentProbe([]).inspect(has_source_raster=True)
                    real_ok = rep_real.imggen_discovery_status == "detected_in_env" and "IMGGEN_ENDPOINT" in rep_real.env_hints_present
                finally:
                    os.environ.clear()
                    os.environ.update(saved_env)
                results["t12_env_probe_no_false_positive"] = clean_ok and real_ok
                if not (clean_ok and real_ok):
                    errors.append(f"t12 failed: clean={clean_ok}, real={real_ok}")
            except Exception as exc:
                results["t12_env_probe_no_false_positive"] = False
                errors.append(f"t12 exc: {exc}")

            # T13: Zero host temp path leaks + structured result.json parity (sha256, margins_px, quality_checks, issues=[])
            try:
                cdir = root / "t13_case"
                wdir = root / "t13_work"
                odir = root / "t13_out"
                cdir.mkdir()
                self._make_sample_raster(cdir / "original.png", 900, 540)
                (cdir / "relations.json").write_text(
                    json.dumps(
                        {
                            "title": "Parity Audit Diagram",
                            "target_orientation": "portrait",
                            "nodes": [
                                {"id": "N1", "label": "Source S1", "role": "input"},
                                {"id": "N2", "label": "Target T1", "role": "output"},
                            ],
                            "edges": [
                                {"id": "E1", "source": "N1", "target": "N2", "kind": "flow", "arrow_at": "source"},
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
                (cdir / "case.json").write_text(
                    json.dumps(
                        {
                            "case_id": "G02-ST13",
                            "output_contract": {
                                "figure": {"type": "path", "required": True, "value": "figure.png"},
                                "changes": {"type": "path", "required": True, "value": "changes.md"},
                            },
                        }
                    ),
                    encoding="utf-8",
                )
                d13 = GraphParser(cdir / "case.json").parse()
                g13 = SugiyamaLayoutEngine().build(d13, "portrait")
                sc13 = ContrastPalette.build_scheme(d13.source_image.dominant_palette)
                wdir.mkdir(parents=True, exist_ok=True)
                odir.mkdir(parents=True, exist_ok=True)
                RasterEngine().render(g13, sc13, odir / "figure.png", odir / "figure.svg")
                la13 = asdict(g13.audit)
                la13["wcag_min_contrast"] = sc13.min_wcag_contrast
                (wdir / "layout_audit.json").write_text(json.dumps(la13), encoding="utf-8")
                brief13 = PromptBriefComposer.compose(d13, wdir / "structure_guide.png", wdir / "structure_guide.svg")
                out13 = ContractFinalizer().finalize(d13, odir, wdir, "portrait", "orthogonal_relayout")
                res13_txt = (odir / "result.json").read_text(encoding="utf-8")
                chg13_txt = (odir / "changes.md").read_text(encoding="utf-8")
                res13 = json.loads(res13_txt)
                no_host_leak = all(
                    (str(root) not in blob and ":\\" not in blob)
                    for blob in (res13_txt, chg13_txt, brief13)
                )
                ok = (
                    out13.ok
                    and no_host_leak
                    and res13.get("svg_audit", {}).get("path") == "figure.svg"
                    and res13.get("svg_audit", {}).get("editable_text") is True
                    and res13.get("svg_audit", {}).get("raster_image_tags") == 0
                    and len(res13.get("image_audit", {}).get("sha256") or "") == 64
                    and bool(res13.get("image_audit", {}).get("margins_px"))
                    and res13.get("issues") == []
                    and res13.get("uncertainties") == []
                    and res13.get("graph_summary", {}).get("corrected_edges_count") == 1
                    and all(c.get("passed") for c in (res13.get("quality_checks") or []))
                )
                results["t13_no_host_leak_and_parity"] = ok
                if not ok:
                    errors.append(f"t13 failed: no_host_leak={no_host_leak}, svg_path={res13.get('svg_audit', {}).get('path')}")
            except Exception as exc:
                results["t13_no_host_leak_and_parity"] = False
                errors.append(f"t13 exc: {exc}")

        passed = sum(1 for v in results.values() if v)
        total = len(results)
        CompactStdoutEmitter.emit(
            {
                "ok": passed == total,
                "command": "selftest",
                "passed": passed,
                "total": total,
                "tests": results,
                "errors": errors[:5],
            }
        )
        return 0 if passed == total else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Clean-room scientific diagram arrow correction & relayout workbench.")
    ap.add_argument("--selftest", action="store_true", help="Run isolated 13-case self-test suite.")
    sub = ap.add_subparsers(dest="subcommand")

    p_scan = sub.add_parser("scan-topology", help="Inspect case, resources, palette, and generate dual-anchor brief + guide.")
    p_scan.add_argument("--case", default="/input/case.json")
    p_scan.add_argument("--work", default="/app/work")
    p_scan.add_argument("--orientation", default="auto", choices=["auto", "portrait", "landscape", "preserve"])

    p_build = sub.add_parser("build-layout", help="Deterministic Path B1 orthogonal layered relayout renderer.")
    p_build.add_argument("--case", default="/input/case.json")
    p_build.add_argument("--work", default="/app/work")
    p_build.add_argument("--out", default="/app/output")
    p_build.add_argument("--orientation", default="auto", choices=["auto", "portrait", "landscape", "preserve"])
    p_build.add_argument("--out-png", default="")
    p_build.add_argument("--out-svg", default="")

    p_norm = sub.add_parser("normalize-image", help="Normalize Path A image to 300-DPI white RGB with clip safety.")
    p_norm.add_argument("--in", dest="in_path", required=True)
    p_norm.add_argument("--out", dest="out_path", required=True)
    p_norm.add_argument("--expected-orientation", default="auto", choices=["auto", "portrait", "landscape", "preserve"])
    p_norm.add_argument("--case", default="")

    p_patch = sub.add_parser("patch-corridor", help="Path B2 in-place localized corridor arrow patch with pixel lock.")
    p_patch.add_argument("--image", required=True)
    p_patch.add_argument("--patches", required=True)
    p_patch.add_argument("--out", required=True)

    p_fin = sub.add_parser("finalize-audit", help="Stage-2 non-blocking audit, changes.md completion, and result.json.")
    p_fin.add_argument("--case", default="/input/case.json")
    p_fin.add_argument("--work", default="/app/work")
    p_fin.add_argument("--out", default="/app/output")
    p_fin.add_argument("--expected-orientation", default="auto", choices=["auto", "portrait", "landscape", "preserve"])
    p_fin.add_argument("--rendering-mode", default="orthogonal_relayout")

    p_safe = sub.add_parser("safe-run", help="End-to-end deterministic pipeline with 3-state graceful exit.")
    p_safe.add_argument("--case", default="/input/case.json")
    p_safe.add_argument("--work", default="/app/work")
    p_safe.add_argument("--out", default="/app/output")
    p_safe.add_argument("--orientation", default="auto", choices=["auto", "portrait", "landscape", "preserve"])

    return ap


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.selftest:
        return SelfTestSuite().run_all()
    if not args.subcommand:
        parser.print_help()
        return 0
    ctrl = WorkbenchController()
    dispatch = {
        "scan-topology": ctrl.cmd_scan_topology,
        "build-layout": ctrl.cmd_build_layout,
        "normalize-image": ctrl.cmd_normalize_image,
        "patch-corridor": ctrl.cmd_patch_corridor,
        "finalize-audit": ctrl.cmd_finalize_audit,
        "safe-run": ctrl.cmd_safe_run,
    }
    return dispatch[args.subcommand](args)


if __name__ == "__main__":
    raise SystemExit(main())
