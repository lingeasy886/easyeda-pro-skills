#!/usr/bin/env python3
"""easyeda-pro-bom-dfm command line interface.

Subcommands:
  queries  Generate JLCEDA library search queries from a manufacturing export + spec.
  search   Run candidate searches through the live JLCEDA Pro library.
  plan     Build a substitution + feeder-change cost plan (read-only, needs approval).
  approve  Record explicit human approval on an unchanged plan.
  collect  Capture an active PCB manufacturing snapshot (read-only in the editor).
  verify   Verify BOM / CPL / Gerber / DRC / optional stock / approved-plan parity.
  package  Verify and build an immutable release directory + ZIP.
  release  One-click collect (or use --raw) + verify + package.
"""

from __future__ import annotations

import argparse
import base64
import copy
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from bomdfm_lib import __version__  # noqa: E402
from bomdfm_lib.common import (  # noqa: E402
    DFMError,
    base64_of_file,
    detect_lceda_cli,
    ensure_parent,
    fresh_dir,
    load_json,
    now_iso,
    run_lceda,
    safe_filename,
    sha256_bytes,
    sha256_json,
    unwrap_export,
    write_json,
)
from bomdfm_lib.packaging import package_release, strip_export_transport  # noqa: E402
from bomdfm_lib.planning import (  # noqa: E402
    approve_plan,
    build_plan,
    changes_csv_text,
    generate_queries,
    load_candidates,
    normalize_spec,
    render_plan_html,
)
from bomdfm_lib.verification import (  # noqa: E402
    error_codes,
    render_verification_html,
    verify_manufacturing,
)

EXPORT_JS = SCRIPT_DIR / "export_manufacturing.js"
SEARCH_JS = SCRIPT_DIR / "search_candidates.js"


def _decode_b64(value: Any) -> bytes | None:
    if not isinstance(value, str) or not value:
        return None
    return base64.b64decode(value)


def _write_verification_bundle(verification: dict[str, Any], export: dict[str, Any], out_dir: Path) -> None:
    root = fresh_dir(out_dir, label="Verification output directory")
    art = verification.get("artifacts") or {}

    def write(rel: str, data: bytes | str) -> None:
        path = root / rel
        ensure_parent(path)
        path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)

    write("bom/BOM.csv", art.get("canonicalBomCsv") or "")
    write("bom/BOM_full.csv", art.get("fullBomCsv") or "")
    nb = _decode_b64(art.get("nativeBomBase64"))
    if nb:
        write("bom/BOM_native.csv", nb)
    write("placement/CPL.csv", art.get("canonicalCplCsv") or "")
    write("placement/CPL_extended.csv", art.get("extendedCplCsv") or "")
    nc = _decode_b64(art.get("nativeCplBase64"))
    if nc:
        write("placement/CPL_native.csv", nc)
    gb = _decode_b64(art.get("gerberBase64"))
    if gb:
        identity = verification.get("identity") or {}
        s = verification.get("summary") or {}
        board = safe_filename(str(identity.get("boardName") or identity.get("pcbName") or "board"), "board")
        rev = safe_filename(str(s.get("revision") or ""), "unversioned")
        write(f"gerber/{board}_{rev}_gerber.zip", gb)
    write("raw/export_snapshot.json", json.dumps(strip_export_transport(export), ensure_ascii=False, indent=2) + "\n")
    doc = copy.deepcopy(verification)
    doc.pop("artifacts", None)
    write("verification/verification.json", json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    write("verification/verification_report.html", render_verification_html(verification))


def _print_verification_summary(verification: dict[str, Any], *, report_dir: Path | None = None, zip_path: str | None = None) -> None:
    s = verification.get("summary") or {}
    print(f"VERDICT: {verification.get('verdict')}")
    print(
        "SUMMARY: "
        f"revision={s.get('revision') or '-'} buildQuantity={s.get('buildQuantity')} "
        f"BOM rows/refs={s.get('bomRows')}/{s.get('bomRefs')} CPL rows/expected={s.get('cplRows')}/{s.get('cplExpected')} "
        f"Gerber files={s.get('gerberFiles')} DRC={s.get('drcPassed')} ratlinesZero={s.get('ratlinesZero')} "
        f"stock={s.get('stockStatus')} approvedPlan={s.get('approvedPlanPassed')}"
    )
    print(f"ERRORS: {s.get('errors')} | WARNINGS: {s.get('warnings')}")
    for err in (verification.get("errors") or [])[:20]:
        print(f"  ERROR {err.get('code')}: {err.get('message')}")
    if len(verification.get("errors") or []) > 20:
        print(f"  ... {len(verification['errors']) - 20} more error(s); see verification.json")
    for warn in (verification.get("warnings") or [])[:12]:
        print(f"  WARN  {warn.get('code')}: {warn.get('message')}")
    if len(verification.get("warnings") or []) > 12:
        print(f"  ... {len(verification['warnings']) - 12} more warning(s); see verification.json")
    if report_dir:
        print(f"REPORT: {report_dir / 'verification' / 'verification_report.html'}")
    if zip_path:
        print(f"RELEASE ZIP: {zip_path}")


def _collect_export(args: argparse.Namespace) -> dict[str, Any]:
    cli = detect_lceda_cli(getattr(args, "lceda_cli", None))
    value = run_lceda(cli, args.session, EXPORT_JS, timeout_ms=getattr(args, "timeout_ms", 180000))
    if not isinstance(value, dict) or not isinstance(value.get("components"), list):
        raise DFMError("export_manufacturing.js returned an unexpected value.")
    return value


def _load_export(path: str) -> dict[str, Any]:
    return unwrap_export(load_json(path))


def _write_raw_capture(export: dict[str, Any], out_dir: Path) -> None:
    root = fresh_dir(out_dir, label="Collection directory")
    manifest = {
        "schemaVersion": 1,
        "collectedAt": now_iso(),
        "source": "export_manufacturing.js",
        "export": {
            "schemaVersion": export.get("schemaVersion"),
            "exportedAt": export.get("exportedAt"),
            "project": export.get("project"),
            "board": export.get("board"),
            "pcb": export.get("pcb"),
        },
        "files": [],
    }
    raw_path = root / "manufacturing.json"
    write_json(raw_path, export)
    manifest["files"].append({"path": "manufacturing.json", "role": "raw-export", "size": raw_path.stat().st_size, "sha256": sha256_bytes(raw_path.read_bytes())})

    def emit(rel: str, data: bytes | None, role: str) -> None:
        if not data:
            return
        p = root / rel
        ensure_parent(p)
        p.write_bytes(data)
        manifest["files"].append({"path": rel, "role": role, "size": len(data), "sha256": sha256_bytes(data)})

    emit("native_bom.bin", _decode_b64((export.get("nativeBom") or {}).get("base64")), "native-bom-raw")
    emit("native_cpl.bin", _decode_b64((export.get("nativeCpl") or {}).get("base64")), "native-cpl-raw")
    emit("gerber.zip", _decode_b64((export.get("gerber") or {}).get("base64")), "gerber-zip")
    manifest["files"].sort(key=lambda a: a["path"])
    write_json(root / "collection.json", manifest)
    print(f"COLLECTED: {raw_path}")
    print(f"FILES: {len(manifest['files'])} artifact(s) written under {root}")
    print(f"PCB: {export.get('pcb', {}).get('uuid')} | project: {export.get('project', {}).get('uuid')}")


def cmd_queries(args: argparse.Namespace) -> int:
    raw = load_json(args.raw)
    spec = load_json(args.spec)
    queries = generate_queries(raw, spec)
    out = ensure_parent(args.out)
    write_json(out, queries)
    print(f"QUERIES: {len(queries.get('queries') or [])} written to {out}")
    if not queries.get("queries"):
        print("NOTE: no unlocked BOM groups produced a search query.")
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    query_doc = load_json(args.queries)
    queries = query_doc.get("queries") if isinstance(query_doc, dict) else query_doc
    if not isinstance(queries, list) or not queries:
        raise DFMError("Query file contains no queries.")
    cli = detect_lceda_cli(args.lceda_cli)
    merged_groups: list[dict[str, Any]] = []
    all_queries: list[dict[str, Any]] = []
    chunk_size = max(1, min(args.chunk_size, 50))
    for start in range(0, len(queries), chunk_size):
        chunk = queries[start : start + chunk_size]
        args_payload = {"queries": []}
        meta_by_wd: dict[str, dict[str, Any]] = {}
        for q in chunk:
            if isinstance(q, str):
                item = {"wd": q, "limit": 10}
            else:
                item = dict(q)
                item.setdefault("limit", 10)
            item.pop("tag", None)
            item.pop("refs", None)
            item.pop("ruleId", None)
            item.pop("originalLcsc", None)
            args_payload["queries"].append(item)
            meta_by_wd[str(item["wd"]).strip()] = q if isinstance(q, dict) else {"wd": q}
        value = run_lceda(cli, args.session, SEARCH_JS, args=args_payload, timeout_ms=args.timeout_ms)
        groups = value.get("groups") if isinstance(value, dict) else None
        for group in groups or []:
            if not isinstance(group, dict):
                continue
            wd = str(group.get("wd") or "").strip()
            meta = meta_by_wd.get(wd, {})
            enriched = dict(group)
            enriched["tag"] = meta.get("tag")
            enriched["refs"] = meta.get("refs") or []
            enriched["ruleId"] = meta.get("ruleId")
            enriched["originalLcsc"] = meta.get("originalLcsc")
            merged_groups.append(enriched)
        for q in chunk:
            all_queries.append(q if isinstance(q, dict) else {"wd": q})
    out_doc = {
        "schemaVersion": 1,
        "searchedAt": now_iso(),
        "via": "eda.lib_Device.batchSearchDevices",
        "queries": all_queries,
        "groups": merged_groups,
        "deviceCount": sum(len(g.get("devices") or []) for g in merged_groups),
    }
    out = ensure_parent(args.out)
    write_json(out, out_doc)
    print(f"SEARCH: {len(all_queries)} queries -> {out_doc['deviceCount']} device records in {out}")
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    raw = load_json(args.raw)
    spec = load_json(args.spec)
    plan = build_plan(
        raw,
        spec,
        candidates_path=args.candidates,
        cache_dir=args.lcsc_cache,
        offline=args.offline,
    )
    out_dir = fresh_dir(args.out_dir, label="Plan output directory")
    write_json(out_dir / "plan.json", plan)
    (out_dir / "plan.html").write_text(render_plan_html(plan), encoding="utf-8")
    (out_dir / "changes.csv").write_text(changes_csv_text(plan), encoding="utf-8")
    base, opt, sav = plan["baseline"], plan["optimized"], plan["savings"]
    cur = plan.get("currency") or ""
    print(f"PLAN: {plan['planId']} | status={plan['status']}")
    print(f"REVISION: {plan['revision'] or '-'} | buildQuantity={plan['buildQuantity']} | currency={cur or '-'}")
    print(
        f"BASELINE: total={base['totalCost']:.6f} purchase={base['purchaseCost']:.6f} fixed={base['fixedCost']:.6f} "
        f"uniqueParts={base['uniqueParts']} feeders={base['feederPositions']} extended={base['extendedParts']}"
    )
    print(
        f"OPTIMIZED: total={opt['totalCost']:.6f} purchase={opt['purchaseCost']:.6f} fixed={opt['fixedCost']:.6f} "
        f"uniqueParts={opt['uniqueParts']} feeders={opt['feederPositions']} extended={opt['extendedParts']}"
    )
    print(
        f"SAVINGS: total={sav['totalCost']:.6f} purchase={sav['purchaseCost']:.6f} "
        f"feederFees={sav['feederLoadCost'] + sav['feederUnloadCost'] + sav['extendedPartFee'] + sav['reelSetupCost']:.6f} "
        f"uniqueParts={sav['uniqueParts']} feederPositions={sav['feederPositions']}"
    )
    print(f"CHANGES: {len(plan['changes'])} | rejected candidates: {sum(len(g.get('rejectedCandidates') or []) for g in plan['groups'])}")
    for w in plan.get("warnings") or []:
        print(f"  WARN: {w}")
    if plan["requiresApproval"]:
        print("APPROVAL REQUIRED: review plan.html and obtain explicit human approval; no live EDA data was modified.")
        print(f"NEXT: bom_dfm.py approve {out_dir / 'plan.json'} --out <approved_plan.json> --approved-by <name> --note <note>")
    else:
        print("NO CHANGE RECOMMENDED: baseline BOM remains the proposed target.")
    print(f"PLAN HTML: {out_dir / 'plan.html'}")
    return 0


def cmd_approve(args: argparse.Namespace) -> int:
    plan = load_json(args.plan)
    approved = approve_plan(plan, approved_by=args.approved_by, note=args.note or "")
    out = ensure_parent(args.out)
    if out.exists():
        raise DFMError(f"Approval output already exists; choose a fresh path: {out}")
    write_json(out, approved)
    print(f"APPROVED: planId={approved['planId']} changes={len(approved.get('changes') or [])} status={approved['status']}")
    print(f"OUT: {out}")
    return 0


def cmd_collect(args: argparse.Namespace) -> int:
    export = _collect_export(args)
    _write_raw_capture(export, Path(args.out_dir))
    return 0


def _run_verify(args: argparse.Namespace, export: dict[str, Any], out_dir: Path | None,
                *, plan: dict[str, Any] | None, for_release: bool = False) -> dict[str, Any]:
    spec = load_json(args.spec)
    verification = verify_manufacturing(
        export,
        spec,
        approved_plan=plan,
        for_release=for_release,
        cache_dir=getattr(args, "lcsc_cache", None),
        offline=bool(getattr(args, "offline", False)),
        check_stock=bool(getattr(args, "check_stock", False)),
        refresh_stock=bool(getattr(args, "refresh_stock", False)),
    )
    if out_dir is not None:
        _write_verification_bundle(verification, export, out_dir)
    return verification


def _load_approval(path: str | None) -> dict[str, Any] | None:
    if not path:
        return None
    plan = load_json(path)
    if not isinstance(plan, dict):
        raise DFMError('Expected an approved plan JSON object.')
    return plan


def cmd_verify(args: argparse.Namespace) -> int:
    export = _load_export(args.raw)
    out_dir = Path(args.out_dir)
    plan = _load_approval(args.approved_plan)
    verification = _run_verify(args, export, out_dir, plan=plan)
    _print_verification_summary(verification, report_dir=out_dir)
    return 0 if verification["verdict"] in ("PASS", "PASS_WITH_WARNINGS") else 1


def _run_package_or_release(args: argparse.Namespace, export: dict[str, Any]) -> int:
    out_dir = Path(args.out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise DFMError(f"Output directory is not empty; choose a fresh directory: {out_dir}")
    plan = _load_approval(args.approved_plan)
    verification = _run_verify(args, export, None, plan=plan, for_release=True)
    if verification["verdict"] == "FAIL":
        _write_verification_bundle(verification, export, out_dir)
        _print_verification_summary(verification, report_dir=out_dir)
        print("PACKAGE NOT CREATED: verification failed. Fix errors and rerun into a fresh directory.")
        return 1
    result = package_release(verification, export, out_dir=out_dir, approved_plan=plan)
    _print_verification_summary(verification, report_dir=out_dir, zip_path=result["zipPath"])
    print(f"PACKAGE: {result['outDir']} ({result['artifactCount']} artifacts)")
    print(f"RELEASE ZIP SHA256: {result['zipSha256']}")
    return 0


def cmd_package(args: argparse.Namespace) -> int:
    export = _load_export(args.raw)
    return _run_package_or_release(args, export)


def cmd_release(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise DFMError(f"Output directory is not empty; choose a fresh directory: {out_dir}")
    if args.raw:
        export = _load_export(args.raw)
    else:
        if not args.session:
            raise DFMError("release requires either --session <LIVE_SESSION_ID> or --raw <export.json>.")
        export = _collect_export(args)
    return _run_package_or_release(args, export)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bom_dfm.py",
        description="LCSC Basic-part substitution, feeder-change cost planning and BOM/CPL/Gerber release verification for JLCEDA Pro.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_lceda(cli: argparse.ArgumentParser, *, session_required: bool = True) -> None:
        cli.add_argument("--session", required=session_required, help="Live LCEDA-Pro invoke session ID")
        cli.add_argument("--lceda-cli", default=None, help="Path to LCEDA-Pro executable (or set LCEDA_PRO_CLI)")
        cli.add_argument("--timeout-ms", type=int, default=180000, help="invoke timeout budget in ms")

    def add_common_verify(cli: argparse.ArgumentParser) -> None:
        cli.add_argument("--spec", required=True, help="DFM/release spec JSON")
        cli.add_argument("--approved-plan", default=None, help="Approved substitution plan JSON")
        cli.add_argument("--lcsc-cache", default=None, help="Directory of cached LCSC detail JSON files")
        cli.add_argument("--offline", action="store_true", help="Never access the network")
        cli.add_argument("--check-stock", action="store_true", help="Require LCSC stock >= required build quantity")
        cli.add_argument("--refresh-stock", action="store_true", help="Bypass cache and fetch fresh LCSC stock (implies network)")

    p = sub.add_parser("queries", help="Generate candidate-search queries")
    p.add_argument("raw", help="Manufacturing export JSON (raw invoke envelope or value)")
    p.add_argument("--spec", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_queries)

    p = sub.add_parser("search", help="Search the live JLCEDA library for candidate devices")
    add_lceda(p)
    p.add_argument("--queries", required=True, help="queries JSON from `queries` subcommand")
    p.add_argument("--out", required=True)
    p.add_argument("--chunk-size", type=int, default=40, help="Queries per invoke (max 50)")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("plan", help="Build a read-only substitution + feeder cost plan")
    p.add_argument("raw", help="Manufacturing export JSON")
    p.add_argument("--spec", required=True)
    p.add_argument("--out-dir", required=True, help="Fresh directory for plan.json / plan.html / changes.csv")
    p.add_argument("--candidates", default=None, help="Candidate pool JSON/CSV")
    p.add_argument("--lcsc-cache", default=None, help="Directory of cached LCSC detail JSON files")
    p.add_argument("--offline", action="store_true", help="Never access the network; require cache/candidate metadata")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("approve", help="Record explicit human approval on an unchanged plan")
    p.add_argument("plan", help="plan.json from the plan subcommand")
    p.add_argument("--out", required=True, help="Fresh approved plan output path")
    p.add_argument("--approved-by", required=True, help="Person/role who explicitly approved the plan")
    p.add_argument("--note", default="", help="Approval note / reference")
    p.set_defaults(func=cmd_approve)

    p = sub.add_parser("collect", help="Capture the active PCB manufacturing snapshot")
    add_lceda(p)
    p.add_argument("--out-dir", required=True, help="Fresh directory for raw capture files")
    p.set_defaults(func=cmd_collect)

    p = sub.add_parser("verify", help="Verify BOM/CPL/Gerber and write reports (no package)")
    p.add_argument("raw", help="Manufacturing export JSON")
    add_common_verify(p)
    p.add_argument("--out-dir", required=True, help="Fresh directory for verification evidence")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("package", help="Verify and create a release directory + ZIP")
    p.add_argument("raw", help="Manufacturing export JSON")
    add_common_verify(p)
    p.add_argument("--out-dir", required=True, help="Fresh directory for the release")
    p.set_defaults(func=cmd_package)

    p = sub.add_parser("release", help="One-click collect/use raw + verify + package")
    p.add_argument("--raw", default=None, help="Existing manufacturing export JSON (skips live capture)")
    add_lceda(p, session_required=False)
    add_common_verify(p)
    p.add_argument("--out-dir", required=True, help="Fresh directory for the release")
    p.set_defaults(func=cmd_release)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except DFMError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("ERROR: interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
