"""Pure screen-log helpers in web/screen-model.js (Node, no browser)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

PRESET = [160, 128]


def run(name: str, *args):
    script = (
        f'import {{ {name} as call }} from "{WEB / "screen-model.js"}";\n'
        f"const args = {json.dumps(list(args))};\n"
        "console.log(JSON.stringify(call(...args)));"
    )
    return json.loads(run_script(script))


def run_script(script: str):
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def test_rows_view_shows_gaps_choices_and_seen_twice():
    field = {
        "rows": [
            {"badge": 1, "text": "a", "seen": ["s01"], "choices": None},
            {"badge": 2, "text": "b", "seen": ["s01", "s02"], "choices": None},
            {"badge": 5, "text": "e", "seen": ["s02"], "choices": [{"text": "x"}, {"text": "y"}]},
        ],
        "gaps": [[3, 4], [6, 6]],
        "unnumbered": [{"text": "mystery", "shot": "s02"}],  # the server sends the rows it could not number
    }
    items = run("rowsView", field)
    kinds = [item["kind"] for item in items]
    assert kinds == ["unnumbered", "row", "row", "gap", "row", "gap"]
    assert items[0]["n"] == 1
    assert items[3]["from"] == 3 and items[5]["from"] == 6
    assert items[4]["row"]["choices"] == [{"text": "x"}, {"text": "y"}]


def test_rows_view_puts_a_dropped_row_where_it_was_and_does_not_also_call_it_missing():
    field = {
        "rows": [{"badge": 1, "text": "a"}, {"badge": 4, "text": "d"}],
        "gaps": [[2, 3]],  # the server's gap: rows 2 and 3 are not in `rows`
        "dropped_rows": [{"badge": 2, "rev": 1}],
    }
    items = run("rowsView", field)
    assert [item["kind"] for item in items] == ["row", "dropped", "gap", "row"]
    assert items[1] == {"kind": "dropped", "badge": 2, "rev": 1}  # what Restore sends
    assert (items[2]["from"], items[2]["to"]) == (3, 3)
    # Every number dropped: no gap line at all.
    both = {**field, "dropped_rows": [{"badge": 2, "rev": 1}, {"badge": 3, "rev": 3}]}
    assert [item["kind"] for item in run("rowsView", both)] == ["row", "dropped", "dropped", "row"]


def test_a_row_read_two_ways_is_unresolved_until_picked_or_typed_as_plain_text():
    two = {"badge": 2, "text": "a", "choices": [{"text": "a"}, {"text": "b"}]}
    field = {"rows": [{"badge": 1, "text": "x", "choices": None}, two], "plain": None}
    assert [row["badge"] for row in run("unresolvedChoices", field)] == [2]
    assert run("unresolvedChoices", {**field, "plain": "typed"}) == []
    assert run("unresolvedChoices", {"rows": [{"badge": 1, "text": "x", "choices": None}]}) == []
    assert run("unresolvedChoices", None) == []


def test_who_line_and_shot_labels():
    field = {"shots": [{"device": "Phone", "state": "read", "n": 1, "rows": [{"badge": 1}]}], "reading": 0}
    assert run("whoLine", field) == "📱 Phone is capturing · 1 screen"
    assert run("whoLine", {"shots": [], "reading": 0}) == "No screens yet"
    shot = {"n": 2, "rows": [{"badge": 5}, {"badge": 8}]}
    assert run("shotRowRange", shot) == "5–8"


def test_who_line_names_the_screen_being_read():
    shots = [
        {"device": "Desktop", "state": "read", "n": 1},
        {"device": "Desktop", "state": "reading", "n": 2},
        {"device": "Desktop", "state": "none", "n": 3},
    ]
    assert run("whoLine", {"shots": shots, "reading": 1}) == "🖥 Desktop is capturing · 3 screens · screen 2 reading…"


def test_a_strip_mark_says_read_reading_not_read_or_edited():
    rows = [{"badge": 1, "edited": True, "seen": ["s01"]}, {"badge": 2, "edited": False, "seen": ["s02"]}]
    assert run("shotMark", {"id": "s01", "state": "read"}, rows) == "edited"
    assert run("shotMark", {"id": "s02", "state": "read"}, rows) == "read"
    assert run("shotMark", {"id": "s03", "state": "reading"}, rows) == "reading"
    assert run("shotMark", {"id": "s04", "state": "failed"}, rows) == "failed"
    assert run("shotMark", {"id": "s05", "state": "none"}, rows) == "unread"
    assert [run("shotMarkTitle", mark) for mark in ("unread", "failed")] == ["Not read", "Not read"]


def test_plain_text_is_compared_the_way_the_server_stores_it():
    field = {"rows": [{"badge": 1, "text": "a b"}, {"badge": None, "text": "c"}]}
    assert run("rowsText", field) == "1 a b\nc"
    assert run("sameText", "1 a b\r\nc  \n", "1 a b\nc") is True
    assert run("sameText", "1 a b", "1 a b\nc") is False


def test_doubt_spans_and_client_ids():
    spans = run("doubtRanges", "n=0C", [1])
    assert spans == [{"text": "n", "doubt": False}, {"text": "=", "doubt": True}, {"text": "0C", "doubt": False}]
    ids = {
        run_script(f'import {{ newClientId }} from "{WEB / "screen-model.js"}"; console.log(newClientId());')
        for _ in range(20)
    }
    assert len(ids) == 20


def test_a_photo_is_fitted_to_at_most_1920_on_its_long_edge():
    assert run("fitLongEdge", 4000, 3000) == [1920, 1440]
    assert run("fitLongEdge", 400, 520) == [400, 520]


def box_args(scale, tx=0, ty=0, nat=(2400, 3200), out=(1920, 2560)):
    return {
        "containerW": 400,
        "containerH": 300,
        "natW": nat[0],
        "natH": nat[1],
        "scale": scale,
        "tx": tx,
        "ty": ty,
        "presetSize": PRESET,
        "outW": out[0],
        "outH": out[1],
    }


@pytest.mark.parametrize("scale", [0.8, 1, 2.5])
def test_the_box_sent_maps_back_to_the_outline_on_screen(scale):
    """Round trip: the outline's corners, taken to the frame and back through the inverse mapping, are where the
    outline is drawn, at several zooms and with the photo moved."""
    args = box_args(scale, tx=37, ty=-22)
    script = f"""
import {{ alignerOutline, frameToScreenBox, imageToContainer }} from "{WEB / "screen-model.js"}";
const a = {json.dumps(args)};
const box = frameToScreenBox(a);
const outline = alignerOutline(a.containerW, a.containerH, a.presetSize);
const toNative = (x, y) => [x * a.natW / a.outW, y * a.natH / a.outH];
const back = (x, y) => imageToContainer(...toNative(x, y), a.containerW, a.containerH, a.natW, a.natH, a.scale, a.tx, a.ty);
console.log(JSON.stringify({{
  topLeft: back(box.sx, box.sy), bottomRight: back(box.sx + box.sw, box.sy + box.sh), outline, box,
}}));
"""
    found = json.loads(run_script(script))
    outline = found["outline"]
    assert found["topLeft"] == pytest.approx([outline["x"], outline["y"]], abs=1)
    assert found["bottomRight"] == pytest.approx([outline["x"] + outline["w"], outline["y"] + outline["h"]], abs=1)
    assert (found["box"]["fw"], found["box"]["fh"]) == (1920, 2560)
    assert found["box"]["sw"] / found["box"]["sh"] == pytest.approx(PRESET[0] / PRESET[1], rel=0.01)


def test_an_outline_over_the_photo_edge_is_not_moved_back_inside():
    # Zoomed out on a small photo the outline hangs over the left and top edges: the numbers say so.
    box = run("frameToScreenBox", box_args(0.3, nat=(400, 520), out=(400, 520)))
    assert box["sx"] < 0 and box["sy"] < 0
    assert box["sx"] + box["sw"] > box["fw"]


def test_a_photo_opens_zoomed_enough_for_the_outline_to_sit_on_it():
    # A portrait photo in a landscape box: the outline is wider than the whole photo, so it opens zoomed in.
    scale = run("fitScale", 520, 360, 400, 520, PRESET)
    assert scale > 1
    box = run(
        "frameToScreenBox",
        {
            "containerW": 520,
            "containerH": 360,
            "natW": 400,
            "natH": 520,
            "scale": scale,
            "tx": 0,
            "ty": 0,
            "presetSize": PRESET,
            "outW": 400,
            "outH": 520,
        },
    )
    assert box["sx"] > -1 and box["sx"] + box["sw"] < box["fw"] + 1
    assert box["sy"] > -1 and box["sy"] + box["sh"] < box["fh"] + 1
    assert run("fitScale", 520, 360, 4000, 3000, PRESET) == 1  # a landscape photo that already holds the outline


def test_capture_outline_is_centred_at_72_percent_and_the_presets_shape():
    box = run("captureOutline", 366, 300, PRESET)
    assert abs(box["w"] - 0.72) < 1e-9
    assert abs(box["x"] - 0.14) < 1e-9 and abs(box["y"] - (1 - box["h"]) / 2) < 1e-9
    assert abs(box["w"] * 366 / (box["h"] * 300) - 160 / 128) < 1e-9  # the screen's shape, in pixels
    assert 0.69 < box["h"] < 0.71


def test_capture_outline_shrinks_to_fit_a_short_frame():
    box = run("captureOutline", 366, 150, PRESET)
    assert box["h"] <= 0.92 + 1e-9 and box["w"] < 0.72
    assert abs(box["w"] * 366 / (box["h"] * 150) - 160 / 128) < 1e-9


def test_rows_of_shot_and_needs_check():
    field = {
        "rows": [
            {"badge": 1, "text": "a", "seen": ["s01"]},
            {"badge": 2, "text": "b", "seen": ["s01", "s02"], "cut": True},
            {"badge": 3, "text": "c", "seen": ["s02"], "doubt": [1]},
            {"badge": 4, "text": "d", "seen": ["s02"], "choices": [{"text": "x"}, {"text": "y"}]},
        ]
    }
    assert [row["badge"] for row in run("rowsOfShot", field, {"id": "s01"})] == [
        1,
        2,
    ]  # a row sits with its first sighting
    assert [row["badge"] for row in run("rowsOfShot", field, {"id": "s02"})] == [3, 4]
    assert [run("needsCheck", row) for row in field["rows"]] == [False, True, True, True]


def test_band_crop_finds_the_rows_region_inside_the_outline():
    preset = {"size": [160, 128], "regions": [{"name": "rows", "box": [0, 18, 151, 88]}]}
    shot = {"screen_box": [140, 640, 800, 640], "frame": [1080, 1920]}  # 5 frame pixels to a screen pixel
    crop = run("bandCrop", shot, preset)
    assert abs(crop["aspect"] - 151 / 88) < 1e-9
    assert abs(crop["widthPct"] - 1080 / (151 * 5) * 100) < 1e-6  # the photo is this wide against the band's width
    assert abs(crop["leftPct"] + 140 / (151 * 5) * 100) < 1e-6
    assert abs(crop["topPct"] + (640 + 18 * 5) / (88 * 5) * 100) < 1e-6  # the band starts 18 screen pixels down
    whole = run("bandCrop", shot, {"size": [160, 128], "regions": []})  # no region: the whole screen
    assert abs(whole["aspect"] - 160 / 128) < 1e-9
