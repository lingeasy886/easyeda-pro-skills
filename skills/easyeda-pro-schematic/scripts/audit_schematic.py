#!/usr/bin/env python3
"""
JLCEDA Pro Schematic Automated Quality Gate Auditor & Exporter.

Consumes the JSON output produced by `LCEDA-Pro invoke --code-file verify_and_export.js`,
unpacks official PNGs and Protel2 netlist, and enforces automated checks before independent review:
  - DRC == 0 errors & 0 warnings
  - Single-pin nets == 0
  - Module box overlaps == 0
  - Orthogonal wire crossings through component bodies == 0
  - Cramped parallel wires (0.5u < spacing <=5.5u, overlap >=25u) == 0
  - Optional: required key nets check (--key-nets) & live LCSC SMT stock check (--check-lcsc)
"""

import argparse
import base64
import io
import json
import os
from collections import Counter
from datetime import datetime
import sys
import urllib.request
import zipfile
import zlib


def check_png(data):
    """Verify PNG chunk framing and checksums; visual inspection is still required."""
    if not data.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError('Invalid PNG signature')
    pos, image_bytes = 8, 0
    while pos + 12 <= len(data):
        size = int.from_bytes(data[pos:pos+4], 'big')
        kind = data[pos+4:pos+8]
        end = pos + 8 + size
        if end + 4 > len(data) or zlib.crc32(memoryview(data)[pos+4:end]) != int.from_bytes(data[end:end+4], 'big'):
            raise ValueError('Truncated or corrupt PNG chunk')
        if pos == 8 or kind == b'IHDR':
            if (pos != 8 or kind != b'IHDR' or size != 13 or not int.from_bytes(data[16:20], 'big')
                    or not int.from_bytes(data[20:24], 'big')):
                raise ValueError('Invalid PNG header')
        elif kind == b'IDAT':
            image_bytes += size
        elif kind == b'IEND':
            if size or not image_bytes or end + 4 != len(data):
                raise ValueError('Invalid PNG end or missing image data')
            return
        pos = end + 4
    raise ValueError('Incomplete PNG')


def parse_protel2(text):
    """Read complete JLCEDA blocks. Terminal descriptions are not pin identifiers."""
    rows = iter(text.lstrip('\ufeff').replace('\r\r\n', '\r\n').splitlines())
    if next(rows, '').strip() != 'PROTEL NETLIST 2.0':
        raise ValueError('Expected JLCEDA Protel2 header')
    parts, nets, seen = {}, {}, set()
    for line in rows:
        start = line.strip()
        if not start:
            continue
        if start not in ('[', '('):
            raise ValueError(f'Unexpected Protel2 row: {start[:60]}')
        end = ']' if start == '[' else ')'
        block = []
        for row in rows:
            if row.strip() == end:
                break
            if row.strip() in ('[', '(', ']', ')'):
                raise ValueError('Nested or malformed Protel2 block')
            block.append(row.strip())
        else:
            raise ValueError('Incomplete Protel2 block')
        if start == '[':
            if (len(block) < 4 or block[0] != 'DESIGNATOR' or block[2] != 'FOOTPRINT'
                    or not block[1] or block[1] in parts):
                raise ValueError('Invalid or duplicate Protel2 component')
            parts[block[1]] = block
            continue
        if not block or not block[0] or block[0] in nets:
            raise ValueError('Missing or duplicate Protel2 network name')
        name = block[0]
        terminals = [s.split()[0] for s in block[1:] if s]
        if not terminals:
            raise ValueError(f'Empty net: {name}')
        for pin in terminals:
            refs = [ref for ref in parts if pin.startswith(ref + '-')]
            if len(refs) != 1 or not pin[len(refs[0])+1:] or pin in seen:
                raise ValueError(f'Invalid, ambiguous or duplicate terminal: {pin}')
            seen.add(pin)
        nets[name] = sorted(terminals)
    if parts and not nets:
        raise ValueError('No connected design found')
    return parts, nets


def load_snapshot(path):
    with open(path, encoding='utf-8-sig') as stream:
        raw = json.load(stream)
    if raw.get('ok') is not True or not isinstance(raw.get('value'), dict):
        raise ValueError(f'Failed invoke or missing snapshot: {path}')
    return raw['value']


def parity_inputs(v):
    pages = v['pageStats']
    page_names = {p['uuid']: p['name'] for p in pages}
    if (not pages or not all(page_names) or len(page_names) != len(pages)
            or not v.get('projectUuid') or not v.get('schematicUuid')):
        raise ValueError('Missing project/schematic identity or invalid page list; re-export')
    rows = v['bomRows']
    counts = Counter(r['pageUuid'] for r in rows)
    if v['bomCount'] != len(rows) or any(counts[p['uuid']] != p['parts'] for p in pages):
        raise ValueError('Inconsistent page or component counts')
    components, pins = {}, {}
    connectable = set()
    for r in rows:
        key = (r['pageUuid'], r['primitiveId'])
        if (not key[1] or key in components or page_names[key[0]] != r['page'] or not r['desig']
                or type(r['addIntoBom']) is not bool or type(r['addIntoPcb']) is not bool
                or not isinstance(r['attributes'], list) or not isinstance(r['pins'], list)):
            raise ValueError(f'Incomplete or duplicate component: {key}')
        if any(not isinstance(a, list) or len(a) != 2 or not a[0] for a in r['attributes']):
            raise ValueError(f'Incomplete attribute evidence: {key}')
        for number, nc in r['pins']:
            if number in (None, '') or type(nc) is not bool:
                raise ValueError(f'Incomplete NC evidence: {key}')
            if r['addIntoPcb'] and not nc:
                connectable.add(f"{r['desig']}-{number}")
        pins[key] = sorted(r['pins'], key=str)
        components[key] = {k: r[k] for k in ('desig', 'name', 'lcsc', 'mfrPart', 'addIntoBom', 'addIntoPcb')}
        components[key]['attributes'] = sorted(r['attributes'], key=str)
    parts, nets = parse_protel2(v['netlist'])
    if set(parts) != {r['desig'] for r in rows if r['addIntoPcb']}:
        raise ValueError('Protel2 designators and PCB-enabled components disagree')
    unknown = {pin for group in nets.values() for pin in group} - connectable
    if unknown:
        raise ValueError(f'Connected terminals missing from pin records or marked NC: {sorted(unknown)[:10]}')
    return list(page_names.items()), parts, components, pins, nets


def compare_snapshots(before, after):
    if datetime.fromisoformat(before['exportedAt'].replace('Z', '+00:00')) >= datetime.fromisoformat(after['exportedAt'].replace('Z', '+00:00')):
        raise ValueError('Expected an earlier pre-edit baseline')
    pages_a, parts_a, rows_a, pins_a, a = parity_inputs(before)
    pages_b, parts_b, rows_b, pins_b, b = parity_inputs(after)
    named_keys = {k for k in a.keys() | b.keys() if not k.startswith('$')}
    anon_keys = {k for k in a.keys() | b.keys() if k.startswith('$')}
    return {
        'identity_match': all(before[k] == after[k] for k in ('projectUuid', 'schematicUuid')),
        'pages_match': pages_a == pages_b,
        'exact_partition_match': sorted(a.values()) == sorted(b.values()),
        'named_net_diff': sorted(k for k in named_keys if a.get(k) != b.get(k)),
        'anon_net_renumbered': sorted(k for k in anon_keys if a.get(k) != b.get(k)),
        'bom_exact_match': rows_a == rows_b and parts_a == parts_b,
        'pin_nc_match': pins_a == pins_b,
    }


def find_box_overlaps(boxes: list[dict]) -> list[tuple[int, int]]:
    overlaps = []
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a, b = boxes[i], boxes[j]
            ox = min(a["x2"], b["x2"]) - max(a["x"], b["x"])
            oy = min(a["yTop"], b["yTop"]) - max(a["yBot"], b["yBot"])
            if ox > 0.5 and oy > 0.5:
                overlaps.append((i, j))
    return overlaps


def check_lcsc_stock(codes: list[str]) -> list[tuple[str, int, str]]:
    issues = []
    for code in sorted(set(c for c in codes if c)):
        url = f"https://wmsc.lcsc.com/ftps/wm/product/detail?productCode={code}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            res = data.get("result") or {}
            stock = int(res.get("stockNumber") or 0)
            if stock <= 0:
                issues.append((code, stock, "OUT_OF_STOCK"))
        except Exception as exc:
            issues.append((code, -1, f"FETCH_ERR:{exc}"))
    return issues


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit JLCEDA Pro verify_and_export.js output.")
    ap.add_argument("verify_json", help="Path to JSON output from LCEDA-Pro invoke")
    ap.add_argument("--baseline", help="Pre-edit invoke JSON for a pure visual revision")
    ap.add_argument("--out-dir", default="./eda/exports", help="Directory to unpack PNGs and netlist")
    ap.add_argument("--net-name", default="schematic.net", help="Output Protel2 netlist filename")
    ap.add_argument("--key-nets", default="", help="Comma-separated critical net names to verify >=2 pins")
    ap.add_argument("--check-lcsc", action="store_true", help="Query live LCSC API to verify stockNumber > 0")
    args = ap.parse_args()

    v = load_snapshot(args.verify_json)
    pages = v.get("pageStats")
    if not isinstance(pages, list) or not pages:
        print("FAIL: Missing schematic page statistics", file=sys.stderr)
        return 1
    if not isinstance(v.get("drc"), list):
        print("FAIL: Missing or invalid DRC results", file=sys.stderr)
        return 1
    if not isinstance(v.get("bomRows"), list):
        print("FAIL: Missing BOM rows", file=sys.stderr)
        return 1
    os.makedirs(args.out_dir, exist_ok=True)
    review_path = os.path.join(args.out_dir, "review-input.json")
    if os.listdir(args.out_dir) or os.path.basename(args.net_name) != args.net_name or not args.net_name.lower().endswith('.net'):
        print("FAIL: Use a fresh --out-dir and a plain .net filename.", file=sys.stderr)
        return 1
    failures: list[str] = []

    print("=== 1. PAGES, BOXES & GEOMETRY ===")
    total_parts = 0
    geometry_fields = ("boxes", "geometryGaps", "compOverlaps", "labelBodyHits", "orthBodyHits",
                       "flagInterference", "microJogs", "centerNetLabels", "tightParallel")
    for ps in pages:
        total_parts += ps["parts"]
        missing = [k for k in geometry_fields if not isinstance(ps.get(k), list)]
        if missing:
            failures.append(f"{ps['name']}: missing or invalid geometry checks: {missing}")
            continue
        if ps['geometryGaps']:
            failures.append(f"{ps['name']}: incomplete geometry: {ps['geometryGaps'][:5]}")
        overlaps = find_box_overlaps(ps.get("boxes", []))
        comp_overlaps = ps.get("compOverlaps", [])
        label_hits = ps.get("labelBodyHits", [])
        body_hits = ps.get("orthBodyHits", [])
        flag_hits = ps.get("flagInterference", [])
        micro_jogs = ps.get("microJogs", [])
        center_nls = ps.get("centerNetLabels", [])
        tight_par = ps.get("tightParallel", [])
        vm = ps.get("visualMetrics")
        vm_str = (
            f", bends={vm.get('wireBends', 0)}, gndDown={vm.get('gndFlagsDown', 0)}, "
            f"gndSide={vm.get('gndFlagsSide', 0)}, gndTxt={vm.get('gndTextLabels', 0)}, "
            f"closeLbl={vm.get('closeCollinearLabels', 0)}"
            if isinstance(vm, dict) else ""
        )
        print(
            f"  {ps['name']}: parts={ps['parts']}, wires={ps['wires']}, "
            f"boxes={len(ps.get('boxes', []))}, boxOverlaps={len(overlaps)}, "
            f"compOverlaps={len(comp_overlaps)}, labelHits={len(label_hits)}, "
            f"bodyHits={len(body_hits)}, flagInterf={len(flag_hits)}, "
            f"microJogs={len(micro_jogs)}, centerNLs={len(center_nls)}, tightParallel={len(tight_par)}{vm_str}"
        )
        if overlaps:
            failures.append(f"{ps['name']}: {len(overlaps)} box overlaps: {overlaps}")
        if comp_overlaps:
            failures.append(f"{ps['name']}: {len(comp_overlaps)} component/flag overlaps: {comp_overlaps[:5]}")
        if label_hits:
            failures.append(f"{ps['name']}: {len(label_hits)} NetLabel-to-IC overlaps: {label_hits[:5]}")
        if body_hits:
            failures.append(f"{ps['name']}: {len(body_hits)} orthogonal body hits: {body_hits[:5]}")
        if flag_hits:
            failures.append(f"{ps['name']}: {len(flag_hits)} wire-to-flag interferences: {flag_hits[:5]}")
        if micro_jogs:
            failures.append(f"{ps['name']}: {len(micro_jogs)} micro-jogs: {micro_jogs[:5]}")
        if center_nls:
            failures.append(f"{ps['name']}: {len(center_nls)} center-anchored NetLabels: {center_nls[:5]}")
        if tight_par:
            failures.append(f"{ps['name']}: {len(tight_par)} tight parallel wires: {tight_par[:5]}")
    print(f"  TOTAL PARTS: {total_parts} (BOM rows: {v.get('bomCount', 0)})")
    if total_parts != len(v["bomRows"]) or v.get("bomCount") != total_parts:
        failures.append("Page part counts and exported BOM rows disagree")

    print("\n=== 2. DRC ===")
    drc = v["drc"]
    print(f"  DRC items: {len(drc)}")
    if drc:
        failures.append(f"DRC non-zero ({len(drc)} items)")
        for item in drc[:20]:
            print(f"    {item}")

    print("\n=== 3. PROTEL2 NETLIST ===")
    netlist = v.get("netlist") or ""
    net_path = os.path.join(args.out_dir, args.net_name)
    with open(net_path, "x", encoding="utf-8", newline='') as nf:
        nf.write(netlist)
    _, nets = parse_protel2(netlist)
    if total_parts and not nets:
        failures.append("Missing or unparseable Protel2 connectivity for circuit pages")
    parity = None
    if args.baseline:
        if os.path.samefile(args.baseline, args.verify_json):
            raise ValueError('Baseline and final snapshots must be separate captures')
        base_snap = load_snapshot(args.baseline)
        parity = compare_snapshots(base_snap, v)
        print('  Visual revision parity:', json.dumps(parity, ensure_ascii=False))
        base_vm = {p['uuid']: p.get('visualMetrics') for p in base_snap.get('pageStats', []) if isinstance(p.get('visualMetrics'), dict)}
        cur_vm = {p['uuid']: p.get('visualMetrics') for p in pages if isinstance(p.get('visualMetrics'), dict)}
        if base_vm and cur_vm and set(base_vm) == set(cur_vm):
            keys = ('wireBends', 'gndFlagsDown', 'gndFlagsSide', 'gndTextLabels', 'closeCollinearLabels')
            tot_b = {k: sum(m.get(k, 0) for m in base_vm.values()) for k in keys}
            tot_a = {k: sum(m.get(k, 0) for m in cur_vm.values()) for k in keys}
            print(
                f"  Visual metrics delta: bends {tot_b['wireBends']}->{tot_a['wireBends']}, "
                f"gndDown {tot_b['gndFlagsDown']}->{tot_a['gndFlagsDown']}, "
                f"gndSide {tot_b['gndFlagsSide']}->{tot_a['gndFlagsSide']}, "
                f"gndTxt {tot_b['gndTextLabels']}->{tot_a['gndTextLabels']}, "
                f"closeLbl {tot_b['closeCollinearLabels']}->{tot_a['closeCollinearLabels']}"
            )
        if parity['named_net_diff'] or any(
            value is not True
            for k, value in parity.items()
            if k not in ('named_net_diff', 'anon_net_renumbered')
        ):
            failures.append('Visual revision changed identity, pages, connectivity, components or NC state')
    else:
        parity_inputs(v)
    single_pins = {k: p for k, p in nets.items() if len(p) < 2}
    print(f"  Saved {net_path} | Total nets: {len(nets)} | Single-pin nets: {len(single_pins)}")
    if single_pins:
        failures.append(f"Single-pin nets found ({len(single_pins)}): {list(single_pins.keys())[:10]}")
        for k, p in list(single_pins.items())[:10]:
            print(f"    SINGLE PIN: {k} -> {p}")
    if args.key_nets:
        req_nets = [k.strip() for k in args.key_nets.split(",") if k.strip()]
        missing = [k for k in req_nets if k not in nets or len(nets[k]) < 2]
        print(f"  Key nets verified: {len(req_nets) - len(missing)}/{len(req_nets)}")
        if missing:
            failures.append(f"Missing/unconnected key nets: {missing}")

    print("\n=== 4. OFFICIAL VECTOR PNG EXPORT ===")
    png_names = []
    b64 = v.get("pngZipBase64") or ""
    if not b64 or b64.startswith("ERR:"):
        failures.append(f"Official PNG export failed: {b64[:120]}")
    else:
        raw_bytes = base64.b64decode(b64, validate=True)
        if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            check_png(raw_bytes)
            base = os.path.basename(v.get("pngZipName") or "schematic.png")
            if not base.lower().endswith(".png"):
                base += ".png"
            out_path = os.path.join(args.out_dir, base)
            with open(out_path, "xb") as outf:
                outf.write(raw_bytes)
            png_names.append(base)
            print(f"  Saved {out_path} ({len(raw_bytes)} bytes)")
        else:
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                for entry in zf.infolist():
                    base = os.path.basename(entry.filename)
                    if entry.is_dir() or not base.lower().endswith(".png"):
                        continue
                    data = zf.read(entry)
                    check_png(data)
                    if base in png_names:
                        failures.append(f"Duplicate PNG: {base}")
                        continue
                    png_names.append(base)
                    out_path = os.path.join(args.out_dir, base)
                    with open(out_path, "xb") as outf:
                        outf.write(data)
                    print(f"  Saved {out_path} ({len(data)} bytes)")
    if len(png_names) != len(pages):
        failures.append(f"Expected {len(pages)} sheet PNGs, exported {len(png_names)}; verify each schematic separately")

    if args.check_lcsc:
        print("\n=== 5. LIVE LCSC SMT STOCK CHECK ===")
        included = [r for r in v['bomRows'] if r.get('addIntoBom') is not False]
        codes = [r.get('lcsc', '') for r in included]
        missing_lcsc = [r.get('desig') for r in included if not r.get('lcsc')]
        if missing_lcsc:
            failures.append(f"Parts missing LCSC code: {missing_lcsc[:10]}")
        stock_issues = check_lcsc_stock(codes)
        print(f"  Checked {len(set(c for c in codes if c))} unique LCSC codes | Issues: {len(stock_issues)}")
        if stock_issues:
            failures.append(f"LCSC stock issues: {stock_issues}")
            for item in stock_issues:
                print(f"    {item}")

    print("\n=== AUTOMATED CHECKS ONLY ===")
    if failures:
        print("FAILED:")
        for f in failures:
            print(f"  - {f}")
        return 1
    evidence = {k: v[k] for k in ("projectUuid", "schematicUuid", "exportedAt", "pageStats", "drc", "bomCount", "bomRows", "pngZipName") if k in v}
    evidence.update(netlist=args.net_name, pngs=png_names, stockChecked=args.check_lcsc, parity=parity)
    with open(review_path, "w", encoding="utf-8") as f:
        json.dump(evidence, f, ensure_ascii=False, indent=2)
    print("Automated checks passed. Inspect PNGs and apply the independent review criteria.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, KeyError, TypeError, AttributeError, OSError, zipfile.BadZipFile) as exc:
        raise SystemExit(f'FAIL: incomplete or invalid evidence: {exc}') from exc
