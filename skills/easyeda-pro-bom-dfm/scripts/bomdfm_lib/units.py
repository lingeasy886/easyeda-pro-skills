"""Engineering-value parsing and attribute matching for substitution checks."""

from __future__ import annotations

import math
import re
from typing import Any, Iterable

_PREFIXES = {
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6,
    "µ": 1e-6,
    "μ": 1e-6,
    "m": 1e-3,
    "k": 1e3,
    "K": 1e3,
    "M": 1e6,
    "G": 1e9,
    "T": 1e12,
    "R": 1.0,
    "r": 1.0,
}

# Longest unit spellings first so "mohm" does not get parsed as "m" + "ohm".
_UNIT_SPECS: list[tuple[str, str, float]] = [
    ("ohms", "ohm", 1.0),
    ("ohm", "ohm", 1.0),
    ("Ω", "ohm", 1.0),
    ("ω", "ohm", 1.0),
    ("farads", "F", 1.0),
    ("farad", "F", 1.0),
    ("f", "F", 1.0),
    ("volts", "V", 1.0),
    ("volt", "V", 1.0),
    ("v", "V", 1.0),
    ("amps", "A", 1.0),
    ("amp", "A", 1.0),
    ("a", "A", 1.0),
    ("watts", "W", 1.0),
    ("watt", "W", 1.0),
    ("w", "W", 1.0),
    ("hertz", "Hz", 1.0),
    ("hz", "Hz", 1.0),
    ("henries", "H", 1.0),
    ("henry", "H", 1.0),
    ("h", "H", 1.0),
    ("seconds", "s", 1.0),
    ("second", "s", 1.0),
    ("sec", "s", 1.0),
    ("s", "s", 1.0),
    ("ppm", "ratio", 1e-6),
    ("%", "ratio", 1e-2),
    ("℃", "tempC", 1.0),
    ("°c", "tempC", 1.0),
    ("millimeters", "mm", 1.0),
    ("millimeter", "mm", 1.0),
    ("mm", "mm", 1.0),
    ("mils", "mm", 0.0254),
    ("mil", "mm", 0.0254),
    ("inches", "mm", 25.4),
    ("inch", "mm", 25.4),
    ("in", "mm", 25.4),
]

_NUM_RE = re.compile(
    r"^\s*[±+\-]?\s*(\d+(?:\.\d+)?|\.\d+)\s*([pnuµμmkKMGTRr])?\s*([A-Za-zΩω%℃°]+(?:/[\w℃°]+)?)?\s*$"
)
_R_DECIMAL_RE = re.compile(r"^\s*(\d+)[Rr](\d+)\s*(ohm|ohms|Ω|ω)?\s*$", re.I)


def _norm_unit(unit: str) -> tuple[str, float]:
    unit = unit.strip()
    if not unit:
        return ("", 1.0)
    low = unit.lower()
    for spelling, dimension, factor in _UNIT_SPECS:
        if low == spelling.lower():
            return (dimension, factor)
    if low.startswith("℃") or low.startswith("°c"):
        return ("tempC", 1.0)
    return (unit, 1.0)


def parse_quantity(value: Any) -> tuple[float, str] | None:
    """Parse a scalar like '10kΩ', '±1%', '100mW', '4.7uF', '16V' to (base_value, dimension).

    Ranges (e.g. '-55℃~+155℃') and non-scalar text return None and should be
    compared as normalized strings.
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return (float(value), "")
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or "~" in text or "～" in text or "/" in text:
        # Ranges and slash-compound units (e.g. ppm/°C) stay textual.
        return None
    m = _R_DECIMAL_RE.match(text)
    if m:
        return (float(f"{m.group(1)}.{m.group(2)}"), "ohm")
    m = _NUM_RE.match(text)
    if not m:
        return None
    number = float(m.group(1))
    sign = -1.0 if text.lstrip().startswith("-") else 1.0
    prefix = (m.group(2) or "").strip()
    unit = (m.group(3) or "").strip()
    dim, factor = _norm_unit(unit)
    if prefix:
        # A bare 'm'/'M' etc. without a unit only makes sense for dimensionless values.
        if not unit and prefix not in ("k", "K", "M", "G", "T", "R", "r"):
            return None
        if prefix in _PREFIXES:
            factor *= _PREFIXES[prefix]
    return (sign * number * factor, dim)


def singular_dimension(dim: str) -> str:
    return dim


def normalize_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip().lower()
    text = text.replace("μ", "u").replace("µ", "u").replace("ω", "ω").replace("℃", "°c")
    text = re.sub(r"\s+", " ", text)
    return text


def scalar_equal(a: Any, b: Any) -> bool:
    qa, qb = parse_quantity(a), parse_quantity(b)
    if qa is not None and qb is not None:
        va, da = qa
        vb, db = qb
        # A bare BOM comment such as "10k" is commonly shorthand for "10kΩ";
        # allow one side to omit the dimension only for equality (not for >=/<=).
        if da == db or da == "" or db == "":
            return math.isclose(va, vb, rel_tol=1e-6, abs_tol=max(1e-12, 1e-9 * max(abs(va), abs(vb))))
        return False
    return normalize_text(a) == normalize_text(b)


def scalar_compare(a: Any, op: str, b: Any) -> bool | None:
    """Compare `a op b`. Returns None when the comparison is unsupported."""
    if op in ("eq", "=="):
        return scalar_equal(a, b)
    if op in ("neq", "!="):
        return not scalar_equal(a, b)
    if op in ("gte", ">=", "gt", ">", "lte", "<=", "lt", "<"):
        qa, qb = parse_quantity(a), parse_quantity(b)
        if qa is None or qb is None:
            return None
        va, da = qa
        vb, db = qb
        if da != db:
            return None
        if op in ("gte", ">="):
            return va >= vb - 1e-12 * max(1.0, abs(vb))
        if op == "gt":
            return va > vb + 1e-12 * max(1.0, abs(vb))
        if op in ("lte", "<="):
            return va <= vb + 1e-12 * max(1.0, abs(vb))
        return va < vb - 1e-12 * max(1.0, abs(vb))
    if op in ("in", "oneof"):
        if not isinstance(b, (list, tuple, set)):
            return None
        return any(scalar_equal(a, item) for item in b)
    if op == "contains":
        return normalize_text(b) in normalize_text(a)
    if op == "regex":
        try:
            return re.search(str(b), str(a), re.I) is not None
        except re.error:
            return None
    if op == "truthy":
        want = bool(b) if b is not None else True
        return bool(a) is want
    return None


_KEY_ALIASES = {
    "阻值": "resistance",
    "resistance": "resistance",
    "容值": "capacitance",
    "capacitance": "capacitance",
    "电感值": "inductance",
    "inductance": "inductance",
    "精度": "tolerance",
    "容差": "tolerance",
    "tolerance": "tolerance",
    "功率": "power",
    "power": "power",
    "温度系数": "temperaturecoefficient",
    "temperaturecoefficient": "temperaturecoefficient",
    "额定电压": "voltagerating",
    "电压": "voltagerating",
    "voltagerating": "voltagerating",
    "voltage": "voltagerating",
    "封装": "package",
    "package": "package",
    "类别": "category",
    "分类": "category",
    "category": "category",
    "catalog": "category",
    "catalogname": "category",
    "supplierpart": "lcsc",
    "lcsc": "lcsc",
    "lcscpart": "lcsc",
    "supplierid": "lcsc",
    "basic": "basic",
    "smtlabel": "basic",
}


_COMPACT_ALIASES = {
    "power(watts)": "power",
    "power(w)": "power",
    "powerrating": "power",
    "wattage": "power",
    "voltagerating": "voltagerating",
    "ratedvoltage": "voltagerating",
    "voltage": "voltagerating",
    "temperaturecoefficient": "temperaturecoefficient",
    "tempco": "temperaturecoefficient",
    "tcr": "temperaturecoefficient",
}


def normalize_key(key: str) -> str:
    raw = str(key or "").strip()
    compact = re.sub(r"[\s_\-]+", "", raw).lower()
    compact = compact.replace("μ", "u").replace("µ", "u")
    if raw in _KEY_ALIASES:
        return _KEY_ALIASES[raw]
    if compact in _KEY_ALIASES:
        return _KEY_ALIASES[compact]
    if compact in _COMPACT_ALIASES:
        return _COMPACT_ALIASES[compact]
    return compact


def build_attribute_map(attributes: dict[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in (attributes or {}).items():
        if value is None:
            continue
        out[normalize_key(key)] = value
    return out


def lookup_attribute(attributes: dict[str, Any], key: str) -> tuple[bool, Any]:
    nk = normalize_key(key)
    if nk in attributes:
        return True, attributes[nk]
    return False, None


def evaluate_constraint(actual_present: bool, actual: Any, spec: Any) -> tuple[bool, str]:
    """Evaluate one constraint object, e.g. {'gte': '16V'} or a scalar for equality."""
    if not isinstance(spec, dict):
        ok = scalar_compare(actual, "eq", spec) if actual_present else False
        return bool(ok), "eq" if ok else "mismatch"
    if "eq" in spec:
        op, expected = "eq", spec["eq"]
    elif "gte" in spec:
        op, expected = "gte", spec["gte"]
    elif "lte" in spec:
        op, expected = "lte", spec["lte"]
    elif "gt" in spec:
        op, expected = "gt", spec["gt"]
    elif "lt" in spec:
        op, expected = "lt", spec["lt"]
    elif "in" in spec:
        op, expected = "in", spec["in"]
    elif "contains" in spec:
        op, expected = "contains", spec["contains"]
    elif "regex" in spec:
        op, expected = "regex", spec["regex"]
    elif "truthy" in spec:
        op, expected = "truthy", spec["truthy"]
    else:
        return False, "unsupported_constraint"
    if not actual_present:
        return False, "missing_attribute"
    result = scalar_compare(actual, op, expected)
    if result is None:
        return False, "incomparable"
    return bool(result), ("ok" if result else "mismatch")


def describe_constraint(spec: Any) -> str:
    if not isinstance(spec, dict):
        return f"== {spec}"
    for key in ("eq", "gte", "lte", "gt", "lt", "in", "contains", "regex", "truthy"):
        if key in spec:
            return f"{key} {spec[key]}"
    return f"unsupported {spec}"


def refs_match(ref: str, refs: Iterable[str]) -> bool:
    return ref in set(refs or [])
