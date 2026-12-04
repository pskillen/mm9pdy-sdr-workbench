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
    density: list[dict] | None = None,
    notes: list[str] | None = None,
    error: str | None = None,
    auto_mode_match: bool | None = None,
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
    if auto_mode_match is not None:
        result["auto_mode_match"] = auto_mode_match
    if table is not None:
        result["table"] = table
    if density is not None:
        result["density"] = density
    if error is not None:
        result["error"] = error
    validate(result)
    return result


def make_spectrogram(name: str, t0: float, dt: float, f0: float, f1: float, db: list[float], rows: list[list[int]]):
    """A packed spectrogram series: `rows` are 8-bit levels, one list per time step, spanning f0..f1 hertz."""
    return {"name": name, "kind": "spectrogram", "t0": t0, "dt": dt, "f0": f0, "f1": f1, "db": db, "rows": rows}


def _validate_spectrogram(series: dict) -> None:
    _check(isinstance(series.get("name"), str), "spectrogram name")
    for key in ("t0", "dt", "f0", "f1"):
        _check(_number(series.get(key)), f"spectrogram {key}")
    _check(series["dt"] > 0 and series["f1"] > series["f0"], "spectrogram dt and frequency range")
    db = series.get("db")
    _check(isinstance(db, list) and len(db) == 2 and all(_number(v) for v in db), "spectrogram db is [low, high]")
    rows = series.get("rows")
    _check(isinstance(rows, list) and bool(rows), "spectrogram rows")
    width = len(rows[0]) if isinstance(rows[0], list) else 0
    _check(
        width > 0
        and all(
            isinstance(row, list)
            and len(row) == width
            and all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 255 for v in row)
            for row in rows
        ),
        "spectrogram rows are equal-length lists of 0-255",
    )


DENSITY_MAX = 256  # rows or columns
_DENSITY_KEYS = ("name", "x0", "dx", "y0", "dy", "counts")


def _validate_density(entry) -> None:
    """One `density` entry: a 2-D histogram, `counts[row][column]`, row 0 at `y0` and column 0 at `x0`."""
    _check(isinstance(entry, dict) and isinstance(entry.get("name"), str), "density entry needs a name")
    for key in ("x0", "dx", "y0", "dy"):
        _check(_number(entry.get(key)), f"density {key} is a finite number")
    _check(entry["dx"] > 0 and entry["dy"] > 0, "density dx and dy are above 0")
    counts = entry.get("counts")
    _check(isinstance(counts, list) and bool(counts), "density counts")
    width = len(counts[0]) if isinstance(counts[0], list) else 0
    _check(
        0 < width <= DENSITY_MAX and len(counts) <= DENSITY_MAX, f"density is at most {DENSITY_MAX} by {DENSITY_MAX}"
    )
    _check(
        all(
            isinstance(row, list)
            and len(row) == width
            and all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in row)
            for row in counts
        ),
        "density counts are equal-length lists of non-negative integers",
    )


def _number(value) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(f"Invalid analyser result: {message}")


def validate(result: dict) -> dict:
    """Raise ValueError unless `result` has the documented shape. Returns it for chaining."""
    _check(isinstance(result, dict), "not an object")
    plugin = result.get("source") == "plugin"
    for key in ("name", "version", "sha256", "scope", "status", "values", "units", "series", "notes"):
        _check(key in result, f"missing {key}")
    _check(result["scope"] in SCOPES, "scope must be capture or keyup")
    _check(result["status"] in STATUSES, "status must be ok, error or timeout")
    if plugin:
        _check(result.get("verdict") is None or isinstance(result["verdict"], dict), "verdict is an object or null")
    else:
        _check(result.get("verdict") is None, "verdict must be null for built-ins")
    _check(isinstance(result["values"], dict) and isinstance(result["units"], dict), "values and units are objects")
    _check(all(isinstance(note, str) for note in result["notes"]), "notes are strings")
    if "auto_mode_match" in result and not plugin:
        _check(isinstance(result["auto_mode_match"], bool), "auto_mode_match is a boolean")
    if result["status"] != "ok":
        _check(isinstance(result.get("error"), str), "a failed result carries an error")
    for series in result["series"]:
        if series.get("kind") == "spectrogram":
            _validate_spectrogram(series)
            continue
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
    density = result.get("density")
    if density is not None:
        _check(isinstance(density, list), "density is a list")
        for entry in density:
            _validate_density(entry)
    return result
