"""Shared utilities for the easyeda-pro-bom-dfm scripts (standard library only)."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class DFMError(RuntimeError):
    """A user-facing, actionable failure."""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def valid_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or 'T' not in value:
        return False
    try:
        timestamp = value[:-1] + '+00:00' if value.endswith('Z') else value
        return datetime.fromisoformat(timestamp).tzinfo is not None
    except ValueError:
        return False


def load_json(path: str | os.PathLike[str]) -> Any:
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def write_json(path: str | os.PathLike[str], obj: Any, *, indent: int | None = 2) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=indent, sort_keys=False)
        fh.write("\n")


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_json(obj: Any) -> str:
    return sha256_text(canonical_json(obj))


def sha256_file(path: str | os.PathLike[str]) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_filename(text: str, fallback: str = "artifact") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(text or "").strip())
    cleaned = cleaned.strip("._-")
    return cleaned[:80] or fallback


def natural_key(text: str) -> tuple[Any, ...]:
    parts = re.split(r"(\d+)", str(text or ""))
    return tuple(int(p) if p.isdigit() else p.lower() for p in parts)


def sort_refs(refs: list[str] | tuple[str, ...]) -> list[str]:
    return sorted({str(r).strip() for r in refs if str(r).strip()}, key=natural_key)


def b64decode_strict(value: Any, label: str = "base64 payload") -> bytes:
    if not isinstance(value, str) or not value:
        raise DFMError(f"Missing {label}.")
    try:
        return base64.b64decode(value, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise DFMError(f"Invalid {label}: {exc}") from exc


def base64_of_file(path: str | os.PathLike[str]) -> str:
    return base64.b64encode(Path(path).read_bytes()).decode("ascii")


def detect_lceda_cli(explicit: str | None = None) -> str:
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    env_cli = os.environ.get("LCEDA_PRO_CLI")
    if env_cli:
        candidates.append(env_cli)
    candidates.extend(
        [
            "/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro",
            "/Applications/JLCEDA Pro.app/Contents/MacOS/LCEDA-Pro",
        ]
    )
    for name in ("LCEDA-Pro", "lceda-pro"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    raise DFMError(
        "LCEDA-Pro CLI was not found. Pass --lceda-cli <path> or set LCEDA_PRO_CLI "
        "(macOS default: /Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro)."
    )


def extract_cli_value(envelope: Any) -> Any:
    """Validate a LCEDA-Pro invoke JSON envelope and return its `value`."""
    if not isinstance(envelope, dict):
        raise DFMError("LCEDA-Pro invoke did not return a JSON object.")
    if envelope.get("ok") is not True:
        err = envelope.get("error") or envelope
        raise DFMError(f"LCEDA-Pro invoke failed: {err}")
    if "value" not in envelope:
        raise DFMError("LCEDA-Pro invoke returned ok:true without a value.")
    return envelope["value"]


def unwrap_export(raw: Any) -> dict[str, Any]:
    """Accept either a raw invoke envelope or an already-unwrapped export value."""
    if not isinstance(raw, dict):
        raise DFMError("Manufacturing export must be a JSON object.")
    if 'ok' in raw and raw['ok'] is not True:
        raise DFMError('Manufacturing export invocation failed.')
    if "ok" in raw and "value" in raw and "components" not in raw:
        raw = extract_cli_value(raw)
    if not isinstance(raw, dict) or not isinstance(raw.get("components"), list):
        raise DFMError("Manufacturing export is missing a components list. Run export_manufacturing.js first.")
    for key in ('project', 'board', 'pcb'):
        if key in raw and not isinstance(raw[key], dict):
            raise DFMError(f'Invalid {key} identity record.')
        if not isinstance(raw.get(key, {}).get('uuid', ''), str):
            raise DFMError(f'Invalid {key} UUID.')
    if not isinstance(raw.get('pcbUuid', ''), str):
        raise DFMError('Invalid pcbUuid.')
    return raw


def export_identity(export: dict[str, Any]) -> tuple[dict[str, str], list[str], list[str]]:
    """Return identifiers, missing required links and contradictory links separately."""
    board, pcb = export.get('board', {}), export.get('pcb', {})
    identity = {
        'projectUuid': export.get('project', {}).get('uuid', ''),
        'boardUuid': board.get('uuid', ''),
        'pcbUuid': pcb.get('uuid') or export.get('pcbUuid', ''),
    }
    missing, conflicts = [], []
    for field, value, key in [('board.pcbUuid', board.get('pcbUuid'), 'pcbUuid'),
                              ('pcb.parentProjectUuid', pcb.get('parentProjectUuid'), 'projectUuid')]:
        if value is None or (isinstance(value, str) and not value.strip()):
            missing.append(field)
        elif value != identity[key]:
            conflicts.append(field)
    if export.get('pcbUuid') and export['pcbUuid'] != identity['pcbUuid']:
        conflicts.append('pcbUuid')
    return identity, missing, conflicts


def normalize_export_components(export_value: dict[str, Any]) -> list[dict[str, Any]]:
    """Clean component records while preserving the exact exported placement data."""
    def measurement(value):
        if isinstance(value, bool):
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if math.isfinite(number) else None

    out: list[dict[str, Any]] = []
    for raw in export_value.get("components") or []:
        if not isinstance(raw, dict) or type(raw.get('addIntoBom')) is not bool:
            raise DFMError('Invalid component record or missing boolean addIntoBom.')
        ref = str(raw.get("ref") or "").strip()
        name = str(raw.get('name') or '').strip()
        props = raw.get('otherProperty')
        if name == '={Value}' and isinstance(props, dict):
            value = props.get('Value')
            if type(value) in (str, int, float) and str(value).strip():
                name = str(value).strip()
        elif name == '={Manufacturer Part}' and str(raw.get('manufacturerId') or '').strip():
            name = str(raw['manufacturerId']).strip()
        layer = str(raw.get("layer") or "").strip().lower()
        if not layer:
            layer_id = raw.get("layerId")
            layer = {1: 'top', 2: 'bottom'}.get(layer_id, '') if type(layer_id) is int else ''
        out.append(
            {
                "ref": ref,
                "name": name,
                "footprint": str(raw.get("footprint") or "").strip(),
                "layerId": raw.get("layerId"),
                "layer": layer,
                "xMm": measurement(raw.get('xMm')),
                "yMm": measurement(raw.get('yMm')),
                "rotation": measurement(raw.get('rotation')),
                "supplier": str(raw.get("supplier") or "").strip(),
                "supplierId": str(raw.get("supplierId") or "").strip().upper(),
                "manufacturer": str(raw.get("manufacturer") or "").strip(),
                "manufacturerId": str(raw.get("manufacturerId") or "").strip(),
                "addIntoBom": bool(raw.get("addIntoBom", False)),
                "mountType": str(raw.get("mountType") or "UNKNOWN").strip().upper(),
                "padCount": int(raw.get("padCount") or 0),
                "holePadCount": int(raw.get("holePadCount") or 0),
                "smdPadCount": int(raw.get("smdPadCount") or 0),
                "uniqueId": raw.get("uniqueId") or "",
            }
        )
    return out


def _parse_json_stdout(stdout: str) -> Any:
    text = stdout.strip()
    if not text:
        raise DFMError("LCEDA-Pro invoke returned empty output.")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Be tolerant of a leading log line, but still require one complete JSON value.
        start = text.find("{")
        if start >= 0:
            try:
                return json.loads(text[start:])
            except json.JSONDecodeError:
                pass
        raise DFMError(f"LCEDA-Pro invoke output was not valid JSON: {text[:400]}")


def run_lceda(
    cli: str,
    session: str,
    code_file: str | os.PathLike[str],
    *,
    args: dict[str, Any] | None = None,
    timeout_ms: int = 120_000,
) -> Any:
    """Run a code file against the user's live session and return the unwrapped value."""
    code_path = Path(code_file)
    if not code_path.is_file():
        raise DFMError(f"Code file not found: {code_path}")
    if not session:
        raise DFMError("A live LCEDA-Pro --session is required.")
    env = os.environ.copy()
    env.pop("ELECTRON_RUN_AS_NODE", None)
    cmd = [cli, "invoke", "--session", str(session), "--code-file", str(code_path)]
    if args is not None:
        args_json = json.dumps(args, ensure_ascii=False, separators=(",", ":"))
        if len(args_json) > 24_000:
            raise DFMError("Invocation arguments are too large; split the request into smaller chunks.")
        cmd.extend(["--args", args_json])
    if timeout_ms:
        cmd.extend(["--timeout", str(int(timeout_ms))])
    try:
        proc = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            timeout=max(5.0, timeout_ms / 1000.0 + 15.0),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise DFMError(
            "LCEDA-Pro invoke timed out. Do not assume it failed; inspect the live document before retrying."
        ) from exc
    # Decode after capture: Windows pipe readers otherwise use the active ANSI code page.
    stderr = proc.stderr.decode('utf-8', errors='replace').strip()
    try:
        stdout = proc.stdout.decode('utf-8-sig')
    except UnicodeDecodeError as exc:
        raise DFMError('LCEDA-Pro returned invalid UTF-8; discard the capture.') from exc
    if proc.returncode != 0 and not stdout.strip():
        raise DFMError(f"LCEDA-Pro invoke exited {proc.returncode}: {stderr[:600]}")
    try:
        envelope = _parse_json_stdout(stdout)
    except DFMError:
        detail = (stderr or stdout).strip()[:600]
        raise DFMError(f"LCEDA-Pro invoke failed (exit {proc.returncode}): {detail}")
    return extract_cli_value(envelope)


def fresh_dir(path: str | os.PathLike[str], *, label: str = "output directory") -> Path:
    """Return a non-existing/empty output directory; refuse to overwrite existing results."""
    p = Path(path)
    if p.exists():
        if not p.is_dir():
            raise DFMError(f"{label} exists and is not a directory: {p}")
        if any(p.iterdir()):
            raise DFMError(f"{label} is not empty; choose a fresh directory: {p}")
    else:
        p.mkdir(parents=True, exist_ok=True)
    return p


def ensure_parent(path: str | os.PathLike[str]) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def temp_json_file(obj: Any, prefix: str = "bomdfm_") -> Path:
    fd, name = tempfile.mkstemp(prefix=prefix, suffix=".json")
    os.close(fd)
    write_json(name, obj)
    return Path(name)


def rel_posix(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def print_warning(message: str) -> None:
    print(f"WARNING: {message}", file=sys.stderr)
