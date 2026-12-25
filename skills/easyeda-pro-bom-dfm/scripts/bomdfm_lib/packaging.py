"""Release directory and ZIP packaging for verified BOM / CPL / Gerber data."""

from __future__ import annotations

import base64
import copy
import html
import json
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any

from .common import (
    DFMError,
    canonical_json,
    ensure_parent,
    fresh_dir,
    now_iso,
    safe_filename,
    sha256_bytes,
    sha256_file,
    sha256_json,
    unwrap_export,
    write_json,
)
from .verification import error_codes

RELEASE_README = "README_RELEASE.md"


def _write_bytes(path: Path, data: bytes) -> None:
    ensure_parent(path)
    path.write_bytes(data)


def _write_text(path: Path, text: str) -> None:
    _write_bytes(path, text.encode("utf-8"))


def _artifact_entry(root: Path, path: Path, role: str) -> dict[str, Any]:
    return {
        "path": path.relative_to(root).as_posix(),
        "role": role,
        "size": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def strip_export_transport(export: dict[str, Any]) -> dict[str, Any]:
    """Copy the export without bulky base64 payloads, retaining size/hash metadata."""
    snap = copy.deepcopy(export)
    for key in ("nativeBom", "nativeCpl", "gerber"):
        payload = snap.get(key)
        if isinstance(payload, dict):
            encoded = payload.pop("base64", "")
            if isinstance(encoded, str) and encoded:
                try:
                    raw = base64.b64decode(encoded)
                    payload["sha256"] = sha256_bytes(raw)
                    payload["size"] = len(raw)
                except Exception:  # noqa: BLE001
                    payload["sha256"] = None
            payload["transportPayloadRemoved"] = True
    return snap


def _release_readme(
    verification: dict[str, Any],
    manifest: dict[str, Any],
    *,
    package_name: str,
) -> str:
    esc = html.escape
    s = verification.get("summary") or {}
    checks = verification.get("checks") or {}
    approved = checks.get("approvedPlan") or {}
    stock = checks.get("stock") or {}
    currency = esc(str(s.get("currency") or ""))
    warnings = verification.get("warnings") or []

    def row(label: str, value: Any) -> str:
        return f"| {esc(label)} | {esc(str(value))} |"

    lines = [
        f"# Manufacturing Release — {esc(str(s.get('revision') or 'Unversioned'))}",
        "",
        f"- Package: `{esc(package_name)}`",
        f"- Generated: {esc(str(manifest.get('generatedAt')))}",
        f"- Verdict: **{esc(str(verification.get('verdict')))}**",
        f"- Build quantity: **{esc(str(s.get('buildQuantity')))}** board(s); BOM quantities are per board, stock/order quantities are for this build quantity.",
        "",
        "## Gate summary",
        "",
        "| Gate | Result |",
        "| :--- | :--- |",
        row("PCB DRC passed", s.get("drcPassed")),
        row("Ratlines zero", s.get("ratlinesZero")),
        row("BOM rows / designators / unique LCSC", f"{s.get('bomRows')} / {s.get('bomRefs')} / {s.get('bomUniqueLcsc')}"),
        row("SMT parts / THT parts", f"{s.get('smtRefs')} / {s.get('thtRefs')}"),
        row("CPL rows / expected", f"{s.get('cplRows')} / {s.get('cplExpected')}"),
        row("Gerber files", s.get("gerberFiles")),
        row("Stock gate", stock.get("status") or s.get("stockStatus")),
        row("Approved substitution plan checked / passed", f"{approved.get('checked')} / {approved.get('passed')}"),
        row("Errors / warnings", f"{s.get('errors')} / {s.get('warnings')}"),
        "",
        "## Files",
        "",
        "- `bom/BOM.csv` — canonical assembly BOM for JLCEDA/JLCPCB-style SMT ordering (UTF-8, columns: Comment, Designator, Footprint, Quantity, LCSC Part #, Manufacturer Part #).",
        "- `bom/BOM_full.csv` — all assembled references with mount type and side.",
        "- `bom/BOM_native.csv` — untouched official native BOM export (encoding may be UTF-16 as produced by JLCEDA Pro).",
        "- `placement/CPL.csv` — canonical pick-and-place file in millimetres (Designator, Mid X, Mid Y, Layer, Rotation).",
        "- `placement/CPL_extended.csv` — placement rows joined with comment, footprint and LCSC code.",
        "- `placement/CPL_native.csv` — untouched official native CPL export.",
        "- `gerber/` — untouched official Gerber/drill/flying-probe ZIP from the same PCB snapshot.",
        "- `approval/approved_plan.json` — approved substitution plan and approval record, when supplied.",
        "- `verification/verification.json` and `verification_report.html` — machine-readable and human-readable evidence.",
        "- `raw/export_snapshot.json` — PCB component/DRC snapshot with base64 transport payloads removed.",
        "- `MANIFEST.json`, `SHA256SUMS` — artifact hashes and gate summary.",
        "",
        "## Integrity check",
        "",
        "```bash",
        "shasum -a 256 -c SHA256SUMS      # macOS",
        "sha256sum -c SHA256SUMS          # Linux",
        "```",
        "",
        "## Warnings to review",
        "",
    ]
    if warnings:
        for w in warnings:
            lines.append(f"- `{esc(str(w.get('code')))}` {esc(str(w.get('message')))}")
    else:
        lines.append("- None.")
    lines.extend(
        [
            "",
            "## Ordering notes",
            "",
            "- The BOM is per single board. Multiply quantities by the build quantity and safety stock for purchasing; the manifest records the build quantity used for gates.",
            "- LCSC stock is a snapshot only. If the stock gate is `skipped`, re-check stock before ordering; if it is `passed`, re-check at order time for changes.",
            "- Confirm JLCPCB/JLCEDA Pro's live DFM/order preview before payment. These gates verify package completeness and BOM/CPL/Gerber consistency; they are not a fabrication CAM sign-off.",
            "- Do not edit files inside a released package. Make changes in the EDA project, regenerate a fresh revision/release, and keep old packages immutable.",
            "",
        ]
    )
    return "\n".join(lines)


def package_release(
    verification: dict[str, Any],
    export: dict[str, Any],
    *,
    out_dir: str | Path,
    approved_plan: dict[str, Any] | None = None,
    package_name: str | None = None,
) -> dict[str, Any]:
    """Verify-gated release packaging. Refuses to package a failed verification."""
    if verification.get("verdict") not in ("PASS", "PASS_WITH_WARNINGS"):
        raise DFMError(
            f"Cannot package a failed verification ({verification.get('verdict')}): "
            + ", ".join(error_codes(verification)[:8])
        )
    if verification.get('forRelease') is not True:
        raise DFMError('Run release verification before packaging.')
    artifacts = verification.get('artifacts')
    if not artifacts or verification.get('artifactsSha256') != sha256_json(artifacts):
        raise DFMError('Missing or changed verified artifacts.')
    s = verification.get("summary") or {}
    export = unwrap_export(export)
    if verification.get('exportSha256') != sha256_json(export):
        raise DFMError('Release snapshot differs from verified export.')
    if verification.get('approvedPlanSha256') != (sha256_json(approved_plan) if approved_plan is not None else None):
        raise DFMError('Release approval differs from verified plan.')
    revision = safe_filename(str(s.get("revision") or ""), "unversioned")
    identity = verification.get("identity") or {}
    if s.get("drcPassed") is not True or s.get("ratlinesZero") is not True:
        raise DFMError("Release requires clean DRC and proven zero ratlines.")
    if not all((identity.get("actual") or {}).get(k, '').strip() for k in ("projectUuid", "boardUuid", "pcbUuid")):
        raise DFMError("Release requires project, board and PCB identity.")
    board_name = safe_filename(
        str(identity.get("boardName") or identity.get("pcbName") or "board"),
        "board",
    )
    base_name = package_name or f"{board_name}_{revision}"
    zip_path = Path(out_dir).parent / f"{base_name}_release.zip"
    if zip_path.exists():
        raise DFMError(f"Release archive already exists; choose a fresh revision or parent directory: {zip_path}")
    root = fresh_dir(out_dir, label="Release directory")
    written: list[dict[str, Any]] = []

    def emit(rel: str, data: bytes | str, role: str) -> Path:
        path = root / rel
        _write_bytes(path, data.encode("utf-8") if isinstance(data, str) else data)
        written.append(_artifact_entry(root, path, role))
        return path

    emit("bom/BOM.csv", artifacts.get("canonicalBomCsv") or "", "canonical-bom")
    emit("bom/BOM_full.csv", artifacts.get("fullBomCsv") or "", "full-bom")
    nb = artifacts.get("nativeBomBase64")
    if nb:
        emit("bom/BOM_native.csv", base64.b64decode(nb), "native-bom-raw")
    emit("placement/CPL.csv", artifacts.get("canonicalCplCsv") or "", "canonical-cpl")
    emit("placement/CPL_extended.csv", artifacts.get("extendedCplCsv") or "", "extended-cpl")
    nc = artifacts.get("nativeCplBase64")
    if nc:
        emit("placement/CPL_native.csv", base64.b64decode(nc), "native-cpl-raw")
    gb = artifacts.get("gerberBase64")
    if not gb:
        raise DFMError("Verification result has no Gerber payload to package.")
    gerber_name = f"{board_name}_{revision}_gerber.zip"
    emit(f"gerber/{gerber_name}", base64.b64decode(gb), "gerber-zip")

    if approved_plan is not None:
        emit("approval/approved_plan.json", json.dumps(approved_plan, ensure_ascii=False, indent=2) + "\n", "approved-substitution-plan")

    snap = strip_export_transport(export)
    emit("raw/export_snapshot.json", json.dumps(snap, ensure_ascii=False, indent=2) + "\n", "export-snapshot")

    verification_doc = copy.deepcopy(verification)
    verification_doc.pop("artifacts", None)
    emit("verification/verification.json", json.dumps(verification_doc, ensure_ascii=False, indent=2) + "\n", "verification-json")
    from .verification import render_verification_html

    emit("verification/verification_report.html", render_verification_html(verification), "verification-report")

    toolchain = {
        "generator": "easyeda-pro-bom-dfm",
        "python": sys.version.split()[0],
        "manifestSchemaVersion": 1,
    }
    plan_info = (verification.get("checks") or {}).get("approvedPlan") or {}
    manifest: dict[str, Any] = {
        "schemaVersion": 1,
        "kind": "bom-dfm-release-manifest",
        "generatedAt": now_iso(),
        "release": {
            "revision": s.get("revision") or "",
            "buildQuantity": s.get("buildQuantity"),
            "currency": s.get("currency") or "",
            "packageName": base_name,
        },
        "identity": {
            "projectUuid": (identity.get("actual") or {}).get("projectUuid") or "",
            "boardUuid": (identity.get("actual") or {}).get("boardUuid") or "",
            "pcbUuid": (identity.get("actual") or {}).get("pcbUuid") or "",
            "projectTitle": identity.get("projectTitle") or "",
            "boardName": identity.get("boardName") or "",
            "pcbName": identity.get("pcbName") or "",
            "exportedAt": identity.get("exportedAt") or "",
        },
        "verdict": verification.get("verdict"),
        "summary": s,
        "gates": {
            "drcPassed": s.get("drcPassed"),
            "ratlinesZero": s.get("ratlinesZero"),
            "stockStatus": s.get("stockStatus"),
            "approvedPlanChecked": plan_info.get("checked"),
            "approvedPlanPassed": plan_info.get("passed"),
            "approvedPlanId": plan_info.get("planId"),
            "approvedPlanApproval": plan_info.get("approval"),
        },
        "warnings": verification.get("warnings") or [],
        "errors": verification.get("errors") or [],
        "specSha256": sha256_json(verification.get("spec") or {}),
        'exportSha256': verification['exportSha256'],
        "approvedPlanSha256": sha256_json(approved_plan) if approved_plan is not None else None,
        "artifactCount": 0,
        "artifacts": [],
        "toolchain": toolchain,
        "notes": [
            "BOM quantities are per single board; buildQuantity is recorded for stock/order scaling.",
            "Native raw BOM/CPL files retain their official encoding (commonly UTF-16 for CSV exports).",
            "This package is immutable evidence for one revision; regenerate into a fresh directory after any change.",
        ],
    }
    readme = _release_readme(verification, manifest, package_name=base_name)
    emit(RELEASE_README, readme, "readme")
    # Add README hash to artifacts before the manifest's list is finalized.
    manifest["artifacts"] = sorted(written, key=lambda a: a["path"])
    manifest["artifactCount"] = len(written)
    manifest_path = root / "MANIFEST.json"
    write_json(manifest_path, manifest)
    written_with_manifest = written + [_artifact_entry(root, manifest_path, "manifest")]

    sums_path = root / "SHA256SUMS"
    sums_lines = []
    for path in sorted([p for p in root.rglob("*") if p.is_file() and p.name != "SHA256SUMS"], key=lambda p: p.relative_to(root).as_posix()):
        sums_lines.append(f"{sha256_file(path)}  {path.relative_to(root).as_posix()}")
    _write_text(sums_path, "\n".join(sums_lines) + "\n")

    # Deterministic ZIP next to the release directory; never overwrite an existing archive.
    fixed_time = (2020, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(zip_path, "x", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted([p for p in root.rglob("*") if p.is_file()], key=lambda p: p.relative_to(root).as_posix()):
            info = zipfile.ZipInfo(path.relative_to(root).as_posix(), date_time=fixed_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, path.read_bytes())
    return {
        "outDir": str(root),
        "zipPath": str(zip_path),
        "zipSha256": sha256_file(zip_path),
        "manifest": str(manifest_path),
        "sha256Sums": str(sums_path),
        "artifactCount": manifest["artifactCount"],
        "verdict": verification.get("verdict"),
    }
