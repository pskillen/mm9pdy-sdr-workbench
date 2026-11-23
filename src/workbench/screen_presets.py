"""Screen presets: the description of one radio screen layout, in screen pixels.

A preset says which parts of a photographed screen to ignore (title bar, soft keys), where the log rows are, and how
they are spaced. `resolve_preset` finds `name@version` among the built-ins that ship with the workbench, or a plain
id among the project's own `screens`. The format is described in docs/reference/screen-presets.md.
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import ValidationError

if TYPE_CHECKING:  # the project package imports this module, so the models are loaded only when needed
    from workbench.project.schema import Manifest, ScreenBox, ScreenPreset

BUILTIN_DIR = Path(__file__).parent / "builtin" / "screen-presets"
_REF = re.compile(r"([a-z0-9][a-z0-9_-]*)@([0-9]+)")


class PresetError(ValueError):
    """A screen preset is missing or invalid. The message is in plain words."""


@cache
def builtin_presets() -> dict[str, ScreenPreset]:
    """Every built-in preset, by reference (`d890-list@1`), read once."""
    from workbench.project.schema import ScreenPreset

    found: dict[str, ScreenPreset] = {}
    for path in sorted(BUILTIN_DIR.glob("*.json")):
        try:
            found[path.stem] = ScreenPreset.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValidationError, json.JSONDecodeError) as error:
            raise PresetError(f"Built-in screen preset {path.name} is unreadable: {error}") from error
    return found


def resolve_preset(ref: str, manifest: Manifest | None = None) -> ScreenPreset:
    """`name@N` is a built-in preset; a plain id is one declared under `screens` in project.json."""
    if _REF.fullmatch(ref):
        preset = builtin_presets().get(ref)
        if preset is None:
            known = ", ".join(sorted(builtin_presets())) or "none"
            raise PresetError(f"No built-in screen preset is called {ref}. Built-in presets: {known}")
        return preset
    preset = manifest.screens.get(ref) if manifest is not None else None
    if preset is None:
        versions = sorted(name for name in builtin_presets() if name.split("@")[0] == ref)
        if versions:
            raise PresetError(f"{ref!r} needs a version: did you mean {versions[-1]}?")
        raise PresetError(f"No screen preset has the id {ref!r}. Add it under `screens` in project.json")
    return preset


def _inside(box: ScreenBox, width: int, height: int) -> bool:
    return box.x + box.w <= width and box.y + box.h <= height


def rows_region(preset: ScreenPreset):
    """The first region the rows sit inside (`first_y` to `first_y + count * pitch`), or None when none holds them."""
    rows = preset.rows
    if rows is None:
        return None
    top, bottom = rows.first_y, rows.first_y + rows.count * rows.pitch
    return next((r for r in preset.regions if r.box.y <= top and bottom <= r.box.y + r.box.h), None)


def preset_problems(preset: ScreenPreset) -> list[str]:
    """What is wrong with a preset's numbers, in plain words (an empty list when it is fine)."""
    width, height = preset.size
    problems = []
    for kind, boxes in (("ignore", preset.ignore), ("regions", preset.regions)):
        for item in boxes:
            if not _inside(item.box, width, height):
                problems.append(
                    f"{kind} box {item.name!r} ({item.box.x}, {item.box.y}, {item.box.w}x{item.box.h}) "
                    f"reaches outside the {width}x{height} screen"
                )
    rows = preset.rows
    if rows is not None:
        top, bottom = rows.first_y, rows.first_y + rows.count * rows.pitch
        region = rows_region(preset)
        if region is None:
            problems.append(
                f"the {rows.count} rows (from y={top} to y={bottom}) do not fit inside one region; "
                "lower the row count or pitch, or enlarge the region"
            )
        else:
            problems.extend(_row_detail_problems(rows, region))
    return problems


def _row_detail_problems(rows, region) -> list[str]:
    """The badge, text start and row height against the region the rows sit in."""
    problems = []
    width, row_height = region.box.w, rows.height or rows.pitch
    badge = rows.badge
    if badge is not None and badge.box_w is not None and badge.box_w >= width:
        problems.append(
            f"the badge column ({badge.box_w} px) is as wide as the region {region.name!r} "
            f"({width} px) the rows sit in, leaving no room for text"
        )
    if badge is not None and badge.box is not None:
        box = badge.box
        if box.x + box.w > width or box.y + box.h > row_height:
            problems.append(
                f"the badge box ({box.x}, {box.y}, {box.w}x{box.h}) reaches outside a row "
                f"({width} px wide, {row_height} px high)"
            )
    if rows.text_x is not None and rows.text_x >= width:
        problems.append(f"the text starts at x={rows.text_x}, outside the region {region.name!r} ({width} px wide)")
    return problems


def preset_warnings(preset: ScreenPreset) -> list[str]:
    """Things that are probably not meant but do not stop a preset working: `max_chars` is only advisory, because the
    radio's font is proportional, so a sample row over it is a warning."""
    rows = preset.rows
    if rows is None:
        return []
    return [
        f"the sample row {text!r} has {len(text)} characters; the preset says about {rows.max_chars} fit"
        for _, text in preset.sample or []
        if len(text) > rows.max_chars
    ]
