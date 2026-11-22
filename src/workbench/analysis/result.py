"""The result shape every analyser returns (see docs/reference/analyser-result.md)."""

from __future__ import annotations

import hashlib
import math
from pathlib import Path

SCOPES = ("capture", "keyup")
STATUSES = ("ok", "error", "timeout")


def source_sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_series(name: str, unit: str, t0: float, dt: float, y: list, zones: list[dict] | None = None) -> dict:
    series = {"name": name, "unit": unit, "t0": t0, "dt": dt, "y": y}
    if zones:
        series["zones"] = zones
    return series


def make_result(
    name: str,
    version: str,
    sha256: str,
    scope: str,
    *,
    status: str = "ok",
    values: dict | None = None,
    units: dict | None = None,
    series: list[dict] | None = None,
    table: dict | None = None,
    notes: list[str] | None = None,
    error: str | None = None,
) -> dict:
    result = {
        "name": name,
        "version": version,
        "sha256": sha256,
        "scope": scope,
        "status": status,
        "values": values or {},
        "units": units or {},
        "series": series or [],
        "verdict": None,
        "notes": notes or [],
    }
    if table is not None:
        result["table"] = table
    if error is not None:
        result["error"] = error
    validate(result)
    return result


def _number(value) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(f"Invalid analyser result: {message}")


def validate(result: dict) -> dict:
    """Raise ValueError unless `result` has the documented shape. Returns it for chaining."""
    _check(isinstance(result, dict), "not an object")
    for key in ("name", "version", "sha256", "scope", "status", "values", "units", "series", "notes"):
        _check(key in result, f"missing {key}")
    _check(result["scope"] in SCOPES, "scope must be capture or keyup")
    _check(result["status"] in STATUSES, "status must be ok, error or timeout")
    _check(result.get("verdict") is None, "verdict must be null for built-ins")
    _check(isinstance(result["values"], dict) and isinstance(result["units"], dict), "values and units are objects")
    _check(all(isinstance(note, str) for note in result["notes"]), "notes are strings")
    if result["status"] != "ok":
        _check(isinstance(result.get("error"), str), "a failed result carries an error")
    for series in result["series"]:
        _check(isinstance(series.get("name"), str) and isinstance(series.get("unit"), str), "series name and unit")
        y = series.get("y")
        _check(isinstance(y, list) and all(v is None or _number(v) for v in y), "series y is a list of numbers")
        if "x" in series:
            _check(
                isinstance(series["x"], list) and len(series["x"]) == len(y) and "x_unit" in series,
                "x-y series needs x of the same length and x_unit",
            )
        else:
            _check(_number(series.get("t0")) and _number(series.get("dt")) and series["dt"] > 0, "series t0 and dt")
        for zone in series.get("zones", []):
            _check(_number(zone.get("lo")) and _number(zone.get("hi")), "zone lo and hi")
    table = result.get("table")
    if table is not None:
        _check(isinstance(table.get("columns"), list) and isinstance(table.get("rows"), list), "table shape")
    return result
