#!/usr/bin/env python3
"""Unified Turn-1 Deterministic Harbor-Strict CLI for scientific pathway arrow correction & relayout."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

sys.dont_write_bytecode = True
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from pathway_forge.canvas_engine import LocalizedPatchEngine, RasterSanitizer  # noqa: E402
from pathway_forge.input_discovery import TopologyIngestor  # noqa: E402
from pathway_forge.pipeline_runner import ForgeOrchestrator  # noqa: E402
from pathway_forge.schema_types import PathHygiene  # noqa: E402
from pathway_forge.selftest_runner import run_all_selftests  # noqa: E402

SUBCOMMANDS = frozenset({"run-all", "finalize", "normalize", "patch-corridor", "selftest"})


def _emit(payload: dict[str, Any]) -> None:
    text = PathHygiene.redact_host_paths(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    print(text)


def _resolve_dirs(work_arg: Path | None, out_arg: Path | None) -> tuple[Path, Path]:
    _, def_work, def_out = TopologyIngestor.resolve_sandbox_paths()
    work_dir = def_work if work_arg is None else work_arg
    out_dir = def_out if out_arg is None else out_arg
    in_local_sandbox = def_work.resolve() != Path("/app/work").resolve() and not Path("/input").is_dir()
    if in_local_sandbox and str(work_dir).replace("\\", "/") == "/app/work":
        work_dir = def_work
    if in_local_sandbox and str(out_dir).replace("\\", "/") == "/app/output":
        out_dir = def_out
    return work_dir, out_dir


def _handle_run_all(args: argparse.Namespace) -> int:
    work_dir, out_dir = _resolve_dirs(args.work, args.out)
    res = ForgeOrchestrator.run_all(
        case_arg=args.case,
        input_arg=args.input,
        work_dir=work_dir,
        out_dir=out_dir,
        orientation=args.orientation,
    )
    _emit(res)
    return 0


def _handle_finalize(args: argparse.Namespace) -> int:
    work_dir, out_dir = _resolve_dirs(args.work, args.out)
    res = ForgeOrchestrator.finalize(
        case_arg=args.case,
        input_arg=args.input,
        work_dir=work_dir,
        out_dir=out_dir,
        overlay_path=args.overlay,
        expected_orientation=args.expected_orientation,
        rendering_mode=args.rendering_mode,
        autofix=bool(args.autofix),
    )
    _emit(res)
    return 0


def _handle_normalize(args: argparse.Namespace) -> int:
    res = RasterSanitizer.normalize(
        args.raw,
        args.out,
        expected_orientation=args.expected_orientation,
        dpi=args.dpi,
        auto_pad=True,
    )
    _emit(res)
    return 0


def _handle_patch(args: argparse.Namespace) -> int:
    plan, err = PathHygiene.read_json_safe(args.plan)
    if err or not isinstance(plan, dict):
        _emit({"ok": False, "error": f"invalid_corridor_plan:{err}"})
        return 0
    res = LocalizedPatchEngine.apply(args.base, plan, args.out, dpi=args.dpi)
    _emit(res)
    return 0


def _handle_selftest(_args: argparse.Namespace) -> int:
    rep = run_all_selftests()
    _emit(rep)
    return 0 if rep["ok"] else 1


def _build_parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="Pathway Forge — Turn-1 Deterministic Scientific Diagram Relayout CLI")
    sub = root.add_subparsers(dest="command")

    p_run = sub.add_parser("run-all", help="Turn-1 standalone complete build (auto-discovers all 4 input topologies)")
    p_run.add_argument("--case", type=Path, default=None)
    p_run.add_argument("--input", type=Path, default=None)
    p_run.add_argument("--work", type=Path, default=None)
    p_run.add_argument("--out", type=Path, default=None)
    p_run.add_argument("--orientation", choices=["portrait", "landscape", "preserve"], default=None)

    p_fin = sub.add_parser("finalize", help="Turn-4 non-destructive overlay merge & verification")
    p_fin.add_argument("--case", type=Path, default=None)
    p_fin.add_argument("--input", type=Path, default=None)
    p_fin.add_argument("--work", type=Path, default=None)
    p_fin.add_argument("--out", type=Path, default=None)
    p_fin.add_argument("--overlay", type=Path, default=None)
    p_fin.add_argument("--expected-orientation", choices=["portrait", "landscape", "preserve"], default=None)
    p_fin.add_argument("--rendering-mode", default=None)
    p_fin.add_argument("--autofix", action="store_true", default=True)

    p_norm = sub.add_parser("normalize", help="Normalize Path-A candidate raster to 300 DPI white RGB")
    p_norm.add_argument("--raw", type=Path, required=True)
    p_norm.add_argument("--out", type=Path, required=True)
    p_norm.add_argument("--expected-orientation", choices=["portrait", "landscape"], default=None)
    p_norm.add_argument("--dpi", type=int, default=300)

    p_pat = sub.add_parser("patch-corridor", help="Apply bit-exact pixel-locked localized corridor arrow repair")
    p_pat.add_argument("--base", type=Path, required=True)
    p_pat.add_argument("--plan", type=Path, required=True)
    p_pat.add_argument("--out", type=Path, required=True)
    p_pat.add_argument("--dpi", type=int, default=300)

    sub.add_parser("selftest", help="Run all 23 offline adversarial verification tests")
    return root


def _handle_fallback_flags(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--case", type=Path, default=None)
    ap.add_argument("--input", type=Path, default=None)
    ap.add_argument("--output", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--work", type=Path, default=None)
    ap.add_argument("--orientation", default=None)
    ns, _ = ap.parse_known_args(argv)
    if ns.selftest:
        return _handle_selftest(ns)

    raw_out = ns.out or (ns.output.parent if (ns.output and ns.output.suffix == ".json") else ns.output)
    work_dir, out_dir = _resolve_dirs(ns.work, raw_out)
    res = ForgeOrchestrator.run_all(
        case_arg=ns.case,
        input_arg=ns.input,
        work_dir=work_dir,
        out_dir=out_dir,
        orientation=ns.orientation,
    )
    if ns.output and ns.output.suffix == ".json" and (out_dir / "result.json").is_file() and ns.output.resolve() != (out_dir / "result.json").resolve():
        ns.output.parent.mkdir(parents=True, exist_ok=True)
        ns.output.write_bytes((out_dir / "result.json").read_bytes())
    _emit(res)
    return 0


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if not raw_argv or raw_argv[0] not in SUBCOMMANDS:
        return _handle_fallback_flags(raw_argv)

    parser = _build_parser()
    args = parser.parse_args(raw_argv)
    dispatch = {
        "run-all": _handle_run_all,
        "finalize": _handle_finalize,
        "normalize": _handle_normalize,
        "patch-corridor": _handle_patch,
        "selftest": _handle_selftest,
    }
    handler = dispatch.get(args.command)
    if handler is None:
        return _handle_fallback_flags(raw_argv)
    return handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
