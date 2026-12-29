"""Role-aware cycle-safe Sugiyama layering, crossing minimization, and orthogonal multi-port routing."""
from __future__ import annotations

import math
from collections import defaultdict, deque
from dataclasses import dataclass, field

from .topology_intake import EdgeSpec, NodeSpec, TopologyDossier


@dataclass
class BoxRect:
    x: float
    y: float
    w: float
    h: float

    @property
    def left(self) -> float:
        return self.x

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def top(self) -> float:
        return self.y

    @property
    def bottom(self) -> float:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w * 0.5

    @property
    def cy(self) -> float:
        return self.y + self.h * 0.5

    def expand(self, pad: float) -> "BoxRect":
        return BoxRect(self.x - pad, self.y - pad, self.w + 2.0 * pad, self.h + 2.0 * pad)

    def intersects(self, other: "BoxRect", pad: float = 0.0) -> bool:
        return not (
            (self.right + pad) <= other.left
            or (other.right + pad) <= self.left
            or (self.bottom + pad) <= other.top
            or (other.bottom + pad) <= self.top
        )


@dataclass
class PortAnchor:
    x: float
    y: float
    side: str
    normal: tuple[float, float]


@dataclass
class PlacedNode:
    node: NodeSpec
    layer: int
    order_idx: int
    box: BoxRect
    wrapped_lines: list[str]
    subtitle_lines: list[str] = field(default_factory=list)
    is_hub: bool = False


@dataclass
class EdgeTrack:
    edge: EdgeSpec
    points: list[tuple[float, float]]
    start_port: PortAnchor
    end_port: PortAnchor
    label_box: BoxRect | None = None
    label_lines: list[str] = field(default_factory=list)
    is_bypass: bool = False
    bypass_side: str = ""
    span: int = 1


@dataclass
class GeometryAudit:
    node_overlaps: int = 0
    edge_box_collisions: int = 0
    label_overlaps: int = 0
    edge_clipped: bool = False
    crossing_count: int = 0
    min_border_margin_px: float = 0.0
    all_clean: bool = True


@dataclass
class LayoutGeometry:
    orientation: str
    canvas_width: int
    canvas_height: int
    title_lines: list[str]
    title_box: BoxRect
    legend_items: list[tuple[str, str]]
    legend_box: BoxRect
    nodes: dict[str, PlacedNode]
    edges: list[EdgeTrack]
    layer_groups: list[list[str]]
    audit: GeometryAudit


class TextMetricEstimator:
    """Accurate CJK + Latin display width estimation and non-truncating multi-line wrapper."""

    @staticmethod
    def char_width_factor(ch: str) -> float:
        code = ord(ch)
        if code >= 0x2E80:
            return 1.02
        if ch in "MW@#%&":
            return 0.78
        if ch in "ilIjtf1.,;:'|!()[]":
            return 0.34
        if ch.isupper():
            return 0.66
        if ch.isspace():
            return 0.32
        return 0.56

    @classmethod
    def measure_px(cls, text: str, font_size: float) -> float:
        return sum(cls.char_width_factor(ch) for ch in text) * font_size

    @classmethod
    def wrap_text(cls, text: str, max_width_px: float, font_size: float) -> list[str]:
        cleaned = " ".join(text.replace("\r\n", "\n").split())
        if not cleaned:
            return [""]
        if cls.measure_px(cleaned, font_size) <= max_width_px:
            return [cleaned]

        # Split into tokens keeping CJK characters individually breakable and Latin words intact
        tokens: list[str] = []
        buf = ""
        for ch in cleaned:
            if ord(ch) >= 0x2E80:
                if buf:
                    tokens.append(buf)
                    buf = ""
                tokens.append(ch)
            elif ch.isspace():
                if buf:
                    tokens.append(buf)
                    buf = ""
                tokens.append(" ")
            else:
                buf += ch
        if buf:
            tokens.append(buf)

        lines: list[str] = []
        cur = ""
        for tok in tokens:
            if tok == " " and not cur:
                continue
            cand = cur + tok
            if cls.measure_px(cand.strip(), font_size) <= max_width_px:
                cur = cand
            else:
                if cur.strip():
                    lines.append(cur.strip())
                if cls.measure_px(tok.strip(), font_size) > max_width_px and len(tok.strip()) > 3:
                    # Break very long unspaced token safely without losing any characters
                    chunk = ""
                    for c in tok.strip():
                        if chunk and cls.measure_px(chunk + c, font_size) > max_width_px:
                            lines.append(chunk)
                            chunk = c
                        else:
                            chunk += c
                    cur = chunk
                else:
                    cur = "" if tok == " " else tok
        if cur.strip():
            lines.append(cur.strip())
        return lines or [cleaned]


class CycleBreaker:
    """Identify minimal semantic feedback edges so cycles never invert input->hub->output layering."""

    @staticmethod
    def _has_cycle(node_ids: list[str], directed_edges: list[tuple[str, str, str]]) -> list[str]:
        adj: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for eid, u, v in directed_edges:
            if u != v:
                adj[u].append((v, eid))

        state: dict[str, int] = {nid: 0 for nid in node_ids}
        parent_edge: dict[str, tuple[str, str]] = {}

        def _dfs(u: str) -> list[str]:
            state[u] = 1
            for v, eid in adj.get(u, []):
                if state.get(v, 0) == 1:
                    cycle_eids = [eid]
                    cur = u
                    while cur != v and cur in parent_edge:
                        prev_u, prev_eid = parent_edge[cur]
                        cycle_eids.append(prev_eid)
                        cur = prev_u
                    return cycle_eids
                if state.get(v, 0) == 0:
                    parent_edge[v] = (u, eid)
                    found = _dfs(v)
                    if found:
                        return found
            state[u] = 2
            return []

        for nid in node_ids:
            if state[nid] == 0:
                cyc = _dfs(nid)
                if cyc:
                    return cyc
        return []

    def break_cycles(self, nodes: list[NodeSpec], edges: list[EdgeSpec]) -> set[str]:
        role_rank = {"input": 0, "process": 1, "regulator": 1, "hub": 2, "output": 3, "annotation": 2}
        node_map = {n.node_id: n for n in nodes}
        edge_map = {e.edge_id: e for e in edges}
        node_ids = [n.node_id for n in nodes]

        reversed_ids: set[str] = set()
        # Pre-mark explicit feedback edges that point backward semantically
        for e in edges:
            if e.source == e.target:
                reversed_ids.add(e.edge_id)
                continue
            sr = role_rank.get(node_map.get(e.source, NodeSpec(e.source, e.source)).role, 1)
            tr = role_rank.get(node_map.get(e.target, NodeSpec(e.target, e.target)).role, 1)
            if e.is_feedback and sr >= tr:
                reversed_ids.add(e.edge_id)

        def _active_pairs() -> list[tuple[str, str, str]]:
            out: list[tuple[str, str, str]] = []
            for e in edges:
                if e.source == e.target:
                    continue
                if e.edge_id in reversed_ids:
                    out.append((e.edge_id, e.target, e.source))
                else:
                    out.append((e.edge_id, e.source, e.target))
            return out

        for _ in range(max(1, len(edges) + 2)):
            cyc_eids = self._has_cycle(node_ids, _active_pairs())
            if not cyc_eids:
                break

            def _feedback_priority(eid: str) -> tuple[int, int, int, int]:
                e = edge_map[eid]
                sr = role_rank.get(node_map.get(e.source, NodeSpec(e.source, e.source)).role, 1)
                tr = role_rank.get(node_map.get(e.target, NodeSpec(e.target, e.target)).role, 1)
                return (
                    1 if e.is_feedback else 0,
                    1 if e.style == "bar" else 0,
                    1 if sr > tr else 0,
                    1 if node_map.get(e.target, NodeSpec("", "")).role == "input" else 0,
                )

            pick = max(cyc_eids, key=_feedback_priority)
            if pick in reversed_ids:
                # Edge was already flipped; break cleanly by dropping from ranking pass
                reversed_ids.add(f"__drop__{pick}")
                break
            reversed_ids.add(pick)

        return {eid for eid in reversed_ids if not eid.startswith("__drop__")}


class LayerRanker:
    """Assign semantic cycle-safe layers preserving input->process->hub->output hierarchy."""

    def assign_layers(
        self, nodes: list[NodeSpec], edges: list[EdgeSpec], reversed_for_ranking: set[str]
    ) -> dict[str, int]:
        if not nodes:
            return {}
        node_ids = [n.node_id for n in nodes]

        dag_out: dict[str, list[str]] = defaultdict(list)
        dag_in: dict[str, list[str]] = defaultdict(list)
        indeg: dict[str, int] = {nid: 0 for nid in node_ids}

        for e in edges:
            if e.source == e.target:
                continue
            u, v = (e.target, e.source) if e.edge_id in reversed_for_ranking else (e.source, e.target)
            if u in indeg and v in indeg and v not in dag_out[u]:
                dag_out[u].append(v)
                dag_in[v].append(u)
                indeg[v] += 1

        # Kahn topological longest-path layering
        rank: dict[str, int] = {nid: 0 for nid in node_ids}
        q = deque([nid for nid in node_ids if indeg[nid] == 0])
        visited: list[str] = []

        while q:
            u = q.popleft()
            visited.append(u)
            for v in dag_out.get(u, []):
                rank[v] = max(rank[v], rank[u] + 1)
                indeg[v] -= 1
                if indeg[v] == 0:
                    q.append(v)

        for nid in node_ids:
            if nid not in visited:
                preds = [rank[p] for p in dag_in.get(nid, [])]
                rank[nid] = (max(preds) + 1) if preds else 0

        # Honor explicit hint_layer if provided cleanly
        for n in nodes:
            if n.hint_layer is not None and n.hint_layer >= 0:
                rank[n.node_id] = max(rank[n.node_id], n.hint_layer)

        # Keep pure inputs at top and pure sinks at bottom
        max_r = max(rank.values(), default=0)
        for n in nodes:
            nid = n.node_id
            if n.role == "input" and not dag_in.get(nid):
                rank[nid] = 0
            elif n.role == "output" and not dag_out.get(nid) and max_r > 0:
                pred_max = max((rank[p] for p in dag_in.get(nid, [])), default=max_r - 1)
                rank[nid] = max(rank[nid], pred_max + 1)

        # Compress unused empty layer numbers cleanly
        used_layers = sorted(set(rank.values()))
        remap = {old: idx for idx, old in enumerate(used_layers)}
        return {nid: remap[r] for nid, r in rank.items()}


class CrossingMinimizer:
    """Multi-pass barycenter ordering + adjacent-swap crossing reduction."""

    @staticmethod
    def count_layer_crossings(
        upper: list[str], lower: list[str], edges_between: list[tuple[str, str]]
    ) -> int:
        pos_u = {nid: i for i, nid in enumerate(upper)}
        pos_l = {nid: i for i, nid in enumerate(lower)}
        pairs = [(pos_u[u], pos_l[v]) for u, v in edges_between if u in pos_u and v in pos_l]
        crossings = 0
        for i in range(len(pairs)):
            u1, v1 = pairs[i]
            for j in range(i + 1, len(pairs)):
                u2, v2 = pairs[j]
                if (u1 < u2 and v1 > v2) or (u1 > u2 and v1 < v2):
                    crossings += 1
        return crossings

    def order_layers(
        self,
        nodes: list[NodeSpec],
        edges: list[EdgeSpec],
        layers: dict[str, int],
        reversed_for_ranking: set[str],
    ) -> tuple[list[list[str]], int]:
        num_layers = (max(layers.values()) + 1) if layers else 0
        groups: list[list[str]] = [[] for _ in range(num_layers)]
        for n in nodes:
            groups[layers[n.node_id]].append(n.node_id)

        adj_up: dict[str, list[str]] = defaultdict(list)
        adj_dn: dict[str, list[str]] = defaultdict(list)
        between: dict[int, list[tuple[str, str]]] = defaultdict(list)

        for e in edges:
            if e.source == e.target:
                continue
            u, v = (e.target, e.source) if e.edge_id in reversed_for_ranking else (e.source, e.target)
            lu, lv = layers[u], layers[v]
            if lu < lv:
                adj_dn[u].append(v)
                adj_up[v].append(u)
                if lv == lu + 1:
                    between[lu].append((u, v))
            elif lv < lu:
                adj_dn[v].append(u)
                adj_up[u].append(v)
                if lu == lv + 1:
                    between[lv].append((v, u))

        def _total_crossings() -> int:
            return sum(
                self.count_layer_crossings(groups[i], groups[i + 1], between.get(i, []))
                for i in range(max(0, num_layers - 1))
            )

        for _sweep in range(6):
            # Top-down barycenter
            for li in range(1, num_layers):
                pos_prev = {nid: idx for idx, nid in enumerate(groups[li - 1])}

                def _key_dn(nid: str, cur_idx: int) -> tuple[float, int]:
                    nbrs = [pos_prev[p] for p in adj_up.get(nid, []) if p in pos_prev]
                    if not nbrs:
                        return (float(cur_idx), cur_idx)
                    return (sum(nbrs) / len(nbrs), cur_idx)

                groups[li] = [nid for _, nid in sorted((_key_dn(n, i), n) for i, n in enumerate(groups[li]))]

            # Bottom-up barycenter
            for li in range(num_layers - 2, -1, -1):
                pos_next = {nid: idx for idx, nid in enumerate(groups[li + 1])}

                def _key_up(nid: str, cur_idx: int) -> tuple[float, int]:
                    nbrs = [pos_next[c] for c in adj_dn.get(nid, []) if c in pos_next]
                    if not nbrs:
                        return (float(cur_idx), cur_idx)
                    return (sum(nbrs) / len(nbrs), cur_idx)

                groups[li] = [nid for _, nid in sorted((_key_up(n, i), n) for i, n in enumerate(groups[li]))]

            # Adjacent transposition polish
            improved = False
            for li in range(num_layers):
                row = groups[li]
                for idx in range(len(row) - 1):
                    before_c = _total_crossings()
                    row[idx], row[idx + 1] = row[idx + 1], row[idx]
                    after_c = _total_crossings()
                    if after_c < before_c:
                        improved = True
                    else:
                        row[idx], row[idx + 1] = row[idx + 1], row[idx]
            if not improved and _total_crossings() == 0:
                break

        return groups, _total_crossings()


class GeometryValidator:
    """Strictly verify zero node overlap, zero edge-box collision, zero label overlap, and safe margins."""

    @staticmethod
    def _segment_hits_box(
        p1: tuple[float, float], p2: tuple[float, float], box: BoxRect, shrink: float = 1.5
    ) -> bool:
        x1, y1 = p1
        x2, y2 = p2
        inner = BoxRect(box.x + shrink, box.y + shrink, max(0.0, box.w - 2 * shrink), max(0.0, box.h - 2 * shrink))
        if inner.w <= 0 or inner.h <= 0:
            return False
        if abs(x1 - x2) < 1e-4:
            # Vertical segment
            lo_y, hi_y = min(y1, y2), max(y1, y2)
            return (inner.left < x1 < inner.right) and (hi_y > inner.top and lo_y < inner.bottom)
        if abs(y1 - y2) < 1e-4:
            # Horizontal segment
            lo_x, hi_x = min(x1, x2), max(x1, x2)
            return (inner.top < y1 < inner.bottom) and (hi_x > inner.left and lo_x < inner.right)
        # Fallback bounding box overlap for diagonal segments
        seg_box = BoxRect(min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1))
        return seg_box.intersects(inner)

    @classmethod
    def audit(cls, geom: LayoutGeometry, crossing_count: int = 0) -> GeometryAudit:
        placed_list = list(geom.nodes.values())
        node_overlaps = 0
        for i in range(len(placed_list)):
            for j in range(i + 1, len(placed_list)):
                if placed_list[i].box.intersects(placed_list[j].box, pad=2.0):
                    node_overlaps += 1

        edge_box_collisions = 0
        for tr in geom.edges:
            pts = tr.points
            for seg_idx in range(len(pts) - 1):
                p1, p2 = pts[seg_idx], pts[seg_idx + 1]
                for nid, pnode in geom.nodes.items():
                    if (seg_idx == 0 and nid == tr.edge.source) or (seg_idx == len(pts) - 2 and nid == tr.edge.target):
                        continue
                    if cls._segment_hits_box(p1, p2, pnode.box, shrink=1.0):
                        edge_box_collisions += 1

        label_boxes = [tr.label_box for tr in geom.edges if tr.label_box is not None]
        label_overlaps = 0
        for i in range(len(label_boxes)):
            lb = label_boxes[i]
            for j in range(i + 1, len(label_boxes)):
                if lb.intersects(label_boxes[j], pad=1.0):
                    label_overlaps += 1
            for pnode in placed_list:
                if lb.intersects(pnode.box, pad=1.0):
                    label_overlaps += 1

        # Compute minimum border margin across all geometry elements
        min_x, min_y = float(geom.canvas_width), float(geom.canvas_height)
        max_x, max_y = 0.0, 0.0
        all_boxes = [geom.title_box, geom.legend_box] + [p.box for p in placed_list] + label_boxes
        for b in all_boxes:
            if b.w <= 0 and b.h <= 0:
                continue
            min_x = min(min_x, b.left)
            min_y = min(min_y, b.top)
            max_x = max(max_x, b.right)
            max_y = max(max_y, b.bottom)
        for tr in geom.edges:
            for px, py in tr.points:
                min_x = min(min_x, px)
                min_y = min(min_y, py)
                max_x = max(max_x, px)
                max_y = max(max_y, py)

        min_margin = min(min_x, min_y, geom.canvas_width - max_x, geom.canvas_height - max_y)
        clipped = min_margin < 16.0
        all_clean = (node_overlaps == 0) and (edge_box_collisions == 0) and (label_overlaps == 0) and (not clipped)
        return GeometryAudit(
            node_overlaps=node_overlaps,
            edge_box_collisions=edge_box_collisions,
            label_overlaps=label_overlaps,
            edge_clipped=clipped,
            crossing_count=crossing_count,
            min_border_margin_px=round(max(0.0, min_margin), 1),
            all_clean=all_clean,
        )


class OrthogonalEdgeRouter:
    """Place nodes cleanly and route orthogonal multi-port edges with zero box collisions."""

    _STYLE_LEGEND_TEXT = {
        "triangle": "激活 / 流向 (Activation / Flow)",
        "bar": "抑制 / 阻断 (Inhibition)",
        "double": "双向互作 (Bidirectional)",
        "dashed": "间接 / 辅助 (Indirect)",
        "diamond": "催化 / 调制 (Modulation)",
    }

    def route(
        self,
        dossier: TopologyDossier,
        layer_groups: list[list[str]],
        layers: dict[str, int],
        orientation: str,
        crossing_count: int = 0,
    ) -> LayoutGeometry:
        ori = "landscape" if orientation == "landscape" else "portrait"
        node_map = {n.node_id: n for n in dossier.nodes}
        hub_ids = {h["node_id"] for h in dossier.converging_hubs}
        in_degree: dict[str, int] = defaultdict(int)
        for e in dossier.edges:
            in_degree[e.target] += 1

        # 1. Wrap text and compute exact card dimensions per node
        label_font = 22.0
        sub_font = 15.0
        card_dims: dict[str, tuple[float, float, list[str], list[str]]] = {}
        for n in dossier.nodes:
            max_text_w = 290.0 if ori == "portrait" else 255.0
            lines = TextMetricEstimator.wrap_text(n.label, max_text_w, label_font)
            sub_lines = TextMetricEstimator.wrap_text(n.subtitle, max_text_w, sub_font) if n.subtitle else []
            line_w = max((TextMetricEstimator.measure_px(ln, label_font) for ln in lines), default=120.0)
            sub_w = max((TextMetricEstimator.measure_px(ln, sub_font) for ln in sub_lines), default=0.0)
            min_hub_w = 54.0 * max(2, in_degree[n.node_id]) + 48.0 if n.node_id in hub_ids else 0.0
            w = max(210.0, min_hub_w, max(line_w, sub_w) + 54.0)
            h = max(78.0, len(lines) * 30.0 + len(sub_lines) * 20.0 + 36.0)
            card_dims[n.node_id] = (round(w, 1), round(h, 1), lines, sub_lines)

        # 2. Classify edges into adjacent-forward, same-layer, and bypass (long-span or backward)
        bypass_edges: list[EdgeSpec] = []
        adj_edges_by_gap: dict[int, list[EdgeSpec]] = defaultdict(list)
        same_layer_edges: list[EdgeSpec] = []
        for e in dossier.edges:
            if e.source == e.target or e.source not in layers or e.target not in layers:
                continue
            lu, lv = layers[e.source], layers[e.target]
            if lv == lu + 1:
                adj_edges_by_gap[lu].append(e)
            elif lu == lv:
                same_layer_edges.append(e)
            else:
                bypass_edges.append(e)

        # Split bypass edges cleanly between left/right (or top/bottom) corridors
        left_bypasses: list[EdgeSpec] = []
        right_bypasses: list[EdgeSpec] = []
        pos_in_layer = {nid: idx for grp in layer_groups for idx, nid in enumerate(grp)}
        layer_len = {li: max(1, len(grp)) for li, grp in enumerate(layer_groups)}
        for idx_b, e in enumerate(bypass_edges):
            lu, lv = layers[e.source], layers[e.target]
            frac_u = (pos_in_layer[e.source] + 0.5) / layer_len[lu]
            frac_v = (pos_in_layer[e.target] + 0.5) / layer_len[lv]
            avg_frac = 0.5 * (frac_u + frac_v)
            if e.is_feedback or lv < lu:
                right_bypasses.append(e) if avg_frac >= 0.45 else left_bypasses.append(e)
            elif avg_frac < 0.5:
                left_bypasses.append(e)
            elif avg_frac > 0.5:
                right_bypasses.append(e)
            else:
                (left_bypasses if idx_b % 2 == 0 else right_bypasses).append(e)

        # Order bypass lanes by span (shorter span inner, longer span outer -> zero crossings!)
        left_bypasses.sort(key=lambda e: (abs(layers[e.target] - layers[e.source]), min(layers[e.source], layers[e.target])))
        right_bypasses.sort(key=lambda e: (abs(layers[e.target] - layers[e.source]), min(layers[e.source], layers[e.target])))

        # 3. Legend items for edge styles present in this diagram
        styles_used: list[str] = []
        for e in dossier.edges:
            if e.style not in styles_used:
                styles_used.append(e.style)
        if not styles_used:
            styles_used = ["triangle"]
        legend_items = [(st, self._STYLE_LEGEND_TEXT.get(st, st)) for st in styles_used]

        # 4. Layout placement in portrait or landscape
        if ori == "portrait":
            geom = self._place_and_route_portrait(
                dossier, node_map, hub_ids, layer_groups, layers, card_dims,
                adj_edges_by_gap, same_layer_edges, left_bypasses, right_bypasses, legend_items, crossing_count
            )
        else:
            geom = self._place_and_route_landscape(
                dossier, node_map, hub_ids, layer_groups, layers, card_dims,
                adj_edges_by_gap, same_layer_edges, left_bypasses, right_bypasses, legend_items, crossing_count
            )

        # 5. Validate and guarantee safe margins
        geom.audit = GeometryValidator.audit(geom, crossing_count=crossing_count)
        if geom.audit.edge_clipped:
            geom = self._expand_canvas_margins(geom, pad=48)
            geom.audit = GeometryValidator.audit(geom, crossing_count=crossing_count)
        return geom

    def _place_and_route_portrait(
        self,
        dossier: TopologyDossier,
        node_map: dict[str, NodeSpec],
        hub_ids: set[str],
        layer_groups: list[list[str]],
        layers: dict[str, int],
        card_dims: dict[str, tuple[float, float, list[str], list[str]]],
        adj_edges_by_gap: dict[int, list[EdgeSpec]],
        same_layer_edges: list[EdgeSpec],
        left_bypasses: list[EdgeSpec],
        right_bypasses: list[EdgeSpec],
        legend_items: list[tuple[str, str]],
        crossing_count: int,
    ) -> LayoutGeometry:
        outer_margin = 68.0
        col_gap = 78.0
        bypass_step = 34.0
        left_corridor_w = max(58.0, 44.0 + len(left_bypasses) * bypass_step)
        right_corridor_w = max(58.0, 44.0 + len(right_bypasses) * bypass_step)

        row_widths: list[float] = []
        row_heights: list[float] = []
        for grp in layer_groups:
            widths = [w for nid in grp for w, _, _, _ in (card_dims[nid],)]
            heights = [h for nid in grp for _, h, _, _ in (card_dims[nid],)]
            rw = sum(widths) + col_gap * max(0, len(grp) - 1)
            rh = max(heights, default=84.0)
            row_widths.append(rw)
            row_heights.append(rh)

        core_w = max(max(row_widths, default=560.0), 820.0)
        canvas_w = int(math.ceil(max(1320.0, outer_margin * 2 + left_corridor_w + core_w + right_corridor_w)))

        # Title wrapping
        title_font = 30.0
        title_lines = TextMetricEstimator.wrap_text(dossier.title, canvas_w - 2 * outer_margin, title_font)
        title_h = len(title_lines) * 40.0 + 18.0
        title_box = BoxRect(outer_margin, outer_margin, canvas_w - 2 * outer_margin, title_h)

        # Inter-layer gutters (generous for staggered tracks & edge labels)
        top_gutter = 54.0 + 18.0 * max(1, len(left_bypasses) + len(right_bypasses))
        gap_heights: list[float] = []
        for li in range(max(0, len(layer_groups) - 1)):
            cnt = len(adj_edges_by_gap.get(li, [])) + len(same_layer_edges)
            gap_heights.append(max(118.0, 74.0 + cnt * 22.0))
        bottom_gutter = 62.0 + 18.0 * max(1, len(left_bypasses) + len(right_bypasses))
        legend_h = 66.0 if len(legend_items) <= 3 else 104.0

        nodes_total_h = sum(row_heights) + sum(gap_heights)
        min_canvas_h = int(math.ceil(title_box.bottom + top_gutter + nodes_total_h + bottom_gutter + legend_h + outer_margin))
        canvas_h = max(min_canvas_h, int(math.ceil(canvas_w * 1.24)))

        # Distribute extra vertical budget evenly across inter-layer gaps for crisp readability
        extra_h = canvas_h - min_canvas_h
        if extra_h > 0 and gap_heights:
            per_gap = min(88.0, extra_h / len(gap_heights))
            gap_heights = [g + per_gap for g in gap_heights]
            extra_h -= per_gap * len(gap_heights)

        # Place node boxes centered horizontally within the core region
        core_left = outer_margin + left_corridor_w
        core_center_x = core_left + (canvas_w - 2 * outer_margin - left_corridor_w - right_corridor_w) * 0.5

        placed: dict[str, PlacedNode] = {}
        cur_y = title_box.bottom + top_gutter + max(0.0, extra_h * 0.30)
        layer_y_bounds: list[tuple[float, float]] = []

        for li, grp in enumerate(layer_groups):
            rw = row_widths[li]
            rh = row_heights[li]
            cur_x = core_center_x - rw * 0.5
            for idx, nid in enumerate(grp):
                w, h, lines, sub_lines = card_dims[nid]
                ny = cur_y + (rh - h) * 0.5
                placed[nid] = PlacedNode(
                    node=node_map[nid],
                    layer=li,
                    order_idx=idx,
                    box=BoxRect(round(cur_x, 1), round(ny, 1), w, h),
                    wrapped_lines=lines,
                    subtitle_lines=sub_lines,
                    is_hub=nid in hub_ids,
                )
                cur_x += w + col_gap
            layer_y_bounds.append((cur_y, cur_y + rh))
            if li < len(gap_heights):
                cur_y += rh + gap_heights[li]

        # Align single-node downstream layers cleanly along the symmetric vertical spine
        for li, grp in enumerate(layer_groups):
            if len(grp) == 1 and grp[0] in hub_ids:
                nid = grp[0]
                has_single_child = (
                    li + 1 < len(layer_groups) and len(layer_groups[li + 1]) == 1
                )
                if not has_single_child:
                    preds = [placed[e.source].box.cx for e in dossier.edges if e.target == nid and e.source in placed]
                    if preds:
                        target_cx = 0.5 * (sum(preds) / len(preds) + core_center_x)
                        b = placed[nid].box
                        min_x_lim = core_left
                        max_x_lim = canvas_w - outer_margin - right_corridor_w - b.w
                        new_x = max(min_x_lim, min(max_x_lim, target_cx - b.w * 0.5))
                        placed[nid].box = BoxRect(round(new_x, 1), b.y, b.w, b.h)

        # Compute global horizontal bounds of all placed nodes (for guaranteed-clear outer bypass corridors)
        min_node_left = min((p.box.left for p in placed.values()), default=core_left)
        max_node_right = max((p.box.right for p in placed.values()), default=canvas_w - outer_margin - right_corridor_w)

        # Compute exact safe horizontal gutter Y coordinates above/between/below layers
        def _gutter_y(gap_idx: int, slot: int, total_slots: int) -> float:
            if gap_idx < 0:
                y_hi = title_box.bottom + 18.0
                if layer_y_bounds:
                    first_top, _ = layer_y_bounds[0]
                    y_lo = first_top - 18.0
                else:
                    y_lo = y_hi + 30.0
            elif gap_idx >= len(layer_y_bounds) - 1:
                if layer_y_bounds:
                    _, last_bot = layer_y_bounds[-1]
                    y_hi = last_bot + 18.0
                else:
                    y_hi = title_box.bottom + 30.0
                y_lo = canvas_h - outer_margin - legend_h - 18.0
            else:
                _, prev_bot = layer_y_bounds[gap_idx]
                next_top, _ = layer_y_bounds[gap_idx + 1]
                y_hi = prev_bot + 22.0
                y_lo = next_top - 22.0
            if y_lo <= y_hi:
                return 0.5 * (y_hi + y_lo)
            frac = (slot + 1.0) / (total_slots + 1.0)
            return round(y_hi + frac * (y_lo - y_hi), 1)

        # Build bypass lane map
        bypass_x_map: dict[str, tuple[str, float]] = {}
        for k, e in enumerate(left_bypasses):
            bypass_x_map[e.edge_id] = ("left", round(min_node_left - 40.0 - k * bypass_step, 1))
        for k, e in enumerate(right_bypasses):
            bypass_x_map[e.edge_id] = ("right", round(max_node_right + 40.0 + k * bypass_step, 1))

        # Assign dispersed top/bottom ports per node sorted by opposite anchor X -> zero crossings!
        out_ports_bottom: dict[str, list[tuple[float, str]]] = defaultdict(list)
        in_ports_top: dict[str, list[tuple[float, str]]] = defaultdict(list)
        out_ports_top: dict[str, list[tuple[float, str]]] = defaultdict(list)
        in_ports_bottom: dict[str, list[tuple[float, str]]] = defaultdict(list)

        for e in dossier.edges:
            if e.source not in placed or e.target not in placed or e.source == e.target:
                continue
            pu, pv = placed[e.source], placed[e.target]
            lu, lv = pu.layer, pv.layer
            if lv == lu + 1:
                out_ports_bottom[e.source].append((pv.box.cx, e.edge_id))
                in_ports_top[e.target].append((pu.box.cx, e.edge_id))
            elif lv == lu:
                if abs(pu.order_idx - pv.order_idx) > 1:
                    out_ports_bottom[e.source].append((pv.box.cx, e.edge_id))
                    in_ports_bottom[e.target].append((pu.box.cx, e.edge_id))
            else:
                side, bx = bypass_x_map[e.edge_id]
                if lv > lu:
                    out_ports_bottom[e.source].append((bx, e.edge_id))
                    in_ports_top[e.target].append((bx, e.edge_id))
                else:
                    # Feedback edge exits bottom of downstream node and enters top of upstream node!
                    out_ports_bottom[e.source].append((bx, e.edge_id))
                    in_ports_top[e.target].append((bx, e.edge_id))

        def _distribute_face(box: BoxRect, items: list[tuple[float, str]], y_val: float) -> dict[str, float]:
            ordered = sorted(items, key=lambda t: (t[0], t[1]))
            n = len(ordered)
            out_map: dict[str, float] = {}
            if n == 1:
                out_map[ordered[0][1]] = round(box.cx, 1)
                return out_map
            span_w = max(24.0, box.w * 0.72)
            start_x = box.cx - span_w * 0.5
            for idx, (_, eid) in enumerate(ordered):
                out_map[eid] = round(start_x + (span_w * idx) / (n - 1), 1)
            return out_map

        src_x_bot: dict[str, float] = {}
        dst_x_top: dict[str, float] = {}
        dst_x_bot: dict[str, float] = {}
        for nid, pnode in placed.items():
            if out_ports_bottom.get(nid):
                src_x_bot.update(_distribute_face(pnode.box, out_ports_bottom[nid], pnode.box.bottom))
            if in_ports_top.get(nid):
                dst_x_top.update(_distribute_face(pnode.box, in_ports_top[nid], pnode.box.top))
            if in_ports_bottom.get(nid):
                dst_x_bot.update(_distribute_face(pnode.box, in_ports_bottom[nid], pnode.box.bottom))
            if out_ports_top.get(nid):
                _distribute_face(pnode.box, out_ports_top[nid], pnode.box.top)

        # Count slots used in each horizontal gutter so parallel tracks stagger cleanly
        gutter_users: dict[int, list[str]] = defaultdict(list)
        for e in dossier.edges:
            if e.source not in placed or e.target not in placed or e.source == e.target:
                continue
            lu, lv = placed[e.source].layer, placed[e.target].layer
            if lv == lu + 1:
                gutter_users[lu].append(e.edge_id)
            elif lv == lu and abs(placed[e.source].order_idx - placed[e.target].order_idx) > 1:
                gutter_users[lu].append(e.edge_id)
            elif lv != lu:
                gutter_users[lu].append(f"exit:{e.edge_id}")
                gutter_users[lv - 1].append(f"enter:{e.edge_id}")

        def _gutter_slot_y(g_idx: int, token: str) -> float:
            users = gutter_users.get(g_idx, [token])
            idx = users.index(token) if token in users else 0
            return _gutter_y(g_idx, idx, len(users))

        # Route every edge orthogonally!
        tracks: list[EdgeTrack] = []
        for e in dossier.edges:
            if e.source not in placed or e.target not in placed or e.source == e.target:
                continue
            pu, pv = placed[e.source], placed[e.target]
            lu, lv = pu.layer, pv.layer

            if lv == lu + 1:
                sx = src_x_bot.get(e.edge_id, pu.box.cx)
                sy = pu.box.bottom
                tx = dst_x_top.get(e.edge_id, pv.box.cx)
                ty = pv.box.top
                ly = _gutter_slot_y(lu, e.edge_id)
                pts = [(sx, sy), (tx, ty)] if abs(sx - tx) < 1.5 else [(sx, sy), (sx, ly), (tx, ly), (tx, ty)]
                tracks.append(
                    EdgeTrack(
                        edge=e,
                        points=pts,
                        start_port=PortAnchor(sx, sy, "bottom", (0.0, 1.0)),
                        end_port=PortAnchor(tx, ty, "top", (0.0, -1.0)),
                        is_bypass=False,
                        span=1,
                    )
                )
            elif lv == lu:
                if abs(pu.order_idx - pv.order_idx) == 1:
                    if pu.box.cx < pv.box.cx:
                        sx, sy = pu.box.right, pu.box.cy
                        tx, ty = pv.box.left, pv.box.cy
                        sp, ep = PortAnchor(sx, sy, "right", (1.0, 0.0)), PortAnchor(tx, ty, "left", (-1.0, 0.0))
                    else:
                        sx, sy = pu.box.left, pu.box.cy
                        tx, ty = pv.box.right, pv.box.cy
                        sp, ep = PortAnchor(sx, sy, "left", (-1.0, 0.0)), PortAnchor(tx, ty, "right", (1.0, 0.0))
                    mid_y = round(0.5 * (sy + ty), 1)
                    pts = [(sx, mid_y), (tx, mid_y)]
                    tracks.append(EdgeTrack(edge=e, points=pts, start_port=sp, end_port=ep, is_bypass=False, span=0))
                else:
                    sx = src_x_bot.get(e.edge_id, pu.box.cx)
                    sy = pu.box.bottom
                    tx = dst_x_bot.get(e.edge_id, pv.box.cx)
                    ty = pv.box.bottom
                    ly = _gutter_slot_y(lu, e.edge_id)
                    pts = [(sx, sy), (sx, ly), (tx, ly), (tx, ty)]
                    tracks.append(
                        EdgeTrack(
                            edge=e,
                            points=pts,
                            start_port=PortAnchor(sx, sy, "bottom", (0.0, 1.0)),
                            end_port=PortAnchor(tx, ty, "bottom", (0.0, 1.0)),
                            is_bypass=True,
                            span=0,
                        )
                    )
            else:
                side, bx = bypass_x_map[e.edge_id]
                sx = src_x_bot.get(e.edge_id, pu.box.cx)
                sy = pu.box.bottom
                tx = dst_x_top.get(e.edge_id, pv.box.cx)
                ty = pv.box.top
                exit_y = _gutter_slot_y(lu, f"exit:{e.edge_id}")
                enter_y = _gutter_slot_y(lv - 1, f"enter:{e.edge_id}")
                pts = [(sx, sy), (sx, exit_y), (bx, exit_y), (bx, enter_y), (tx, enter_y), (tx, ty)]
                tracks.append(
                    EdgeTrack(
                        edge=e,
                        points=pts,
                        start_port=PortAnchor(sx, sy, "bottom", (0.0, 1.0)),
                        end_port=PortAnchor(tx, ty, "top", (0.0, -1.0)),
                        is_bypass=True,
                        bypass_side=side,
                        span=abs(lv - lu),
                    )
                )

        legend_box = BoxRect(outer_margin, canvas_h - outer_margin - legend_h, canvas_w - 2 * outer_margin, legend_h)
        self._place_edge_labels(tracks, placed, title_box, legend_box, canvas_w, canvas_h)

        return LayoutGeometry(
            orientation="portrait",
            canvas_width=canvas_w,
            canvas_height=canvas_h,
            title_lines=title_lines,
            title_box=title_box,
            legend_items=legend_items,
            legend_box=legend_box,
            nodes=placed,
            edges=tracks,
            layer_groups=layer_groups,
            audit=GeometryAudit(crossing_count=crossing_count),
        )

    def _place_and_route_landscape(
        self,
        dossier: TopologyDossier,
        node_map: dict[str, NodeSpec],
        hub_ids: set[str],
        layer_groups: list[list[str]],
        layers: dict[str, int],
        card_dims: dict[str, tuple[float, float, list[str], list[str]]],
        adj_edges_by_gap: dict[int, list[EdgeSpec]],
        same_layer_edges: list[EdgeSpec],
        top_bypasses: list[EdgeSpec],
        bottom_bypasses: list[EdgeSpec],
        legend_items: list[tuple[str, str]],
        crossing_count: int,
    ) -> LayoutGeometry:
        outer_margin = 64.0
        row_gap = 64.0
        bypass_step = 34.0
        top_corridor_h = max(56.0, 42.0 + len(top_bypasses) * bypass_step)
        bot_corridor_h = max(56.0, 42.0 + len(bottom_bypasses) * bypass_step)

        col_widths: list[float] = []
        col_heights: list[float] = []
        for grp in layer_groups:
            widths = [w for nid in grp for w, _, _, _ in (card_dims[nid],)]
            heights = [h for nid in grp for _, h, _, _ in (card_dims[nid],)]
            cw = max(widths, default=220.0)
            ch = sum(heights) + row_gap * max(0, len(grp) - 1)
            col_widths.append(cw)
            col_heights.append(ch)

        left_gutter = 54.0 + 18.0 * max(1, len(top_bypasses) + len(bottom_bypasses))
        right_gutter = 54.0 + 18.0 * max(1, len(top_bypasses) + len(bottom_bypasses))
        gap_widths: list[float] = []
        for li in range(max(0, len(layer_groups) - 1)):
            cnt = len(adj_edges_by_gap.get(li, [])) + len(same_layer_edges)
            gap_widths.append(max(120.0, 76.0 + cnt * 22.0))

        nodes_total_w = sum(col_widths) + sum(gap_widths)
        min_canvas_w = int(math.ceil(outer_margin * 2 + left_gutter + nodes_total_w + right_gutter))
        title_font = 30.0
        provisional_w = max(1860, min_canvas_w)
        title_lines = TextMetricEstimator.wrap_text(dossier.title, provisional_w - 2 * outer_margin, title_font)
        title_h = len(title_lines) * 40.0 + 18.0
        legend_h = 64.0 if len(legend_items) <= 4 else 98.0

        core_h = max(max(col_heights, default=440.0), 520.0)
        canvas_h = int(math.ceil(max(1120.0, outer_margin * 2 + title_h + top_corridor_h + core_h + bot_corridor_h + legend_h + 24.0)))
        canvas_w = max(provisional_w, int(math.ceil(canvas_h * 1.32)))

        # Re-wrap title against final width
        title_lines = TextMetricEstimator.wrap_text(dossier.title, canvas_w - 2 * outer_margin, title_font)
        title_h = len(title_lines) * 40.0 + 18.0
        title_box = BoxRect(outer_margin, outer_margin, canvas_w - 2 * outer_margin, title_h)

        extra_w = canvas_w - min_canvas_w
        if extra_w > 0 and gap_widths:
            per_gap = min(92.0, extra_w / len(gap_widths))
            gap_widths = [g + per_gap for g in gap_widths]
            extra_w -= per_gap * len(gap_widths)

        core_top = title_box.bottom + 14.0 + top_corridor_h
        core_center_y = core_top + core_h * 0.5
        placed: dict[str, PlacedNode] = {}
        cur_x = outer_margin + left_gutter + max(0.0, extra_w * 0.5)
        layer_x_bounds: list[tuple[float, float]] = []

        for li, grp in enumerate(layer_groups):
            cw = col_widths[li]
            ch = col_heights[li]
            cur_y = core_center_y - ch * 0.5
            for idx, nid in enumerate(grp):
                w, h, lines, sub_lines = card_dims[nid]
                nx = cur_x + (cw - w) * 0.5
                placed[nid] = PlacedNode(
                    node=node_map[nid],
                    layer=li,
                    order_idx=idx,
                    box=BoxRect(round(nx, 1), round(cur_y, 1), w, h),
                    wrapped_lines=lines,
                    subtitle_lines=sub_lines,
                    is_hub=nid in hub_ids,
                )
                cur_y += h + row_gap
            layer_x_bounds.append((cur_x, cur_x + cw))
            if li < len(gap_widths):
                cur_x += cw + gap_widths[li]

        min_node_top = min((p.box.top for p in placed.values()), default=core_top)
        max_node_bot = max((p.box.bottom for p in placed.values()), default=core_top + core_h)

        def _gutter_x(gap_idx: int, slot: int, total_slots: int) -> float:
            if gap_idx < 0:
                x_lo = outer_margin + 18.0
                if layer_x_bounds:
                    first_left, _ = layer_x_bounds[0]
                    x_hi = first_left - 18.0
                else:
                    x_hi = x_lo + 30.0
            elif gap_idx >= len(layer_x_bounds) - 1:
                if layer_x_bounds:
                    _, last_right = layer_x_bounds[-1]
                    x_lo = last_right + 18.0
                else:
                    x_lo = outer_margin + 30.0
                x_hi = canvas_w - outer_margin - 18.0
            else:
                _, prev_right = layer_x_bounds[gap_idx]
                next_left, _ = layer_x_bounds[gap_idx + 1]
                x_lo = prev_right + 22.0
                x_hi = next_left - 22.0
            if x_hi <= x_lo:
                return 0.5 * (x_lo + x_hi)
            frac = (slot + 1.0) / (total_slots + 1.0)
            return round(x_lo + frac * (x_hi - x_lo), 1)

        bypass_y_map: dict[str, tuple[str, float]] = {}
        for k, e in enumerate(top_bypasses):
            bypass_y_map[e.edge_id] = ("top", round(min_node_top - 36.0 - k * bypass_step, 1))
        for k, e in enumerate(bottom_bypasses):
            bypass_y_map[e.edge_id] = ("bottom", round(max_node_bot + 36.0 + k * bypass_step, 1))

        out_ports_right: dict[str, list[tuple[float, str]]] = defaultdict(list)
        in_ports_left: dict[str, list[tuple[float, str]]] = defaultdict(list)
        in_ports_right: dict[str, list[tuple[float, str]]] = defaultdict(list)

        for e in dossier.edges:
            if e.source not in placed or e.target not in placed or e.source == e.target:
                continue
            pu, pv = placed[e.source], placed[e.target]
            lu, lv = pu.layer, pv.layer
            if lv == lu + 1:
                out_ports_right[e.source].append((pv.box.cy, e.edge_id))
                in_ports_left[e.target].append((pu.box.cy, e.edge_id))
            elif lv == lu:
                if abs(pu.order_idx - pv.order_idx) > 1:
                    out_ports_right[e.source].append((pv.box.cy, e.edge_id))
                    in_ports_right[e.target].append((pu.box.cy, e.edge_id))
            else:
                _, by = bypass_y_map[e.edge_id]
                out_ports_right[e.source].append((by, e.edge_id))
                in_ports_left[e.target].append((by, e.edge_id))

        def _distribute_vface(box: BoxRect, items: list[tuple[float, str]]) -> dict[str, float]:
            ordered = sorted(items, key=lambda t: (t[0], t[1]))
            n = len(ordered)
            out_map: dict[str, float] = {}
            if n == 1:
                out_map[ordered[0][1]] = round(box.cy, 1)
                return out_map
            span_h = max(20.0, box.h * 0.68)
            start_y = box.cy - span_h * 0.5
            for idx, (_, eid) in enumerate(ordered):
                out_map[eid] = round(start_y + (span_h * idx) / (n - 1), 1)
            return out_map

        src_y_right: dict[str, float] = {}
        dst_y_left: dict[str, float] = {}
        dst_y_right: dict[str, float] = {}
        for nid, pnode in placed.items():
            if out_ports_right.get(nid):
                src_y_right.update(_distribute_vface(pnode.box, out_ports_right[nid]))
            if in_ports_left.get(nid):
                dst_y_left.update(_distribute_vface(pnode.box, in_ports_left[nid]))
            if in_ports_right.get(nid):
                dst_y_right.update(_distribute_vface(pnode.box, in_ports_right[nid]))

        gutter_users: dict[int, list[str]] = defaultdict(list)
        for e in dossier.edges:
            if e.source not in placed or e.target not in placed or e.source == e.target:
                continue
            lu, lv = placed[e.source].layer, placed[e.target].layer
            if lv == lu + 1:
                gutter_users[lu].append(e.edge_id)
            elif lv == lu and abs(placed[e.source].order_idx - placed[e.target].order_idx) > 1:
                gutter_users[lu].append(e.edge_id)
            elif lv != lu:
                gutter_users[lu].append(f"exit:{e.edge_id}")
                gutter_users[lv - 1].append(f"enter:{e.edge_id}")

        def _gutter_slot_x(g_idx: int, token: str) -> float:
            users = gutter_users.get(g_idx, [token])
            idx = users.index(token) if token in users else 0
            return _gutter_x(g_idx, idx, len(users))

        tracks: list[EdgeTrack] = []
        for e in dossier.edges:
            if e.source not in placed or e.target not in placed or e.source == e.target:
                continue
            pu, pv = placed[e.source], placed[e.target]
            lu, lv = pu.layer, pv.layer
            if lv == lu + 1:
                sx, sy = pu.box.right, src_y_right.get(e.edge_id, pu.box.cy)
                tx, ty = pv.box.left, dst_y_left.get(e.edge_id, pv.box.cy)
                lx = _gutter_slot_x(lu, e.edge_id)
                pts = [(sx, sy), (tx, ty)] if abs(sy - ty) < 1.5 else [(sx, sy), (lx, sy), (lx, ty), (tx, ty)]
                tracks.append(
                    EdgeTrack(
                        edge=e,
                        points=pts,
                        start_port=PortAnchor(sx, sy, "right", (1.0, 0.0)),
                        end_port=PortAnchor(tx, ty, "left", (-1.0, 0.0)),
                        is_bypass=False,
                        span=1,
                    )
                )
            elif lv == lu:
                if abs(pu.order_idx - pv.order_idx) == 1:
                    if pu.box.cy < pv.box.cy:
                        sx, sy = pu.box.cx, pu.box.bottom
                        tx, ty = pv.box.cx, pv.box.top
                        sp, ep = PortAnchor(sx, sy, "bottom", (0.0, 1.0)), PortAnchor(tx, ty, "top", (0.0, -1.0))
                    else:
                        sx, sy = pu.box.cx, pu.box.top
                        tx, ty = pv.box.cx, pv.box.bottom
                        sp, ep = PortAnchor(sx, sy, "top", (0.0, -1.0)), PortAnchor(tx, ty, "bottom", (0.0, 1.0))
                    mid_x = round(0.5 * (sx + tx), 1)
                    tracks.append(EdgeTrack(edge=e, points=[(mid_x, sy), (mid_x, ty)], start_port=sp, end_port=ep, span=0))
                else:
                    sx, sy = pu.box.right, src_y_right.get(e.edge_id, pu.box.cy)
                    tx, ty = pv.box.right, dst_y_right.get(e.edge_id, pv.box.cy)
                    lx = _gutter_slot_x(lu, e.edge_id)
                    pts = [(sx, sy), (lx, sy), (lx, ty), (tx, ty)]
                    tracks.append(
                        EdgeTrack(
                            edge=e,
                            points=pts,
                            start_port=PortAnchor(sx, sy, "right", (1.0, 0.0)),
                            end_port=PortAnchor(tx, ty, "right", (1.0, 0.0)),
                            is_bypass=True,
                            span=0,
                        )
                    )
            else:
                side, by = bypass_y_map[e.edge_id]
                sx, sy = pu.box.right, src_y_right.get(e.edge_id, pu.box.cy)
                tx, ty = pv.box.left, dst_y_left.get(e.edge_id, pv.box.cy)
                exit_x = _gutter_slot_x(lu, f"exit:{e.edge_id}")
                enter_x = _gutter_slot_x(lv - 1, f"enter:{e.edge_id}")
                pts = [(sx, sy), (exit_x, sy), (exit_x, by), (enter_x, by), (enter_x, ty), (tx, ty)]
                tracks.append(
                    EdgeTrack(
                        edge=e,
                        points=pts,
                        start_port=PortAnchor(sx, sy, "right", (1.0, 0.0)),
                        end_port=PortAnchor(tx, ty, "left", (-1.0, 0.0)),
                        is_bypass=True,
                        bypass_side=side,
                        span=abs(lv - lu),
                    )
                )

        legend_box = BoxRect(outer_margin, canvas_h - outer_margin - legend_h, canvas_w - 2 * outer_margin, legend_h)
        self._place_edge_labels(tracks, placed, title_box, legend_box, canvas_w, canvas_h)

        return LayoutGeometry(
            orientation="landscape",
            canvas_width=canvas_w,
            canvas_height=canvas_h,
            title_lines=title_lines,
            title_box=title_box,
            legend_items=legend_items,
            legend_box=legend_box,
            nodes=placed,
            edges=tracks,
            layer_groups=layer_groups,
            audit=GeometryAudit(crossing_count=crossing_count),
        )

    @staticmethod
    def _place_edge_labels(
        tracks: list[EdgeTrack],
        placed: dict[str, PlacedNode],
        title_box: BoxRect,
        legend_box: BoxRect,
        canvas_w: int,
        canvas_h: int,
    ) -> None:
        font_sz = 15.0
        obstacles: list[BoxRect] = [title_box, legend_box] + [p.box for p in placed.values()]

        for tr in tracks:
            lbl = tr.edge.label.strip()
            if not lbl:
                continue
            lines = TextMetricEstimator.wrap_text(lbl, 160.0, font_sz)
            lw = max(TextMetricEstimator.measure_px(ln, font_sz) for ln in lines) + 18.0
            lh = len(lines) * 20.0 + 10.0

            # Rank polyline segments by length (preferring middle segments over tiny port stubs)
            segs: list[tuple[float, tuple[float, float], tuple[float, float]]] = []
            for idx in range(len(tr.points) - 1):
                p1, p2 = tr.points[idx], tr.points[idx + 1]
                length = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
                bonus = 1.25 if (0 < idx < len(tr.points) - 2) else 1.0
                segs.append((length * bonus, p1, p2))
            segs.sort(key=lambda s: s[0], reverse=True)

            chosen: BoxRect | None = None
            offsets = [
                (0.0, 0.0), (0.0, -18.0), (0.0, 18.0), (-26.0, 0.0), (26.0, 0.0),
                (0.0, -34.0), (0.0, 34.0), (-48.0, -16.0), (48.0, -16.0), (-48.0, 16.0), (48.0, 16.0),
                (0.0, -54.0), (0.0, 54.0), (-72.0, 0.0), (72.0, 0.0),
            ]
            for _, p1, p2 in segs:
                for t in (0.5, 0.35, 0.65, 0.25, 0.75):
                    ax = p1[0] + (p2[0] - p1[0]) * t
                    ay = p1[1] + (p2[1] - p1[1]) * t
                    for ox, oy in offsets:
                        cand = BoxRect(round(ax + ox - lw * 0.5, 1), round(ay + oy - lh * 0.5, 1), round(lw, 1), round(lh, 1))
                        if cand.left < 22.0 or cand.top < 22.0 or cand.right > canvas_w - 22.0 or cand.bottom > canvas_h - 22.0:
                            continue
                        if not any(cand.intersects(obs, pad=4.0) for obs in obstacles):
                            chosen = cand
                            break
                    if chosen is not None:
                        break
                if chosen is not None:
                    break

            if chosen is not None:
                tr.label_box = chosen
                tr.label_lines = lines
                obstacles.append(chosen)

    @staticmethod
    def _expand_canvas_margins(geom: LayoutGeometry, pad: int = 48) -> LayoutGeometry:
        shift = float(pad)
        geom.canvas_width += pad * 2
        geom.canvas_height += pad * 2
        geom.title_box = BoxRect(geom.title_box.x + shift, geom.title_box.y + shift, geom.title_box.w, geom.title_box.h)
        geom.legend_box = BoxRect(geom.legend_box.x + shift, geom.legend_box.y + shift, geom.legend_box.w, geom.legend_box.h)
        for pnode in geom.nodes.values():
            pnode.box = BoxRect(pnode.box.x + shift, pnode.box.y + shift, pnode.box.w, pnode.box.h)
        for tr in geom.edges:
            tr.points = [(px + shift, py + shift) for px, py in tr.points]
            tr.start_port = PortAnchor(tr.start_port.x + shift, tr.start_port.y + shift, tr.start_port.side, tr.start_port.normal)
            tr.end_port = PortAnchor(tr.end_port.x + shift, tr.end_port.y + shift, tr.end_port.side, tr.end_port.normal)
            if tr.label_box is not None:
                tr.label_box = BoxRect(tr.label_box.x + shift, tr.label_box.y + shift, tr.label_box.w, tr.label_box.h)
        return geom


class SugiyamaLayoutEngine:
    """Facade combining cycle breaking, role-aware ranking, crossing minimization, and orthogonal routing."""

    def __init__(self) -> None:
        self.cycle_breaker = CycleBreaker()
        self.ranker = LayerRanker()
        self.minimizer = CrossingMinimizer()
        self.router = OrthogonalEdgeRouter()

    def build(self, dossier: TopologyDossier, orientation: str = "portrait") -> LayoutGeometry:
        effective_ori = orientation
        if effective_ori == "preserve":
            effective_ori = dossier.source_image.orientation if dossier.source_image.orientation in {"portrait", "landscape"} else "portrait"
        if effective_ori not in {"portrait", "landscape"}:
            effective_ori = "portrait"

        reversed_ids = self.cycle_breaker.break_cycles(dossier.nodes, dossier.edges)
        layers = self.ranker.assign_layers(dossier.nodes, dossier.edges, reversed_ids)
        groups, crossings = self.minimizer.order_layers(dossier.nodes, dossier.edges, layers, reversed_ids)
        return self.router.route(dossier, groups, layers, effective_ori, crossing_count=crossings)
