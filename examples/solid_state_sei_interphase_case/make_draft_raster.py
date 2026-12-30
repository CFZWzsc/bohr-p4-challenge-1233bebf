#!/usr/bin/env python3
"""On-demand synthetic landscape draft raster generator for the LLZO SEI interphase demo."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.dont_write_bytecode = True

try:
    from PIL import Image, ImageDraw  # type: ignore
except ImportError:
    Image = None  # type: ignore
    ImageDraw = None  # type: ignore


def synthesize_draft(out_png: Path) -> None:
    if Image is None or ImageDraw is None:
        raise RuntimeError("Pillow is required to render the optional draft PNG.")
    w, h = 1120, 620
    canvas = Image.new("RGB", (w, h), (255, 255, 255))
    dr = ImageDraw.Draw(canvas)
    boxes = [
        (45, 255, 215, 345, (239, 246, 255), (29, 78, 216)),
        (285, 110, 475, 195, (245, 243, 255), (109, 40, 217)),
        (285, 395, 475, 480, (236, 254, 255), (14, 116, 144)),
        (545, 245, 745, 345, (255, 251, 235), (180, 83, 9)),
        (555, 455, 735, 535, (254, 242, 242), (185, 28, 28)),
        (825, 145, 1020, 235, (248, 250, 252), (51, 65, 85)),
        (825, 375, 1045, 465, (236, 253, 245), (4, 120, 87)),
    ]
    for x0, y0, x1, y1, fill, stroke in boxes:
        dr.rounded_rectangle([x0, y0, x1, y1], radius=12, fill=fill, outline=stroke, width=3)
    # Intentionally defective draft connectors (reversed R3/R4, missing tip R7)
    dr.line([(475, 165), (545, 275)], fill=(30, 41, 59), width=3)
    dr.polygon([(475, 165), (489, 174), (478, 184)], fill=(30, 41, 59))
    dr.line([(475, 430), (545, 315)], fill=(30, 41, 59), width=3)
    dr.polygon([(475, 430), (489, 421), (478, 411)], fill=(30, 41, 59))
    dr.line([(745, 280), (825, 195)], fill=(30, 41, 59), width=3)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png, format="PNG", dpi=(300, 300))


def main() -> int:
    ap = argparse.ArgumentParser(description="Render draft landscape PNG into an isolated scratch folder.")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    synthesize_draft(args.out)
    print(f"Wrote synthetic draft PNG: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
