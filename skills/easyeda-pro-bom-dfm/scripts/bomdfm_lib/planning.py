"""LCSC Basic-part substitution planning and feeder-change cost optimization."""

from __future__ import annotations

import copy
import csv
import html
import io
import itertools
import math
import re
from pathlib import Path
from typing import Any, Callable, Iterable

from .common import (
    DFMError,
    canonical_json,
    load_json,
    natural_key,
    export_identity,
    normalize_export_components,
    now_iso,
    valid_timestamp,
    sha256_json,
    sort_refs,
    unwrap_export,
)
from .costing import (
    normalize_cost_model,
    normalize_sides,
    quote_purchase,
    required_units,
)
from .lcsc import get_lcsc, is_valid_lcsc_code, lcsc_attributes, normalize_code
from .units import (
    build_attribute_map,
    describe_constraint,
    evaluate_constraint,
    lookup_attribute,
    normalize_key,
    normalize_text,
    scalar_equal,
)

DEFAULT_PROTECTED_CATEGORIES = [
    "crystal",
    "oscillator",
    "antenna",
    "rf",
    "fuse",
    "connector",
    "relay",
    "transformer",
    "power module",
    "battery",
    "shunt",
    "current sensor",
    "voltage reference",
    "isolation",
    "optocoupler",
    "led",
    "laser",
    "sensor",
    "switch",
]

DEFAULT_CHECKS: dict[str, Any] = {
    "requireDrcPass": True,
    "requireZeroRatlines": True,
    "coordinateToleranceMm": 0.02,
    "rotationToleranceDeg": 0.5,
    "rotationStrict": False,
    "placementMarginMm": 2.0,
    "duplicateCenterToleranceMm": 0.05,
    "requireOutline": True,
    "requireSolderMask": True,
    "requirePasteForSmt": True,
    "requireSilkscreen": True,
    "requireDrill": True,
    "requireTopBottomCopper": True,
    "allowThtInCpl": True,
    "gerberMaxCoordinateMarginMm": 2.0,
}


def _selectors(item: dict[str, Any], key: str) -> list[str]:
    if key not in item:
        return []
    values = item[key]
    if isinstance(values, str):
        values = [values]
    if (not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values)
            or (key == 'lcsc' and not isinstance(item[key], str))):
        raise DFMError(f'Invalid {key} selector; expected nonempty strings.')
    if key in ('lcsc', 'lcscs') and not all(is_valid_lcsc_code(v) for v in values):
        raise DFMError(f'Invalid {key} selector; expected LCSC C-codes.')
    return [v.strip() for v in values]


def normalize_spec(raw: dict[str, Any] | None) -> dict[str, Any]:
    spec = copy.deepcopy(raw) if raw is not None else {}
    if not isinstance(spec, dict):
        raise DFMError("Specification must be a JSON object.")
    spec["schemaVersion"] = int(spec.get("schemaVersion") or 1)
    if not isinstance(spec.get('revision', ''), str):
        raise DFMError('revision must be a string.')
    spec['revision'] = spec.get('revision', '').strip()
    quantity = spec.get("buildQuantity", 1)
    if type(quantity) is not int and not (isinstance(quantity, str) and quantity.strip().isdecimal()):
        raise DFMError("buildQuantity must be a positive integer.")
    build_qty = int(quantity)
    if build_qty < 1:
        raise DFMError("buildQuantity must be >= 1.")
    spec["buildQuantity"] = build_qty
    for key in ('identity', 'stock', 'cpl', 'costModel'):
        if key in spec and not isinstance(spec[key], dict):
            raise DFMError(f'{key} must be an object.')
    for key in ('locks', 'requirements', 'protectedCategories'):
        if key in spec and not isinstance(spec[key], list):
            raise DFMError(f'{key} must be an array.')
    for key in ('allowExtendedSubstitutes', 'allowProtectedSubstitutes', 'requireJlcDevice', 'requireTargetFootprint'):
        if key in spec and type(spec[key]) is not bool:
            raise DFMError(f'{key} must be boolean.')
    if type(spec.get('stock', {}).get('required', False)) is not bool:
        raise DFMError('stock.required must be boolean.')
    if 'approvedPlanId' in spec and (not isinstance(spec['approvedPlanId'], str) or not spec['approvedPlanId'].strip()):
        raise DFMError('approvedPlanId must be a nonempty string.')

    cost_model = normalize_cost_model(spec.get("costModel") if isinstance(spec.get("costModel"), dict) else {})
    if spec.get("currency"):
        cost_model["currency"] = str(spec["currency"]).strip()
    spec["costModel"] = cost_model

    checks = dict(DEFAULT_CHECKS)
    if 'checks' in spec and not isinstance(spec['checks'], dict):
        raise DFMError('checks must be an object.')
    unknown = set(spec.get('checks', {})) - DEFAULT_CHECKS.keys()
    if unknown:
        raise DFMError(f'Unknown checks: {sorted(unknown)}')
    checks.update(spec.get('checks', {}))
    for key, default in DEFAULT_CHECKS.items():
        value = checks[key]
        if isinstance(default, bool):
            if type(value) is not bool:
                raise DFMError(f'checks.{key} must be boolean.')
        elif type(value) not in (float, int) or not math.isfinite(value) or value < 0:
            raise DFMError(f'checks.{key} must be a finite non-negative number.')
    spec["checks"] = checks

    identity = spec.get("identity") if isinstance(spec.get("identity"), dict) else {}
    for key, value in identity.items():
        if key not in ('projectUuid', 'boardUuid', 'pcbUuid') or not isinstance(value, str) or not value.strip():
            raise DFMError(f'Unknown or empty identity field: {key}')
    spec['identity'] = {key: value.strip() for key, value in identity.items()}

    locks: list[dict[str, Any]] = []
    locked_refs: set[str] = set()
    locked_lcsc: set[str] = set()
    for item in spec.get("locks") or []:
        if not isinstance(item, dict):
            raise DFMError('Each lock must specify refs, lcsc or lcscs.')
        if set(item) - {'refs', 'lcsc', 'lcscs', 'reason'}:
            raise DFMError('Unknown lock field; use refs, lcsc, lcscs or reason.')
        refs = _selectors(item, 'refs')
        lcscs = [normalize_code(c) for c in _selectors(item, 'lcscs') + _selectors(item, 'lcsc')]
        if not refs and not lcscs:
            raise DFMError('Empty lock: specify refs, lcsc or lcscs.')
        locks.append({"refs": refs, "lcscs": lcscs, "reason": str(item.get("reason") or "").strip()})
        locked_refs.update(refs)
        locked_lcsc.update(lcscs)
    spec["locks"] = locks
    spec["_lockedRefs"] = sorted(locked_refs)
    spec["_lockedLcscs"] = sorted(locked_lcsc)

    requirements: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, raw_rule in enumerate(spec.get("requirements") or []):
        if not isinstance(raw_rule, dict):
            raise DFMError('Each requirement must be an object.')
        rule = copy.deepcopy(raw_rule)
        rule_id = str(rule.get("id") or f"RULE_{index + 1:02d}")
        if rule_id in seen_ids:
            raise DFMError(f"Duplicate requirement id: {rule_id}")
        seen_ids.add(rule_id)
        if not isinstance(rule.get("match"), dict) or not rule["match"]:
            raise DFMError(f"Requirement {rule_id} needs a non-empty match object.")
        unknown = set(rule['match']) - {'refs', 'lcsc', 'lcscs', 'refPrefix', 'value', 'footprint'}
        if unknown:
            raise DFMError(f'Unknown match fields in {rule_id}: {sorted(unknown)}')
        for key in ('refs', 'refPrefix', 'lcsc', 'lcscs'):
            if key in rule['match']:
                values = _selectors(rule['match'], key)
                if not values:
                    raise DFMError(f'Empty {key} selector in {rule_id}.')
                rule['match'][key] = values[0] if key == 'lcsc' else values
        for key in ('value', 'footprint'):
            if key in rule['match']:
                value = rule['match'][key]
                if key == 'value' and type(value) in (float, int) and math.isfinite(value):
                    continue
                if not isinstance(value, str) or not value.strip():
                    raise DFMError(f'Invalid {key} selector in {rule_id}.')
        for key in ('locked', 'allowProtected', 'allowValueChange', 'allowFootprintChange'):
            if key in rule and type(rule[key]) is not bool:
                raise DFMError(f'{rule_id}.{key} must be boolean.')
        rule["id"] = rule_id
        rule.setdefault("constraints", {})
        if not isinstance(rule["constraints"], dict):
            raise DFMError(f"Requirement {rule_id} constraints must be an object.")
        requirements.append(rule)
    spec["requirements"] = requirements

    cpl_raw = spec.get("cpl") if isinstance(spec.get("cpl"), dict) else {}
    if set(cpl_raw) - {'excludeRefs', 'includeRefs'}:
        raise DFMError('Unknown cpl field; use excludeRefs or includeRefs.')
    excludes: dict[str, str] = {}
    includes: set[str] = set()
    for key in ('excludeRefs', 'includeRefs'):
        items = cpl_raw.get(key, [])
        if not isinstance(items, list):
            raise DFMError(f'cpl.{key} must be an array.')
        for item in items:
            ref = item.get('ref') if isinstance(item, dict) else item
            reason = item.get('reason', '') if isinstance(item, dict) else ''
            if not isinstance(ref, str) or not ref.strip() or not isinstance(reason, str):
                raise DFMError(f'Invalid ref or reason in cpl.{key}.')
            ref = ref.strip()
            if ref in excludes or ref in includes:
                raise DFMError(f'Duplicate or contradictory CPL selection: {ref}')
            if key == 'excludeRefs':
                excludes[ref] = reason.strip()
            else:
                includes.add(ref)
    spec['cpl'] = {'excludeRefs': excludes, 'includeRefs': sorted(includes)}

    protected = spec.get("protectedCategories")
    if protected is None:
        protected = DEFAULT_PROTECTED_CATEGORIES
    spec["protectedCategories"] = [str(x).strip().lower() for x in protected if str(x).strip()]
    spec["allowExtendedSubstitutes"] = bool(spec.get("allowExtendedSubstitutes", False))
    spec["allowProtectedSubstitutes"] = bool(spec.get("allowProtectedSubstitutes", False))
    spec["requireJlcDevice"] = bool(spec.get("requireJlcDevice", True))
    spec["requireTargetFootprint"] = bool(spec.get("requireTargetFootprint", True))
    spec["stock"] = {"required": bool((spec.get("stock") or {}).get("required", False))}
    solver = spec.get("solver") if isinstance(spec.get("solver"), dict) else {}
    spec["solver"] = {
        "exactEnumerationLimit": max(1, int(solver.get("exactEnumerationLimit") or 20000)),
        "beamWidth": max(1, int(solver.get("beamWidth") or 300)),
    }
    search = spec.get("search") if isinstance(spec.get("search"), dict) else {}
    spec["search"] = {
        "defaultSuffix": str(search.get("defaultSuffix") if search.get("defaultSuffix") is not None else "basic"),
        "limit": max(1, min(10, int(search.get("limit") or 10))),
    }
    limits = spec.get("limits") if isinstance(spec.get("limits"), dict) else {}
    spec["limits"] = {
        "maxUniqueParts": int(limits["maxUniqueParts"]) if limits.get("maxUniqueParts") is not None else None,
        "maxUniquePerSide": limits.get("maxUniquePerSide"),
    }
    return spec


def public_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Strip internal keys before writing a spec snapshot."""
    return {k: v for k, v in spec.items() if not k.startswith("_")}


# ---------------------------------------------------------------------------
# Candidate loading and LCSC metadata
# ---------------------------------------------------------------------------


def _first_lcsc_code(*values: Any) -> str:
    for value in values:
        code = normalize_code(value)
        if is_valid_lcsc_code(code):
            return code
    return ""


def _search_device_to_candidate(device: dict[str, Any]) -> dict[str, Any] | None:
    attrs = device.get("attributes") if isinstance(device.get("attributes"), dict) else {}
    code = ""
    for key, value in attrs.items():
        if normalize_key(key) in ("lcsc", "supplierpart", "supplierid", "lcscpart"):
            code = _first_lcsc_code(value)
            if code:
                break
    if not code:
        for value in attrs.values():
            if isinstance(value, str):
                code = _first_lcsc_code(value)
                if code:
                    break
    if not code:
        return None
    footprint = device.get("footprint") if isinstance(device.get("footprint"), dict) else {}
    symbol = device.get("symbol") if isinstance(device.get("symbol"), dict) else {}
    return {
        "lcsc": code,
        "value": str(attrs.get("Value") or attrs.get("Comment") or "").strip(),
        "package": str(attrs.get("Package") or "").strip(),
        "category": str(attrs.get("Category") or attrs.get("Catalog") or "").strip(),
        "attributes": attrs,
        "jlcDeviceUuid": str(device.get("uuid") or ""),
        "symbolUuid": str(symbol.get("uuid") or ""),
        "footprintUuid": str(footprint.get("uuid") or ""),
        "jlcFootprint": str(footprint.get("displayTitle") or footprint.get("title") or "").strip(),
        "title": str(device.get("displayTitle") or device.get("title") or "").strip(),
        "description": str(device.get("description") or "").strip(),
        "jlcDeviceVerified": True,
    }


def _normalize_candidate(raw: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    if not raw.get("lcsc") and not raw.get("supplierId") and isinstance(raw.get("attributes"), dict) and raw.get("uuid"):
        search_cand = _search_device_to_candidate(raw)
        if search_cand:
            return search_cand
    code = _first_lcsc_code(raw.get("lcsc"), raw.get("supplierId"), raw.get("supplierPart"), raw.get("code"))
    if not code:
        attrs = raw.get("attributes") if isinstance(raw.get("attributes"), dict) else {}
        for value in attrs.values():
            if isinstance(value, str):
                code = _first_lcsc_code(value)
                if code:
                    break
    if not code:
        return None
    attrs = dict(raw.get("attributes") or {}) if isinstance(raw.get("attributes"), dict) else {}
    target_fp = raw.get("jlcFootprint") or raw.get("targetFootprint")
    footprint_obj = raw.get("footprint") if isinstance(raw.get("footprint"), dict) else None
    if not target_fp and footprint_obj:
        target_fp = footprint_obj.get("displayTitle") or footprint_obj.get("title")
    footprint_uuid = raw.get("footprintUuid") or (footprint_obj.get("uuid") if footprint_obj else "")
    if not footprint_uuid and isinstance(raw.get("footprint"), str):
        # In a hand-authored pool `footprint` is the expected JLCEDA footprint name.
        if not target_fp:
            target_fp = raw.get("footprint")
    jlc_device = raw.get("jlcDeviceUuid") or raw.get("deviceUuid") or ""
    value = raw.get("value")
    if value in (None, ""):
        value = attrs.get("Value") or attrs.get("Comment") or ""
    package = raw.get("package") or attrs.get("Package") or raw.get("encapStandard") or ""
    category = raw.get("category") or attrs.get("Category") or raw.get("catalogName") or ""
    cand: dict[str, Any] = {
        "lcsc": code,
        "value": str(value or "").strip(),
        "package": str(package or "").strip(),
        "category": str(category or "").strip(),
        "attributes": attrs,
        "jlcDeviceUuid": str(jlc_device or "").strip(),
        "symbolUuid": str(raw.get("symbolUuid") or "").strip(),
        "footprintUuid": str(footprint_uuid or "").strip(),
        "jlcFootprint": str(target_fp or "").strip(),
        "title": str(raw.get("title") or raw.get("displayTitle") or "").strip(),
        "description": str(raw.get("description") or "").strip(),
        "datasheet": str(raw.get("datasheet") or raw.get("pdfUrl") or "").strip(),
        "jlcDeviceVerified": bool(raw.get("jlcDeviceVerified", bool(jlc_device))),
        # Optional supplier snapshot for offline planning when LCSC network/cache is unavailable.
        "stockNumber": raw.get("stockNumber"),
        "smtLabel": raw.get("smtLabel"),
        "basic": raw.get("basic"),
        "minBuyNumber": raw.get("minBuyNumber"),
        "minPacketNumber": raw.get("minPacketNumber"),
        "currency": raw.get("currency"),
        "priceBreaks": raw.get("priceBreaks"),
        "productModel": raw.get("productModel") or "",
        "brand": raw.get("brand") or "",
        "params": raw.get("params") if isinstance(raw.get("params"), dict) else {},
        "paramList": raw.get("paramList") if isinstance(raw.get("paramList"), list) else [],
    }
    return cand


def _merge_candidate(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(existing)
    for key, value in incoming.items():
        if key == "attributes":
            merged = dict(out.get("attributes") or {})
            for ak, av in (value or {}).items():
                merged.setdefault(ak, av)
            out["attributes"] = merged
        elif isinstance(value, (list, dict)):
            if not out.get(key):
                out[key] = copy.deepcopy(value)
        elif isinstance(value, bool):
            if out.get(key) is None:
                out[key] = value
        elif (out.get(key) in (None, "")) and value not in (None, ""):
            out[key] = value
    # Prefer a verified JLCEDA link when one duplicate has it.
    if incoming.get("jlcDeviceUuid") and not existing.get("jlcDeviceUuid"):
        out["jlcDeviceUuid"] = incoming["jlcDeviceUuid"]
        out["jlcDeviceVerified"] = incoming.get("jlcDeviceVerified", True)
        for key in ("footprintUuid", "jlcFootprint", "symbolUuid"):
            if incoming.get(key):
                out[key] = incoming[key]
    return out


def _iter_candidate_records(data: Any) -> list[Any]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if "ok" in data and "value" in data:
            try:
                from .common import extract_cli_value

                data = extract_cli_value(data)
            except DFMError:
                pass
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and isinstance(data.get("groups"), list):
            records: list[Any] = []
            for group in data["groups"]:
                if isinstance(group, dict):
                    records.extend(group.get("devices") or [])
            return records
        if isinstance(data, dict) and isinstance(data.get("candidates"), list):
            return data["candidates"]
        if isinstance(data, dict) and ("lcsc" in data or "attributes" in data):
            return [data]
    return []


def load_candidates(path: str | Path | None) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Load candidate JSON/CSV and dedupe by LCSC C-code."""
    if not path:
        return {}, {"source": None, "rawRecords": 0, "validCandidates": 0, "invalidRecords": 0}
    p = Path(path)
    if not p.is_file():
        raise DFMError(f"Candidate file not found: {p}")
    raw_records: list[Any]
    if p.suffix.lower() == ".csv":
        raw_records = []
        with open(p, "r", encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                attrs = {k: v for k, v in row.items() if k not in ("lcsc", "value", "package", "category", "jlcFootprint", "jlcDeviceUuid", "footprintUuid", "symbolUuid", "title", "description") and v not in ("", None)}
                raw_records.append(
                    {
                        "lcsc": row.get("lcsc") or row.get("supplierId") or row.get("LCSC") or "",
                        "value": row.get("value") or row.get("Value") or "",
                        "package": row.get("package") or row.get("Package") or "",
                        "category": row.get("category") or "",
                        "jlcFootprint": row.get("jlcFootprint") or "",
                        "jlcDeviceUuid": row.get("jlcDeviceUuid") or "",
                        "footprintUuid": row.get("footprintUuid") or "",
                        "symbolUuid": row.get("symbolUuid") or "",
                        "title": row.get("title") or "",
                        "attributes": attrs,
                    }
                )
    else:
        raw_records = _iter_candidate_records(load_json(p))
    pool: dict[str, dict[str, Any]] = {}
    invalid = 0
    for raw in raw_records:
        cand = _normalize_candidate(raw)
        if not cand:
            invalid += 1
            continue
        code = cand["lcsc"]
        if code in pool:
            pool[code] = _merge_candidate(pool[code], cand)
        else:
            pool[code] = cand
    return pool, {
        "source": str(p),
        "rawRecords": len(raw_records),
        "validCandidates": len(pool),
        "invalidRecords": invalid,
    }


def _fallback_candidate_meta(cand: dict[str, Any]) -> dict[str, Any] | None:
    breaks_raw = cand.get("priceBreaks") or []
    breaks: list[dict[str, Any]] = []
    currency = str(cand.get("currency") or "")
    for entry in breaks_raw:
        if not isinstance(entry, dict):
            continue
        qty = entry.get("quantity", entry.get("qty", entry.get("ladder")))
        price = entry.get("price", entry.get("unitPrice", entry.get("currencyPrice")))
        try:
            qty = int(qty)
            price = float(price)
        except (TypeError, ValueError):
            continue
        if qty <= 0 or price < 0:
            continue
        currency = str(entry.get("currency") or currency)
        breaks.append({"quantity": qty, "price": price, "currency": entry.get("currency") or currency})
    if not breaks:
        return None
    smt_label = str(cand.get("smtLabel") or "").strip()
    raw_basic = cand.get("basic")
    basic: bool | None
    if isinstance(raw_basic, bool):
        basic = raw_basic
    elif isinstance(raw_basic, str):
        low = raw_basic.strip().lower()
        basic = True if low in ("true", "yes", "1", "base", "basic") else False if low in ("false", "no", "0", "expand", "extended") else None
    else:
        basic = None
    if basic is None:
        label = smt_label.upper()
        basic = True if label == "BASE" else False if label == "EXPAND" else None
    if basic is None:
        return None
    if not smt_label:
        smt_label = "BASE" if basic else "EXPAND"
    breaks.sort(key=lambda item: item["quantity"])

    def _int_or_none(value: Any) -> int | None:
        try:
            return int(value) if value is not None and value != "" else None
        except (TypeError, ValueError):
            return None

    params = {normalize_key(k): v for k, v in (cand.get("params") or {}).items()}
    params.update({normalize_key(k): v for k, v in (cand.get("attributes") or {}).items() if normalize_key(k) not in params})
    attributes = dict(params)
    if cand.get("package"):
        attributes["package"] = cand["package"]
    if cand.get("category"):
        attributes["category"] = cand["category"]
    return {
        "status": "ok",
        "lcsc": cand["lcsc"],
        "productModel": cand.get("productModel") or "",
        "title": cand.get("title") or "",
        "brand": cand.get("brand") or "",
        "category": cand.get("category") or "",
        "package": cand.get("package") or "",
        "smtLabel": smt_label,
        "basic": basic,
        "stockNumber": _int_or_none(cand.get("stockNumber")),
        "minBuyNumber": _int_or_none(cand.get("minBuyNumber")),
        "minPacketNumber": _int_or_none(cand.get("minPacketNumber")),
        "priceBreaks": breaks,
        "currency": currency,
        "params": params,
        "paramList": cand.get("paramList") or [],
        "attributes": attributes,
        "pdfUrl": cand.get("datasheet") or "",
        "fetchedAt": "",
        "source": "candidate_supplied",
    }


def _resolve_candidate_meta(
    cand: dict[str, Any],
    *,
    cache_dir: str | Path | None,
    offline: bool,
    fetcher: Callable[[str, float], dict[str, Any]] | None,
    lcsc_cache: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any] | None, str]:
    code = cand["lcsc"]
    if code not in lcsc_cache:
        lcsc_cache[code] = get_lcsc(code, cache_dir=cache_dir, offline=offline, fetcher=fetcher)
    record = lcsc_cache[code]
    if record.get("status") == "ok":
        meta = copy.deepcopy(record)
        if not meta.get("category") and cand.get("category"):
            meta["category"] = cand["category"]
        if not meta.get("package") and cand.get("package"):
            meta["package"] = cand["package"]
        return meta, str(meta.get("source") or "lcsc")
    fallback = _fallback_candidate_meta(cand)
    if fallback:
        return fallback, "candidate_supplied"
    return None, f"lcsc_{record.get('status', 'error')}: {record.get('error', 'metadata unavailable')}"


def candidate_attributes(cand: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    attrs = build_attribute_map(cand.get("attributes") or {})
    attrs.update(lcsc_attributes(meta))
    if cand.get("value"):
        attrs["value"] = cand["value"]
    if cand.get("package"):
        attrs["package"] = cand["package"]
    elif meta.get("package"):
        attrs["package"] = meta["package"]
    if cand.get("category"):
        attrs["category"] = cand["category"]
    elif meta.get("category"):
        attrs["category"] = meta["category"]
    attrs["lcsc"] = cand["lcsc"]
    if meta.get("basic") is not None:
        attrs["basic"] = bool(meta["basic"])
    return attrs


# ---------------------------------------------------------------------------
# Groups, constraints, eligibility
# ---------------------------------------------------------------------------


def _rule_matches(rule: dict[str, Any], comp: dict[str, Any]) -> bool:
    match = rule.get("match") or {}
    if not match:
        return False
    if "refs" in match:
        refs = match["refs"] if isinstance(match["refs"], list) else [match["refs"]]
        if comp["ref"] not in {str(x) for x in refs}:
            return False
    if "lcsc" in match and comp["supplierId"] != normalize_code(match["lcsc"]):
        return False
    if "lcscs" in match:
        lcscs = match["lcscs"] if isinstance(match["lcscs"], list) else [match["lcscs"]]
        if comp["supplierId"] not in {normalize_code(c) for c in lcscs}:
            return False
    if "refPrefix" in match:
        prefixes = match["refPrefix"] if isinstance(match["refPrefix"], list) else [match["refPrefix"]]
        if not any(comp["ref"].startswith(str(p)) for p in prefixes):
            return False
    if "value" in match and not scalar_equal(comp["name"], match["value"]):
        return False
    if "footprint" in match and normalize_text(comp["footprint"]) != normalize_text(match["footprint"]):
        return False
    return True


def _find_rule(comp: dict[str, Any], requirements: list[dict[str, Any]]) -> dict[str, Any] | None:
    matches = [r for r in requirements if _rule_matches(r, comp)]
    return next((r for r in matches if r.get('locked')), matches[0] if matches else None)


def _baseline_package(comp: dict[str, Any], attrs: dict[str, Any]) -> str:
    present, val = lookup_attribute(attrs, "package")
    if present and val not in (None, ""):
        return str(val)
    return str(comp.get("footprint") or "")


def build_groups(
    bom_comps: list[dict[str, Any]],
    spec: dict[str, Any],
    metas: dict[str, dict[str, Any]],
    *,
    lcsc_cache: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    grouped: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    group_meta: dict[tuple[Any, ...], dict[str, Any]] = {}
    locked_lcscs = set(spec.get("_lockedLcscs") or [])
    locked_refs = set(spec.get("_lockedRefs") or [])
    lcsc_cache = lcsc_cache if lcsc_cache is not None else {}

    for comp in bom_comps:
        code = comp["supplierId"]
        rule = _find_rule(comp, spec["requirements"])
        locked = code in locked_lcscs or comp["ref"] in locked_refs or bool(rule and rule.get("locked"))
        key = (
            code,
            comp["footprint"],
            normalize_text(comp["name"]),
            rule["id"] if rule else "",
            locked,
        )
        grouped.setdefault(key, []).append(comp)
        group_meta[key] = {"rule": rule, "locked": locked}

    ordered_keys = sorted(
        grouped.keys(),
        key=lambda k: (natural_key(grouped[k][0]["ref"]), k[0], k[2], k[3], k[4]),
    )
    groups: list[dict[str, Any]] = []
    for index, key in enumerate(ordered_keys, start=1):
        refs = sort_refs([c["ref"] for c in grouped[key]])
        comps = sorted(grouped[key], key=lambda c: natural_key(c["ref"]))
        sample = comps[0]
        code = key[0]
        info = group_meta[key]
        rule = info["rule"]
        meta = metas.get(code)
        if not meta or meta.get("status") != "ok":
            raise DFMError(f"Missing LCSC metadata for baseline part {code} ({', '.join(refs)}).")
        attrs = lcsc_attributes(meta)
        attrs.setdefault("value", sample["name"])
        if sample["name"]:
            attrs["value"] = sample["name"]
        package = _baseline_package(sample, attrs)
        if package:
            attrs["package"] = package
        constraints: dict[str, Any] = {}
        constraint_source = "strict_inferred"
        notes: list[str] = []
        if rule is not None:
            constraint_source = "spec"
            raw_constraints = rule.get("constraints") or {}
            normalized_keys = {normalize_key(k) for k in raw_constraints}
            if "value" not in normalized_keys and not rule.get("allowValueChange") and sample["name"]:
                raw_constraints = dict(raw_constraints)
                raw_constraints["value"] = {"eq": sample["name"]}
            if (
                "package" not in normalized_keys
                and "footprint" not in normalized_keys
                and not rule.get("allowFootprintChange")
                and package
            ):
                raw_constraints = dict(raw_constraints)
                raw_constraints["package"] = {"eq": package}
            constraints = copy.deepcopy(raw_constraints)
            if not constraints:
                notes.append("Rule provides no verifiable compatibility constraint; substitutes are blocked.")
            if rule.get("allowProtected"):
                notes.append("Rule explicitly allows protected-category review.")
        else:
            if meta.get("category"):
                constraints["category"] = {"eq": meta["category"]}
            if sample["name"]:
                constraints["value"] = {"eq": sample["name"]}
            if package:
                constraints["package"] = {"eq": package}
            else:
                notes.append("No package/footprint value available for a strict package guard.")
            for param in meta.get("paramList") or []:
                if param.get("isMain") and param.get("name"):
                    constraints[normalize_key(param["name"])] = {"eq": param["value"]}
        for comp in comps:
            side_id = {'top': 1, 'bottom': 2}.get(comp['layer'])
            if side_id is None or (comp['layerId'] is not None and
                    (type(comp['layerId']) is not int or comp['layerId'] != side_id)):
                raise DFMError(f"Missing or inconsistent placement side for {comp['ref']}.")
        sides = sorted({c['layer'] for c in comps})
        groups.append(
            {
                "id": f"G{index:02d}",
                "refs": refs,
                "components": comps,
                "sides": sides,
                "qtyPerBoard": len(refs),
                "baseline": {
                    "lcsc": code,
                    "comment": sample["name"],
                    "footprint": sample["footprint"],
                },
                "locked": bool(info["locked"]),
                "lockReason": _lock_reason(code, refs, spec),
                "requirementId": rule["id"] if rule else None,
                "rule": rule,
                "constraints": constraints,
                "constraintSource": constraint_source,
                "notes": notes,
                "baselineAttributes": attrs,
                "baselinePackage": package,
                "options": [],
                "rejectedCandidates": [],
            }
        )
    return groups


def _lock_reason(code: str, refs: list[str], spec: dict[str, Any]) -> str:
    for item in spec.get("locks") or []:
        if code in set(item.get("lcscs") or []) or set(refs) & set(item.get("refs") or []):
            return item.get("reason") or "Locked by specification."
    return ""


def _protected_match(category: str, protected: list[str]) -> str:
    low = str(category or "").lower()
    for word in protected:
        if not word:
            continue
        if re.search(r"[a-z0-9]", word):
            # Boundary at the start avoids matching 'rf' inside 'surface'; allowing
            # any suffix catches plurals such as 'switches' and 'sensors'.
            pattern = r"(?<![a-z0-9])" + re.escape(word).replace(r"\ ", r"[\s-]+")
            if re.search(pattern, low):
                return word
        elif word in low:
            return word
    return ""


def evaluate_options(
    group: dict[str, Any],
    candidate_pool: dict[str, dict[str, Any]],
    spec: dict[str, Any],
    *,
    cache_dir: str | Path | None,
    offline: bool,
    fetcher: Callable[[str, float], dict[str, Any]] | None,
    metas: dict[str, dict[str, Any]],
    lcsc_cache: dict[str, dict[str, Any]],
) -> None:
    code = group["baseline"]["lcsc"]
    baseline_option = {
        "lcsc": code,
        "kind": "baseline",
        "meta": metas[code],
        "attributes": group["baselineAttributes"],
        "target": {
            "lcsc": code,
            "comment": group["baseline"]["comment"],
            "footprint": group["baseline"]["footprint"],
        },
        "evidence": [],
        "risk": "baseline",
        "riskRank": 0,
        "why": "Current BOM part",
    }
    group["options"] = [baseline_option]
    group["rejectedCandidates"] = []
    if group["locked"]:
        return
    if not group["constraints"]:
        return
    cost_model = spec["costModel"]
    demand = group["qtyPerBoard"] * spec["buildQuantity"]
    currency = str(cost_model.get("currency") or metas[code].get("currency") or "").upper()
    baseline_category = str(metas[code].get("category") or group["baselineAttributes"].get("category") or "")
    protected_words = spec["protectedCategories"]
    base_protected = _protected_match(baseline_category, protected_words)
    rule = group.get("rule") or {}
    protected_allowed = bool(spec.get("allowProtectedSubstitutes") or rule.get("allowProtected"))

    for cand_code in sorted(candidate_pool.keys(), key=natural_key):
        if cand_code == code:
            continue
        cand = candidate_pool[cand_code]
        meta, meta_source = _resolve_candidate_meta(
            cand, cache_dir=cache_dir, offline=offline, fetcher=fetcher, lcsc_cache=lcsc_cache
        )
        reasons: list[str] = []
        if meta is None:
            group["rejectedCandidates"].append({"lcsc": cand_code, "reasons": [meta_source]})
            continue
        metas.setdefault(cand_code, meta)
        attrs = candidate_attributes(cand, meta)
        evidence: list[dict[str, Any]] = []
        all_constraints_ok = True
        for key, cspec in group["constraints"].items():
            present, actual = lookup_attribute(attrs, key)
            ok, reason = evaluate_constraint(present, actual, cspec)
            evidence.append(
                {
                    "attribute": key,
                    "constraint": describe_constraint(cspec),
                    "actual": actual if present else None,
                    "passed": bool(ok),
                    "result": reason,
                }
            )
            if not ok:
                all_constraints_ok = False
        if not all_constraints_ok:
            bad = [f"{e['attribute']}:{e['result']}" for e in evidence if not e["passed"]]
            reasons.append("constraint_failed[" + ", ".join(bad) + "]")
        is_existing_bom_part = bool(cand.get("existingInBom"))
        if meta.get("basic") is not True and not spec["allowExtendedSubstitutes"] and not is_existing_bom_part:
            if meta.get("basic") is False:
                reasons.append("not_basic_part")
            else:
                reasons.append("basic_tier_unknown")
        if not meta.get("priceBreaks"):
            reasons.append("missing_price_breaks")
        cand_currency = str(meta.get("currency") or "").upper()
        if currency and cand_currency and currency != cand_currency:
            reasons.append(f"currency_mismatch({cand_currency}!={currency})")
        if cost_model.get("stockRequired", True):
            stock = meta.get("stockNumber")
            needed = required_units(demand, cost_model)
            if stock is None:
                reasons.append("missing_stock")
            elif int(stock) < needed:
                reasons.append(f"insufficient_stock({stock}<{needed})")
        if spec.get("requireJlcDevice", True) and not cand.get("jlcDeviceUuid") and not is_existing_bom_part:
            reasons.append("missing_jlc_device_uuid")
        if spec.get("requireTargetFootprint", True) and not cand.get("jlcFootprint"):
            reasons.append("missing_jlc_target_footprint")
        cand_category = str(meta.get("category") or cand.get("category") or "")
        cand_protected = _protected_match(cand_category, protected_words) or base_protected
        if cand_protected and not protected_allowed:
            reasons.append(f"protected_category({cand_protected})")
        quote = quote_purchase(meta, demand, cost_model)
        if quote.get("netCost") is None:
            reasons.append("missing_price_breaks")
        quote_currency = str(quote.get("currency") or "").upper()
        if currency and quote_currency and currency != quote_currency:
            reasons.append(f"currency_mismatch({quote_currency}!={currency})")
        if reasons:
            group["rejectedCandidates"].append(
                {
                    "lcsc": cand_code,
                    "reasons": reasons,
                    "metaSource": meta_source,
                    "constraintsPassed": all_constraints_ok,
                }
            )
            continue
        value = cand.get("value") or attrs.get("value") or group["baseline"]["comment"]
        target_footprint = cand.get("jlcFootprint") or group["baseline"]["footprint"]
        footprint_change = normalize_text(target_footprint) != normalize_text(group["baseline"]["footprint"])
        risk_flags: list[str] = []
        if group["constraintSource"] == "strict_inferred":
            risk_flags.append("constraints_inferred_from_lcsc_main_params")
        if footprint_change:
            risk_flags.append("jlc_footprint_changes_recheck_pads_and_placement")
        if rule.get("allowValueChange"):
            risk_flags.append("value_change_allowed_by_rule")
        if rule.get("allowFootprintChange"):
            risk_flags.append("package_change_allowed_by_rule")
        if protected_allowed and cand_protected:
            risk_flags.append("protected_category_allowed_by_rule")
        if is_existing_bom_part:
            risk_flags.append("existing_bom_part_consolidation")
        why_parts = []
        from_basic = metas[code].get("basic")
        if is_existing_bom_part:
            why_parts.append("already-used BOM part (feeder consolidation)")
        elif meta.get("basic") is True and from_basic is False:
            why_parts.append("converts Extended part to Basic")
        elif meta.get("basic") is True:
            why_parts.append("Basic in-stock part")
        if quote.get("unitPrice") is not None:
            why_parts.append(
                f"ladder price {quote['unitPrice']:.6g} {quote.get('currency') or ''} at qty {quote['purchaseQty']} ({quote['requiredQty']} required)"
            )
        group["options"].append(
            {
                "lcsc": cand_code,
                "kind": "substitute",
                "meta": meta,
                "attributes": attrs,
                "target": {
                    "lcsc": cand_code,
                    "comment": value,
                    "footprint": target_footprint,
                },
                "evidence": evidence,
                "stockNumber": meta.get("stockNumber"),
                "metaSource": meta_source,
                "jlcDeviceUuid": cand.get("jlcDeviceUuid") or "",
                "jlcFootprintUuid": cand.get("footprintUuid") or "",
                "targetFootprintChanged": footprint_change,
                "risk": "engineering_review" if risk_flags else "standard",
                "riskFlags": risk_flags,
                "riskRank": 1 + len(risk_flags),
                "why": "; ".join(why_parts),
            }
        )


# ---------------------------------------------------------------------------
# Cost evaluation and optimization
# ---------------------------------------------------------------------------


def evaluate_selection(
    selection: dict[str, dict[str, Any]],
    groups: list[dict[str, Any]],
    build_qty: int,
    cost_model: dict[str, Any],
    *,
    baseline_slots: set[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    groups_by_id = {g["id"]: g for g in groups}
    demand_by_code: dict[str, int] = {}
    slots: set[tuple[str, str]] = set()
    option_by_code: dict[str, dict[str, Any]] = {}
    risk_rank = 0
    for gid, option in selection.items():
        group = groups_by_id.get(gid)
        if group is None:
            continue
        code = option["lcsc"]
        demand_by_code[code] = demand_by_code.get(code, 0) + int(group["qtyPerBoard"]) * int(build_qty)
        option_by_code.setdefault(code, option)
        for side in group.get("sides") or []:
            if side in ("top", "bottom"):
                slots.add((code, side))
        risk_rank += int(option.get("riskRank") or 0)

    loaded_slots = {(item["lcsc"], item["side"]) for item in cost_model.get("lineState") or []}
    baseline_slots = baseline_slots if baseline_slots is not None else set(selection_slots(selection, groups))

    purchase_cost = 0.0
    rows: list[dict[str, Any]] = []
    error = None
    for code in sorted(demand_by_code.keys(), key=natural_key):
        option = option_by_code[code]
        meta = option["meta"]
        quote = quote_purchase(meta, demand_by_code[code], cost_model)
        if quote.get("netCost") is None:
            error = f"missing price break for {code}"
            purchase_cost = math.nan
        elif not math.isnan(purchase_cost):
            purchase_cost += float(quote["netCost"])
        rows.append(
            {
                "lcsc": code,
                "demand": demand_by_code[code],
                "sides": sorted({side for c, side in slots if c == code}),
                "basic": meta.get("basic"),
                "stockNumber": meta.get("stockNumber"),
                "productModel": meta.get("productModel") or "",
                "brand": meta.get("brand") or "",
                "quote": quote,
            }
        )
    feeder_load = len(slots - loaded_slots) * float(cost_model.get("feederLoadCost") or 0.0)
    unloaded = (baseline_slots & loaded_slots) - slots
    feeder_unload = len(unloaded) * float(cost_model.get("feederUnloadCost") or 0.0)
    extended_count = sum(1 for row in rows if row["basic"] is False)
    basic_count = sum(1 for row in rows if row["basic"] is True)
    unknown_basic = sum(1 for row in rows if row["basic"] is None)
    extended_fee = extended_count * float(cost_model.get("extendedPartFee") or 0.0)
    reel_setup = len(rows) * float(cost_model.get("reelSetupCost") or 0.0)
    total_fixed = feeder_load + feeder_unload + extended_fee + reel_setup
    total_cost = math.nan if error else purchase_cost + total_fixed
    return {
        "totalCost": total_cost,
        "purchaseCost": purchase_cost,
        "feederLoadCost": feeder_load,
        "feederUnloadCost": feeder_unload,
        "extendedPartFee": extended_fee,
        "reelSetupCost": reel_setup,
        "fixedCost": total_fixed,
        "uniqueParts": len(rows),
        "feederPositions": len(slots),
        "sideFeederPositions": {side: sum(1 for _, s in slots if s == side) for side in ("top", "bottom")},
        "uniquePartsBySide": {
            side: len({code for code, s in slots if s == side}) for side in ("top", "bottom")
        },
        "basicParts": basic_count,
        "extendedParts": extended_count,
        "unknownBasicParts": unknown_basic,
        "parts": rows,
        "error": error,
        "riskRank": risk_rank,
    }


def selection_slots(selection: dict[str, dict[str, Any]], groups: list[dict[str, Any]]) -> set[tuple[str, str]]:
    groups_by_id = {g["id"]: g for g in groups}
    slots: set[tuple[str, str]] = set()
    for gid, option in selection.items():
        group = groups_by_id.get(gid)
        if group is None:
            continue
        for side in group.get("sides") or []:
            if side in ("top", "bottom"):
                slots.add((option["lcsc"], side))
    return slots


def _score(evaluation: dict[str, Any]) -> tuple[Any, ...]:
    total = evaluation["totalCost"]
    if total is None or (isinstance(total, float) and math.isnan(total)):
        return (math.inf, 10**9, 10**9, 10**9)
    return (
        round(float(total), 9),
        int(evaluation["uniqueParts"]),
        int(evaluation["feederPositions"]),
        int(evaluation.get("riskRank") or 0),
    )


def _connected_components(groups: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    by_id = {g["id"]: g for g in groups}
    parent = {gid: gid for gid in by_id}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    code_first: dict[str, str] = {}
    for g in groups:
        for code in {o["lcsc"] for o in g["options"]}:
            if code in code_first:
                union(g["id"], code_first[code])
            else:
                code_first[code] = g["id"]
    buckets: dict[str, list[dict[str, Any]]] = {}
    for g in groups:
        buckets.setdefault(find(g["id"]), []).append(g)
    return [buckets[k] for k in sorted(buckets, key=lambda r: natural_key(min(g["id"] for g in buckets[r])))]


def _component_slots(selection: dict[str, dict[str, Any]], groups: list[dict[str, Any]]) -> set[tuple[str, str]]:
    return selection_slots(selection, groups)


def _solve_component(
    comp_groups: list[dict[str, Any]],
    build_qty: int,
    cost_model: dict[str, Any],
    spec: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    baseline_selection = {g["id"]: g["options"][0] for g in comp_groups}
    baseline_slots = _component_slots(baseline_selection, comp_groups)
    baseline_eval = evaluate_selection(
        baseline_selection, comp_groups, build_qty, cost_model, baseline_slots=baseline_slots
    )
    baseline_score = _score(baseline_eval)
    option_lists = [g["options"] for g in comp_groups]
    product = 1
    for opts in option_lists:
        product *= len(opts)
    limit = int(spec["solver"]["exactEnumerationLimit"])
    beam_width = int(spec["solver"]["beamWidth"])
    evaluated = 0
    method = "exact" if product <= limit else "heuristic_beam"
    best_selection = baseline_selection
    best_score = baseline_score
    best_eval = baseline_eval

    if product <= limit:
        for combo in itertools.product(*option_lists):
            selection = {g["id"]: opt for g, opt in zip(comp_groups, combo)}
            ev = evaluate_selection(
                selection, comp_groups, build_qty, cost_model, baseline_slots=baseline_slots
            )
            evaluated += 1
            score = _score(ev)
            if score < best_score:
                best_score = score
                best_selection = selection
                best_eval = ev
    else:
        # Beam search: order by fewest options first, keep the best partial states by
        # the same cost/uniqueness score used at the end.
        ordered = sorted(comp_groups, key=lambda g: (len(g["options"]), natural_key(g["id"])))
        states: list[tuple[dict[str, dict[str, Any]], tuple[Any, ...]]] = [({}, (0.0, 0, 0, 0))]
        for group in ordered:
            next_states: list[tuple[dict[str, dict[str, Any]], tuple[Any, ...]]] = []
            for partial, _ in states:
                for opt in group["options"]:
                    cand_sel = dict(partial)
                    cand_sel[group["id"]] = opt
                    subset_groups = [g for g in ordered if g["id"] in cand_sel]
                    # Partial beam scoring ignores unload credits/debits; the chosen
                    # full state is re-evaluated with the real final baseline slots.
                    ev = evaluate_selection(cand_sel, subset_groups, build_qty, cost_model, baseline_slots=set())
                    evaluated += 1
                    next_states.append((cand_sel, _score(ev)))
            next_states.sort(key=lambda item: item[1])
            states = next_states[:beam_width]
        if states:
            full_selection = states[0][0]
            # Re-evaluate the chosen full state against all component baseline slots.
            full_eval = evaluate_selection(
                full_selection, comp_groups, build_qty, cost_model, baseline_slots=baseline_slots
            )
            full_score = _score(full_eval)
            if full_score < best_score:
                best_score = full_score
                best_selection = full_selection
                best_eval = full_eval

    return best_selection, {
        "groups": [g["id"] for g in comp_groups],
        "optionProduct": product,
        "method": method,
        "evaluatedStates": evaluated,
        "improved": _score(best_eval) < baseline_score,
    }


def optimize_selection(
    groups: list[dict[str, Any]], spec: dict[str, Any]
) -> tuple[dict[str, dict[str, Any]], dict[str, Any], list[str]]:
    build_qty = spec["buildQuantity"]
    cost_model = spec["costModel"]
    baseline_selection = {g["id"]: g["options"][0] for g in groups}
    selection = dict(baseline_selection)
    components = _connected_components(groups)
    solver_reports: list[dict[str, Any]] = []
    for comp_groups in components:
        best, report = _solve_component(comp_groups, build_qty, cost_model, spec)
        solver_reports.append(report)
        if report["improved"]:
            for gid, opt in best.items():
                selection[gid] = opt
    # Never accept a global solution worse than the unchanged BOM.
    all_baseline_slots = selection_slots(baseline_selection, groups)
    baseline_eval = evaluate_selection(
        baseline_selection, groups, build_qty, cost_model, baseline_slots=all_baseline_slots
    )
    optimized_eval = evaluate_selection(selection, groups, build_qty, cost_model, baseline_slots=all_baseline_slots)
    warnings: list[str] = []
    if _score(optimized_eval) > _score(baseline_eval):
        selection = dict(baseline_selection)
        optimized_eval = baseline_eval
        warnings.append("Optimizer candidate was worse than baseline; reverted to the unchanged BOM.")

    # Optional limits: if exceeded, revert changed components from least to most valuable.
    limits = spec.get("limits") or {}
    max_unique = limits.get("maxUniqueParts")
    max_side = limits.get("maxUniquePerSide")
    if isinstance(max_side, dict):
        max_side = {s: int(max_side[s]) for s in ("top", "bottom") if max_side.get(s) is not None}
    elif max_side is not None:
        try:
            max_side = {"top": int(max_side), "bottom": int(max_side)}
        except (TypeError, ValueError):
            max_side = None

    def limit_violations(ev: dict[str, Any]) -> list[str]:
        bad: list[str] = []
        if max_unique is not None and ev["uniqueParts"] > int(max_unique):
            bad.append(f"uniqueParts={ev['uniqueParts']}>{int(max_unique)}")
        if isinstance(max_side, dict):
            for side, cap in max_side.items():
                if ev["uniquePartsBySide"].get(side, 0) > cap:
                    bad.append(f"uniqueParts.{side}={ev['uniquePartsBySide'].get(side, 0)}>{cap}")
        return bad

    violations = limit_violations(optimized_eval)
    if violations and _score(optimized_eval) != _score(baseline_eval):
        changed_components = []
        for report in solver_reports:
            if report["improved"]:
                cgroups = [g for g in groups if g["id"] in report["groups"]]
                before = evaluate_selection(
                    {g["id"]: baseline_selection[g["id"]] for g in cgroups},
                    cgroups,
                    build_qty,
                    cost_model,
                    baseline_slots=_component_slots(
                        {g["id"]: baseline_selection[g["id"]] for g in cgroups}, cgroups
                    ),
                )["totalCost"]
                after = evaluate_selection(
                    {g["id"]: selection[g["id"]] for g in cgroups},
                    cgroups,
                    build_qty,
                    cost_model,
                    baseline_slots=_component_slots(
                        {g["id"]: baseline_selection[g["id"]] for g in cgroups}, cgroups
                    ),
                )["totalCost"]
                changed_components.append((before - after, report["groups"]))
        changed_components.sort(key=lambda item: item[0])
        for _, gids in changed_components:
            for gid in gids:
                selection[gid] = baseline_selection[gid]
            for report in solver_reports:
                if report["groups"] == gids:
                    report["improved"] = False
                    report["limitReverted"] = True
            optimized_eval = evaluate_selection(
                selection, groups, build_qty, cost_model, baseline_slots=all_baseline_slots
            )
            violations = limit_violations(optimized_eval)
            if not violations:
                break
        warnings.append("Global unique-part limits changed the optimized selection.")
    if limit_violations(optimized_eval) and not limit_violations(baseline_eval):
        selection = dict(baseline_selection)
        optimized_eval = baseline_eval
        warnings.append("Optimized plan exceeded configured unique-part limits; reverted to baseline.")
    if limit_violations(baseline_eval):
        warnings.append("Baseline itself exceeds configured unique-part limits: " + "; ".join(limit_violations(baseline_eval)))

    solver_info = {
        "components": solver_reports,
        "exactComponents": sum(1 for r in solver_reports if r["method"] == "exact"),
        "heuristicComponents": sum(1 for r in solver_reports if r["method"] != "exact"),
        "evaluatedStates": sum(r["evaluatedStates"] for r in solver_reports),
    }
    return selection, {"baseline": baseline_eval, "optimized": optimized_eval}, warnings, solver_info


# ---------------------------------------------------------------------------
# Plan assembly
# ---------------------------------------------------------------------------


def _part_signature(code: str, meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "lcsc": code,
        "basic": meta.get("basic"),
        "productModel": meta.get("productModel") or "",
        "brand": meta.get("brand") or "",
        "stockNumber": meta.get("stockNumber"),
        "minBuyNumber": meta.get("minBuyNumber"),
        "minPacketNumber": meta.get("minPacketNumber"),
        "currency": meta.get("currency") or "",
        "datasheet": meta.get("datasheet") or meta.get("pdfUrl") or "",
    }


def _fixed_totals():
    return {
        "uniqueParts": 0,
        "feederPositions": 0,
        "basicParts": 0,
        "extendedParts": 0,
        "monetary": True,
    }


def _explain_why(group: dict[str, Any], to_option: dict[str, Any], baseline_meta: dict[str, Any], selected: dict[str, Any], groups: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    to_meta = to_option["meta"]
    if baseline_meta.get("basic") is False and to_meta.get("basic") is True:
        parts.append("Extended -> Basic part")
    elif to_meta.get("basic") is True:
        parts.append("Basic in-stock part")
    if to_option.get("targetFootprintChanged"):
        parts.append("JLCEDA footprint changes; verify pads/placement")
    sharing = sum(1 for g in groups if selected.get(g["id"], g["options"][0])["lcsc"] == to_option["lcsc"])
    if sharing > 1:
        parts.append(f"shared by {sharing} BOM groups (fewer unique feeders)")
    if group["constraintSource"] == "strict_inferred":
        parts.append("strict equality inferred from LCSC main parameters")
    else:
        parts.append("explicit spec constraints passed")
    if to_option.get("riskFlags"):
        parts.append("review flags: " + ", ".join(to_option["riskFlags"]))
    return "; ".join(parts)


def _planning_inputs(export: dict[str, Any], spec: dict[str, Any]) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Validate the baseline before generating queries or looking up prices."""
    identity, missing_links, conflicts = export_identity(export)
    missing = [key for key, value in identity.items() if not value.strip()] + missing_links
    if missing or conflicts:
        raise DFMError(f'Missing or inconsistent planning identity: {", ".join(missing + conflicts)}.')
    for key, expected in spec['identity'].items():
        if expected and expected != identity[key]:
            raise DFMError(f"Export {key} does not match the planning spec.")
    comps = normalize_export_components(export)
    refs_seen: dict[str, int] = {}
    for comp in comps:
        if comp["ref"]:
            refs_seen[comp["ref"]] = refs_seen.get(comp["ref"], 0) + 1
    duplicate_refs = sorted([r for r, n in refs_seen.items() if n > 1], key=natural_key)
    if duplicate_refs:
        raise DFMError(f"Duplicate PCB designators in export: {', '.join(duplicate_refs)}")
    bom_comps = [c for c in comps if c["addIntoBom"]]
    if not bom_comps:
        raise DFMError("No components with addIntoBom=true were found in the manufacturing export.")
    bom_comps.sort(key=lambda c: natural_key(c["ref"]))
    signatures = {}
    for comp in bom_comps:
        ref, code = comp['ref'], comp['supplierId']
        if not ref:
            raise DFMError('PCB component with an empty designator cannot be planned.')
        if not is_valid_lcsc_code(code):
            raise DFMError(f'Component {ref} has no valid LCSC C-code.')
        if not comp['footprint']:
            raise DFMError(f'{ref}: footprint is empty.')
        signature = (normalize_text(comp['footprint']), normalize_text(comp['name']))
        if signatures.setdefault(code, signature) != signature:
            raise DFMError(f'LCSC {code} has conflicting footprint/comment values at {ref}.')
    return identity, bom_comps


def build_plan(
    raw_or_value: dict[str, Any],
    raw_spec: dict[str, Any] | None,
    *,
    candidates_path: str | Path | None = None,
    cache_dir: str | Path | None = None,
    offline: bool = False,
    fetcher: Callable[[str, float], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    export = unwrap_export(raw_or_value)
    spec = normalize_spec(raw_spec)
    identity, bom_comps = _planning_inputs(export, spec)

    cost_model = spec["costModel"]
    build_qty = spec["buildQuantity"]
    candidate_pool, candidate_stats = load_candidates(candidates_path)

    # ---- Resolve LCSC metadata for all baseline parts first ----
    lcsc_cache: dict[str, dict[str, Any]] = {}
    metas: dict[str, dict[str, Any]] = {}
    data_errors: list[str] = []
    for code in sorted({c["supplierId"] for c in bom_comps}, key=natural_key):
        record = get_lcsc(code, cache_dir=cache_dir, offline=offline, fetcher=fetcher)
        lcsc_cache[code] = record
        if record.get("status") != "ok":
            data_errors.append(f"{code}: {record.get('status')} ({record.get('error', 'no details')})")
        else:
            metas[code] = record
    if data_errors:
        raise DFMError(
            "Missing LCSC metadata for baseline BOM parts: "
            + "; ".join(data_errors)
            + ". Run online once with --lcsc-cache <dir>, or supply cached detail records."
        )
    baseline_currencies = {
        str(m.get("currency") or "").upper() for m in metas.values() if m.get("currency")
    }
    if len(baseline_currencies) > 1:
        raise DFMError(f"Baseline LCSC parts use mixed currencies: {sorted(baseline_currencies)}.")
    target_currency = str(cost_model.get("currency") or (next(iter(baseline_currencies)) if baseline_currencies else "")).upper()
    if target_currency:
        cost_model["currency"] = target_currency
    for code, meta in metas.items():
        meta_currency = str(meta.get("currency") or "").upper()
        if target_currency and meta_currency and meta_currency != target_currency:
            raise DFMError(
                f"Baseline part {code} price currency {meta_currency} does not match spec/currency {target_currency}."
            )
        if not meta.get("priceBreaks"):
            raise DFMError(f"Baseline part {code} has no LCSC price breaks; cannot evaluate cost.")

    groups = build_groups(bom_comps, spec, metas, lcsc_cache=lcsc_cache)

    # Existing BOM parts are valid consolidation targets even if they were not
    # returned by a keyword search: sharing one already-approved LCSC part can
    # remove a feeder slot and an Extended-part fee without adding a new part.
    existing_pool: dict[str, dict[str, Any]] = {}
    for group in groups:
        code = group["baseline"]["lcsc"]
        if code in existing_pool:
            continue
        existing_pool[code] = {
            "lcsc": code,
            "value": group["baseline"]["comment"],
            "package": group["baselinePackage"],
            "category": metas[code].get("category") or "",
            "attributes": {
                "value": group["baseline"]["comment"],
                "package": group["baselinePackage"],
                **lcsc_attributes(metas[code]),
            },
            "jlcDeviceUuid": "",
            "jlcFootprint": group["baseline"]["footprint"],
            "title": "Existing BOM part",
            "description": "Already used on this BOM; available as a consolidation target.",
            "existingInBom": True,
        }
    option_pool = {**existing_pool, **candidate_pool}
    for group in groups:
        evaluate_options(
            group,
            option_pool,
            spec,
            cache_dir=cache_dir,
            offline=offline,
            fetcher=fetcher,
            metas=metas,
            lcsc_cache=lcsc_cache,
        )

    selection, evaluations, opt_warnings, solver_info = optimize_selection(groups, spec)
    baseline_eval = evaluations["baseline"]
    optimized_eval = evaluations["optimized"]
    baseline_selection = {g["id"]: g["options"][0] for g in groups}
    _ = baseline_selection  # clarity: baseline is options[0] everywhere

    baseline_signature: dict[str, Any] = {}
    target_signature: dict[str, Any] = {}
    for group in groups:
        base = group["baseline"]
        for comp in group["components"]:
            baseline_signature[comp["ref"]] = dict(base)
        chosen = selection.get(group["id"], group["options"][0])
        for comp in group["components"]:
            target_signature[comp["ref"]] = dict(chosen["target"])

    changes: list[dict[str, Any]] = []
    change_index = 0
    total_purchase_savings = float(baseline_eval["purchaseCost"]) - float(optimized_eval["purchaseCost"])
    for group in groups:
        chosen = selection.get(group["id"], group["options"][0])
        if chosen["lcsc"] == group["baseline"]["lcsc"]:
            continue
        change_index += 1
        from_meta = metas[group["baseline"]["lcsc"]]
        to_meta = chosen["meta"]
        usage = group["qtyPerBoard"] * build_qty
        from_quote = quote_purchase(from_meta, usage, cost_model)
        to_quote = quote_purchase(to_meta, usage, cost_model)
        changes.append(
            {
                "id": f"CH{change_index:02d}",
                "groupId": group["id"],
                "refs": group["refs"],
                "sides": group["sides"],
                "qtyPerBoard": group["qtyPerBoard"],
                "buildQuantity": build_qty,
                "from": {
                    **_part_signature(group["baseline"]["lcsc"], from_meta),
                    "comment": group["baseline"]["comment"],
                    "footprint": group["baseline"]["footprint"],
                },
                "to": {
                    **chosen["target"],
                    **_part_signature(chosen["lcsc"], to_meta),
                    "jlcDeviceUuid": chosen.get("jlcDeviceUuid") or "",
                    "jlcFootprintUuid": chosen.get("jlcFootprintUuid") or "",
                    "metaSource": chosen.get("metaSource") or to_meta.get("source") or "",
                },
                "targetFootprintChanged": bool(chosen.get("targetFootprintChanged")),
                "compatibilitySource": group["constraintSource"],
                "requirementId": group["requirementId"],
                "constraints": group["constraints"],
                "evidence": chosen.get("evidence") or [],
                "risk": chosen.get("risk") or "standard",
                "riskFlags": chosen.get("riskFlags") or [],
                "why": _explain_why(group, chosen, from_meta, selection, groups),
                "economics": {
                    "currency": cost_model.get("currency") or to_meta.get("currency") or "",
                    "standaloneQty": usage,
                    "from": from_quote,
                    "to": to_quote,
                    "purchaseSavings": (
                        None
                        if from_quote.get("netCost") is None or to_quote.get("netCost") is None
                        else float(from_quote["netCost"]) - float(to_quote["netCost"])
                    ),
                },
                "approvalRequired": True,
            }
        )

    warnings = list(opt_warnings)
    if all(
        float(cost_model.get(key) or 0.0) == 0.0
        for key in ("feederLoadCost", "feederUnloadCost", "extendedPartFee", "reelSetupCost")
    ):
        warnings.append(
            "All setup/feeder/extended-part fees are zero in costModel; only purchase cost and tie-break unique-part count drive the plan."
        )
    if not cost_model.get("lineState"):
        warnings.append(
            "No loaded-line state was supplied; every feeder slot is treated as requiring a load/setup."
        )
    for group in groups:
        if group["locked"]:
            continue
        if group["constraintSource"] == "strict_inferred":
            continue
        for note in group["notes"]:
            warnings.append(f"{group['id']} ({', '.join(group['refs'])}): {note}")
    if candidate_stats["invalidRecords"]:
        warnings.append(f"{candidate_stats['invalidRecords']} candidate records were invalid or missing an LCSC C-code.")

    status = "PROPOSED_AWAITING_APPROVAL" if changes else "NO_CHANGE_RECOMMENDED"

    def _summary(ev: dict[str, Any]) -> dict[str, Any]:
        return {
            "currency": cost_model.get("currency") or "",
            "totalCost": ev["totalCost"],
            "purchaseCost": ev["purchaseCost"],
            "feederLoadCost": ev["feederLoadCost"],
            "feederUnloadCost": ev["feederUnloadCost"],
            "extendedPartFee": ev["extendedPartFee"],
            "reelSetupCost": ev["reelSetupCost"],
            "fixedCost": ev["fixedCost"],
            "uniqueParts": ev["uniqueParts"],
            "feederPositions": ev["feederPositions"],
            "sideFeederPositions": ev["sideFeederPositions"],
            "uniquePartsBySide": ev["uniquePartsBySide"],
            "basicParts": ev["basicParts"],
            "extendedParts": ev["extendedParts"],
            "unknownBasicParts": ev["unknownBasicParts"],
            "parts": ev["parts"],
        }

    baseline_summary = _summary(baseline_eval)
    optimized_summary = _summary(optimized_eval)
    total_savings = float(baseline_eval["totalCost"]) - float(optimized_eval["totalCost"])
    savings = {
        "totalCost": total_savings,
        "purchaseCost": total_purchase_savings if changes else 0.0,
        "feederLoadCost": float(baseline_eval["feederLoadCost"]) - float(optimized_eval["feederLoadCost"]),
        "feederUnloadCost": float(baseline_eval["feederUnloadCost"]) - float(optimized_eval["feederUnloadCost"]),
        "extendedPartFee": float(baseline_eval["extendedPartFee"]) - float(optimized_eval["extendedPartFee"]),
        "reelSetupCost": float(baseline_eval["reelSetupCost"]) - float(optimized_eval["reelSetupCost"]),
        "uniqueParts": int(baseline_eval["uniqueParts"]) - int(optimized_eval["uniqueParts"]),
        "feederPositions": int(baseline_eval["feederPositions"]) - int(optimized_eval["feederPositions"]),
        "extendedParts": int(baseline_eval["extendedParts"]) - int(optimized_eval["extendedParts"]),
    }

    groups_out = []
    for group in groups:
        chosen = selection.get(group["id"], group["options"][0])
        groups_out.append(
            {
                "id": group["id"],
                "refs": group["refs"],
                "sides": group["sides"],
                "qtyPerBoard": group["qtyPerBoard"],
                "locked": group["locked"],
                "lockReason": group["lockReason"],
                "requirementId": group["requirementId"],
                "constraintSource": group["constraintSource"],
                "constraints": group["constraints"],
                "notes": group["notes"],
                "baseline": group["baseline"],
                "selectedLcsc": chosen["lcsc"],
                "changed": chosen["lcsc"] != group["baseline"]["lcsc"],
                "options": [
                    {
                        "lcsc": opt["lcsc"],
                        "kind": opt["kind"],
                        "value": opt["target"]["comment"],
                        "jlcFootprint": opt["target"]["footprint"],
                        "basic": opt["meta"].get("basic"),
                        "stockNumber": opt["meta"].get("stockNumber"),
                        "productModel": opt["meta"].get("productModel") or "",
                        "brand": opt["meta"].get("brand") or "",
                        "why": opt.get("why") or "",
                        "risk": opt.get("risk") or "",
                        "riskFlags": opt.get("riskFlags") or [],
                        "evidence": opt.get("evidence") or [],
                    }
                    for opt in group["options"]
                ],
                "rejectedCandidates": group["rejectedCandidates"],
            }
        )

    plan = {
        "schemaVersion": 1,
        "kind": "bom-dfm-substitution-plan",
        "generatedAt": now_iso(),
        "generator": "easyeda-pro-bom-dfm",
        "status": status,
        "requiresApproval": bool(changes),
        "approval": None,
        "revision": spec["revision"],
        "buildQuantity": build_qty,
        "currency": cost_model.get("currency") or "",
        "spec": public_spec(spec),
        "identity": identity,
        "candidateStats": candidate_stats,
        "metadataSources": {
            code: {
                "source": rec.get("source") or "",
                "servedFrom": rec.get("servedFrom") or "",
                "fetchedAt": rec.get("fetchedAt") or "",
                "fromCache": rec.get("servedFrom") == "cache",
            }
            for code, rec in sorted(lcsc_cache.items(), key=lambda kv: natural_key(kv[0]))
            if rec.get("status") == "ok"
        },
        "baseline": baseline_summary,
        "optimized": optimized_summary,
        "savings": savings,
        "changes": changes,
        "groups": groups_out,
        "warnings": warnings,
        "solver": {
            **solver_info,
            "note": "Component solutions are exact when the option product is within exactEnumerationLimit; otherwise they are best-found beam-search results, not proven globally optimal.",
        },
        "baselineSignature": baseline_signature,
        "targetSignature": target_signature,
        "notes": [
            "Every BOM/part change requires explicit human approval before execution.",
            "planId binds the design identity, revision, build quantity, part signatures and proposed changes.",
            "LCSC stock references are an instant snapshot and must be re-checked at order time.",
            "Fees and stock rules come from the supplied spec; they are not vendor quotes.",
        ],
    }
    plan['planId'] = compute_plan_id(plan)
    return plan


def compute_plan_id(plan: dict[str, Any]) -> str:
    core = {
        "schemaVersion": plan.get("schemaVersion"),
        "identity": plan.get("identity"),
        "changes": plan.get("changes"),
        "revision": plan.get("revision") or "",
        "buildQuantity": plan.get("buildQuantity"),
        "baselineSignature": plan.get("baselineSignature") or {},
        "targetSignature": plan.get("targetSignature") or {},
    }
    return sha256_json(core)


def approval_digest(plan: dict[str, Any]) -> str:
    return sha256_json(
        {
            "planId": plan.get("planId"),
            "changes": [
                {
                    "id": c.get("id"),
                    "refs": c.get("refs"),
                    "from": (c.get("from") or {}).get("lcsc"),
                    "to": (c.get("to") or {}).get("lcsc"),
                }
                for c in plan.get("changes") or []
            ],
        }
    )


def verify_plan_integrity(plan: dict[str, Any], *, require_approval: bool = True) -> None:
    if not isinstance(plan, dict) or plan.get("kind") != "bom-dfm-substitution-plan":
        raise DFMError("Not an easyeda-pro-bom-dfm substitution plan.")
    identity = plan.get('identity')
    if (not isinstance(identity, dict) or any(not isinstance(identity.get(k), str) or not identity[k].strip()
            for k in ('projectUuid', 'boardUuid', 'pcbUuid'))):
        raise DFMError('Approval requires project, board and PCB identity.')
    if (not isinstance(plan.get('revision'), str) or not plan['revision'].strip()
            or type(plan.get('buildQuantity')) is not int or plan['buildQuantity'] < 1):
        raise DFMError('Approval requires a revision and positive integer build quantity.')
    expected = compute_plan_id(plan)
    if plan.get("planId") != expected:
        raise DFMError("Plan content no longer matches planId (target/baseline signature or metadata was edited).")
    if require_approval:
        approval = plan.get("approval")
        if not isinstance(approval, dict) or approval.get("planId") != expected:
            raise DFMError("Approved plan is missing a matching approval record.")
        if not isinstance(approval.get('approvedBy'), str) or not approval['approvedBy'].strip():
            raise DFMError("Approval record is missing approvedBy.")
        if not valid_timestamp(approval.get('approvedAt')):
            raise DFMError('Approval requires an ISO approvedAt timestamp with a time zone.')
        if approval.get("planDigest") != approval_digest(plan):
            raise DFMError("Approved plan changes were edited after approval (planDigest mismatch).")


def approve_plan(plan: dict[str, Any], *, approved_by: str, note: str = "", approved_at: str | None = None) -> dict[str, Any]:
    verify_plan_integrity(plan, require_approval=False)
    expected = plan['planId']
    if not isinstance(approved_by, str) or not approved_by.strip():
        raise DFMError("approved-by is required to record explicit approval.")
    if approved_at is not None and not valid_timestamp(approved_at):
        raise DFMError('Invalid approval timestamp.')
    out = copy.deepcopy(plan)
    out["approval"] = {
        "planId": expected,
        "approvedBy": str(approved_by).strip(),
        "approvedAt": approved_at or now_iso(),
        "note": str(note or "").strip(),
        "scope": "all changes in this plan" if out.get("changes") else "no-change plan",
        "planDigest": approval_digest(out),
    }
    out["status"] = "APPROVED_FOR_EXECUTION" if out.get("changes") else "APPROVED_NO_CHANGE"
    return out


# ---------------------------------------------------------------------------
# Search query generation
# ---------------------------------------------------------------------------


def generate_queries(raw_or_value: dict[str, Any], raw_spec: dict[str, Any] | None) -> dict[str, Any]:
    export = unwrap_export(raw_or_value)
    spec = normalize_spec(raw_spec)
    _, comps = _planning_inputs(export, spec)
    locked_lcscs = set(spec.get("_lockedLcscs") or [])
    locked_refs = set(spec.get("_lockedRefs") or [])
    queries: list[dict[str, Any]] = []
    seen: set[str] = set()
    grouped: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for comp in comps:
        rule = _find_rule(comp, spec["requirements"])
        locked = comp["supplierId"] in locked_lcscs or comp["ref"] in locked_refs or bool(rule and rule.get("locked"))
        key = (comp["supplierId"], normalize_text(comp["name"]), normalize_text(comp["footprint"]), rule["id"] if rule else "", locked)
        grouped.setdefault(key, []).append(comp)
    for idx, key in enumerate(sorted(grouped, key=lambda k: natural_key(grouped[k][0]["ref"])), start=1):
        comps_in = grouped[key]
        comp = comps_in[0]
        rule = _find_rule(comp, spec["requirements"])
        if key[4] or rule is None and comp["supplierId"] in locked_lcscs:
            continue
        if rule is not None and rule.get("searchQuery"):
            wd = str(rule["searchQuery"]).strip()
        else:
            suffix = spec["search"]["defaultSuffix"]
            base = " ".join(x for x in (comp["name"], comp["footprint"]) if x)
            wd = f"{base} {suffix}".strip() if suffix else base
        wd = " ".join(wd.split())[:256]
        if not wd or wd in seen:
            continue
        seen.add(wd)
        queries.append(
            {
                "wd": wd,
                "limit": int((rule or {}).get("searchLimit") or spec["search"]["limit"]),
                "tag": f"Q{idx:02d}",
                "ruleId": rule["id"] if rule else None,
                "refs": sort_refs([c["ref"] for c in comps_in]),
                "originalLcsc": comp["supplierId"],
                "value": comp["name"],
                "footprint": comp["footprint"],
            }
        )
    return {"schemaVersion": 1, "generatedAt": now_iso(), "queries": queries}


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


def _fmt_money(value: Any, currency: str = "") -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "n/a"
    try:
        text = f"{float(value):,.4f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return html.escape(str(value))
    return f"{text} {currency}".strip()


def _fmt_delta(value: Any, currency: str = "") -> str:
    if value is None:
        return "n/a"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return html.escape(str(value))
    sign = "+" if num > 0 else ""
    return f"{sign}{_fmt_money(num, currency)}"


def render_plan_html(plan: dict[str, Any]) -> str:
    esc = html.escape
    cur = str(plan.get("currency") or "")
    base = plan.get("baseline") or {}
    opt = plan.get("optimized") or {}
    sav = plan.get("savings") or {}
    status = str(plan.get("status") or "")

    def metric_card(label: str, b: Any, o: Any, delta: Any, money: bool = True) -> str:
        if money:
            bs, os_, ds = _fmt_money(b, cur), _fmt_money(o, cur), _fmt_delta(delta, cur)
        else:
            bs, os_, ds = esc(str(b)), esc(str(o)), esc(f"{'+' if isinstance(delta, (int, float)) and delta > 0 else ''}{delta}")
        return (
            f'<div class="card"><div class="label">{esc(label)}</div>'
            f'<div class="values"><span>{bs}</span><span class="arrow">→</span><span class="new">{os_}</span></div>'
            f'<div class="delta">{ds}</div></div>'
        )

    cards = [
        metric_card("Total cost", base.get("totalCost"), opt.get("totalCost"), sav.get("totalCost")),
        metric_card("Purchase cost", base.get("purchaseCost"), opt.get("purchaseCost"), sav.get("purchaseCost")),
        metric_card("Feeder load / changeover", base.get("feederLoadCost"), opt.get("feederLoadCost"), sav.get("feederLoadCost")),
        metric_card("Feeders unloaded", base.get("feederUnloadCost"), opt.get("feederUnloadCost"), sav.get("feederUnloadCost")),
        metric_card("Extended-part fees", base.get("extendedPartFee"), opt.get("extendedPartFee"), sav.get("extendedPartFee")),
        metric_card("Unique LCSC parts", base.get("uniqueParts"), opt.get("uniqueParts"), sav.get("uniqueParts"), money=False),
        metric_card("Feeder positions", base.get("feederPositions"), opt.get("feederPositions"), sav.get("feederPositions"), money=False),
        metric_card("Extended parts", base.get("extendedParts"), opt.get("extendedParts"), sav.get("extendedParts"), money=False),
    ]
    cards_html = "\n".join(cards)

    change_rows = []
    for ch in plan.get("changes") or []:
        frm, to = ch.get("from") or {}, ch.get("to") or {}
        flags = ", ".join(ch.get("riskFlags") or []) or "—"
        evidence = "<br>".join(
            f"{esc(str(e.get('attribute')))} {esc(str(e.get('constraint')))}: "
            f"<b>{esc(str(e.get('actual')))}</b> {'✓' if e.get('passed') else '✗'}"
            for e in ch.get("evidence") or []
        )
        change_rows.append(
            f"<tr><td><b>{esc(ch.get('id',''))}</b></td><td>{esc(', '.join(ch.get('refs') or []))}</td>"
            f"<td>{esc(frm.get('lcsc',''))}<br><small>{esc(frm.get('productModel',''))} · {esc(frm.get('footprint',''))}</small></td>"
            f"<td>{esc(to.get('lcsc',''))}<br><small>{esc(to.get('productModel',''))} · {esc(to.get('footprint',''))}</small></td>"
            f"<td>{esc(ch.get('why',''))}</td><td><details><summary>Constraints</summary>{evidence or '—'}</details>"
            f"<small>{esc(flags)}</small></td>"
            f"<td>{_fmt_money((ch.get('economics') or {}).get('purchaseSavings'), cur)}</td></tr>"
        )
    changes_html = (
        "<table><thead><tr><th>ID</th><th>Refs</th><th>From</th><th>To</th><th>Rationale</th><th>Compatibility / flags</th><th>Stand-alone purchase delta</th></tr></thead><tbody>"
        + ("".join(change_rows) if change_rows else '<tr><td colspan="7">No changes recommended.</td></tr>')
        + "</tbody></table>"
    )

    group_rows = []
    for g in plan.get("groups") or []:
        opts = g.get("options") or []
        opt_html = "<br>".join(
            f"{'●' if o.get('lcsc') == g.get('selectedLcsc') else '○'} <b>{esc(o.get('lcsc',''))}</b> "
            f"[{esc(str(o.get('basic')))}] stock {esc(str(o.get('stockNumber')))} — {esc(o.get('why',''))}"
            for o in opts
        )
        rej = g.get("rejectedCandidates") or []
        rej_html = (
            f"<details><summary>{len(rej)} rejected</summary>"
            + "<br>".join(
                f"{esc(str(r.get('lcsc')))}: {esc(', '.join(r.get('reasons') or []))}" for r in rej
            )
            + "</details>"
            if rej
            else "—"
        )
        lock = f"LOCKED: {esc(g.get('lockReason',''))}" if g.get("locked") else esc(str(g.get("constraintSource") or ""))
        group_rows.append(
            f"<tr><td>{esc(g.get('id',''))}</td><td>{esc(', '.join(g.get('refs') or []))}<br><small>{lock}</small></td>"
            f"<td>{esc(str((g.get('baseline') or {}).get('lcsc','')))} · {esc(str((g.get('baseline') or {}).get('comment','')))}</td>"
            f"<td>{opt_html}</td><td>{rej_html}</td></tr>"
        )
    groups_html = (
        "<table><thead><tr><th>Group</th><th>Refs / source</th><th>Baseline</th><th>Eligible options</th><th>Rejected</th></tr></thead><tbody>"
        + "".join(group_rows)
        + "</tbody></table>"
    )

    warnings_html = "".join(f"<li>{esc(w)}</li>" for w in plan.get("warnings") or []) or "<li>None</li>"
    approval = plan.get("approval")
    if approval:
        approval_html = (
            f"<p class='ok'><b>Approved</b> by {esc(str(approval.get('approvedBy')))} at {esc(str(approval.get('approvedAt')))} "
            f"(planId {esc(str(approval.get('planId')))}). Note: {esc(str(approval.get('note') or '—'))}</p>"
        )
    else:
        approval_html = (
            "<p class='warn'><b>Awaiting explicit human approval.</b> Do not edit the schematic, PCB or BOM before approval. "
            "Record approval with <code>bom_dfm.py approve</code>; all listed changes require confirmation.</p>"
        )
    notes_html = "".join(f"<li>{esc(n)}</li>" for n in plan.get("notes") or [])
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>BOM DFM Substitution Plan</title>
<style>
:root {{ color-scheme: light dark; --bg:#f6f7f9; --card:#fff; --ink:#17202a; --muted:#5d6d7e; --line:#d5dbe1; --accent:#0b6bcb; --ok:#1e7d4f; --warn:#9a6700; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#11161c; --card:#18202a; --ink:#ecf0f3; --muted:#9fb0c0; --line:#2c3947; --accent:#5aa9f8; --ok:#5cd18c; --warn:#f0b849; }} }}
body {{ margin:0; padding:28px; background:var(--bg); color:var(--ink); font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
h1 {{ margin:0 0 4px; font-size:24px; }} h2 {{ margin:28px 0 10px; font-size:17px; }}
.sub {{ color:var(--muted); margin-bottom:16px; }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:10px; }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:12px 14px; }}
.card .label {{ color:var(--muted); font-size:12px; text-transform:uppercase; letter-spacing:.04em; }}
.card .values {{ display:flex; gap:8px; align-items:baseline; margin-top:4px; font-size:17px; }} .arrow {{ color:var(--muted); }}
.card .new {{ font-weight:700; }} .delta {{ color:var(--ok); font-size:12px; margin-top:2px; }}
table {{ width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--line); border-radius:10px; overflow:hidden; }}
th, td {{ text-align:left; vertical-align:top; padding:8px 10px; border-bottom:1px solid var(--line); }}
th {{ font-size:12px; color:var(--muted); background:rgba(127,127,127,.08); }}
tr:last-child td {{ border-bottom:none; }} small {{ color:var(--muted); }} code {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; }}
.panel {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:12px 16px; }}
.warn {{ color:var(--warn); }} .ok {{ color:var(--ok); }}
.scroll {{ overflow-x:auto; }}
footer {{ color:var(--muted); margin-top:24px; font-size:12px; }}
</style></head><body>
<h1>Substitution &amp; Feeder-Change Plan</h1>
<div class="sub">Project / Board / PCB: {esc(' / '.join(str((plan.get('identity') or {}).get(k) or '—') for k in ('projectUuid', 'boardUuid', 'pcbUuid')))}</div>
<div class="sub">Revision <b>{esc(str(plan.get('revision') or '—'))}</b> · build quantity <b>{esc(str(plan.get('buildQuantity')))}</b> ·
planId <code>{esc(str(plan.get('planId')))}</code> · generated {esc(str(plan.get('generatedAt')))} · status <b>{esc(status)}</b></div>
{approval_html}
<h2>Cost and feeder summary</h2><div class="cards">{cards_html}</div>
<p><small>Fixed fees are counted per unique part or per (part, side) feeder slot exactly as defined in the spec cost model. Purchase cost includes MOQ / pack rounding and safety stock.</p>
<h2>Proposed changes ({len(plan.get('changes') or [])})</h2><div class="scroll">{changes_html}</div>
<h2>BOM groups and candidates</h2><div class="scroll">{groups_html}</div>
<h2>Warnings</h2><div class="panel"><ul>{warnings_html}</ul></div>
<h2>Notes and boundaries</h2><div class="panel"><ul>{notes_html}</ul></div>
<footer>Generated by easyeda-pro-bom-dfm. This is a decision aid, not a fab quote or DFM sign-off. Verify LCSC stock at order time and complete final JLCEDA Pro DRC/DFM review.</footer>
</body></html>"""


def changes_csv_text(plan: dict[str, Any]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        [
            "change_id",
            "group_id",
            "refs",
            "sides",
            "qty_per_board",
            "from_lcsc",
            "from_model",
            "from_footprint",
            "from_basic",
            "to_lcsc",
            "to_model",
            "to_footprint",
            "to_basic",
            "target_footprint_changed",
            "stock_at_plan",
            "compatibility_source",
            "risk",
            "risk_flags",
            "purchase_savings_at_group_qty",
            "currency",
            "why",
        ]
    )
    cur = plan.get("currency") or ""
    for ch in plan.get("changes") or []:
        frm, to = ch.get("from") or {}, ch.get("to") or {}
        econ = ch.get("economics") or {}
        writer.writerow(
            [
                ch.get("id", ""),
                ch.get("groupId", ""),
                " ".join(ch.get("refs") or []),
                "/".join(ch.get("sides") or []),
                ch.get("qtyPerBoard", ""),
                frm.get("lcsc", ""),
                frm.get("productModel", ""),
                frm.get("footprint", ""),
                frm.get("basic", ""),
                to.get("lcsc", ""),
                to.get("productModel", ""),
                to.get("footprint", ""),
                to.get("basic", ""),
                "yes" if ch.get("targetFootprintChanged") else "no",
                to.get("stockNumber", ""),
                ch.get("compatibilitySource", ""),
                ch.get("risk", ""),
                "; ".join(ch.get("riskFlags") or []),
                econ.get("purchaseSavings", ""),
                cur,
                ch.get("why", ""),
            ]
        )
    return buf.getvalue()
