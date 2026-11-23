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
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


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
        "unnumbered": 1,
    }
    items = run("rowsView", field)
    kinds = [item["kind"] for item in items]
    assert kinds == ["unnumbered", "row", "row", "gap", "row", "gap"]
    assert items[3]["from"] == 3 and items[5]["from"] == 6


def test_who_line_and_shot_labels():
    field = {"shots": [{"device": "Phone", "state": "read", "n": 1, "rows": [{"badge": 1}]}], "reading": 0}
    assert run("whoLine", field, True) == "📱 Phone is capturing · 1 screen"
    shot = {"n": 2, "rows": [{"badge": 5}, {"badge": 8}]}
    assert run("shotRowRange", shot) == "5–8"


def test_doubt_spans_and_client_ids():
    spans = run("doubtRanges", "n=0C", [1])
    assert spans == [{"text": "n", "doubt": False}, {"text": "=", "doubt": True}, {"text": "0C", "doubt": False}]
    ids = {
        run_script(f'import {{ newClientId }} from "{WEB / "screen-model.js"}"; console.log(newClientId());')
        for _ in range(20)
    }
    assert len(ids) == 20


def test_frame_to_screen_box_returns_positive_pixels_inside_the_frame():
    for scale in (0.8, 1, 2.5):
        box = run(
            "frameToScreenBox",
            {
                "containerW": 400,
                "containerH": 300,
                "natW": 2400,
                "natH": 3200,
                "scale": scale,
                "tx": 0,
                "ty": 0,
                "presetSize": PRESET,
                "outW": 1920,
                "outH": 2560,
            },
        )
        assert box["sw"] > 0 and box["sh"] > 0
        assert 0 <= box["sx"] < box["fw"] and 0 <= box["sy"] < box["fh"]
