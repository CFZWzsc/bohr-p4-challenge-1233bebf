# Orthogonal Hanan A* Routing, Arrow Grammars, and Visual Quality Assurance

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

## 2. Cycle-Safe Layering, Multi-Port Dispersion, and Hanan Grid A*

1. **Feedback-Safe Ranking**: Role weights keep `input`/`source` vertices at rank `0` and `output`/`product` vertices at the terminal rank; DFS back-edges and global negative feedback arcs are routed along span-sorted outer bypass gutters so the main pathway never inverts vertically.
2. **Crossing Reduction**: Four bidirectional barycenter passes paired with adjacent-node transposition sweeps minimize inter-layer crossings.
3. **Converging Hub Port Separation**: Every node face (`top`/`bottom`/`left`/`right`) sorts incident connectors by their opposite transverse coordinates and allocates distinct anchor slots across `[18%, 82%]`, preventing merged arrows at hubs (`in_degree >= 2`).
4. **Obstacle-Inflated Hanan A***: Any orthogonal track intersecting a non-endpoint box triggers `HananGridAStar.find_path` over obstacle-inflated grid rails with a `+24 px` bend penalty and soft track-sharing cost, guaranteeing `edge_box_collisions == 0`.
5. **2D AABB Label Repulsion**: Edge captions are scored along longest clear segments, separated across 24 pairwise repulsion sweeps, and backed by a deterministic spiral free-slot fallback (`label_overlaps == 0`).

## 3. WCAG 2.1 Contrast, Zero-Tofu Typography, and Corridor Pixel Lock

- **WCAG >= 4.5:1**: `ColorGuard.repair_contrast` enforces W3C relative luminance contrast `>= 4.5:1` on every card label, border, accent strip, and connector color—even when hostile low-contrast overrides arrive via `style.json`.
- **Zero-Tofu Sub/Superscripts**: `figure.svg` retains exact Unicode `<text>` (`Li₇La₃Zr₂O₁₂`, `Fe-N₄`, `NH₃`, `ΔG`, `Li⁺`, `α-Fe₂O₃`); `RasterStudio` splits Unicode sub/superscripts into scaled baseline-shifted runs across paired Latin + CJK fonts so zero missing-glyph boxes (`□`) appear on Linux or Windows containers.
- **Native Imggen Normalization & Corridor Lock**: `normalize` flattens RGBA onto `#FFFFFF`, writes `300 DPI`, and pads clipped borders (`+28 px`); `patch-corridor` composites exclusively inside `erase_rect` masks (`outside_corridor_changed_pixels == 0`, `MAE == 0.0`, `SSIM == 1.0`).
