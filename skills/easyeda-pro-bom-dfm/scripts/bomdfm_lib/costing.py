"""Purchase-quantity and feeder/changeover cost primitives."""

from __future__ import annotations

import math
from typing import Any

DEFAULT_COST_MODEL: dict[str, Any] = {
    "feederLoadCost": 0.0,
    "feederUnloadCost": 0.0,
    "extendedPartFee": 0.0,
    "reelSetupCost": 0.0,
    "safetyStockPct": 0.0,
    "minStockBuffer": 0,
    "purchaseMode": "min_buy",  # or "full_pack"
    "leftoverRecoveryPct": 0.0,
    "stockRequired": True,
    "lineState": [],
}


def _non_negative_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) and number >= 0 else default


def normalize_sides(value: Any) -> list[str]:
    if value is None:
        return ["top", "bottom"]
    raw = value if isinstance(value, (list, tuple, set)) else [value]
    sides: set[str] = set()
    for item in raw:
        text = str(item or "").strip().lower()
        if text in ("top", "t", "1", "顶层", "正面"):
            sides.add("top")
        elif text in ("bottom", "bot", "b", "2", "底层", "背面"):
            sides.add("bottom")
        elif text in ("both", "all", "双面"):
            sides.update(("top", "bottom"))
    return sorted(sides)


def normalize_cost_model(raw: dict[str, Any] | None) -> dict[str, Any]:
    raw = dict(raw or {})
    model = dict(DEFAULT_COST_MODEL)
    for key in (
        "feederLoadCost",
        "feederUnloadCost",
        "extendedPartFee",
        "reelSetupCost",
        "safetyStockPct",
        "leftoverRecoveryPct",
    ):
        if key in raw:
            model[key] = _non_negative_float(raw[key], float(DEFAULT_COST_MODEL[key]))
    if "minStockBuffer" in raw:
        try:
            model["minStockBuffer"] = max(0, int(raw["minStockBuffer"]))
        except (TypeError, ValueError):
            pass
    mode = str(raw.get("purchaseMode") or "min_buy").strip().lower()
    model["purchaseMode"] = "full_pack" if mode in ("full_pack", "reel", "pack") else "min_buy"
    model["stockRequired"] = bool(raw.get("stockRequired", True))
    if raw.get("currency"):
        model["currency"] = str(raw["currency"]).strip()
    loaded_slots: list[dict[str, Any]] = []
    for entry in raw.get("lineState") or []:
        if isinstance(entry, str):
            code, sides = entry, ["top", "bottom"]
        elif isinstance(entry, dict):
            code = entry.get("lcsc") or entry.get("code") or ""
            sides = normalize_sides(entry.get("sides", entry.get("side")))
        else:
            continue
        code = str(code).strip().upper()
        if not code:
            continue
        for side in sides:
            item = {"lcsc": code, "side": side}
            if item not in loaded_slots:
                loaded_slots.append(item)
    model["lineState"] = loaded_slots
    return model


def required_units(usage: int | float, cost_model: dict[str, Any]) -> int:
    safety = _non_negative_float(cost_model.get("safetyStockPct"), 0.0)
    buffer_units = max(0, int(cost_model.get("minStockBuffer") or 0))
    need = float(usage) * (1.0 + safety / 100.0) + buffer_units
    return max(0, int(math.ceil(need - 1e-9)))


def price_for_quantity(meta: dict[str, Any], purchase_qty: int) -> tuple[float | None, str]:
    breaks = sorted(
        [b for b in (meta.get("priceBreaks") or []) if int(b.get("quantity") or 0) > 0],
        key=lambda b: int(b["quantity"]),
    )
    if not breaks:
        return None, str(meta.get("currency") or "")
    chosen = breaks[0]
    for b in breaks:
        if purchase_qty >= int(b["quantity"]):
            chosen = b
        else:
            break
    return float(chosen["price"]), str(chosen.get("currency") or meta.get("currency") or "")


def quote_purchase(meta: dict[str, Any], usage: int | float, cost_model: dict[str, Any]) -> dict[str, Any]:
    """Return required/purchase quantity, ladder price, purchase cost and leftover value."""
    usage_units = int(usage)
    required = required_units(usage_units, cost_model)
    if required <= 0:
        return {
            "usage": usage_units,
            "requiredQty": 0,
            "purchaseQty": 0,
            "unitPrice": 0.0,
            "purchaseCost": 0.0,
            "leftoverQty": 0,
            "leftoverCredit": 0.0,
            "netCost": 0.0,
            "currency": str(meta.get("currency") or cost_model.get("currency") or ""),
        }
    try:
        min_buy = max(1, int(meta.get("minBuyNumber") or 1))
    except (TypeError, ValueError):
        min_buy = 1
    try:
        min_pack = max(1, int(meta.get("minPacketNumber") or 1))
    except (TypeError, ValueError):
        min_pack = 1
    if cost_model.get("purchaseMode") == "full_pack":
        purchase_qty = max(min_buy, int(math.ceil(required / min_pack - 1e-9)) * min_pack)
    else:
        purchase_qty = max(min_buy, required)
    unit_price, currency = price_for_quantity(meta, purchase_qty)
    if unit_price is None:
        return {
            "usage": usage_units,
            "requiredQty": required,
            "purchaseQty": purchase_qty,
            "unitPrice": None,
            "purchaseCost": None,
            "leftoverQty": max(0, purchase_qty - usage_units),
            "leftoverCredit": 0.0,
            "netCost": None,
            "currency": currency,
            "error": "missing_price_breaks",
        }
    purchase_cost = purchase_qty * unit_price
    leftover = max(0, purchase_qty - usage_units)
    recovery = _non_negative_float(cost_model.get("leftoverRecoveryPct"), 0.0) / 100.0
    credit = leftover * unit_price * recovery
    return {
        "usage": usage_units,
        "requiredQty": required,
        "purchaseQty": purchase_qty,
        "unitPrice": unit_price,
        "purchaseCost": purchase_cost,
        "leftoverQty": leftover,
        "leftoverCredit": credit,
        "netCost": purchase_cost - credit,
        "currency": currency,
    }
