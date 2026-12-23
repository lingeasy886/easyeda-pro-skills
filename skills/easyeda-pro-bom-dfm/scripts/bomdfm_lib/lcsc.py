"""LCSC public product-detail client with optional on-disk cache.

Only the documented product-detail endpoint is used:
  https://wmsc.lcsc.com/ftps/wm/product/detail?productCode=<C_CODE>

`stockNumber`, `smtLabel` (BASE=Basic, EXPAND=Extended), MOQ/reel data and
ladder prices are captured for planning and stock gates. Network failures and
missing cache entries are explicit states, never silently treated as in stock.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .common import DFMError, load_json, now_iso, write_json
from .units import build_attribute_map, normalize_key

LCSC_DETAIL_URL = "https://wmsc.lcsc.com/ftps/wm/product/detail?productCode={code}"
_CODE_RE = re.compile(r"^C\d+$", re.I)


def normalize_code(code: Any) -> str:
    return str(code or "").strip().upper()


def is_valid_lcsc_code(code: Any) -> bool:
    return bool(_CODE_RE.match(str(code or "").strip()))


def normalize_lcsc_detail(result: dict[str, Any], requested_code: str = "", fetched_at: str | None = None) -> dict[str, Any]:
    """Normalize the `result` object of LCSC product/detail into a stable record."""
    fetched_at = fetched_at or now_iso()
    if not isinstance(result, dict) or not result:
        return {
            "status": "missing",
            "lcsc": normalize_code(requested_code),
            "error": "LCSC detail API returned no product.",
            "fetchedAt": fetched_at,
        }
    code = normalize_code(result.get("productCode") or requested_code)
    params: dict[str, Any] = {}
    param_list: list[dict[str, Any]] = []
    for p in result.get("paramVOList") or []:
        if not isinstance(p, dict):
            continue
        name = p.get("paramNameEn") or p.get("paramName") or p.get("paramCode") or ""
        name_zh = p.get("paramName") or ""
        value = p.get("paramValueEn")
        if value in (None, ""):
            value = p.get("paramValue")
        if not name or value in (None, ""):
            continue
        key = normalize_key(name)
        params.setdefault(key, value)
        # Chinese parameter names are also exposed when they map to the same key.
        if name_zh and name_zh != name:
            params.setdefault(normalize_key(name_zh), value)
        param_list.append(
            {
                "name": name,
                "nameZh": name_zh,
                "value": value,
                "isMain": bool(p.get("isMain")),
            }
        )

    breaks: list[dict[str, Any]] = []
    currency = result.get("currencySymbol") or result.get("currencyType") or ""
    for entry in result.get("productPriceList") or []:
        if not isinstance(entry, dict):
            continue
        try:
            qty = int(entry.get("ladder") or 0)
        except (TypeError, ValueError):
            qty = 0
        raw_price = entry.get("currencyPrice")
        if raw_price is None:
            raw_price = entry.get("productPrice")
        try:
            price = float(raw_price)
        except (TypeError, ValueError):
            continue
        if qty <= 0 or price < 0:
            continue
        currency = entry.get("currencySymbol") or currency
        breaks.append({"quantity": qty, "price": price, "currency": entry.get("currencySymbol") or currency})
    breaks.sort(key=lambda item: item["quantity"])

    def _int_or_none(value: Any) -> int | None:
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    smt_label = result.get("smtLabel")
    smt_upper = str(smt_label).strip().upper() if smt_label else ""
    basic: bool | None
    if smt_upper == "BASE":
        basic = True
    elif smt_upper == "EXPAND":
        basic = False
    else:
        basic = None

    attributes = dict(params)
    if result.get("encapStandard"):
        attributes["package"] = result.get("encapStandard")
    if result.get("catalogName"):
        attributes["category"] = result.get("catalogName")

    return {
        "status": "ok",
        "lcsc": code,
        "productModel": result.get("productModel") or "",
        "title": result.get("productNameEn") or result.get("title") or "",
        "brand": result.get("brandNameEn") or "",
        "category": result.get("catalogName") or "",
        "package": result.get("encapStandard") or "",
        "unit": result.get("productUnit") or "",
        "smtLabel": smt_label or "",
        "basic": basic,
        "stockNumber": _int_or_none(result.get("stockNumber")),
        "minBuyNumber": _int_or_none(result.get("minBuyNumber")),
        "minPacketNumber": _int_or_none(result.get("minPacketNumber")),
        "priceBreaks": breaks,
        "currency": currency,
        "params": params,
        "paramList": param_list,
        "attributes": attributes,
        "pdfUrl": result.get("pdfUrl") or result.get("pdfLinkUrl") or "",
        "datasheet": result.get("pdfUrl") or result.get("pdfLinkUrl") or "",
        "fetchedAt": fetched_at,
        "source": "lcsc_api",
    }


def _cache_path(cache_dir: str | Path, code: str) -> Path:
    return Path(cache_dir) / f"{normalize_code(code)}.json"


def read_cached_lcsc(cache_dir: str | Path | None, code: str) -> dict[str, Any] | None:
    if not cache_dir:
        return None
    code = normalize_code(code)
    if not is_valid_lcsc_code(code):
        return None
    path = _cache_path(cache_dir, code)
    if not path.is_file():
        return None
    try:
        data = load_json(path)
    except Exception:  # noqa: BLE001 - corrupt cache behaves like a miss
        return None
    if not isinstance(data, dict):
        return None
    if data.get("status") == "ok" and isinstance(data.get("priceBreaks"), list):
        record = dict(data)
        record.setdefault("lcsc", code)
        record.setdefault("fetchedAt", "")
        return record
    if "result" in data and isinstance(data.get("result"), dict):
        record = normalize_lcsc_detail(data["result"], code, data.get("fetchedAt"))
        record["source"] = "cache"
        return record
    return None


def write_lcsc_cache(cache_dir: str | Path | None, record: dict[str, Any]) -> None:
    if not cache_dir:
        return
    code = normalize_code(record.get("lcsc"))
    if not is_valid_lcsc_code(code):
        return
    path = _cache_path(cache_dir, code)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, record)


def _default_fetcher(code: str, timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(
        LCSC_DETAIL_URL.format(code=code),
        headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
    if not isinstance(payload, dict):
        raise DFMError("LCSC detail API returned a non-object response.")
    result = payload.get("result")
    if not isinstance(result, dict) or not result:
        return {
            "status": "missing",
            "lcsc": code,
            "error": "LCSC product detail returned no result (unknown or non-public code).",
            "fetchedAt": now_iso(),
        }
    return normalize_lcsc_detail(result, code)


def get_lcsc(
    code: Any,
    *,
    cache_dir: str | Path | None = None,
    offline: bool = False,
    refresh: bool = False,
    timeout: float = 12.0,
    fetcher: Callable[[str, float], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return normalized LCSC metadata, using cache/network per policy."""
    code_norm = normalize_code(code)
    if not is_valid_lcsc_code(code_norm):
        return {
            "status": "invalid",
            "lcsc": code_norm,
            "error": "Not a valid LCSC C-code.",
            "fetchedAt": now_iso(),
        }
    if not refresh:
        cached = read_cached_lcsc(cache_dir, code_norm)
        if cached is not None:
            cached = dict(cached)
            cached["servedFrom"] = "cache"
            return cached
    if offline:
        return {
            "status": "unavailable",
            "lcsc": code_norm,
            "error": "Offline mode is enabled and no cache entry exists.",
            "fetchedAt": now_iso(),
        }
    try:
        record = (fetcher or _default_fetcher)(code_norm, timeout)
    except Exception as exc:  # noqa: BLE001 - surfaced as data, not hidden
        return {
            "status": "error",
            "lcsc": code_norm,
            "error": f"{type(exc).__name__}: {exc}",
            "fetchedAt": now_iso(),
        }
    if record.get("status") == "ok":
        record = dict(record)
        record["lcsc"] = code_norm
        record.setdefault("fetchedAt", now_iso())
        record["servedFrom"] = "network"
        try:
            write_lcsc_cache(cache_dir, record)
        except OSError:
            pass
    return record


def lcsc_attributes(record: dict[str, Any]) -> dict[str, Any]:
    """Flatten normalized LCSC metadata + params into a normalized-key attribute map."""
    attrs: dict[str, Any] = {}
    attrs.update(build_attribute_map(record.get("attributes") or {}))
    attrs.update(build_attribute_map(record.get("params") or {}))
    if record.get("package"):
        attrs["package"] = record["package"]
    if record.get("category"):
        attrs["category"] = record["category"]
    if record.get("lcsc"):
        attrs["lcsc"] = normalize_code(record["lcsc"])
    if record.get("basic") is not None:
        attrs["basic"] = bool(record["basic"])
    return attrs
