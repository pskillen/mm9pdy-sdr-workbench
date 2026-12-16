"""The shared digital mode card's pure helpers (no DOM), under Node: the figures table, the eye labels, the histogram
ticks and the disclosure's result for the two modes that use it (NXDN, P25), and the Eye card's own table."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

COLUMNS = [
    "view",
    "outer_hz",
    "inner_hz",
    "ratio",
    "eye_snr_db",
    "eye_open",
    "level_m3_hz",
    "level_m1_hz",
    "level_p1_hz",
    "level_p3_hz",
]


def result(matched: str, *, closed: bool = False, outer: float = 1802.0, inner: float = 601.0) -> dict:
    return {
        "values": {
            "nominal_outer_hz": 1800.0,
            "nominal_inner_hz": 600.0,
            **({"decisions_reliable": False} if closed else {}),
        },
        "table": {
            "columns": COLUMNS,
            "rows": [
                ["raw", 2100.0, 700.0, 0.333, 9.0, 0.5, -2100, -700, 700, 2100],
                [matched, outer, inner, 0.333, 17.5, 0.91, -outer, -inner, inner, outer],
            ],
        },
        "density": [{"name": "raw"}, {"name": matched}],
        "series": [{"name": "histogram", "x": [-1, 1], "y": [1, 1]}, {"name": "other", "x": [0], "y": [0]}],
    }


def run(expression: str):
    script = f"""
import * as mode from "{WEB / "mode-card-model.js"}";
import * as eye from "{WEB / "eye-model.js"}";
import * as nxdn from "{WEB / "nxdn-model.js"}";
import * as p25 from "{WEB / "p25-model.js"}";
console.log(JSON.stringify({expression}));
"""
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_each_mode_spec_names_a_raw_view_and_one_matched_view():
    for name in ("NXDN_MODE", "P25_MODE"):
        spec = run(f"{'nxdn' if name.startswith('N') else 'p25'}.{name}")
        assert [view["name"] for view in spec["views"]] == ["raw", spec["matched"]]
        assert spec["valuesLabel"] == f"{spec['id']} values"


def test_the_figures_table_takes_its_columns_from_the_mode():
    out = run(f"mode.modeFigureRows({json.dumps(result('c4fm'))}, p25.P25_MODE)")
    assert [view["short"] for view in out["views"]] == ["Raw", "C4FM filter"]
    rows = {row["key"]: row["cells"] for row in out["rows"]}
    assert rows["eye_open"] == ["0.50", "0.91"] and rows["ratio"] == ["0.333", "0.333"]
    assert [row["key"] for row in out["rows"]] == ["outer_hz", "inner_hz", "ratio", "eye_snr_db", "eye_open"]


def test_the_eye_cards_table_is_the_same_rows_for_its_own_views():
    out = run(f"eye.figureRows({json.dumps(result('rrc0.5'))})")
    assert [view["name"] for view in out["views"]] == ["raw", "rrc0.5", "rrc0.2"]
    assert out["rows"][0]["cells"][2] == "—"


def test_the_eye_label_names_the_matched_filter_and_a_closed_eye():
    open_eye, closed_eye = result("c4fm"), result("c4fm", closed=True)
    labels = run(
        f"[mode.modeEyeLabel({json.dumps(open_eye)}, p25.P25_MODE, 'c4fm'), mode.modeEyeLabel({json.dumps(open_eye)}, p25.P25_MODE, 'raw'),"
        f" mode.modeEyeLabel({json.dumps(closed_eye)}, p25.P25_MODE, 'c4fm'), mode.modeEyeLabel({{ values: {{}}, table: null }}, nxdn.NXDN_MODE, 'nxdn')]"
    )
    assert labels[0] == "Matched eye, C4FM receive filter: open 0.91, levels ±1802 and ±601 Hz"
    assert labels[1].startswith("Raw eye: open 0.50")
    assert labels[2] == "Matched eye, C4FM receive filter: open 0.91, levels not trusted (closed eye)"
    assert labels[3] == "Matched eye, NXDN receive filter: no figures"


def test_the_disclosure_keeps_the_values_but_not_the_plots_the_card_draws():
    out = run(f"mode.disclosedResult({json.dumps(result('c4fm'))})")
    assert out["density"] == [] and [item["name"] for item in out["series"]] == ["other"]
    assert out["table"]["rows"] and out["values"]["nominal_outer_hz"] == 1800.0


def test_the_card_draws_eyes_only_where_the_result_has_them():
    bare = {**result("c4fm"), "density": []}
    assert run(
        f"[mode.hasEyes({json.dumps(result('c4fm'))}, p25.P25_MODE), mode.hasEyes({json.dumps(bare)}, p25.P25_MODE)]"
    ) == [True, False]


def test_the_closed_eye_strikes_outer_inner_and_ratio_only():
    assert run("mode.CLOSED_ROWS") == ["outer_hz", "inner_hz", "ratio"]


def test_the_histogram_label_has_one_decimal_unless_whole():
    assert run("[-1500, -500, 0, 1050, 2400].map(eye.kiloLabel)") == ["−1.5", "−0.5", "0", "1.1", "2.4"]


def test_p25_ticks_run_every_kilohertz_and_a_closed_eye_flags_its_line():
    assert run("mode.histogramTicks({ x: [-2500, 2500] }, { nominal_outer_hz: 1800 })") == [-2000, -1000, 0, 1000, 2000]
    values = {
        "outer_hz": 1801.7,
        "inner_hz": 600.8,
        "outer_vs_nominal_pct": 0.1,
        "eye_open": 0.2,
        "decisions_reliable": False,
    }
    line = run(f"p25.p25Lines({json.dumps(values)}).lines.at(-1)")
    assert line.startswith("C4FM eye (levels unreliable, closed eye): outer ±1802 Hz") and "outer +" not in line
