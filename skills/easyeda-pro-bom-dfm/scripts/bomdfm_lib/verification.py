"""BOM / CPL / Gerber consistency verification and release gates."""

from __future__ import annotations

import base64
import csv
import html
import io
import json
import math
import re
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

from .common import (
    DFMError,
    b64decode_strict,
    export_identity,
    natural_key,
    normalize_export_components,
    now_iso,
    valid_timestamp,
    sha256_bytes,
    sha256_json,
    sort_refs,
    unwrap_export,
)
from .costing import quote_purchase, required_units
from .lcsc import get_lcsc, is_valid_lcsc_code, normalize_code
from .planning import normalize_spec, verify_plan_integrity
from .units import normalize_text, scalar_equal

CPL_HEADER_ALIASES = {
    "designator": {
        "designator", "ref", "reference", "referencedesignator", "part", "partdesignator",
        "位号", "器件位号", "元件位号", "元件编号",
    },
    "x": {"midx", "posx", "x", "centerx", "xcenter", "中心x", "中心x坐标", "x坐标", "位置x"},
    "y": {"midy", "posy", "y", "centery", "ycenter", "中心y", "中心y坐标", "y坐标", "位置y"},
    "layer": {"layer", "side", "面", "层", "层别", "贴片面"},
    "rotation": {"rotation", "rot", "angle", "旋转", "角度", "旋转角度"},
    "comment": {"val", "value", "comment", "参数", "值", "名称", "器件值"},
    "footprint": {"package", "footprint", "封装", "封装名称"},
    "lcsc": {"lcsc", "lcscpart", "lcscpart#", "supplierpart", "supplierid", "商品编号", "立创编号"},
}

NATIVE_BOM_ALIASES = {
    "designator": {"designator", "ref", "reference", "位号", "器件位号", "元件位号"},
    "quantity": {"quantity", "qty", "数量"},
    "lcsc": {"lcscpart#", "lcscpart", "lcsc", "supplierpart", "supplierid", "商品编号", "立创编号", "供应商编号"},
    "comment": {"comment", "value", "参数", "值", "名称"},
    "footprint": {"footprint", "package", "封装"},
    "manufacturerPart": {"manufacturerpart#", "manufacturerpart", "制造商编号", "制造商料号"},
}

GERBER_EXT_CATEGORY = {
    ".gtl": "top_copper",
    ".gbl": "bottom_copper",
    ".gts": "top_mask",
    ".gbs": "bottom_mask",
    ".gto": "top_silkscreen",
    ".gbo": "bottom_silkscreen",
    ".gtp": "top_paste",
    ".gbp": "bottom_paste",
    ".gko": "outline",
    ".gm1": "outline",
    ".gml": "outline",
    ".gta": "assembly",
    ".gba": "assembly",
    ".gtc": "component",
    ".gbc": "component",
}


def _header_norm(value: Any) -> str:
    text = str(value or "").strip().lower()
    text = text.replace("\ufeff", "")
    # Remove unit / degree suffixes in brackets before stripping punctuation, so
    # headers such as "Center-X(mm)" or "Rotation(°)" still map to X / Rotation.
    text = re.sub(r"[\(\[（【]\s*(?:mm|mil|inch|in|°|deg|度)\s*[\)\]）】]", "", text)
    text = text.replace("°", "").replace("μ", "u").replace("µ", "u")
    text = re.sub(r"[\s_\-\(\)\[\]#/\\]+", "", text)
    return text


def _decode_text(data: bytes) -> tuple[str, str]:
    """Decode LCEDA native CSV/TSV exports (UTF-16LE/BE, UTF-8 or GB18030)."""
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16"), "utf-16"
    try:
        return data.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        try:
            return data.decode("gb18030"), "gb18030"
        except UnicodeDecodeError:
            return data.decode("latin-1"), "latin-1"


def _detect_delimiter(text: str) -> str:
    first = ""
    for line in text.splitlines():
        if line.strip():
            first = line
            break
    if "\t" in first and first.count("\t") >= first.count(","):
        return "\t"
    if ";" in first and first.count(";") > first.count(","):
        return ";"
    return ","


def _parse_float(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _normalize_layer(value: Any) -> str | None:
    text = re.sub(r'[\s_-]+', '', str(value)).lower()
    if text in {"t", "top", "toplayer", "topside", "component", "componentside", "顶层", "正面"}:
        return "top"
    if text in {"b", "bottom", "bot", "bottomlayer", "bottomside", "solderside", "底层", "背面"}:
        return "bottom"
    return None


def _drill_waiver_supported(export: dict[str, Any]) -> bool:
    evidence = export.get('drillEvidence')
    if not isinstance(evidence, dict) or not all(
        type(evidence.get(key)) is int and evidence[key] == 0
        for key in ('viaCount', 'standaloneHolePadCount')
    ):
        return False
    for part in export['components']:
        pads = part.get('pads')
        if (part.get('mountType') != 'SMT' or not isinstance(pads, list) or not pads
                or any(type(part.get(key)) is not int for key in ('padCount', 'holePadCount', 'smdPadCount'))
                or part['holePadCount'] != 0 or part['smdPadCount'] != len(pads) or part['padCount'] != len(pads)
                or any(not isinstance(p, dict) or type(p.get('hole')) not in (int, float) or p['hole'] != 0 for p in pads)):
            return False
    return bool(export['components'])


# ---------------------------------------------------------------------------
# CPL parsing
# ---------------------------------------------------------------------------


def parse_cpl(data: bytes) -> tuple[list[dict[str, Any]], list[str], str]:
    """Parse a JLCEDA-native or standard pick-and-place CSV/TSV into normalized rows."""
    issues: list[str] = []
    text, encoding = _decode_text(data)
    delimiter = _detect_delimiter(text)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [r for r in reader if any(str(cell).strip() for cell in r)]
    if len(rows) < 2:
        raise DFMError("CPL file has no data rows.")
    header = rows[0]
    columns: dict[str, int] = {}
    for idx, name in enumerate(header):
        norm = _header_norm(name)
        for field, aliases in CPL_HEADER_ALIASES.items():
            if norm in aliases or any(norm == _header_norm(a) for a in aliases):
                if field in columns and field in ('designator', 'x', 'y', 'layer', 'rotation', 'lcsc'):
                    raise DFMError(f'CPL has ambiguous columns for {field}.')
                columns.setdefault(field, idx)
                break
    missing = [f for f in ("designator", "x", "y", "layer", "rotation") if f not in columns]
    if missing:
        raise DFMError(f"CPL is missing required column(s): {', '.join(missing)}. Header: {header}")
    for field in ('x', 'y'):
        if re.search(r'\b(mil|inch|in)\b', header[columns[field]], re.I):
            raise DFMError('Export CPL coordinates in mm.')
    out: list[dict[str, Any]] = []
    for line_no, row in enumerate(rows[1:], start=2):
        def cell(field: str) -> str:
            idx = columns.get(field)
            return str(row[idx]).strip() if idx is not None and idx < len(row) else ""

        ref_raw = cell("designator")
        if not ref_raw:
            issues.append(f"CPL line {line_no}: empty designator; row skipped.")
            continue
        if "," in ref_raw or re.search(r"\s", ref_raw):
            raise DFMError(f"CPL line {line_no}: designator '{ref_raw}' is not a single reference.")
        x, y = (_parse_float(re.sub(r'(?i)\s*mm$', '', cell(k))) for k in ('x', 'y'))
        rot = _parse_float(cell('rotation'))
        if x is None or y is None or rot is None:
            raise DFMError(f"CPL line {line_no} ({ref_raw}): non-numeric X/Y/rotation.")
        layer = _normalize_layer(cell("layer"))
        if layer is None:
            raise DFMError(f"CPL line {line_no} ({ref_raw}): unrecognized layer '{cell('layer')}'.")
        rotation = rot % 360.0
        out.append(
            {
                "designator": ref_raw,
                "x": x,
                "y": y,
                "layer": layer,
                "rotation": rotation,
                "comment": cell("comment"),
                "footprint": cell("footprint"),
                "lcsc": normalize_code(cell("lcsc")),
            }
        )
    return out, issues, encoding


def parse_native_bom(data: bytes) -> tuple[list[dict[str, Any]] | None, list[str]]:
    """Best-effort parity parse of the official native BOM export; None means unparseable."""
    text, _encoding = _decode_text(data)
    delimiter = _detect_delimiter(text)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [r for r in reader if any(str(cell).strip() for cell in r)]
    if len(rows) < 2:
        return None, ["Native BOM has no data rows."]
    columns: dict[str, int] = {}
    for idx, name in enumerate(rows[0]):
        norm = _header_norm(name)
        for field, aliases in NATIVE_BOM_ALIASES.items():
            if norm in aliases:
                if field in columns and field in ('designator', 'lcsc', 'quantity'):
                    return None, [f'Native BOM has ambiguous columns for {field}.']
                columns.setdefault(field, idx)
                break
    if not {'designator', 'lcsc', 'quantity'} <= columns.keys():
        return None, ["Native BOM columns are not recognized; canonical BOM was built from the structured PCB snapshot."]
    out: list[dict[str, Any]] = []
    for row in rows[1:]:
        def cell(field: str) -> str:
            idx = columns.get(field)
            return str(row[idx]).strip() if idx is not None and idx < len(row) else ""

        refs = [r for r in re.split(r"[,;\s]+", cell("designator")) if r]
        qty = cell('quantity')
        if not refs or not re.fullmatch(r'[0-9]+', qty) or int(qty) < 1:
            return None, ['Native BOM has an empty designator or invalid quantity.']
        out.append(
            {
                "refs": refs,
                "quantity": int(qty),
                "lcsc": normalize_code(cell("lcsc")),
                "comment": cell("comment"),
                "footprint": cell("footprint"),
            }
        )
    return out, []


# ---------------------------------------------------------------------------
# Gerber and Excellon structural parsing
# ---------------------------------------------------------------------------


def _gerber_extents(text: str) -> dict[str, Any] | None:
    fs = re.search(r"%FS([LT])[AI]X(\d)(\d)Y(\d)(\d)\*%", text)
    if not fs:
        return None
    mode = fs.group(1)
    x_int, x_dec = int(fs.group(2)), int(fs.group(3))
    y_int, y_dec = int(fs.group(4)), int(fs.group(5))
    unit_factor = 25.4 if "%MOIN" in text else 1.0

    def _coord(raw: str, int_digits: int, dec_digits: int) -> float:
        sign = -1.0 if raw.startswith("-") else 1.0
        digits = raw.lstrip("+-")
        if mode == "T":
            # Trailing-zero suppression: pad omitted trailing zeros to the full
            # format width before applying the decimal point.
            digits = digits.ljust(int_digits + dec_digits, "0")
        return sign * (int(digits) / (10 ** dec_digits)) * unit_factor

    cur_x = cur_y = 0.0
    min_x = min_y = math.inf
    max_x = max_y = -math.inf
    found = False
    for block in text.split("*"):
        block = block.strip()
        if not block or block.startswith("%") or block.startswith("G04"):
            continue
        if "D01" not in block and "D02" not in block and "D03" not in block:
            continue
        mx = re.search(r"X([+-]?\d+)", block)
        my = re.search(r"Y([+-]?\d+)", block)
        if mx:
            cur_x = _coord(mx.group(1), x_int, x_dec)
        if my:
            cur_y = _coord(my.group(1), y_int, y_dec)
        if mx or my or "D03" in block:
            found = True
            min_x, max_x = min(min_x, cur_x), max(max_x, cur_x)
            min_y, max_y = min(min_y, cur_y), max(max_y, cur_y)
    if not found:
        return None
    return {
        "minX": round(min_x, 4),
        "minY": round(min_y, 4),
        "maxX": round(max_x, 4),
        "maxY": round(max_y, 4),
        "widthMm": round(max_x - min_x, 4),
        "heightMm": round(max_y - min_y, 4),
    }


def _validate_gerber_text(text: str, category: str) -> list[str]:
    issues: list[str] = []
    if "%FS" not in text:
        issues.append("missing %FS format statement")
    if "%MO" not in text:
        issues.append("missing %MO unit statement")
    if "%ADD" not in text:
        if category in ("outline", "top_silkscreen", "bottom_silkscreen"):
            issues.append("no aperture definitions (%ADD) found")
        else:
            issues.append("no aperture definitions (%ADD) found")
    if "M02*" not in text.replace("\r", "").replace("\n", ""):
        issues.append("missing M02* end-of-file")
    return issues


def _parse_excellon(text: str) -> dict[str, Any]:
    lines = [ln.strip() for ln in text.replace("\r\n", "\n").splitlines()]
    has_header = any(ln.startswith("M48") or ln.startswith("%") for ln in lines)
    has_end = any(ln.startswith("M30") for ln in lines)
    units = "metric" if any(ln.upper().startswith("METRIC") for ln in lines) else "inch" if any(ln.upper().startswith("INCH") for ln in lines) else ""
    tools: dict[str, float] = {}
    for ln in lines:
        m = re.match(r"T(\d+)(?:[^C\n]*?)C([0-9.]+)", ln)
        if m:
            try:
                tools[m.group(1)] = float(m.group(2))
            except ValueError:
                pass
    current_tool: str | None = None
    hits = 0
    undefined_tools: set[str] = set()
    in_header = False
    for ln in lines:
        if ln.startswith("M48"):
            in_header = True
            continue
        if ln == "%" or ln.startswith("M95"):
            in_header = False
            continue
        if in_header:
            continue
        m_tool = re.match(r"^T(\d+)$", ln)
        if m_tool:
            current_tool = m_tool.group(1)
            if current_tool not in tools and current_tool != "0":
                undefined_tools.add(current_tool)
            continue
        if re.search(r"X[+-]?[0-9.]+", ln) and re.search(r"Y[+-]?[0-9.]+", ln):
            hits += 1
    return {
        "header": has_header,
        "end": has_end,
        "units": units,
        "tools": [{"tool": k, "diameter": v} for k, v in sorted(tools.items(), key=lambda kv: natural_key(kv[0]))],
        "toolCount": len(tools),
        "hitCount": hits,
        "undefinedTools": sorted(undefined_tools),
    }


def _classify_gerber(name: str) -> str:
    base = Path(name.replace("\\", "/")).name
    low = base.lower()
    ext = Path(low).suffix
    if ext in (".json",):
        return "json"
    if ext in (".drl", ".xln", ".exc", ".ncd"):
        return "drill"
    if ext in (".txt",) and ("drill" in low or "npt" in low or "pth" in low or "slot" in low):
        return "drill"
    if ext in GERBER_EXT_CATEGORY:
        return GERBER_EXT_CATEGORY[ext]
    m = re.match(r"\.g(?:l|p)?(\d+)$", ext)
    if m:
        return "inner_copper"
    m = re.match(r"\.g[dt](\d+)$", ext)
    if m:
        return "drill_drawing"
    stem = re.sub(r"[^a-z0-9]+", "", low[: -len(ext)] if ext else low)
    token_map = [
        ("boardoutline", "outline"),
        ("outline", "outline"),
        ("gko", "outline"),
        ("toplayer", "top_copper"),
        ("topcopper", "top_copper"),
        ("bottomlayer", "bottom_copper"),
        ("bottomcopper", "bottom_copper"),
        ("innerlayer", "inner_copper"),
        ("innercopper", "inner_copper"),
        ("topsoldermask", "top_mask"),
        ("topmask", "top_mask"),
        ("bottomsoldermask", "bottom_mask"),
        ("bottommask", "bottom_mask"),
        ("topsilkscreen", "top_silkscreen"),
        ("topsilk", "top_silkscreen"),
        ("bottomsilkscreen", "bottom_silkscreen"),
        ("bottomsilk", "bottom_silkscreen"),
        ("toppastemask", "top_paste"),
        ("toppaste", "top_paste"),
        ("bottompastemask", "bottom_paste"),
        ("bottompaste", "bottom_paste"),
        ("assembly", "assembly"),
        ("flyingprobe", "flying_probe"),
    ]
    for token, category in token_map:
        if token in stem:
            return category
    if ext in (".gbr", ".ger", ".art"):
        return "other_gerber"
    return "other"


def analyze_gerber_zip(data: bytes) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    files_info: list[dict[str, Any]] = []
    categories: dict[str, list[str]] = defaultdict(list)
    outline_bbox: dict[str, Any] | None = None
    drill_files: list[dict[str, Any]] = []

    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise DFMError(f"Gerber file is not a valid ZIP archive: {exc}") from exc

    with zf:
        names = zf.namelist()
        if not names:
            raise DFMError("Gerber ZIP is empty.")
        seen_lower: set[str] = set()
        for info in zf.infolist():
            if info.is_dir():
                continue
            raw_name = info.filename
            norm_name = raw_name.replace("\\", "/")
            if norm_name.startswith("/") or re.match(r"^[A-Za-z]:/", norm_name) or ".." in norm_name.split("/"):
                errors.append(f"GERBER_PATH_UNSAFE: {raw_name}")
                continue
            if norm_name.lower() in seen_lower:
                errors.append(f"GERBER_DUPLICATE_ENTRY: {raw_name}")
                continue
            seen_lower.add(norm_name.lower())
            if info.file_size > 256 * 1024 * 1024:
                errors.append(f"GERBER_ENTRY_TOO_LARGE: {raw_name}")
                continue
            try:
                content = zf.read(info)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"GERBER_READ_ERROR: {raw_name}: {exc}")
                continue
            if not content:
                errors.append(f"GERBER_EMPTY_FILE: {raw_name}")
                continue
            category = _classify_gerber(norm_name)
            categories[category].append(raw_name)
            item: dict[str, Any] = {
                "name": norm_name,
                "category": category,
                "size": len(content),
                "sha256": sha256_bytes(content),
            }
            if category == "json":
                try:
                    parsed_json = json.loads(content.decode("utf-8-sig"))
                    item["jsonType"] = type(parsed_json).__name__
                    if isinstance(parsed_json, dict):
                        item["jsonKeys"] = sorted(parsed_json.keys())[:30]
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"GERBER_JSON_INVALID: {norm_name}: {exc}")
            elif category == "drill":
                text, _enc = _decode_text(content)
                drill = _parse_excellon(text)
                if norm_name.lower().endswith(".txt") and not (drill["header"] and drill["toolCount"] > 0):
                    # A .txt with "drill" in its name may be a drill report/table,
                    # not Excellon data. Do not reject the package for an optional report.
                    item["category"] = "other"
                    if norm_name in categories["drill"]:
                        categories["drill"].remove(norm_name)
                    categories["other"].append(norm_name)
                    files_info.append(item)
                    continue
                item["excellon"] = drill
                drill_files.append({"name": norm_name, **drill})
                if not drill["header"]:
                    errors.append(f"DRILL_NO_HEADER: {norm_name}")
                if not drill["end"]:
                    warnings.append(f"DRILL_NO_M30: {norm_name}")
                if drill["toolCount"] == 0:
                    errors.append(f"DRILL_NO_TOOLS: {norm_name}")
                if any(t["diameter"] <= 0 for t in drill["tools"]):
                    errors.append(f"DRILL_ZERO_DIAMETER: {norm_name}")
                if drill["undefinedTools"]:
                    errors.append(f"DRILL_UNDEFINED_TOOL: {norm_name}: {drill['undefinedTools']}")
            elif category in (
                "top_copper", "bottom_copper", "inner_copper", "top_mask", "bottom_mask",
                "top_silkscreen", "bottom_silkscreen", "top_paste", "bottom_paste", "outline",
                "assembly", "component", "drill_drawing", "flying_probe", "other_gerber", "other",
            ) and category not in ("flying_probe",):
                text, _enc = _decode_text(content)
                item["text"] = True
                drawing_category = {
                    "top_copper": "top_copper", "bottom_copper": "bottom_copper", "inner_copper": "inner_copper",
                    "top_mask": "top_mask", "bottom_mask": "bottom_mask", "top_silkscreen": "top_silkscreen",
                    "bottom_silkscreen": "bottom_silkscreen", "top_paste": "top_paste", "bottom_paste": "bottom_paste",
                    "outline": "outline",
                }.get(category, "other")
                if drawing_category != "other" or text.lstrip().startswith("%FS") or "%FS" in text[:2000]:
                    issues = _validate_gerber_text(text, drawing_category)
                    if drawing_category in ("top_copper", "bottom_copper", "inner_copper", "top_paste", "bottom_paste", "outline"):
                        for issue in issues:
                            errors.append(f"GERBER_INVALID ({norm_name}): {issue}")
                    else:
                        for issue in issues:
                            warnings.append(f"GERBER_STRUCTURE ({norm_name}): {issue}")
                    extents = _gerber_extents(text)
                    if extents:
                        item["extents"] = extents
                        if drawing_category == "outline":
                            if extents["widthMm"] <= 0.5 or extents["heightMm"] <= 0.5:
                                errors.append(f"GERBER_OUTLINE_DEGENERATE: {norm_name}: {extents}")
                            elif outline_bbox is None:
                                outline_bbox = extents
                            else:
                                warnings.append(f"GERBER_MULTIPLE_OUTLINES: {norm_name}")
                    elif drawing_category in ("top_copper", "bottom_copper", "inner_copper", "top_paste", "bottom_paste", "outline"):
                        if drawing_category == "outline":
                            errors.append(f"GERBER_OUTLINE_UNPARSEABLE: {norm_name}")
                        else:
                            warnings.append(f"GERBER_NO_COORDINATES: {norm_name}")
            files_info.append(item)

    nonempty_categories = {k for k, v in categories.items() if v}
    if "top_copper" not in nonempty_categories:
        errors.append("GERBER_MISSING_TOP_COPPER")
    if "bottom_copper" not in nonempty_categories:
        errors.append("GERBER_MISSING_BOTTOM_COPPER")
    if "outline" not in nonempty_categories:
        errors.append("GERBER_MISSING_BOARD_OUTLINE")
    if "top_mask" not in nonempty_categories:
        errors.append("GERBER_MISSING_TOP_SOLDER_MASK")
    if "bottom_mask" not in nonempty_categories:
        errors.append("GERBER_MISSING_BOTTOM_SOLDER_MASK")
    if "top_silkscreen" not in nonempty_categories:
        errors.append("GERBER_MISSING_TOP_SILKSCREEN")
    if "bottom_silkscreen" not in nonempty_categories:
        errors.append("GERBER_MISSING_BOTTOM_SILKSCREEN")
    if not drill_files:
        errors.append("GERBER_MISSING_DRILL")
    elif not any(d["hitCount"] > 0 for d in drill_files):
        errors.append("DRILL_NO_HITS")

    def _structured(items: list[str]) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        for item in items:
            m = re.match(r"^([A-Z][A-Z0-9_]+):\s*(.*)$", item)
            if m:
                out.append({"code": m.group(1), "message": m.group(2) or item})
                continue
            m2 = re.match(r"^([A-Z][A-Z0-9_]+)\s*\((.*?)\):\s*(.*)$", item)
            if m2:
                out.append({"code": m2.group(1), "message": f"{m2.group(2)}: {m2.group(3)}"})
                continue
            m3 = re.match(r"^([A-Z][A-Z0-9_]+)$", item)
            if m3:
                out.append({"code": m3.group(1), "message": item})
                continue
            out.append({"code": "GERBER_CHECK", "message": item})
        return out

    return {
        "files": files_info,
        "fileCount": len(files_info),
        "categories": {k: sorted(v) for k, v in sorted(categories.items())},
        "outlineBBoxMm": outline_bbox,
        "drill": drill_files,
        "errors": _structured(errors),
        "warnings": _structured(warnings),
    }


# ---------------------------------------------------------------------------
# Main verification
# ---------------------------------------------------------------------------


class _Collector:
    def __init__(self) -> None:
        self.errors: list[dict[str, Any]] = []
        self.warnings: list[dict[str, Any]] = []

    def error(self, code: str, message: str, **context: Any) -> None:
        item = {"code": code, "message": message}
        if context:
            item["context"] = context
        self.errors.append(item)

    def warn(self, code: str, message: str, **context: Any) -> None:
        item = {"code": code, "message": message}
        if context:
            item["context"] = context
        self.warnings.append(item)


def _cpl_delta(a: float, b: float, tol: float) -> bool:
    return abs(a - b) <= tol + 1e-9


def _angle_delta(a: float, b: float) -> float:
    d = abs((a % 360.0) - (b % 360.0))
    return min(d, 360.0 - d)


def _native_payload(export: dict[str, Any], key: str, col: _Collector) -> bytes | None:
    payload = export.get(key)
    if payload is None:
        col.error(f"MISSING_{key.upper()}", f"Export has no `{key}` payload.")
        return None
    if not isinstance(payload, dict) or payload.get('ok') is not True:
        err = payload.get("error") if isinstance(payload, dict) else "not an object"
        col.error(f"MISSING_{key.upper()}", f"Official {key} export is missing or failed: {err}")
        return None
    try:
        data = b64decode_strict(payload.get('base64'), f'{key} base64')
        if not data or ('size' in payload and payload['size'] != len(data)):
            raise DFMError(f'Empty or inconsistent {key} payload size.')
        return data
    except DFMError as exc:
        col.error(f"INVALID_{key.upper()}", str(exc))
        return None


def _canonical_bom(
    bom_comps: list[dict[str, Any]],
) -> tuple[str, str, list[dict[str, Any]]]:
    grouped: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for comp in bom_comps:
        key = (
            comp["name"],
            comp["footprint"],
            comp["supplierId"],
            comp["manufacturerId"],
        )
        grouped[key].append(comp)
    rows: list[dict[str, Any]] = []
    for key, comps in grouped.items():
        refs = sort_refs([c["ref"] for c in comps])
        rows.append(
            {
                "Comment": key[0],
                "Designators": refs,
                "Designator": ",".join(refs),
                "Footprint": key[1],
                "Quantity": len(refs),
                "LCSC": key[2],
                "ManufacturerPart": key[3],
                "MountTypes": sorted({c["mountType"] for c in comps}),
                "Layers": sorted({c["layer"] for c in comps}),
            }
        )
    rows.sort(key=lambda r: (natural_key(r["Designators"][0]) if r["Designators"] else ("",), r["Comment"], r["LCSC"]))
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["Comment", "Designator", "Footprint", "Quantity", "LCSC Part #", "Manufacturer Part #"])
    for row in rows:
        writer.writerow([row["Comment"], row["Designator"], row["Footprint"], row["Quantity"], row["LCSC"], row["ManufacturerPart"]])
    full = io.StringIO()
    fw = csv.writer(full, lineterminator="\n")
    fw.writerow(["Ref", "Comment", "Footprint", "LCSC", "Manufacturer", "ManufacturerPart", "MountType", "Layer", "AddIntoBom"])
    for comp in sorted(bom_comps, key=lambda c: natural_key(c["ref"])):
        fw.writerow(
            [
                comp["ref"], comp["name"], comp["footprint"], comp["supplierId"], comp["manufacturer"],
                comp["manufacturerId"], comp["mountType"], comp["layer"], "yes" if comp["addIntoBom"] else "no",
            ]
        )
    return buf.getvalue(), full.getvalue(), rows


def _canonical_cpl(cpl_rows: list[dict[str, Any]], bom_by_ref: dict[str, dict[str, Any]]) -> tuple[str, str]:
    def num(value: float, digits: int) -> str:
        return f"{value:.{digits}f}".rstrip("0").rstrip(".") or "0"

    primary = io.StringIO()
    pw = csv.writer(primary, lineterminator="\n")
    pw.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
    extended = io.StringIO()
    ew = csv.writer(extended, lineterminator="\n")
    ew.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation", "Comment", "Footprint", "LCSC"])
    for row in sorted(cpl_rows, key=lambda r: natural_key(r["designator"])):
        layer = "Top" if row["layer"] == "top" else "Bottom"
        line = [row["designator"], num(row["x"], 4), num(row["y"], 4), layer, num(row["rotation"], 3)]
        pw.writerow(line)
        comp = bom_by_ref.get(row["designator"]) or {}
        ew.writerow(line + [row.get("comment") or comp.get("name", ""), row.get("footprint") or comp.get("footprint", ""), row.get("lcsc") or comp.get("supplierId", "")])
    return primary.getvalue(), extended.getvalue()


def verify_manufacturing(
    raw_or_value: dict[str, Any],
    raw_spec: dict[str, Any] | None,
    *,
    approved_plan: dict[str, Any] | None = None,
    for_release: bool = False,
    cache_dir: str | Path | None = None,
    offline: bool = False,
    check_stock: bool = False,
    refresh_stock: bool = False,
    fetcher: Callable[[str, float], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    col = _Collector()
    export = unwrap_export(raw_or_value)
    spec = normalize_spec(raw_spec)
    checks_spec = spec["checks"]
    build_qty = spec["buildQuantity"]
    incomplete = col.error if for_release else col.warn

    if not spec["revision"]:
        col.error("MISSING_REVISION", "Spec revision is required for a release-quality verification.")
    if not valid_timestamp(export.get('exportedAt')):
        incomplete('MISSING_EXPORT_TIME', 'Expected an ISO exportedAt timestamp with a time zone.')

    # Identity expectations
    identity_actual, missing_links, conflicts = export_identity(export)
    identity_expected = spec.get("identity") or {}
    identity_mismatches = []
    for key, expected in identity_expected.items():
        if expected and identity_actual.get(key) != expected:
            identity_mismatches.append({"field": key, "expected": expected, "actual": identity_actual.get(key)})
            col.error("IDENTITY_MISMATCH", f"Export {key} does not match spec: expected {expected}, got {identity_actual.get(key)}.")
    if not identity_actual["pcbUuid"].strip():
        col.error("MISSING_PCB_ID", "Export has no PCB UUID.")
    for field, code in (("projectUuid", "MISSING_PROJECT_ID"), ("boardUuid", "MISSING_BOARD_ID")):
        if not identity_actual[field].strip():
            incomplete(code, f"Export has no {field}.")
    for field in missing_links:
        incomplete('MISSING_IDENTITY_LINK', f'Export has no {field}.')
    for field in conflicts:
        col.error('IDENTITY_MISMATCH', f'Inconsistent export relationship for {field}.')

    for message in export.get("exportErrors") or []:
        col.error("EXPORT_ERROR", str(message))

    # ---- Electrical checks ----
    electrical = export.get("electricalChecks") if isinstance(export.get("electricalChecks"), dict) else {}
    require_drc = for_release or checks_spec.get("requireDrcPass") is not False
    require_ratlines = for_release or checks_spec.get("requireZeroRatlines") is not False
    if not electrical and (require_drc or require_ratlines):
        col.error("MISSING_ELECTRICAL_CHECKS", "Export has no PCB DRC/ratline evidence.")
    drc_info: dict[str, Any] = {"required": require_drc, "passed": None}
    if require_drc:
        drc = electrical.get("drc") if isinstance(electrical.get("drc"), dict) else {}
        drc_ok = (electrical.get("drcPassed") is True and drc.get("state") == "passed"
                  and all(type(drc.get(k)) is int and drc[k] == 0 for k in ("failedItems", "totalCount"))
                  and drc.get("violations") == [])
        drc_info.update(passed=drc_ok, state=drc.get("state"), failedItems=drc.get("failedItems"),
                        totalCount=drc.get("totalCount"), ruleConfiguration=export.get("ruleConfiguration"))
        if not drc_ok:
            col.error("DRC_FAILED", f"Missing or inconsistent clean DRC evidence: {drc_info}")
    else:
        drc_info["skipped"] = "requireDrcPass=false"
        col.warn("DRC_CHECK_DISABLED", "DRC skipped for diagnostic verification; packaging requires a clean DRC.")
    rat = electrical.get("ratlines") if isinstance(electrical.get("ratlines"), dict) else {}
    rat_zero = (rat.get("zero") is True and rat.get("calculation") == "active"
                and type(rat.get("count")) is int and rat["count"] == 0
                and rat.get("hasMore") is False and rat.get("sample") == [])
    drc_info["ratlines"] = {"required": require_ratlines, "zero": rat_zero,
                            "calculation": rat.get("calculation"), "count": rat.get("count"),
                            "hasMore": rat.get("hasMore")}
    if not require_ratlines:
        drc_info['ratlines']['skipped'] = 'requireZeroRatlines=false'
        col.warn('RATLINE_CHECK_DISABLED', 'Zero ratlines not required for this diagnostic; packaging requires proof.')
    if not rat_zero:
        (col.error if require_ratlines else col.warn)(
            "RATLINES_NOT_ZERO", f"Unrouted ratlines are not proven zero: {drc_info['ratlines']}")

    # ---- Components and BOM ----
    components = normalize_export_components(export)
    if not components:
        col.error("NO_COMPONENTS", "Export has no PCB components.")
    ref_counts: dict[str, int] = defaultdict(int)
    for comp in components:
        if comp["ref"]:
            ref_counts[comp["ref"]] += 1
    duplicate_refs = sorted([r for r, n in ref_counts.items() if n > 1], key=natural_key)
    if duplicate_refs:
        col.error("DUPLICATE_REF", f"Duplicate PCB designators: {', '.join(duplicate_refs)}", refs=duplicate_refs)

    bom_comps = sorted([c for c in components if c["addIntoBom"]], key=lambda c: natural_key(c["ref"]))
    if not bom_comps:
        col.error("EMPTY_BOM", "No components with addIntoBom=true were found.")
    bom_by_ref = {c["ref"]: c for c in bom_comps if c["ref"]}

    lcsc_to_signatures: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for comp in bom_comps:
        ref = comp["ref"]
        if not ref:
            col.error("BOM_EMPTY_REF", "A BOM component has an empty designator.")
            continue
        if not is_valid_lcsc_code(comp["supplierId"]):
            col.error("BOM_INVALID_LCSC", f"{ref}: missing/invalid LCSC C-code (supplier={comp['supplier'] or 'empty'}, supplierId={comp['supplierId'] or 'empty'}).", ref=ref)
        if not comp["footprint"]:
            col.error("BOM_MISSING_FOOTPRINT", f"{ref}: footprint is empty.", ref=ref)
        if not comp["name"]:
            col.warn("BOM_EMPTY_COMMENT", f"{ref}: value/comment is empty.", ref=ref)
        if not comp["manufacturerId"]:
            col.warn("BOM_MISSING_MANUFACTURER_PART", f"{ref}: manufacturer part number is empty.", ref=ref)
        if comp["mountType"] not in ("SMT", "THT", "MIXED"):
            col.warn("BOM_UNKNOWN_MOUNT_TYPE", f"{ref}: could not classify assembly type from pads.", ref=ref)
        if comp["supplierId"]:
            lcsc_to_signatures[comp["supplierId"]].add((normalize_text(comp["footprint"]), normalize_text(comp["name"])))
    for code, sigs in lcsc_to_signatures.items():
        if len(sigs) > 1:
            col.error("BOM_PART_DATA_CONFLICT", f"LCSC {code} appears with conflicting footprint/comment values: {sorted(sigs)}", lcsc=code)

    canonical_bom, full_bom, bom_rows = _canonical_bom(bom_comps)
    bom_info = {
        "rows": bom_rows,
        "rowCount": len(bom_rows),
        "refCount": len(bom_comps),
        "smtCount": sum(1 for c in bom_comps if c["mountType"] == "SMT"),
        "thtCount": sum(1 for c in bom_comps if c["mountType"] == "THT"),
        "mixedCount": sum(1 for c in bom_comps if c["mountType"] == "MIXED"),
        "unknownMountCount": sum(1 for c in bom_comps if c["mountType"] not in ("SMT", "THT", "MIXED")),
        "uniqueLcscCount": len({c["supplierId"] for c in bom_comps if c["supplierId"]}),
        "duplicateRefs": duplicate_refs,
    }

    # Native BOM bytes and parity
    native_bom_bytes = _native_payload(export, "nativeBom", col)
    native_bom_info: dict[str, Any] = {"present": native_bom_bytes is not None}
    if native_bom_bytes is not None:
        native_rows, notes = parse_native_bom(native_bom_bytes)
        if native_rows is None:
            native_bom_info["parity"] = "unparsed"
            for note in notes:
                incomplete('NATIVE_BOM_UNPARSED', note)
        else:
            mismatches: list[str] = []
            rows_by_ref: dict[str, str] = {}
            for row in native_rows:
                qty_refs = len(row["refs"])
                if row.get("quantity") is not None and row["quantity"] != qty_refs:
                    mismatches.append(f"quantity {row['quantity']} != {qty_refs} designators for {row['refs']}")
                for ref in row["refs"]:
                    if ref in rows_by_ref:
                        mismatches.append(f"designator {ref} appears in multiple native BOM rows")
                    rows_by_ref[ref] = row.get("lcsc") or ""
            native_refs, bom_refs = set(rows_by_ref), set(bom_by_ref)
            if native_refs != bom_refs:
                missing = sorted(bom_refs - native_refs, key=natural_key)
                extra = sorted(native_refs - bom_refs, key=natural_key)
                mismatches.append(f"ref set differs: missing={missing}, extra={extra}")
            for ref in sorted(native_refs & bom_refs, key=natural_key):
                if normalize_code(rows_by_ref[ref]) != bom_by_ref[ref]["supplierId"]:
                    mismatches.append(f"{ref}: native LCSC {rows_by_ref[ref] or 'empty'} != snapshot {bom_by_ref[ref]['supplierId']}")
            if mismatches:
                col.error("NATIVE_BOM_MISMATCH", "Official native BOM does not match the PCB component snapshot.", details=mismatches[:30])
                native_bom_info["parity"] = "mismatch"
                native_bom_info["mismatches"] = mismatches[:30]
            else:
                native_bom_info["parity"] = "match"
                native_bom_info["parsedRows"] = len(native_rows)
    bom_info["native"] = native_bom_info

    # ---- Decode native CPL and parse Gerber ----
    native_cpl_bytes = _native_payload(export, "nativeCpl", col)
    cpl_rows: list[dict[str, Any]] = []
    cpl_encoding = ""
    cpl_parse_issues: list[str] = []
    if native_cpl_bytes is not None:
        try:
            cpl_rows, cpl_parse_issues, cpl_encoding = parse_cpl(native_cpl_bytes)
        except DFMError as exc:
            col.error("CPL_PARSE_FAILED", str(exc))
        for issue in cpl_parse_issues:
            incomplete('CPL_ROW_SKIPPED', issue)

    gerber_bytes = _native_payload(export, "gerber", col)
    gerber_info: dict[str, Any] = {"present": gerber_bytes is not None}
    if gerber_bytes is not None:
        try:
            gerber_info = analyze_gerber_zip(gerber_bytes)
            gerber_info["present"] = True
            gerber_info["size"] = len(gerber_bytes)
            gerber_info["sha256"] = sha256_bytes(gerber_bytes)
        except DFMError as exc:
            col.error("GERBER_PARSE_FAILED", str(exc))
            gerber_info = {"present": True, "error": str(exc)}
    if gerber_info.get("present") and "error" not in gerber_info:
        # Keep raw findings and record every allowed exception in the release report.
        optional = {
            'requireSolderMask': {'GERBER_MISSING_TOP_SOLDER_MASK', 'GERBER_MISSING_BOTTOM_SOLDER_MASK'},
            'requireSilkscreen': {'GERBER_MISSING_TOP_SILKSCREEN', 'GERBER_MISSING_BOTTOM_SILKSCREEN'},
        }
        if not for_release or (not checks_spec['requireDrill'] and _drill_waiver_supported(export)):
            optional['requireDrill'] = {'GERBER_MISSING_DRILL'}
        if not for_release:
            optional['requireOutline'] = {'GERBER_MISSING_BOARD_OUTLINE'}
            optional['requireTopBottomCopper'] = {'GERBER_MISSING_TOP_COPPER', 'GERBER_MISSING_BOTTOM_COPPER'}
        waived = {code: key for key, codes in optional.items() if not checks_spec[key] for code in codes}
        for err in gerber_info.get("errors") or []:
            if isinstance(err, dict):
                if err.get('code') in waived:
                    col.warn('GERBER_REQUIREMENT_WAIVED', f"{err['code']}: {waived[err['code']]}=false")
                    continue
                col.error(str(err.get("code") or "GERBER_CHECK"), str(err.get("message") or err))
            else:
                col.error("GERBER_CHECK", str(err))
        for warn in gerber_info.get("warnings") or []:
            if isinstance(warn, dict):
                col.warn(str(warn.get("code") or "GERBER_STRUCTURE"), str(warn.get("message") or warn))
            else:
                col.warn("GERBER_STRUCTURE", str(warn))
        # Stackup-aware inner-layer and material checks
        stackup = export.get("stackup") if isinstance(export.get("stackup"), dict) else None
        if stackup and isinstance(stackup.get("layers"), list):
            copper_layers = [l for l in stackup["layers"] if isinstance(l, dict) and str(l.get("kind") or "").lower() == "copper"]
            gerber_info["stackup"] = {
                "unit": stackup.get("unit"),
                "totalThickness": stackup.get("totalThickness"),
                "copperLayerCount": len(copper_layers),
                "layers": [
                    {
                        "layerId": l.get("layerId"),
                        "layerName": l.get("layerName"),
                        "layerType": l.get("layerType"),
                        "kind": l.get("kind"),
                        "thickness": l.get("thickness"),
                    }
                    for l in stackup["layers"]
                    if isinstance(l, dict)
                ],
            }
            layer_ids = [l.get('layerId') for l in copper_layers]
            if (not layer_ids or any(type(n) is not int for n in layer_ids)
                    or len(set(layer_ids)) != len(layer_ids)
                    or ((for_release or checks_spec['requireTopBottomCopper']) and not {1, 2} <= set(layer_ids))):
                incomplete('STACKUP_UNAVAILABLE', 'Missing or inconsistent stackup copper layers.')
            else:
                expected_inner = max(0, len(copper_layers) - 2)
                actual_inner = len((gerber_info.get("categories") or {}).get("inner_copper") or [])
                gerber_info["innerCopperExpected"] = expected_inner
                gerber_info["innerCopperActual"] = actual_inner
                if actual_inner < expected_inner:
                    col.error("GERBER_MISSING_INNER_LAYERS", f"Stackup has {len(copper_layers)} copper layers, expected {expected_inner} inner copper Gerber files, found {actual_inner}.")
                elif actual_inner > expected_inner:
                    incomplete('GERBER_EXTRA_INNER_LAYERS', f'Found {actual_inner} inner copper files but stackup implies {expected_inner}.')
        else:
            incomplete('STACKUP_UNAVAILABLE', 'Export has no stackup; inner copper layer coverage was not checked.')
        # Extents outside outline
        outline_bbox = gerber_info.get("outlineBBoxMm")
        if outline_bbox:
            margin = checks_spec['gerberMaxCoordinateMarginMm']
            for item in gerber_info.get("files") or []:
                ext = item.get("extents")
                cat = item.get("category")
                if not ext or cat in ("outline", "json", "drill", "drill_drawing", "assembly", "component", "other", "other_gerber"):
                    continue
                if (
                    ext["minX"] < outline_bbox["minX"] - margin
                    or ext["minY"] < outline_bbox["minY"] - margin
                    or ext["maxX"] > outline_bbox["maxX"] + margin
                    or ext["maxY"] > outline_bbox["maxY"] + margin
                ):
                    msg = f"{item['name']} extents {ext} extend beyond outline bbox {outline_bbox} by more than {margin} mm."
                    if cat in ("top_silkscreen", "bottom_silkscreen"):
                        col.warn("GERBER_EXTENTS_OUTSIDE_OUTLINE", msg)
                    else:
                        col.error("GERBER_EXTENTS_OUTSIDE_OUTLINE", msg)

    # ---- CPL consistency ----
    cpl_info: dict[str, Any] = {
        "encoding": cpl_encoding,
        "rows": len(cpl_rows),
        "requiredColumns": ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"],
    }
    cpl_by_ref: dict[str, dict[str, Any]] = {}
    for row in cpl_rows:
        ref = row["designator"]
        if ref in cpl_by_ref:
            col.error("CPL_DUPLICATE_REF", f"{ref}: designator appears more than once in CPL.", ref=ref)
        else:
            cpl_by_ref[ref] = row
    if native_cpl_bytes is not None and not cpl_rows:
        col.error("CPL_EMPTY", "CPL has no usable placement rows.")

    # Scope: SMT parts must be in CPL unless explicitly excluded with a reason.
    excluded = dict(spec["cpl"]["excludeRefs"])
    included_extra = set(spec["cpl"]["includeRefs"])
    for ref, reason in excluded.items():
        if ref not in bom_by_ref:
            incomplete("CPL_EXCLUDE_UNKNOWN_REF", f"CPL exclude list references {ref}, which is not in the BOM.")
        if not reason:
            incomplete('CPL_EXCLUSION_WITHOUT_REASON', f'{ref} is excluded from CPL without a documented reason.')
    for ref in sorted(included_extra):
        if ref not in bom_by_ref:
            incomplete("CPL_INCLUDE_UNKNOWN_REF", f"CPL include list references {ref}, which is not in the BOM.")
    smt_refs = {c["ref"] for c in bom_comps if c["mountType"] == "SMT"}
    tht_refs = {c["ref"] for c in bom_comps if c["mountType"] in ("THT", "MIXED")}
    unknown_refs = {c["ref"] for c in bom_comps if c["mountType"] not in ("SMT", "THT", "MIXED")}
    expected_cpl_refs = ((smt_refs | unknown_refs) | (included_extra & set(bom_by_ref))) - set(excluded)
    actual_cpl_refs = set(cpl_by_ref)
    missing_cpl = sorted(expected_cpl_refs - actual_cpl_refs, key=natural_key)
    if missing_cpl:
        col.error("CPL_MISSING_REFS", f"CPL is missing required SMT placement(s): {', '.join(missing_cpl)}", refs=missing_cpl)
    extra_not_bom = sorted(actual_cpl_refs - set(bom_by_ref), key=natural_key)
    if extra_not_bom:
        col.error("CPL_REF_NOT_IN_BOM", f"CPL contains designator(s) absent from the BOM: {', '.join(extra_not_bom)}", refs=extra_not_bom)
    tht_in_cpl = sorted(actual_cpl_refs & tht_refs, key=natural_key)
    if tht_in_cpl:
        if checks_spec.get("allowThtInCpl", True):
            col.warn("CPL_THT_PRESENT", f"CPL contains through-hole/mixed designator(s): {', '.join(tht_in_cpl)}. Confirm the assembler accepts them in the placement file.", refs=tht_in_cpl)
        else:
            col.error("CPL_THT_NOT_ALLOWED", f"CPL contains through-hole/mixed designator(s) but allowThtInCpl=false: {', '.join(tht_in_cpl)}", refs=tht_in_cpl)
    excluded_present = sorted(actual_cpl_refs.intersection(excluded), key=natural_key)
    if excluded_present:
        incomplete('CPL_EXCLUDED_PRESENT', f"CPL still contains excluded placements: {', '.join(excluded_present)}", refs=excluded_present)

    # Coordinates / layers / rotation / duplicates / bounds
    tol = checks_spec['coordinateToleranceMm']
    rot_tol = checks_spec['rotationToleranceDeg']
    collision_tol = checks_spec['duplicateCenterToleranceMm']
    outline_bbox = gerber_info.get("outlineBBoxMm") if isinstance(gerber_info, dict) else None
    margin = checks_spec['placementMarginMm']
    rotation_mismatches: list[dict[str, Any]] = []
    coordinate_mismatches: list[dict[str, Any]] = []
    for ref in sorted(actual_cpl_refs, key=natural_key):
        row = cpl_by_ref[ref]
        comp = bom_by_ref.get(ref)
        if not comp:
            continue
        if row.get('lcsc') and row['lcsc'] != comp['supplierId']:
            col.error('CPL_LCSC_MISMATCH', f'{ref}: CPL supplier part differs from the BOM.', ref=ref)
        if (row['layer'] != comp['layer'] or (comp['layerId'] is not None and
                (type(comp['layerId']) is not int or comp['layerId'] != {'top': 1, 'bottom': 2}.get(comp['layer'])))):
            col.error("CPL_LAYER_MISMATCH", f"{ref}: CPL layer {row['layer']} != PCB snapshot layer {comp['layer']}.", ref=ref)
        if comp["xMm"] is None or comp["yMm"] is None:
            col.error("CPL_SNAPSHOT_NO_COORDS", f"{ref}: PCB snapshot has no coordinates.", ref=ref)
        else:
            if abs(row["x"] - comp["xMm"]) > tol + 1e-9 or abs(row["y"] - comp["yMm"]) > tol + 1e-9:
                coordinate_mismatches.append({"ref": ref, "cpl": [row["x"], row["y"]], "snapshot": [comp["xMm"], comp["yMm"]]})
                col.error(
                    "CPL_COORD_MISMATCH",
                    f"{ref}: CPL ({row['x']:.4f}, {row['y']:.4f}) mm differs from PCB snapshot ({comp['xMm']:.4f}, {comp['yMm']:.4f}) mm by more than {tol} mm.",
                    ref=ref,
                )
            if comp['rotation'] is None:
                col.error('CPL_SNAPSHOT_NO_ROTATION', f'{ref}: PCB snapshot has no valid rotation.', ref=ref)
            elif _angle_delta(row["rotation"], comp["rotation"]) > rot_tol + 1e-9:
                rotation_mismatches.append({"ref": ref, "cpl": row["rotation"], "snapshot": comp["rotation"]})
                msg = f"{ref}: CPL rotation {row['rotation']:.3f}° differs from PCB snapshot {comp['rotation']:.3f}° beyond {rot_tol}° (footprint convention check)."
                if checks_spec.get("rotationStrict"):
                    col.error("CPL_ROTATION_MISMATCH", msg, ref=ref)
                else:
                    col.warn("CPL_ROTATION_MISMATCH", msg)
        if row.get("comment") and comp.get("name") and not scalar_equal(row["comment"], comp["name"]):
            col.warn("CPL_COMMENT_MISMATCH", f"{ref}: CPL value '{row['comment']}' differs from BOM comment '{comp['name']}'.", ref=ref)
        if row.get("footprint") and comp.get("footprint") and normalize_text(row["footprint"]) != normalize_text(comp["footprint"]):
            col.warn("CPL_FOOTPRINT_MISMATCH", f"{ref}: CPL footprint '{row['footprint']}' differs from BOM footprint '{comp['footprint']}'.", ref=ref)
        if outline_bbox:
            if (
                row["x"] < outline_bbox["minX"] - margin
                or row["x"] > outline_bbox["maxX"] + margin
                or row["y"] < outline_bbox["minY"] - margin
                or row["y"] > outline_bbox["maxY"] + margin
            ):
                col.error(
                    "CPL_OUTSIDE_BOARD",
                    f"{ref}: placement center ({row['x']:.3f}, {row['y']:.3f}) mm lies outside the outline bbox {outline_bbox} + {margin} mm margin.",
                    ref=ref,
                )
    # Same-side center collisions (distinct refs)
    by_layer: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in cpl_rows:
        by_layer[row["layer"]].append(row)
    for layer, rows in by_layer.items():
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                a, b = rows[i], rows[j]
                if a["designator"] == b["designator"]:
                    continue
                dist = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
                if dist <= collision_tol:
                    col.error(
                        "CPL_CENTER_COLLISION",
                        f"{layer}: {a['designator']} and {b['designator']} placement centers are {dist:.4f} mm apart (<= {collision_tol} mm).",
                    )
    cpl_info.update(
        {
            "cplRefs": len(actual_cpl_refs),
            "expectedCplRefs": sorted(expected_cpl_refs, key=natural_key),
            "expectedCplCount": len(expected_cpl_refs),
            "smtRefs": sorted(smt_refs, key=natural_key),
            "thtRefs": sorted(tht_refs, key=natural_key),
            "excludedRefs": excluded,
            "missingSmtRefs": missing_cpl,
            "extraRefsNotInBom": extra_not_bom,
            "thtInCpl": tht_in_cpl,
            "coordinateMismatches": coordinate_mismatches[:50],
            "rotationDifferences": rotation_mismatches[:50],
            "cplTopCount": sum(1 for r in cpl_rows if r["layer"] == "top"),
            "cplBottomCount": sum(1 for r in cpl_rows if r["layer"] == "bottom"),
        }
    )

    # Paste layers must exist for each SMT side present in CPL.
    cats = (gerber_info.get("categories") or {}) if isinstance(gerber_info, dict) else {}
    if gerber_info.get('present') and 'error' not in gerber_info:
        paste_sides = {row['layer'] for row in cpl_rows
                       if bom_by_ref.get(row['designator'], {}).get('mountType') != 'THT'}
        for side in sorted(paste_sides):
            if not cats.get(f'{side}_paste'):
                code = f'GERBER_MISSING_{side.upper()}_PASTE'
                if checks_spec['requirePasteForSmt']:
                    col.error(code, f'CPL has {side}-side placements but Gerber has no {side} paste-mask layer.')
                else:
                    col.warn('GERBER_REQUIREMENT_WAIVED', f'{code}: requirePasteForSmt=false')

    # ---- Canonical placement artifacts ----
    canonical_cpl = extended_cpl = ""
    if cpl_rows:
        canonical_cpl, extended_cpl = _canonical_cpl(cpl_rows, bom_by_ref)
        cpl_info["canonicalRows"] = len(cpl_rows)
        cpl_info["canonicalColumns"] = ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"]

    # ---- Approved substitution plan parity ----
    plan_info: dict[str, Any] = {"checked": False, "passed": None}
    expected_plan = spec.get('approvedPlanId')
    if expected_plan is not None and (not isinstance(approved_plan, dict) or not expected_plan
                                      or approved_plan.get('planId') != expected_plan):
        col.error('APPROVED_PLAN_REQUIRED', 'Supply the approved plan matching spec.approvedPlanId.')
        plan_info['passed'] = False
    if approved_plan is not None:
        plan_info["checked"] = True
        try:
            verify_plan_integrity(approved_plan, require_approval=True)
            for key in ("projectUuid", "boardUuid", "pcbUuid"):
                plan_value = str((approved_plan.get("identity") or {}).get(key) or "")
                if identity_actual.get(key) != plan_value:
                    col.error("APPROVED_PLAN_IDENTITY_MISMATCH", f"Approved plan {key} {plan_value} does not match export {identity_actual.get(key)}.")
            if int(approved_plan.get("buildQuantity") or 0) != build_qty:
                col.error("APPROVED_PLAN_BUILD_QTY_MISMATCH", f"Release buildQuantity {build_qty} differs from approved plan buildQuantity {approved_plan.get('buildQuantity')}.")
            plan_rev = str(approved_plan.get("revision") or "")
            if plan_rev != spec["revision"]:
                col.error("APPROVED_PLAN_REVISION_MISMATCH", f"Release revision '{spec['revision']}' differs from approved plan revision '{plan_rev}'.")
            target = approved_plan.get("targetSignature") if isinstance(approved_plan.get("targetSignature"), dict) else {}
            current_sig = {
                ref: {"lcsc": comp["supplierId"], "comment": comp["name"], "footprint": comp["footprint"]}
                for ref, comp in bom_by_ref.items()
            }
            missing_refs = sorted(set(target) - set(current_sig), key=natural_key)
            extra_refs = sorted(set(current_sig) - set(target), key=natural_key)
            if missing_refs:
                col.error("APPROVED_PLAN_REF_MISSING", f"Approved plan target references are missing from the current BOM: {', '.join(missing_refs)}", refs=missing_refs)
            if extra_refs:
                col.error("UNAPPROVED_REF_ADDED", f"Current BOM contains designators absent from the approved plan target: {', '.join(extra_refs)}", refs=extra_refs)
            part_mismatches: list[dict[str, Any]] = []
            for ref in sorted(set(target) & set(current_sig), key=natural_key):
                tgt, cur = target[ref] or {}, current_sig[ref]
                ok = (
                    normalize_code(tgt.get("lcsc")) == cur["lcsc"]
                    and scalar_equal(cur["comment"], tgt.get("comment"))
                    and normalize_text(cur["footprint"]) == normalize_text(tgt.get("footprint"))
                )
                if not ok:
                    part_mismatches.append({"ref": ref, "expected": tgt, "actual": cur})
                    col.error("UNAPPROVED_PART_CHANGE", f"{ref}: current BOM part {cur} does not match approved target {tgt}.", ref=ref)
            plan_info.update(
                {
                    "planId": approved_plan.get("planId"),
                    "approval": approved_plan.get("approval"),
                    "targetMatched": not (missing_refs or extra_refs or part_mismatches),
                    "mismatches": part_mismatches[:50],
                    "changesApproved": len(approved_plan.get("changes") or []),
                }
            )
        except DFMError as exc:
            col.error("APPROVED_PLAN_INVALID", str(exc))
            plan_info["passed"] = False
        plan_info["passed"] = not any(
            e["code"].startswith(("APPROVED_PLAN", "UNAPPROVED")) for e in col.errors
        )

    # ---- Stock gate ----
    stock_required = bool(spec["stock"].get("required") or check_stock)
    stock_info: dict[str, Any] = {
        "required": stock_required,
        "checked": False,
        "status": "skipped" if not stock_required else "pending",
        "rows": [],
    }
    if stock_required and bom_comps:
        stock_info["checked"] = True
        usage_by_code: dict[str, int] = defaultdict(int)
        for comp in bom_comps:
            if comp["supplierId"]:
                usage_by_code[comp["supplierId"]] += int(build_qty)
        for code in sorted(usage_by_code, key=natural_key):
            need = required_units(usage_by_code[code], spec["costModel"])
            meta = get_lcsc(code, cache_dir=cache_dir, offline=offline, refresh=refresh_stock, fetcher=fetcher)
            row: dict[str, Any] = {
                "lcsc": code,
                "usage": usage_by_code[code],
                "requiredQty": need,
                "source": meta.get("servedFrom") or meta.get("source") or "",
                "fetchedAt": meta.get("fetchedAt") or "",
            }
            if meta.get("status") != "ok":
                row.update({"status": "unavailable", "error": meta.get("error") or meta.get("status")})
                col.error("STOCK_DATA_UNAVAILABLE", f"{code}: LCSC stock metadata unavailable ({row['error']}).", lcsc=code)
            else:
                stock = meta.get("stockNumber")
                row.update(
                    {
                        "stockNumber": stock,
                        "basic": meta.get("basic"),
                        "smtLabel": meta.get("smtLabel") or "",
                        "productModel": meta.get("productModel") or "",
                    }
                )
                if stock is None:
                    row["status"] = "unknown"
                    col.error("STOCK_UNKNOWN", f"{code}: LCSC stockNumber is missing.", lcsc=code)
                elif int(stock) < need:
                    row["status"] = "insufficient"
                    col.error("INSUFFICIENT_STOCK", f"{code}: stock {stock} < required {need} for build quantity {build_qty}.", lcsc=code)
                else:
                    row["status"] = "ok"
            stock_info["rows"].append(row)
        stock_info["status"] = "failed" if any(
            e["code"] in ("STOCK_DATA_UNAVAILABLE", "STOCK_UNKNOWN", "INSUFFICIENT_STOCK") for e in col.errors
        ) else "passed"
        stock_info["basicCount"] = sum(1 for r in stock_info["rows"] if r.get("basic") is True)
        stock_info["extendedCount"] = sum(1 for r in stock_info["rows"] if r.get("basic") is False)

    # ---- Artifacts and summary ----
    artifacts: dict[str, Any] = {
        "canonicalBomCsv": canonical_bom,
        "fullBomCsv": full_bom,
        "canonicalCplCsv": canonical_cpl,
        "extendedCplCsv": extended_cpl,
        "nativeBomBase64": base64.b64encode(native_bom_bytes).decode("ascii") if native_bom_bytes else None,
        "nativeCplBase64": base64.b64encode(native_cpl_bytes).decode("ascii") if native_cpl_bytes else None,
        "gerberBase64": base64.b64encode(gerber_bytes).decode("ascii") if gerber_bytes else "",
    }
    verdict = "FAIL" if col.errors else ("PASS_WITH_WARNINGS" if col.warnings else "PASS")
    result = {
        "schemaVersion": 1,
        "kind": "bom-dfm-verification",
        'forRelease': for_release,
        'artifactsSha256': sha256_json(artifacts),
        "exportSha256": sha256_json(export),
        "approvedPlanSha256": sha256_json(approved_plan) if approved_plan is not None else None,
        "verifiedAt": now_iso(),
        "generator": "easyeda-pro-bom-dfm",
        "verdict": verdict,
        "summary": {
            "errors": len(col.errors),
            "warnings": len(col.warnings),
            "revision": spec["revision"],
            "buildQuantity": build_qty,
            "currency": spec["costModel"].get("currency") or "",
            "bomRows": len(bom_rows),
            "bomRefs": len(bom_comps),
            "bomUniqueLcsc": bom_info["uniqueLcscCount"],
            "smtRefs": bom_info["smtCount"],
            "thtRefs": bom_info["thtCount"],
            "cplRows": len(cpl_rows),
            "cplExpected": cpl_info.get("expectedCplCount"),
            "gerberFiles": gerber_info.get("fileCount"),
            "drcPassed": drc_info.get("passed"),
            "ratlinesZero": rat_zero if require_ratlines else None,
            "stockStatus": stock_info["status"],
            "approvedPlanChecked": plan_info["checked"],
            "approvedPlanPassed": plan_info.get("passed"),
        },
        "identity": {
            "actual": identity_actual,
            "expected": identity_expected,
            "projectTitle": (export.get("project") or {}).get("title") or "",
            "boardName": (export.get("board") or {}).get("name") or "",
            "pcbName": (export.get("pcb") or {}).get("name") or "",
            "exportedAt": export.get("exportedAt") or "",
            "exportSchemaVersion": export.get("schemaVersion"),
        },
        "errors": col.errors,
        "warnings": col.warnings,
        "checks": {
            "electrical": drc_info,
            "bom": bom_info,
            "cpl": cpl_info,
            "gerber": {k: v for k, v in gerber_info.items() if k not in ("files",)},
            "gerberFiles": gerber_info.get("files") or [],
            "stock": stock_info,
            "approvedPlan": plan_info,
        },
        "artifacts": artifacts,
        "spec": {**spec, "_lockedRefs": None, "_lockedLcscs": None},
    }
    # Strip internal helper keys from the serialized spec.
    result["spec"] = {k: v for k, v in result["spec"].items() if not k.startswith("_")}
    return result


def render_verification_html(verification: dict[str, Any]) -> str:
    esc = html.escape
    v = verification
    verdict = str(v.get("verdict") or "")
    cls = "ok" if verdict == "PASS" else ("warn" if verdict == "PASS_WITH_WARNINGS" else "bad")
    s = v.get("summary") or {}

    def errors_list(items: list[dict[str, Any]]) -> str:
        if not items:
            return "<p>None.</p>"
        return "<ul>" + "".join(
            f"<li><code>{esc(str(i.get('code')))}</code> {esc(str(i.get('message')))}</li>" for i in items
        ) + "</ul>"

    checks = v.get("checks") or {}
    bom = checks.get("bom") or {}
    cpl = checks.get("cpl") or {}
    gerber = checks.get("gerber") or {}
    stock = checks.get("stock") or {}
    electrical = checks.get("electrical") or {}
    plan = checks.get("approvedPlan") or {}
    bom_rows = bom.get("rows") or []
    bom_html = (
        "<table><thead><tr><th>Comment</th><th>Designator</th><th>Footprint</th><th>Qty</th><th>LCSC</th><th>Mfr Part</th></tr></thead><tbody>"
        + "".join(
            f"<tr><td>{esc(str(r.get('Comment','')))}</td><td>{esc(str(r.get('Designator','')))}</td>"
            f"<td>{esc(str(r.get('Footprint','')))}</td><td>{esc(str(r.get('Quantity','')))}</td>"
            f"<td>{esc(str(r.get('LCSC','')))}</td><td>{esc(str(r.get('ManufacturerPart','')))}</td></tr>"
            for r in bom_rows
        )
        + "</tbody></table>"
    )
    gerber_files = checks.get("gerberFiles") or []
    gerber_html = (
        "<table><thead><tr><th>File</th><th>Category</th><th>Size</th><th>Extents / notes</th></tr></thead><tbody>"
        + "".join(
            f"<tr><td>{esc(str(f.get('name','')))}</td><td>{esc(str(f.get('category','')))}</td>"
            f"<td>{esc(str(f.get('size','')))}</td><td><small>{esc(str(f.get('extents') or f.get('excellon') or ''))}</small></td></tr>"
            for f in gerber_files
        )
        + "</tbody></table>"
    )
    stock_rows = stock.get("rows") or []
    stock_html = (
        "<table><thead><tr><th>LCSC</th><th>Required</th><th>Stock</th><th>Tier</th><th>Source</th><th>Status</th></tr></thead><tbody>"
        + "".join(
            f"<tr><td>{esc(str(r.get('lcsc','')))}</td><td>{esc(str(r.get('requiredQty','')))}</td>"
            f"<td>{esc(str(r.get('stockNumber','')))}</td><td>{esc(str(r.get('smtLabel','')))}</td>"
            f"<td>{esc(str(r.get('source','')))}</td><td>{esc(str(r.get('status','')))}</td></tr>"
            for r in stock_rows
        )
        + "</tbody></table>"
        if stock_rows else f"<p>Stock check: <b>{esc(str(stock.get('status','skipped')))}</b></p>"
    )
    plan_html = (
        f"<p>Checked: <b>{esc(str(plan.get('checked')))}</b> · passed: <b>{esc(str(plan.get('passed')))}</b> · planId: <code>{esc(str(plan.get('planId') or '—'))}</code></p>"
        if plan.get("checked") else "<p>No approved substitution plan was supplied; substitution approval parity was not checked.</p>"
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>BOM / CPL / Gerber Verification</title>
<style>
:root {{ color-scheme: light dark; --bg:#f6f7f9; --card:#fff; --ink:#17202a; --muted:#5d6d7e; --line:#d5dbe1; --ok:#1e7d4f; --warn:#9a6700; --bad:#b42318; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#11161c; --card:#18202a; --ink:#ecf0f3; --muted:#9fb0c0; --line:#2c3947; --ok:#5cd18c; --warn:#f0b849; --bad:#ff7b72; }} }}
body {{ margin:0; padding:28px; background:var(--bg); color:var(--ink); font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
h1 {{ margin:0 0 4px; font-size:24px; }} h2 {{ margin:28px 0 10px; font-size:17px; }}
.sub {{ color:var(--muted); margin-bottom:14px; }} .verdict {{ font-size:20px; font-weight:800; padding:12px 16px; border-radius:10px; border:1px solid var(--line); background:var(--card); }}
.ok {{ color:var(--ok); }} .warn {{ color:var(--warn); }} .bad {{ color:var(--bad); }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:10px; margin:14px 0; }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:10px 12px; }}
.card .k {{ color:var(--muted); font-size:12px; text-transform:uppercase; letter-spacing:.04em; }} .card .v {{ font-size:18px; font-weight:700; margin-top:3px; }}
table {{ width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--line); }}
th, td {{ text-align:left; vertical-align:top; padding:7px 9px; border-bottom:1px solid var(--line); font-size:13px; }}
th {{ color:var(--muted); background:rgba(127,127,127,.08); font-size:12px; }} tr:last-child td {{ border-bottom:none; }}
.panel {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:10px 14px; }} code {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace; }}
.scroll {{ overflow-x:auto; }} footer {{ color:var(--muted); margin-top:22px; font-size:12px; }}
</style></head><body>
<h1>Manufacturing Verification Report · {'Release' if v.get('forRelease') else 'Diagnostic only'}</h1>
<div class="sub">Project / Board / PCB: {esc(' / '.join(str(v['identity']['actual'].get(k) or '—') for k in ('projectUuid', 'boardUuid', 'pcbUuid')))}</div>
<div class="sub">Revision <b>{esc(str(s.get('revision') or '—'))}</b> · build qty <b>{esc(str(s.get('buildQuantity')))}</b> · verified {esc(str(v.get('verifiedAt')))}</div>
<div class="verdict {cls}">{esc(verdict)}</div>
<div class="grid">
<div class="card"><div class="k">Errors</div><div class="v">{esc(str(s.get('errors')))}</div></div>
<div class="card"><div class="k">Warnings</div><div class="v">{esc(str(s.get('warnings')))}</div></div>
<div class="card"><div class="k">BOM rows / refs</div><div class="v">{esc(str(s.get('bomRows')))} / {esc(str(s.get('bomRefs')))}</div></div>
<div class="card"><div class="k">CPL rows / expected</div><div class="v">{esc(str(s.get('cplRows')))} / {esc(str(s.get('cplExpected')))}</div></div>
<div class="card"><div class="k">Gerber files</div><div class="v">{esc(str(s.get('gerberFiles')))}</div></div>
<div class="card"><div class="k">DRC / ratlines</div><div class="v">{esc(str(s.get('drcPassed')))} / {esc(str(s.get('ratlinesZero')))}</div></div>
<div class="card"><div class="k">Stock gate</div><div class="v">{esc(str(s.get('stockStatus')))}</div></div>
<div class="card"><div class="k">Approved plan</div><div class="v">{esc(str(s.get('approvedPlanPassed')))}</div></div>
</div>
<h2 class="bad">Blocking errors</h2><div class="panel">{errors_list(v.get('errors') or [])}</div>
<h2 class="warn">Warnings</h2><div class="panel">{errors_list(v.get('warnings') or [])}</div>
<h2>Checks</h2><div class="panel">
<p><b>DRC:</b> passed={esc(str(electrical.get('passed')))}, state={esc(str(electrical.get('state')))}, failedItems={esc(str(electrical.get('failedItems')))}, totalCount={esc(str(electrical.get('totalCount')))}</p>
<p><b>CPL:</b> expected={esc(str(cpl.get('expectedCplCount')))}, actual={esc(str(cpl.get('cplRefs')))}, top={esc(str(cpl.get('cplTopCount')))}, bottom={esc(str(cpl.get('cplBottomCount')))}; missing={esc(str(cpl.get('missingSmtRefs')))}</p>
<p><b>Gerber:</b> outline={esc(str(gerber.get('outlineBBoxMm')))}; stackup={esc(str((gerber.get('stackup') or {}).get('copperLayerCount')))} copper layers; drill files={esc(str(len(gerber.get('drill') or [])))}</p>
{plan_html}
</div>
<h2>BOM (canonical)</h2><div class="scroll">{bom_html}</div>
<h2>Stock snapshot</h2><div class="scroll">{stock_html}</div>
<h2>Gerber archive contents</h2><div class="scroll">{gerber_html}</div>
<footer>Generated by easyeda-pro-bom-dfm. Structural BOM/CPL/Gerber gates do not replace the fabricator's final CAM/DFM review or a quote.</footer>
</body></html>"""


def error_codes(result: dict[str, Any]) -> list[str]:
    return [str(e.get("code")) for e in result.get("errors") or []]
