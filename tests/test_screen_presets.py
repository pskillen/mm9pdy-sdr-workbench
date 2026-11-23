"""Screen presets: the built-in loads and is sound, problems are reported in plain words, references resolve."""

import pytest

from workbench.project.schema import Manifest, ScreenPreset
from workbench.screen_presets import PresetError, builtin_presets, preset_problems, resolve_preset

MINIMAL = {
    "schema": 1,
    "id": "mini",
    "name": "Mini",
    "workbench": ">=0.1,<0.2",
    "frequencies": [{"id": "main", "label": "Main", "hz": 433400000, "bandwidth_hz": 12500}],
}
OWN = {
    "label": "Mine",
    "size": [100, 80],
    "regions": [{"name": "rows", "box": [0, 10, 100, 60]}],
    "rows": {"count": 3, "pitch": 20, "first_y": 10, "max_chars": 12},
}


def preset(**change) -> ScreenPreset:
    return ScreenPreset.model_validate({**OWN, **change})


def test_the_built_in_d890_preset_loads_and_has_no_problems():
    found = builtin_presets()
    assert list(found) == ["d890-list@1"]
    d890 = found["d890-list@1"]
    assert d890.size == [160, 128] and d890.rows.count == 4 and d890.rows.max_chars == 15
    assert [item.name for item in d890.ignore] == ["title", "soft keys"]
    assert len(d890.sample) == 12
    assert preset_problems(d890) == []


def test_a_box_outside_the_screen_is_reported():
    problems = preset_problems(preset(ignore=[{"name": "title", "box": [0, 0, 101, 10]}]))
    assert len(problems) == 1 and "'title'" in problems[0] and "outside the 100x80 screen" in problems[0]
    assert preset_problems(preset(regions=[{"name": "rows", "box": [0, 10, 100, 71]}]))


def test_rows_that_run_past_their_region_are_reported():
    problems = preset_problems(preset(rows={"count": 4, "pitch": 20, "first_y": 10, "max_chars": 12}))
    assert len(problems) == 1 and "4 rows" in problems[0] and "do not fit" in problems[0]
    assert preset_problems(preset(rows={"count": 3, "pitch": 20, "first_y": 5, "max_chars": 12}))


def test_a_badge_as_wide_as_the_region_is_reported():
    rows = {"count": 3, "pitch": 20, "first_y": 10, "max_chars": 12, "badge": {"box_w": 100}}
    assert "badge" in preset_problems(preset(rows=rows))[0]


def test_resolve_a_built_in_a_project_preset_and_a_missing_one():
    manifest = Manifest.model_validate({**MINIMAL, "screens": {"mine": OWN}})
    assert resolve_preset("d890-list@1").label.startswith("AT-D890")
    assert resolve_preset("mine", manifest).label == "Mine"
    with pytest.raises(PresetError, match="d890-list@2.*Built-in presets: d890-list@1"):
        resolve_preset("d890-list@2", manifest)
    with pytest.raises(PresetError, match="'nope'.*under `screens`"):
        resolve_preset("nope", manifest)
    with pytest.raises(PresetError):
        resolve_preset("mine")


def test_a_box_is_four_numbers_and_comes_back_as_four():
    box = preset().regions[0].box
    assert (box.x, box.y, box.w, box.h) == (0, 10, 100, 60)
    assert box.model_dump() == [0, 10, 100, 60]
