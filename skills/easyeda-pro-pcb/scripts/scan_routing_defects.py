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


def _seg_box_hits(x1: float, y1: float, x2: float, y2: float, bx0: float, bx1: float, by0: float, by1: float) -> bool:
    steps = max(10, int(math.hypot(x2 - x1, y2 - y1) / 0.08))
    for i in range(steps + 1):
        u = i / steps
        x = x1 + (x2 - x1) * u
        y = y1 + (y2 - y1) * u
        if bx0 <= x <= bx1 and by0 <= y <= by1:
            return True
    return False


def scan_ic_interpin_exits(snap: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Detect tracks exiting sideways through the narrow inter-pin gap between
    two adjacent SMD pads of the same multi-pin IC/package (on Top/Bottom).
    """
    pads_by_comp: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in snap.get("pads", []):
        if p.get("desig") and not p.get("isTh") and int(p.get("layer", 0)) in (1, 2):
            pads_by_comp[p["desig"]].append(p)
    tracks = [t for t in snap.get("tracks", []) if int(t.get("layer", 0)) in (1, 2)]
    findings: list[dict[str, Any]] = []
    for des, plist in sorted(pads_by_comp.items()):
        if len(plist) < 4:
            continue
        lay = int(plist[0]["layer"])
        # Skip staggered dual-row connectors (e.g., dense receptacle rows with >12 pads on one line)
        gaps = []
        for i in range(len(plist)):
            for j in range(i + 1, len(plist)):
                a, b = plist[i], plist[j]
                if int(a["layer"]) != int(b["layer"]):
                    continue
                if abs(a["y"] - b["y"]) < 0.30 and 0.45 < abs(a["x"] - b["x"]) < 1.50:
                    lo, hi = (a, b) if a["x"] < b["x"] else (b, a)
                    if hi["minX"] > lo["maxX"] + 0.08:
                        gaps.append((lo, hi, lo["maxX"] + 0.03, hi["minX"] - 0.03,
                                     min(lo["minY"], hi["minY"]) + 0.20, max(lo["maxY"], hi["maxY"]) - 0.20))
                if abs(a["x"] - b["x"]) < 0.30 and 0.45 < abs(a["y"] - b["y"]) < 1.50:
                    lo, hi = (a, b) if a["y"] < b["y"] else (b, a)
                    if hi["minY"] > lo["maxY"] + 0.08:
                        gaps.append((lo, hi, min(lo["minX"], hi["minX"]) + 0.20, max(lo["maxX"], hi["maxX"]) - 0.20,
                                     lo["maxY"] + 0.03, hi["minY"] - 0.03))
        seen: set[tuple[str, str, str, str]] = set()
        for lo, hi, gx0, gx1, gy0, gy1 in gaps:
            if gx0 >= gx1 or gy0 >= gy1:
                continue
            for t in tracks:
                if int(t["layer"]) != lay:
                    continue
                if lo.get("net") and lo.get("net") == hi.get("net") == t.get("net"):
                    continue
                if _seg_box_hits(t["x1"], t["y1"], t["x2"], t["y2"], gx0, gx1, gy0, gy1):
                    # Check whether segment runs along the gap (sideways exit) rather than straight out
                    key = (des, str(lo.get("pad")), str(hi.get("pad")), str(t.get("net")))
                    if key in seen:
                        continue
                    seen.add(key)
                    findings.append({
                        "desig": des,
                        "layer": lay,
                        "betweenPins": [str(lo.get("pad")), str(hi.get("pad"))],
                        "trackNet": t.get("net"),
                        "trackId": t.get("id"),
                        "seg": [[round(t["x1"], 3), round(t["y1"], 3)], [round(t["x2"], 3), round(t["y2"], 3)]],
                    })
    return findings


def scan_copper_edge_hugging(snap: dict[str, Any], spec_gnd: set[str]) -> list[dict[str, Any]]:
    """
    Detect same-net tracks running closely parallel (< 1.2 mm) along the outside edge
    of a large same-net pad or solid copper fill instead of merging cleanly into it.
    """
    regions: list[tuple[str, str, int, float, float, float, float]] = []
    for p in snap.get("pads", []):
        net = p.get("net", "")
        if not net or net in spec_gnd:
            continue
        if max(p["maxX"] - p["minX"], p["maxY"] - p["minY"]) >= 2.2:
            regions.append((f"PAD:{p['desig']}.{p['pad']}", net, int(p["layer"]), p["minX"], p["maxX"], p["minY"], p["maxY"]))
    for fl in snap.get("copperFills", []):
        net = fl.get("net", "")
        bb = fl.get("bbox") or {}
        if not net or net in spec_gnd or "minX" not in bb:
            continue
        regions.append((f"FILL:{str(fl.get('id',''))[:8]}", net, int(fl.get("layer", 1)), bb["minX"], bb["maxX"], bb["minY"], bb["maxY"]))
    findings: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for rname, rnet, rlay, x0, x1, y0, y1 in regions:
        for t in snap.get("tracks", []):
            if t.get("net") != rnet or (rlay != 12 and int(t["layer"]) != rlay):
                continue
            length = dist((t["x1"], t["y1"]), (t["x2"], t["y2"]))
            if length < 1.2:
                continue
            mx, my = (t["x1"] + t["x2"]) / 2.0, (t["y1"] + t["y2"]) / 2.0
            dx = max(x0 - mx, 0.0, mx - x1)
            dy = max(y0 - my, 0.0, my - y1)
            gap = math.hypot(dx, dy)
            is_v = abs(t["x1"] - t["x2"]) < 0.15
            is_h = abs(t["y1"] - t["y2"]) < 0.15
            if 0.15 <= gap <= 1.20 and ((is_v and dy < 0.4 and dx > 0.1) or (is_h and dx < 0.4 and dy > 0.1)):
                key = (rname, t.get("id", ""))
                if key in seen:
                    continue
                seen.add(key)
                findings.append({
                    "net": rnet,
                    "layer": int(t["layer"]),
                    "region": rname,
                    "trackId": t.get("id"),
                    "gapMm": round(gap, 3),
                    "lengthMm": round(length, 3),
                    "seg": [[round(t["x1"], 3), round(t["y1"], 3)], [round(t["x2"], 3), round(t["y2"], 3)]],
                })
    return findings


def scan_unnecessary_short_via_bridges(
    snap: dict[str, Any], spec_gnd: set[str], high_i: set[str]
) -> list[dict[str, Any]]:
    """
    Detect short (<= 3.0 mm) same-net via pairs connected via a secondary layer
    whose straight line on the primary layer (L1) has zero foreign pad/track obstacles.
    """
    vias_by_net: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for v in snap.get("vias", []):
        net = v.get("net", "")
        if net and net not in spec_gnd and net not in high_i:
            vias_by_net[net].append(v)
    pads_l1 = [p for p in snap.get("pads", []) if int(p.get("layer", 0)) in (1, 12)]
    trks_l1 = [t for t in snap.get("tracks", []) if int(t.get("layer", 0)) == 1]
    trks_sec = [t for t in snap.get("tracks", []) if int(t.get("layer", 0)) in (2, 16)]

    findings: list[dict[str, Any]] = []
    for net, vlist in sorted(vias_by_net.items()):
        if len(vlist) < 2:
            continue
        sec_net = [t for t in trks_sec if t.get("net") == net]
        for i in range(len(vlist)):
            for j in range(i + 1, len(vlist)):
                a, b = vlist[i], vlist[j]
                d_ab = dist((a["x"], a["y"]), (b["x"], b["y"]))
                if not (0.60 <= d_ab <= 3.00):
                    continue
                # Must actually have a direct secondary-layer track segment touching one of these vias
                near_sec = any(
                    (dist((t["x1"], t["y1"]), (a["x"], a["y"])) < 0.12 or dist((t["x2"], t["y2"]), (a["x"], a["y"])) < 0.12)
                    and (dist((t["x1"], t["y1"]), (b["x"], b["y"])) < 0.12 or dist((t["x2"], t["y2"]), (b["x"], b["y"])) < 0.12)
                    for t in sec_net
                )
                if not near_sec:
                    continue
                # Check if straight L1 path between a and b is unobstructed by foreign pads/tracks
                blocked = False
                steps = max(12, int(d_ab / 0.12))
                for s in range(steps + 1):
                    u = s / steps
                    x = a["x"] + (b["x"] - a["x"]) * u
                    y = a["y"] + (b["y"] - a["y"]) * u
                    for p in pads_l1:
                        if p.get("net") != net and p["minX"] - 0.25 <= x <= p["maxX"] + 0.25 and p["minY"] - 0.25 <= y <= p["maxY"] + 0.25:
                            blocked = True
                            break
                    if blocked:
                        break
                    for t in trks_l1:
                        if t.get("net") == net:
                            continue
                        dx, dy = t["x2"] - t["x1"], t["y2"] - t["y1"]
                        l2 = dx * dx + dy * dy
                        k = 0.0 if l2 < 1e-9 else max(0.0, min(1.0, ((x - t["x1"]) * dx + (y - t["y1"]) * dy) / l2))
                        if math.hypot(x - (t["x1"] + k * dx), y - (t["y1"] + k * dy)) < float(t["widthMm"]) / 2.0 + 0.25:
                            blocked = True
                            break
                    if blocked:
                        break
                if not blocked:
                    findings.append({
                        "net": net,
                        "distMm": round(d_ab, 3),
                        "viaA": [round(a["x"], 3), round(a["y"], 3)],
                        "viaB": [round(b["x"], 3), round(b["y"], 3)],
                        "viaIds": [a["id"], b["id"]],
                    })
    return findings


def _seg_seg_dist(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float], d: tuple[float, float]) -> float:
    def orient(p: tuple[float, float], q: tuple[float, float], r: tuple[float, float]) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    o1, o2 = orient(a, b, c), orient(a, b, d)
    o3, o4 = orient(c, d, a), orient(c, d, b)
    if (o1 * o2 < 0) and (o3 * o4 < 0):
        return 0.0
    return min(
        pt_seg_dist(a[0], a[1], c[0], c[1], d[0], d[1])[0],
        pt_seg_dist(b[0], b[1], c[0], c[1], d[0], d[1])[0],
        pt_seg_dist(c[0], c[1], a[0], a[1], b[0], b[1])[0],
        pt_seg_dist(d[0], d[1], a[0], a[1], b[0], b[1])[0],
    )


def _pt_in_poly(pt: tuple[float, float], poly: list[tuple[float, float]]) -> bool:
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / (y2 - y1 + 1e-15) + x1):
            inside = not inside
    return inside


def _poly_min_dist(p1: list[tuple[float, float]], p2: list[tuple[float, float]]) -> float:
    for p in p1:
        if _pt_in_poly(p, p2):
            return 0.0
    for p in p2:
        if _pt_in_poly(p, p1):
            return 0.0
    md = 1e9
    for i in range(len(p1)):
        for j in range(len(p2)):
            d = _seg_seg_dist(p1[i], p1[(i + 1) % len(p1)], p2[j], p2[(j + 1) % len(p2)])
            if d < md:
                md = d
    return md


def scan_pour_outline_overlaps(
    snap: dict[str, Any], spec_gnd: set[str], min_gap_mm: float = 0.50
) -> list[dict[str, Any]]:
    """
    Detect same-layer different-net copper pour outlines that overlap or sit closer
    than min_gap_mm (explicit clearance gap required so pours do not interfere).
    """
    by_layer: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for p in snap.get("pours", []):
        pts = p.get("outlineMm")
        if isinstance(pts, list) and len(pts) >= 3 and p.get("net"):
            by_layer[int(p["layer"])].append(p)

    findings: list[dict[str, Any]] = []
    for lay, plist in sorted(by_layer.items()):
        for i in range(len(plist)):
            for j in range(i + 1, len(plist)):
                a, b = plist[i], plist[j]
                if a["net"] == b["net"]:
                    continue
                # Skip complementary split GND planes unless one is non-GND
                if is_gnd_net(a["net"], spec_gnd) and is_gnd_net(b["net"], spec_gnd):
                    continue
                pa = [(float(q[0]), float(q[1])) for q in a["outlineMm"]]
                pb = [(float(q[0]), float(q[1])) for q in b["outlineMm"]]
                d = _poly_min_dist(pa, pb)
                if d < min_gap_mm:
                    findings.append({
                        "layer": lay,
                        "pourA": a.get("name") or a.get("id"),
                        "netA": a["net"],
                        "pourB": b.get("name") or b.get("id"),
                        "netB": b["net"],
                        "outlineGapMm": round(d, 3),
                        "minRequiredMm": min_gap_mm,
                    })
    findings.sort(key=lambda x: (x["outlineGapMm"], x["layer"]))
    return findings


def _segs_properly_intersect(
    a: tuple[float, float], b: tuple[float, float], c: tuple[float, float], d: tuple[float, float]
) -> bool:
    def orient(p: tuple[float, float], q: tuple[float, float], r: tuple[float, float]) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    o1, o2 = orient(a, b, c), orient(a, b, d)
    o3, o4 = orient(c, d, a), orient(c, d, b)
    eps = 1e-7
    return ((o1 > eps and o2 < -eps) or (o1 < -eps and o2 > eps)) and (
        (o3 > eps and o4 < -eps) or (o3 < -eps and o4 > eps)
    )


def scan_square_copper_fills(snap: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Detect copper Polygon Fills (e.g. DC-DC / power copper sheets) containing:
      - 90-deg square corners instead of 135-deg chamfered corners,
      - acute or 0-deg foldback spikes (interior/turning spike < 85 deg), or
      - self-intersecting polygon edges.
    """
    findings: list[dict[str, Any]] = []
    for f in snap.get("copperFills", []):
        pts = f.get("outlineMm")
        if not isinstance(pts, list) or len(pts) < 3:
            continue
        clean: list[tuple[float, float]] = []
        for q in pts:
            pt = (float(q[0]), float(q[1]))
            if not clean or dist(pt, clean[-1]) > 1e-4:
                clean.append(pt)
        if len(clean) > 1 and dist(clean[0], clean[-1]) < 1e-4:
            clean.pop()
        n = len(clean)
        if n < 3:
            continue
        sq_corners = []
        acute_spikes = []
        for i in range(n):
            p0, p1, p2 = clean[(i - 1) % n], clean[i], clean[(i + 1) % n]
            v1 = (p0[0] - p1[0], p0[1] - p1[1])
            v2 = (p2[0] - p1[0], p2[1] - p1[1])
            l1, l2 = math.hypot(*v1), math.hypot(*v2)
            if l1 < 0.05 or l2 < 0.05:
                continue
            cos_a = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
            ang_deg = math.degrees(math.acos(cos_a))
            if abs(ang_deg - 90.0) <= 14.5:
                sq_corners.append([round(p1[0], 3), round(p1[1], 3)])
            elif ang_deg < 75.5:
                acute_spikes.append([round(p1[0], 3), round(p1[1], 3), round(ang_deg, 1)])
        self_intersections = 0
        for i in range(n):
            a, b = clean[i], clean[(i + 1) % n]
            for j in range(i + 2, n):
                if i == 0 and j == n - 1:
                    continue
                c, d = clean[j], clean[(j + 1) % n]
                if _segs_properly_intersect(a, b, c, d):
                    self_intersections += 1
        if sq_corners or acute_spikes or self_intersections > 0:
            findings.append({
                "id": f.get("id"),
                "net": f.get("net"),
                "layer": int(f.get("layer", 1)),
                "squareCornerCount": len(sq_corners),
                "acuteSpikeCount": len(acute_spikes),
                "selfIntersectionCount": self_intersections,
                "sampleCorners": sq_corners[:6],
                "sampleSpikes": acute_spikes[:4],
            })
    findings.sort(key=lambda x: (-(x["selfIntersectionCount"] + x["acuteSpikeCount"]), -x["squareCornerCount"], x["net"] or ""))
    return findings


def scan_ab_diff_pair_hints(snap: dict[str, Any], spec: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Detect industrial A/B or H/L differential bus pairs (e.g. RS-485 A/B, CAN H/L)
    that are present in the netlist but omitted from spec.differentialPairs.
    """
    declared = set()
    for dp in spec.get("differentialPairs", []):
        if dp.get("positive"):
            declared.add(dp["positive"])
        if dp.get("negative"):
            declared.add(dp["negative"])
    nets = sorted({t.get("net") for t in snap.get("tracks", []) if t.get("net")})
    net_set = set(nets)
    findings: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    suffix_pairs = [("_A", "_B"), ("_H", "_L"), ("_DP", "_DN"), ("_P", "_N")]
    bus_keywords = ("485", "422", "CAN", "USB", "LVDS", "DIFF", "ETH", "MDI", "TX", "RX")
    for n in nets:
        up = n.upper()
        for sp, sn in suffix_pairs:
            if up.endswith(sp):
                mate = n[: -len(sp)] + sn
                if mate in net_set and (n not in declared or mate not in declared):
                    if sp in ("_A", "_B", "_H", "_L") and not any(k in up for k in bus_keywords):
                        continue
                    key = (n, mate)
                    if key not in seen:
                        seen.add(key)
                        findings.append({
                            "positive": n,
                            "negative": mate,
                            "pattern": f"{sp}/{sn}",
                            "advice": "Verify if differential bus (e.g. RS-485 A/B, CAN H/L) and add to differentialPairs",
                        })
    return findings


def scan_chevron_v_peaks(snap: dict[str, Any], spec_gnd: set[str]) -> list[dict[str, Any]]:
    """
    Detect tall narrow-apex 45-deg chevron V-peaks (diag -> short flat <= 2.2mm -> opposite diag)
    forming a 90-deg overall turn where flattening across the inner corridor is unobstructed.
    """
    tracks = snap.get("tracks", [])
    vias = snap.get("vias", [])
    pads = snap.get("pads", [])
    by_nl: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for t in tracks:
        net = t.get("net") or ""
        if net and not is_gnd_net(net, spec_gnd):
            by_nl[(net, int(t["layer"]))].append(t)

    def seg_dir(p1: tuple[float, float], p2: tuple[float, float]) -> tuple[int | None, float]:
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        length = math.hypot(dx, dy)
        if length < 0.02:
            return None, 0.0
        ang = (math.degrees(math.atan2(dy, dx)) + 360.0) % 360.0
        return round(ang / 45.0) % 8, length

    def seg_is_clear(net: str, lay: int, p1: tuple[float, float], p2: tuple[float, float], w: float) -> bool:
        clr = w * 0.5 + 0.25
        for v in vias:
            if v.get("net") == net:
                continue
            d, _ = pt_seg_dist(v["x"], v["y"], p1[0], p1[1], p2[0], p2[1])
            if d < clr + float(v.get("diaMm", 0.5)) * 0.5:
                return False
        if lay in (1, 2):
            for p in pads:
                if p.get("net") == net:
                    continue
                if not p.get("isTh") and int(p.get("layer", 0)) != lay:
                    continue
                cx, cy = (p["minX"] + p["maxX"]) * 0.5, (p["minY"] + p["maxY"]) * 0.5
                rad = max((p["maxX"] - p["minX"]) * 0.5, (p["maxY"] - p["minY"]) * 0.5)
                d, _ = pt_seg_dist(cx, cy, p1[0], p1[1], p2[0], p2[1])
                if d < clr + rad:
                    return False
        for t in tracks:
            if int(t["layer"]) != lay or t.get("net") == net:
                continue
            for k in range(11):
                u = k / 10.0
                qx = p1[0] + (p2[0] - p1[0]) * u
                qy = p1[1] + (p2[1] - p1[1]) * u
                d, _ = pt_seg_dist(qx, qy, t["x1"], t["y1"], t["x2"], t["y2"])
                if d < clr + float(t.get("widthMm", 0.25)) * 0.5:
                    return False
        return True

    findings: list[dict[str, Any]] = []
    for (net, lay), tlist in sorted(by_nl.items()):
        adj: dict[tuple[int, int], list[tuple[tuple[int, int], dict[str, Any]]]] = defaultdict(list)
        coords: dict[tuple[int, int], tuple[float, float]] = {}
        for t in tlist:
            p1, p2 = (float(t["x1"]), float(t["y1"])), (float(t["x2"]), float(t["y2"]))
            k1, k2 = snap_pt(*p1), snap_pt(*p2)
            coords[k1], coords[k2] = p1, p2
            adj[k1].append((k2, t))
            adj[k2].append((k1, t))
        seen: set[tuple[str, ...]] = set()
        for kB, nbrsB in adj.items():
            if len(nbrsB) != 2:
                continue
            for kC, t_mid in nbrsB:
                if len(adj[kC]) != 2:
                    continue
                b_mid, l_mid = seg_dir(coords[kB], coords[kC])
                if b_mid is None or b_mid % 2 != 0 or l_mid > 1.2:
                    continue
                prevs = [(k, t) for k, t in adj[kB] if t["id"] != t_mid["id"]]
                nexts = [(k, t) for k, t in adj[kC] if t["id"] != t_mid["id"]]
                if not prevs or not nexts:
                    continue
                kA, t1 = prevs[0]
                kD, t2 = nexts[0]
                b1, l1 = seg_dir(coords[kA], coords[kB])
                b2, l2 = seg_dir(coords[kC], coords[kD])
                if b1 is None or b2 is None or b1 % 2 != 1 or b2 % 2 != 1:
                    continue
                db1, db2 = (b_mid - b1) % 8, (b2 - b_mid) % 8
                if not ((db1 == 1 and db2 == 1) or (db1 == 7 and db2 == 7)):
                    continue
                if min(l1, l2) < 1.2 or (l1 + l2) < 3.5:
                    continue
                key = tuple(sorted([t1["id"], t_mid["id"], t2["id"]]))
                if key in seen:
                    continue
                seen.add(key)
                pA, pB, pC, pD = coords[kA], coords[kB], coords[kC], coords[kD]
                u1 = ((pA[0] - pB[0]) / l1, (pA[1] - pB[1]) / l1)
                u2 = ((pD[0] - pC[0]) / l2, (pD[1] - pC[1]) / l2)
                best_cut = 0.0
                for d_cut in (2.0, 1.5, 1.0, 0.7):
                    if d_cut >= min(l1, l2) - 0.15:
                        continue
                    q1 = (pB[0] + u1[0] * d_cut, pB[1] + u1[1] * d_cut)
                    q2 = (pC[0] + u2[0] * d_cut, pC[1] + u2[1] * d_cut)
                    if seg_is_clear(net, lay, q1, q2, float(t_mid.get("widthMm", 0.25))):
                        best_cut = d_cut
                        break
                if best_cut > 0.0:
                    findings.append({
                        "net": net,
                        "layer": lay,
                        "widthMm": t_mid.get("widthMm"),
                        "apexFlatMm": round(l_mid, 3),
                        "diagLensMm": [round(l1, 2), round(l2, 2)],
                        "flattenableDepthMm": best_cut,
                        "pts": [[round(p[0], 2), round(p[1], 2)] for p in (pA, pB, pC, pD)],
                    })
    findings.sort(key=lambda x: (-x["flattenableDepthMm"], -sum(x["diagLensMm"])))
    return findings


def scan_layer_copper_balance(snap: dict[str, Any]) -> dict[str, Any]:
    """
    Estimate gross copper coverage percentage per active copper layer from pours,
    copperFills, and tracks, flagging large symmetric-layer copper imbalance (> 45%).
    """
    outlines = snap.get("boardOutlines") or snap.get("outlines") or []
    board_area = 0.0
    if outlines:
        min_x = min(o["bbox"]["minX"] for o in outlines if o.get("bbox"))
        max_x = max(o["bbox"]["maxX"] for o in outlines if o.get("bbox"))
        min_y = min(o["bbox"]["minY"] for o in outlines if o.get("bbox"))
        max_y = max(o["bbox"]["maxY"] for o in outlines if o.get("bbox"))
        board_area = max(0.0, (max_x - min_x) * (max_y - min_y))
    if board_area <= 1.0:
        pts_x = [p["x"] for p in snap.get("pads", [])] + [v["x"] for v in snap.get("vias", [])]
        pts_y = [p["y"] for p in snap.get("pads", [])] + [v["y"] for v in snap.get("vias", [])]
        if pts_x and pts_y:
            board_area = max(1.0, (max(pts_x) - min(pts_x) + 4.0) * (max(pts_y) - min(pts_y) + 4.0))
        else:
            return {"boardAreaMm2": 0.0, "layers": [], "imbalanceWarnings": []}

    def poly_area(pts: Any) -> float:
        if not isinstance(pts, list) or len(pts) < 3:
            return 0.0
        a = 0.0
        n = len(pts)
        for i in range(n):
            a += float(pts[i][0]) * float(pts[(i + 1) % n][1]) - float(pts[(i + 1) % n][0]) * float(pts[i][1])
        return abs(a) * 0.5

    copper_layers = sorted(
        {int(p["layer"]) for p in snap.get("pours", []) if p.get("layer")}
        | {int(t["layer"]) for t in snap.get("tracks", []) if t.get("layer")}
        | {int(f["layer"]) for f in snap.get("copperFills", []) if f.get("layer")}
    )
    rows = []
    for lay in copper_layers:
        p_area = sum(poly_area(p.get("outlineMm")) for p in snap.get("pours", []) if int(p["layer"]) == lay)
        f_area = sum(poly_area(f.get("outlineMm")) for f in snap.get("copperFills", []) if int(f["layer"]) == lay)
        t_area = sum(
            dist((t["x1"], t["y1"]), (t["x2"], t["y2"])) * float(t.get("widthMm", 0.25))
            for t in snap.get("tracks", [])
            if int(t["layer"]) == lay
        )
        # Cap gross combined coverage at 100% (tracks inside pours overlap)
        est_pct = min(100.0, round((max(p_area, f_area) + t_area * (0.35 if p_area > board_area * 0.5 else 0.85)) / board_area * 100.0, 1))
        rows.append({
            "layer": lay,
            "pourOutlinePct": round(min(100.0, p_area / board_area * 100.0), 1),
            "fillAreaMm2": round(f_area, 1),
            "trackAreaMm2": round(t_area, 1),
            "estCoveragePct": est_pct,
        })

    by_lay = {r["layer"]: r for r in rows}
    warnings = []
    for pair_name, a, b in [("Outer (L1 vs L2)", 1, 2), ("Inner (L15 vs L16)", 15, 16)]:
        if a in by_lay and b in by_lay:
            delta = abs(by_lay[a]["estCoveragePct"] - by_lay[b]["estCoveragePct"])
            if delta >= 45.0:
                low_lay = a if by_lay[a]["estCoveragePct"] < by_lay[b]["estCoveragePct"] else b
                warnings.append({
                    "pair": pair_name,
                    "deltaPct": round(delta, 1),
                    "lowCopperLayer": low_lay,
                    "advice": f"Layer {low_lay} copper coverage is {delta:.1f}% lower than its symmetric partner; evaluate domain-aligned low-priority GND fill vs warpage/reference requirements.",
                })
    return {"boardAreaMm2": round(board_area, 1), "layers": rows, "imbalanceWarnings": warnings}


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
    ic_interpin = scan_ic_interpin_exits(snap)
    copper_hug = scan_copper_edge_hugging(snap, spec_gnd)
    short_via_bridges = scan_unnecessary_short_via_bridges(snap, spec_gnd, set(spec.get("highCurrentPwrNets", [])))
    pour_overlaps = scan_pour_outline_overlaps(snap, spec_gnd)
    square_fills = scan_square_copper_fills(snap)
    unlisted_ab_diffs = scan_ab_diff_pair_hints(snap, spec)
    chevron_peaks = scan_chevron_v_peaks(snap, spec_gnd)
    copper_balance = scan_layer_copper_balance(snap)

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
            "icInterPinExits": len(ic_interpin),
            "copperEdgeHuggingTracks": len(copper_hug),
            "unnecessaryShortViaBridges": len(short_via_bridges),
            "tightOrOverlappingDiffNetPours": len(pour_overlaps),
            "squareCornerCopperFills": len(square_fills),
            "unlistedDiffBusHints": len(unlisted_ab_diffs),
            "flattenableChevronVPeaks": len(chevron_peaks),
            "layerCopperImbalanceWarnings": len(copper_balance["imbalanceWarnings"]),
        },
        "deadEndStubs": stubs,
        "localDetours": detours,
        "multiViaHopClusters": via_clusters,
        "suboptimalVias": sub_vias,
        "diffPairLaunches": diff_launches,
        "powerCorridors": pwr_corridors,
        "icInterPinExits": ic_interpin,
        "copperEdgeHuggingTracks": copper_hug,
        "unnecessaryShortViaBridges": short_via_bridges,
        "tightOrOverlappingDiffNetPours": pour_overlaps,
        "squareCornerCopperFills": square_fills,
        "unlistedDiffBusHints": unlisted_ab_diffs,
        "chevronVPeaks": chevron_peaks,
        "layerCopperBalance": copper_balance,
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

    print(f"\n[6] IC INTER-PIN GAP EXITS: {s['icInterPinExits']} candidates")
    for x in ic_interpin[:15]:
        print(f"  {x['desig']:8s} L{x['layer']} pins={x['betweenPins']} net={x['trackNet']} seg={x['seg']}")

    print(f"\n[7] SAME-NET TRACKS HUGGING LARGE PAD / FILL EDGE: {s['copperEdgeHuggingTracks']} candidates")
    for x in copper_hug[:15]:
        print(f"  {x['net']:12s} L{x['layer']} {x['region']:16s} gap={x['gapMm']}mm len={x['lengthMm']}mm seg={x['seg']}")

    print(f"\n[8] UNNECESSARY SHORT L1-CLEAR VIA BRIDGES: {s['unnecessaryShortViaBridges']} candidates")
    for x in short_via_bridges[:15]:
        print(f"  {x['net']:12s} dist={x['distMm']}mm {x['viaA']}<->{x['viaB']} ids={x['viaIds']}")

    print(f"\n[9] SAME-LAYER DIFFERENT-NET POUR OUTLINE GAPS (<0.50mm): {s['tightOrOverlappingDiffNetPours']} candidates")
    for x in pour_overlaps[:15]:
        print(f"  L{x['layer']:2d} {x['pourA']}({x['netA']}) <-> {x['pourB']}({x['netB']}) gap={x['outlineGapMm']}mm")

    print(f"\n[10] COPPER FILLS WITH 90-DEG CORNERS / SPIKES / SELF-INTERSECTIONS: {s['squareCornerCopperFills']} candidates")
    for x in square_fills[:15]:
        print(
            f"  L{x['layer']:2d} {str(x['net'] or ''):12s} id={str(x['id'])[:10]} "
            f"sq90={x['squareCornerCount']} spikes={x.get('acuteSpikeCount', 0)} selfInt={x.get('selfIntersectionCount', 0)}"
        )

    print(f"\n[11] UNLISTED DIFF-BUS NAMING HINTS (A/B, H/L, P/N): {s['unlistedDiffBusHints']} candidates")
    for x in unlisted_ab_diffs[:15]:
        print(f"  {x['positive']} / {x['negative']} ({x['pattern']})")

    print(f"\n[12] FLATTENABLE CHEVRON V-PEAKS (NARROW-APEX 45-DEG BENDS): {s['flattenableChevronVPeaks']} candidates")
    for x in chevron_peaks[:15]:
        print(
            f"  {x['net']:14s} L{x['layer']:2d} w={x['widthMm']} apex={x['apexFlatMm']}mm "
            f"diags={x['diagLensMm']} cutD={x['flattenableDepthMm']}mm pts={x['pts']}"
        )

    print(f"\n[13] LAYER COPPER BALANCE (board~{copper_balance['boardAreaMm2']}mm²): {s['layerCopperImbalanceWarnings']} warnings")
    for r in copper_balance["layers"]:
        print(
            f"  L{r['layer']:2d} pourOutline={r['pourOutlinePct']:5.1f}% fills={r['fillAreaMm2']:5.1f}mm² "
            f"tracks={r['trackAreaMm2']:5.1f}mm² estCoverage={r['estCoveragePct']:5.1f}%"
        )
    for w in copper_balance["imbalanceWarnings"]:
        print(f"  [WARN] {w['pair']}: delta={w['deltaPct']}% — {w['advice']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
