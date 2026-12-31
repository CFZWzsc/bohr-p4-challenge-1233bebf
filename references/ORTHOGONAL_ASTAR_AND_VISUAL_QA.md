# Orthogonal Hanan A* Fallback, Arrow Grammars, and Visual Quality Assurance

## 1. Five Arrow Tip Grammars & Three Line Patterns

| Semantic Class | Tip (`head_style`) | Line (`line_pattern`) | Hex Color | Clearance / Geometry Note |
|---|---|---|---|---|
| Activation / Flow | `triangle` | `solid` | `#1E293B` | Solid filled triangle aligned to final segment vector |
| Inhibition / Block | `bar` | `solid` | `#B91C1C` | Perpendicular T-bar set back `5.5 px` from target border |
| Indirect / Bypass | `triangle` | `dashed` | `#475569` | Dash pattern `9,6` + filled triangle |
| Weak Coupling | `triangle` | `dotted` | `#475569` | Dot pattern `3,5` + filled triangle |
| Bidirectional / Reversible | `double` | `solid` | `#0F766E` | Dual opposing triangles with `2.2 px` endpoint clearance |
| Catalysis / Modulation | `diamond` | `solid` | `#6D28D9` | Four-vertex filled diamond at target port |
| Symmetric Binding | `none` | `solid` | `#334155` | Undirected clean connector without arrowheads |

## 2. Role-Aware Ranking, Stage-Header Clearance, and Hanan Grid A*

1. **Output-Feedback & Regulator-Side Anchoring**: Terminal `output`/`product` vertices remain strictly at the bottom (or rightmost) rank; outgoing feedback arcs from outputs route cleanly along span-sorted outer bypass gutters; source-less `regulator`/`inhibitor` vertices anchor adjacent to their regulated hub so stage swimlanes stay intact and horizontal T-bar inhibitions remain crisp.
2. **Crossing Reduction & Hub Port Separation**: Four bidirectional barycenter passes plus adjacent transpositions minimize edge crossings; incident connectors on each node face spread evenly across `[18%, 82%]`, keeping converging hubs (`in_degree >= 2`) clearly separated.
3. **Obstacle-Inflated Hanan A* & Stage Header Guard**: Blocked orthogonal channels route through `HananGridAStar.find_path` (`edge_box_collisions == 0`), stage-band titles test left/right/center clearance against every routed segment (`stage_header_collisions == 0`), and 24-sweep 2D AABB repulsion + spiral relocation eliminate label collisions (`label_overlaps == 0`).

## 3. WCAG 2.1 Contrast, Zero-Tofu Typography, and Native Canvas Preservation

- **WCAG >= 4.5:1**: `ColorGuard.repair_contrast` enforces W3C relative luminance contrast `>= 4.5:1` across all cards, borders, and connectors even under low-contrast `style.json` overrides.
- **Zero-Tofu Sub/Superscripts**: `figure.svg` preserves exact Unicode `<text>` (`Li₇La₃Zr₂O₁₂`, `Fe-N₄`, `MoS₂`, `NH₃`, `ΔG`, `Li⁺`); `RasterStudio` splits sub/superscript runs across paired Latin + CJK fonts (including legend captions) so zero missing-glyph boxes appear.
- **Native Canvas & Corridor Lock**: `finalize` preserves `/app/work/c123_native_canvas.png` produced by native image tools, flattens alpha onto `#FFFFFF`, writes `300 DPI`, and pads clipped edges (`+28 px`); `patch-corridor` locks every pixel outside `erase_rect` (`MAE == 0.0`, `SSIM == 1.0`).
