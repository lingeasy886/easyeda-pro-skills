#!/usr/bin/env python3
"""
Generic Full-Board PCB Component Orientation (90-deg step), Under-2-Pin-Body
Routing, and Tight Silkscreen-Touching Packing Scanner for JLCEDA Pro snapshots.

Inputs:
  snapshot.json : Output of export_pcb_routing_snapshot.js
  --spec        : Optional generic JSON config with keys:
                    gndNets, pwrNets, fixedComponents, differentialPairs,
                    dcdcGroups, filterCapGroups, includeMultiPin, includeFixed

Zero hardcoded project names, UUIDs, net names, coordinates, or designators.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any


SNAP_GRID = 0.05  # mm for endpoint graph matching


def snap_pt(x: float, y: float, grid: float = SNAP_GRID) -> tuple[int, int]:
    return (round(x / grid), round(y / grid))


def dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def manhattan(a: tuple[float, float], b: tuple[float, float]) -> float:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def rotate_pt(
    pt: tuple[float, float], center: tuple[float, float], deg: int
) -> tuple[float, float]:
    rad = math.radians(deg)
    c = math.cos(rad)
    s = math.sin(rad)
    dx = pt[0] - center[0]
    dy = pt[1] - center[1]
    return (center[0] + dx * c - dy * s, center[1] + dx * s + dy * c)


def segments_intersect(
    a1: tuple[float, float],
    a2: tuple[float, float],
    b1: tuple[float, float],
    b2: tuple[float, float],
    eps: float = 1e-6,
) -> bool:
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    if (
        dist(a1, b1) < 1e-3
        or dist(a1, b2) < 1e-3
        or dist(a2, b1) < 1e-3
        or dist(a2, b2) < 1e-3
    ):
        return False
    o1 = orient(a1, a2, b1)
    o2 = orient(a1, a2, b2)
    o3 = orient(b1, b2, a1)
    o4 = orient(b1, b2, a2)
    return (o1 * o2 < -eps) and (o3 * o4 < -eps)


def clip_segment_to_aabb(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
) -> tuple[float, float] | None:
    """Liang-Barsky line clipping returning (t0, t1) in [0, 1] or None."""
    dx = x2 - x1
    dy = y2 - y1
    p = [-dx, dx, -dy, dy]
    q = [x1 - xmin, xmax - x1, y1 - ymin, ymax - y1]
    t0, t1 = 0.0, 1.0
    for pi, qi in zip(p, q):
        if abs(pi) < 1e-12:
            if qi < 0:
                return None
        else:
            r = qi / pi
            if pi < 0:
                if r > t1:
                    return None
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return None
                if r < t1:
                    t1 = r
    if t1 < t0:
        return None
    return (t0, t1)


def is_gnd_net_name(name: str, spec_gnd: set[str]) -> bool:
    if not name:
        return False
    if name in spec_gnd:
        return True
    up = name.upper()
    return (
        up == "GND"
        or up.endswith("GND")
        or up.startswith("GND_")
        or up.endswith("_GND")
        or "VSS" in up
    )


def is_fixed_component(
    ref: str,
    fp: str,
    pads: list[dict[str, Any]],
    spec_fixed: set[str],
    include_multi_pin: bool = False,
) -> bool:
    if ref in spec_fixed:
        return True
    up_ref = ref.upper()
    up_fp = (fp or "").upper()
    # Mechanical / connector / switch / module / mounting hole
    if re.match(r"^(J|JP|CN|CON|P|SW|KEY|BTN|H|MH|M|TP|FID|ANT|X|Y)\d*($|_)", up_ref):
        return True
    if any(
        kw in up_fp
        for kw in (
            "CONN",
            "HDR",
            "USB",
            "SW-",
            "SWITCH",
            "KEY",
            "WIRELM",
            "MODULE",
            "BGA",
            "QFN",
            "LQFP",
            "TSSOP",
            "WSON",
            "DFN",
            "TO-252",
            "TO-263",
            "TO-220",
        )
    ):
        return True
    if any(p.get("isTh") for p in pads):
        return True
    if not include_multi_pin and len(pads) > 3:
        return True
    return False


def infer_component_kind(ref: str, fp: str, pad_count: int) -> str:
    up_ref = ref.upper()
    up_fp = (fp or "").upper()
    if up_ref.startswith("FB") or "BEAD" in up_fp or up_fp.startswith("L0"):
        return "FERRITE_BEAD"
    if up_ref.startswith("L") and not up_ref.startswith("LED"):
        return "INDUCTOR"
    if up_ref.startswith("LED") or "LED" in up_fp:
        return "LED"
    if up_ref.startswith("C"):
        return "CAP"
    if up_ref.startswith("R"):
        return "RES"
    if up_ref.startswith("D"):
        return "DIODE"
    if up_ref.startswith("F"):
        return "FUSE"
    if up_ref.startswith("Q"):
        return "TRANSISTOR"
    if up_ref.startswith("U"):
        return "IC"
    return f"COMP_{pad_count}P"


def component_bbox(pads: list[dict[str, Any]]) -> tuple[float, float, float, float]:
    min_x = min(p["minX"] for p in pads)
    max_x = max(p["maxX"] for p in pads)
    min_y = min(p["minY"] for p in pads)
    max_y = max(p["maxY"] for p in pads)
    return (min_x, max_x, min_y, max_y)


def pad_edge_gap(
    pads_a: list[dict[str, Any]], pads_b: list[dict[str, Any]]
) -> float:
    """Minimum axis-aligned bounding-box distance between pads of A and pads of B."""
    best = float("inf")
    for pa in pads_a:
        for pb in pads_b:
            dx = max(0.0, max(pa["minX"] - pb["maxX"], pb["minX"] - pa["maxX"]))
            dy = max(0.0, max(pa["minY"] - pb["maxY"], pb["minY"] - pa["maxY"]))
            d = math.hypot(dx, dy)
            if d < best:
                best = d
    return best


def comp_bbox_gap(
    pads_a: list[dict[str, Any]], pads_b: list[dict[str, Any]]
) -> float:
    ax0, ax1, ay0, ay1 = component_bbox(pads_a)
    bx0, bx1, by0, by1 = component_bbox(pads_b)
    dx = max(0.0, max(ax0 - bx1, bx0 - ax1))
    dy = max(0.0, max(ay0 - by1, by0 - ay1))
    return math.hypot(dx, dy)


def build_net_graphs(
    tracks: list[dict[str, Any]],
    vias: list[dict[str, Any]],
    pads: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Build per-net geometric connectivity graphs of tracks, vias, and pads."""
    by_net: dict[str, dict[str, Any]] = {}

    def ensure(net: str) -> dict[str, Any]:
        if net not in by_net:
            by_net[net] = {
                "adj": defaultdict(list),  # (layer, gx, gy) -> [(nbr_node, seg_len, track_or_none)]
                "coords": {},
                "vias_by_xy": defaultdict(list),
                "pads": [],
                "tracks": [],
            }
        return by_net[net]

    for p in pads:
        net = p.get("net") or ""
        if not net:
            continue
        ensure(net)["pads"].append(p)

    for v in vias:
        net = v.get("net") or ""
        if not net:
            continue
        g = ensure(net)
        g["vias_by_xy"][snap_pt(v["x"], v["y"])].append(v)

    for t in tracks:
        net = t.get("net") or ""
        if not net:
            continue
        g = ensure(net)
        g["tracks"].append(t)
        layer = int(t["layer"])
        p1 = (float(t["x1"]), float(t["y1"]))
        p2 = (float(t["x2"]), float(t["y2"]))
        seg_len = dist(p1, p2)
        if seg_len < 1e-4:
            continue
        k1 = (layer, *snap_pt(*p1))
        k2 = (layer, *snap_pt(*p2))
        g["coords"][k1] = p1
        g["coords"][k2] = p2
        g["adj"][k1].append((k2, seg_len, t))
        g["adj"][k2].append((k1, seg_len, t))

    # Connect via layers and TH pads across layers at matching XY
    for net, g in by_net.items():
        xy_to_nodes: dict[tuple[int, int], list[tuple[int, int, int]]] = defaultdict(list)
        for node in list(g["coords"].keys()):
            xy_to_nodes[(node[1], node[2])].append(node)

        # Also bridge tracks whose endpoints land inside a via or pad
        for xy, vlist in g["vias_by_xy"].items():
            # find all nodes within 0.25mm of via
            vx, vy = vlist[0]["x"], vlist[0]["y"]
            near = [
                n
                for n, c in g["coords"].items()
                if abs(c[0] - vx) <= 0.25 and abs(c[1] - vy) <= 0.25 and dist(c, (vx, vy)) <= 0.25
            ]
            for i in range(len(near)):
                for j in range(i + 1, len(near)):
                    g["adj"][near[i]].append((near[j], 0.05, None))
                    g["adj"][near[j]].append((near[i], 0.05, None))

        for p in g["pads"]:
            if p.get("isTh"):
                px, py = p["x"], p["y"]
                near = [
                    n
                    for n, c in g["coords"].items()
                    if p["minX"] - 0.15 <= c[0] <= p["maxX"] + 0.15
                    and p["minY"] - 0.15 <= c[1] <= p["maxY"] + 0.15
                ]
                for i in range(len(near)):
                    for j in range(i + 1, len(near)):
                        g["adj"][near[i]].append((near[j], 0.05, None))
                        g["adj"][near[j]].append((near[i], 0.05, None))

    return by_net


def trace_pad_outbound(
    pad: dict[str, Any],
    comp_ref: str,
    comp_center: tuple[float, float],
    comp_pads: list[dict[str, Any]],
    net_graph: dict[str, Any] | None,
    r_anchor: float,
    r_local: float,
) -> dict[str, Any]:
    """
    Walk routed tracks outward from `pad` to find:
      - external anchor point (first external pad / trunk branch / exit past r_anchor)
      - wrap-around metrics (opposite half-plane intrusion, angular sweep, detour ratio)
    """
    px, py = float(pad["x"]), float(pad["y"])
    p_layer = int(pad["layer"])
    result: dict[str, Any] = {
        "hasRoutedTrack": False,
        "anchor": None,
        "anchorKind": None,
        "routedDistToAnchor": 0.0,
        "directDistToAnchor": 0.0,
        "detourRatio": 1.0,
        "angularSweepDeg": 0.0,
        "entersOppositeHalfPlane": False,
        "closerToOtherPad": False,
        "sameLayerExitPts": [],
    }
    if not net_graph:
        return result

    coords = net_graph["coords"]
    adj = net_graph["adj"]

    # Seed nodes: track endpoints inside pad bbox (expanded slightly) on pad layer (or any layer for TH)
    pad_margin = 0.12
    seeds = []
    for node, c in coords.items():
        if not pad.get("isTh") and node[0] != p_layer:
            continue
        if (
            pad["minX"] - pad_margin <= c[0] <= pad["maxX"] + pad_margin
            and pad["minY"] - pad_margin <= c[1] <= pad["maxY"] + pad_margin
        ):
            seeds.append(node)

    # Also check segments crossing into the pad even if endpoints are outside
    if not seeds:
        for t in net_graph["tracks"]:
            if not pad.get("isTh") and int(t["layer"]) != p_layer:
                continue
            clip = clip_segment_to_aabb(
                t["x1"],
                t["y1"],
                t["x2"],
                t["y2"],
                pad["minX"] - 0.05,
                pad["maxX"] + 0.05,
                pad["minY"] - 0.05,
                pad["maxY"] + 0.05,
            )
            if clip is not None:
                k1 = (int(t["layer"]), *snap_pt(t["x1"], t["y1"]))
                k2 = (int(t["layer"]), *snap_pt(t["x2"], t["y2"]))
                if k1 in coords:
                    seeds.append(k1)
                if k2 in coords:
                    seeds.append(k2)

    if not seeds:
        return result

    result["hasRoutedTrack"] = True

    # Build quick lookup of external pads on this net
    ext_pads = [p for p in net_graph["pads"] if p.get("desig") != comp_ref]
    other_comp_pads = [
        p for p in comp_pads if p.get("pad") != pad.get("pad")
    ]

    # Dijkstra from seeds along routed graph
    import heapq

    pq: list[tuple[float, tuple[int, int, int]]] = []
    best_d: dict[tuple[int, int, int], float] = {}
    parent: dict[tuple[int, int, int], tuple[int, int, int] | None] = {}
    for s in seeds:
        d0 = dist(coords[s], (px, py))
        if s not in best_d or d0 < best_d[s]:
            best_d[s] = d0
            parent[s] = None
            heapq.heappush(pq, (d0, s))

    anchor_node = None
    anchor_kind = None
    anchor_pt = None

    # First pass: find nearest external pad, via, or anchor-radius crossing
    visited_local: list[tuple[float, float]] = []
    same_layer_local_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []

    while pq:
        cur_d, u = heapq.heappop(pq)
        if cur_d > best_d.get(u, float("inf")) + 1e-9:
            continue
        uc = coords[u]
        if dist(uc, comp_center) <= r_local * 1.4 and cur_d <= max(r_local * 4.0, 12.0):
            visited_local.append(uc)

        # Check if u lands on an external component pad
        if anchor_node is None and cur_d > 0.15:
            for ep in ext_pads:
                if (
                    ep["minX"] - 0.15 <= uc[0] <= ep["maxX"] + 0.15
                    and ep["minY"] - 0.15 <= uc[1] <= ep["maxY"] + 0.15
                ):
                    anchor_node = u
                    anchor_kind = f"PAD:{ep['desig']}.{ep['pad']}"
                    anchor_pt = (float(ep["x"]), float(ep["y"]))
                    break

        # Check if u is outside r_anchor from comp center (good direction anchor)
        if anchor_node is None and dist(uc, comp_center) >= r_anchor and cur_d >= 0.5:
            anchor_node = u
            anchor_kind = "ROUTE_EXIT"
            anchor_pt = uc

        if cur_d > max(r_local * 4.5, 16.0) and anchor_node is not None:
            continue

        for v, w, seg in adj[u]:
            nd = cur_d + w
            if nd < best_d.get(v, float("inf")) - 1e-9:
                best_d[v] = nd
                parent[v] = u
                heapq.heappush(pq, (nd, v))
            if seg is not None and int(seg["layer"]) == p_layer and cur_d <= r_local * 3.0:
                same_layer_local_segs.append((uc, coords[v]))

    # Fallback anchor: furthest reached node
    if anchor_node is None and best_d:
        anchor_node = max(best_d.keys(), key=lambda n: dist(coords[n], (px, py)))
        anchor_pt = coords[anchor_node]
        anchor_kind = "ROUTE_END"

    if anchor_node is not None and anchor_pt is not None:
        r_dist = best_d[anchor_node]
        d_dist = max(dist((px, py), anchor_pt), 1e-6)
        result["anchor"] = [round(anchor_pt[0], 3), round(anchor_pt[1], 3)]
        result["anchorKind"] = anchor_kind
        result["routedDistToAnchor"] = round(r_dist, 3)
        result["directDistToAnchor"] = round(d_dist, 3)
        result["detourRatio"] = round(r_dist / d_dist, 3)

        # Reconstruct path from seed -> anchor_node and inspect SAME-LAYER wrap-around around comp_center
        path_nodes: list[tuple[int, int, int]] = []
        cur = anchor_node
        while cur is not None:
            path_nodes.append(cur)
            cur = parent.get(cur)
        path_nodes.reverse()

        # Keep only the continuous same-layer prefix leaving the pad (before via layer change)
        same_layer_pts: list[tuple[float, float]] = []
        for nd in path_nodes:
            if not pad.get("isTh") and nd[0] != p_layer:
                break
            same_layer_pts.append(coords[nd])

        # Compute same-layer routed vs direct distance
        sl_routed = sum(
            dist(same_layer_pts[i], same_layer_pts[i + 1])
            for i in range(len(same_layer_pts) - 1)
        )
        sl_direct = (
            max(dist((px, py), same_layer_pts[-1]), 1e-6)
            if len(same_layer_pts) >= 2
            else 0.0
        )
        result["sameLayerRoutedMm"] = round(sl_routed, 3)
        result["sameLayerDirectMm"] = round(sl_direct, 3)
        result["sameLayerDetourRatio"] = (
            round(sl_routed / sl_direct, 3) if sl_direct >= 0.2 else 1.0
        )

        # Sample along same-layer path segments inside r_local to measure angular sweep & opposite half-plane
        pad_vec = (px - comp_center[0], py - comp_center[1])
        pad_vec_len = math.hypot(*pad_vec)
        if pad_vec_len > 0.1 and len(same_layer_pts) >= 2:
            unwrapped_angles: list[float] = []
            prev_ang: float | None = None
            cum_ang = 0.0
            base_ang = math.atan2(pad_vec[1], pad_vec[0])

            for i in range(len(same_layer_pts) - 1):
                a, b = same_layer_pts[i], same_layer_pts[i + 1]
                steps = max(2, int(math.ceil(dist(a, b) / 0.15)))
                for s_i in range(steps + 1):
                    t = s_i / steps
                    qx = a[0] + (b[0] - a[0]) * t
                    qy = a[1] + (b[1] - a[1]) * t
                    dc = dist((qx, qy), comp_center)
                    if dc > r_local * 1.25:
                        continue
                    # Opposite half-plane check (past center toward opposite pad on SAME layer)
                    vx, vy = qx - comp_center[0], qy - comp_center[1]
                    proj = (vx * pad_vec[0] + vy * pad_vec[1]) / pad_vec_len
                    if proj < -0.25 * pad_vec_len and dc <= r_local:
                        result["entersOppositeHalfPlane"] = True
                    # Closer to another pad of same component than to own pad on SAME layer
                    if other_comp_pads and dc <= r_local:
                        d_own = dist((qx, qy), (px, py))
                        d_oth = min(
                            dist((qx, qy), (op["x"], op["y"])) for op in other_comp_pads
                        )
                        if d_oth + 0.15 < d_own and d_oth <= max(pad_vec_len * 1.8, 1.3):
                            result["closerToOtherPad"] = True
                    ang = math.atan2(vy, vx)
                    if prev_ang is None:
                        delta = (ang - base_ang + math.pi) % (2 * math.pi) - math.pi
                        cum_ang = delta
                    else:
                        delta = (ang - prev_ang + math.pi) % (2 * math.pi) - math.pi
                        cum_ang += delta
                    prev_ang = ang
                    unwrapped_angles.append(cum_ang)

            if unwrapped_angles:
                sweep = max(unwrapped_angles) - min(unwrapped_angles)
                result["angularSweepDeg"] = round(math.degrees(sweep), 1)

    return result


def scan_orientations(
    snap: dict[str, Any],
    net_graphs: dict[str, dict[str, Any]],
    spec: dict[str, Any],
) -> list[dict[str, Any]]:
    spec_gnd = set(spec.get("gndNets", []))
    spec_fixed = set(spec.get("fixedComponents", []))
    include_multi = bool(spec.get("includeMultiPin", False))
    include_fixed = bool(spec.get("includeFixed", False))

    comps_by_ref = {c["desig"]: c for c in snap.get("components", [])}
    pads_by_ref: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in snap.get("pads", []):
        if p.get("desig"):
            pads_by_ref[p["desig"]].append(p)

    findings: list[dict[str, Any]] = []

    for ref in sorted(pads_by_ref.keys()):
        pads = pads_by_ref[ref]
        if len(pads) < 2:
            continue
        comp = comps_by_ref.get(ref, {})
        fp = comp.get("footprint", "")
        if not include_fixed and is_fixed_component(ref, fp, pads, spec_fixed, include_multi):
            continue

        min_x, max_x, min_y, max_y = component_bbox(pads)
        cx = 0.5 * (min_x + max_x)
        cy = 0.5 * (min_y + max_y)
        center = (cx, cy)
        body_diag = math.hypot(max_x - min_x, max_y - min_y)
        r_anchor = max(body_diag * 1.15, 2.0)
        r_local = max(body_diag * 1.65, 2.6)

        kind = infer_component_kind(ref, fp, len(pads))

        # Trace each pad
        pad_infos = []
        for p in pads:
            net = p.get("net") or ""
            is_gnd = is_gnd_net_name(net, spec_gnd)
            trace_info = trace_pad_outbound(
                p, ref, center, pads, net_graphs.get(net), r_anchor, r_local
            )
            pad_infos.append(
                {
                    "pad": p["pad"],
                    "net": net,
                    "isGnd": is_gnd,
                    "pos": (float(p["x"]), float(p["y"])),
                    "trace": trace_info,
                }
            )

        # Need at least one active routed anchor to evaluate orientation
        active_infos = [
            pi
            for pi in pad_infos
            if pi["trace"]["anchor"] is not None
            and (
                not pi["isGnd"]
                or pi["trace"]["routedDistToAnchor"] >= 1.2
                or pi["trace"]["entersOppositeHalfPlane"]
            )
        ]
        if not active_infos:
            continue

        # Evaluate 0, 90, 180, 270 degree rotations
        def eval_rot(delta_deg: int) -> dict[str, Any]:
            rot_pos = {
                pi["pad"]: rotate_pt(pi["pos"], center, delta_deg) for pi in pad_infos
            }
            total_cost = 0.0
            backtracks = 0
            for pi in active_infos:
                w = 0.45 if pi["isGnd"] else 1.0
                rp = rot_pos[pi["pad"]]
                anc = tuple(pi["trace"]["anchor"])
                d_euc = dist(rp, anc)
                d_man = manhattan(rp, anc)
                total_cost += w * (0.6 * d_euc + 0.4 * d_man)
                pv = (rp[0] - cx, rp[1] - cy)
                av = (anc[0] - rp[0], anc[1] - rp[1])
                pvl = math.hypot(*pv)
                avl = math.hypot(*av)
                if pvl > 0.1 and avl > 0.25:
                    cos_ang = (pv[0] * av[0] + pv[1] * av[1]) / (pvl * avl)
                    if cos_ang < -0.35:
                        backtracks += 1

            crosses = 0
            # Check pairwise segment crossing for 2-pin or 3-pin
            active_list = [pi for pi in active_infos if not pi["isGnd"]]
            if len(active_list) == 2:
                a_pi, b_pi = active_list[0], active_list[1]
                a1 = rot_pos[a_pi["pad"]]
                a2 = tuple(a_pi["trace"]["anchor"])
                b1 = rot_pos[b_pi["pad"]]
                b2 = tuple(b_pi["trace"]["anchor"])
                if segments_intersect(a1, a2, b1, b2):
                    crosses += 1
                # Also check if a1->a2 passes over b1 (reversed 180deg orientation)
                if len(pads) == 2:
                    mid_seg_cross = segments_intersect(
                        a1, a2, center, b1
                    ) or segments_intersect(b1, b2, center, a1)
                    if mid_seg_cross:
                        crosses += 1

            return {
                "deltaDeg": delta_deg,
                "cost": round(total_cost, 3),
                "crosses": crosses,
                "backtracks": backtracks,
            }

        evals = {deg: eval_rot(deg) for deg in (0, 90, 180, 270)}
        e0 = evals[0]

        # Check explicit SAME-LAYER wrap-around in current routed paths
        wrap_pads = []
        for pi in pad_infos:
            tr = pi["trace"]
            sl_det = tr.get("sameLayerDetourRatio", 1.0)
            sl_exc = tr.get("sameLayerRoutedMm", 0.0) - tr.get("sameLayerDirectMm", 0.0)
            is_wrap = (
                tr["hasRoutedTrack"]
                and (
                    (tr["entersOppositeHalfPlane"] and tr["angularSweepDeg"] >= 115.0)
                    or (tr["closerToOtherPad"] and sl_det >= 1.40 and sl_exc >= 0.45)
                    or (tr["angularSweepDeg"] >= 145.0 and sl_exc >= 0.65)
                )
            )
            if is_wrap:
                wrap_pads.append(
                    {
                        "pad": pi["pad"],
                        "net": pi["net"],
                        "sweepDeg": tr["angularSweepDeg"],
                        "detourRatio": sl_det,
                        "routedMm": tr.get("sameLayerRoutedMm", tr["routedDistToAnchor"]),
                        "directMm": tr.get("sameLayerDirectMm", tr["directDistToAnchor"]),
                        "entersOppositeHalfPlane": tr["entersOppositeHalfPlane"],
                        "closerToOtherPad": tr["closerToOtherPad"],
                    }
                )

        # Pick best candidate rotation
        best_deg = min(
            (0, 90, 180, 270),
            key=lambda d: (
                evals[d]["crosses"],
                evals[d]["backtracks"],
                evals[d]["cost"] + (0.20 if d != 0 else 0.0),
            ),
        )
        eb = evals[best_deg]
        saving = round(e0["cost"] - eb["cost"], 3)
        rel_saving = saving / max(e0["cost"], 1e-6)

        severity = None
        reason = []
        if wrap_pads and best_deg != 0 and saving >= 0.30:
            severity = "HIGH"
            reason.append("ROUTED_WRAP_AROUND")
        elif e0["crosses"] > eb["crosses"] and best_deg != 0 and saving >= 0.35:
            severity = "HIGH"
            reason.append("PAD_CONNECTION_CROSSING")
        elif (
            best_deg != 0
            and eb["backtracks"] < e0["backtracks"]
            and (saving >= 0.65 or (rel_saving >= 0.22 and saving >= 0.45))
        ):
            severity = "MEDIUM"
            reason.append("REDUCES_BACKTRACK_AND_LENGTH")
        elif best_deg != 0 and saving >= 1.10 and rel_saving >= 0.25:
            severity = "LOW"
            reason.append("SHORTER_FLOW")

        if severity:
            cur_rot = comp.get("rot", comp.get("rotation", 0))
            rec_rot = (int(round(cur_rot)) + best_deg) % 360
            findings.append(
                {
                    "ref": ref,
                    "kind": kind,
                    "footprint": fp,
                    "posMm": [round(cx, 3), round(cy, 3)],
                    "currentRotDeg": cur_rot,
                    "recommendedDeltaDeg": best_deg,
                    "recommendedRotDeg": rec_rot,
                    "severity": severity,
                    "reasons": reason,
                    "wireCostCurrentMm": e0["cost"],
                    "wireCostBestMm": eb["cost"],
                    "wireSavingMm": saving,
                    "crossesCurrent": e0["crosses"],
                    "crossesBest": eb["crosses"],
                    "backtracksCurrent": e0["backtracks"],
                    "backtracksBest": eb["backtracks"],
                    "wrapPads": wrap_pads,
                    "polarityNote": (
                        "Polarized/active part: check pinout/polarity orientation"
                        if kind in ("DIODE", "LED", "TRANSISTOR", "IC")
                        else None
                    ),
                    "padAnchors": [
                        {
                            "pad": pi["pad"],
                            "net": pi["net"],
                            "anchor": pi["trace"]["anchor"],
                            "anchorKind": pi["trace"]["anchorKind"],
                            "routedMm": pi["trace"]["routedDistToAnchor"],
                            "directMm": pi["trace"]["directDistToAnchor"],
                        }
                        for pi in pad_infos
                    ],
                }
            )

    sev_rank = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    findings.sort(
        key=lambda f: (sev_rank.get(f["severity"], 9), -len(f["wrapPads"]), -f["wireSavingMm"], f["ref"])
    )
    return findings


def scan_under_2pin_tracks(snap: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Scan ALL 2-pin SMD components (R, C, L, FB, D, F, all package sizes) for
    same-layer tracks passing underneath the component body between its two pads.
    """
    comps_by_ref = {c["desig"]: c for c in snap.get("components", [])}
    pads_by_ref: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in snap.get("pads", []):
        if p.get("desig"):
            pads_by_ref[p["desig"]].append(p)

    tracks = snap.get("tracks", [])
    findings: list[dict[str, Any]] = []

    for ref in sorted(pads_by_ref.keys()):
        pads = pads_by_ref[ref]
        if len(pads) != 2 or any(p.get("isTh") for p in pads):
            continue
        comp = comps_by_ref.get(ref, {})
        fp = comp.get("footprint", "")
        kind = infer_component_kind(ref, fp, 2)
        p1, p2 = pads[0], pads[1]
        layer = int(p1["layer"])
        if int(p2["layer"]) != layer:
            continue

        # Local coordinate frame along p1 -> p2
        cx = 0.5 * (p1["x"] + p2["x"])
        cy = 0.5 * (p1["y"] + p2["y"])
        dx = p2["x"] - p1["x"]
        dy = p2["y"] - p1["y"]
        pitch = math.hypot(dx, dy)
        if pitch < 0.2:
            continue
        ux, uy = dx / pitch, dy / pitch
        vx, vy = -uy, ux

        def to_local(x: float, y: float) -> tuple[float, float]:
            rx, ry = x - cx, y - cy
            return (rx * ux + ry * uy, rx * vx + ry * vy)

        # Project pad corners into local (u, v) to determine inner gap between pads
        def pad_uv_bounds(p):
            corners = [
                (p["minX"], p["minY"]),
                (p["maxX"], p["minY"]),
                (p["maxX"], p["maxY"]),
                (p["minX"], p["maxY"]),
            ]
            us = [to_local(x, y)[0] for x, y in corners]
            vs = [to_local(x, y)[1] for x, y in corners]
            return min(us), max(us), min(vs), max(vs)

        u1_min, u1_max, v1_min, v1_max = pad_uv_bounds(p1)
        u2_min, u2_max, v2_min, v2_max = pad_uv_bounds(p2)
        if u1_max > u2_min:
            # pads overlap along u (unusual), use center band
            gap_u_min = -0.15 * pitch
            gap_u_max = 0.15 * pitch
        else:
            gap_u_min = u1_max + 0.02
            gap_u_max = u2_min - 0.02

        if gap_u_max - gap_u_min < 0.06:
            gap_u_min = -0.12 * pitch
            gap_u_max = 0.12 * pitch

        body_v_min = min(v1_min, v2_min)
        body_v_max = max(v1_max, v2_max)
        # Full component body outer u span
        body_u_min = min(u1_min, u2_min)
        body_u_max = max(u1_max, u2_max)

        pad_nets = {p1.get("net") or "", p2.get("net") or ""}

        for t in tracks:
            if int(t["layer"]) != layer:
                continue
            # Quick bbox reject
            w_half = float(t["widthMm"]) * 0.5
            if (
                max(t["x1"], t["x2"]) + w_half < min(p1["minX"], p2["minX"])
                or min(t["x1"], t["x2"]) - w_half > max(p1["maxX"], p2["maxX"])
                or max(t["y1"], t["y2"]) + w_half < min(p1["minY"], p2["minY"])
                or min(t["y1"], t["y2"]) - w_half > max(p1["maxY"], p2["maxY"])
            ):
                continue

            lu1, lv1 = to_local(t["x1"], t["y1"])
            lu2, lv2 = to_local(t["x2"], t["y2"])
            seg_len = math.hypot(lu2 - lu1, lv2 - lv1)
            if seg_len < 1e-4:
                continue

            t_net = t.get("net") or ""
            is_foreign = t_net not in pad_nets

            if is_foreign:
                # Foreign net intersecting ANY part of the body footprint
                clip = clip_segment_to_aabb(
                    lu1, lv1, lu2, lv2, body_u_min, body_u_max, body_v_min, body_v_max
                )
                if clip is not None:
                    inside_len = (clip[1] - clip[0]) * seg_len
                    if inside_len >= 0.05:
                        findings.append(
                            {
                                "ref": ref,
                                "kind": kind,
                                "footprint": fp,
                                "posMm": [round(cx, 3), round(cy, 3)],
                                "layer": layer,
                                "category": "FOREIGN_NET_UNDER_2PIN",
                                "trackId": t.get("id"),
                                "trackNet": t_net,
                                "trackWidthMm": t["widthMm"],
                                "lengthUnderBodyMm": round(inside_len, 3),
                                "seg": [
                                    [round(t["x1"], 3), round(t["y1"], 3)],
                                    [round(t["x2"], 3), round(t["y2"], 3)],
                                ],
                            }
                        )
            else:
                # Same-net track ducking inward into the body gap between the two pads
                clip = clip_segment_to_aabb(
                    lu1, lv1, lu2, lv2, gap_u_min, gap_u_max, body_v_min, body_v_max
                )
                if clip is not None:
                    inside_len = (clip[1] - clip[0]) * seg_len
                    # Require meaningful intrusion into the gap between pads (not just 0.04mm pad-edge touch)
                    mid_t = 0.5 * (clip[0] + clip[1])
                    mid_u = lu1 + (lu2 - lu1) * mid_t
                    # Determine which pad owns this net
                    own_pads = [p for p in (p1, p2) if (p.get("net") or "") == t_net]
                    if len(own_pads) == 1:
                        own_u = to_local(own_pads[0]["x"], own_pads[0]["y"])[0]
                        # Intrusion depth from own pad's inner edge into the inter-pad gap
                        inner_edge_u = gap_u_min if own_u < 0 else gap_u_max
                        intrusion = abs(mid_u - inner_edge_u)
                    else:
                        intrusion = inside_len
                    if inside_len >= 0.15 and intrusion >= 0.08:
                        findings.append(
                            {
                                "ref": ref,
                                "kind": kind,
                                "footprint": fp,
                                "posMm": [round(cx, 3), round(cy, 3)],
                                "layer": layer,
                                "category": "SAME_NET_UNDER_2PIN_BODY",
                                "trackId": t.get("id"),
                                "trackNet": t_net,
                                "trackWidthMm": t["widthMm"],
                                "lengthUnderBodyMm": round(inside_len, 3),
                                "seg": [
                                    [round(t["x1"], 3), round(t["y1"], 3)],
                                    [round(t["x2"], 3), round(t["y2"], 3)],
                                ],
                            }
                        )

    findings.sort(
        key=lambda f: (
            0 if f["category"] == "FOREIGN_NET_UNDER_2PIN" else 1,
            f["ref"],
            -f["lengthUnderBodyMm"],
        )
    )
    return findings


def scan_tight_packing(
    snap: dict[str, Any], spec: dict[str, Any]
) -> dict[str, Any]:
    """
    Scan tight silkscreen-touching packing for:
      1) DC-DC switching blocks (auto-discovered around power inductors L* or spec.dcdcGroups)
      2) Parallel / grouped filter & decoupling capacitor banks
      3) Differential-pair series passives
    """
    spec_gnd = set(spec.get("gndNets", []))
    comps_by_ref = {c["desig"]: c for c in snap.get("components", [])}
    pads_by_ref: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in snap.get("pads", []):
        if p.get("desig"):
            pads_by_ref[p["desig"]].append(p)

    comp_centers: dict[str, tuple[float, float]] = {}
    comp_nets: dict[str, set[str]] = {}
    for ref, pads in pads_by_ref.items():
        bx0, bx1, by0, by1 = component_bbox(pads)
        comp_centers[ref] = (0.5 * (bx0 + bx1), 0.5 * (by0 + by1))
        comp_nets[ref] = {p.get("net") or "" for p in pads if p.get("net")}

    # --- 1. Multi-cap filter / decoupling banks ---
    cap_refs = [
        ref
        for ref, pads in pads_by_ref.items()
        if len(pads) == 2
        and not any(p.get("isTh") for p in pads)
        and infer_component_kind(ref, comps_by_ref.get(ref, {}).get("footprint", ""), 2)
        == "CAP"
    ]
    by_rail_pair: dict[tuple[str, str], list[str]] = defaultdict(list)
    for ref in cap_refs:
        nets = [p.get("net") or "" for p in pads_by_ref[ref]]
        gnds = [n for n in nets if is_gnd_net_name(n, spec_gnd)]
        non_gnds = [n for n in nets if n and not is_gnd_net_name(n, spec_gnd)]
        if len(gnds) == 1 and len(non_gnds) == 1:
            by_rail_pair[(non_gnds[0], gnds[0])].append(ref)

    filter_cap_banks = []
    for (rail, gnd), refs in sorted(by_rail_pair.items()):
        if len(refs) < 2:
            continue
        # Connected components within 8.5 mm center distance
        visited = set()
        for r0 in sorted(refs):
            if r0 in visited:
                continue
            cluster = []
            q = deque([r0])
            visited.add(r0)
            while q:
                u = q.popleft()
                cluster.append(u)
                for v in refs:
                    if v not in visited and dist(comp_centers[u], comp_centers[v]) <= 8.5:
                        visited.add(v)
                        q.append(v)
            if len(cluster) >= 2:
                cluster.sort()
                # Compute MST nearest-neighbor pad gaps inside cluster
                pair_gaps = []
                for i in range(len(cluster)):
                    best_nb = None
                    best_g = float("inf")
                    for j in range(len(cluster)):
                        if i == j:
                            continue
                        g = pad_edge_gap(pads_by_ref[cluster[i]], pads_by_ref[cluster[j]])
                        if g < best_g:
                            best_g = g
                            best_nb = cluster[j]
                    pair_gaps.append(
                        {
                            "ref": cluster[i],
                            "footprint": comps_by_ref.get(cluster[i], {}).get("footprint", ""),
                            "nearestPeer": best_nb,
                            "padEdgeGapMm": round(best_g, 3),
                            "silkTouching": best_g <= 0.65,
                        }
                    )
                loose = [pg for pg in pair_gaps if not pg["silkTouching"]]
                filter_cap_banks.append(
                    {
                        "railNet": rail,
                        "gndNet": gnd,
                        "members": cluster,
                        "allSilkTouching": len(loose) == 0,
                        "maxNearestPadGapMm": round(
                            max(pg["padEdgeGapMm"] for pg in pair_gaps), 3
                        ),
                        "details": pair_gaps,
                    }
                )

    # --- 2. Differential-pair series passives ---
    diff_passive_pairs = []
    seen_diff_pairs = set()
    for dp in spec.get("differentialPairs", []):
        p_net = dp.get("positive")
        n_net = dp.get("negative")
        if not p_net or not n_net:
            continue
        p_passives = [
            r
            for r, pads in pads_by_ref.items()
            if len(pads) == 2
            and p_net in comp_nets[r]
            and infer_component_kind(r, comps_by_ref.get(r, {}).get("footprint", ""), 2)
            in ("RES", "CAP", "FERRITE_BEAD", "INDUCTOR")
        ]
        n_passives = [
            r
            for r, pads in pads_by_ref.items()
            if len(pads) == 2
            and n_net in comp_nets[r]
            and infer_component_kind(r, comps_by_ref.get(r, {}).get("footprint", ""), 2)
            in ("RES", "CAP", "FERRITE_BEAD", "INDUCTOR")
        ]
        for rp in p_passives:
            for rn in n_passives:
                if rp == rn:
                    continue
                if comps_by_ref.get(rp, {}).get("footprint") != comps_by_ref.get(rn, {}).get(
                    "footprint"
                ):
                    continue
                cd = dist(comp_centers[rp], comp_centers[rn])
                if cd <= 5.0:
                    key = tuple(sorted((rp, rn)))
                    if key in seen_diff_pairs:
                        continue
                    seen_diff_pairs.add(key)
                    pg = pad_edge_gap(pads_by_ref[rp], pads_by_ref[rn])
                    bg = comp_bbox_gap(pads_by_ref[rp], pads_by_ref[rn])
                    diff_passive_pairs.append(
                        {
                            "diffPairName": dp.get("name", f"{p_net}/{n_net}"),
                            "refs": [rp, rn],
                            "footprint": comps_by_ref.get(rp, {}).get("footprint", ""),
                            "centerDistMm": round(cd, 3),
                            "padEdgeGapMm": round(pg, 3),
                            "bboxGapMm": round(bg, 3),
                            "silkTouching": pg <= 0.60,
                        }
                    )

    # --- 3. DC-DC switching power blocks ---
    dcdc_blocks = []
    power_inductors = [
        ref
        for ref, pads in pads_by_ref.items()
        if len(pads) == 2
        and infer_component_kind(ref, comps_by_ref.get(ref, {}).get("footprint", ""), 2)
        == "INDUCTOR"
    ]
    fills = snap.get("copperFills", [])
    for ind in sorted(power_inductors):
        ind_nets = [n for n in comp_nets[ind] if not is_gnd_net_name(n, spec_gnd)]
        ind_c = comp_centers[ind]
        # Find switching IC / diode / caps directly sharing inductor nets within 14 mm
        direct_members = {ind}
        for ref, nets in comp_nets.items():
            if ref == ind:
                continue
            if dist(comp_centers[ref], ind_c) > 14.0:
                continue
            if any(n in nets for n in ind_nets):
                kind = infer_component_kind(ref, comps_by_ref.get(ref, {}).get("footprint", ""), len(pads_by_ref[ref]))
                if kind in ("IC", "DIODE", "CAP", "RES", "FERRITE_BEAD", "TRANSISTOR"):
                    direct_members.add(ref)
        # Expand 1 hop from switching ICs in direct_members to pull in their input caps, boot cap, feedback dividers
        ics = [
            r
            for r in direct_members
            if infer_component_kind(r, comps_by_ref.get(r, {}).get("footprint", ""), len(pads_by_ref[r]))
            == "IC"
        ]
        all_members = set(direct_members)
        for ic in ics:
            ic_nets = {n for n in comp_nets[ic] if not is_gnd_net_name(n, spec_gnd)}
            for ref, nets in comp_nets.items():
                if ref in all_members:
                    continue
                if dist(comp_centers[ref], comp_centers[ic]) > 10.0:
                    continue
                if any(n in nets for n in ic_nets):
                    kind = infer_component_kind(ref, comps_by_ref.get(ref, {}).get("footprint", ""), len(pads_by_ref[ref]))
                    if kind in ("CAP", "RES", "DIODE", "FERRITE_BEAD", "TRANSISTOR"):
                        all_members.add(ref)

        member_list = sorted(all_members)
        member_gaps = []
        for m in member_list:
            if m == ind:
                continue
            g_ind = pad_edge_gap(pads_by_ref[m], pads_by_ref[ind])
            nearest_peer = min(
                (o for o in member_list if o != m),
                key=lambda o: pad_edge_gap(pads_by_ref[m], pads_by_ref[o]),
            )
            g_peer = pad_edge_gap(pads_by_ref[m], pads_by_ref[nearest_peer])
            member_gaps.append(
                {
                    "ref": m,
                    "kind": infer_component_kind(
                        m, comps_by_ref.get(m, {}).get("footprint", ""), len(pads_by_ref[m])
                    ),
                    "footprint": comps_by_ref.get(m, {}).get("footprint", ""),
                    "nearestPeer": nearest_peer,
                    "nearestPadGapMm": round(g_peer, 3),
                    "gapToInductorMm": round(g_ind, 3),
                    "silkTouchingPeer": g_peer <= 0.70,
                }
            )
        # Count copper fills associated with this block's nets
        block_nets = set()
        for m in member_list:
            block_nets.update(comp_nets[m])
        block_fills = [
            f
            for f in fills
            if (f.get("net") or "") in block_nets
            and not is_gnd_net_name(f.get("net") or "", spec_gnd)
        ]
        loose_members = [mg for mg in member_gaps if not mg["silkTouchingPeer"]]
        dcdc_blocks.append(
            {
                "inductor": ind,
                "inductorFootprint": comps_by_ref.get(ind, {}).get("footprint", ""),
                "inductorNets": sorted(ind_nets),
                "controllerICs": sorted(ics),
                "members": member_list,
                "copperFillCount": len(block_fills),
                "looseMemberCount": len(loose_members),
                "maxNearestPadGapMm": round(
                    max((mg["nearestPadGapMm"] for mg in member_gaps), default=0.0), 3
                ),
                "memberGaps": member_gaps,
            }
        )

    return {
        "dcdcBlocks": dcdc_blocks,
        "filterCapBanks": filter_cap_banks,
        "diffPassivePairs": diff_passive_pairs,
    }


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Full-board 90-deg orientation, under-2-pin routing, and tight packing scanner"
    )
    ap.add_argument("snapshot", help="Path to PCB routing snapshot JSON")
    ap.add_argument("--spec", help="Optional generic JSON spec file")
    ap.add_argument("--out", help="Optional output JSON report path")
    ap.add_argument(
        "--include-multi-pin",
        action="store_true",
        help="Also scan >3-pin non-fixed ICs for 90-deg orientation opportunities",
    )
    ap.add_argument(
        "--include-fixed",
        action="store_true",
        help="Include connectors/switches/TH parts in orientation scan",
    )
    args = ap.parse_args()

    snap = json.loads(Path(args.snapshot).read_text(encoding="utf-8"))
    if "value" in snap and isinstance(snap["value"], dict) and "tracks" in snap["value"]:
        snap = snap["value"]

    spec: dict[str, Any] = {}
    if args.spec:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    if args.include_multi_pin:
        spec["includeMultiPin"] = True
    if args.include_fixed:
        spec["includeFixed"] = True

    net_graphs = build_net_graphs(
        snap.get("tracks", []), snap.get("vias", []), snap.get("pads", [])
    )

    orient_findings = scan_orientations(snap, net_graphs, spec)
    under_2pin = scan_under_2pin_tracks(snap)
    packing = scan_tight_packing(snap, spec)

    report = {
        "meta": {
            "pcbUuid": snap.get("pcbUuid") or snap.get("meta", {}).get("pcbUuid"),
            "componentCount": len(snap.get("components", [])),
            "padCount": len(snap.get("pads", [])),
            "trackCount": len(snap.get("tracks", [])),
            "viaCount": len(snap.get("vias", [])),
        },
        "summary": {
            "orientationCandidatesTotal": len(orient_findings),
            "orientationHigh": sum(1 for f in orient_findings if f["severity"] == "HIGH"),
            "orientationMedium": sum(1 for f in orient_findings if f["severity"] == "MEDIUM"),
            "orientationLow": sum(1 for f in orient_findings if f["severity"] == "LOW"),
            "under2PinTracksTotal": len(under_2pin),
            "under2PinForeignNet": sum(
                1 for f in under_2pin if f["category"] == "FOREIGN_NET_UNDER_2PIN"
            ),
            "under2PinSameNet": sum(
                1 for f in under_2pin if f["category"] == "SAME_NET_UNDER_2PIN_BODY"
            ),
            "dcdcBlockCount": len(packing["dcdcBlocks"]),
            "dcdcLooseMemberTotal": sum(
                b["looseMemberCount"] for b in packing["dcdcBlocks"]
            ),
            "filterCapBankCount": len(packing["filterCapBanks"]),
            "filterCapBanksNotTouching": sum(
                1 for b in packing["filterCapBanks"] if not b["allSilkTouching"]
            ),
            "diffPassivePairCount": len(packing["diffPassivePairs"]),
            "diffPassivePairsNotTouching": sum(
                1 for p in packing["diffPassivePairs"] if not p["silkTouching"]
            ),
        },
        "orientationFindings": orient_findings,
        "under2PinFindings": under_2pin,
        "packingAudit": packing,
    }

    if args.out:
        Path(args.out).write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    s = report["summary"]
    print("=" * 72)
    print(f"FULL-BOARD ORIENTATION, UNDER-2-PIN & TIGHT-PACKING SCAN  ({report['meta']['pcbUuid']})")
    print("=" * 72)
    print(
        f"[1] 90-DEG ORIENTATION SCAN: {s['orientationCandidatesTotal']} candidates "
        f"(HIGH={s['orientationHigh']}, MEDIUM={s['orientationMedium']}, LOW={s['orientationLow']})"
    )
    for f in orient_findings[:25]:
        wtxt = f" WRAP={[(w['pad'], w['net'], str(w['sweepDeg'])+'deg') for w in f['wrapPads']]}" if f["wrapPads"] else ""
        print(
            f"  [{f['severity']:6s}] {f['ref']:8s} ({f['footprint']}) @ {f['posMm']} "
            f"rot {f['currentRotDeg']} -> {f['recommendedRotDeg']} (Δ{f['recommendedDeltaDeg']}°) "
            f"save={f['wireSavingMm']}mm {f['reasons']}{wtxt}"
        )

    print(
        f"\n[2] TRACKS UNDER 2-PIN COMPONENTS (ALL R/C/L/FB/D/F): {s['under2PinTracksTotal']} hits "
        f"(FOREIGN={s['under2PinForeignNet']}, SAME_NET_UNDER_BODY={s['under2PinSameNet']})"
    )
    for f in under_2pin[:25]:
        print(
            f"  [{f['category']:24s}] {f['ref']:8s} ({f['footprint']}) L{f['layer']} "
            f"net={f['trackNet']} lenUnder={f['lengthUnderBodyMm']}mm seg={f['seg']}"
        )

    print(
        f"\n[3] TIGHT SILKSCREEN-TOUCHING PACKING:"
    )
    print(f"  3A. DC-DC Blocks ({s['dcdcBlockCount']} blocks, looseMembers={s['dcdcLooseMemberTotal']}):")
    for b in packing["dcdcBlocks"]:
        loose = [
            f"{m['ref']}({m['nearestPadGapMm']}mm->{m['nearestPeer']})"
            for m in b["memberGaps"]
            if not m["silkTouchingPeer"]
        ]
        print(
            f"    Inductor {b['inductor']} ({b['inductorFootprint']}) ICs={b['controllerICs']} "
            f"members={len(b['members'])} fills={b['copperFillCount']} maxGap={b['maxNearestPadGapMm']}mm "
            f"loose={loose}"
        )
    print(
        f"  3B. Multi-Cap Filter Banks ({s['filterCapBankCount']} banks, notTouching={s['filterCapBanksNotTouching']}):"
    )
    for b in packing["filterCapBanks"]:
        status = "TIGHT" if b["allSilkTouching"] else "LOOSE"
        gaps = [f"{d['ref']}({d['padEdgeGapMm']}mm->{d['nearestPeer']})" for d in b["details"]]
        print(f"    [{status:5s}] {b['railNet']}/{b['gndNet']} {b['members']} gaps={gaps}")
    print(
        f"  3C. Diff-Pair Series Passives ({s['diffPassivePairCount']} pairs, notTouching={s['diffPassivePairsNotTouching']}):"
    )
    for p in packing["diffPassivePairs"]:
        status = "TIGHT" if p["silkTouching"] else "LOOSE"
        print(
            f"    [{status:5s}] {p['diffPairName']} {p['refs']} ({p['footprint']}) "
            f"centerDist={p['centerDistMm']}mm padGap={p['padEdgeGapMm']}mm"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
