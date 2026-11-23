"""Screen presets: the built-in loads and is sound, problems are reported in plain words, references resolve."""

import pytest

from workbench.project.schema import Manifest, ScreenPreset
from workbench.screen_presets import PresetError, builtin_presets, preset_problems, resolve_preset, rows_region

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


def test_the_badge_is_checked_against_the_region_the_rows_sit_in():
    regions = [{"name": "wide", "box": [0, 0, 100, 10]}, {"name": "rows", "box": [0, 10, 50, 60]}]
    rows = {"count": 3, "pitch": 20, "first_y": 10, "max_chars": 12}
    fits = preset(regions=regions, rows={**rows, "badge": {"box_w": 49}})
    assert preset_problems(fits) == []
    assert rows_region(fits).name == "rows"
    wide = preset(regions=regions, rows={**rows, "badge": {"box_w": 60}})  # narrower than `wide`, not than `rows`
    problems = preset_problems(wide)
    assert len(problems) == 1 and "'rows'" in problems[0] and "badge" in problems[0]


def test_a_sample_row_longer_than_a_row_is_reported():
    problems = preset_problems(preset(sample=[[1, "x" * 13]]))
    assert len(problems) == 1 and "13 characters" in problems[0]
    assert preset_problems(preset(sample=[[1, "x" * 12], [None, "short"]])) == []


def test_a_built_in_name_without_its_version_says_which_version_to_use():
    with pytest.raises(PresetError, match="did you mean d890-list@1"):
        resolve_preset("d890-list")


def test_every_field_type_has_a_meaning_with_the_limits_from_the_schema():
    from workbench.project import schema

    declared = schema.InputField.model_fields["type"].annotation.__args__
    assert set(schema.INPUT_FIELD_TYPES) == set(declared)
    assert str(schema.SCREEN_LOG_LIMIT) in schema.INPUT_FIELD_TYPES["screen-log"]
    assert str(schema.TEXT_LIMIT) in schema.INPUT_FIELD_TYPES["text"]


# The shipped built-ins, pinned. Nothing stores a preset yet, so `@1` may be edited in place (update the hash here
# on purpose) until the PR that stores photographed shots ships; after that a changed built-in must be a new `@N`.
PINNED = {"d890-list@1": "9af8420f8cc20cd5"}


def test_the_shipped_built_in_presets_are_pinned():
    import hashlib
    import json

    digests = {
        ref: hashlib.sha256(json.dumps(item.model_dump(), sort_keys=True).encode()).hexdigest()[:16]
        for ref, item in builtin_presets().items()
    }
    assert digests == PINNED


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
