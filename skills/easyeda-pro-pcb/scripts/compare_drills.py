"""Reconcile a routing snapshot with native metric through-drill files, read-only."""
import argparse
import itertools
import json
import math
from pathlib import Path
import re
import zipfile

from audit_routing_quality import finite_number, load_snapshot, seg_to_seg_dist


def require(ok, message):
    if not ok:
        raise ValueError(message)


def parse_drill(data):
    lines = [s.strip() for s in data.decode('utf-8-sig').splitlines() if s.strip()]
    types = [s for s in lines if s.startswith(';TYPE=')]
    require(types in ([';TYPE=PLATED'], [';TYPE=NON_PLATED']), 'Missing or ambiguous plating')
    lines = [s for s in lines if not s.startswith(';')]
    require(lines[:2] == ['M48', 'METRIC,LZ,0000.00000'] and lines[-1:] == ['M30'], 'Unsupported drill header or end')
    tools, holes = {}, []
    pos = lines.index('%')
    for line in lines[2:pos]:
        m = re.fullmatch(r'(T\d+)C(\d+\.\d+)', line)
        require(m and m[1] not in tools and 0 < float(m[2]) < math.inf, 'Invalid tool table')
        tools[m[1]] = float(m[2])
    require(lines[pos+1:pos+3] == ['G05', 'G90'], 'Expected absolute drilling mode')
    coord = r'X(-?\d+\.\d+)Y(-?\d+\.\d+)'
    width = None
    for line in lines[pos+3:-1]:
        if line in tools:
            width = tools[line]
            continue
        m = re.fullmatch(coord + '(?:G85' + coord + ')?', line)
        require(width and m, f'Unsupported drill command: {line[:80]}')
        a = [float(m[1]), float(m[2])]
        b = [float(m[3]), float(m[4])] if m[3] else a
        require(all(map(finite_number, a+b)), 'Invalid drill coordinates')
        holes.append(dict(plated=types[0] == ';TYPE=PLATED', widthMm=width, start=a, end=b))
    require(holes, 'Empty drill program')
    return holes


def snapshot_drills(snap):
    result = []
    for kind in ('pad', 'via'):
        items = snap[kind+'s']
        require(len(items) == snap['meta'][kind+'Count'], 'Snapshot count mismatch')
        for p in items:
            via = kind == 'via'
            if not via and p.get('isTh') is False and p.get('holeMm') == 0:
                continue
            x, y = p['x'], p['y']
            w = p['drillMm'] if via else p['holeMm']
            plated = True if via else p['plated']
            require(type(plated) is bool and all(map(finite_number, (x, y, w))) and w > 0, 'Invalid drill data')
            dx = dy = 0
            if not via:
                offset = p['holeOffsetMil']
                require(isinstance(offset, list) and len(offset) == 2 and all(map(finite_number, offset))
                        and math.hypot(*offset)*0.0254 <= 0.0005, 'Offset drill needs manual verification')
                require(p['holeType'] in ('ROUND', 'SLOT'), 'Unsupported hole shape')
                if p['holeType'] == 'SLOT':
                    length, angle = p['slotLengthMm'], p['holeAngleDeg']
                    require(finite_number(length) and length > w and finite_number(angle), 'Invalid slot')
                    half = (length-w)/2
                    dx, dy = half*math.cos(math.radians(angle)), half*math.sin(math.radians(angle))
            result.append(dict(id=p['id'], kind=kind, plated=plated, widthMm=w,
                               start=[x-dx, y-dy], end=[x+dx, y+dy]))
    return result


def matches(a, b, tol):
    if (a['plated'] != b['plated'] or abs(a['widthMm']-b['widthMm']) > tol
            or (a['start'] == a['end']) != (b['start'] == b['end'])):
        return False
    return any(math.dist(a['start'], b[i]) <= tol and math.dist(a['end'], b[j]) <= tol
               for i, j in [('start', 'end'), ('end', 'start')])


def reconcile(expected, actual, tol):
    used, missing, ambiguous = set(), [], []
    for item in expected:
        found = [i for i, h in enumerate(actual) if matches(item, h, tol)]
        if not found:
            missing.append(item)
        elif len(found) != 1 or found[0] in used:
            ambiguous.append(item)
        else:
            used.add(found[0])
    return dict(expected=len(expected), actual=len(actual), matched=len(used), missing=missing,
                extra=[h for i, h in enumerate(actual) if i not in used], ambiguous=ambiguous,
                complete=not missing and not ambiguous and len(used) == len(actual))


def compare(snap, archive, tol):
    require(finite_number(tol) and tol >= 0, 'Invalid matching tolerance')
    expected = snapshot_drills(snap)
    actual, vias, seen = [], None, set()
    with zipfile.ZipFile(archive) as z:
        for entry in z.infolist():
            name = Path(entry.filename).name.lower()
            if not name.endswith(('.drl', '.xln', '.exc', '.drd')):
                continue
            require(name in ('drill_pth_through.drl', 'drill_npth_through.drl', 'drill_pth_through_via.drl')
                    and name not in seen, f'Unsupported or repeated drill file: {name}')
            seen.add(name)
            holes = parse_drill(z.read(entry))
            require(all(h['plated'] == ('npth' not in name) for h in holes), 'Plating conflicts with filename')
            if name.endswith('_via.drl'):
                vias = holes
            else:
                actual.extend(holes)
    require(actual, 'Missing primary drill program')
    result = reconcile(expected, actual, tol)
    result['toleranceMm'] = tol
    if vias is not None:
        result['viaSubset'] = reconcile([h for h in expected if h['kind'] == 'via'], vias, tol)
        result['complete'] &= result['viaSubset']['complete']
    limit = snap['rules']['otherSpacing']['hole2HoleMm']
    require(finite_number(limit) and limit >= 0, 'Missing hole spacing rule')
    result.update(minGapMm=None, requiredMm=limit, violations=[])
    for a, b in itertools.combinations(actual, 2):
        gap = seg_to_seg_dist(*a['start'], *a['end'], *b['start'], *b['end']) - (a['widthMm']+b['widthMm'])/2
        if result['minGapMm'] is None or gap < result['minGapMm']:
            result['minGapMm'] = gap
        if gap < limit - 1e-9:
            result['violations'].append(dict(first=a, second=b, gapMm=gap))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot')
    parser.add_argument('gerber_zip')
    parser.add_argument('--tolerance-mm', type=float, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        report = compare(load_snapshot(args.snapshot), args.gerber_zip, args.tolerance_mm)
        with args.out.open('x', encoding='utf-8') as stream:
            json.dump(report, stream, indent=2, ensure_ascii=False, allow_nan=False)
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))
    print(f"Matched {report['matched']}/{report['actual']} drills; minimum gap (mm): {report['minGapMm']}")
    raise SystemExit(0 if report['complete'] and not report['violations'] else 1)
