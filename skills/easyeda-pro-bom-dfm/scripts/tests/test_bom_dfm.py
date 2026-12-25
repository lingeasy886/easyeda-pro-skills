"""Unit and integration tests for easyeda-pro-bom-dfm (synthetic, project-agnostic fixtures)."""

from __future__ import annotations

import base64
import copy
import csv
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from bomdfm_lib import costing, lcsc, planning, units, verification  # noqa: E402
from bomdfm_lib.common import DFMError, run_lceda, sha256_file, sha256_json, write_json  # noqa: E402
from bomdfm_lib.packaging import package_release  # noqa: E402

CLI = SCRIPTS / "bom_dfm.py"


# ---------------------------------------------------------------------------
# Synthetic fixture builders
# ---------------------------------------------------------------------------


def gerber_drawing(x0: int = 0, y0: int = 0, x1: int = 10_000_000, y1: int = 10_000_000) -> str:
    return (
        "G04 synthetic test layer*\n"
        "%FSLAX46Y46*%\n"
        "%MOMM*%\n"
        "%ADD10C,0.100*%\n"
        "%ADD11C,0.200*%\n"
        "D10*\n"
        "G01*\n"
        f"X{x0}Y{y0}D02*\n"
        f"X{x1}Y{y0}D01*\n"
        f"X{x1}Y{y1}D01*\n"
        f"X{x0}Y{y1}D01*\n"
        f"X{x0}Y{y0}D01*\n"
        "M02*\n"
    )


def excellon_drill() -> str:
    return (
        "M48\n"
        ";FILE_FORMAT=3:3\n"
        "METRIC,TZ\n"
        "T1C0.300\n"
        "%\n"
        "T1\n"
        "X001000Y001000\n"
        "X005000Y005000\n"
        "M30\n"
    )


def make_gerber_zip(overrides: dict[str, bytes | None] | None = None) -> bytes:
    members: dict[str, bytes | None] = {
        "Gerber_TopLayer.GTL": gerber_drawing().encode(),
        "Gerber_BottomLayer.GBL": gerber_drawing().encode(),
        "Gerber_InnerLayer1.G1": None,
        "Gerber_TopSolderMaskLayer.GTS": gerber_drawing().encode(),
        "Gerber_BottomSolderMaskLayer.GBS": gerber_drawing().encode(),
        "Gerber_TopSilkscreenLayer.GTO": gerber_drawing().encode(),
        "Gerber_BottomSilkscreenLayer.GBO": gerber_drawing().encode(),
        "Gerber_TopPasteMaskLayer.GTP": gerber_drawing().encode(),
        "Gerber_BottomPasteMaskLayer.GBP": gerber_drawing().encode(),
        "Gerber_BoardOutlineLayer.GKO": gerber_drawing().encode(),
        "Drill_PTH_Through.DRL": excellon_drill().encode(),
        "FlyingProbeTesting.json": b'{"nets":[]}',
    }
    if overrides:
        members.update(overrides)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            if data is not None:
                zf.writestr(name, data)
    return buf.getvalue()


def make_comp(
    ref: str,
    lcsc_code: str,
    value: str,
    footprint: str,
    x: float,
    y: float,
    rotation: float = 0.0,
    *,
    layer: str = "top",
    mount: str = "SMT",
    add_into_bom: bool = True,
    manufacturer: str = "TESTMFR",
    manufacturer_part: str | None = None,
) -> dict:
    return {
        "ref": ref,
        "name": value,
        "footprint": footprint,
        "layerId": 1 if layer == "top" else 2,
        "layer": layer,
        "xMm": x,
        "yMm": y,
        "rotation": rotation,
        "supplier": "LCSC",
        "supplierId": lcsc_code,
        "manufacturer": manufacturer,
        "manufacturerId": manufacturer_part if manufacturer_part is not None else f"MPN-{ref}",
        "addIntoBom": add_into_bom,
        "mountType": mount,
        "padCount": 2,
        "holePadCount": 2 if mount == "THT" else 0,
        "smdPadCount": 0 if mount == "THT" else 2,
        "pads": [{"hole": 1 if mount == "THT" else 0} for _ in range(2)],
        "uniqueId": f"uid-{ref}",
    }


def make_native_bom(components: list[dict]) -> bytes:
    groups: dict[tuple, list[str]] = {}
    for c in components:
        if not c["addIntoBom"]:
            continue
        key = (c["name"], c["footprint"], c["supplierId"], c["manufacturerId"])
        groups.setdefault(key, []).append(c["ref"])
    lines = ["Comment\tDesignator\tFootprint\tQuantity\tLCSC Part #\tManufacturer Part #"]
    for (name, fp, code, mpn), refs in groups.items():
        lines.append(f"{name}\t{','.join(sorted(refs))}\t{fp}\t{len(refs)}\t{code}\t{mpn}")
    return ("\n".join(lines) + "\n").encode("utf-16")


def make_native_cpl(components: list[dict], cpl_components: list[dict] | None = None) -> bytes:
    lines = ["Designator\tMid X\tMid Y\tLayer\tRotation\tVal\tPackage"]
    for c in cpl_components if cpl_components is not None else components:
        if c.get("mountType") == "THT":
            continue
        layer = "Top" if c["layer"] == "top" else "Bottom"
        lines.append(f"{c['ref']}\t{c['xMm']:.4f}\t{c['yMm']:.4f}\t{layer}\t{c['rotation']:.3f}\t{c['name']}\t{c['footprint']}")
    return ("\n".join(lines) + "\n").encode("utf-16")


def make_export(
    components: list[dict] | None = None,
    *,
    gerber_overrides: dict[str, bytes | None] | None = None,
    bom_bytes: bytes | None = None,
    cpl_bytes: bytes | None = None,
    drc_passed: bool = True,
    ratlines_zero: bool = True,
    envelope: bool = False,
) -> dict:
    if components is None:
        components = [
            make_comp("R1", "C9000001", "10kΩ", "R0402", 2.0, 2.0, 0.0),
            make_comp("C1", "C9000002", "100nF", "C0402", 3.0, 3.0, 90.0),
            make_comp("U1", "C9000003", "TEST-IC", "QFN-16", 5.0, 5.0, 270.0),
        ]
    gerber = make_gerber_zip(gerber_overrides)
    if bom_bytes is None:
        bom_bytes = make_native_bom(components)
    if cpl_bytes is None:
        cpl_bytes = make_native_cpl(components)
    value = {
        "schemaVersion": 1,
        "exportedAt": "2026-01-01T00:00:00Z",
        "source": "easyeda-pro-cli",
        "project": {"uuid": "PROJECT-TEST", "title": "Synthetic Test Project"},
        "board": {"uuid": "BOARD-TEST", "name": "Synthetic Board", "schematicUuid": "SCH-TEST", "pcbUuid": "PCB-TEST"},
        "pcb": {"uuid": "PCB-TEST", "parentProjectUuid": "PROJECT-TEST", "name": "Synthetic PCB"},
        "ruleConfiguration": "Synthetic Rules",
        "electricalChecks": {
            "drcPassed": drc_passed,
            "drc": {"state": "passed" if drc_passed else "failed", "failedItems": 0 if drc_passed else 1, "totalCount": 0 if drc_passed else 1, "violations": [] if drc_passed else [{"message": "synthetic"}]},
            "ratlines": {"calculation": "active", "count": 0 if ratlines_zero else 2, "hasMore": False, "sample": [], "zero": ratlines_zero},
        },
        "stackup": {
            "unit": "mm",
            "totalThickness": 1.6,
            "layers": [
                {"layerId": 1, "layerName": "Top Layer", "layerType": "signal", "kind": "copper", "material": "Copper", "thickness": 0.035, "permittivity": 0, "lossTangent": 0, "isKeepIsland": False, "zIndex": 1},
                {"layerId": 2, "layerName": "Bottom Layer", "layerType": "signal", "kind": "copper", "material": "Copper", "thickness": 0.035, "permittivity": 0, "lossTangent": 0, "isKeepIsland": False, "zIndex": 2},
            ],
        },
        "drillEvidence": {"viaCount": 0, "standaloneHolePadCount": 0},
        "components": components,
        "nativeBom": {"ok": True, "name": "BOM.csv", "size": len(bom_bytes), "base64": base64.b64encode(bom_bytes).decode()},
        "nativeCpl": {"ok": True, "name": "CPL.csv", "size": len(cpl_bytes), "base64": base64.b64encode(cpl_bytes).decode()},
        "gerber": {"ok": True, "name": "Gerber.zip", "size": len(gerber), "base64": base64.b64encode(gerber).decode()},
        "exportErrors": [],
    }
    return {"ok": True, "value": value} if envelope else value


def make_spec(**overrides) -> dict:
    spec = {
        "schemaVersion": 1,
        "revision": "A",
        "buildQuantity": 100,
        "currency": "USD",
        "identity": {"projectUuid": "PROJECT-TEST", "boardUuid": "BOARD-TEST", "pcbUuid": "PCB-TEST"},
        "costModel": {
            "feederLoadCost": 3.0,
            "feederUnloadCost": 1.0,
            "extendedPartFee": 3.0,
            "reelSetupCost": 0.0,
            "safetyStockPct": 10.0,
            "minStockBuffer": 0,
            "purchaseMode": "min_buy",
            "stockRequired": True,
            "lineState": [],
        },
        "checks": {
            "coordinateToleranceMm": 0.02,
            "rotationStrict": False,
            "placementMarginMm": 2.0,
            "gerberMaxCoordinateMarginMm": 2.0,
        },
    }
    spec.update(overrides)
    return spec


def lcsc_record(
    code: str,
    *,
    basic: bool,
    price: float,
    stock: int = 1_000_000,
    package: str = "0402",
    category: str = "Chip Resistor - Surface Mount",
    main: dict | None = None,
    model: str = "SYNTH-MODEL",
    min_buy: int = 100,
    min_packet: int = 5000,
    currency: str = "USD",
) -> dict:
    main = main or {"Resistance": "10kΩ", "Tolerance": "±1%", "Power(Watts)": "100mW"}
    params = {units.normalize_key(k): v for k, v in main.items()}
    attributes = dict(params)
    attributes["package"] = package
    attributes["category"] = category
    return {
        "status": "ok",
        "lcsc": code,
        "productModel": model,
        "title": model,
        "brand": "SYNTH",
        "category": category,
        "package": package,
        "unit": "Piece",
        "smtLabel": "BASE" if basic else "EXPAND",
        "basic": basic,
        "stockNumber": stock,
        "minBuyNumber": min_buy,
        "minPacketNumber": min_packet,
        "priceBreaks": [
            {"quantity": min_buy, "price": price, "currency": currency},
            {"quantity": max(min_buy * 10, min_packet), "price": round(price * 0.8, 6), "currency": currency},
        ],
        "currency": currency,
        "params": params,
        "paramList": [{"name": k, "nameZh": "", "value": v, "isMain": True} for k, v in main.items()],
        "attributes": attributes,
        "pdfUrl": "https://example.invalid/datasheet.pdf",
        "fetchedAt": "2026-01-01T00:00:00Z",
        "source": "lcsc_api",
    }


class TempDirCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _write_json(self, name: str, obj: dict) -> Path:
        p = self.tmp / name
        write_json(p, obj)
        return p

    write_json = _write_json


# ---------------------------------------------------------------------------
# Units / cost primitives
# ---------------------------------------------------------------------------


class CliEncodingTests(unittest.TestCase):
    @patch('subprocess.run')
    def test_utf8_pipe(self, run):
        for encoding in ('utf-8', 'utf-8-sig'):
            data = '{"ok":true,"value":"电源层"}'.encode(encoding)
            run.return_value = subprocess.CompletedProcess([], 0, data, b'')
            self.assertEqual(run_lceda('cli', 'session', __file__), '电源层')
        run.return_value = subprocess.CompletedProcess([], 0, b'\xff', b'')
        with self.assertRaisesRegex(DFMError, 'UTF-8'):
            run_lceda('cli', 'session', __file__)


class UnitsTests(unittest.TestCase):
    def test_si_quantities_and_comparisons(self) -> None:
        self.assertEqual(units.parse_quantity("10kΩ"), (10000.0, "ohm"))
        self.assertEqual(units.parse_quantity("4R7"), (4.7, "ohm"))
        q = units.parse_quantity("100nF")
        self.assertEqual(q[1], "F")
        self.assertAlmostEqual(q[0], 1e-7)
        self.assertAlmostEqual(units.parse_quantity("100mW")[0], 0.1)
        self.assertAlmostEqual(units.parse_quantity("±1%")[0], 0.01)
        self.assertEqual(units.parse_quantity("±100ppm/℃"), None)
        self.assertTrue(units.scalar_equal("100nF", "0.1uF"))
        self.assertTrue(units.scalar_equal("10k", "10kΩ"))
        self.assertEqual(units.normalize_key("Power(Watts)"), "power")
        self.assertTrue(units.scalar_compare("50V", "gte", "16V"))
        self.assertFalse(units.scalar_compare("10V", "gte", "16V"))
        self.assertIsNone(units.scalar_compare("X7R", "gte", "X5R"))
        self.assertTrue(units.scalar_compare("X7R", "eq", "x7r"))
        ok, _ = units.evaluate_constraint(False, None, {"eq": "10k"})
        self.assertFalse(ok)

    def test_cost_quantity_rounding(self) -> None:
        meta = {"priceBreaks": [{"quantity": 100, "price": 0.02, "currency": "USD"}, {"quantity": 5000, "price": 0.01, "currency": "USD"}], "minBuyNumber": 100, "minPacketNumber": 5000, "currency": "USD"}
        cm = costing.normalize_cost_model({"safetyStockPct": 10, "minStockBuffer": 0, "purchaseMode": "min_buy"})
        q = costing.quote_purchase(meta, 1000, cm)
        self.assertEqual(q["requiredQty"], 1100)
        self.assertEqual(q["purchaseQty"], 1100)
        self.assertAlmostEqual(q["netCost"], 22.0)
        cm_pack = costing.normalize_cost_model({"safetyStockPct": 10, "purchaseMode": "full_pack"})
        q2 = costing.quote_purchase(meta, 1000, cm_pack)
        self.assertEqual(q2["purchaseQty"], 5000)
        self.assertAlmostEqual(q2["netCost"], 50.0)


# ---------------------------------------------------------------------------
# Planning / approval
# ---------------------------------------------------------------------------


class PlanningTests(TempDirCase):
    def _setup_cache(self) -> tuple[Path, dict]:
        cache = self.tmp / "lcsc_cache"
        records = {
            # Baseline parts: all Extended, so feeder/extended fees matter.
            "C9000001": lcsc_record("C9000001", basic=False, price=0.02, model="OLD-R10K"),
            "C9000002": lcsc_record(
                "C9000002", basic=False, price=0.03, package="0402", category="Ceramic Capacitors",
                main={"Capacitance": "100nF", "Voltage Rating": "16V", "Tolerance": "±10%", "Temperature Coefficient": "X5R"},
                model="OLD-C100N",
            ),
            "C9000003": lcsc_record(
                "C9000003", basic=False, price=0.50, package="QFN-16", category="Microcontrollers",
                main={"Type": "MCU"}, model="OLD-MCU",
            ),
            "C9000005": lcsc_record("C9000005", basic=False, price=0.02, package="0402", model="OLD-R1K", main={"Resistance": "1kΩ", "Tolerance": "±1%", "Power(Watts)": "100mW"}),
            # Eligible substitutes.
            "C9000101": lcsc_record("C9000101", basic=True, price=0.01, model="BASIC-R10K"),
            "C9000102": lcsc_record(
                "C9000102", basic=True, price=0.015, package="0402", category="Ceramic Capacitors",
                main={"Capacitance": "100nF", "Voltage Rating": "50V", "Tolerance": "±10%", "Temperature Coefficient": "X7R"},
                model="BASIC-C100N",
            ),
            # Rejected: voltage too low for the explicit requirement.
            "C9000103": lcsc_record(
                "C9000103", basic=True, price=0.005, package="0402", category="Ceramic Capacitors",
                main={"Capacitance": "100nF", "Voltage Rating": "10V", "Tolerance": "±10%", "Temperature Coefficient": "X5R"},
                model="LOWV-C100N",
            ),
            # Rejected: cheaper Basic resistor for a locked reference.
            "C9000106": lcsc_record("C9000106", basic=True, price=0.005, model="BASIC-R1K", main={"Resistance": "1kΩ", "Tolerance": "±1%", "Power(Watts)": "100mW"}),
        }
        for code, rec in records.items():
            write_json(cache / f"{code}.json", rec)
        components = [
            make_comp("R1", "C9000001", "10kΩ", "R0402", 2.0, 2.0, 0.0),
            make_comp("R2", "C9000005", "1kΩ", "R0402", 4.0, 2.0, 0.0),
            make_comp("C1", "C9000002", "100nF", "C0402", 3.0, 3.0, 0.0),
            make_comp("U1", "C9000003", "TEST-IC", "QFN-16", 5.0, 5.0, 0.0),
        ]
        candidates = {
            "candidates": [
                {"lcsc": "C9000101", "value": "10kΩ", "jlcDeviceUuid": "dev-r10k-basic", "jlcFootprint": "R0402", "title": "Basic 10k 0402"},
                {"lcsc": "C9000102", "value": "100nF", "jlcDeviceUuid": "dev-c100n-basic", "jlcFootprint": "C0402", "title": "Basic 100nF 50V 0402"},
                {"lcsc": "C9000103", "value": "100nF", "jlcDeviceUuid": "dev-c100n-lowv", "jlcFootprint": "C0402", "title": "Basic 100nF 10V 0402"},
                {"lcsc": "C9000106", "value": "1kΩ", "jlcDeviceUuid": "dev-r1k-basic", "jlcFootprint": "R0402", "title": "Basic 1k 0402"},
            ]
        }
        spec = make_spec(
            locks=[{"refs": ["R2"], "reason": "Keep the existing resistor network approved."}],
            requirements=[
                {
                    "id": "CAP-100N",
                    "match": {"refs": ["C1"]},
                    "constraints": {
                        "category": {"eq": "Ceramic Capacitors"},
                        "capacitance": {"eq": "100nF"},
                        "voltage rating": {"gte": "16V"},
                        "tolerance": {"lte": "10%"},
                        "package": {"eq": "0402"},
                    },
                }
            ],
        )
        return cache, {"export": make_export(components), "candidates": candidates, "spec": spec}

    def test_plan_basic_substitution_and_locks(self) -> None:
        cache, inputs = self._setup_cache()
        plan = planning.build_plan(inputs["export"], inputs["spec"], candidates_path=self._write_json("cand.json", inputs["candidates"]), cache_dir=cache, offline=True)
        self.assertEqual(plan["status"], "PROPOSED_AWAITING_APPROVAL")
        self.assertEqual(len(plan["changes"]), 2)
        changed_refs = {tuple(ch["refs"]): ch for ch in plan["changes"]}
        self.assertEqual(changed_refs[("R1",)]["to"]["lcsc"], "C9000101")
        self.assertEqual(changed_refs[("C1",)]["to"]["lcsc"], "C9000102")
        self.assertTrue(changed_refs[("R1",)]["to"]["basic"])
        self.assertEqual(changed_refs[("C1",)]["to"]["basic"], True)
        # R2 is locked and U1 has no compatible candidate.
        self.assertNotIn(("R2",), changed_refs)
        self.assertNotIn(("U1",), changed_refs)
        self.assertEqual(plan["targetSignature"]["R2"]["lcsc"], "C9000005")
        self.assertEqual(plan["baseline"]["uniqueParts"], 4)
        self.assertEqual(plan["optimized"]["uniqueParts"], 4)
        self.assertEqual(plan["baseline"]["extendedParts"], 4)
        self.assertEqual(plan["optimized"]["extendedParts"], 2)
        self.assertEqual(plan["optimized"]["feederPositions"], 4)
        # Required qty per part is 100 * 1.10 = 110 units at the first price ladder.
        # Baseline purchase: 110 * (0.02 + 0.03 + 0.50 + 0.02) = 62.70.
        # Optimized purchase: 110 * (0.01 + 0.015 + 0.50 + 0.02) = 59.95.
        # Extended-part fees: 2 fewer unique Extended parts * 3 = 6.00 saved.
        self.assertAlmostEqual(plan["baseline"]["purchaseCost"], 62.70, places=6)
        self.assertAlmostEqual(plan["optimized"]["purchaseCost"], 59.95, places=6)
        self.assertAlmostEqual(plan["baseline"]["extendedPartFee"], 12.0, places=6)
        self.assertAlmostEqual(plan["optimized"]["extendedPartFee"], 6.0, places=6)
        self.assertAlmostEqual(plan["savings"]["totalCost"], 8.75, places=6)
        # Low-voltage capacitor candidate must be rejected by constraints.
        cap_group = next(g for g in plan["groups"] if "C1" in g["refs"])
        rejected = {r["lcsc"]: r["reasons"] for r in cap_group["rejectedCandidates"]}
        self.assertIn("C9000103", rejected)
        self.assertTrue(any("constraint_failed" in reason for reason in rejected["C9000103"]))
        # Locked group has no substitutes.
        r2_group = next(g for g in plan["groups"] if "R2" in g["refs"])
        self.assertTrue(r2_group["locked"])
        self.assertEqual(len(r2_group["options"]), 1)
        # HTML and CSV are generated and include key facts.
        html = planning.render_plan_html(plan)
        self.assertIn("Awaiting explicit human approval", html)
        self.assertIn("C9000101", html)
        csv_text = planning.changes_csv_text(plan)
        self.assertIn("C9000101", csv_text)
        # Plan is deterministic for the same inputs/signatures.
        plan2 = planning.build_plan(inputs["export"], inputs["spec"], candidates_path=self._write_json("cand2.json", inputs["candidates"]), cache_dir=cache, offline=True)
        self.assertEqual(plan["planId"], plan2["planId"])

    def test_line_state_feeder_change_cost(self) -> None:
        cache, inputs = self._setup_cache()
        spec = copy.deepcopy(inputs["spec"])
        spec["costModel"]["lineState"] = [
            {"lcsc": "C9000001", "side": "top"},
            {"lcsc": "C9000002", "side": "top"},
        ]
        plan = planning.build_plan(inputs["export"], spec, candidates_path=self._write_json("cand3.json", inputs["candidates"]), cache_dir=cache, offline=True)
        # Baseline: old R1/C1 are loaded (no load fee); U1/R2 each pay 3. Total feeder load 6, unload 0.
        self.assertAlmostEqual(plan["baseline"]["feederLoadCost"], 6.0, places=6)
        self.assertAlmostEqual(plan["baseline"]["feederUnloadCost"], 0.0, places=6)
        # Optimized: new R1/C1 need 2 new feeder slots (+6), old loaded slots unload (+2).
        self.assertAlmostEqual(plan["optimized"]["feederLoadCost"], 12.0, places=6)
        self.assertAlmostEqual(plan["optimized"]["feederUnloadCost"], 2.0, places=6)
        # Net: purchase 2.75 + extended fees 6.00 - extra load 6.00 - unload 2.00 = 0.75.
        self.assertAlmostEqual(plan["savings"]["totalCost"], 0.75, places=6)

    def test_large_component_uses_bounded_solver(self) -> None:
        # Force beam search with multiple options but keep the exact limit tiny.
        cache, inputs = self._setup_cache()
        spec = copy.deepcopy(inputs["spec"])
        spec["solver"] = {"exactEnumerationLimit": 1, "beamWidth": 10}
        plan = planning.build_plan(inputs["export"], spec, candidates_path=self._write_json("cand4.json", inputs["candidates"]), cache_dir=cache, offline=True)
        self.assertIn("heuristic", plan["solver"]["components"][0]["method"])
        self.assertTrue(len(plan["changes"]) >= 1)

    def test_approval_and_tamper_detection(self) -> None:
        cache, inputs = self._setup_cache()
        plan = planning.build_plan(inputs["export"], inputs["spec"], candidates_path=self._write_json("cand5.json", inputs["candidates"]), cache_dir=cache, offline=True)
        with self.assertRaises(Exception):
            planning.verify_plan_integrity(plan, require_approval=True)
        approved = planning.approve_plan(plan, approved_by="Engineer A", note="Reviewed constraints and stock.")
        self.assertEqual(approved["status"], "APPROVED_FOR_EXECUTION")
        planning.verify_plan_integrity(approved, require_approval=True)
        tampered = copy.deepcopy(approved)
        tampered["targetSignature"]["R1"]["lcsc"] = "C9000106"
        with self.assertRaises(Exception):
            planning.verify_plan_integrity(tampered, require_approval=True)
        tampered2 = copy.deepcopy(approved)
        tampered2["changes"][0]["to"]["lcsc"] = "C9000106"
        with self.assertRaises(Exception):
            planning.verify_plan_integrity(tampered2, require_approval=True)
        with self.assertRaises(Exception):
            planning.approve_plan(plan, approved_by="")

    def test_queries_and_plan_validate_baseline_before_lookup(self):
        for field, value, text in [('footprint', '', 'footprint is empty'), ('name', 'other', 'conflicting'),
                                   ('footprint', 'other', 'conflicting'), ('supplierId', '', 'valid LCSC')]:
            raw = make_export()
            raw['components'].append(dict(raw['components'][0], ref='R2', **{field: value}))
            with self.assertRaisesRegex(DFMError, text):
                planning.generate_queries(raw, make_spec())
            with self.assertRaisesRegex(DFMError, text):
                planning.build_plan(raw, make_spec(), offline=True)

    def test_plan_scope_and_approval_evidence(self):
        cache, inputs = self._setup_cache()
        opts = dict(candidates_path=self._write_json('candidates.json', inputs['candidates']), cache_dir=cache, offline=True)
        plan = planning.build_plan(inputs['export'], inputs['spec'], **opts)
        for key in ('projectUuid', 'boardUuid', 'pcbUuid'):
            moved = dict(plan, identity={**plan['identity'], key: 'other'})
            with self.assertRaises(DFMError):
                planning.approve_plan(moved, approved_by='Reviewer')
            with self.assertRaises(DFMError):
                planning.build_plan(inputs['export'], dict(inputs['spec'], identity={key: 'other'}), **opts)
        for patch in [dict(revision=' '), dict(identity={}), dict(buildQuantity=0)]:
            incomplete = dict(plan, **patch)
            incomplete['planId'] = planning.compute_plan_id(incomplete)
            with self.assertRaises(DFMError):
                planning.approve_plan(incomplete, approved_by='Reviewer')
        approved = planning.approve_plan(plan, approved_by='Reviewer')
        for key, value in [('approvedBy', True), ('approvedAt', 'invalid'), ('approvedAt', '2026-01-01')]:
            invalid = copy.deepcopy(approved)
            invalid['approval'][key] = value
            self.assertRaises(DFMError, planning.verify_plan_integrity, invalid)
        invalid = copy.deepcopy(inputs['export'])
        invalid['components'][0]['layer'] = 'unknown'
        self.assertRaises(DFMError, planning.build_plan, invalid, inputs['spec'], **opts)
        for key in ('approvedAt', 'planDigest'):
            incomplete = copy.deepcopy(approved)
            del incomplete['approval'][key]
            with self.assertRaises(DFMError):
                planning.verify_plan_integrity(incomplete)
        approved['changes'][0]['to']['jlcDeviceUuid'] = 'other'
        with self.assertRaises(DFMError):
            planning.verify_plan_integrity(approved)

    def test_existing_bom_part_consolidation(self) -> None:
        cache = self.tmp / "consolidation_cache"
        c1_meta = lcsc_record(
            "C9000010", basic=False, price=0.03, package="0402", category="Ceramic Capacitors",
            main={"Capacitance": "100nF", "Voltage Rating": "50V", "Tolerance": "±10%", "Temperature Coefficient": "X7R"},
            model="OLD-C1",
        )
        c2_meta = lcsc_record(
            "C9000011", basic=False, price=0.04, package="0402", category="Ceramic Capacitors",
            main={"Capacitance": "100nF", "Voltage Rating": "50V", "Tolerance": "±10%", "Temperature Coefficient": "X5R"},
            model="OLD-C2",
        )
        write_json(cache / "C9000010.json", c1_meta)
        write_json(cache / "C9000011.json", c2_meta)
        components = [
            make_comp("C1", "C9000010", "100nF", "C0402", 2.0, 2.0, 0.0),
            make_comp("C2", "C9000011", "100nF", "C0402", 4.0, 2.0, 0.0),
        ]
        spec = make_spec(
            requirements=[
                {
                    "id": "CAP-C2-EQUIV",
                    "match": {"refs": ["C2"]},
                    "constraints": {
                        "category": {"eq": "Ceramic Capacitors"},
                        "capacitance": {"eq": "100nF"},
                        "voltage rating": {"gte": "50V"},
                        "tolerance": {"lte": "10%"},
                        "package": {"eq": "0402"},
                    },
                }
            ]
        )
        # No external candidate file: the optimizer may consolidate C2 onto the
        # already-approved C1 LCSC part, removing one feeder slot and fee.
        plan = planning.build_plan(make_export(components), spec, cache_dir=cache, offline=True)
        self.assertEqual(len(plan["changes"]), 1)
        change = plan["changes"][0]
        self.assertEqual(change["refs"], ["C2"])
        self.assertEqual(change["from"]["lcsc"], "C9000011")
        self.assertEqual(change["to"]["lcsc"], "C9000010")
        self.assertEqual(plan["baseline"]["feederPositions"], 2)
        self.assertEqual(plan["optimized"]["feederPositions"], 1)
        self.assertEqual(plan["baseline"]["extendedParts"], 2)
        self.assertEqual(plan["optimized"]["extendedParts"], 1)
        # Purchase: 110*(0.03+0.04)=7.70 -> 220*0.03=6.60; feeder saves 3, extended saves 3.
        self.assertAlmostEqual(plan["savings"]["purchaseCost"], 1.10, places=6)
        self.assertAlmostEqual(plan["savings"]["totalCost"], 7.10, places=6)
        self.assertIn("existing_bom_part_consolidation", change["riskFlags"])

    def test_queries_and_search_device_normalization(self) -> None:
        cache, inputs = self._setup_cache()
        q = planning.generate_queries(inputs["export"], inputs["spec"])
        wds = [item["wd"] for item in q["queries"]]
        self.assertTrue(any("10k" in wd for wd in wds))
        self.assertFalse(any("1k" in wd for wd in wds))  # R2 is locked
        search_doc = {
            "groups": [
                {
                    "wd": "10k 0402 basic",
                    "total": 1,
                    "devices": [
                        {
                            "uuid": "dev-r10k-basic",
                            "title": "Basic resistor",
                            "displayTitle": "Basic resistor 10k 0402",
                            "description": "Synthetic candidate",
                            "attributes": {"Supplier Part": "C9000101", "Value": "10kΩ", "Package": "0402"},
                            "symbol": {"uuid": "sym-1", "title": "R", "displayTitle": "R"},
                            "footprint": {"uuid": "fp-1", "title": "R0402", "displayTitle": "R0402"},
                        }
                    ],
                }
            ]
        }
        pool, stats = planning.load_candidates(self._write_json("search.json", search_doc))
        self.assertEqual(stats["validCandidates"], 1)
        self.assertEqual(pool["C9000101"]["jlcDeviceUuid"], "dev-r10k-basic")
        self.assertEqual(pool["C9000101"]["jlcFootprint"], "R0402")
        self.assertEqual(pool["C9000101"]["value"], "10kΩ")

    def test_offline_missing_metadata_is_actionable(self) -> None:
        cache, inputs = self._setup_cache()
        spec = copy.deepcopy(inputs["spec"])
        # Remove baseline metadata and go offline.
        plan_input = copy.deepcopy(inputs["export"])
        plan_input["components"][0]["supplierId"] = "C9999999"
        with self.assertRaises(Exception) as ctx:
            planning.build_plan(plan_input, spec, cache_dir=cache, offline=True)
        self.assertIn("C9999999", str(ctx.exception))


# ---------------------------------------------------------------------------
# Verification and packaging
# ---------------------------------------------------------------------------


class VerificationTests(TempDirCase):
    def test_native_name_placeholders(self):
        raw = make_export()
        first, second = raw['components'][:2]
        names = [first['name'], second['name']]
        first.update(name='={Value}', otherProperty={'Value': names[0]})
        second.update(name='={Manufacturer Part}', manufacturerId=names[1])
        result = verification.normalize_export_components(raw)
        self.assertEqual([c['name'] for c in result[:2]], names)
        self.assertEqual(first['name'], '={Value}')
        first['otherProperty'] = {}
        self.assertEqual(verification.normalize_export_components(raw)[0]['name'], '={Value}')

    def test_invalid_settings_and_lock_precedence(self):
        for change in [dict(locks=[{}]), dict(locks=['R1']), dict(stock={'required': 'false'}),
                       dict(locks=[dict(refs=1)]), dict(locks=[dict(lcsc='invalid')]),
                       dict(locks=[dict(refs=[None])]), dict(identity={'pcbId': 'pcb'}),
                       dict(requirements=[dict(match=dict(refPrefix=' '), locked=True)]),
                       dict(requirements=[dict(match=dict(value=[]))]), dict(revision=True),
                       dict(requirements=[dict(match=dict(footprint=' '))]),
                       dict(checks={'requireDrc': False}), dict(cpl={'includeRefs': 'R1'}),
                       dict(cpl={'excludeRefs': [{'ref': 'R1', 'reason': 1}]}),
                       dict(cpl={'includeRefs': ['R1'], 'excludeRefs': ['R1']}),
                       dict(cpl={'includeRefs': ['R1', ' R1 ']}),
                       dict(requireJlcDevice='false'), dict(checks={'rotationStrict': 0}),
                       dict(checks={'coordinateToleranceMm': -1}), dict(approvedPlanId=' '),
                       dict(requirements=[{'match': {'ref': 'R1'}}]), dict(identity=[])]:
            with self.subTest(change=change):
                self.assertRaises(DFMError, planning.normalize_spec, make_spec(**change))
        rules = [dict(match=dict(refPrefix='R')), dict(match=dict(refs=['R1']), locked=True)]
        export = make_export()
        self.assertFalse(planning.generate_queries(export, make_spec(requirements=rules, locks=[dict(refs=['U1', 'C1'])]))['queries'])

    def test_cpl_scope_must_be_resolved_before_release(self):
        raw = make_export()
        for scope, code in [({'includeRefs': ['J1']}, 'CPL_INCLUDE_UNKNOWN_REF'),
                            ({'excludeRefs': ['J1']}, 'CPL_EXCLUDE_UNKNOWN_REF'),
                            ({'excludeRefs': ['R1']}, 'CPL_EXCLUSION_WITHOUT_REASON'),
                            ({'excludeRefs': [{'ref': 'R1', 'reason': 'manual'}]}, 'CPL_EXCLUDED_PRESENT')]:
            spec = make_spec(cpl=scope)
            self.assertEqual(verification.verify_manufacturing(raw, spec)['verdict'], 'PASS_WITH_WARNINGS')
            result = verification.verify_manufacturing(raw, spec, for_release=True)
            self.assertIn(code, verification.error_codes(result))
        raw = make_export(cpl_bytes=make_native_cpl(raw['components'][1:]))
        self.assertEqual(verification.verify_manufacturing(raw, spec, for_release=True)['verdict'], 'PASS')

    def test_snapshot_placement_evidence(self):
        for field, value, code in [('rotation', None, 'CPL_SNAPSHOT_NO_ROTATION'),
                                   ('rotation', 'NaN', 'CPL_SNAPSHOT_NO_ROTATION'),
                                   ('xMm', None, 'CPL_SNAPSHOT_NO_COORDS'),
                                   ('yMm', 'inf', 'CPL_SNAPSHOT_NO_COORDS'),
                                   ('layerId', True, 'CPL_LAYER_MISMATCH'),
                                   ('layer', 'unknown', 'CPL_LAYER_MISMATCH'),
                                   ('layerId', 2, 'CPL_LAYER_MISMATCH')]:
            raw = make_export()
            raw['components'][0][field] = value
            self.assertIn(code, verification.error_codes(verification.verify_manufacturing(raw, make_spec())))
        raw = make_export()
        raw['components'][0]['addIntoBom'] = 'false'
        self.assertRaises(DFMError, verification.verify_manufacturing, raw, make_spec())

    def test_zero_tolerance_and_cpl_units(self):
        raw = make_export()
        raw['components'][0].update(xMm=2.001, rotation=0.01)
        spec = make_spec(checks=dict(coordinateToleranceMm=0, rotationToleranceDeg=0, rotationStrict=True))
        codes = verification.error_codes(verification.verify_manufacturing(raw, spec))
        self.assertTrue({'CPL_COORD_MISMATCH', 'CPL_ROTATION_MISMATCH'} <= set(codes))
        text = make_native_cpl(raw['components']).decode('utf-16')
        for invalid in [text.replace('Mid X', 'Mid X (mil)'), text.replace('2.0010', '2.0010in')]:
            self.assertRaises(DFMError, verification.parse_cpl, invalid.encode('utf-16'))

    def test_ambiguous_manufacturing_columns_and_layers(self):
        raw = make_export()
        text = make_native_cpl(raw['components']).decode('utf-16')
        for old, new in [('Top', 'TopSilkscreen'), ('Top', '非顶层'), ('Top', 'Top/Bottom'), ('Mid Y', 'Mid Y\tY')]:
            self.assertRaises(DFMError, verification.parse_cpl, text.replace(old, new).encode('utf-16'))
        bom = make_native_bom(raw['components']).decode('utf-16').replace('Quantity', 'Quantity\tQty')
        result = verification.verify_manufacturing(make_export(bom_bytes=bom.encode('utf-16')), make_spec(), for_release=True)
        self.assertIn('NATIVE_BOM_UNPARSED', verification.error_codes(result))

    def test_native_bom_quantity_and_file_size(self):
        bom = make_native_bom(make_export()['components']).decode('utf-16')
        for text in (bom.replace('Quantity', 'unknown'), bom.replace('\t1\t', '\t1.5\t')):
            raw = make_export(bom_bytes=text.encode('utf-16'))
            result = verification.verify_manufacturing(raw, make_spec(), for_release=True)
            self.assertIn('NATIVE_BOM_UNPARSED', verification.error_codes(result))
        raw = make_export()
        raw['nativeBom']['size'] += 1
        self.assertIn('INVALID_NATIVEBOM', verification.error_codes(verification.verify_manufacturing(raw, make_spec())))

    def test_cpl_supplier_code_must_match_when_present(self):
        text = make_native_cpl(make_export()['components']).decode('utf-16')
        lines = [line + ('\tLCSC Part #' if i == 0 else '\tC9000001') for i, line in enumerate(text.splitlines())]
        raw = make_export(cpl_bytes='\n'.join(lines).encode('utf-16'))
        result = verification.verify_manufacturing(raw, make_spec(), for_release=True)
        self.assertIn('CPL_LCSC_MISMATCH', verification.error_codes(result))

    def test_gerber_exceptions_are_visible_and_limited(self):
        for switch, file, blocking in [
                ('requireTopBottomCopper', 'Gerber_TopLayer.GTL', True),
                ('requireOutline', 'Gerber_BoardOutlineLayer.GKO', True),
                ('requirePasteForSmt', 'Gerber_TopPasteMaskLayer.GTP', False),
                ('requireSolderMask', 'Gerber_TopSolderMaskLayer.GTS', False),
                ('requireSilkscreen', 'Gerber_TopSilkscreenLayer.GTO', False),
                ('requireDrill', 'Drill_PTH_Through.DRL', False)]:
            raw = make_export(gerber_overrides={file: None})
            spec = make_spec(checks={switch: False})
            for release in (False, True):
                result = verification.verify_manufacturing(raw, spec, for_release=release)
                if blocking and release:
                    self.assertEqual(result['verdict'], 'FAIL')
                else:
                    self.assertEqual(result['verdict'], 'PASS_WITH_WARNINGS')
                    self.assertIn('GERBER_REQUIREMENT_WAIVED', [w['code'] for w in result['warnings']])
        raw['components'][0]['mountType'] = 'MIXED'
        result = verification.verify_manufacturing(raw, spec, for_release=True)
        self.assertIn('GERBER_MISSING_DRILL', verification.error_codes(result))

    def test_drill_waiver_requires_positive_evidence(self):
        spec = make_spec(checks={'requireDrill': False})
        for change in [None, {}, {'viaCount': 1}, {'standaloneHolePadCount': 1}, {'viaCount': False}, 'pad', 'missing']:
            raw = make_export(gerber_overrides={'Drill_PTH_Through.DRL': None})
            if change == 'pad':
                raw['components'][0]['pads'][0]['hole'] = 1
            elif change == 'missing':
                del raw['components'][0]['pads']
            elif change:
                raw['drillEvidence'].update(change)
            else:
                raw['drillEvidence'] = change
            result = verification.verify_manufacturing(raw, spec, for_release=True)
            self.assertIn('GERBER_MISSING_DRILL', verification.error_codes(result))

    def test_stackup_diagnostic_and_release(self):
        for kind in ['missing', 'duplicate', 'extra']:
            raw = make_export()
            if kind == 'missing':
                del raw['stackup']
            elif kind == 'duplicate':
                raw['stackup']['layers'][1]['layerId'] = 1
            else:
                raw = make_export(gerber_overrides={'Gerber_InnerLayer1.G1': gerber_drawing().encode()})
            self.assertEqual(verification.verify_manufacturing(raw, make_spec())['verdict'], 'PASS_WITH_WARNINGS')
            result = verification.verify_manufacturing(raw, make_spec(), for_release=True)
            self.assertIn('GERBER_EXTRA_INNER_LAYERS' if kind == 'extra' else 'STACKUP_UNAVAILABLE',
                          verification.error_codes(result))

    def test_artifacts_must_match_verification(self):
        raw = make_export()
        for change in ('missing', 'changed'):
            result = verification.verify_manufacturing(raw, make_spec(), for_release=True)
            if change == 'missing':
                del result['artifacts']
            else:
                result['artifacts']['canonicalBomCsv'] += 'unverified'
            with self.assertRaisesRegex(DFMError, 'artifacts'):
                package_release(result, raw, out_dir=self.tmp / change)

    def test_build_quantity_and_required_plan(self):
        for qty in (True, 1.5, 0):
            with self.assertRaises(DFMError):
                planning.normalize_spec(make_spec(buildQuantity=qty))
        result = verification.verify_manufacturing(make_export(), make_spec(approvedPlanId='required'), for_release=True)
        self.assertIn('APPROVED_PLAN_REQUIRED', verification.error_codes(result))
        self.assertIs(result['summary']['approvedPlanPassed'], False)

    def test_electrical_evidence_is_independent(self):
        spec = make_spec(checks={'requireDrcPass': False})
        result = verification.verify_manufacturing(make_export(ratlines_zero=False), spec)
        self.assertIn('RATLINES_NOT_ZERO', verification.error_codes(result))
        for section, field, value, expected in [
            ('ratlines', 'count', 1, 'RATLINES_NOT_ZERO'), ('ratlines', 'sample', None, 'RATLINES_NOT_ZERO'),
            ('ratlines', 'hasMore', True, 'RATLINES_NOT_ZERO'), ('ratlines', 'sample', [{}], 'RATLINES_NOT_ZERO'),
            ('drc', 'violations', None, 'DRC_FAILED'), ('drc', 'violations', [{}], 'DRC_FAILED'),
            ('drc', 'failedItems', False, 'DRC_FAILED')]:
            raw = make_export()
            items = raw['electricalChecks'][section]
            if value is None:
                del items[field]
            else:
                items[field] = value
            self.assertIn(expected, verification.error_codes(verification.verify_manufacturing(raw, make_spec())))

    def test_release_requires_consistent_identity(self):
        for invalid in [None, True, 'yesterday', '2026-01-01T00:00:00']:
            raw = dict(make_export(), exportedAt=invalid)
            result = verification.verify_manufacturing(raw, make_spec(), for_release=True)
            self.assertIn('MISSING_EXPORT_TIME', verification.error_codes(result))
        for key in ('board', 'project', 'pcb'):
            raw = make_export()
            raw[key]['uuid'] = True
            self.assertRaises(DFMError, verification.verify_manufacturing, raw, make_spec(identity={}), for_release=True)
        for section, field, value, expected in [
            ('project', 'uuid', '', 'MISSING_PROJECT_ID'), ('board', 'uuid', ' ', 'MISSING_BOARD_ID'),
            ('board', 'pcbUuid', 'other', 'IDENTITY_MISMATCH'), ('pcb', 'parentProjectUuid', 'other', 'IDENTITY_MISMATCH')]:
            raw = make_export()
            raw[section][field] = value
            result = verification.verify_manufacturing(raw, make_spec(identity={}), for_release=True)
            self.assertIn(expected, verification.error_codes(result))

    def test_missing_relationships_are_not_inferred_from_ids(self):
        for section, field in [('board', 'pcbUuid'), ('pcb', 'parentProjectUuid')]:
            for value in [None, ' ', 'other', False]:
                raw = make_export()
                raw['pcbUuid'] = raw['pcb']['uuid']
                if value is None:
                    del raw[section][field]
                else:
                    raw[section][field] = value
                missing = value in (None, ' ')
                code = 'MISSING_IDENTITY_LINK' if missing else 'IDENTITY_MISMATCH'
                spec = make_spec(identity={})
                diagnostic = verification.verify_manufacturing(raw, spec)
                self.assertIn(code, [item['code'] for item in diagnostic['warnings' if missing else 'errors']])
                release = verification.verify_manufacturing(raw, spec, for_release=True)
                self.assertIn(code, verification.error_codes(release))
                self.assertRaisesRegex(DFMError, field, planning.generate_queries, raw, spec)
                self.assertRaisesRegex(DFMError, field, planning.build_plan, raw, spec, offline=True)

    def test_diagnostic_options_cannot_disable_release_checks(self):
        spec = make_spec(checks={'requireDrcPass': False, 'requireZeroRatlines': False})
        raw = make_export(drc_passed=False, ratlines_zero=False)
        diagnostic = verification.verify_manufacturing(raw, spec)
        self.assertIsNone(diagnostic['summary']['ratlinesZero'])
        self.assertIsNone(diagnostic['summary']['drcPassed'])
        self.assertIn('Diagnostic only', verification.render_verification_html(diagnostic))
        self.assertEqual(diagnostic['verdict'], 'PASS_WITH_WARNINGS')
        with self.assertRaises(DFMError):
            package_release(diagnostic, raw, out_dir=self.tmp / 'diagnostic')
        for command in [['package'], ['release', '--raw']]:
            out = self.tmp / command[0]
            proc = subprocess.run([sys.executable, CLI, *command, self.write_json('snapshot.json', raw),
                                   '--spec', self.write_json('spec.json', spec), '--offline', '--out-dir', out],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            report = json.loads((out / 'verification' / 'verification.json').read_text(encoding='utf-8'))
            self.assertTrue({'DRC_FAILED', 'RATLINES_NOT_ZERO'} <= set(verification.error_codes(report)))
            self.assertFalse((out / 'MANIFEST.json').exists())
        self.assertFalse(list(self.tmp.glob('*.zip')))

    def test_release_input_binding_and_archive_conflict(self):
        raw = make_export()
        result = verification.verify_manufacturing(raw, make_spec(), for_release=True)
        out = self.tmp / 'release'
        with self.assertRaisesRegex(DFMError, 'snapshot'):
            package_release(result, dict(raw, exportedAt='changed'), out_dir=out)
        with self.assertRaisesRegex(DFMError, 'approval'):
            package_release(result, raw, approved_plan={}, out_dir=out)
        archive = self.tmp / 'test_release.zip'
        archive.write_bytes(b'original')
        with self.assertRaisesRegex(DFMError, 'already exists'):
            package_release(result, raw, out_dir=out, package_name='test')
        self.assertFalse(out.exists())
        self.assertEqual(archive.read_bytes(), b'original')

    def test_clean_export_passes_and_canonical_files(self) -> None:
        export = make_export(envelope=True)
        result = verification.verify_manufacturing(export, make_spec(), cache_dir=self.tmp / "cache", offline=True)
        self.assertEqual(result["verdict"], "PASS", msg=json.dumps(result["errors"], indent=2))
        self.assertEqual(result["summary"]["bomRows"], 3)
        self.assertEqual(result["summary"]["bomRefs"], 3)
        self.assertEqual(result["summary"]["cplRows"], 3)
        self.assertEqual(result["checks"]["bom"]["native"]["parity"], "match")
        self.assertEqual(result["checks"]["cpl"]["missingSmtRefs"], [])
        self.assertEqual(result["checks"]["gerber"]["innerCopperExpected"], 0)
        bom_lines = list(csv.reader(io.StringIO(result["artifacts"]["canonicalBomCsv"])))
        self.assertEqual(bom_lines[0], ["Comment", "Designator", "Footprint", "Quantity", "LCSC Part #", "Manufacturer Part #"])
        self.assertEqual(len(bom_lines), 4)
        cpl_lines = list(csv.reader(io.StringIO(result["artifacts"]["canonicalCplCsv"])))
        self.assertEqual(cpl_lines[0], ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        self.assertEqual({r[0] for r in cpl_lines[1:]}, {"R1", "C1", "U1"})
        self.assertEqual(result["checks"]["stock"]["status"], "skipped")

    def test_cpl_coordinate_mismatch_fails(self) -> None:
        comps = [
            make_comp("R1", "C9000001", "10kΩ", "R0402", 2.0, 2.0, 0.0),
            make_comp("C1", "C9000002", "100nF", "C0402", 3.0, 3.0, 90.0),
            make_comp("U1", "C9000003", "TEST-IC", "QFN-16", 5.0, 5.0, 270.0),
        ]
        bad_cpl = make_native_cpl(comps).decode("utf-16").replace("2.0000\t2.0000", "2.5000\t2.0000").encode("utf-16")
        export = make_export(comps, cpl_bytes=bad_cpl)
        result = verification.verify_manufacturing(export, make_spec(), offline=True)
        self.assertEqual(result["verdict"], "FAIL")
        self.assertIn("CPL_COORD_MISMATCH", verification.error_codes(result))

    def test_cpl_layer_and_stale_rotation_rules(self) -> None:
        comps = [
            make_comp("R1", "C9000001", "10kΩ", "R0402", 2.0, 2.0, 0.0),
            make_comp("C1", "C9000002", "100nF", "C0402", 3.0, 3.0, 90.0),
            make_comp("U1", "C9000003", "TEST-IC", "QFN-16", 5.0, 5.0, 270.0),
        ]
        bad_layer = make_native_cpl(comps).decode("utf-16").replace("R1\t2.0000\t2.0000\tTop", "R1\t2.0000\t2.0000\tBottom").encode("utf-16")
        result = verification.verify_manufacturing(make_export(comps, cpl_bytes=bad_layer), make_spec(), offline=True)
        self.assertIn("CPL_LAYER_MISMATCH", verification.error_codes(result))
        bad_rot = make_native_cpl(comps).decode("utf-16").replace("R1\t2.0000\t2.0000\tTop\t0.000", "R1\t2.0000\t2.0000\tTop\t45.000").encode("utf-16")
        result2 = verification.verify_manufacturing(make_export(comps, cpl_bytes=bad_rot), make_spec(), offline=True)
        self.assertEqual(result2["verdict"], "PASS_WITH_WARNINGS")
        self.assertIn("CPL_ROTATION_MISMATCH", [w["code"] for w in result2["warnings"]])
        spec_strict = make_spec(checks={"rotationStrict": True})
        result3 = verification.verify_manufacturing(make_export(comps, cpl_bytes=bad_rot), spec_strict, offline=True)
        self.assertEqual(result3["verdict"], "FAIL")
        self.assertIn("CPL_ROTATION_MISMATCH", verification.error_codes(result3))

    def test_missing_paste_and_outline_fail(self) -> None:
        export = make_export(gerber_overrides={"Gerber_TopPasteMaskLayer.GTP": None, "Gerber_BoardOutlineLayer.GKO": None})
        result = verification.verify_manufacturing(export, make_spec(), offline=True)
        self.assertEqual(result["verdict"], "FAIL")
        codes = verification.error_codes(result)
        self.assertIn("GERBER_MISSING_TOP_PASTE", codes)
        self.assertTrue(any("GERBER_MISSING_BOARD_OUTLINE" in str(e.get("message")) for e in result["errors"]))

    def test_native_bom_mismatch_fails(self) -> None:
        comps = [
            make_comp("R1", "C9000001", "10kΩ", "R0402", 2.0, 2.0, 0.0),
            make_comp("C1", "C9000002", "100nF", "C0402", 3.0, 3.0, 90.0),
            make_comp("U1", "C9000003", "TEST-IC", "QFN-16", 5.0, 5.0, 270.0),
        ]
        lines = make_native_bom(comps).decode("utf-16").splitlines()
        bad_bom = ("\n".join(lines[:-1]) + "\n").encode("utf-16")
        result = verification.verify_manufacturing(make_export(comps, bom_bytes=bad_bom), make_spec(), offline=True)
        self.assertEqual(result["verdict"], "FAIL")
        self.assertIn("NATIVE_BOM_MISMATCH", verification.error_codes(result))

    def test_drc_ratlines_duplicate_ref_and_zip_traversal(self) -> None:
        bad_drc = verification.verify_manufacturing(make_export(drc_passed=False), make_spec(), offline=True)
        self.assertIn("DRC_FAILED", verification.error_codes(bad_drc))
        bad_rat = verification.verify_manufacturing(make_export(ratlines_zero=False), make_spec(), offline=True)
        self.assertIn("RATLINES_NOT_ZERO", verification.error_codes(bad_rat))
        dup_comps = [
            make_comp("R1", "C9000001", "10kΩ", "R0402", 2.0, 2.0, 0.0),
            make_comp("R1", "C9000002", "100nF", "C0402", 3.0, 3.0, 0.0),
        ]
        dup = verification.verify_manufacturing(make_export(dup_comps), make_spec(), offline=True)
        self.assertIn("DUPLICATE_REF", verification.error_codes(dup))
        bad_zip = verification.verify_manufacturing(make_export(gerber_overrides={"../escape.gtl": gerber_drawing().encode()}), make_spec(), offline=True)
        self.assertIn("GERBER_PATH_UNSAFE", verification.error_codes(bad_zip))

    def test_bom_conflict_and_unknown_ref(self) -> None:
        comps = [
            make_comp("R1", "C9000001", "10kΩ", "R0402", 2.0, 2.0, 0.0),
            make_comp("R2", "C9000001", "4.7kΩ", "R0603", 4.0, 2.0, 0.0),
            make_comp("U1", "C9000003", "TEST-IC", "QFN-16", 5.0, 5.0, 0.0),
        ]
        result = verification.verify_manufacturing(make_export(comps), make_spec(), offline=True)
        self.assertIn("BOM_PART_DATA_CONFLICT", verification.error_codes(result))
        # CPL references a ref not present in the BOM
        cpl = make_native_cpl(comps).decode("utf-16") + "J1\t6.0000\t6.0000\tTop\t0.000\tX\tHDR\n"
        result2 = verification.verify_manufacturing(make_export(comps, cpl_bytes=cpl.encode("utf-16")), make_spec(), offline=True)
        self.assertIn("CPL_REF_NOT_IN_BOM", verification.error_codes(result2))

    def test_stock_gate_with_cache(self) -> None:
        cache = self.tmp / "cache"
        write_json(cache / "C9000001.json", lcsc_record("C9000001", basic=True, price=0.01, stock=500))
        write_json(cache / "C9000002.json", lcsc_record("C9000002", basic=False, price=0.02, stock=50))
        write_json(cache / "C9000003.json", lcsc_record("C9000003", basic=False, price=0.5, stock=10_000))
        result = verification.verify_manufacturing(make_export(), make_spec(buildQuantity=100), cache_dir=cache, offline=True, check_stock=True)
        # C9000002 needs 100 * 1.1 = 110 but stock is 50; C9000001 needs 110 <= 500.
        self.assertEqual(result["checks"]["stock"]["status"], "failed")
        self.assertIn("INSUFFICIENT_STOCK", verification.error_codes(result))
        rows = {r["lcsc"]: r for r in result["checks"]["stock"]["rows"]}
        self.assertEqual(rows["C9000001"]["status"], "ok")
        self.assertEqual(rows["C9000002"]["status"], "insufficient")
        # A cache-only stock run passes when quantities are sufficient.
        write_json(cache / "C9000002.json", lcsc_record("C9000002", basic=False, price=0.02, stock=5000))
        result2 = verification.verify_manufacturing(make_export(), make_spec(buildQuantity=100), cache_dir=cache, offline=True, check_stock=True)
        self.assertEqual(result2["verdict"], "PASS", msg=json.dumps(result2["errors"], indent=2))
        self.assertEqual(result2["checks"]["stock"]["status"], "passed")
        # Offline without cache is an explicit failure, never treated as in stock.
        result3 = verification.verify_manufacturing(make_export(), make_spec(buildQuantity=100), cache_dir=self.tmp / "empty_cache", offline=True, check_stock=True)
        self.assertIn("STOCK_DATA_UNAVAILABLE", verification.error_codes(result3))

    def test_approved_plan_parity(self) -> None:
        # Build a plan, apply its target to a new export, and verify parity.
        cache = self.tmp / "plan_cache"
        write_json(cache / "C9000001.json", lcsc_record("C9000001", basic=False, price=0.02, model="OLD-R10K"))
        write_json(cache / "C9000101.json", lcsc_record("C9000101", basic=True, price=0.01, model="BASIC-R10K"))
        base_comps = [
            make_comp("R1", "C9000001", "10kΩ", "R0402", 2.0, 2.0, 0.0),
            make_comp("C1", "C9000002", "100nF", "C0402", 3.0, 3.0, 90.0),
            make_comp("U1", "C9000003", "TEST-IC", "QFN-16", 5.0, 5.0, 270.0),
        ]
        # Use a synthetic cache record for C1/U1 too.
        write_json(cache / "C9000002.json", lcsc_record("C9000002", basic=True, price=0.02, package="0402", category="Ceramic Capacitors", main={"Capacitance": "100nF", "Voltage Rating": "16V"}))
        write_json(cache / "C9000003.json", lcsc_record("C9000003", basic=True, price=0.5, package="QFN-16", category="Microcontrollers", main={"Type": "MCU"}))
        cand_path = self.write_json("cand_plan.json", {"candidates": [{"lcsc": "C9000101", "value": "10kΩ", "jlcDeviceUuid": "dev-r10k-basic", "jlcFootprint": "R0402"}]})
        plan_spec = make_spec(buildQuantity=100)
        plan = planning.build_plan(make_export(base_comps), plan_spec, candidates_path=cand_path, cache_dir=cache, offline=True)
        self.assertEqual(len(plan["changes"]), 1)
        approved = planning.approve_plan(plan, approved_by="Engineer B", note="Synthetic approval")
        self.assertEqual(approved["targetSignature"]["R1"]["lcsc"], "C9000101")
        # Apply approved target to the export components.
        applied = copy.deepcopy(base_comps)
        for comp in applied:
            sig = approved["targetSignature"][comp["ref"]]
            comp["supplierId"], comp["name"], comp["footprint"] = sig["lcsc"], sig["comment"], sig["footprint"]
        export_applied = make_export(applied)
        result_ok = verification.verify_manufacturing(export_applied, make_spec(buildQuantity=100, approvedPlanId=approved['planId']), approved_plan=approved, offline=True)
        mismatch = verification.verify_manufacturing(export_applied, make_spec(approvedPlanId='other'), approved_plan=approved)
        self.assertIn('APPROVED_PLAN_REQUIRED', verification.error_codes(mismatch))
        self.assertEqual(result_ok["verdict"], "PASS", msg=json.dumps(result_ok["errors"], indent=2))
        self.assertTrue(result_ok["checks"]["approvedPlan"]["passed"])
        # An extra unapproved change fails parity.
        unapproved_comps = copy.deepcopy(applied)
        unapproved_comps[1]["supplierId"] = "C9000999"
        unapproved_comps[1]["name"] = "220nF"
        result_bad = verification.verify_manufacturing(make_export(unapproved_comps), make_spec(buildQuantity=100), approved_plan=approved, offline=True)
        self.assertEqual(result_bad["verdict"], "FAIL")
        self.assertIn("UNAPPROVED_PART_CHANGE", verification.error_codes(result_bad))
        # A plan without an approval record cannot be used for release.
        result_unapproved = verification.verify_manufacturing(export_applied, make_spec(buildQuantity=100), approved_plan=plan, offline=True)
        self.assertIn("APPROVED_PLAN_INVALID", verification.error_codes(result_unapproved))

    def test_cpl_header_aliases_with_units_and_utf8(self) -> None:
        comps = [
            make_comp("R1", "C9000001", "10kΩ", "R0402", 2.0, 2.0, 0.0),
            make_comp("C1", "C9000002", "100nF", "C0402", 3.0, 3.0, 90.0),
            make_comp("U1", "C9000003", "TEST-IC", "QFN-16", 5.0, 5.0, 270.0),
        ]
        csv_text = (
            "Designator,Mid X (mm),Mid Y (mm),Layer,Rotation(°),Val,Package\n"
            "R1,2.0,2.0,Top,0,10kΩ,R0402\n"
            "C1,3.0,3.0,Top,90,100nF,C0402\n"
            "U1,5.0,5.0,Top,270,TEST-IC,QFN-16\n"
        )
        result = verification.verify_manufacturing(make_export(comps, cpl_bytes=csv_text.encode("utf-8")), make_spec(), offline=True)
        self.assertEqual(result["verdict"], "PASS", msg=json.dumps(result["errors"], indent=2))
        self.assertEqual(result["checks"]["cpl"]["cplRefs"], 3)

    def test_gerber_trailing_zero_mode_and_drill_report_txt(self) -> None:
        extents = verification._gerber_extents(
            "%FSTAX46Y46*%\n%MOMM*%\n%ADD10C,0.1*%\nD10*\nG01*\nX0Y0D02*\nX001Y0D01*\nX001Y001D01*\nX0Y001D01*\nM02*\n"
        )
        self.assertIsNotNone(extents)
        self.assertAlmostEqual(extents["minX"], 0.0)
        self.assertAlmostEqual(extents["maxX"], 10.0)
        self.assertAlmostEqual(extents["maxY"], 10.0)
        export = make_export(gerber_overrides={"Drill_Report.txt": b"Tool  Diameter  Count\nT1  0.30  2\n"})
        result = verification.verify_manufacturing(export, make_spec(), offline=True)
        self.assertEqual(result["verdict"], "PASS", msg=json.dumps(result["errors"], indent=2))
        self.assertIn("Drill_Report.txt", (result["checks"]["gerber"].get("categories") or {}).get("other", []))

    def test_package_and_cli_release(self) -> None:
        spec_path = self.write_json("spec.json", make_spec())
        raw_path = self.write_json("raw.json", make_export(envelope=True))
        out_dir = self.tmp / "release_a"
        proc = subprocess.run(
            [sys.executable, str(CLI), "package", str(raw_path), "--spec", str(spec_path), "--out-dir", str(out_dir), "--offline"],
            text=True, capture_output=True, cwd=str(SCRIPTS),
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertIn("VERDICT: PASS", proc.stdout)
        manifest_path = out_dir / "MANIFEST.json"
        self.assertTrue(manifest_path.is_file())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["verdict"], "PASS")
        self.assertEqual(manifest["release"]["revision"], "A")
        self.assertGreaterEqual(manifest["artifactCount"], 10)
        for art in manifest["artifacts"]:
            p = out_dir / art["path"]
            self.assertTrue(p.is_file(), msg=art["path"])
            self.assertEqual(sha256_file(p), art["sha256"], msg=art["path"])
        # SHA256SUMS covers every file except itself, including MANIFEST.json.
        sums = {}
        for line in (out_dir / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            digest, path = line.split("  ", 1)
            sums[path] = digest
        all_files = {p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*") if p.is_file() and p.name != "SHA256SUMS"}
        self.assertEqual(set(sums), all_files)
        for rel, digest in sums.items():
            self.assertEqual(sha256_file(out_dir / rel), digest, msg=rel)
        zip_path = self.tmp / "Synthetic_Board_A_release.zip"
        self.assertTrue(zip_path.is_file())
        with zipfile.ZipFile(zip_path) as zf:
            names = set(zf.namelist())
            self.assertIn("MANIFEST.json", names)
            self.assertIn("SHA256SUMS", names)
            self.assertIn("bom/BOM.csv", names)
            self.assertIn("placement/CPL.csv", names)
            self.assertTrue(any(n.startswith("gerber/") and n.endswith("_gerber.zip") for n in names))
            self.assertIn("verification/verification_report.html", names)
        self.assertIn("Ordering notes", (out_dir / "README_RELEASE.md").read_text(encoding="utf-8"))
        # Existing non-empty directory must be refused (operational exit 2).
        proc2 = subprocess.run(
            [sys.executable, str(CLI), "package", str(raw_path), "--spec", str(spec_path), "--out-dir", str(out_dir), "--offline"],
            text=True, capture_output=True, cwd=str(SCRIPTS),
        )
        self.assertEqual(proc2.returncode, 2)
        self.assertIn("not empty", proc2.stderr)
        # Failed verification returns 1, writes evidence, and creates no release archive.
        bad_raw = self.write_json("bad_raw.json", make_export(gerber_overrides={"Gerber_TopPasteMaskLayer.GTP": None}))
        bad_out = self.tmp / "release_bad"
        proc3 = subprocess.run(
            [sys.executable, str(CLI), "package", str(bad_raw), "--spec", str(spec_path), "--out-dir", str(bad_out), "--offline"],
            text=True, capture_output=True, cwd=str(SCRIPTS),
        )
        self.assertEqual(proc3.returncode, 1)
        self.assertIn("VERDICT: FAIL", proc3.stdout)
        self.assertTrue((bad_out / "verification" / "verification.json").is_file())
        self.assertFalse((bad_out / "MANIFEST.json").exists())
        # release --raw behaves like package and emits a release zip (different revision → new archive name).
        spec_c = self.write_json("spec_c.json", make_spec(revision="C"))
        out_dir2 = self.tmp / "release_c"
        proc4 = subprocess.run(
            [sys.executable, str(CLI), "release", "--raw", str(raw_path), "--spec", str(spec_c), "--out-dir", str(out_dir2), "--offline"],
            text=True, capture_output=True, cwd=str(SCRIPTS),
        )
        self.assertEqual(proc4.returncode, 0, msg=proc4.stdout + proc4.stderr)
        self.assertTrue((self.tmp / "Synthetic_Board_C_release.zip").is_file())


if __name__ == "__main__":
    unittest.main()
