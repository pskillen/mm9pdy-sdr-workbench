"""What a project's own analyser may return, and the limits on it (docs/reference/analyser-contract.md).

`clean_plugin_output` runs twice: in the plug-in's own process, so one bad key-up does not spoil the others, and again
in the parent, which trusts nothing the child wrote (the child is project code and can write any file it likes).
It returns plain JSON or raises ValueError whose message is in plain words and reaches the page as the error.
"""

from __future__ import annotations

import json
import math
import re
import stat
from pathlib import Path

from workbench.analysis.result import _DENSITY_KEYS, _number, _validate_density
from workbench.store.paths import PathError, inside

RESULT_BYTES = 2 * 1024 * 1024  # the result as JSON, images apart
IMAGE_BYTES = 2 * 1024 * 1024  # each image
IMAGES_MAX = 8
DENSITY_ENTRIES_MAX = 8  # each entry is at most 256 by 256 (`result.DENSITY_MAX`), like a built-in's
SERIES_POINTS = 20_000
TEXT_MAX = 200  # a string value, a unit, a reason
NOTE_MAX = 500
VERDICTS = ("pass", "warn", "fail", "unrated")
OUTPUT_KEYS = ("values", "units", "series", "table", "verdict", "notes", "images", "density")
_PNG = b"\x89PNG\r\n\x1a\n"
_SVG_UNSAFE = re.compile(
    rb"<\s*(?:[\w.-]+:)?(?:script|foreignObject)|javascript:|\bon[a-z]+\s*=|&#|&(?:colon|tab|newline);",
    re.IGNORECASE,
)
_FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def _fail(message: str):
    raise ValueError(message)


def jsonable(value, where: str = "the result", depth: int = 0):
    """Plain JSON types from what an analyser returned: numpy scalars and arrays and tuples are converted, anything
    else that JSON cannot hold is an error."""
    if depth > 8:
        _fail(f"{where} is nested too deeply")
    if value is None or isinstance(value, str | bool | int | float):
        return value
    if hasattr(value, "tolist") and not isinstance(value, dict):  # a numpy scalar or array
        return jsonable(value.tolist(), where, depth + 1)
    if isinstance(value, list | tuple):
        return [jsonable(item, where, depth + 1) for item in value]
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if not isinstance(key, str):
                _fail(f"{where} has a key that is not text: {key!r}")
            out[key] = jsonable(item, f"{where}.{key}", depth + 1)
        return out
    return _fail(f"{where} is a {type(value).__name__}, which JSON cannot hold")


def _scalar(value, where: str):
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        if not _number(value):
            _fail(f"{where} is not a finite number (return None instead)")
        return value
    if isinstance(value, str):
        if len(value) > TEXT_MAX:
            _fail(f"{where} is a string of {len(value)} characters; the limit is {TEXT_MAX}")
        return value
    return _fail(f"{where} must be a number, a short string, true, false or null, not {type(value).__name__}")


def _text(value, where: str, limit: int = TEXT_MAX) -> str:
    if not isinstance(value, str):
        _fail(f"{where} must be text")
    if len(value) > limit:
        _fail(f"{where} is {len(value)} characters; the limit is {limit}")
    return value


def _points(values, where: str) -> list:
    if not isinstance(values, list):
        _fail(f"{where} must be a list")
    if len(values) > SERIES_POINTS:
        _fail(f"{where} has {len(values)} points; the limit is {SERIES_POINTS}")
    out = []
    for item in values:
        if item is not None and (isinstance(item, bool) or not isinstance(item, int | float)):
            _fail(f"{where} must hold numbers")
        out.append(None if item is None or not math.isfinite(item) else item)  # NaN and infinity become null
    return out


def _series(entry, index: int) -> dict:
    where = f"series[{index}]"
    if not isinstance(entry, dict):
        _fail(f"{where} must be an object")
    extra = sorted(set(entry) - {"name", "unit", "t0", "dt", "x", "x_unit", "y", "zones"})
    if extra:
        _fail(f"{where} has an unknown key: {extra[0]}")
    out = {"name": _text(entry.get("name"), f"{where}.name"), "unit": _text(entry.get("unit", ""), f"{where}.unit")}
    out["y"] = _points(entry.get("y"), f"{where}.y")
    if "x" in entry:
        x = _points(entry["x"], f"{where}.x")
        if len(x) != len(out["y"]) or None in x:
            _fail(f"{where}.x must be numbers with as many points as y")
        out["x"] = x
        out["x_unit"] = _text(entry.get("x_unit", ""), f"{where}.x_unit")
    else:
        for key in ("t0", "dt"):
            if not _number(entry.get(key)):
                _fail(f"{where}.{key} must be a number (or give x and x_unit for an x-y series)")
            out[key] = entry[key]
        if out["dt"] <= 0:
            _fail(f"{where}.dt must be above 0")
    zones = entry.get("zones") or []
    if not isinstance(zones, list):
        _fail(f"{where}.zones must be a list")
    clean = []
    for zone in zones:
        if not isinstance(zone, dict) or not _number(zone.get("lo")) or not _number(zone.get("hi")):
            _fail(f"{where}.zones entries need a numeric lo and hi")
        item = {"lo": zone["lo"], "hi": zone["hi"]}
        if "label" in zone:
            item["label"] = _text(zone["label"], f"{where}.zones label")
        clean.append(item)
    if clean:
        out["zones"] = clean
    return out


def _table(table) -> dict:
    if not isinstance(table, dict) or set(table) - {"columns", "rows"}:
        _fail("table must be {columns, rows}")
    columns, rows = table.get("columns"), table.get("rows")
    if not isinstance(columns, list) or not isinstance(rows, list):
        _fail("table needs a columns list and a rows list")
    columns = [_text(column, "a table column") for column in columns]
    clean = []
    for number, row in enumerate(rows):
        if not isinstance(row, list) or len(row) != len(columns):
            _fail(f"table row {number} must be a list with one cell per column")
        clean.append([_scalar(cell, f"table row {number}") for cell in row])
    return {"columns": columns, "rows": clean}


def clean_verdict(verdict) -> dict | None:
    if verdict is None:
        return None
    if not isinstance(verdict, dict) or set(verdict) - {"status", "reason", "refs"}:
        _fail("verdict must be {status, reason, refs}; build it with workbench.sdk.verdict()")
    if verdict.get("status") not in VERDICTS:
        _fail(f"verdict status must be one of {', '.join(VERDICTS)}")
    out = {"status": verdict["status"], "reason": _text(verdict.get("reason", ""), "the verdict reason")}
    refs = verdict.get("refs")
    if refs is not None:
        if not isinstance(refs, list) or len(refs) > 20:
            _fail("verdict refs must be a list of at most 20 names")
        out["refs"] = [_text(ref, "a verdict ref", 100) for ref in refs]
    return out


def _image(entry, index: int) -> dict:
    if not isinstance(entry, dict) or set(entry) - {"file", "caption"}:
        _fail(f"images[{index}] must be {{file, caption}}")
    name = entry.get("file")
    if not isinstance(name, str) or not _FILE_NAME.fullmatch(name):
        _fail(f"images[{index}].file must be a plain file name (letters, digits, . _ -), not a path")
    if Path(name).suffix.lower() not in (".png", ".svg"):
        _fail(f"images[{index}].file must end in .png or .svg")
    return {"file": name, "caption": _text(entry.get("caption", ""), f"images[{index}].caption", NOTE_MAX)}


def check_image(out_dir: Path, name: str) -> Path:
    """The path of an image a plug-in wrote into its own `out_dir`, or ValueError. It must be a plain regular file
    (a symbolic link is refused, so an image can never be some other file), at most 2 MB, with the right first bytes;
    an SVG may not carry script."""
    try:
        path = inside(out_dir, Path(name))
        info = path.lstat()
    except PathError as error:
        return _fail(f"image {name} is refused: {error}")
    except OSError:
        return _fail(f"image {name} was not written to ctx.out_dir")
    if not stat.S_ISREG(info.st_mode):
        _fail(f"image {name} is not a regular file")
    if info.st_size > IMAGE_BYTES:
        _fail(f"image {name} is {info.st_size} bytes; the limit is {IMAGE_BYTES}")
    head = path.read_bytes()
    if path.suffix.lower() == ".png" and not head.startswith(_PNG):
        _fail(f"image {name} is not a PNG file")
    if path.suffix.lower() == ".svg":
        if b"<svg" not in head[:4096].lower():
            _fail(f"image {name} is not an SVG file")
        if _SVG_UNSAFE.search(head):
            _fail(f"image {name} holds script, an event handler or an entity reference, which an SVG may not")
    return path


def clean_plugin_output(raw, out_dir: Path | None = None) -> dict:
    """Check what an analyser returned against the limits and return it as plain JSON, or raise ValueError. With
    `out_dir`, every image named must exist there and pass `check_image`."""
    raw = jsonable(raw)
    if not isinstance(raw, dict):
        _fail("analyse() must return a dict")
    extra = sorted(set(raw) - set(OUTPUT_KEYS))
    if extra:
        _fail(f"the result has an unknown key: {extra[0]} (allowed: {', '.join(OUTPUT_KEYS)})")
    out: dict = {}
    values = raw.get("values") or {}
    if not isinstance(values, dict):
        _fail("values must be a dict")
    out["values"] = {_text(key, "a value name", 100): _scalar(item, f"values.{key}") for key, item in values.items()}
    units = raw.get("units") or {}
    if not isinstance(units, dict):
        _fail("units must be a dict")
    out["units"] = {_text(key, "a unit name", 100): _text(item, f"units.{key}") for key, item in units.items()}
    series = raw.get("series") or []
    if not isinstance(series, list):
        _fail("series must be a list")
    out["series"] = [_series(entry, index) for index, entry in enumerate(series)]
    if raw.get("table") is not None:
        out["table"] = _table(raw["table"])
    out["verdict"] = clean_verdict(raw.get("verdict"))
    notes = raw.get("notes") or []
    if not isinstance(notes, list):
        _fail("notes must be a list of text")
    out["notes"] = [_text(note, "a note", NOTE_MAX) for note in notes]
    images = raw.get("images") or []
    if not isinstance(images, list) or len(images) > IMAGES_MAX:
        _fail(f"images must be a list of at most {IMAGES_MAX}")
    out["images"] = [_image(entry, index) for index, entry in enumerate(images)]
    if len({entry["file"] for entry in out["images"]}) != len(out["images"]):
        _fail("two images have the same file name")
    if out_dir is not None:
        for entry in out["images"]:
            check_image(out_dir, entry["file"])
    density = raw.get("density")
    if density is not None:
        if not isinstance(density, list) or len(density) > DENSITY_ENTRIES_MAX:
            _fail(f"density must be a list of at most {DENSITY_ENTRIES_MAX} entries")
        for entry in density:
            _validate_density(entry)
        out["density"] = [{key: entry[key] for key in _DENSITY_KEYS} for entry in density]
    size = len(json.dumps(out))
    if size > RESULT_BYTES:
        _fail(f"the result is {size} bytes as JSON; the limit is {RESULT_BYTES} (images are kept apart)")
    return out
