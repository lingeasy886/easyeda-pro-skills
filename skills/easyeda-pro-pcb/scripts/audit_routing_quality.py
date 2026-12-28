#!/usr/bin/env python3
"""
Standalone PCB Routing Rules & International Craftsmanship Auditor.

Reads a live canvas snapshot exported by `export_pcb_routing_snapshot.js` and checks:
  1. Per-net track widths and via dimensions
  2. Via-in-SMD-pad bounds & circular hole spacing estimates
  3. Geometry & craftsmanship (IPC-2221 / Altium / ADI / TI / Bogatin / Hartley):
       - Acute angles (< 88 deg, acid traps) within tracks & at T-junctions
       - Sharp 90-deg bends (excluding TH pad centers & T-junctions)
       - Non-octilinear angles (not multiple of 45 deg, excluding short pad snaps)
       - Staircase / short-jog micro-segments (< 0.45 mm zig-zags)
       - Centered orthogonal SMD pad entry (detects diagonal corner stabbing)
       - Signal via counts & GND fanout stub alignment/length
   4. Reference-plane split candidates from calibrated straight-edged poured paths
   5. Cross-domain clearance screening for tracks, pad bounds and vias (excludes pours/fills)
  6. Stitching / return / thermal via inventory: per-net counts, nearest-neighbor spacing,
     signal-via-to-nearest-ground-via proximity and optional spec `stitchingZones` checks
  7. Signal-net trace width consistency (`signalWidthVariationsCount`), same-side routing under
     <=0402 R/C bodies (`trackUnderSmallPassiveCount`), 0603/0805 same-side under-body review
     candidates (`trackUnderMediumPassiveCount`), local meander / opposed return pairs
     (`localMeanderPairsCount`), track joint continuity (`brokenTrackJointsCount`:
     collinear-offset butt joints, subtle kinks and dangling near-miss gaps), and via-detour
     candidates (`viaDetourCandidates` / `redundantViaDetourCandidatesCount`: a middle via
     connecting two different layers between two through-vias on the same signal net, where
     a single-layer redirect may remove the middle via)
  8. Power/ground layer strategy summary (`powerRoutingSummary`): power-layer track share,
     ground track length by layer, and long outer-layer ground trace review candidates
  9. Optional differential-pair checks (`differentialPairChecks`) when `--spec` provides
     `differentialPairs` entries with `positive`/`negative` nets and optional `maxSkewMm`,
     `maxViaCountDiff`, `maxViasPerNet`, `minParallelPct`, `maxUnpairedMm` thresholds:
     reports per-net length, skew, via counts, layer sets and parallel coverage on both sides.

Usage:
  python3 audit_routing_quality.py snapshot.json [--spec domain_spec.json] [--out report.json]
"""
import argparse
import collections
from datetime import datetime
import json
import math
import re
import sys

SNAP_TOL = 0.015  # 15 um endpoint matching tolerance


def pt_key(x, y):
    return (round(x / 0.01) * 0.01, round(y / 0.01) * 0.01)


def pt_to_rect_dist(px, py, x1, y1, x2, y2):
    dx = 0.0 if x1 <= px <= x2 else (x1 - px if px < x1 else px - x2)
    dy = 0.0 if y1 <= py <= y2 else (y1 - py if py < y1 else py - y2)
    return math.hypot(dx, dy)


def pt_to_seg_dist(px, py, ax, ay, bx, by):
    vx, vy = bx - ax, by - ay
    l2 = vx * vx + vy * vy
    if l2 < 1e-9:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / l2))
    return math.hypot(px - (ax + t * vx), py - (ay + t * vy))


def seg_to_seg_dist(ax, ay, bx, by, cx, cy, dx, dy):
    def ccw(p1x, p1y, p2x, p2y, p3x, p3y):
        return (p3y - p1y) * (p2x - p1x) - (p2y - p1y) * (p3x - p1x)

    d1 = ccw(ax, ay, bx, by, cx, cy)
    d2 = ccw(ax, ay, bx, by, dx, dy)
    d3 = ccw(cx, cy, dx, dy, ax, ay)
    d4 = ccw(cx, cy, dx, dy, bx, by)
    if ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and ((d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)):
        return 0.0
    return min(
        pt_to_seg_dist(ax, ay, cx, cy, dx, dy),
        pt_to_seg_dist(bx, by, cx, cy, dx, dy),
        pt_to_seg_dist(cx, cy, ax, ay, bx, by),
        pt_to_seg_dist(dx, dy, ax, ay, bx, by),
    )


def seg_to_rect_dist(ax, ay, bx, by, x1, y1, x2, y2):
    if (x1 <= ax <= x2 and y1 <= ay <= y2) or (x1 <= bx <= x2 and y1 <= by <= y2):
        return 0.0
    return min(
        seg_to_seg_dist(ax, ay, bx, by, x1, y1, x2, y1),
        seg_to_seg_dist(ax, ay, bx, by, x2, y1, x2, y2),
        seg_to_seg_dist(ax, ay, bx, by, x2, y2, x1, y2),
        seg_to_seg_dist(ax, ay, bx, by, x1, y2, x1, y1),
    )


def angle_deg(v1x, v1y, v2x, v2y):
    l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
    if l1 < 1e-6 or l2 < 1e-6:
        return 180.0
    c = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (l1 * l2)))
    return math.degrees(math.acos(c))


def is_octilinear_dir(dx, dy, tol_deg=3.0):
    if math.hypot(dx, dy) < 1e-6:
        return True
    ang = math.degrees(math.atan2(dy, dx)) % 45.0
    return min(ang, 45.0 - ang) <= tol_deg


def load_snapshot(path):
    with open(path, encoding="utf-8-sig") as stream:
        raw = json.load(stream)
    if "ok" in raw and raw["ok"] is not True:
        raise SystemExit("PCB snapshot invoke failed; capture a fresh snapshot.")
    return raw["value"] if isinstance(raw, dict) and "value" in raw and "meta" not in raw else raw


def ratlines_proven_zero(meta):
    evidence = meta.get("ratlines") or {}
    return (isinstance(evidence, dict) and type(meta.get("ratlineTotal")) is int and meta["ratlineTotal"] == 0
            and evidence.get("calculation") == "active" and evidence.get("hasMore") is False
            and type(evidence.get("sampleCount")) is int and evidence["sampleCount"] == 0)


def finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def names(values):
    return isinstance(values, list) and all(isinstance(v, str) and v.strip() for v in values)


def pour_ring(path, scale, axis):
    if not isinstance(path, list) or not path:
        raise ValueError('missing path')
    if path[0] == 'R' and len(path) == 7 and path[5:] == [0, 0] and all(map(finite_number, path[1:])):
        x, y, w, h = path[1:5]
        if w <= 0 or h <= 0:
            raise ValueError('invalid rectangle')
        y2 = y - axis*h
        points = [(x, y), (x+w, y), (x+w, y2), (x, y2)]
    elif len(path) >= 7 and path[2] == 'L':
        points = []
        i = 0
        while i < len(path):
            if path[i] == 'L':
                i += 1
            if i+1 >= len(path) or not all(map(finite_number, path[i:i+2])):
                raise ValueError('unsupported line or curve')
            points.append((path[i], path[i+1]))
            i += 2
    else:
        raise ValueError('unsupported polygon command')
    points = [(x*scale, y*axis*scale) for x, y in points]
    edges = list(zip(points, points[1:] + points[:1]))
    area = sum(x*v-y*u for (x, y), (u, v) in edges)
    if not math.isfinite(area) or not area:
        raise ValueError('degenerate polygon')
    return edges


def reference_planes(snap, layer, pair):
    scale, direction = pair.get('mmPerUnit'), pair.get('yAxis')
    if not finite_number(scale) or scale <= 0 or direction not in ('up', 'down'):
        raise ValueError('confirm poured mmPerUnit and yAxis')
    poured = snap.get('poured')
    if not isinstance(poured, list) or len(poured) != snap['meta'].get('pouredCount'):
        raise ValueError('missing or inconsistent poured records')
    parents = [p for p in snap['pours'] if p['layer'] == layer]
    nets = {p.get('id'): p.get('net') for p in parents}
    if not nets or len(nets) != len(parents) or not names(list(nets)) or not names(list(nets.values())):
        raise ValueError('invalid reference pour identity')
    planes = []
    seen = set()
    for p in poured:
        if not isinstance(p, dict) or type(p.get('layer')) is not int:
            raise ValueError('invalid poured layer')
        pid = p.get('pourId')
        if p['layer'] != layer and pid not in nets:
            continue
        if p['layer'] != layer or pid not in nets or not isinstance(p.get('fills'), list):
            raise ValueError('unmatched poured data')
        seen.add(pid)
        regions = []
        for f in p['fills']:
            if (not isinstance(f, dict) or type(f.get('fill')) is not bool or not finite_number(f.get('lineWidth'))
                    or f['lineWidth'] != 0 or not isinstance(f.get('paths'), list) or not f['paths']):
                raise ValueError('missing path or unsupported stroke')
            edges = [edge for path in f['paths'] for edge in pour_ring(path, scale, 1 if direction == 'up' else -1)]
            regions.append((f['fill'], edges))
        if not any(fill for fill, _ in regions):
            raise ValueError('missing positive copper')
        planes.append((nets[pid], regions))
    if seen != nets.keys():
        raise ValueError('incomplete reference pours')
    return planes


def reference_intervals(tr, planes, margin=0):
    """Sweep nonzero winding along the track; keep holes local to each poured object."""
    x, y = tr['x1'], tr['y1']
    dx, dy = tr['x2']-x, tr['y2']-y
    length2 = dx*dx + dy*dy
    if not length2:
        raise ValueError('zero length track')
    width = tr.get('widthMm')
    if not finite_number(width) or width <= 0:
        raise ValueError('invalid track width for reference screening')
    radius = width / 2 + margin
    nearest = None
    events = collections.defaultdict(list)
    events[0.0] = []
    events[1.0] = []
    for i, (_, regions) in enumerate(planes):
        for j, (_, edges) in enumerate(regions):
            for (a, b), (c, d) in edges:
                if (max(a, c) >= min(x, tr['x2']) - radius and min(a, c) <= max(x, tr['x2']) + radius
                        and max(b, d) >= min(y, tr['y2']) - radius and min(b, d) <= max(y, tr['y2']) + radius):
                    distance = seg_to_seg_dist(x, y, tr['x2'], tr['y2'], a, b, c, d)
                    if distance <= radius + 1e-10 and (nearest is None or distance < nearest['centerDistanceMm']):
                        nearest = dict(centerDistanceMm=distance, edgeClearanceMm=distance-width/2,
                                       net=planes[i][0], positive=regions[j][0], edge=[[a, b], [c, d]])
                u, v = dx*(b-y)-dy*(a-x), dx*(d-y)-dy*(c-x)
                if (u > 0) == (v > 0):
                    continue
                f = u/(u-v)
                t = ((a-x+f*(c-a))*dx + (b-y+f*(d-b))*dy)/length2
                if t < 1:
                    events[max(0., t)].append((i, j, 1 if v > u else -1))
    winding = collections.Counter()
    refs, missing = set(), []
    cuts = sorted(events)
    for start, end in zip(cuts, cuts[1:]):
        for i, j, delta in events[start]:
            winding[i, j] += delta
        active = set()
        for i, (net, regions) in enumerate(planes):
            signs = {fill for j, (fill, _) in enumerate(regions) if winding[i, j]}
            if signs == {True}:
                active.add(net)
        refs.update(active)
        if not active:
            missing.append([start, end])
    return sorted(refs), missing, nearest


def parallel_coverage(tracks, peers, max_gap):
    """Measure projected coverage on one side, retaining uncovered intervals for review."""
    uncovered = []
    total = missing = 0.0
    for a in tracks:
        dx, dy = a['x2'] - a['x1'], a['y2'] - a['y1']
        length = math.hypot(dx, dy)
        if not length:
            continue
        total += length
        ux, uy = dx / length, dy / length
        intervals = []
        for b in peers:
            if b['layer'] != a['layer']:
                continue
            bx, by = b['x2'] - b['x1'], b['y2'] - b['y1']
            bl = math.hypot(bx, by)
            if not bl or abs(ux * bx + uy * by) < 0.94 * bl:
                continue
            x, y = b['x1'] - a['x1'], b['y1'] - a['y1']
            if max(abs(x * uy - y * ux), abs((x + bx) * uy - (y + by) * ux)) > max_gap + 1e-9:
                continue
            lo, hi = sorted((x * ux + y * uy, (x + bx) * ux + (y + by) * uy))
            if hi > 0 and lo < length:
                intervals.append((max(0.0, lo), min(length, hi)))

        def point(s):
            return [round(a['x1'] + s * ux, 6), round(a['y1'] + s * uy, 6)]

        cursor = 0.0
        for start, end in sorted(intervals) + [(length, length)]:
            if start > cursor + 1e-9:
                missing += start - cursor
                uncovered.append(dict(layer=a['layer'], start=point(cursor), end=point(start),
                                      lengthMm=round(start - cursor, 6)))
            cursor = max(cursor, end)
    return (100 * (total - missing) / total if total else 0.0), missing, uncovered


def checked_spec(raw, gaps):
    """Keep auditing usable constraints, but fail the audit on malformed ones."""
    if not isinstance(raw, dict):
        gaps.add('Expected a JSON object for --spec')
        return {}
    net_groups = {'gndNets', 'pwrNets', 'highCurrentPwrNets', 'hvNets', 'zeroViaNets'}
    fields = {
        'referenceLayerPairs': {'signal', 'reference', 'mmPerUnit', 'yAxis', 'allowedNets', 'edgeMarginMm'},
        'domainClearances': {'name', 'netsA', 'netsB', 'minClearanceMm', 'excludePackageComponents'},
        'differentialPairs': {'name', 'positive', 'negative', 'maxSkewMm', 'maxViaCountDiff',
                              'minParallelPct', 'maxPairGapMm', 'maxUnpairedMm', 'maxViasPerNet'},
        'stitchingZones': {'name', 'net', 'minViaCount', 'center', 'radiusMm', 'minX', 'minY', 'maxX', 'maxY'},
    }
    spec = {}
    for key, value in raw.items():
        if key in fields and isinstance(value, list):
            spec[key] = []
            for index, item in enumerate(value):
                if not isinstance(item, dict) or item.keys() - fields[key]:
                    gaps.add(f'Invalid object or unknown field in {key}[{index}]')
                else:
                    spec[key].append(item)
        elif key in net_groups and names(value):
            spec[key] = value
        elif key == 'powerLayerIds' and isinstance(value, list) and all(type(n) is int for n in value):
            spec[key] = value
        elif key == 'primaryRoutingLayer' and type(value) is int:
            spec[key] = value
        elif key == 'allowViaInPad' and isinstance(value, bool):
            spec[key] = value
        else:
            gaps.add(f'Unknown or invalid --spec field: {key}')
    return spec


def main():
    ap = argparse.ArgumentParser(description="Audit PCB routing rules and craftsmanship from live snapshot.")
    ap.add_argument("snapshot", help="JSON output from export_pcb_routing_snapshot.js")
    ap.add_argument('--repeat-of', help='Earlier independent export of the unchanged active PCB')
    ap.add_argument("--spec", help="Optional JSON for net groups, layers, clearance, vias and differential pairs")
    ap.add_argument("--out", help="Optional path to write structured JSON audit report")
    args = ap.parse_args()

    snap = load_snapshot(args.snapshot)
    spec = {}
    if args.spec:
        with open(args.spec, encoding="utf-8-sig") as stream:
            spec = json.load(stream)

    meta = snap["meta"]
    rules = snap.get('rules') if isinstance(snap.get('rules'), dict) else {}
    tracks = snap["tracks"]
    vias = snap["vias"]
    pads = snap["pads"]
    pours = snap["pours"]
    copper_fills = snap.get("copperFills", [])
    cutouts = snap["cutouts"]
    layers = meta.get('copperLayers')
    layers = layers if isinstance(layers, list) else []
    copper_layers = {layer['id'] for layer in layers if isinstance(layer, dict) and type(layer.get('id')) is int}
    known_nets = {item.get('net') for items in (tracks, vias, pads, pours, copper_fills) for item in items if item.get('net')}
    evidence = rules.get('evidenceGaps')
    gaps = set(evidence) if names(evidence) else {'Missing or invalid rules.evidenceGaps'}
    repeat = None
    if args.repeat_of:
        previous = load_snapshot(args.repeat_of)
        before = previous.get('meta', {}).get('exportedAt')
        after = meta.get('exportedAt')
        changes = []
        try:
            stamps = [datetime.strptime(t, '%Y-%m-%dT%H:%M:%S.%fZ') for t in (before, after)]
            later = stamps[0] < stamps[1]
        except (TypeError, ValueError):
            later = False
        if not later:
            changes.append('meta.exportedAt (expected a later export)')
        for key in sorted(previous.keys() | snap.keys()):
            a, b = previous.get(key), snap.get(key)
            if key == 'meta':
                a, b = [{k: v for k, v in m.items() if k != 'exportedAt'} for m in (a, b)]
            if key not in previous or key not in snap or a != b:
                changes.append(key)
        if changes:
            gaps.add('Repeat capture differs: ' + ', '.join(changes))
        repeat = dict(previousExport=before, changedSections=changes)
    spec = checked_spec(spec, gaps)
    if (not copper_layers or len(copper_layers) != len(layers)
            or any(type(t['layer']) is not int or t['layer'] not in copper_layers
                   for items in (tracks, pours, copper_fills) for t in items)
            or any(type(p['layer']) is not int or p['layer'] not in copper_layers for p in pads if not p['isTh'])):
        gaps.add('Missing or inconsistent copper layers')
    if not names([meta.get('projectUuid'), meta.get('pcbUuid')]):
        gaps.add('Missing project or PCB identity')
    for field, items in [('trackSegmentCount', tracks), ('padCount', pads), ('viaCount', vias),
                         ('pourCount', pours), ('componentCount', snap.get('components', [])), ('copperFillCount', copper_fills)]:
        if type(meta.get(field)) is not int or meta[field] != len(items):
            gaps.add(f'Missing or inconsistent {field}')

    net_to_class = rules.get("netToClass", {})
    track_rules = rules.get("trackRules", {})
    net_rule_map = rules.get("netClassRuleMap", {})
    via_rules = rules.get('viaRules', {})
    def limits(net, category, catalog):
        nc = net_to_class.get(net)
        if 'netRules' in rules:
            row = rules['netRules'].get(net, {})
            if category not in row:
                gaps.add(f'Missing {category} assignment for {net}')
                return {}, 'unresolved'
        else:
            row = net_rule_map.get(nc, {})
            if nc and not row:
                gaps.add(f'Missing rule mapping for class {nc}')
        name = row.get(category, 'default')
        if name == 'default':
            defaults = [k for k, r in catalog.items() if r.get('isDefault') is True]
            if len(defaults) != 1:
                gaps.add(f'Missing or ambiguous default {category}')
                return {}, 'default'
            name = defaults[0]
        if not isinstance(name, str) or name not in catalog:
            gaps.add(f'Unknown {category} for {net}: {name}')
            return {}, 'unresolved'
        return catalog[name], name

    # Build pad lookup for TH centers and SMD pads
    th_centers = [(p["x"], p["y"], p) for p in pads if p["isTh"]]
    smd_pads = [p for p in pads if not p["isTh"]]
    via_centers = [(v["x"], v["y"], v) for v in vias]

    def near_th_pad(x, y, rad=0.20):
        return any(math.hypot(x - px, y - py) <= rad for px, py, _ in th_centers)

    def near_any_pad(x, y, net, layer):
        for p in pads:
            if p["net"] != net:
                continue
            if not p["isTh"] and p["layer"] != layer:
                continue
            if p["minX"] - 0.08 <= x <= p["maxX"] + 0.08 and p["minY"] - 0.08 <= y <= p["maxY"] + 0.08:
                return p
        return None

    # =========================================================================
    # 1. TRACK WIDTH COMPLIANCE
    # =========================================================================
    width_violations = []
    min_width_by_class = collections.defaultdict(lambda: 1e9)
    for tr in tracks:
        lim, rname = limits(tr['net'], 'Track', track_rules)
        if (not all(finite_number(lim.get(k)) for k in ('minMm', 'maxMm'))
                or not 0 < lim['minMm'] <= lim['maxMm']):
            gaps.add(f'Missing track width limits: {rname}')
            continue
        nc = net_to_class.get(tr["net"], "UNCLASSED")
        if tr["widthMm"] < min_width_by_class[nc]:
            min_width_by_class[nc] = tr["widthMm"]
        if lim.get("minMm") and tr["widthMm"] < lim["minMm"] - 0.005:
            width_violations.append({
                "net": tr["net"], "layer": tr["layer"], "widthMm": tr["widthMm"],
                "minMm": lim["minMm"], "rule": rname, "pos": [tr["x1"], tr["y1"]],
            })
        if lim.get("maxMm") and tr["widthMm"] > lim["maxMm"] + 0.005:
            width_violations.append({
                "net": tr["net"], "layer": tr["layer"], "widthMm": tr["widthMm"],
                "maxMm": lim["maxMm"], "rule": rname, "pos": [tr["x1"], tr["y1"]],
            })

    # =========================================================================
    # 2. VIA SIZE, VIA-IN-SMD-PAD & HOLE-TO-HOLE AUDIT
    # =========================================================================
    hole2hole_req = rules.get("otherSpacing", {}).get("hole2HoleMm")
    via_in_pad_allowed = spec['allowViaInPad'] if 'allowViaInPad' in spec else (len(copper_layers) >= 6)
    via_size_violations = []
    via_in_smd_pad = []
    via_in_smd_pad_allowed = []
    hole2hole_violations = []
    min_h2h = (1e9, None)

    for v in vias:
        legacy = 'viaRules' not in rules and 'netRules' not in rules
        if legacy and net_rule_map.get(net_to_class.get(v['net']), {}).get('Via Size', 'default') == 'default':
            rule, name = rules.get('viaSize', {}), 'default'
        else:
            rule, name = limits(v['net'], 'Via Size', via_rules)
        for key in ('drill', 'dia'):
            low, high = rule.get(key+'MinMm'), rule.get(key+'MaxMm')
            if not finite_number(low) or low <= 0 or ((not legacy or high is not None) and
                                                      (not finite_number(high) or high < low)):
                gaps.add(f'Missing via limits: {name}')
                continue
            size = v[key+'Mm']
            if size < low - 0.005 or (high is not None and size > high + 0.005):
                issue = key + (' < min' if size < low else ' > max')
                via_size_violations.append({'via': v, 'rule': name, 'issue': issue})
        # Via-in-SMD-pad check (6+ layer boards allow same-net VIPPO by default; 2/4-layer require explicit allowViaInPad)
        for p in smd_pads:
            if p["minX"] <= v["x"] <= p["maxX"] and p["minY"] <= v["y"] <= p["maxY"]:
                entry = {
                    "viaNet": v["net"], "pos": [v["x"], v["y"]],
                    "pad": f"{p['desig']}.{p['pad']}({p['net']})",
                }
                same_net = bool(v.get("net")) and v.get("net") == p.get("net")
                if via_in_pad_allowed and same_net:
                    via_in_smd_pad_allowed.append(entry)
                else:
                    via_in_smd_pad.append(entry)

    # All drilled holes (vias + TH pads with holeMm > 0)
    all_holes = [("VIA:" + v["net"], v["x"], v["y"], v["drillMm"] * 0.5, 0, 0) for v in vias]
    for p in pads:
        if p['isTh'] and (not finite_number(p.get('holeMm')) or p['holeMm'] <= 0):
            gaps.add('Missing drill size for multilayer pad; check pad geometry')
        elif p['isTh']:
            offsets = p.get('holeOffsetMil')
            if (not isinstance(offsets, list) or len(offsets) != 2 or not all(map(finite_number, offsets))
                    or math.hypot(*offsets) * 0.0254 > 0.0005):
                gaps.add('Unknown or offset drill center; verify Excellon coordinates')
                continue
            dx = dy = 0
            if p.get('holeType') == 'SLOT':
                length, angle = p.get('slotLengthMm'), p.get('holeAngleDeg')
                if not finite_number(length) or length < p['holeMm'] or not finite_number(angle):
                    gaps.add('Missing or invalid slot geometry')
                    continue
                half = (length - p['holeMm']) / 2
                dx, dy = half * math.cos(math.radians(angle)), half * math.sin(math.radians(angle))
            elif p.get('holeType') != 'ROUND':
                gaps.add('Unknown drill shape; recapture and check Excellon')
                continue
            all_holes.append((f"{p['desig']}.{p['pad']}({p['net']})", p['x'], p['y'], p['holeMm'] / 2, dx, dy))

    if len(all_holes) > 1 and (not finite_number(hole2hole_req) or hole2hole_req < 0):
        gaps.add('Missing hole spacing rule')
        hole2hole_req = None
    for i in range(len(all_holes)):
        n1, x1, y1, r1, dx1, dy1 = all_holes[i]
        for j in range(i + 1, len(all_holes)):
            n2, x2, y2, r2, dx2, dy2 = all_holes[j]
            gap = seg_to_seg_dist(x1-dx1, y1-dy1, x1+dx1, y1+dy1,
                                  x2-dx2, y2-dy2, x2+dx2, y2+dy2) - r1 - r2
            if gap < min_h2h[0]:
                min_h2h = (gap, (n1, n2, [round(x1, 2), round(y1, 2)], [round(x2, 2), round(y2, 2)]))
            if hole2hole_req is not None and gap < hole2hole_req - 0.005:
                hole2hole_violations.append({
                    "h1": n1, "h2": n2, "gapMm": round(gap, 3), "reqMm": hole2hole_req,
                    "pos": [round(x1, 2), round(y1, 2)],
                })

    # =========================================================================
    # 3. GRAPH-BASED GEOMETRY & CRAFTSMANSHIP AUDIT
    # =========================================================================
    # Group tracks by (net, layer) and build endpoint adjacency graph
    node_edges = collections.defaultdict(list)
    non_octilinear_segs = []
    short_segs = []

    for idx, tr in enumerate(tracks):
        dx, dy = tr["x2"] - tr["x1"], tr["y2"] - tr["y1"]
        seg_len = math.hypot(dx, dy)
        if seg_len < 1e-4:
            continue
        k1 = (tr["net"], tr["layer"], pt_key(tr["x1"], tr["y1"]))
        k2 = (tr["net"], tr["layer"], pt_key(tr["x2"], tr["y2"]))
        node_edges[k1].append((idx, dx, dy, seg_len, (tr["x2"], tr["y2"])))
        node_edges[k2].append((idx, -dx, -dy, seg_len, (tr["x1"], tr["y1"])))

        # Non-octilinear check (ignore ultra-short pad-center snaps <= 0.35 mm)
        if seg_len > 0.35 and not is_octilinear_dir(dx, dy, tol_deg=3.0):
            ang = round(math.degrees(math.atan2(dy, dx)) % 180.0, 1)
            non_octilinear_segs.append({
                "net": tr["net"], "layer": tr["layer"], "lenMm": round(seg_len, 2),
                "angleDeg": ang, "p1": [tr["x1"], tr["y1"]], "p2": [tr["x2"], tr["y2"]],
            })
        if seg_len < 0.45:
            short_segs.append(idx)

    acute_angles = []
    sharp_90_bends = []
    staircase_jogs = []

    for (net, layer, pk), inc in node_edges.items():
        deg = len(inc)
        if deg < 2:
            continue
        x, y = pk
        at_th = near_th_pad(x, y, rad=0.25)
        at_pad = near_any_pad(x, y, net, layer) is not None
        # Check pairwise angles between incident segments at this node
        for a_i in range(deg):
            idx1, vx1, vy1, l1, _ = inc[a_i]
            for b_i in range(a_i + 1, deg):
                idx2, vx2, vy2, l2, _ = inc[b_i]
                ang = angle_deg(vx1, vy1, vx2, vy2)
                if ang < 87.5:
                    # Ignore two branches both landing inside the same pad body (e.g. pad-center Y-fanout)
                    if at_pad and min(l1, l2) < 0.30:
                        continue
                    acute_angles.append({
                        "net": net, "layer": layer, "angleDeg": round(ang, 1),
                        "pos": [round(x, 2), round(y, 2)], "degree": deg,
                        "lens": [round(l1, 2), round(l2, 2)],
                    })
                elif deg == 2 and 87.5 <= ang <= 95.0 and not at_pad:
                    at_via = any(
                        v["net"] == net and math.hypot(v["x"] - x, v["y"] - y) <= v["diaMm"] * 0.5 + 0.08
                        for v in vias
                    )
                    if not at_via:
                        sharp_90_bends.append({
                            "net": net, "layer": layer, "angleDeg": round(ang, 1),
                            "pos": [round(x, 2), round(y, 2)],
                            "lens": [round(l1, 2), round(l2, 2)],
                        })
        # Staircase jog: degree-2 bend where BOTH incident segments are < 0.45 mm and not collinear
        if deg == 2:
            (_, vx1, vy1, l1, _), (_, vx2, vy2, l2, _) = inc
            ang = angle_deg(vx1, vy1, vx2, vy2)
            if l1 < 0.45 and l2 < 0.45 and ang < 168.0 and not at_pad:
                staircase_jogs.append({
                    "net": net, "layer": layer, "angleDeg": round(ang, 1),
                    "pos": [round(x, 2), round(y, 2)], "lens": [round(l1, 2), round(l2, 2)],
                })

    # =========================================================================
    # 4. SMD PAD CENTERED ORTHOGONAL ENTRY & ZERO CORNER-SLICE AUDIT
    # =========================================================================
    non_orthogonal_pad_entries = []
    seen_pad_entries = set()
    for p in smd_pads:
        if not p["net"]:
            continue
        pminx, pmaxx, pminy, pmaxy = p["minX"], p["maxX"], p["minY"], p["maxY"]
        for tr in tracks:
            if tr["net"] != p["net"] or tr["layer"] != p["layer"]:
                continue
            ox, oy = tr["x2"] - tr["x1"], tr["y2"] - tr["y1"]
            slen = math.hypot(ox, oy)
            if slen < 0.15:
                continue
            ang_hv = min(
                abs(math.degrees(math.atan2(abs(oy), abs(ox)))),
                abs(90.0 - math.degrees(math.atan2(abs(oy), abs(ox)))),
            )
            if ang_hv <= 12.0:
                continue
            d1_box = pt_to_rect_dist(tr["x1"], tr["y1"], pminx, pminy, pmaxx, pmaxy)
            d2_box = pt_to_rect_dist(tr["x2"], tr["y2"], pminx, pminy, pmaxx, pmaxy)
            # Ignore diagonal segments completely contained inside the pad copper bbox
            if d1_box == 0.0 and d2_box == 0.0:
                continue
            crosses_pad_edge = (
                (d1_box == 0.0) != (d2_box == 0.0)
                or min(
                    seg_to_seg_dist(tr["x1"], tr["y1"], tr["x2"], tr["y2"], pminx, pminy, pmaxx, pminy),
                    seg_to_seg_dist(tr["x1"], tr["y1"], tr["x2"], tr["y2"], pmaxx, pminy, pmaxx, pmaxy),
                    seg_to_seg_dist(tr["x1"], tr["y1"], tr["x2"], tr["y2"], pmaxx, pmaxy, pminx, pmaxy),
                    seg_to_seg_dist(tr["x1"], tr["y1"], tr["x2"], tr["y2"], pminx, pmaxy, pminx, pminy),
                ) <= 0.02
            )
            if crosses_pad_edge:
                key = (p["desig"], p["pad"], tr["id"])
                if key not in seen_pad_entries:
                    seen_pad_entries.add(key)
                    non_orthogonal_pad_entries.append({
                        "pad": f"{p['desig']}.{p['pad']}", "net": p["net"], "layer": tr["layer"],
                        "offAxisDeg": round(ang_hv, 1), "segLenMm": round(slen, 2),
                        "pos": [round(p["x"], 2), round(p["y"], 2)],
                        "reason": "diagonal_crosses_pad_edge",
                    })
                continue
            # Catch bends occurring < 0.08 mm outside pad copper boundary when fed by a straight stub from that pad
            near_pt = (tr["x1"], tr["y1"]) if d1_box <= d2_box else (tr["x2"], tr["y2"])
            near_d = min(d1_box, d2_box)
            if 0.0 < near_d < 0.08:
                nx, ny = near_pt
                k_near = (tr["net"], tr["layer"], pt_key(nx, ny))
                inc = node_edges.get(k_near, [])
                stub_into_pad = False
                for oidx, _, _, _, (ex, ey) in inc:
                    if tracks[oidx]["id"] == tr["id"]:
                        continue
                    if pt_to_rect_dist(ex, ey, pminx, pminy, pmaxx, pmaxy) == 0.0:
                        stub_into_pad = True
                        break
                if stub_into_pad:
                    key = (p["desig"], p["pad"], tr["id"])
                    if key not in seen_pad_entries:
                        seen_pad_entries.add(key)
                        non_orthogonal_pad_entries.append({
                            "pad": f"{p['desig']}.{p['pad']}", "net": p["net"], "layer": tr["layer"],
                            "offAxisDeg": round(ang_hv, 1), "segLenMm": round(slen, 2),
                            "pos": [round(nx, 2), round(ny, 2)],
                            "reason": f"bend_too_close_to_pad_edge_{round(near_d, 3)}mm",
                        })

    # =========================================================================
    # 5. VIA COUNTS PER SIGNAL NET & GND FANOUT ALIGNMENT
    # =========================================================================
    vias_by_net = collections.Counter(v["net"] for v in vias)
    high_via_signals = []
    gnd_nets = set(spec.get("gndNets", ["GND", "AGND", "DGND", "PGND"]))
    def is_guard_net(net):
        nc = str(net_to_class.get(net, ""))
        return "GUARD" in str(net).upper() or "GUARD" in nc.upper()
    pwr_nets = set(spec.get("pwrNets", []))
    for net, cnt in vias_by_net.most_common():
        nc = net_to_class.get(net, "")
        is_gnd_or_pwr_cls = (nc.startswith("GND") or nc.startswith("PWR") or "GUARD" in nc.upper())
        if net in gnd_nets or net in pwr_nets or is_gnd_or_pwr_cls:
            continue
        if cnt >= 4:
            high_via_signals.append({"net": net, "viaCount": cnt})

    # Check direct SMD ground pad to via stubs on the pad's actual layer.
    gnd_stub_non_cardinal = []
    gnd_stub_long = []
    for v in vias:
        if v["net"] not in gnd_nets:
            continue
        for tr in tracks:
            if tr["net"] != v["net"]:
                continue
            d1 = math.hypot(tr["x1"] - v["x"], tr["y1"] - v["y"])
            d2 = math.hypot(tr["x2"] - v["x"], tr["y2"] - v["y"])
            if d1 < 0.03 or d2 < 0.03:
                ox, oy = (tr["x2"], tr["y2"]) if d1 < 0.03 else (tr["x1"], tr["y1"])
                p = near_any_pad(ox, oy, v["net"], tr['layer'])
                if p and not p["isTh"]:
                    slen = math.hypot(tr["x2"] - tr["x1"], tr["y2"] - tr["y1"])
                    dx, dy = abs(tr["x2"] - tr["x1"]), abs(tr["y2"] - tr["y1"])
                    ang_hv = min(math.degrees(math.atan2(dy, dx)), 90.0 - math.degrees(math.atan2(dy, dx))) if slen > 0.05 else 0.0
                    if ang_hv > 5.0:
                        gnd_stub_non_cardinal.append({
                            "pad": f"{p['desig']}.{p['pad']}", "net": v["net"],
                            "lenMm": round(slen, 2), "offAxisDeg": round(ang_hv, 1),
                            "viaPos": [v["x"], v["y"]],
                        })
                    if slen > 2.2:
                        gnd_stub_long.append({
                            "pad": f"{p['desig']}.{p['pad']}", "net": v["net"],
                            "lenMm": round(slen, 2), "viaPos": [v["x"], v["y"]],
                        })

    # =========================================================================
    # 5.5 NEW CRAFTSMANSHIP CHECKS (4 USER-ADDED ENGINEERING RULES)
    #   (A) Duplicate / collinearly overlapping same-net same-layer tracks
    #   (B) Chained close redundant signal vias (< 2.0 mm)
    #   (C) Short 45-deg chamfers (< 0.70 mm) & mergeable adjacent 45-deg bends
    #   (D) Secondary-layer span vs primary-layer obstacles
    #   (E) Power rail track width & copper-pour coverage
    # =========================================================================
    # (A) Duplicate / overlapping same-net same-layer track segments
    duplicate_overlapping_tracks = []
    segs_by_nl = collections.defaultdict(list)
    for idx, tr in enumerate(tracks):
        if math.hypot(tr["x2"] - tr["x1"], tr["y2"] - tr["y1"]) >= 0.01:
            segs_by_nl[(tr["net"], tr["layer"])].append((idx, tr))

    for (net, layer), slist in segs_by_nl.items():
        n_s = len(slist)
        for i in range(n_s):
            idx1, a = slist[i]
            ax1, ay1, ax2, ay2 = a["x1"], a["y1"], a["x2"], a["y2"]
            al = math.hypot(ax2 - ax1, ay2 - ay1)
            ux, uy = (ax2 - ax1) / al, (ay2 - ay1) / al
            for j in range(i + 1, n_s):
                idx2, b = slist[j]
                bx1, by1, bx2, by2 = b["x1"], b["y1"], b["x2"], b["y2"]
                bl = math.hypot(bx2 - bx1, by2 - by1)
                vx, vy = (bx2 - bx1) / bl, (by2 - by1) / bl
                # Parallel check (|dot| > 0.996 => within ~5 deg)
                if abs(ux * vx + uy * vy) < 0.996:
                    continue
                # Lateral perpendicular distance from b's endpoints to line through a
                lat1 = abs((bx1 - ax1) * (-uy) + (by1 - ay1) * ux)
                lat2 = abs((bx2 - ax1) * (-uy) + (by2 - ay1) * ux)
                if max(lat1, lat2) > 0.10:
                    continue
                # Longitudinal projection overlap along a's axis
                p1 = (bx1 - ax1) * ux + (by1 - ay1) * uy
                p2 = (bx2 - ax1) * ux + (by2 - ay1) * uy
                ov_lo = max(0.0, min(p1, p2))
                ov_hi = min(al, max(p1, p2))
                if ov_hi - ov_lo > 0.05:
                    duplicate_overlapping_tracks.append({
                        "net": net, "layer": layer,
                        "overlapMm": round(ov_hi - ov_lo, 2),
                        "lateralMm": round(max(lat1, lat2), 3),
                        "seg1": [[ax1, ay1], [ax2, ay2]],
                        "seg2": [[bx1, by1], [bx2, by2]],
                    })

    # (B) Chained close redundant vias on same SIGNAL net (< 2.0 mm, excl GND & ALL power nets which intentionally use multi-via stitching clusters!)
    high_curr_pwr = set(spec.get("highCurrentPwrNets", []))
    chained_close_vias = []
    vias_grouped = collections.defaultdict(list)
    for v in vias:
        vias_grouped[v["net"]].append(v)
    for net, vlist in vias_grouped.items():
        nc = net_to_class.get(net, "")
        is_pwr_or_gnd = (
            net in gnd_nets or net in pwr_nets or net in high_curr_pwr
            or nc.startswith("GND") or nc.startswith("PWR") or "GUARD" in nc.upper()
        )
        if is_pwr_or_gnd:
            continue
        for i in range(len(vlist)):
            for j in range(i + 1, len(vlist)):
                d = math.hypot(vlist[i]["x"] - vlist[j]["x"], vlist[i]["y"] - vlist[j]["y"])
                if d < 2.0:
                    chained_close_vias.append({
                        "net": net, "distMm": round(d, 2),
                        "v1": [vlist[i]["x"], vlist[i]["y"]],
                        "v2": [vlist[j]["x"], vlist[j]["y"]],
                    })

    # (C) Short 45-deg chamfers (< 0.70 mm) & mergeable adjacent 45-deg bends (short straight bridge < 1.20 mm)
    short_45_chamfers = []
    mergeable_double_bends = []

    def seg_kind(tr):
        dx, dy = abs(tr["x2"] - tr["x1"]), abs(tr["y2"] - tr["y1"])
        l = math.hypot(dx, dy)
        if l < 1e-4:
            return "ZERO", 0.0
        if dy < 0.03:
            return "H", l
        if dx < 0.03:
            return "V", l
        if abs(dx - dy) / l < 0.08:
            return "D", l
        return "OTHER", l

    for idx, tr in enumerate(tracks):
        kind, slen = seg_kind(tr)
        k1 = (tr["net"], tr["layer"], pt_key(tr["x1"], tr["y1"]))
        k2 = (tr["net"], tr["layer"], pt_key(tr["x2"], tr["y2"]))
        inc1 = node_edges.get(k1, [])
        inc2 = node_edges.get(k2, [])
        if len(inc1) == 2 and len(inc2) == 2:
            o1_idx = inc1[1][0] if inc1[0][0] == idx else inc1[0][0]
            o2_idx = inc2[1][0] if inc2[0][0] == idx else inc2[0][0]
            k_o1, l_o1 = seg_kind(tracks[o1_idx])
            k_o2, l_o2 = seg_kind(tracks[o2_idx])
            # Short 45-deg chamfer sandwiched between H and V
            if kind == "D" and slen < 0.70 and {k_o1, k_o2} == {"H", "V"} and min(l_o1, l_o2) >= 0.80:
                short_45_chamfers.append({
                    "net": tr["net"], "layer": tr["layer"], "chamferLenMm": round(slen, 2),
                    "adjLensMm": [round(l_o1, 2), round(l_o2, 2)],
                    "pos": [round((tr["x1"] + tr["x2"]) * 0.5, 2), round((tr["y1"] + tr["y2"]) * 0.5, 2)],
                })
            # Mergeable double-bend: short H or V (< 1.20 mm) sandwiched between two 45-deg diagonals
            if kind in ("H", "V") and slen < 1.20 and k_o1 == "D" and k_o2 == "D":
                mergeable_double_bends.append({
                    "net": tr["net"], "layer": tr["layer"], "midLenMm": round(slen, 2),
                    "diagLensMm": [round(l_o1, 2), round(l_o2, 2)],
                    "pos": [round((tr["x1"] + tr["x2"]) * 0.5, 2), round((tr["y1"] + tr["y2"]) * 0.5, 2)],
                })

    # (D) Advisory span screening only when the primary routing layer is known.
    long_secondary_bridges = []
    primary = spec.get('primaryRoutingLayer')
    if primary is not None and primary not in copper_layers:
        gaps.add('Invalid primaryRoutingLayer')
        primary = None
    primary_tracks = [t for t in tracks if t['layer'] == primary]
    primary_pads = [p for p in pads if p['isTh'] or p['layer'] == primary]
    for (net, layer), slist in segs_by_nl.items():
        nc = net_to_class.get(net, "")
        is_gnd_or_pwr_cls = (nc.startswith("GND") or nc.startswith("PWR") or "GUARD" in nc.upper())
        if primary is None or layer == primary or net in gnd_nets or net in pwr_nets or is_gnd_or_pwr_cls:
            continue
        # Connected components on this secondary layer
        adj = collections.defaultdict(list)
        seg_map = {}
        for idx, tr in slist:
            u = pt_key(tr["x1"], tr["y1"])
            v = pt_key(tr["x2"], tr["y2"])
            adj[u].append((v, idx))
            adj[v].append((u, idx))
            seg_map[idx] = tr
        seen_nodes = set()
        for start_u in list(adj.keys()):
            if start_u in seen_nodes:
                continue
            comp_segs = set()
            q = [start_u]
            seen_nodes.add(start_u)
            while q:
                cur = q.pop()
                for nxt, sidx in adj[cur]:
                    comp_segs.add(sidx)
                    if nxt not in seen_nodes:
                        seen_nodes.add(nxt)
                        q.append(nxt)
            total_len = sum(math.hypot(seg_map[i]["x2"] - seg_map[i]["x1"], seg_map[i]["y2"] - seg_map[i]["y1"]) for i in comp_segs)
            if total_len < 6.0:
                continue
            # Sample at most 1 mm apart against other-net track centerlines and pad bounds.
            total_samples = 0
            covered_samples = 0
            for i in comp_segs:
                tr = seg_map[i]
                sl = math.hypot(tr["x2"] - tr["x1"], tr["y2"] - tr["y1"])
                steps = max(1, int(math.ceil(sl / 1.0)))
                for s in range(steps + 1):
                    t = s / steps
                    px = tr["x1"] + (tr["x2"] - tr["x1"]) * t
                    py = tr["y1"] + (tr["y2"] - tr["y1"]) * t
                    total_samples += 1
                    if (any(t['net'] != net and pt_to_seg_dist(px, py, t['x1'], t['y1'], t['x2'], t['y2']) < 0.75
                            for t in primary_tracks)
                            or any(p['net'] != net and pt_to_rect_dist(px, py, p['minX'], p['minY'], p['maxX'], p['maxY']) < 0.75
                                   for p in primary_pads)):
                        covered_samples += 1
            block_pct = round(100.0 * covered_samples / max(1, total_samples), 1)
            if block_pct < 45.0:
                rep_tr = seg_map[next(iter(comp_segs))]
                long_secondary_bridges.append({
                    "net": net, "layer": layer, "spanLenMm": round(total_len, 2),
                    'primaryLayer': primary, 'primaryObstacleCoveragePct': block_pct,
                    "samplePos": [rep_tr["x1"], rep_tr["y1"]],
                })

    # (E) Power rail track width & local copper-fill / pour coverage audit
    pour_nets = {pr["net"] for pr in pours if pr.get("net")}
    fill_nets = {fl["net"] for fl in copper_fills if fl.get("net")}
    all_pwr_nets = set(pwr_nets) | {n for n, c in net_to_class.items() if "PWR" in c}
    power_rail_audit = []
    thin_power_rails = []
    for pnet in sorted(all_pwr_nets):
        ptrs = [t for t in tracks if t["net"] == pnet]
        has_pour = pnet in pour_nets
        has_fill = pnet in fill_nets
        if not ptrs and not has_fill and not has_pour:
            continue
        widths = sorted(t["widthMm"] for t in ptrs) if ptrs else [0.0]
        tot_len = round(sum(math.hypot(t["x2"] - t["x1"], t["y2"] - t["y1"]) for t in ptrs), 2)
        min_w = widths[0]
        med_w = widths[len(widths) // 2]
        # Count segments < 0.50 mm (outside short <1.5 mm IC pin neck-downs)
        long_thin = sum(1 for t in ptrs if t["widthMm"] < 0.50 and math.hypot(t["x2"] - t["x1"], t["y2"] - t["y1"]) >= 1.5)
        rec = {
            "net": pnet, "segCount": len(ptrs), "totalLenMm": tot_len,
            "minWidthMm": min_w, "medianWidthMm": med_w,
            "hasCopperPour": has_pour, "hasCopperFill": has_fill, "longThinSegsLt050": long_thin,
        }
        power_rail_audit.append(rec)
        if not (has_pour or has_fill) and long_thin > 0:
            thin_power_rails.append(rec)

    # (F) Unused / non-functional vias (0 or 1 copper layer) + Ground stitching vias inventory (multi-layer pour-only GND vias)
    unused_vias = []
    gnd_stitching_vias = []
    for v in vias:
        vx, vy, vr, vnet = v["x"], v["y"], v["diaMm"] * 0.5, v["net"]
        conn_layers = {}
        for lay in sorted(copper_layers):
            hits = []
            for tr in tracks:
                if tr["layer"] == lay and tr["net"] == vnet:
                    if pt_to_seg_dist(vx, vy, tr["x1"], tr["y1"], tr["x2"], tr["y2"]) <= vr + tr["widthMm"] * 0.5 + 0.05:
                        hits.append("TRK")
                        break
            for p in pads:
                if p["net"] == vnet and (p["isTh"] or p["layer"] == lay):
                    if pt_to_rect_dist(vx, vy, p["minX"], p["minY"], p["maxX"], p["maxY"]) <= vr + 0.05:
                        hits.append("PAD")
                        break
            for fl in copper_fills:
                if fl["layer"] == lay and fl.get("net") == vnet and fl.get("bbox"):
                    b = fl["bbox"]
                    if b["minX"] - vr <= vx <= b["maxX"] + vr and b["minY"] - vr <= vy <= b["maxY"] + vr:
                        hits.append("FILL")
                        break
            for pr in pours:
                if pr["layer"] == lay and pr.get("net") == vnet and pr.get("bbox"):
                    b = pr["bbox"]
                    if b["minX"] <= vx <= b["maxX"] and b["minY"] <= vy <= b["maxY"]:
                        hits.append("POUR")
                        break
            if hits:
                conn_layers[lay] = hits
        if len(conn_layers) <= 1:
            unused_vias.append({
                "id": v["id"], "net": vnet, "pos": [round(vx, 2), round(vy, 2)],
                "reason": "single_or_zero_layer", "layers": conn_layers,
            })
        elif vnet in gnd_nets and not is_guard_net(vnet):
            # Intentional multi-layer GND plane stitching via: connects >=2 copper planes/pours/fills
            # and is NOT directly attached to any same-net track/pad on any layer (pure plane stitching,
            # including outer-layer ground pours after top/bottom pour is added).
            plane_layers = []
            plane_only = True
            for lay, hits in conn_layers.items():
                if "TRK" in hits or "PAD" in hits:
                    plane_only = False
                    break
                if "POUR" in hits or "FILL" in hits:
                    plane_layers.append(lay)
            if plane_only and len(plane_layers) >= 2:
                gnd_stitching_vias.append({
                    "id": v["id"], "net": vnet, "pos": [round(vx, 2), round(vy, 2)],
                    "layers": sorted(plane_layers),
                })

    # (F2) Stitching via density / nearest-neighbor spacing / signal-return coverage / optional thermal zones
    def _via_zone_match(v, zone):
        if v['net'] != zone['net']:
            return False
        if all(k in zone for k in ("minX", "minY", "maxX", "maxY")):
            return zone["minX"] <= v["x"] <= zone["maxX"] and zone["minY"] <= v["y"] <= zone["maxY"]
        if "center" in zone and "radiusMm" in zone:
            return math.hypot(v["x"] - zone["center"][0], v["y"] - zone["center"][1]) <= zone["radiusMm"]
        return False

    gnd_vias_by_net = {n: vias_by_net.get(n, 0) for n in sorted(gnd_nets)}
    stitching_by_net = collections.defaultdict(list)
    for sv in gnd_stitching_vias:
        stitching_by_net[sv["net"]].append(sv)
    stitching_nearest_mm = {}
    for net, svs in stitching_by_net.items():
        pts = [(sv["pos"][0], sv["pos"][1]) for sv in svs]
        nns = []
        for i in range(len(pts)):
            if len(pts) < 2:
                break
            nns.append(min(math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1]) for j in range(len(pts)) if j != i))
        if nns:
            nns_sorted = sorted(nns)
            stitching_nearest_mm[net] = {
                "count": len(pts), "minMm": round(nns_sorted[0], 2),
                "medianMm": round(nns_sorted[len(nns_sorted) // 2], 2),
                "maxNearestMm": round(nns_sorted[-1], 2),
            }
    # Stitching coverage relative to total ground-net via population (incl. functional ground return vias)
    gnd_all_vias = [v for v in vias if v["net"] in gnd_nets]
    # Signal vias (non-ground, non-power) -> nearest ground via (return-path via proximity proxy)
    signal_vias_for_return = []
    for v in vias:
        n = v["net"]
        if not n or n in gnd_nets:
            continue
        nc = net_to_class.get(n, "")
        if n in all_pwr_nets or n in high_curr_pwr or nc.startswith(("GND", "PWR")):
            continue
        signal_vias_for_return.append(v)
    return_gaps = []
    if gnd_all_vias:
        for v in signal_vias_for_return:
            nearest = min(gnd_all_vias, key=lambda g: math.hypot(v["x"] - g["x"], v["y"] - g["y"]))
            gap = math.hypot(v["x"] - nearest["x"], v["y"] - nearest["y"])
            return_gaps.append((gap, v, nearest))
    signal_return_summary = {
        "signalViaCount": len(signal_vias_for_return),
        "within0_8mm": sum(1 for g, _, _ in return_gaps if g <= 0.8),
        "within1_5mm": sum(1 for g, _, _ in return_gaps if g <= 1.5),
        "within2_5mm": sum(1 for g, _, _ in return_gaps if g <= 2.5),
        "medianGapMm": round(sorted(g for g, _, _ in return_gaps)[len(return_gaps) // 2], 2) if return_gaps else None,
        "maxGapMm": round(max((g for g, _, _ in return_gaps), default=0.0), 2),
        "farthestSample": [
            {"signalNet": v["net"], "signalVia": [v["x"], v["y"]],
             "nearestGroundNet": g["net"], "nearestGroundVia": [g["x"], g["y"]], "gapMm": round(gap, 2)}
            for gap, v, g in sorted(return_gaps, key=lambda x: -x[0])[:6]
        ],
    }
    stitching_zone_checks = []
    for zone in spec.get("stitchingZones", []):
        net = zone.get('net')
        required = zone.get('minViaCount')
        bounds = ('minX', 'minY', 'maxX', 'maxY')
        center = zone.get('center')
        rectangle = (all(finite_number(zone.get(k)) for k in bounds)
                     and zone['minX'] < zone['maxX'] and zone['minY'] < zone['maxY']
                     and 'center' not in zone and 'radiusMm' not in zone)
        circle = (isinstance(center, list) and len(center) == 2 and all(map(finite_number, center))
                  and finite_number(zone.get('radiusMm')) and zone['radiusMm'] > 0
                  and not any(k in zone for k in bounds))
        if (not isinstance(net, str) or net not in gnd_nets or net not in known_nets or is_guard_net(net)
                or type(required) is not int or required <= 0 or not (circle or rectangle)):
            gaps.add(f"Invalid stitching zone, ground net or minimum: {zone.get('name', net)}")
            continue
        matched = [v for v in vias if _via_zone_match(v, zone)]
        pure = [v for v in matched if any(sv["id"] == v["id"] for sv in gnd_stitching_vias)]
        stitching_zone_checks.append({
            "name": zone.get("name", zone.get("net", "zone")),
            "net": zone.get("net"),
            "requiredMinVias": required,
            "matchedAllNetVias": len(matched),
            "matchedPureStitchingVias": len(pure),
            "passed": len(matched) >= required,
        })

    # (H) Off-center SMD pad exit check (catches internal pad side-steps leaving off-center along the transverse pad axis)
    off_center_pad_exits = []
    seen_off_center = set()
    for p in smd_pads:
        if not p["net"]:
            continue
        pminx, pmaxx, pminy, pmaxy = p["minX"], p["maxX"], p["minY"], p["maxY"]
        pw, ph = pmaxx - pminx, pmaxy - pminy
        for tr in tracks:
            if tr["net"] != p["net"] or tr["layer"] != p["layer"]:
                continue
            d1_box = pt_to_rect_dist(tr["x1"], tr["y1"], pminx, pminy, pmaxx, pmaxy)
            d2_box = pt_to_rect_dist(tr["x2"], tr["y2"], pminx, pminy, pmaxx, pmaxy)
            if (d1_box == 0.0) == (d2_box == 0.0):
                continue  # doesn't cross from inside to outside
            dx, dy = abs(tr["x2"] - tr["x1"]), abs(tr["y2"] - tr["y1"])
            # Check transverse offset for orthogonal exits
            if dx < 0.02 and dy > 0.05:  # vertical exit -> transverse offset is |x - p.x|
                off = abs(tr["x1"] - p["x"])
                if off > 0.12 and pw >= 0.45:
                    key = (p["desig"], p["pad"], tr["id"])
                    if key not in seen_off_center:
                        seen_off_center.add(key)
                        off_center_pad_exits.append({
                            "pad": f"{p['desig']}.{p['pad']}", "net": p["net"], "layer": tr["layer"],
                            "axis": "V", "offsetMm": round(off, 3), "pos": [round(tr["x1"], 2), round(p["y"], 2)],
                        })
            elif dy < 0.02 and dx > 0.05:  # horizontal exit -> transverse offset is |y - p.y|
                off = abs(tr["y1"] - p["y"])
                if off > 0.12 and ph >= 0.45:
                    key = (p["desig"], p["pad"], tr["id"])
                    if key not in seen_off_center:
                        seen_off_center.add(key)
                        off_center_pad_exits.append({
                            "pad": f"{p['desig']}.{p['pad']}", "net": p["net"], "layer": tr["layer"],
                            "axis": "H", "offsetMm": round(off, 3), "pos": [round(p["x"], 2), round(tr["y1"], 2)],
                        })

    # (G) Mid-trace width discontinuities (degree-2 vertices NOT at a via or pad where adjacent segments differ in width > 0.03 mm)
    mid_trace_width_jumps = []
    for (net, layer, pk), inc in node_edges.items():
        if len(inc) != 2:
            continue
        t1 = tracks[inc[0][0]]
        t2 = tracks[inc[1][0]]
        if abs(t1["widthMm"] - t2["widthMm"]) <= 0.03:
            continue
        vx, vy = pk
        at_via = any(v["net"] == net and math.hypot(v["x"] - vx, v["y"] - vy) <= v["diaMm"] * 0.5 + 0.08 for v in vias)
        if at_via:
            continue
        at_pad = any(
            p["net"] == net and (p["isTh"] or p["layer"] == layer)
            and pt_to_rect_dist(vx, vy, p["minX"], p["minY"], p["maxX"], p["maxY"]) <= 0.10
            for p in pads
        )
        if at_pad:
            continue
        mid_trace_width_jumps.append({
            "net": net, "layer": layer,
            "pos": [round(vx, 2), round(vy, 2)],
            "widthsMm": sorted([round(t1["widthMm"], 2), round(t2["widthMm"], 2)]),
        })

    # =========================================================================
    # 5B. SIGNAL WIDTH CONSISTENCY, SMALL-PASSIVE UNDERSIDE & LOCAL MEANDER AUDIT
    # =========================================================================
    tracks_by_net = collections.defaultdict(list)
    for tr in tracks:
        tracks_by_net[tr["net"]].append(tr)
    high_curr_pwr_set = set(spec.get("highCurrentPwrNets", []))

    def is_signal_net(net):
        nc = net_to_class.get(net, "")
        return not (
            net in gnd_nets or net in all_pwr_nets or net in high_curr_pwr_set
            or nc.startswith("GND") or nc.startswith("PWR") or "GUARD" in nc.upper()
        )

    # (G2) Whole-net signal trace width consistency: detect ANY width variation on a signal net
    # (not only degree-2 mid-vertices), because visible thickness changes usually occur at vias,
    # layer changes, branches or pad entries and still need rerouting / width unification.
    signal_width_variations = []
    for net, trs in sorted(tracks_by_net.items()):
        if not net or not is_signal_net(net):
            continue
        wgroups = collections.defaultdict(list)
        for tr in trs:
            wgroups[round(tr["widthMm"], 3)].append(tr)
        if len(wgroups) <= 1:
            continue
        wsum = {}
        for w, glist in wgroups.items():
            wsum[w] = round(sum(math.hypot(t["x2"] - t["x1"], t["y2"] - t["y1"]) for t in glist), 2)
        main_w = max(wsum, key=lambda w: (wsum[w], w))
        layers = sorted({t["layer"] for t in trs})
        sample_pos = []
        for w, glist in sorted(wgroups.items()):
            if w == main_w:
                continue
            for t in glist[:2]:
                sample_pos.append({"widthMm": w, "layer": t["layer"], "pos": [t["x1"], t["y1"]]})
        signal_width_variations.append({
            "net": net,
            "netClass": net_to_class.get(net, ""),
            "widthsMm": sorted(wgroups.keys()),
            "mainWidthMm": main_w,
            "totalLenByWidthMm": {str(w): wsum[w] for w in sorted(wsum)},
            "segCount": len(trs),
            "layers": layers,
            "samplePositions": sample_pos[:6],
        })

    # (G3) Same-side trace under small passives (<=0402 R/C): strict no-route-under-body check.
    # Uses exported component footprint metadata; flags any track copper that enters the component
    # body rectangle on the same side while outside the component's own pads.
    track_under_small_passives = []
    track_under_medium_passives = []
    comps_meta = snap.get("components") or []
    passive_nominal_mm = {"01005": (0.4, 0.2), "0201": (0.6, 0.3), "0402": (1.0, 0.5), "0603": (1.6, 0.8), "0805": (2.0, 1.25)}
    if comps_meta:
        for comp in comps_meta:
            ref = comp.get("desig", "")
            fp = (comp.get("footprint") or "")
            m = re.search(r"(01005|0201|0402|0603|0805)", fp)
            if not m or not ref.startswith(("R", "C")):
                continue
            passive_size = m.group(1)
            layer = comp.get('layer')
            if layer not in copper_layers:
                gaps.add(f'Missing or inconsistent passive layer for {ref}')
                continue
            cpads = [p for p in pads if p.get("desig") == ref and not p.get("isTh") and p.get("layer") == layer]
            if len(cpads) != 2:
                continue
            L, W = passive_nominal_mm[m.group(1)]
            def pctr(p):
                return ((p["minX"] + p["maxX"]) * 0.5, (p["minY"] + p["maxY"]) * 0.5)
            c1, c2 = pctr(cpads[0]), pctr(cpads[1])
            vx, vy = c2[0] - c1[0], c2[1] - c1[1]
            vl = math.hypot(vx, vy)
            if vl < 0.05:
                continue
            ux, uy = vx / vl, vy / vl
            nx, ny = -uy, ux
            # pad center midpoint; also honor comp center if close
            cx, cy = (c1[0] + c2[0]) * 0.5, (c1[1] + c2[1]) * 0.5
            for tr in tracks:
                if tr["layer"] != layer:
                    continue
                # quick bbox reject
                half_diag = math.hypot(L * 0.5, W * 0.5) + tr["widthMm"] * 0.5 + 0.05
                if (max(tr["x1"], tr["x2"]) < cx - half_diag or min(tr["x1"], tr["x2"]) > cx + half_diag
                        or max(tr["y1"], tr["y2"]) < cy - half_diag or min(tr["y1"], tr["y2"]) > cy + half_diag):
                    continue
                def local(x, y):
                    return ((x - cx) * ux + (y - cy) * uy, (x - cx) * nx + (y - cy) * ny)
                ax, ay = local(tr["x1"], tr["y1"])
                bx, by = local(tr["x2"], tr["y2"])
                dx, dy = bx - ax, by - ay
                t0, t1 = 0.0, 1.0
                clipped = True
                for p, q in [(-dx, ax + L * 0.5), (dx, L * 0.5 - ax), (-dy, ay + W * 0.5), (dy, W * 0.5 - ay)]:
                    if abs(p) < 1e-12:
                        if q < 0:
                            clipped = False
                            break
                    else:
                        r = q / p
                        if p < 0:
                            if r > t1:
                                clipped = False
                                break
                            if r > t0:
                                t0 = r
                        else:
                            if r < t0:
                                clipped = False
                                break
                            if r < t1:
                                t1 = r
                if not clipped or t1 <= t0:
                    continue
                # measure clipped overlap outside own pad copper (allow pad termination itself)
                span = (t1 - t0) * math.hypot(dx, dy)
                steps = max(2, int(math.ceil(span / 0.02)))
                under_len = 0.0
                first_under = None
                for si in range(steps + 1):
                    tt = t0 + (t1 - t0) * si / steps
                    px = tr["x1"] + (tr["x2"] - tr["x1"]) * tt
                    py = tr["y1"] + (tr["y2"] - tr["y1"]) * tt
                    in_pad = any(
                        p["minX"] - 0.015 <= px <= p["maxX"] + 0.015 and p["minY"] - 0.015 <= py <= p["maxY"] + 0.015
                        for p in cpads
                    )
                    if not in_pad:
                        if first_under is None:
                            first_under = [round(px, 2), round(py, 2)]
                        under_len += span / steps
                if under_len > 0.04:
                    rec = {
                        "component": ref,
                        "footprint": fp,
                        "passiveSize": passive_size,
                        "layer": layer,
                        "net": tr["net"],
                        "trackId": tr["id"],
                        "underLenMm": round(under_len, 2),
                        "pos": first_under or [tr["x1"], tr["y1"]],
                        "track": [[tr["x1"], tr["y1"]], [tr["x2"], tr["y2"]]],
                    }
                    if passive_size in ("0603", "0805"):
                        track_under_medium_passives.append(rec)
                    else:
                        track_under_small_passives.append(rec)
    track_under_small_passive_available = bool(comps_meta)

    # (G4) Local meander / back-and-forth audit: opposed parallel return pairs on same net/layer
    # plus existing short staircase / mergeable double-bend counts.
    local_meander_pairs = []
    for (net, layer), slist in segs_by_nl.items():
        if len(slist) < 2:
            continue
        segs_info = []
        for idx, tr in slist:
            dx, dy = tr["x2"] - tr["x1"], tr["y2"] - tr["y1"]
            ln = math.hypot(dx, dy)
            if ln < 0.5:
                continue
            segs_info.append((idx, tr, dx / ln, dy / ln, ln))
        for i in range(len(segs_info)):
            i1, a, aux, auy, al = segs_info[i]
            for j in range(i + 1, len(segs_info)):
                i2, b, bux, buy, bl = segs_info[j]
                if aux * bux + auy * buy > -0.94:  # not opposed parallel
                    continue
                # lateral separation of b endpoints from line through a
                lat1 = abs((b["x1"] - a["x1"]) * (-auy) + (b["y1"] - a["y1"]) * aux)
                lat2 = abs((b["x2"] - a["x1"]) * (-auy) + (b["y2"] - a["y1"]) * aux)
                lat = max(lat1, lat2)
                if lat > 1.20:
                    continue
                # longitudinal overlap along a's direction
                p1 = (b["x1"] - a["x1"]) * aux + (b["y1"] - a["y1"]) * auy
                p2 = (b["x2"] - a["x1"]) * aux + (b["y2"] - a["y1"]) * auy
                ov = min(al, max(p1, p2)) - max(0.0, min(p1, p2))
                if ov >= 0.80:
                    local_meander_pairs.append({
                        "net": net, "layer": layer, "overlapMm": round(ov, 2),
                        "lateralMm": round(lat, 2),
                        "seg1": [[a["x1"], a["y1"]], [a["x2"], a["y2"]]],
                        "seg2": [[b["x1"], b["y1"]], [b["x2"], b["y2"]]],
                    })

    # (G5) Track joint continuity / apparent-break audit:
    #  - collinear same-net same-layer segments laterally offset (0.015-0.35 mm) and
    #    overlapping/butting without pad/via/connecting segment (round-cap bulge / notch)
    #  - degree-2 subtle kinks (path deviates 1-12 deg from straight => visible step/bump)
    #  - dangling endpoint with small near-miss gap to another same-net-layer segment
    broken_track_joints = []

    def _joint_near_via(net, x, y, tol=0.05):
        return any(v["net"] == net and math.hypot(v["x"] - x, v["y"] - y) <= v["diaMm"] * 0.5 + tol for v in vias)

    def _joint_near_pad(net, layer, x, y, tol=0.05):
        return any(
            p["net"] == net and (p["isTh"] or p["layer"] == layer)
            and p["minX"] - tol <= x <= p["maxX"] + tol and p["minY"] - tol <= y <= p["maxY"] + tol
            for p in pads
        )

    for (net, layer), slist in segs_by_nl.items():
        ts = [tr for _, tr in slist]
        endpoint_ids = collections.defaultdict(set)
        for tr in ts:
            endpoint_ids[(round(tr["x1"], 2), round(tr["y1"], 2))].add(tr["id"])
            endpoint_ids[(round(tr["x2"], 2), round(tr["y2"], 2))].add(tr["id"])
        # A) collinear offset overlap/butt joints
        for i in range(len(ts)):
            a = ts[i]
            al = math.hypot(a["x2"] - a["x1"], a["y2"] - a["y1"])
            if al < 0.05:
                continue
            ux, uy = (a["x2"] - a["x1"]) / al, (a["y2"] - a["y1"]) / al
            for j in range(i + 1, len(ts)):
                b = ts[j]
                bl = math.hypot(b["x2"] - b["x1"], b["y2"] - b["y1"])
                if bl < 0.05:
                    continue
                vx, vy = (b["x2"] - b["x1"]) / bl, (b["y2"] - b["y1"]) / bl
                if abs(ux * vx + uy * vy) < 0.94:
                    continue
                lat = max(
                    abs((b["x1"] - a["x1"]) * (-uy) + (b["y1"] - a["y1"]) * ux),
                    abs((b["x2"] - a["x1"]) * (-uy) + (b["y2"] - a["y1"]) * ux),
                )
                if not (0.015 < lat < 0.35):
                    continue
                p1 = (b["x1"] - a["x1"]) * ux + (b["y1"] - a["y1"]) * uy
                p2 = (b["x2"] - a["x1"]) * ux + (b["y2"] - a["y1"]) * uy
                lo, hi = min(p1, p2), max(p1, p2)
                longitudinal_overlap = min(al, hi) - max(0.0, lo)
                pts_a = [(a["x1"], a["y1"]), (a["x2"], a["y2"])]
                pts_b = [(b["x1"], b["y1"]), (b["x2"], b["y2"])]
                dd, p, q = min(
                    ((math.hypot(pa[0] - pb[0], pa[1] - pb[1]), pa, pb) for pa in pts_a for pb in pts_b),
                    key=lambda it: it[0],
                )
                if not (longitudinal_overlap > -0.15 or dd <= 0.15):
                    continue
                if dd <= 0.02:
                    continue
                # skip if another segment bridges the nearest endpoints (normal 45-deg jog/chamfer)
                def _other_endpoint_there(x, y):
                    return any(
                        t["id"] not in (a["id"], b["id"]) and (
                            math.hypot(t["x1"] - x, t["y1"] - y) <= 0.02
                            or math.hypot(t["x2"] - x, t["y2"] - y) <= 0.02
                        )
                        for t in ts
                    )
                if _other_endpoint_there(*p) or _other_endpoint_there(*q):
                    continue
                if (_joint_near_via(net, p[0], p[1]) or _joint_near_via(net, q[0], q[1])
                        or _joint_near_pad(net, layer, p[0], p[1]) or _joint_near_pad(net, layer, q[0], q[1])):
                    continue
                broken_track_joints.append({
                    "type": "collinear_offset_butt_joint",
                    "net": net, "layer": layer, "lateralOffsetMm": round(lat, 3),
                    "endpointGapMm": round(dd, 3),
                    "widthsMm": [round(a["widthMm"], 2), round(b["widthMm"], 2)],
                    "pos": [round((p[0] + q[0]) * 0.5, 2), round((p[1] + q[1]) * 0.5, 2)],
                    "seg1": [[a["x1"], a["y1"]], [a["x2"], a["y2"]]],
                    "seg2": [[b["x1"], b["y1"]], [b["x2"], b["y2"]]],
                })
        # B) subtle kink at a degree-2 shared vertex (non-pad, non-via)
        for (n2, ly2, pk), inc in node_edges.items():
            if n2 != net or ly2 != layer or len(inc) != 2:
                continue
            _, vx1, vy1, l1, _ = inc[0]
            _, vx2, vy2, l2, _ = inc[1]
            ang = angle_deg(vx1, vy1, vx2, vy2)
            if 168.0 < ang < 179.0 and min(l1, l2) > 0.30:
                x, y = pk
                if _joint_near_via(net, x, y) or _joint_near_pad(net, layer, x, y):
                    continue
                broken_track_joints.append({
                    "type": "subtle_track_kink",
                    "net": net, "layer": layer, "angleDeg": round(ang, 1),
                    "lensMm": [round(l1, 2), round(l2, 2)],
                    "pos": [round(x, 2), round(y, 2)],
                })
        # C) dangling endpoint with small near-miss gap (not at pad/via)
        for tr in ts:
            for (x, y) in ((tr["x1"], tr["y1"]), (tr["x2"], tr["y2"])):
                if len(endpoint_ids[(round(x, 2), round(y, 2))]) > 1:
                    continue
                if _joint_near_via(net, x, y) or _joint_near_pad(net, layer, x, y):
                    continue
                best = None
                for ot in ts:
                    if ot["id"] == tr["id"]:
                        continue
                    d = pt_to_seg_dist(x, y, ot["x1"], ot["y1"], ot["x2"], ot["y2"])
                    if d <= 0.015:
                        best = None
                        break
                    if best is None or d < best[0]:
                        best = (d, ot)
                if best and 0.015 < best[0] < 0.35:
                    broken_track_joints.append({
                        "type": "dangling_near_miss_gap",
                        "net": net, "layer": layer, "gapToCenterlineMm": round(best[0], 3),
                        "endpoint": [round(x, 2), round(y, 2)],
                        "otherSeg": [[best[1]["x1"], best[1]["y1"]], [best[1]["x2"], best[1]["y2"]]],
                    })

    # (G6) Optional differential-pair audit from spec `differentialPairs`
    differential_pair_checks = []
    for pair in spec.get("differentialPairs", []):
        pname = pair.get("name") or f"{pair.get('positive', 'P')}/{pair.get('negative', 'N')}"
        pnet, nnet = pair.get("positive"), pair.get("negative")
        if not all(isinstance(n, str) and n.strip() for n in (pnet, nnet)):
            gaps.add(f'Invalid differential net names: {pname}')
            pnet = nnet = None
        ptracks = tracks_by_net.get(pnet, [])
        ntracks = tracks_by_net.get(nnet, [])
        plen = sum(math.hypot(t["x2"] - t["x1"], t["y2"] - t["y1"]) for t in ptracks)
        nlen = sum(math.hypot(t["x2"] - t["x1"], t["y2"] - t["y1"]) for t in ntracks)
        skew = abs(plen - nlen)
        pvias = vias_by_net.get(pnet, 0)
        nvias = vias_by_net.get(nnet, 0)
        players = sorted({t["layer"] for t in ptracks})
        nlayers = sorted({t["layer"] for t in ntracks})
        max_pair_gap = pair.get('maxPairGapMm', 1.5)
        thresholds = {k: pair[k] for k in ('maxSkewMm', 'maxViaCountDiff', 'minParallelPct',
                                            'maxUnpairedMm', 'maxViasPerNet') if k in pair}
        valid_limits = (finite_number(max_pair_gap) and max_pair_gap > 0
                        and all(finite_number(v) and v >= 0 for v in thresholds.values())
                        and thresholds.get('minParallelPct', 0) <= 100
                        and type(thresholds.get('maxViaCountDiff', 0)) is int
                        and type(thresholds.get('maxViasPerNet', 0)) is int)
        if not valid_limits:
            gaps.add(f'Invalid differential pair limits: {pname}')
            max_pair_gap = 0
        routed = pnet != nnet and plen > 0 and nlen > 0
        if not routed:
            gaps.add(f'Expected two distinct routed nets: {pname}')
        same_layers = players == nlayers
        p_pct, p_missing, p_segments = parallel_coverage(ptracks, ntracks, max_pair_gap)
        n_pct, n_missing, n_segments = parallel_coverage(ntracks, ptracks, max_pair_gap)
        paired_pct = min(p_pct, n_pct)
        review = []
        if any(sum(p['net'] == net for p in pads) > 2 for net in (pnet, nnet)):
            review.append('Multiple pads: verify individual endpoint paths; net totals include branches')
        if 'maxPairGapMm' not in pair or not (thresholds.keys() & {'minParallelPct', 'maxUnpairedMm'}):
            review.append('Parallel coverage needs an explicit center gap and coverage or unpaired limit')
        if 'maxSkewMm' not in pair:
            review.append('No net length skew limit; check the applicable path or delay budget')
        passed = (routed and valid_limits and same_layers
                  and skew <= thresholds.get('maxSkewMm', math.inf) + 1e-6
                  and abs(pvias - nvias) <= thresholds.get('maxViaCountDiff', math.inf)
                  and max(pvias, nvias) <= thresholds.get('maxViasPerNet', math.inf)
                  and max(p_missing, n_missing) <= thresholds.get('maxUnpairedMm', math.inf) + 1e-6
                  and paired_pct + 1e-9 >= thresholds.get('minParallelPct', 0))
        differential_pair_checks.append({
            "name": pname, "positive": pnet, "negative": nnet,
            "positiveLenMm": round(plen, 2), "negativeLenMm": round(nlen, 2),
            "skewMm": round(skew, 3), "positiveVias": pvias, "negativeVias": nvias,
            "positiveLayers": players, "negativeLayers": nlayers, "sameLayers": same_layers,
            "positiveParallelPct": round(p_pct, 4), "negativeParallelPct": round(n_pct, 4),
            "positiveUnpairedMm": round(p_missing, 6), "negativeUnpairedMm": round(n_missing, 6),
            "positiveUnpairedSegments": p_segments, "negativeUnpairedSegments": n_segments,
            "reviewReasons": review,
            "pairedParallelPct": round(paired_pct, 4), "maxPairGapMm": max_pair_gap, "thresholds": thresholds, "passed": passed,
        })

    # (G7) Via-detour candidate audit (advisory review): find a middle via C on a
    # signal net that connects one branch on layer La and another branch on layer Lb
    # (La != Lb), with each branch tracing through degree-2 track nodes to another
    # through-via A / B within a short span. Those are candidates where routing A-B
    # directly on a single layer may eliminate middle via C.
    via_detour_candidates = []

    def _endpoint_near_via(pt, net_vias, tol=0.06):
        px, py = pt
        best = None
        for v in net_vias:
            dd = math.hypot(v["x"] - px, v["y"] - py)
            if dd <= tol and (best is None or dd < best[0]):
                best = (dd, v)
        return best[1] if best else None

    def _endpoint_in_same_net_pad(pt, net, layer):
        px, py = pt
        for pd in pads:
            if pd.get("net") != net:
                continue
            if not (pd.get("isTh") or pd.get("layer") == layer):
                continue
            if pd["minX"] - 0.05 <= px <= pd["maxX"] + 0.05 and pd["minY"] - 0.05 <= py <= pd["maxY"] + 0.05:
                return True
        return False

    signal_nets_for_via = sorted({
        v["net"] for v in vias
        if v.get("net") and v["net"] not in gnd_nets and is_signal_net(v["net"])
    })
    for net in signal_nets_for_via:
        net_vias = [v for v in vias if v.get("net") == net]
        if len(net_vias) < 2:
            continue
        net_tracks_by_layer = collections.defaultdict(list)
        for tr in tracks_by_net.get(net, []):
            net_tracks_by_layer[tr["layer"]].append(tr)
        # build endpoint node map per layer with rounded keys (same tolerance style as node_edges)
        layer_inc = {}
        for layer, trs in net_tracks_by_layer.items():
            inc = collections.defaultdict(list)
            for tr in trs:
                k1 = (round(tr["x1"] / 0.01), round(tr["y1"] / 0.01))
                k2 = (round(tr["x2"] / 0.01), round(tr["y2"] / 0.01))
                inc[k1].append(tr)
                inc[k2].append(tr)
            layer_inc[layer] = inc

        def trace_branch(start_track, via_c):
            layer = start_track["layer"]
            inc = layer_inc[layer]
            # find start endpoint near via C, go to far endpoint
            d1 = math.hypot(start_track["x1"] - via_c["x"], start_track["y1"] - via_c["y"])
            d2 = math.hypot(start_track["x2"] - via_c["x"], start_track["y2"] - via_c["y"])
            if min(d1, d2) > 0.06:
                return None
            cur_tr = start_track
            if d1 <= d2:
                cur_pt = (start_track["x2"], start_track["y2"])
            else:
                cur_pt = (start_track["x1"], start_track["y1"])
            path_len = 0.0
            visited = set()
            for _ in range(80):
                tid = cur_tr["id"]
                if tid in visited:
                    return None
                visited.add(tid)
                path_len += math.hypot(cur_tr["x2"] - cur_tr["x1"], cur_tr["y2"] - cur_tr["y1"])
                if path_len > 8.0:
                    return None
                other = _endpoint_near_via(cur_pt, net_vias)
                if other is not None and other["id"] != via_c["id"]:
                    return {"via": other, "len": path_len, "layer": layer}
                if _endpoint_in_same_net_pad(cur_pt, net, layer):
                    return None
                k = (round(cur_pt[0] / 0.01), round(cur_pt[1] / 0.01))
                # use nearest key tolerance: scan candidate keys near rounded key
                next_trs = []
                for kk in inc:
                    if abs(kk[0] - k[0]) <= 2 and abs(kk[1] - k[1]) <= 2:
                        for t2 in inc[kk]:
                            if t2["id"] == tid:
                                continue
                            d_end = min(
                                math.hypot(t2["x1"] - cur_pt[0], t2["y1"] - cur_pt[1]),
                                math.hypot(t2["x2"] - cur_pt[0], t2["y2"] - cur_pt[1]),
                            )
                            if d_end <= 0.06:
                                next_trs.append((d_end, t2))
                # dedupe by track id
                uniq = {}
                for dd, t2 in next_trs:
                    if t2["id"] not in uniq or dd < uniq[t2["id"]][0]:
                        uniq[t2["id"]] = (dd, t2)
                if len(uniq) != 1:
                    return None
                _, nxt = next(iter(uniq.values()))
                # determine other endpoint of nxt relative to cur_pt
                if math.hypot(nxt["x1"] - cur_pt[0], nxt["y1"] - cur_pt[1]) <= 0.06:
                    cur_pt = (nxt["x2"], nxt["y2"])
                else:
                    cur_pt = (nxt["x1"], nxt["y1"])
                cur_tr = nxt
            return None

        for via_c in net_vias:
            branches = []
            for layer, trs in net_tracks_by_layer.items():
                for tr in trs:
                    d1 = math.hypot(tr["x1"] - via_c["x"], tr["y1"] - via_c["y"])
                    d2 = math.hypot(tr["x2"] - via_c["x"], tr["y2"] - via_c["y"])
                    if min(d1, d2) <= 0.06:
                        br = trace_branch(tr, via_c)
                        if br:
                            branches.append(br)
            # look for two branches on different layers reaching two distinct other vias
            for i in range(len(branches)):
                for j in range(i + 1, len(branches)):
                    ba, bb = branches[i], branches[j]
                    if ba["layer"] == bb["layer"]:
                        continue
                    va, vb = ba["via"], bb["via"]
                    if va["id"] == vb["id"]:
                        continue
                    direct = math.hypot(va["x"] - vb["x"], va["y"] - vb["y"])
                    via_detour_candidates.append({
                        "net": net,
                        "middleVia": [via_c["x"], via_c["y"]],
                        "viaA": [va["x"], va["y"]],
                        "viaB": [vb["x"], vb["y"]],
                        "layers": sorted([ba["layer"], bb["layer"]]),
                        "branchLenMm": [round(ba["len"], 2), round(bb["len"], 2)],
                        "chainLenMm": round(ba["len"] + bb["len"], 2),
                        "directDistMm": round(direct, 2),
                        "reason": "middle_via_between_two_layers_can_likely_be_removed",
                    })
            # de-dup same middle via if multiple branches; keep shortest chain
        # dedupe candidates by (net, middleVia, viaA, viaB)
        # (done later after loop)
    seen_detour = set()
    dedup_detours = []
    for cand in sorted(via_detour_candidates, key=lambda c: (c["net"], c["chainLenMm"])):
        key = (cand["net"], tuple(cand["middleVia"]), tuple(sorted([tuple(cand["viaA"]), tuple(cand["viaB"])])))
        if key in seen_detour:
            continue
        seen_detour.add(key)
        dedup_detours.append(cand)
    via_detour_candidates = dedup_detours

    # =========================================================================
    # 5C. POWER / GROUND LAYER STRATEGY & OUTER GROUND TRACE REVIEW
    # =========================================================================
    power_layer_ids = sorted(set(spec.get('powerLayerIds', [])))
    if not copper_layers.issuperset(power_layer_ids):
        gaps.add('Unknown power layer in spec')
    ground_domain_nets = {n for n in gnd_nets if not is_guard_net(n)}
    pwr_len_by_layer = collections.defaultdict(float)
    pwr_len_by_net = collections.defaultdict(lambda: collections.defaultdict(float))
    gnd_len_by_layer = collections.defaultdict(float)
    outer_ground_long_tracks = []
    outer_ground_pour_candidates = []
    for tr in tracks:
        net = tr["net"]
        ln = math.hypot(tr["x2"] - tr["x1"], tr["y2"] - tr["y1"])
        if net in all_pwr_nets:
            pwr_len_by_layer[tr["layer"]] += ln
            pwr_len_by_net[net][tr["layer"]] += ln
        if net in ground_domain_nets:
            gnd_len_by_layer[tr["layer"]] += ln
            if tr["layer"] in (1, 2) and ln >= 2.5:
                in_pour = False
                for pr in pours:
                    if pr.get("layer") != tr["layer"] or pr.get("net") != net:
                        continue
                    b = pr.get("bbox")
                    if not b:
                        continue
                    # segment midpoint/endpoints inside same-net pour bbox (nominal copper zone)
                    steps = max(2, int(math.ceil(ln / 0.25)))
                    inside_all = True
                    for si in range(steps + 1):
                        tt = si / steps
                        px = tr["x1"] + (tr["x2"] - tr["x1"]) * tt
                        py = tr["y1"] + (tr["y2"] - tr["y1"]) * tt
                        if not (b["minX"] <= px <= b["maxX"] and b["minY"] <= py <= b["maxY"]):
                            inside_all = False
                            break
                    if inside_all:
                        in_pour = True
                        break
                rec = {
                    "net": net, "layer": tr["layer"], "lenMm": round(ln, 2),
                    "pos": [tr["x1"], tr["y1"]], "end": [tr["x2"], tr["y2"]],
                    "insideSameNetOuterPourBbox": in_pour,
                }
                outer_ground_long_tracks.append(rec)
                if in_pour:
                    outer_ground_pour_candidates.append(rec)
    pwr_total = sum(pwr_len_by_layer.values())
    pwr_layer_total = sum(pwr_len_by_layer.get(lid, 0.0) for lid in power_layer_ids)
    power_routing_summary = {
        "powerLayerIds": power_layer_ids,
        "powerTrackLenByLayerMm": {str(k): round(v, 1) for k, v in sorted(pwr_len_by_layer.items())},
        "powerLayerTrackSharePct": round(100.0 * pwr_layer_total / pwr_total, 1) if power_layer_ids and pwr_total > 0 else None,
        "groundTrackLenByLayerMm": {str(k): round(v, 1) for k, v in sorted(gnd_len_by_layer.items())},
        "perPowerNetLayerLenMm": {
            n: {str(k): round(v, 1) for k, v in sorted(lmap.items()) if v > 0}
            for n, lmap in sorted(pwr_len_by_net.items())
        },
        "outerGroundLongTracks": outer_ground_long_tracks,
        "outerGroundSameNetPourCandidates": outer_ground_pour_candidates,
    }

    # =========================================================================
    # 6. SCREEN DECLARED SIGNAL/REFERENCE LAYER PAIRS
    # =========================================================================
    split_crossings = []
    edge_candidates = []
    reference_complete = True
    reference_pairs = spec.get('referenceLayerPairs', [])
    for pair in reference_pairs:
        signal, reference = pair.get('signal'), pair.get('reference')
        if type(signal) is not int or type(reference) is not int:
            gaps.add('Expected integer signal and reference IDs in referenceLayerPairs')
            reference_complete = False
            continue
        try:
            if signal == reference or not {signal, reference} <= copper_layers:
                raise ValueError('invalid layer pair')
            margin = pair.get('edgeMarginMm', 0)
            allowed = pair.get('allowedNets')
            if not finite_number(margin) or margin < 0:
                raise ValueError('invalid edgeMarginMm')
            if 'allowedNets' in pair and (not allowed or not names(allowed)):
                raise ValueError('invalid allowedNets')
            planes = reference_planes(snap, reference, pair)
        except ValueError as exc:
            gaps.add(f'Reference {signal}/{reference}: {exc}')
            reference_complete = False
            continue
        checked = 0
        for tr in tracks:
            if tr['layer'] != signal:
                continue
            if tr["net"] in gnd_nets or tr["net"] in set(spec.get("hvNets", [])):
                continue
            try:
                refs_seen, missing, nearest = reference_intervals(tr, planes, margin)
            except ValueError as exc:
                gaps.add(f'Reference {signal}/{reference}: {exc}')
                reference_complete = False
                continue
            checked += 1
            if nearest:
                edge_candidates.append(dict(trackId=tr.get('id'), signalNet=tr['net'], layer=signal,
                                            referenceLayer=reference, marginMm=margin, **nearest))
            unexpected = sorted(set(refs_seen) - set(allowed)) if allowed else []
            if missing or len(refs_seen) > 1 or unexpected:
                split_crossings.append({
                    'unexpectedNets': unexpected,
                    'uncoveredFractions': missing,
                    "net": tr["net"], "layer": tr["layer"], "referenceLayer": reference, "refsCrossed": refs_seen,
                    "p1": [tr["x1"], tr["y1"]], "p2": [tr["x2"], tr["y2"]],
                })
        if not checked:
            gaps.add(f'No eligible tracks for reference {signal}/{reference}')
            reference_complete = False

    # =========================================================================
    # 7. OPTIONAL CROSS-DOMAIN ISOLATION & ZERO-VIA SPEC CHECKS
    # =========================================================================
    domain_checks = []
    for index, dc in enumerate(spec.get("domainClearances", [])):
        if (not names([dc.get('name')]) or not names(dc.get('netsA')) or not names(dc.get('netsB'))
                or not names(dc.get('excludePackageComponents', []))):
            gaps.add(f'Invalid name, net or component lists in domainClearances[{index}]')
            continue
        name = dc["name"]
        nets_a = set(dc["netsA"])
        nets_b = set(dc["netsB"])
        req_mm = dc.get('minClearanceMm')
        missing_nets = sorted((nets_a | nets_b) - known_nets)
        if missing_nets or not nets_a or not nets_b or nets_a & nets_b or not finite_number(req_mm) or req_mm <= 0:
            gaps.add(f'Invalid domains, threshold or unknown nets for {name}: {missing_nets}')
        excl_comps = set(dc.get("excludePackageComponents", []))

        # Track-to-track + Track-to-pad + Pad-to-pad (separating on-board vs excluded package body!)
        min_board = (1e9, None)
        min_pkg = (1e9, None)

        segs_a = [t for t in tracks if t["net"] in nets_a]
        segs_b = [t for t in tracks if t["net"] in nets_b]
        for ta in segs_a:
            for tb in segs_b:
                if ta["layer"] != tb["layer"]:
                    continue
                d = seg_to_seg_dist(ta["x1"], ta["y1"], ta["x2"], ta["y2"],
                                    tb["x1"], tb["y1"], tb["x2"], tb["y2"]) - (ta["widthMm"] + tb["widthMm"]) * 0.5
                rec = (d, f"L{ta['layer']} {ta['net']}({ta['x1']},{ta['y1']}) <-> {tb['net']}({tb['x1']},{tb['y1']})")
                if d < min_board[0]:
                    min_board = rec

        # Also check pad-to-pad, track-to-pad, and via-to-{track,pad,via} between nets_a and nets_b
        pads_a = [p for p in pads if p["net"] in nets_a]
        pads_b = [p for p in pads if p["net"] in nets_b]
        vias_a = [v for v in vias if v["net"] in nets_a]
        vias_b = [v for v in vias if v["net"] in nets_b]

        for pa in pads_a:
            for pb in pads_b:
                if not pa["isTh"] and not pb["isTh"] and pa["layer"] != pb["layer"]:
                    continue
                dx = max(0.0, max(pa["minX"] - pb["maxX"], pb["minX"] - pa["maxX"]))
                dy = max(0.0, max(pa["minY"] - pb["maxY"], pb["minY"] - pa["maxY"]))
                d = math.hypot(dx, dy)
                same_excl = (pa["desig"] == pb["desig"] and pa["desig"] in excl_comps)
                rec = (d, f"PAD {pa['desig']}.{pa['pad']}({pa['net']}) <-> {pb['desig']}.{pb['pad']}({pb['net']})")
                if same_excl:
                    if d < min_pkg[0]:
                        min_pkg = rec
                else:
                    if d < min_board[0]:
                        min_board = rec

        for tr_list, p_list in ((segs_a, pads_b), (segs_b, pads_a)):
            for tr in tr_list:
                for p in p_list:
                    if not p["isTh"] and p["layer"] != tr["layer"]:
                        continue
                    d = seg_to_rect_dist(tr["x1"], tr["y1"], tr["x2"], tr["y2"], p["minX"], p["minY"], p["maxX"], p["maxY"]) - tr["widthMm"] * 0.5
                    rec = (d, f"TRK L{tr['layer']} {tr['net']}({tr['x1']},{tr['y1']}) <-> PAD {p['desig']}.{p['pad']}({p['net']})")
                    if d < min_board[0]:
                        min_board = rec

        for v_list, p_list in ((vias_a, pads_b), (vias_b, pads_a)):
            for v in v_list:
                for p in p_list:
                    d = pt_to_rect_dist(v["x"], v["y"], p["minX"], p["minY"], p["maxX"], p["maxY"]) - v["diaMm"] * 0.5
                    rec = (d, f"VIA {v['net']}({v['x']},{v['y']}) <-> PAD {p['desig']}.{p['pad']}({p['net']})")
                    if d < min_board[0]:
                        min_board = rec
        for v_list, tr_list in ((vias_a, segs_b), (vias_b, segs_a)):
            for v in v_list:
                for tr in tr_list:
                    d = pt_to_seg_dist(v["x"], v["y"], tr["x1"], tr["y1"], tr["x2"], tr["y2"]) - v["diaMm"] * 0.5 - tr["widthMm"] * 0.5
                    rec = (d, f"VIA {v['net']}({v['x']},{v['y']}) <-> TRK L{tr['layer']} {tr['net']}({tr['x1']},{tr['y1']})")
                    if d < min_board[0]:
                        min_board = rec
        for va in vias_a:
            for vb in vias_b:
                d = math.hypot(va["x"] - vb["x"], va["y"] - vb["y"]) - (va["diaMm"] + vb["diaMm"]) * 0.5
                rec = (d, f"VIA {va['net']}({va['x']},{va['y']}) <-> VIA {vb['net']}({vb['x']},{vb['y']})")
                if d < min_board[0]:
                    min_board = rec

        domain_checks.append({
            "name": name,
            "reqMm": req_mm,
            "boardMinMm": round(min_board[0], 3) if min_board[0] < 1e8 else None,
            "boardMinWhere": min_board[1],
            "passed": bool(not missing_nets and not nets_a & nets_b and finite_number(req_mm)
                           and 0 < req_mm <= min_board[0] + 1e-9 and min_board[1]),
            "excludedPkgMinMm": round(min_pkg[0], 3) if min_pkg[0] < 1e8 else None,
            "excludedPkgWhere": min_pkg[1],
        })

    zero_via_violations = []
    for net in spec.get("zeroViaNets", []):
        if net not in known_nets:
            gaps.add(f'Unknown zero-via net: {net}')
        if vias_by_net.get(net, 0) > 0:
            zero_via_violations.append({"net": net, "viaCount": vias_by_net[net]})

    # =========================================================================
    # SUMMARY REPORT
    # =========================================================================
    report = {
        "meta": meta,
        'repeatCapture': repeat,
        "ruleCompliance": {
            "evidenceGaps": sorted(gaps),
            "ratlineTotal": meta.get("ratlineTotal"),
            "ratlinesZero": ratlines_proven_zero(meta),
            "trackWidthViolations": len(width_violations),
            "viaSizeViolations": len(via_size_violations),
            "viaInSmdPadAllowedPolicy": via_in_pad_allowed,
            "viaInSmdPad": len(via_in_smd_pad),
            "viaInSmdPadAllowed": len(via_in_smd_pad_allowed),
            "hole2HoleViolations": len(hole2hole_violations),
            "holeSpacingScope": "Snapshot vias and supported drilled pads only; reconcile with Excellon",
            "measuredHoleCount": len(all_holes),
            "minHole2HoleMm": round(min_h2h[0], 3) if min_h2h[0] < 1e8 else None,
            "minHole2HoleWhere": min_h2h[1],
            "zeroViaViolations": zero_via_violations,
            "domainClearances": domain_checks,
        },
        "craftsmanship": {
            "trackSegments": len(tracks),
            "vias": len(vias),
            "acuteAnglesCount": len(acute_angles),
            "sharp90BendsCount": len(sharp_90_bends),
            "nonOctilinearSegsCount": len(non_octilinear_segs),
            "staircaseJogsCount": len(staircase_jogs),
            "nonOrthogonalSmdEntriesCount": len(non_orthogonal_pad_entries),
            "highViaSignalNetsCount": len(high_via_signals),
            "gndStubNonCardinalCount": len(gnd_stub_non_cardinal),
            "gndStubLongCount": len(gnd_stub_long),
            "referenceLayerPairs": reference_pairs,
            "referenceSplitCandidatesCount": len(split_crossings) if reference_pairs and reference_complete else None,
            "referenceEdgeCandidatesCount": len(edge_candidates) if reference_pairs and reference_complete else None,
            "duplicateOverlappingTracksCount": len(duplicate_overlapping_tracks),
            "chainedCloseViasCount": len(chained_close_vias),
            "short45ChamfersCount": len(short_45_chamfers),
            "mergeableDoubleBendsCount": len(mergeable_double_bends),
            "longSecondaryBridgesCount": len(long_secondary_bridges) if primary is not None else None,
            "thinUnpouredPowerRailsCount": len(thin_power_rails),
            "unusedViasCount": len(unused_vias),
            "gndStitchingViasCount": len(gnd_stitching_vias),
            "gndViasByNet": gnd_vias_by_net,
            "gndStitchingNearestNeighborMm": stitching_nearest_mm,
            "signalViaReturnSummary": signal_return_summary,
            "stitchingZoneChecks": stitching_zone_checks,
            "midTraceWidthJumpsCount": len(mid_trace_width_jumps),
            "signalWidthVariationsCount": len(signal_width_variations),
            "trackUnderSmallPassiveCount": len(track_under_small_passives),
            "trackUnderSmallPassiveCheckAvailable": track_under_small_passive_available,
            "trackUnderMediumPassiveCount": len(track_under_medium_passives),
            "brokenTrackJointsCount": len(broken_track_joints),
            "localMeanderPairsCount": len(local_meander_pairs),
            "differentialPairViolationsCount": sum(1 for d in differential_pair_checks if not d["passed"]),
            "redundantViaDetourCandidatesCount": len(via_detour_candidates),
            "powerLayerTrackSharePct": power_routing_summary["powerLayerTrackSharePct"],
            "outerGroundLongTracksCount": len(outer_ground_long_tracks),
            "outerGroundPourCandidatesCount": len(outer_ground_pour_candidates),
            "offCenterPadExitsCount": len(off_center_pad_exits),
        },
        "details": {
            "widthViolations": width_violations,
            "viaSizeViolations": via_size_violations,
            "viaInSmdPad": via_in_smd_pad,
            "viaInSmdPadAllowed": via_in_smd_pad_allowed,
            "hole2HoleViolations": hole2hole_violations,
            "acuteAngles": acute_angles,
            "sharp90Bends": sharp_90_bends,
            "nonOctilinearSegs": non_octilinear_segs,
            "staircaseJogs": staircase_jogs,
            "nonOrthogonalSmdEntries": non_orthogonal_pad_entries,
            "highViaSignalNets": high_via_signals,
            "gndStubNonCardinal": gnd_stub_non_cardinal,
            "gndStubLong": gnd_stub_long,
            "referenceSplitCandidates": split_crossings,
            "referenceEdgeCandidates": edge_candidates,
            "duplicateOverlappingTracks": duplicate_overlapping_tracks,
            "chainedCloseVias": chained_close_vias,
            "short45Chamfers": short_45_chamfers,
            "mergeableDoubleBends": mergeable_double_bends,
            "longSecondaryBridges": long_secondary_bridges,
            "powerRailAudit": power_rail_audit,
            "unusedVias": unused_vias,
            "gndStitchingVias": gnd_stitching_vias,
            "midTraceWidthJumps": mid_trace_width_jumps,
            "signalWidthVariations": signal_width_variations,
            "trackUnderSmallPassives": track_under_small_passives,
            "trackUnderMediumPassives": track_under_medium_passives,
            "brokenTrackJoints": broken_track_joints,
            "differentialPairChecks": differential_pair_checks,
            "viaDetourCandidates": via_detour_candidates,
            "localMeanderPairs": local_meander_pairs,
            "powerRoutingSummary": power_routing_summary,
            "offCenterPadExits": off_center_pad_exits,
        },
    }

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)

    print("============================================================")
    print(f"PCB ROUTING RULES & CRAFTSMANSHIP AUDIT  (PCB: {meta.get('pcbUuid')})")
    print("============================================================")
    print(f"Tracks: {len(tracks)} segs | Vias: {len(vias)} | Pours: {meta.get('pourCount')} (poured: {meta.get('pouredCount')}) | CopperFills: {len(copper_fills)} | Ratlines: {meta.get('ratlineTotal')}")
    if not ratlines_proven_zero(meta):
        print("FAIL: zero ratlines not proven. Check routing and re-export with calculation active.")
    for gap in sorted(gaps):
        print(f'INCOMPLETE: {gap}')
    print("\n[1] ELECTRICAL & PHYSICAL RULE COMPLIANCE")
    print(f"  Track width violations:    {len(width_violations)}")
    print(f"  Via size violations:       {len(via_size_violations)}")
    print(f"  Via-in-SMD-pad violations: {len(via_in_smd_pad)} (same-net allowed={via_in_pad_allowed}, allowed count={len(via_in_smd_pad_allowed)})")
    print(f"  Hole-to-hole violations:   {len(hole2hole_violations)} (min measured: {report['ruleCompliance']['minHole2HoleMm']} mm vs req {hole2hole_req} mm)")
    if zero_via_violations:
        print(f"  Zero-via rule violations:  {zero_via_violations}")
    elif spec.get("zeroViaNets"):
        print(f"  Zero-via rules ({len(spec['zeroViaNets'])} nets): 0 violations")
    for dc in domain_checks:
        st = "PASS" if dc["passed"] else "FAIL"
        pkg_note = f" | excl. pkg min: {dc['excludedPkgMinMm']} mm ({dc['excludedPkgWhere']})" if dc["excludedPkgMinMm"] is not None else ""
        print(f"  [{st}] {dc['name']}: board min = {dc['boardMinMm']} mm (req >= {dc['reqMm']} mm) @ {dc['boardMinWhere']}{pkg_note}")

    print("\n[2] INTERNATIONAL ROUTING CRAFTSMANSHIP CHECKS")
    c = report["craftsmanship"]
    print(f"  Acute angles (<87.5 deg / acid traps): {c['acuteAnglesCount']}")
    for x in acute_angles[:10]:
        print(f"      ACUTE: {x['net']} L{x['layer']} {x['angleDeg']}deg @ {x['pos']} lens={x['lens']}")
    print(f"  Sharp 90-deg bends (non-TH):           {c['sharp90BendsCount']}")
    for x in sharp_90_bends[:10]:
        print(f"      90DEG: {x['net']} L{x['layer']} {x['angleDeg']}deg @ {x['pos']} lens={x['lens']}")
    print(f"  Non-octilinear segments (>0.35mm):     {c['nonOctilinearSegsCount']}")
    for x in non_octilinear_segs[:10]:
        print(f"      NON45: {x['net']} L{x['layer']} len={x['lenMm']}mm ang={x['angleDeg']}deg {x['p1']}->{x['p2']}")
    print(f"  Staircase micro-jogs (<0.45mm):        {c['staircaseJogsCount']}")
    for x in staircase_jogs[:10]:
        print(f"      JOG:   {x['net']} L{x['layer']} {x['angleDeg']}deg @ {x['pos']} lens={x['lens']}")
    print(f"  Non-orthogonal SMD pad entries:        {c['nonOrthogonalSmdEntriesCount']}")
    for x in non_orthogonal_pad_entries[:12]:
        print(f"      PAD:   {x['pad']}({x['net']}) L{x['layer']} offAxis={x['offAxisDeg']}deg len={x['segLenMm']}mm @ {x['pos']}")
    print(f"  High-via signal nets (>=4 vias):       {c['highViaSignalNetsCount']} {high_via_signals[:8]}")
    print(f"  Non-cardinal GND fanout stubs:         {c['gndStubNonCardinalCount']}")
    for x in gnd_stub_non_cardinal[:10]:
        print(f"      GND45: {x['pad']}({x['net']}) len={x['lenMm']}mm offAxis={x['offAxisDeg']}deg via={x['viaPos']}")
    print(f"  Long GND fanout stubs (>2.2mm):        {c['gndStubLongCount']}")
    print(f"  Reference split candidates (poured paths): {c['referenceSplitCandidatesCount']}")
    if reference_pairs:
        print(f"  Reference edge candidates: {report['craftsmanship']['referenceEdgeCandidatesCount']}")
    for x in split_crossings[:12]:
        print(f"      SPLIT: {x['net']} L{x['layer']} crosses {x['refsCrossed']} {x['p1']}->{x['p2']}")
    print(f"  Duplicate / overlapping tracks:        {c['duplicateOverlappingTracksCount']}")
    for x in duplicate_overlapping_tracks[:10]:
        print(f"      DUP:   {x['net']} L{x['layer']} ov={x['overlapMm']}mm lat={x['lateralMm']}mm {x['seg1']} vs {x['seg2']}")
    print(f"  Chained close signal vias (<2.0mm):    {c['chainedCloseViasCount']}")
    for x in chained_close_vias[:10]:
        print(f"      VIA2:  {x['net']} dist={x['distMm']}mm {x['v1']} <-> {x['v2']}")
    print(f"  Short 45-deg chamfers (<0.70mm):       {c['short45ChamfersCount']}")
    for x in short_45_chamfers[:10]:
        print(f"      CHMF:  {x['net']} L{x['layer']} len={x['chamferLenMm']}mm adj={x['adjLensMm']} @ {x['pos']}")
    print(f"  Mergeable double 45-deg bends:         {c['mergeableDoubleBendsCount']}")
    for x in mergeable_double_bends[:10]:
        print(f"      MRG2:  {x['net']} L{x['layer']} mid={x['midLenMm']}mm diags={x['diagLensMm']} @ {x['pos']}")
    print(f"  Long secondary-layer bridges (>=6mm):  {c['longSecondaryBridgesCount']}")
    for x in long_secondary_bridges[:10]:
        print(f"      BRDG:  {x['net']} L{x['layer']} span={x['spanLenMm']}mm L{primary}_obst={x['primaryObstacleCoveragePct']}% @ {x['samplePos']}")
    print(f"  Thin unpoured power rails (<0.50mm):   {c['thinUnpouredPowerRailsCount']}/{len(power_rail_audit)}")
    for x in power_rail_audit:
        tag = "FILL+P" if (x["hasCopperFill"] and x["hasCopperPour"]) else ("FILL" if x["hasCopperFill"] else ("POURED" if x["hasCopperPour"] else ("THIN!" if x["longThinSegsLt050"] > 0 else "WIDE")))
        print(f"      PWR[{tag:6s}]: {x['net']:14s} minW={x['minWidthMm']:.2f} medW={x['medianWidthMm']:.2f} totLen={x['totalLenMm']:6.1f}mm longThin={x['longThinSegsLt050']}")
    print(f"  Unused / non-functional vias:          {c['unusedViasCount']}")
    for x in unused_vias[:12]:
        print(f"      UVIA:  {x['net']:14s} {x['id']} @ {x['pos']} reason={x['reason']} layers={x['layers']}")
    print(f"  GND plane stitching vias (multi-layer):{c['gndStitchingViasCount']}  all-ground-vias={c['gndViasByNet']}")
    for net, st in stitching_nearest_mm.items():
        print(f"      STITCH {net:10s} count={st['count']} nearest min/med/max={st['minMm']}/{st['medianMm']}/{st['maxNearestMm']}mm")
    rs = signal_return_summary
    print(f"  Signal-via return proximity (<=0.8/1.5/2.5mm): {rs['within0_8mm']}/{rs['within1_5mm']}/{rs['within2_5mm']} of {rs['signalViaCount']} (median={rs['medianGapMm']}mm, max={rs['maxGapMm']}mm)")
    for z in stitching_zone_checks:
        tag = "PASS" if z["passed"] else "FAIL"
        print(f"      [{tag}] {z['name']} net={z['net']} all-vias={z['matchedAllNetVias']} pure-stitch={z['matchedPureStitchingVias']} req>={z['requiredMinVias']}")
    print(f"  Mid-trace width discontinuities:       {c['midTraceWidthJumpsCount']}")
    for x in mid_trace_width_jumps[:15]:
        print(f"      WJMP:  {x['net']:14s} L{x['layer']} @ {x['pos']} widths={x['widthsMm']}")
    print(f"  Signal-net width variations (must unify): {c['signalWidthVariationsCount']}")
    for x in signal_width_variations[:25]:
        print(f"      WVAR:  {x['net']:14s} widths={x['widthsMm']} main={x['mainWidthMm']} layers={x['layers']} sample={x['samplePositions'][:2]}")
    if track_under_small_passive_available:
        print(f"  Trace under <=0402 same-side R/C:      {c['trackUnderSmallPassiveCount']}")
    else:
        print("  Trace under <=0402 same-side R/C:      unavailable (snapshot lacks components; re-export)")
    for x in track_under_small_passives[:15]:
        print(f"      UNDR:  {x['component']}({x['footprint']}) L{x['layer']} net={x['net']} len={x['underLenMm']}mm @ {x['pos']}")
    if track_under_small_passive_available:
        print(f"  Trace under 0603/0805 same-side R/C (avoid when space allows): {c['trackUnderMediumPassiveCount']}")
        for x in track_under_medium_passives[:12]:
            print(f"      MEDP:  {x['component']}({x['footprint']}) L{x['layer']} net={x['net']} len={x['underLenMm']}mm @ {x['pos']}")
    print(f"  Broken / offset / kinked track joints: {c['brokenTrackJointsCount']}")
    for x in broken_track_joints[:12]:
        if x["type"] == "collinear_offset_butt_joint":
            print(f"      JOINT: {x['type']} {x['net']} L{x['layer']} lat={x['lateralOffsetMm']}mm gap={x['endpointGapMm']}mm @ {x['pos']} widths={x['widthsMm']}")
        elif x["type"] == "subtle_track_kink":
            print(f"      JOINT: {x['type']} {x['net']} L{x['layer']} angle={x['angleDeg']}deg lens={x['lensMm']} @ {x['pos']}")
        else:
            print(f"      JOINT: {x['type']} {x['net']} L{x['layer']} centerGap={x['gapToCenterlineMm']}mm @ {x['endpoint']}")
    print(f"  Redundant-via detour candidates:      {c['redundantViaDetourCandidatesCount']}")
    for x in via_detour_candidates[:15]:
        print(f"      VIA3:  {x['net']:12s} middle={x['middleVia']} A={x['viaA']} B={x['viaB']} layers={x['layers']} chain={x['chainLenMm']}mm direct={x['directDistMm']}mm")
    if differential_pair_checks:
        print(f"  Differential pair checks ({len(differential_pair_checks)} pairs, violations={c['differentialPairViolationsCount']}):")
        for x in differential_pair_checks:
            tag = "FAIL" if not x["passed"] else "REVIEW" if x['reviewReasons'] else "PASS"
            print(f"      [{tag}] {x['name']}: len+={x['positiveLenMm']}mm len-={x['negativeLenMm']}mm skew={x['skewMm']}mm via+/-={x['positiveVias']}/{x['negativeVias']} paired={x['pairedParallelPct']}% layers={x['positiveLayers']}/{x['negativeLayers']} sameLayers={x['sameLayers']}")
            for reason in x['reviewReasons']:
                print(f"        {reason}")
    print(f"  Local meander / opposed return pairs:  {c['localMeanderPairsCount']}")
    for x in local_meander_pairs[:10]:
        print(f"      MEAN:  {x['net']:14s} L{x['layer']} ov={x['overlapMm']}mm lat={x['lateralMm']}mm {x['seg1']} vs {x['seg2']}")
    print(f"  Power routing on power layer ({power_layer_ids}): {power_routing_summary['powerLayerTrackSharePct']}% of power track length; byLayer={power_routing_summary['powerTrackLenByLayerMm']}")
    print(f"  Ground track length by layer:          {power_routing_summary['groundTrackLenByLayerMm']}")
    print(f"  Outer ground tracks >=2.5mm (review):  {len(outer_ground_long_tracks)}; inside same-net pour bbox candidates={len(outer_ground_pour_candidates)}")
    for x in outer_ground_pour_candidates[:12]:
        print(f"      GNDTR: {x['net']:10s} L{x['layer']} len={x['lenMm']}mm {x['pos']}->{x['end']} (prefer vias/plane if redundant)")
    print(f"  Off-center SMD pad exits (>0.12mm):    {c['offCenterPadExitsCount']}")
    for x in off_center_pad_exits[:15]:
        print(f"      OFFC:  {x['pad']:8s}({x['net']}) L{x['layer']} axis={x['axis']} off={x['offsetMm']}mm @ {x['pos']}")

    hard_fails = (
        len(width_violations) + len(via_size_violations) + len(via_in_smd_pad)
        + len(hole2hole_violations) + len(zero_via_violations)
        + sum(1 for dc in domain_checks if not dc["passed"])
        + sum(1 for z in stitching_zone_checks if not z["passed"])
        + (len(track_under_small_passives) if track_under_small_passive_available else 0)
        + len(signal_width_variations)
        + len(broken_track_joints)
        + sum(1 for d in differential_pair_checks if not d["passed"])
        + len(local_meander_pairs)
        + int(not ratlines_proven_zero(meta))
        + len(gaps)
    )
    sys.exit(0 if hard_fails == 0 else 1)


if __name__ == "__main__":
    main()
