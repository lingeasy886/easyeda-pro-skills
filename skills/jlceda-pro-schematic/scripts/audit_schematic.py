#!/usr/bin/env python3
"""
JLCEDA Pro Schematic Automated Quality Gate Auditor & Exporter.

Consumes the JSON output produced by `LCEDA-Pro invoke --code-file verify_and_export.js`,
unpacks official vector PNGs and Protel2 netlist, and enforces all automated Quality Gates:
  - DRC == 0 errors & 0 warnings
  - Single-pin nets == 0
  - Module box overlaps == 0
  - Orthogonal wire crossings through component bodies == 0
  - Cramped parallel wires (<=5u, overlap >=25u) == 0
  - Optional: required key nets check (--key-nets) & live LCSC SMT stock check (--check-lcsc)
"""

import argparse
import base64
import io
import json
import os
import re
import sys
import urllib.request
import zipfile


def parse_protel2_nets(netlist_text: str) -> dict[str, list[str]]:
    nets: dict[str, list[str]] = {}
    for m in re.finditer(r"\(\r?\n([^\r\n]+)\r?\n(.*?)\r?\n\)", netlist_text, re.S):
        name = m.group(1).strip()
        pins = [ln.strip() for ln in m.group(2).splitlines() if ln.strip()]
        nets[name] = pins
    return nets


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
    ap.add_argument("--out-dir", default="./eda/exports", help="Directory to unpack PNGs and netlist")
    ap.add_argument("--net-name", default="schematic.net", help="Output Protel2 netlist filename")
    ap.add_argument("--key-nets", default="", help="Comma-separated critical net names to verify >=2 pins")
    ap.add_argument("--check-lcsc", action="store_true", help="Query live LCSC API to verify stockNumber > 0")
    args = ap.parse_args()

    with open(args.verify_json, "r", encoding="utf-8") as f:
        raw = json.load(f)
    if not raw.get("ok"):
        print(f"FAIL: LCEDA-Pro invoke returned error: {raw}", file=sys.stderr)
        return 1

    v = raw["value"]
    os.makedirs(args.out_dir, exist_ok=True)
    failures: list[str] = []

    print("=== 1. PAGES, BOXES & GEOMETRY ===")
    total_parts = 0
    for ps in v.get("pageStats", []):
        total_parts += ps.get("parts", 0)
        overlaps = find_box_overlaps(ps.get("boxes", []))
        comp_overlaps = ps.get("compOverlaps", [])
        label_hits = ps.get("labelBodyHits", [])
        body_hits = ps.get("orthBodyHits", [])
        flag_hits = ps.get("flagInterference", [])
        micro_jogs = ps.get("microJogs", [])
        center_nls = ps.get("centerNetLabels", [])
        tight_par = ps.get("tightParallel", [])
        print(
            f"  {ps['name']}: parts={ps['parts']}, wires={ps['wires']}, "
            f"boxes={len(ps.get('boxes', []))}, boxOverlaps={len(overlaps)}, "
            f"compOverlaps={len(comp_overlaps)}, labelHits={len(label_hits)}, "
            f"bodyHits={len(body_hits)}, flagInterf={len(flag_hits)}, "
            f"microJogs={len(micro_jogs)}, centerNLs={len(center_nls)}, tightParallel={len(tight_par)}"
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

    print("\n=== 2. DRC ===")
    drc = v.get("drc") or []
    print(f"  DRC items: {len(drc)}")
    if drc:
        failures.append(f"DRC non-zero ({len(drc)} items)")
        for item in drc[:20]:
            print(f"    {item}")

    print("\n=== 3. PROTEL2 NETLIST ===")
    netlist = v.get("netlist", "")
    net_path = os.path.join(args.out_dir, args.net_name)
    with open(net_path, "w", encoding="utf-8") as nf:
        nf.write(netlist)
    nets = parse_protel2_nets(netlist)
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
    b64 = v.get("pngZipBase64", "")
    if not b64 or b64.startswith("ERR:"):
        failures.append(f"Official PNG export failed: {b64[:120]}")
    else:
        raw_bytes = base64.b64decode(b64)
        if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            base = os.path.basename(v.get("pngZipName") or "schematic.png")
            if not base.lower().endswith(".png"):
                base += ".png"
            out_path = os.path.join(args.out_dir, base)
            with open(out_path, "wb") as outf:
                outf.write(raw_bytes)
            print(f"  Saved {out_path} ({len(raw_bytes)} bytes)")
        else:
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                for name in zf.namelist():
                    data = zf.read(name)
                    base = os.path.basename(name)
                    out_path = os.path.join(args.out_dir, base)
                    with open(out_path, "wb") as outf:
                        outf.write(data)
                    print(f"  Saved {out_path} ({len(data)} bytes)")

    if args.check_lcsc:
        print("\n=== 5. LIVE LCSC SMT STOCK CHECK ===")
        codes = [r.get("lcsc", "") for r in v.get("bomRows", [])]
        missing_lcsc = [r.get("desig") for r in v.get("bomRows", []) if not r.get("lcsc")]
        if missing_lcsc:
            failures.append(f"Parts missing LCSC code: {missing_lcsc[:10]}")
        stock_issues = check_lcsc_stock(codes)
        print(f"  Checked {len(set(c for c in codes if c))} unique LCSC codes | Issues: {len(stock_issues)}")
        if stock_issues:
            failures.append(f"LCSC stock issues: {stock_issues}")
            for item in stock_issues:
                print(f"    {item}")

    print("\n=== QUALITY GATE SUMMARY ===")
    if failures:
        print("FAILED:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("PASSED ALL QUALITY GATES (0 DRC, 0 single-pin nets, 0 box overlaps, 0 comp/flag/label overlaps, 0 body hits, 0 flag interference, 0 micro-jogs, 0 center NetLabels, 0 tight parallels)!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
