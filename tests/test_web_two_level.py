"""The two-level (2-FSK) eye's pure helpers (no DOM), under Node: figures table, labels, captions, ticks, the eye line
and the prefix mapping the TEXT cards use."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def figures(low, high, snr, opening):
    return {"level_low_hz": low, "level_high_hz": high, "eye_snr_db": snr, "eye_open": opening}


def result(*, closed=False, prefix=""):
    values = {"eye_snr_db": 23.4, "eye_open": 0.84, "level_low_hz": -2200.0, "level_high_hz": 2200.0}
    if closed:
        values["decisions_reliable"] = False
    return {
        "values": {prefix + key: value for key, value in values.items()},
        "density": [
            {"name": "raw", "figures": figures(-2190.0, 2210.0, 17.5, 0.7)},
            {"name": "decoder", "figures": figures(-2200.0, 2200.0, 23.4, 0.84)},
        ],
    }


def run(expression: str):
    script = f'import * as m from "{WEB / "two-level-model.js"}"; console.log(JSON.stringify({expression}));'
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_figures_table_has_tones_separation_snr_and_opening():
    out = run(f"m.twoLevelFigureRows({json.dumps(result())})")
    assert [row["key"] for row in out["rows"]] == [
        "level_low_hz",
        "level_high_hz",
        "separation_hz",
        "eye_snr_db",
        "eye_open",
    ]
    rows = {row["key"]: row["cells"] for row in out["rows"]}
    assert rows["separation_hz"] == ["4400", "4400"] and rows["eye_snr_db"] == ["17.5", "23.4"]
    assert rows["level_low_hz"] == ["−2190", "−2200"]


def test_caption_levels_and_labels():
    r = json.dumps(result())
    assert run(f"m.twoLevelCaption({r}, 'decoder')") == "open 0.84 · 23.4 dB"
    assert run(f"m.twoLevelLevels({r}, 'raw')") == [-2190.0, 2210.0]
    assert run(f"m.twoLevelEyeLabel({r}, 'decoder', 'x')") == "Matched eye, x: open 0.84, tones −2200 and 2200 Hz"
    closed = json.dumps(result(closed=True))
    assert run(f"m.twoLevelEyeLabel({closed}, 'raw', 'x')") == "Raw eye: open 0.70, levels not trusted (closed eye)"
    assert run("m.twoLevelEyeLabel({values: {}}, 'raw', 'x')") == "Raw eye: no figures"


def test_the_eye_line_names_a_closed_eye():
    assert (
        run(f"m.twoLevelEyeLine({json.dumps(result()['values'])})")
        == "Eye: tones −2,200 / 2,200 Hz, open 0.84, 23.4 dB"
    )
    line = run(f"m.twoLevelEyeLine({json.dumps(result(closed=True)['values'])})")
    assert line.startswith("Eye (levels unreliable, closed eye): ")
    assert run("m.twoLevelEyeLine({})") is None


def test_the_histogram_ticks_stay_few():
    ticks = run("m.twoLevelHistogramTicks({x: [-5000, 5000]})")
    assert ticks == [-4000, -2000, 0, 2000, 4000]
    assert run("m.twoLevelHistogramTicks({x: [-1800, 1800]})") == [-1000, 0, 1000]


def test_text_values_come_back_under_their_plain_names():
    out = run(f"m.TEXT5RM_MODE.eyeResult({json.dumps(result(prefix='text5rm_', closed=True))}).values")
    assert out["eye_open"] == 0.84 and out["level_low_hz"] == -2200.0
    assert run("m.FSK2_MODE.eyeResult({values: {a: 1}}).values") == {"a": 1}


def test_the_specs_name_a_raw_view_and_a_matched_decoder_view():
    for name in ("FSK2_MODE", "TEXT5RM_MODE", "TEXTK5_MODE"):
        spec = run(f"m.{name}.views")
        assert [view["name"] for view in spec] == ["raw", "decoder"]
