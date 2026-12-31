"""Role-aware cycle-safe layering, multi-port dispersion, Hanan-grid A* orthogonal routing, and 2D AABB label solver."""

from __future__ import annotations

from collections import defaultdict
import heapq
import math
from typing import Any, NamedTuple

from .schema_types import (
    ColorGuard,
    ConnectorRecord,
    DiagramWorkspace,
    FlowAxis,
    RectBox,
    TipKind,
    TypoCodec,
    Vec2,
    VertexRecord,
)


class PlacedCard(NamedTuple):
    vid: str
    label: str
    role: str
    stage: str
    rank: int
    order: int
    box: RectBox
    lines: tuple[str, ...]
    fill_hex: str
    accent_hex: str
    border_hex: str
    text_hex: str
    wcag_ratio: float


class RoutedConnector(NamedTuple):
    cid: str
    src: str
    dst: str
    tip: TipKind
    stroke_hex: str
    wcag_ratio: float
    dash_name: str
    symmetric: bool
    points: tuple[Vec2, ...]
    caption: str
    caption_box: RectBox | None
    caption_lines: tuple[str, ...]
    used_astar: bool
    is_feedback: bool


class StageBand(NamedTuple):
    name: str
    box: RectBox
    fill_hex: str
    border_hex: str
    header_align: str = "left"
    header_box: RectBox = RectBox(0.0, 0.0, 0.0, 0.0)


class SceneBlueprint:
    __slots__ = (
        "title",
        "title_lines",
        "axis",
        "width",
        "height",
        "header_bottom",
        "legend_top",
        "cards",
        "card_by_id",
        "routes",
        "bands",
        "metrics",
    )

    def __init__(self) -> None:
        self.title = ""
        self.title_lines: list[str] = []
        self.axis = FlowAxis.PORTRAIT
        self.width = 1000
        self.height = 1280
        self.header_bottom = 96.0
        self.legend_top = 1180.0
        self.cards: list[PlacedCard] = []
        self.card_by_id: dict[str, PlacedCard] = {}
        self.routes: list[RoutedConnector] = []
        self.bands: list[StageBand] = []
        self.metrics: dict[str, Any] = {}


class HananGridAStar:
    """Obstacle-inflated Hanan grid A* orthogonal router with bend penalty and track-sharing cost."""

    @staticmethod
    def _unique_sorted(coords: list[float], tol: float = 2.0) -> list[float]:
        out: list[float] = []
        for c in sorted(coords):
            if not out or abs(c - out[-1]) >= tol:
                out.append(c)
        return out

    @classmethod
    def find_path(
        cls,
        start: Vec2,
        goal: Vec2,
        start_stub: Vec2,
        goal_stub: Vec2,
        obstacles: list[RectBox],
        bounds: RectBox,
        occupied_segments: list[tuple[Vec2, Vec2]] | None = None,
        clearance: float = 10.0,
    ) -> list[Vec2]:
        inflated = [ob.pad(clearance) for ob in obstacles]
        xs = [bounds.x0, bounds.x1, start.x, goal.x, start_stub.x, goal_stub.x]
        ys = [bounds.y0, bounds.y1, start.y, goal.y, start_stub.y, goal_stub.y]
        for box in inflated:
            xs.extend((box.x0 - 2.0, box.x1 + 2.0))
            ys.extend((box.y0 - 2.0, box.y1 + 2.0))

        # Add mid-corridor coordinates between adjacent boxes for balanced tracks
        base_x = cls._unique_sorted([max(bounds.x0, min(bounds.x1, x)) for x in xs], tol=4.0)
        base_y = cls._unique_sorted([max(bounds.y0, min(bounds.y1, y)) for y in ys], tol=4.0)
        mid_x = [0.5 * (base_x[i] + base_x[i + 1]) for i in range(len(base_x) - 1) if base_x[i + 1] - base_x[i] > 28.0]
        mid_y = [0.5 * (base_y[i] + base_y[i + 1]) for i in range(len(base_y) - 1) if base_y[i + 1] - base_y[i] > 28.0]

        gx = cls._unique_sorted(base_x + mid_x, tol=3.0)
        gy = cls._unique_sorted(base_y + mid_y, tol=3.0)

        def snap_idx(val: float, grid: list[float]) -> int:
            best_i, best_d = 0, 1e12
            for idx, gv in enumerate(grid):
                d = abs(gv - val)
                if d < best_d:
                    best_i, best_d = idx, d
            return best_i

        s_ix, s_iy = snap_idx(start_stub.x, gx), snap_idx(start_stub.y, gy)
        t_ix, t_iy = snap_idx(goal_stub.x, gx), snap_idx(goal_stub.y, gy)

        occ = occupied_segments or []

        def segment_blocked(ax: float, ay: float, bx: float, by: float) -> bool:
            p0, p1 = Vec2(ax, ay), Vec2(bx, by)
            for box in inflated:
                if box.ortho_segment_crosses(p0, p1, inset=0.5):
                    return True
            return False

        def overlap_cost(ax: float, ay: float, bx: float, by: float) -> float:
            cost = 0.0
            for u, v in occ:
                if abs(ax - bx) < 1e-3 and abs(u.x - v.x) < 1e-3 and abs(ax - u.x) < 6.0:
                    lo, hi = max(min(ay, by), min(u.y, v.y)), min(max(ay, by), max(u.y, v.y))
                    if hi > lo + 2.0:
                        cost += (hi - lo) * 0.45
                elif abs(ay - by) < 1e-3 and abs(u.y - v.y) < 1e-3 and abs(ay - u.y) < 6.0:
                    lo, hi = max(min(ax, bx), min(u.x, v.x)), min(max(ax, bx), max(u.x, v.x))
                    if hi > lo + 2.0:
                        cost += (hi - lo) * 0.45
            return cost

        # State: (ix, iy, dir_code) where dir_code 0=none, 1=horiz, 2=vert
        pq: list[tuple[float, float, int, int, int]] = []
        heapq.heappush(pq, (0.0, 0.0, s_ix, s_iy, 0))
        g_best: dict[tuple[int, int, int], float] = {(s_ix, s_iy, 0): 0.0}
        parent: dict[tuple[int, int, int], tuple[int, int, int] | None] = {(s_ix, s_iy, 0): None}

        goal_state: tuple[int, int, int] | None = None
        nx, ny = len(gx), len(gy)
        tx, ty = gx[t_ix], gy[t_iy]
        expansions = 0

        while pq and expansions < 16000:
            _, cur_g, ix, iy, dcode = heapq.heappop(pq)
            state = (ix, iy, dcode)
            if cur_g > g_best.get(state, 1e15) + 1e-6:
                continue
            if ix == t_ix and iy == t_iy:
                goal_state = state
                break
            expansions += 1
            cx, cy = gx[ix], gy[iy]

            for dx, dy, ndir in ((1, 0, 1), (-1, 0, 1), (0, 1, 2), (0, -1, 2)):
                nix, niy = ix + dx, iy + dy
                if not (0 <= nix < nx and 0 <= niy < ny):
                    continue
                nxv, nyv = gx[nix], gy[niy]
                if segment_blocked(cx, cy, nxv, nyv):
                    continue
                step_len = abs(nxv - cx) + abs(nyv - cy)
                bend = 24.0 if (dcode != 0 and dcode != ndir) else 0.0
                ng = cur_g + step_len + bend + overlap_cost(cx, cy, nxv, nyv)
                nstate = (nix, niy, ndir)
                if ng + 1e-6 < g_best.get(nstate, 1e15):
                    g_best[nstate] = ng
                    parent[nstate] = state
                    h_est = abs(tx - nxv) + abs(ty - nyv)
                    heapq.heappush(pq, (ng + h_est, ng, nix, niy, ndir))

        if goal_state is None:
            # Perimeter escape guaranteed outside all obstacle boxes
            rail_x = bounds.x1 - 4.0 if (start.x + goal.x) >= (bounds.x0 + bounds.x1) else bounds.x0 + 4.0
            return cls.simplify([start, start_stub, Vec2(rail_x, start_stub.y), Vec2(rail_x, goal_stub.y), goal_stub, goal])

        grid_pts: list[Vec2] = []
        cursor: tuple[int, int, int] | None = goal_state
        while cursor is not None:
            grid_pts.append(Vec2(gx[cursor[0]], gy[cursor[1]]))
            cursor = parent.get(cursor)
        grid_pts.reverse()

        full = [start, start_stub] + grid_pts + [goal_stub, goal]
        return cls.simplify(full)

    @staticmethod
    def simplify(pts: list[Vec2]) -> list[Vec2]:
        dedup: list[Vec2] = []
        for p in pts:
            if not dedup or p.dist(dedup[-1]) > 0.5:
                dedup.append(p)
        if len(dedup) <= 2:
            return dedup
        clean: list[Vec2] = [dedup[0]]
        for i in range(1, len(dedup) - 1):
            a, b, c = clean[-1], dedup[i], dedup[i + 1]
            same_x = abs(a.x - b.x) < 0.8 and abs(b.x - c.x) < 0.8
            same_y = abs(a.y - b.y) < 0.8 and abs(b.y - c.y) < 0.8
            if not (same_x or same_y):
                clean.append(b)
        clean.append(dedup[-1])
        return clean


class HananOrthogonalSolver:
    """Complete Sugiyama + Hanan A* orthogonal layout and 2D AABB label placement engine."""

    STAGE_PALETTE: tuple[tuple[str, str], ...] = (
        ("#F8FAFC", "#CBD5E1"),
        ("#F0F9FF", "#BAE6FD"),
        ("#F0FDF4", "#BBF7D0"),
        ("#FEFCE8", "#FDE68A"),
        ("#FAF5FF", "#E9D5FF"),
    )

    @staticmethod
    def _classify_back_edges(vertices: list[VertexRecord], connectors: list[ConnectorRecord]) -> set[str]:
        role_weight = {"input": 0, "source": 0, "catalyst": 1, "interphase": 2, "hub": 2, "process": 2, "intermediate": 2, "regulator": 2, "output": 4, "product": 4}
        v_role = {v.vid: role_weight.get(v.role, 2) for v in vertices}
        back_ids: set[str] = set()
        adj: dict[str, list[ConnectorRecord]] = defaultdict(list)

        for c in connectors:
            if c.src == c.dst:
                back_ids.add(c.cid)
                continue
            # Explicit feedback from output/regulator back to upstream nodes is always routed as feedback
            if (v_role.get(c.src, 2) >= 3 and v_role.get(c.dst, 2) == 0) or (
                v_role.get(c.src, 2) >= 4 and v_role.get(c.dst, 2) < 4
            ):
                back_ids.add(c.cid)
                continue
            adj[c.src].append(c)

        state: dict[str, int] = {}
        order = sorted([v.vid for v in vertices], key=lambda vid: (v_role.get(vid, 2), vid))

        def visit(u: str) -> None:
            state[u] = 1
            for c in adj.get(u, []):
                if c.cid in back_ids:
                    continue
                st = state.get(c.dst, 0)
                if st == 1:
                    back_ids.add(c.cid)
                elif st == 0:
                    visit(c.dst)
            state[u] = 2

        for vid in order:
            if state.get(vid, 0) == 0:
                visit(vid)
        return back_ids

    @classmethod
    def _assign_ranks(cls, vertices: list[VertexRecord], connectors: list[ConnectorRecord], back_ids: set[str]) -> dict[str, int]:
        vids = [v.vid for v in vertices]
        v_by_id = {v.vid: v for v in vertices}
        fwd_in: dict[str, list[str]] = defaultdict(list)
        fwd_out: dict[str, list[str]] = defaultdict(list)
        for c in connectors:
            if c.cid in back_ids or c.src == c.dst:
                continue
            fwd_out[c.src].append(c.dst)
            fwd_in[c.dst].append(c.src)

        rank: dict[str, int] = {vid: 0 for vid in vids}
        # Bellman-Ford longest path on DAG
        for _ in range(len(vids) + 1):
            changed = False
            for c in connectors:
                if c.cid in back_ids or c.src == c.dst:
                    continue
                if rank[c.dst] < rank[c.src] + 1:
                    rank[c.dst] = rank[c.src] + 1
                    changed = True
            if not changed:
                break

        # Role anchoring: keep inputs at 0, outputs at terminal rank, and side regulators alongside their target hub
        max_r = max(rank.values(), default=0)
        for vid in vids:
            r_name = v_by_id[vid].role
            if r_name in {"input", "source"} and not fwd_in.get(vid):
                rank[vid] = 0
            elif r_name in {"output", "product"} and not fwd_out.get(vid) and max_r > 0:
                rank[vid] = max_r
            elif r_name in {"regulator", "inhibitor"} and not fwd_in.get(vid) and fwd_out.get(vid):
                tgt_ranks = [rank[t] for t in fwd_out[vid] if t in rank]
                if tgt_ranks:
                    rank[vid] = min(tgt_ranks)

        # Compact empty gaps
        used = sorted(set(rank.values()))
        remap = {old: idx for idx, old in enumerate(used)}
        return {vid: remap[r] for vid, r in rank.items()}

    @staticmethod
    def _reduce_crossings(layers: list[list[str]], connectors: list[ConnectorRecord], back_ids: set[str]) -> list[list[str]]:
        if len(layers) <= 1:
            return layers
        fwd_out: dict[str, list[str]] = defaultdict(list)
        fwd_in: dict[str, list[str]] = defaultdict(list)
        for c in connectors:
            if c.cid in back_ids or c.src == c.dst:
                continue
            fwd_out[c.src].append(c.dst)
            fwd_in[c.dst].append(c.src)

        cur = [list(row) for row in layers]

        def pair_crossings(top_row: list[str], bot_row: list[str]) -> int:
            top_pos = {u: i for i, u in enumerate(top_row)}
            bot_pos = {v: i for i, v in enumerate(bot_row)}
            pairs: list[tuple[int, int]] = []
            for u in top_row:
                for v in fwd_out.get(u, []):
                    if v in bot_pos:
                        pairs.append((top_pos[u], bot_pos[v]))
            cross = 0
            for i in range(len(pairs)):
                a0, b0 = pairs[i]
                for j in range(i + 1, len(pairs)):
                    a1, b1 = pairs[j]
                    if (a0 - a1) * (b0 - b1) < 0:
                        cross += 1
            return cross

        for sweep in range(4):
            # Forward barycenter
            for li in range(1, len(cur)):
                prev_pos = {u: idx for idx, u in enumerate(cur[li - 1])}
                scored = []
                for idx, v in enumerate(cur[li]):
                    nbrs = [prev_pos[u] for u in fwd_in.get(v, []) if u in prev_pos]
                    key = sum(nbrs) / len(nbrs) if nbrs else float(idx)
                    scored.append((key, idx, v))
                scored.sort()
                cur[li] = [t[2] for t in scored]
            # Backward barycenter
            for li in range(len(cur) - 2, -1, -1):
                next_pos = {v: idx for idx, v in enumerate(cur[li + 1])}
                scored = []
                for idx, u in enumerate(cur[li]):
                    nbrs = [next_pos[v] for v in fwd_out.get(u, []) if v in next_pos]
                    key = sum(nbrs) / len(nbrs) if nbrs else float(idx)
                    scored.append((key, idx, u))
                scored.sort()
                cur[li] = [t[2] for t in scored]
            # Adjacent swap polish
            for li in range(len(cur)):
                row = cur[li]
                for i in range(len(row) - 1):
                    before = (pair_crossings(cur[li - 1], row) if li > 0 else 0) + (pair_crossings(row, cur[li + 1]) if li + 1 < len(cur) else 0)
                    row[i], row[i + 1] = row[i + 1], row[i]
                    after = (pair_crossings(cur[li - 1], row) if li > 0 else 0) + (pair_crossings(row, cur[li + 1]) if li + 1 < len(cur) else 0)
                    if after > before:
                        row[i], row[i + 1] = row[i + 1], row[i]
            _ = sweep
        return cur

    @staticmethod
    def _segments_intersect(a0: Vec2, a1: Vec2, b0: Vec2, b1: Vec2) -> bool:
        # Strict interior orthogonal crossing test (ignores shared endpoints)
        if a0.dist(b0) < 2.0 or a0.dist(b1) < 2.0 or a1.dist(b0) < 2.0 or a1.dist(b1) < 2.0:
            return False
        a_vert = abs(a0.x - a1.x) < 1.0
        b_vert = abs(b0.x - b1.x) < 1.0
        if a_vert == b_vert:
            return False
        v0, v1, h0, h1 = (a0, a1, b0, b1) if a_vert else (b0, b1, a0, a1)
        vx = v0.x
        hy = h0.y
        return (min(h0.x, h1.x) + 2.0 < vx < max(h0.x, h1.x) - 2.0) and (min(v0.y, v1.y) + 2.0 < hy < max(v0.y, v1.y) - 2.0)

    @classmethod
    def _solve_caption_boxes(
        cls,
        raw_routes: list[dict[str, Any]],
        card_boxes: list[RectBox],
        canvas_bounds: RectBox,
    ) -> list[RectBox | None]:
        placed: list[RectBox] = []
        result: list[RectBox | None] = [None] * len(raw_routes)

        # Gather all route segments for soft avoidance
        all_segs: list[tuple[Vec2, Vec2]] = []
        for rr in raw_routes:
            pts = rr["points"]
            for i in range(len(pts) - 1):
                all_segs.append((pts[i], pts[i + 1]))

        for idx, rr in enumerate(raw_routes):
            cap = rr["caption"]
            if not cap:
                continue
            lines = rr["caption_lines"]
            max_em = max(TypoCodec.visual_width_em(ln) for ln in lines)
            w = max(56.0, max_em * 13.5 + 18.0)
            h = max(24.0, len(lines) * 17.0 + 10.0)
            pts: list[Vec2] = rr["points"]

            # Generate candidates along longest clear segment and all inner segments
            segs = sorted(
                [(pts[i], pts[i + 1], pts[i].dist(pts[i + 1])) for i in range(len(pts) - 1)],
                key=lambda item: item[2],
                reverse=True,
            )
            cands: list[RectBox] = []
            for p0, p1, slen in segs[:3]:
                if slen < 18.0:
                    continue
                is_vert = abs(p0.x - p1.x) < 1.0
                for frac in (0.5, 0.35, 0.65):
                    mx = p0.x + (p1.x - p0.x) * frac
                    my = p0.y + (p1.y - p0.y) * frac
                    offsets = ((0.0, 0.0), (w * 0.58 + 8.0, 0.0), (-(w * 0.58 + 8.0), 0.0)) if is_vert else ((0.0, 0.0), (0.0, -(h * 0.65 + 6.0)), (0.0, h * 0.65 + 6.0))
                    for ox, oy in offsets:
                        cx = max(canvas_bounds.x0 + w * 0.5, min(canvas_bounds.x1 - w * 0.5, mx + ox))
                        cy = max(canvas_bounds.y0 + h * 0.5, min(canvas_bounds.y1 - h * 0.5, my + oy))
                        cands.append(RectBox(cx - w * 0.5, cy - h * 0.5, cx + w * 0.5, cy + h * 0.5))

            if not cands:
                mid = pts[len(pts) // 2]
                cands.append(RectBox(mid.x - w * 0.5, mid.y - h * 0.5, mid.x + w * 0.5, mid.y + h * 0.5))

            best_box = cands[0]
            best_score = 1e12
            for cb in cands:
                score = 0.0
                for nb in card_boxes:
                    if cb.overlaps(nb, gap=4.0):
                        score += 1000.0
                for pb in placed:
                    if cb.overlaps(pb, gap=4.0):
                        score += 800.0
                # Mild preference for proximity to own segment center
                own_mid = segs[0][0] if segs else pts[0]
                own_mid2 = segs[0][1] if segs else pts[-1]
                score += cb.center.dist(Vec2(0.5 * (own_mid.x + own_mid2.x), 0.5 * (own_mid.y + own_mid2.y))) * 0.05
                if score < best_score:
                    best_score = score
                    best_box = cb
            result[idx] = best_box
            placed.append(best_box)

        # Iterative 2D AABB repulsion (24 sweeps) eliminating residual label-label & label-node overlaps
        active_indices = [i for i, b in enumerate(result) if b is not None]
        for _ in range(24):
            moved = False
            for ai_pos in range(len(active_indices)):
                i = active_indices[ai_pos]
                bi = result[i]
                assert bi is not None
                for aj_pos in range(ai_pos + 1, len(active_indices)):
                    j = active_indices[aj_pos]
                    bj = result[j]
                    assert bj is not None
                    if bi.overlaps(bj, gap=4.0):
                        ox = min(bi.x1, bj.x1) - max(bi.x0, bj.x0) + 6.0
                        oy = min(bi.y1, bj.y1) - max(bi.y0, bj.y0) + 6.0
                        if oy <= ox:
                            sgn = -1.0 if bi.center.y <= bj.center.y else 1.0
                            shift = oy * 0.55
                            bi = RectBox(bi.x0, bi.y0 + sgn * shift, bi.x1, bi.y1 + sgn * shift)
                            bj = RectBox(bj.x0, bj.y0 - sgn * shift, bj.x1, bj.y1 - sgn * shift)
                        else:
                            sgn = -1.0 if bi.center.x <= bj.center.x else 1.0
                            shift = ox * 0.55
                            bi = RectBox(bi.x0 + sgn * shift, bi.y0, bi.x1 + sgn * shift, bi.y1)
                            bj = RectBox(bj.x0 - sgn * shift, bj.y0, bj.x1 - sgn * shift, bj.y1)
                        result[i], result[j] = bi, bj
                        moved = True
                # Repel from card boxes
                bi = result[i]
                assert bi is not None
                for nb in card_boxes:
                    if bi.overlaps(nb, gap=3.0):
                        ox = min(bi.x1, nb.x1) - max(bi.x0, nb.x0) + 5.0
                        oy = min(bi.y1, nb.y1) - max(bi.y0, nb.y0) + 5.0
                        if oy <= ox:
                            sgn = -1.0 if bi.center.y <= nb.center.y else 1.0
                            bi = RectBox(bi.x0, bi.y0 + sgn * oy, bi.x1, bi.y1 + sgn * oy)
                        else:
                            sgn = -1.0 if bi.center.x <= nb.center.x else 1.0
                            bi = RectBox(bi.x0 + sgn * ox, bi.y0, bi.x1 + sgn * ox, bi.y1)
                        moved = True
                # Clamp inside canvas
                dx = max(0.0, canvas_bounds.x0 - bi.x0) - max(0.0, bi.x1 - canvas_bounds.x1)
                dy = max(0.0, canvas_bounds.y0 - bi.y0) - max(0.0, bi.y1 - canvas_bounds.y1)
                result[i] = RectBox(bi.x0 + dx, bi.y0 + dy, bi.x1 + dx, bi.y1 + dy)
            if not moved:
                break

        # Final deterministic spiral relocation for any stubborn overlap in dense graphs
        for idx in active_indices:
            cur = result[idx]
            assert cur is not None
            others = [result[k] for k in active_indices if k != idx and result[k] is not None]
            has_ov = any(cur.overlaps(nb, gap=2.0) for nb in card_boxes) or any(cur.overlaps(ob, gap=2.0) for ob in others if ob is not None)
            if not has_ov:
                continue
            w, h = cur.width, cur.height
            base_cx, base_cy = cur.center.x, cur.center.y
            found = False
            for rad in (22.0, 40.0, 62.0, 88.0, 118.0, 152.0):
                for ang_deg in range(0, 360, 30):
                    ang = math.radians(ang_deg)
                    nx = max(canvas_bounds.x0 + w * 0.5, min(canvas_bounds.x1 - w * 0.5, base_cx + rad * math.cos(ang)))
                    ny = max(canvas_bounds.y0 + h * 0.5, min(canvas_bounds.y1 - h * 0.5, base_cy + rad * math.sin(ang)))
                    trial = RectBox(nx - w * 0.5, ny - h * 0.5, nx + w * 0.5, ny + h * 0.5)
                    if not any(trial.overlaps(nb, gap=2.0) for nb in card_boxes) and not any(trial.overlaps(ob, gap=2.0) for ob in others if ob is not None):
                        result[idx] = trial
                        found = True
                        break
                if found:
                    break
        return result

    @classmethod
    def solve(cls, ws: DiagramWorkspace, axis_override: FlowAxis | None = None) -> SceneBlueprint:
        bp = SceneBlueprint()
        axis = axis_override if axis_override in {FlowAxis.PORTRAIT, FlowAxis.LANDSCAPE} else (
            ws.axis if ws.axis in {FlowAxis.PORTRAIT, FlowAxis.LANDSCAPE} else FlowAxis.PORTRAIT
        )
        bp.axis = axis
        bp.title = ws.title

        vertices = ws.vertices
        connectors = ws.connectors
        if not vertices:
            bp.width, bp.height = (960, 1240) if axis is FlowAxis.PORTRAIT else (1280, 900)
            bp.metrics = {
                "width": bp.width, "height": bp.height, "orientation": axis.value,
                "node_overlaps": 0, "edge_box_collisions": 0, "label_overlaps": 0,
                "edge_crossings_after": 0, "astar_escapes": 0, "min_wcag_contrast": 12.0,
                "groups_count": 0, "hub_ports": {},
            }
            return bp

        back_ids = cls._classify_back_edges(vertices, connectors)
        ranks = cls._assign_ranks(vertices, connectors, back_ids)
        max_rank = max(ranks.values(), default=0)

        layers: list[list[str]] = [[] for _ in range(max_rank + 1)]
        for v in vertices:
            layers[ranks[v.vid]].append(v.vid)
        layers = cls._reduce_crossings(layers, connectors, back_ids)

        v_by_id = {v.vid: v for v in vertices}
        style_fill = ws.style_rules.get("node_fill") if isinstance(ws.style_rules, dict) else None
        style_stroke = ws.style_rules.get("node_stroke") if isinstance(ws.style_rules, dict) else None

        # Pre-compute card dimensions with zero text truncation and parenthesis-safe wrapping
        max_em_card = 18.5 if axis is FlowAxis.PORTRAIT else 16.0
        card_dims: dict[str, tuple[float, float, tuple[str, ...]]] = {}
        for v in vertices:
            lines = tuple(TypoCodec.wrap_lines(v.label, max_em_card, max_lines=4))
            widest = max((TypoCodec.visual_width_em(ln) for ln in lines), default=6.0)
            cw = max(168.0, min(340.0, widest * 15.2 + 48.0))
            ch = max(62.0, len(lines) * 23.0 + 30.0)
            card_dims[v.vid] = (cw, ch, lines)

        # Compute outer gutter room for bypass & feedback tracks
        feedback_edges = [c for c in connectors if c.cid in back_ids or abs(ranks.get(c.dst, 0) - ranks.get(c.src, 0)) > 1]
        gutter_side = max(76.0, 56.0 + min(len(feedback_edges), 8) * 18.0)

        # Estimate title height & legend height
        legend_h = 84.0
        top_margin = 36.0
        bottom_margin = 42.0

        has_same_rank_edge = any(
            ranks.get(c.src) == ranks.get(c.dst) for c in connectors if c.src != c.dst and c.src in ranks and c.dst in ranks
        )
        card_gap_x = (92.0 if has_same_rank_edge else 58.0) if axis is FlowAxis.PORTRAIT else 96.0
        card_gap_y = 92.0 if axis is FlowAxis.PORTRAIT else 54.0

        # Compute content extents first
        if axis is FlowAxis.PORTRAIT:
            row_widths = [sum(card_dims[vid][0] for vid in row) + max(0, len(row) - 1) * card_gap_x for row in layers]
            row_heights = [max((card_dims[vid][1] for vid in row), default=68.0) for row in layers]
            content_w = max(row_widths, default=420.0)
            canvas_w = max(860.0, content_w + 2.0 * gutter_side)
            title_lines = TypoCodec.wrap_lines(ws.title, max(20.0, (canvas_w - 96.0) / 21.0), max_lines=3)
            header_h = top_margin + len(title_lines) * 30.0 + 26.0
            content_h = sum(row_heights) + max(0, len(layers) - 1) * card_gap_y
            canvas_h = header_h + content_h + 44.0 + legend_h + bottom_margin
            if canvas_h <= canvas_w + 80.0:
                deficit = (canvas_w + 120.0) - canvas_h
                gaps = max(0, len(layers) - 1)
                if gaps > 0:
                    card_gap_y += min(140.0, deficit / gaps)
                content_h = sum(row_heights) + gaps * card_gap_y
                canvas_h = max(canvas_w + 120.0, header_h + content_h + 44.0 + legend_h + bottom_margin)
            # Place cards top-to-bottom (vertically balanced inside body area with stage-header clearance)
            body_top = header_h + 38.0
            body_bot = canvas_h - bottom_margin - legend_h - 24.0
            if content_h > (body_bot - body_top):
                canvas_h += (content_h - (body_bot - body_top)) + 16.0
                body_bot = canvas_h - bottom_margin - legend_h - 24.0
            cur_y = body_top + max(0.0, 0.5 * ((body_bot - body_top) - content_h))
            for r_idx, row in enumerate(layers):
                rw = sum(card_dims[vid][0] for vid in row) + max(0, len(row) - 1) * card_gap_x
                cur_x = 0.5 * (canvas_w - rw)
                rh = row_heights[r_idx]
                for o_idx, vid in enumerate(row):
                    cw, ch, lines = card_dims[vid]
                    v = v_by_id[vid]
                    fill, acc, brd, txt, ratio = ColorGuard.card_colors(v.role, v.fill_hex or style_fill, v.stroke_hex or style_stroke)
                    cy0 = cur_y + 0.5 * (rh - ch)
                    pc = PlacedCard(vid, v.label, v.role, v.stage, r_idx, o_idx, RectBox(cur_x, cy0, cur_x + cw, cy0 + ch), lines, fill, acc, brd, txt, ratio)
                    bp.cards.append(pc)
                    bp.card_by_id[vid] = pc
                    cur_x += cw + card_gap_x
                cur_y += rh + card_gap_y
            bp.header_bottom = header_h
            bp.legend_top = canvas_h - bottom_margin - legend_h
        else:
            col_widths = [max((card_dims[vid][0] for vid in col), default=180.0) for col in layers]
            col_heights = [sum(card_dims[vid][1] for vid in col) + max(0, len(col) - 1) * card_gap_y for col in layers]
            content_w = sum(col_widths) + max(0, len(layers) - 1) * card_gap_x
            content_h = max(col_heights, default=360.0)
            canvas_w = max(1160.0, content_w + 2.0 * gutter_side)
            title_lines = TypoCodec.wrap_lines(ws.title, max(28.0, (canvas_w - 96.0) / 21.0), max_lines=2)
            header_h = top_margin + len(title_lines) * 30.0 + 26.0
            canvas_h = max(720.0, header_h + content_h + 2.0 * gutter_side * 0.55 + legend_h + bottom_margin)
            if canvas_w <= canvas_h + 120.0:
                deficit = (canvas_h + 160.0) - canvas_w
                gaps = max(0, len(layers) - 1)
                if gaps > 0:
                    card_gap_x += min(140.0, deficit / gaps)
                content_w = sum(col_widths) + gaps * card_gap_x
                canvas_w = max(canvas_h + 160.0, content_w + 2.0 * gutter_side)
            cur_x = 0.5 * (canvas_w - content_w)
            mid_y = header_h + 22.0 + 0.5 * (canvas_h - header_h - legend_h - bottom_margin - 40.0)
            for r_idx, col in enumerate(layers):
                ch_tot = col_heights[r_idx]
                cur_y = mid_y - 0.5 * ch_tot
                cw_max = col_widths[r_idx]
                for o_idx, vid in enumerate(col):
                    cw, ch, lines = card_dims[vid]
                    v = v_by_id[vid]
                    fill, acc, brd, txt, ratio = ColorGuard.card_colors(v.role, v.fill_hex or style_fill, v.stroke_hex or style_stroke)
                    cx0 = cur_x + 0.5 * (cw_max - cw)
                    pc = PlacedCard(vid, v.label, v.role, v.stage, r_idx, o_idx, RectBox(cx0, cur_y, cx0 + cw, cur_y + ch), lines, fill, acc, brd, txt, ratio)
                    bp.cards.append(pc)
                    bp.card_by_id[vid] = pc
                    cur_y += ch + card_gap_y
                cur_x += cw_max + card_gap_x
            bp.header_bottom = header_h
            bp.legend_top = canvas_h - bottom_margin - legend_h

        bp.width = int(math.ceil(canvas_w))
        bp.height = int(math.ceil(canvas_h))
        bp.title_lines = title_lines

        # Build non-overlapping stage swimlane bands when stages are declared
        stage_groups: dict[str, list[PlacedCard]] = defaultdict(list)
        for pc in bp.cards:
            if pc.stage:
                stage_groups[pc.stage].append(pc)
        band_by_vid: dict[str, StageBand] = {}
        for s_idx, (st_name, members) in enumerate(stage_groups.items()):
            sx0 = min(m.box.x0 for m in members) - 24.0
            sy0 = min(m.box.y0 for m in members) - 34.0
            sx1 = max(m.box.x1 for m in members) + 24.0
            sy1 = max(m.box.y1 for m in members) + 18.0
            cand = RectBox(max(18.0, sx0), max(bp.header_bottom + 4.0, sy0), min(bp.width - 18.0, sx1), min(bp.legend_top - 10.0, sy1))
            # Skip band if it swallows unrelated nodes from another stage
            foreign_hit = any(c.stage != st_name and cand.overlaps(c.box, gap=0.0) for c in bp.cards)
            if not foreign_hit:
                sfill, sbrd = cls.STAGE_PALETTE[s_idx % len(cls.STAGE_PALETTE)]
                hdr_w = max(48.0, TypoCodec.visual_width_em(st_name) * 12.6 + 14.0)
                hdr_box = RectBox(cand.x0 + 10.0, cand.y0 + 4.0, min(cand.x1 - 10.0, cand.x0 + 10.0 + hdr_w), cand.y0 + 24.0)
                sb = StageBand(st_name, cand, sfill, sbrd, "left", hdr_box)
                bp.bands.append(sb)
                for m in members:
                    band_by_vid[m.vid] = sb

        # Assign distinct port slots on each node face (separating parallel/antiparallel & converging hub edges)
        port_buckets: dict[tuple[str, str], list[tuple[float, str, str]]] = defaultdict(list)
        edge_faces: dict[str, tuple[str, str, bool]] = {}
        pair_counts: dict[tuple[str, str], int] = defaultdict(int)
        for c in connectors:
            if c.src not in bp.card_by_id or c.dst not in bp.card_by_id:
                continue
            sc, dc = bp.card_by_id[c.src], bp.card_by_id[c.dst]
            is_fb = c.cid in back_ids or dc.rank < sc.rank
            pair_counts[(min(c.src, c.dst), max(c.src, c.dst))] += 1
            if axis is FlowAxis.PORTRAIT:
                if is_fb:
                    ref_x = dc.box.center.x if abs(sc.box.center.x - bp.width * 0.5) < 40.0 else (0.5 * (sc.box.center.x + dc.box.center.x))
                    s_face, d_face = ("right", "right") if ref_x >= bp.width * 0.5 else ("left", "left")
                elif sc.rank == dc.rank:
                    s_face, d_face = ("right", "left") if sc.box.center.x < dc.box.center.x else ("left", "right")
                else:
                    s_face, d_face = "bottom", "top"
            else:
                if is_fb:
                    s_face, d_face = ("bottom", "bottom") if sc.box.center.y >= 0.5 * (bp.header_bottom + bp.legend_top) else ("top", "top")
                elif sc.rank == dc.rank:
                    s_face, d_face = ("bottom", "top") if sc.box.center.y < dc.box.center.y else ("top", "bottom")
                else:
                    s_face, d_face = "right", "left"
            edge_faces[c.cid] = (s_face, d_face, is_fb)
            s_key = dc.box.center.x if s_face in {"top", "bottom"} else dc.box.center.y
            d_key = sc.box.center.x if d_face in {"top", "bottom"} else sc.box.center.y
            port_buckets[(c.src, s_face)].append((s_key, c.cid, "src"))
            port_buckets[(c.dst, d_face)].append((d_key, c.cid, "dst"))

        port_coords: dict[tuple[str, str], Vec2] = {}
        hub_ports: dict[str, list[list[float]]] = defaultdict(list)
        for (vid, face), items in port_buckets.items():
            items.sort(key=lambda t: (t[0], t[1]))
            box = bp.card_by_id[vid].box
            n = len(items)
            for idx, (_, cid, end_kind) in enumerate(items):
                frac = 0.5 if n == 1 else (0.18 + 0.64 * (idx / (n - 1)))
                if face == "top":
                    pt = Vec2(box.x0 + box.width * frac, box.y0)
                elif face == "bottom":
                    pt = Vec2(box.x0 + box.width * frac, box.y1)
                elif face == "left":
                    pt = Vec2(box.x0, box.y0 + box.height * frac)
                else:
                    pt = Vec2(box.x1, box.y0 + box.height * frac)
                port_coords[(cid, end_kind)] = pt
                if end_kind == "dst" and n >= 2:
                    hub_ports[vid].append([round(pt.x, 1), round(pt.y, 1)])

        # Route every connector orthogonally (clean channel first, obstacle-inflated Hanan A* escape when blocked)
        routing_bounds = RectBox(24.0, bp.header_bottom + 8.0, bp.width - 24.0, bp.legend_top - 12.0)
        all_card_boxes = [pc.box for pc in bp.cards]
        occupied_segs: list[tuple[Vec2, Vec2]] = []
        raw_routes: list[dict[str, Any]] = []
        astar_escapes = 0
        gutter_lane_counters = {"left": 0, "right": 0, "top": 0, "bottom": 0}
        inter_lane_counter: dict[int, int] = defaultdict(int)

        def stub_point(pt: Vec2, face: str, dist: float = 18.0) -> Vec2:
            if face == "top":
                return Vec2(pt.x, pt.y - dist)
            if face == "bottom":
                return Vec2(pt.x, pt.y + dist)
            if face == "left":
                return Vec2(pt.x - dist, pt.y)
            return Vec2(pt.x + dist, pt.y)

        # Assign outermost gutter lanes to longest-span bypasses so nested arcs never cross
        ordered_conns = sorted(
            [c for c in connectors if c.cid in edge_faces],
            key=lambda c: (0 if edge_faces[c.cid][2] else 1, -abs(bp.card_by_id[c.dst].rank - bp.card_by_id[c.src].rank), c.cid),
        )

        # Pre-compute crossing-free Manhattan channel tracks for adjacent-layer portrait connectors
        portrait_mid_y: dict[str, float] = {}
        if axis is FlowAxis.PORTRAIT:
            by_gap: dict[int, list[ConnectorRecord]] = defaultdict(list)
            for c in ordered_conns:
                _, _, c_fb = edge_faces[c.cid]
                if not c_fb and bp.card_by_id[c.dst].rank - bp.card_by_id[c.src].rank == 1:
                    by_gap[bp.card_by_id[c.src].rank].append(c)
            for r_gap, group in by_gap.items():
                left_turn = sorted(
                    [c for c in group if port_coords[(c.cid, "dst")].x < port_coords[(c.cid, "src")].x - 6.0],
                    key=lambda c: port_coords[(c.cid, "src")].x,
                )
                right_turn = sorted(
                    [c for c in group if port_coords[(c.cid, "dst")].x > port_coords[(c.cid, "src")].x + 6.0],
                    key=lambda c: -port_coords[(c.cid, "src")].x,
                )
                for bucket in (left_turn, right_turn):
                    nb = len(bucket)
                    for b_idx, c_item in enumerate(bucket):
                        ps, pg = port_coords[(c_item.cid, "src")], port_coords[(c_item.cid, "dst")]
                        lo_y = ps.y + 18.0
                        hi_y = pg.y - 18.0
                        if hi_y <= lo_y + 4.0:
                            portrait_mid_y[c_item.cid] = 0.5 * (ps.y + pg.y)
                        elif nb == 1:
                            portrait_mid_y[c_item.cid] = 0.5 * (lo_y + hi_y)
                        else:
                            frac = (b_idx + 1) / (nb + 1)
                            portrait_mid_y[c_item.cid] = lo_y + (hi_y - lo_y) * frac

        for c in ordered_conns:
            s_face, d_face, is_fb = edge_faces[c.cid]
            p_start = port_coords[(c.cid, "src")]
            p_goal = port_coords[(c.cid, "dst")]
            s_stub = stub_point(p_start, s_face, 16.0)
            g_stub = stub_point(p_goal, d_face, 16.0)
            obstacles = [pc.box for pc in bp.cards if pc.vid not in {c.src, c.dst}]
            rank_span = abs(bp.card_by_id[c.dst].rank - bp.card_by_id[c.src].rank)

            # Candidate orthogonal track
            if is_fb or rank_span > 1:
                if axis is FlowAxis.PORTRAIT:
                    if d_face == "top" and c.dst in band_by_vid:
                        g_stub = Vec2(p_goal.x, min(g_stub.y, band_by_vid[c.dst].box.y0 - 12.0))
                    if s_face == "bottom" and c.src in band_by_vid:
                        s_stub = Vec2(p_start.x, max(s_stub.y, band_by_vid[c.src].box.y1 + 10.0))
                    side = s_face if (is_fb and s_face in {"left", "right"}) else ("right" if (p_start.x + p_goal.x) >= bp.width else "left")
                    lane = gutter_lane_counters[side]
                    gutter_lane_counters[side] += 1
                    rail_x = (bp.width - 34.0 - lane * 16.0) if side == "right" else (34.0 + lane * 16.0)
                    cand_pts = HananGridAStar.simplify([p_start, s_stub, Vec2(rail_x, s_stub.y), Vec2(rail_x, g_stub.y), g_stub, p_goal])
                else:
                    side = "bottom" if (p_start.y + p_goal.y) >= (bp.header_bottom + bp.legend_top) else "top"
                    lane = gutter_lane_counters[side]
                    gutter_lane_counters[side] += 1
                    rail_y = (bp.legend_top - 22.0 - lane * 16.0) if side == "bottom" else (bp.header_bottom + 20.0 + lane * 16.0)
                    cand_pts = HananGridAStar.simplify([p_start, s_stub, Vec2(s_stub.x, rail_y), Vec2(g_stub.x, rail_y), g_stub, p_goal])
            elif bp.card_by_id[c.src].rank == bp.card_by_id[c.dst].rank:
                cand_pts = HananGridAStar.simplify([p_start, p_goal])
            elif axis is FlowAxis.PORTRAIT:
                r_key = bp.card_by_id[c.src].rank
                lane = inter_lane_counter[r_key]
                inter_lane_counter[r_key] += 1
                mid_y = portrait_mid_y.get(c.cid, 0.5 * (p_start.y + p_goal.y) + ((lane % 5) - 2) * 7.0)
                if abs(p_start.x - p_goal.x) < 6.0:
                    cand_pts = [p_start, Vec2(p_start.x, p_goal.y)]
                else:
                    cand_pts = HananGridAStar.simplify([p_start, Vec2(p_start.x, mid_y), Vec2(p_goal.x, mid_y), p_goal])
            else:
                r_key = bp.card_by_id[c.src].rank
                lane = inter_lane_counter[r_key]
                inter_lane_counter[r_key] += 1
                mid_x = 0.5 * (p_start.x + p_goal.x) + ((lane % 5) - 2) * 7.0
                if abs(p_start.y - p_goal.y) < 6.0:
                    cand_pts = [p_start, Vec2(p_goal.x, p_start.y)]
                else:
                    cand_pts = HananGridAStar.simplify([p_start, Vec2(mid_x, p_start.y), Vec2(mid_x, p_goal.y), p_goal])

            # Check for ANY obstacle collision on inner segments; invoke Hanan A* if blocked!
            hit = False
            for i in range(len(cand_pts) - 1):
                for ob in obstacles:
                    if ob.pad(4.0).ortho_segment_crosses(cand_pts[i], cand_pts[i + 1], inset=0.5):
                        hit = True
                        break
                if hit:
                    break

            used_astar = False
            if hit:
                cand_pts = HananGridAStar.find_path(p_start, p_goal, s_stub, g_stub, obstacles, routing_bounds, occupied_segs, clearance=9.0)
                used_astar = True
                astar_escapes += 1

            for i in range(len(cand_pts) - 1):
                occupied_segs.append((cand_pts[i], cand_pts[i + 1]))

            stroke_hex, stroke_ratio = ColorGuard.connector_color(c.tip, c.dash)
            cap_lines = tuple(TypoCodec.wrap_lines(c.caption, 14.0, max_lines=2)) if c.caption else ()
            raw_routes.append(
                {
                    "conn": c,
                    "points": cand_pts,
                    "stroke_hex": stroke_hex,
                    "wcag_ratio": stroke_ratio,
                    "caption": c.caption,
                    "caption_lines": cap_lines,
                    "used_astar": used_astar,
                    "is_feedback": is_fb,
                }
            )

        # Place every stage-group header banner cleanly away from all routed edge segments
        all_route_segs: list[tuple[Vec2, Vec2]] = []
        for rr in raw_routes:
            pts = rr["points"]
            for i in range(len(pts) - 1):
                all_route_segs.append((pts[i], pts[i + 1]))

        placed_bands: list[StageBand] = []
        stage_header_collisions = 0
        for sb in bp.bands:
            bx = sb.box
            hdr_w = max(48.0, min(bx.width - 24.0, TypoCodec.visual_width_em(sb.name) * 12.6 + 14.0))
            candidates = (
                ("left", RectBox(bx.x0 + 10.0, bx.y0 + 4.0, bx.x0 + 10.0 + hdr_w, bx.y0 + 24.0)),
                ("right", RectBox(bx.x1 - 10.0 - hdr_w, bx.y0 + 4.0, bx.x1 - 10.0, bx.y0 + 24.0)),
                ("center", RectBox(bx.center.x - 0.5 * hdr_w, bx.y0 + 4.0, bx.center.x + 0.5 * hdr_w, bx.y0 + 24.0)),
            )
            chosen_align, chosen_box = candidates[0]
            best_hits = 10**9
            for align, hbox in candidates:
                hits = sum(1 for u, v in all_route_segs if hbox.pad(2.0).ortho_segment_crosses(u, v, inset=0.0))
                if hits < best_hits:
                    best_hits = hits
                    chosen_align, chosen_box = align, hbox
                if hits == 0:
                    break
            if best_hits > 0:
                stage_header_collisions += best_hits
            placed_bands.append(StageBand(sb.name, sb.box, sb.fill_hex, sb.border_hex, chosen_align, chosen_box))
        bp.bands = placed_bands

        avoid_boxes = all_card_boxes + [sb.header_box for sb in bp.bands]
        cap_boxes = cls._solve_caption_boxes(raw_routes, avoid_boxes, routing_bounds)

        for rr, cbox in zip(raw_routes, cap_boxes):
            c = rr["conn"]
            bp.routes.append(
                RoutedConnector(
                    cid=c.cid,
                    src=c.src,
                    dst=c.dst,
                    tip=c.tip,
                    stroke_hex=rr["stroke_hex"],
                    wcag_ratio=rr["wcag_ratio"],
                    dash_name=c.dash.value,
                    symmetric=c.symmetric,
                    points=tuple(rr["points"]),
                    caption=rr["caption"],
                    caption_box=cbox,
                    caption_lines=rr["caption_lines"],
                    used_astar=rr["used_astar"],
                    is_feedback=rr["is_feedback"],
                )
            )

        # Exact quantitative geometry audit
        node_overlaps = 0
        for i in range(len(bp.cards)):
            for j in range(i + 1, len(bp.cards)):
                if bp.cards[i].box.overlaps(bp.cards[j].box, gap=0.0):
                    node_overlaps += 1

        edge_box_collisions = 0
        for rt in bp.routes:
            obs = [pc.box for pc in bp.cards if pc.vid not in {rt.src, rt.dst}]
            for i in range(len(rt.points) - 1):
                if any(ob.ortho_segment_crosses(rt.points[i], rt.points[i + 1], inset=1.0) for ob in obs):
                    edge_box_collisions += 1
                    break

        lbl_boxes = [rt.caption_box for rt in bp.routes if rt.caption_box is not None]
        label_overlaps = 0
        for i in range(len(lbl_boxes)):
            for j in range(i + 1, len(lbl_boxes)):
                if lbl_boxes[i].overlaps(lbl_boxes[j], gap=0.0):
                    label_overlaps += 1
            if any(lbl_boxes[i].overlaps(pc.box, gap=0.0) for pc in bp.cards):
                label_overlaps += 1

        crossings = 0
        for i in range(len(bp.routes)):
            pi = bp.routes[i].points
            for j in range(i + 1, len(bp.routes)):
                pj = bp.routes[j].points
                for a in range(len(pi) - 1):
                    for b in range(len(pj) - 1):
                        if cls._segments_intersect(pi[a], pi[a + 1], pj[b], pj[b + 1]):
                            crossings += 1

        ratios = [pc.wcag_ratio for pc in bp.cards] + [rt.wcag_ratio for rt in bp.routes]
        min_wcag = round(min(ratios), 2) if ratios else 12.0

        bp.metrics = {
            "width": bp.width,
            "height": bp.height,
            "orientation": "portrait" if bp.height > bp.width else ("landscape" if bp.width > bp.height else "square"),
            "nodes_drawn": len(bp.cards),
            "edges_drawn": len(bp.routes),
            "node_overlaps": node_overlaps,
            "edge_box_collisions": edge_box_collisions,
            "label_overlaps": label_overlaps,
            "edge_crossings_after": crossings,
            "astar_escapes": astar_escapes,
            "min_wcag_contrast": min_wcag,
            "stage_header_collisions": stage_header_collisions,
            "groups_count": len(bp.bands),
            "hub_ports": dict(hub_ports),
        }
        return bp
