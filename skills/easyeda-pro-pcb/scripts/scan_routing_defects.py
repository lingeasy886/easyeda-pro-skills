#!/usr/bin/env python3
"""
Generic Full-Board PCB Routing Defect Scanner for JLCEDA Pro snapshots.

Scans ALL nets, tracks, and vias across 5 universal engineering checks:
  1. Dead-End Track Stubs ("无头线") via recursive endpoint peeling + safe delete ID list
  2. Local Detour / Zigzag Chains (including sliding windows inside longer trunks)
  3. Suboptimal Via Placement (vias causing avoidable 2-layer detour / backtrack)
  4. Differential-Pair Wide Uncoupled Launches (pads/vias not converging early at 45-deg)
  5. Power-Layer Copper-Strip & Multi-Via Opportunities

Zero hardcoded project names, UUIDs, net names, coordinates, or designators.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any


SNAP_GRID = 0.05


def snap_pt(x: float, y: float, grid: float = SNAP_GRID) -> tuple[int, int]:
    return (round(x / grid), round(y / grid))


def dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def pt_seg_dist(
    px: float, py: float, x1: float, y1: float, x2: float, y2: float
) -> tuple[float, float]:
    vx, vy = x2 - x1, y2 - y1
    l2 = vx * vx + vy * vy
    if l2 < 1e-12:
        return math.hypot(px - x1, py - y1), 0.0
    u = max(0.0, min(1.0, ((px - x1) * vx + (py - y1) * vy) / l2))
    return math.hypot(px - (x1 + u * vx), py - (y1 + u * vy)), u


def is_gnd_net(name: str, spec_gnd: set[str]) -> bool:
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


def point_is_anchored(
    pt: tuple[float, float],
    net: str,
    layer: int,
    pads_by_net: dict[str, list[dict[str, Any]]],
    vias_by_net: dict[str, list[dict[str, Any]]],
    fills_by_net_layer: dict[tuple[str, int], list[dict[str, Any]]],
) -> str | None:
    px, py = pt
    for p in pads_by_net.get(net, []):
        if not p.get("isTh") and int(p["layer"]) != layer:
            continue
        if (
            p["minX"] - 0.12 <= px <= p["maxX"] + 0.12
            and p["minY"] - 0.12 <= py <= p["maxY"] + 0.12
        ):
            return f"PAD:{p['desig']}.{p['pad']}"
    for v in vias_by_net.get(net, []):
        r = max(float(v.get("diaMm", 0.5)) * 0.5, 0.20) + 0.08
        if abs(v["x"] - px) <= r and abs(v["y"] - py) <= r and dist((v["x"], v["y"]), pt) <= r:
            return f"VIA:{v['id']}"
    for f in fills_by_net_layer.get((net, layer), []):
        bb = f.get("bbox") or f.get("polygon") or {}
        if isinstance(bb, dict) and "minX" in bb:
            if (
                bb["minX"] - 0.08 <= px <= bb["maxX"] + 0.08
                and bb["minY"] - 0.08 <= py <= bb["maxY"] + 0.08
            ):
                return f"FILL:{f['id']}"
    return None


def scan_dead_end_stubs(
    snap: dict[str, Any],
    pads_by_net: dict[str, list[dict[str, Any]]],
    vias_by_net: dict[str, list[dict[str, Any]]],
    fills_by_net_layer: dict[tuple[str, int], list[dict[str, Any]]],
    spec_gnd: set[str],
) -> dict[str, Any]:
    """
    Recursively peel dead-end track segments ("无头线") whose degree-1 endpoint
    does not terminate on any same-net pad, via, copper fill, or T-junction of
    another same-net track on the same layer.
    """
    tracks_by_nl: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for t in snap.get("tracks", []):
        net = t.get("net") or ""
        tracks_by_nl[(net, int(t["layer"]))].append(t)

    # Track pour layers per net to distinguish GND pour-connected tracks vs true floating stubs
    pour_layers_by_net: dict[str, set[int]] = defaultdict(set)
    for p in snap.get("pours", []):
        if p.get("net"):
            pour_layers_by_net[p["net"]].add(int(p["layer"]))

    dead_stubs: list[dict[str, Any]] = []
    safe_delete_ids: list[str] = []

    for (net, layer), tlist in sorted(tracks_by_nl.items()):
        if not tlist:
            continue
        is_gnd = is_gnd_net(net, spec_gnd)
        has_pour_on_layer = layer in pour_layers_by_net.get(net, set())

        # Build vertex incidence graph
        adj: dict[tuple[int, int], set[str]] = defaultdict(set)
        coords: dict[tuple[int, int], tuple[float, float]] = {}
        t_by_id: dict[str, dict[str, Any]] = {}
        t_verts: dict[str, tuple[tuple[int, int], tuple[int, int]]] = {}

        for t in tlist:
            tid = t["id"]
            p1 = (float(t["x1"]), float(t["y1"]))
            p2 = (float(t["x2"]), float(t["y2"]))
            k1 = snap_pt(*p1)
            k2 = snap_pt(*p2)
            t_by_id[tid] = t
            t_verts[tid] = (k1, k2)
            coords[k1] = p1
            coords[k2] = p2
            adj[k1].add(tid)
            adj[k2].add(tid)

        # Also check T-junctions where a vertex touches the interior of another track on same (net, layer)
        t_junction_anchored: set[tuple[int, int]] = set()
        for k, pt in coords.items():
            if len(adj[k]) != 1:
                continue
            own_tid = next(iter(adj[k]))
            for tid, t in t_by_id.items():
                if tid == own_tid:
                    continue
                d, u = pt_seg_dist(pt[0], pt[1], t["x1"], t["y1"], t["x2"], t["y2"])
                if 0.01 < u < 0.99 and d <= max(float(t["widthMm"]) * 0.5, 0.12):
                    t_junction_anchored.add(k)
                    break

        # Precompute electrical anchor status for every vertex
        anchored: dict[tuple[int, int], str | None] = {}
        for k, pt in coords.items():
            anc = point_is_anchored(pt, net, layer, pads_by_net, vias_by_net, fills_by_net_layer)
            if anc is None and k in t_junction_anchored:
                anc = "T_JUNCTION"
            anchored[k] = anc

        # Also check if a segment's interior passes directly across a pad/via/fill (so peeling stops at anchored tracks)
        seg_has_interior_anchor: set[str] = set()
        for tid, t in t_by_id.items():
            p1, p2 = (float(t["x1"]), float(t["y1"])), (float(t["x2"]), float(t["y2"]))
            seg_len = dist(p1, p2)
            if seg_len < 0.15:
                continue
            for v in vias_by_net.get(net, []):
                d, u = pt_seg_dist(v["x"], v["y"], p1[0], p1[1], p2[0], p2[1])
                if 0.05 < u < 0.95 and d <= float(v.get("diaMm", 0.5)) * 0.5 + 0.06:
                    seg_has_interior_anchor.add(tid)
                    break
            if tid in seg_has_interior_anchor:
                continue
            for p in pads_by_net.get(net, []):
                if not p.get("isTh") and int(p["layer"]) != layer:
                    continue
                d, u = pt_seg_dist(p["x"], p["y"], p1[0], p1[1], p2[0], p2[1])
                rad = 0.5 * math.hypot(p["maxX"] - p["minX"], p["maxY"] - p["minY"])
                if 0.05 < u < 0.95 and d <= rad + 0.05:
                    seg_has_interior_anchor.add(tid)
                    break

        # Recursive peeling of non-anchored degree-1 vertices
        removed: set[str] = set()
        changed = True
        while changed:
            changed = False
            for k, tids in list(adj.items()):
                live = [tid for tid in tids if tid not in removed]
                if len(live) != 1:
                    continue
                if anchored.get(k) is not None:
                    continue
                tid = live[0]
                if tid in seg_has_interior_anchor:
                    continue
                t = t_by_id[tid]
                k1, k2 = t_verts[tid]
                other_k = k2 if k1 == k else k1
                # Determine stub length & category
                slen = dist(coords[k1], coords[k2])
                # Skip microscopic zero-length overlap inside a pad/via on other end? No, still report if >= 0.08mm
                if slen < 0.05:
                    continue
                cat = "GND_ON_POUR_STUB" if (is_gnd and has_pour_on_layer) else "DEAD_END_STUB"
                removed.add(tid)
                changed = True
                dead_stubs.append(
                    {
                        "id": tid,
                        "net": net,
                        "layer": layer,
                        "category": cat,
                        "lengthMm": round(slen, 3),
                        "widthMm": t["widthMm"],
                        "danglingEnd": [round(coords[k][0], 3), round(coords[k][1], 3)],
                        "otherEnd": [round(coords[other_k][0], 3), round(coords[other_k][1], 3)],
                        "otherEndAnchored": anchored.get(other_k),
                    }
                )
                if cat == "DEAD_END_STUB":
                    safe_delete_ids.append(tid)

    dead_stubs.sort(
        key=lambda x: (0 if x["category"] == "DEAD_END_STUB" else 1, -x["lengthMm"], x["net"])
    )
    return {
        "totalStubs": len(dead_stubs),
        "signalOrPowerDeadEnds": sum(1 for x in dead_stubs if x["category"] == "DEAD_END_STUB"),
        "gndOnPourStubs": sum(1 for x in dead_stubs if x["category"] == "GND_ON_POUR_STUB"),
        "safeDeleteTrackIds": safe_delete_ids,
        "findings": dead_stubs,
    }


def scan_local_detours(
    snap: dict[str, Any],
    pads_by_net: dict[str, list[dict[str, Any]]],
    vias_by_net: dict[str, list[dict[str, Any]]],
    fills_by_net_layer: dict[tuple[str, int], list[dict[str, Any]]],
    spec_gnd: set[str],
    diff_nets: set[str],
) -> list[dict[str, Any]]:
    """
    Scan same-layer degree-2 chains and local sliding windows (3..7 segments)
    for local S-bends, zigzags, and avoidable detours.
    """
    tracks_by_nl: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for t in snap.get("tracks", []):
        net = t.get("net") or ""
        if not net or is_gnd_net(net, spec_gnd) or net in diff_nets:
            continue
        tracks_by_nl[(net, int(t["layer"]))].append(t)

    findings: list[dict[str, Any]] = []

    for (net, layer), tlist in sorted(tracks_by_nl.items()):
        adj: dict[tuple[int, int], list[tuple[tuple[int, int], dict[str, Any]]]] = defaultdict(list)
        coords: dict[tuple[int, int], tuple[float, float]] = {}
        for t in tlist:
            p1, p2 = (float(t["x1"]), float(t["y1"])), (float(t["x2"]), float(t["y2"]))
            if dist(p1, p2) < 0.02:
                continue
            k1, k2 = snap_pt(*p1), snap_pt(*p2)
            coords[k1] = p1
            coords[k2] = p2
            adj[k1].append((k2, t))
            adj[k2].append((k1, t))

        # Break nodes: degree != 2 OR electrically anchored (pad/via/fill)
        break_nodes = set()
        for k, nbrs in adj.items():
            if len(nbrs) != 2 or point_is_anchored(
                coords[k], net, layer, pads_by_net, vias_by_net, fills_by_net_layer
            ):
                break_nodes.add(k)

        visited_edges: set[str] = set()
        chains: list[list[tuple[int, int]]] = []

        for start in list(break_nodes):
            for nxt, seg in adj[start]:
                if seg["id"] in visited_edges:
                    continue
                chain = [start, nxt]
                visited_edges.add(seg["id"])
                cur = nxt
                prev = start
                while cur not in break_nodes:
                    # degree 2: step forward
                    stepped = False
                    for nn, nseg in adj[cur]:
                        if nseg["id"] not in visited_edges:
                            visited_edges.add(nseg["id"])
                            chain.append(nn)
                            prev, cur = cur, nn
                            stepped = True
                            break
                    if not stepped:
                        break
                if len(chain) >= 4:  # >= 3 segments
                    chains.append(chain)

        # Evaluate sliding windows of 3..7 segments within each chain
        for chain in chains:
            pts = [coords[k] for k in chain]
            n_pts = len(pts)
            best_win = None
            for i in range(n_pts - 3):
                for j in range(i + 3, min(n_pts, i + 8)):
                    sub = pts[i : j + 1]
                    rlen = sum(dist(sub[m], sub[m + 1]) for m in range(len(sub) - 1))
                    ddist = dist(sub[0], sub[-1])
                    excess = rlen - ddist
                    if excess < 0.85 or ddist < 0.40:
                        continue
                    ratio = rlen / max(ddist, 0.25)
                    # Measure turn angles & S-bend sign reversals
                    turns = []
                    for m in range(1, len(sub) - 1):
                        v1 = (sub[m][0] - sub[m - 1][0], sub[m][1] - sub[m - 1][1])
                        v2 = (sub[m + 1][0] - sub[m][0], sub[m + 1][1] - sub[m][1])
                        l1, l2 = math.hypot(*v1), math.hypot(*v2)
                        if l1 < 0.05 or l2 < 0.05:
                            continue
                        cross = v1[0] * v2[1] - v1[1] * v2[0]
                        dot = v1[0] * v2[0] + v1[1] * v2[1]
                        ang = math.degrees(math.atan2(cross, dot))
                        if abs(ang) > 10.0:
                            turns.append(ang)
                    total_turn = sum(abs(a) for a in turns)
                    sign_changes = sum(
                        1
                        for m in range(len(turns) - 1)
                        if turns[m] * turns[m + 1] < 0
                    )
                    if (ratio >= 1.35 and excess >= 1.00) or (
                        sign_changes >= 2 and total_turn >= 180.0 and excess >= 0.85
                    ):
                        score = excess * (1.0 + 0.3 * sign_changes)
                        if best_win is None or score > best_win[0]:
                            best_win = (
                                score,
                                {
                                    "net": net,
                                    "layer": layer,
                                    "segments": j - i,
                                    "routedMm": round(rlen, 3),
                                    "directMm": round(ddist, 3),
                                    "excessMm": round(excess, 3),
                                    "detourRatio": round(ratio, 3),
                                    "totalTurnDeg": round(total_turn, 1),
                                    "sBendReversals": sign_changes,
                                    "start": [round(sub[0][0], 3), round(sub[0][1], 3)],
                                    "end": [round(sub[-1][0], 3), round(sub[-1][1], 3)],
                                    "mid": [
                                        round(sub[len(sub) // 2][0], 3),
                                        round(sub[len(sub) // 2][1], 3),
                                    ],
                                },
                            )
            if best_win is not None:
                findings.append(best_win[1])

    findings.sort(key=lambda x: (-x["excessMm"], -x["sBendReversals"], x["net"]))
    return findings


def scan_suboptimal_vias(
    snap: dict[str, Any],
    pads_by_net: dict[str, list[dict[str, Any]]],
    vias_by_net: dict[str, list[dict[str, Any]]],
    spec_gnd: set[str],
    diff_nets: set[str],
) -> list[dict[str, Any]]:
    """
    Scan non-GND signal/power vias where moving the via closer to the chord
    between its connected Layer-A and Layer-B anchors eliminates avoidable
    detour / backtrack (e.g. via placed past/away from a pad, forcing a U-turn).
    """
    tracks_by_nl: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for t in snap.get("tracks", []):
        net = t.get("net") or ""
        if net:
            tracks_by_nl[(net, int(t["layer"]))].append(t)

    # Pre-build per-(net, layer) adjacency graphs
    graphs: dict[tuple[str, int], tuple[dict, dict]] = {}
    for nl, tlist in tracks_by_nl.items():
        adj: dict[tuple[int, int], list[tuple[tuple[int, int], float, str]]] = defaultdict(list)
        coords: dict[tuple[int, int], tuple[float, float]] = {}
        for t in tlist:
            p1, p2 = (float(t["x1"]), float(t["y1"])), (float(t["x2"]), float(t["y2"]))
            l = dist(p1, p2)
            if l < 0.01:
                continue
            k1, k2 = snap_pt(*p1), snap_pt(*p2)
            coords[k1], coords[k2] = p1, p2
            adj[k1].append((k2, l, t["id"]))
            adj[k2].append((k1, l, t["id"]))
        graphs[nl] = (adj, coords)

    findings: list[dict[str, Any]] = []

    for v in snap.get("vias", []):
        net = v.get("net") or ""
        if not net or is_gnd_net(net, spec_gnd) or net in diff_nets:
            continue
        vx, vy = float(v["x"]), float(v["y"])
        vpt = (vx, vy)
        vr = max(float(v.get("diaMm", 0.5)) * 0.5, 0.20) + 0.08

        # Collect ALL outgoing arms across ALL layers (handles both 1+1 V-detours AND 1+2 Y-overshoots!)
        layer_arms = []
        for lay in (1, 2, 15, 16):
            if (net, lay) not in graphs:
                continue
            adj, coords = graphs[(net, lay)]
            seeds = [k for k, c in coords.items() if dist(c, vpt) <= vr]
            if not seeds:
                continue
            seed = min(seeds, key=lambda k: dist(coords[k], vpt))
            if len(adj[seed]) == 0 or len(adj[seed]) > 3:
                continue
            for first_nk, first_nl, first_tid in adj[seed]:
                cur = first_nk
                prev_tid = first_tid
                rlen = first_nl
                anchor_kind = f"BRANCH_L{lay}"
                for _ in range(40):
                    cpt = coords[cur]
                    hit_pad = None
                    for p in pads_by_net.get(net, []):
                        if not p.get("isTh") and int(p["layer"]) != lay:
                            continue
                        if (
                            p["minX"] - 0.12 <= cpt[0] <= p["maxX"] + 0.12
                            and p["minY"] - 0.12 <= cpt[1] <= p["maxY"] + 0.12
                        ):
                            hit_pad = f"PAD:{p['desig']}.{p['pad']}"
                            break
                    if hit_pad:
                        anchor_kind = hit_pad
                        break
                    hit_via = None
                    for ov in vias_by_net.get(net, []):
                        if ov["id"] != v["id"] and dist((ov["x"], ov["y"]), cpt) <= 0.32:
                            hit_via = f"VIA:{ov['id']}"
                            break
                    if hit_via:
                        anchor_kind = hit_via
                        break
                    if len(adj[cur]) != 2:
                        break
                    nxt_opts = [(nk, nl, tid) for nk, nl, tid in adj[cur] if tid != prev_tid]
                    if not nxt_opts:
                        break
                    nk, nl, tid = nxt_opts[0]
                    rlen += nl
                    prev_tid = tid
                    cur = nk
                layer_arms.append(
                    {
                        "layer": lay,
                        "routedMm": rlen,
                        "anchorPt": coords[cur],
                        "anchorKind": anchor_kind,
                    }
                )

        if len(layer_arms) < 2:
            continue

        # Evaluate total star distance from current via vs moving via toward pad arm / geometric median
        pts = [arm["anchorPt"] for arm in layer_arms]
        d_cur_star = sum(dist(vpt, p) for p in pts)
        r_cur_star = sum(arm["routedMm"] for arm in layer_arms)

        # Candidate optimal via locations: each pad anchor + centroid of all anchors
        cands = [
            (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
        ]
        for arm in layer_arms:
            if arm["anchorKind"].startswith("PAD:"):
                cands.append(arm["anchorPt"])
        # Also test points 0.8mm from each pad toward centroid
        cent = cands[0]
        for arm in layer_arms:
            if arm["anchorKind"].startswith("PAD:"):
                pp = arm["anchorPt"]
                dvx, dvy = cent[0] - pp[0], cent[1] - pp[1]
                dl = max(math.hypot(dvx, dvy), 1e-6)
                cands.append((pp[0] + dvx / dl * min(0.8, dl * 0.5), pp[1] + dvy / dl * min(0.8, dl * 0.5)))

        best_cand = min(cands, key=lambda q: sum(dist(q, p) for p in pts))
        d_best_star = sum(dist(best_cand, p) for p in pts)
        via_detour_mm = d_cur_star - d_best_star
        total_excess_mm = r_cur_star - d_best_star
        has_pad_arm = any(arm["anchorKind"].startswith("PAD:") for arm in layer_arms)

        if via_detour_mm >= 1.35 and (
            (has_pad_arm and d_cur_star / max(d_best_star, 0.4) >= 1.20)
            or (via_detour_mm >= 2.20 and d_cur_star / max(d_best_star, 0.4) >= 1.30)
        ):
            findings.append(
                {
                    "viaId": v["id"],
                    "net": net,
                    "viaPos": [round(vx, 3), round(vy, 3)],
                    "armCount": len(layer_arms),
                    "arms": [
                        {
                            "layer": arm["layer"],
                            "anchor": arm["anchorKind"],
                            "pos": [round(arm["anchorPt"][0], 3), round(arm["anchorPt"][1], 3)],
                            "routedMm": round(arm["routedMm"], 3),
                        }
                        for arm in layer_arms
                    ],
                    "starCurrentMm": round(d_cur_star, 3),
                    "starBestMm": round(d_best_star, 3),
                    "viaDetourExcessMm": round(via_detour_mm, 3),
                    "totalRoutedExcessMm": round(total_excess_mm, 3),
                    "suggestedDirectionPt": [round(best_cand[0], 3), round(best_cand[1], 3)],
                }
            )

    findings.sort(key=lambda x: (-x["viaDetourExcessMm"], -x["totalRoutedExcessMm"], x["net"]))
    return findings


def scan_multi_via_clusters(
    snap: dict[str, Any],
    spec_gnd: set[str],
    high_i_nets: set[str],
) -> list[dict[str, Any]]:
    """
    Detect local multi-via layer-hopping clusters (>=3 vias of the same non-GND,
    non-parallel-array net within 4.0mm hopping back-and-forth across layers).
    """
    vias_by_net: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for v in snap.get("vias", []):
        net = v.get("net") or ""
        if net and not is_gnd_net(net, spec_gnd) and net not in high_i_nets:
            vias_by_net[net].append(v)

    clusters: list[dict[str, Any]] = []
    for net, vlist in sorted(vias_by_net.items()):
        if len(vlist) < 3:
            continue
        visited = set()
        for i in range(len(vlist)):
            if i in visited:
                continue
            comp = []
            q = [i]
            visited.add(i)
            while q:
                u = q.pop()
                comp.append(vlist[u])
                for j in range(len(vlist)):
                    if j not in visited and dist((vlist[u]["x"], vlist[u]["y"]), (vlist[j]["x"], vlist[j]["y"])) <= 3.8:
                        visited.add(j)
                        q.append(j)
            if len(comp) >= 3:
                xs = [v["x"] for v in comp]
                ys = [v["y"] for v in comp]
                # Count distinct copper layers used by tracks touching these vias
                layers_used = set()
                for t in snap.get("tracks", []):
                    if t.get("net") != net:
                        continue
                    for v in comp:
                        if dist((t["x1"], t["y1"]), (v["x"], v["y"])) <= 0.35 or dist((t["x2"], t["y2"]), (v["x"], v["y"])) <= 0.35:
                            layers_used.add(int(t["layer"]))
                if len(layers_used) >= 3 or len(comp) >= 4:
                    clusters.append(
                        {
                            "net": net,
                            "viaCount": len(comp),
                            "layersUsed": sorted(layers_used),
                            "bboxMm": [round(min(xs), 2), round(max(xs), 2), round(min(ys), 2), round(max(ys), 2)],
                            "vias": [[round(v["x"], 2), round(v["y"], 2)] for v in comp],
                        }
                    )
    clusters.sort(key=lambda c: (-c["viaCount"], -len(c["layersUsed"]), c["net"]))
    return clusters


def scan_diff_pair_launches(
    snap: dict[str, Any], spec: dict[str, Any]
) -> list[dict[str, Any]]:
    """
    Check differential pair exits from paired pads/vias for unnecessarily long
    wide-apart parallel runs before converging at 45-deg to coupled pitch.
    """
    findings: list[dict[str, Any]] = []
    tracks = snap.get("tracks", [])
    pads = snap.get("pads", [])
    vias = snap.get("vias", [])

    for dp in spec.get("differentialPairs", []):
        p_net = dp.get("positive")
        n_net = dp.get("negative")
        if not p_net or not n_net:
            continue
        name = dp.get("name", f"{p_net}/{n_net}")
        # Estimate target coupled c2c pitch as min spacing between long parallel segments of p_net and n_net
        p_trks = [t for t in tracks if t.get("net") == p_net]
        n_trks = [t for t in tracks if t.get("net") == n_net]
        if not p_trks or not n_trks:
            continue

        # Find paired endpoints (pads and vias within 2.5mm)
        p_pts = [(p["x"], p["y"], int(p["layer"]), f"PAD:{p['desig']}.{p['pad']}") for p in pads if p.get("net") == p_net]
        n_pts = [(p["x"], p["y"], int(p["layer"]), f"PAD:{p['desig']}.{p['pad']}") for p in pads if p.get("net") == n_net]
        for v in vias:
            if v.get("net") == p_net:
                for lay in (1, 2, 16):
                    p_pts.append((v["x"], v["y"], lay, f"VIA:{v['id']}"))
            elif v.get("net") == n_net:
                for lay in (1, 2, 16):
                    n_pts.append((v["x"], v["y"], lay, f"VIA:{v['id']}"))

        # Check parallel straight segments leaving paired points with separation > 0.65 mm
        seen = set()
        for px, py, play, plbl in p_pts:
            for nx, ny, nlay, nlbl in n_pts:
                if play != nlay:
                    continue
                sep = dist((px, py), (nx, ny))
                if not (0.65 <= sep <= 2.50):
                    continue
                # Find outgoing segments from both points on this layer
                pt_out = [
                    t for t in p_trks
                    if int(t["layer"]) == play
                    and (dist((t["x1"], t["y1"]), (px, py)) <= 0.15 or dist((t["x2"], t["y2"]), (px, py)) <= 0.15)
                ]
                nt_out = [
                    t for t in n_trks
                    if int(t["layer"]) == nlay
                    and (dist((t["x1"], t["y1"]), (nx, ny)) <= 0.15 or dist((t["x2"], t["y2"]), (nx, ny)) <= 0.15)
                ]
                for tp in pt_out:
                    p_far = (tp["x2"], tp["y2"]) if dist((tp["x1"], tp["y1"]), (px, py)) <= 0.15 else (tp["x1"], tp["y1"])
                    vp = (p_far[0] - px, p_far[1] - py)
                    lp = math.hypot(*vp)
                    if lp < 0.65:
                        continue
                    for tn in nt_out:
                        n_far = (tn["x2"], tn["y2"]) if dist((tn["x1"], tn["y1"]), (nx, ny)) <= 0.15 else (tn["x1"], tn["y1"])
                        vn = (n_far[0] - nx, n_far[1] - ny)
                        ln = math.hypot(*vn)
                        if ln < 0.65:
                            continue
                        # Parallel same-direction straight launch?
                        cos_a = (vp[0] * vn[0] + vp[1] * vn[1]) / (lp * ln)
                        if cos_a > 0.96:
                            end_sep = dist(p_far, n_far)
                            if end_sep >= 0.65:
                                key = (name, play, round(px, 1), round(py, 1), round(nx, 1), round(ny, 1))
                                if key in seen:
                                    continue
                                seen.add(key)
                                findings.append(
                                    {
                                        "diffPair": name,
                                        "layer": play,
                                        "posEnd": plbl,
                                        "negEnd": nlbl,
                                        "startPos": [round(px, 3), round(py, 3)],
                                        "startNeg": [round(nx, 3), round(ny, 3)],
                                        "wideSeparationMm": round(sep, 3),
                                        "uncoupledParallelLenMm": round(min(lp, ln), 3),
                                        "advice": "Converge symmetrically inward at 45-deg right after pad/via to coupled diff spacing",
                                    }
                                )
    findings.sort(key=lambda x: (-x["uncoupledParallelLenMm"], x["diffPair"]))
    return findings


def scan_power_corridors(
    snap: dict[str, Any], spec: dict[str, Any]
) -> list[dict[str, Any]]:
    """
    Summarize power nets on powerLayerIds: routed track length, existing solid
    copper fills/pours, via count, and candidates for wide copper strip + multi-via upgrade.
    """
    pwr_layers = set(spec.get("powerLayerIds", []))
    pwr_nets = list(dict.fromkeys(spec.get("highCurrentPwrNets", []) + spec.get("pwrNets", [])))
    if not pwr_layers or not pwr_nets:
        return []

    tracks = snap.get("tracks", [])
    vias = snap.get("vias", [])
    fills = snap.get("copperFills", [])
    pours = snap.get("pours", [])

    rows = []
    for net in pwr_nets:
        pl_trks = [t for t in tracks if t.get("net") == net and int(t["layer"]) in pwr_layers]
        pl_len = sum(dist((t["x1"], t["y1"]), (t["x2"], t["y2"])) for t in pl_trks)
        pl_widths = sorted({round(float(t["widthMm"]), 2) for t in pl_trks})
        pl_fills = [f for f in fills if f.get("net") == net and int(f["layer"]) in pwr_layers]
        pl_pours = [p for p in pours if p.get("net") == net and int(p["layer"]) in pwr_layers]
        n_vias = sum(1 for v in vias if v.get("net") == net)
        if pl_len >= 8.0:
            rows.append(
                {
                    "net": net,
                    "isHighCurrent": net in set(spec.get("highCurrentPwrNets", [])),
                    "powerLayerTrackLenMm": round(pl_len, 2),
                    "powerLayerWidthsMm": pl_widths,
                    "powerLayerFillCount": len(pl_fills),
                    "powerLayerPourCount": len(pl_pours),
                    "totalViaCount": n_vias,
                    "upgradeCandidate": (len(pl_fills) == 0 and len(pl_pours) == 0 and pl_len >= 15.0),
                }
            )
    rows.sort(key=lambda r: (not r["isHighCurrent"], -r["powerLayerTrackLenMm"]))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Full-board dead-end stub, local detour, suboptimal via, diff launch, and power strip scanner"
    )
    ap.add_argument("snapshot", help="Path to PCB routing snapshot JSON")
    ap.add_argument("--spec", help="Optional generic JSON spec file")
    ap.add_argument("--out", help="Optional output JSON report path")
    args = ap.parse_args()

    snap = json.loads(Path(args.snapshot).read_text(encoding="utf-8"))
    if "value" in snap and isinstance(snap["value"], dict) and "tracks" in snap["value"]:
        snap = snap["value"]
    spec: dict[str, Any] = json.loads(Path(args.spec).read_text(encoding="utf-8")) if args.spec else {}

    spec_gnd = set(spec.get("gndNets", []))
    diff_nets: set[str] = set()
    for dp in spec.get("differentialPairs", []):
        if dp.get("positive"):
            diff_nets.add(dp["positive"])
        if dp.get("negative"):
            diff_nets.add(dp["negative"])

    pads_by_net: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in snap.get("pads", []):
        if p.get("net"):
            pads_by_net[p["net"]].append(p)
    vias_by_net: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for v in snap.get("vias", []):
        if v.get("net"):
            vias_by_net[v["net"]].append(v)
    fills_by_nl: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for f in snap.get("copperFills", []):
        if f.get("net"):
            fills_by_nl[(f["net"], int(f["layer"]))].append(f)

    stubs = scan_dead_end_stubs(snap, pads_by_net, vias_by_net, fills_by_nl, spec_gnd)
    detours = scan_local_detours(snap, pads_by_net, vias_by_net, fills_by_nl, spec_gnd, diff_nets)
    sub_vias = scan_suboptimal_vias(snap, pads_by_net, vias_by_net, spec_gnd, diff_nets)
    via_clusters = scan_multi_via_clusters(snap, spec_gnd, set(spec.get("highCurrentPwrNets", [])))
    diff_launches = scan_diff_pair_launches(snap, spec)
    pwr_corridors = scan_power_corridors(snap, spec)

    report = {
        "meta": {
            "pcbUuid": snap.get("pcbUuid") or snap.get("meta", {}).get("pcbUuid"),
            "trackCount": len(snap.get("tracks", [])),
            "viaCount": len(snap.get("vias", [])),
        },
        "summary": {
            "deadEndStubsSignalOrPwr": stubs["signalOrPowerDeadEnds"],
            "deadEndStubsGndOnPour": stubs["gndOnPourStubs"],
            "localDetourChains": len(detours),
            "multiViaHopClusters": len(via_clusters),
            "suboptimalVias": len(sub_vias),
            "wideUncoupledDiffLaunches": len(diff_launches),
            "powerCorridorUpgradeCandidates": sum(1 for r in pwr_corridors if r["upgradeCandidate"]),
        },
        "deadEndStubs": stubs,
        "localDetours": detours,
        "multiViaHopClusters": via_clusters,
        "suboptimalVias": sub_vias,
        "diffPairLaunches": diff_launches,
        "powerCorridors": pwr_corridors,
    }

    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    s = report["summary"]
    print("=" * 74)
    print(f"FULL-BOARD ROUTING DEFECTS SCAN  ({report['meta']['pcbUuid']})")
    print("=" * 74)
    print(
        f"[1] DEAD-END STUBS (无头线): signal/pwr={s['deadEndStubsSignalOrPwr']}, "
        f"gndOnPour={s['deadEndStubsGndOnPour']}"
    )
    for x in stubs["findings"]:
        print(
            f"  [{x['category']:16s}] {x['net']:14s} L{x['layer']:2d} len={x['lengthMm']:.2f}mm "
            f"dangling={x['danglingEnd']} -> {x['otherEnd']} id={x['id']}"
        )

    print(f"\n[2] LOCAL DETOURS / ZIGZAGS: {s['localDetourChains']} candidates")
    for x in detours[:20]:
        print(
            f"  {x['net']:14s} L{x['layer']:2d} segs={x['segments']} routed={x['routedMm']}mm "
            f"direct={x['directMm']}mm excess={x['excessMm']}mm ratio={x['detourRatio']} "
            f"S-rev={x['sBendReversals']} {x['start']}->{x['end']}"
        )

    print(f"\n[2B] MULTI-VIA LAYER-HOPPING CLUSTERS: {s['multiViaHopClusters']} candidates")
    for c in via_clusters:
        print(
            f"  {c['net']:14s} vias={c['viaCount']} layers={c['layersUsed']} bbox={c['bboxMm']} pts={c['vias']}"
        )

    print(f"\n[3] SUBOPTIMAL VIA PLACEMENT: {s['suboptimalVias']} candidates")
    for x in sub_vias[:20]:
        arm_str = ", ".join(f"{a['anchor']}(L{a['layer']})" for a in x["arms"])
        print(
            f"  {x['net']:14s} via={x['viaPos']} arms={x['armCount']} "
            f"viaDetour=+{x['viaDetourExcessMm']}mm routedExcess=+{x['totalRoutedExcessMm']}mm "
            f"[{arm_str}] sug->{x['suggestedDirectionPt']}"
        )

    print(f"\n[4] DIFF-PAIR WIDE UNCOUPLED LAUNCHES: {s['wideUncoupledDiffLaunches']} candidates")
    for x in diff_launches:
        print(
            f"  {x['diffPair']:14s} L{x['layer']:2d} sep={x['wideSeparationMm']}mm "
            f"wideLen={x['uncoupledParallelLenMm']}mm ({x['posEnd']} @ {x['startPos']} / {x['negEnd']} @ {x['startNeg']})"
        )

    print(f"\n[5] POWER-LAYER COPPER-STRIP & MULTI-VIA CANDIDATES ({len(pwr_corridors)} rails):")
    for r in pwr_corridors:
        tag = "UPGRADE" if r["upgradeCandidate"] else "OK"
        print(
            f"  [{tag:7s}] {r['net']:12s} highI={str(r['isHighCurrent']):5s} "
            f"L_pwr_len={r['powerLayerTrackLenMm']:6.1f}mm w={r['powerLayerWidthsMm']} "
            f"fills={r['powerLayerFillCount']} pours={r['powerLayerPourCount']} vias={r['totalViaCount']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
