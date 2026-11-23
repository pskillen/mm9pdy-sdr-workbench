"""The pure browser helpers (no DOM) run under Node, when it is installed."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run_module(source: str):
    script = f"""
import {{ maxOf, columnMaxima }} from "{WEB / "plots/envelope.js"}";
import {{ traceScale }} from "{WEB / "plots/lanes.js"}";
import {{ createAxis }} from "{WEB / "plots/axis.js"}";
import {{ matchKeyup }} from "{WEB / "match.js"}";
{source}
"""
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_long_series_do_not_overflow_the_stack():
    # 400k samples: a spread into Math.max throws "Maximum call stack size exceeded" from about 125k.
    result = run_module("""
const y = Array.from({ length: 400000 }, (_, i) => (i % 1000 === 0 ? null : (i % 977) / 10));
const scale = traceScale({ y, zones: [] });
const symmetric = traceScale({ y, zones: [{ lo: -100, hi: 100 }] }, { symmetric: true });
const columns = columnMaxima(y, 800);
console.log(JSON.stringify({ top: maxOf(y, 10), scale, symmetric, columns: columns.length, filled: columns.filter((v) => v != null).length }));
""")
    assert result["top"] == pytest.approx(97.6)
    assert result["scale"]["hi"] >= 97.6
    assert result["symmetric"]["hi"] >= 150
    assert result["columns"] == 800 and result["filled"] == 800


def test_column_maxima_keeps_the_largest_value_in_each_column():
    result = run_module("console.log(JSON.stringify(columnMaxima([1, 5, 2, null, null, 7, 3, 3], 4)));")
    assert result == [5, 2, 7, 3]
    assert run_module("console.log(JSON.stringify(columnMaxima([], 3)));") == [None, None, None]


def test_match_follows_the_same_transmission_when_numbers_change():
    # Revision 1 had key-up 2 at 5-6 s. Revision 2 found an extra key-up first, so that one is now number 3.
    result = run_module("""
const selection = { n: 2, t0: 5.0, t1: 6.0 };
const summary = { keyups: [{ n: 1, t0: 1, t1: 2 }, { n: 2, t0: 3, t1: 3.5 }, { n: 3, t0: 5.02, t1: 6.1 }] };
const none = matchKeyup({ n: 9, t0: 20, t1: 21 }, summary);
console.log(JSON.stringify({ n: matchKeyup(selection, summary).n, none }));
""")
    assert result == {"n": 3, "none": None}


def test_axis_zoom_keeps_the_point_under_the_pointer_and_stays_in_range():
    result = run_module("""
const axis = createAxis(0, 10);
axis.zoom(2, 2.5);
const view = axis.view;
axis.pan(-100);
console.log(JSON.stringify({ view, panned: axis.view, ratio: (2.5 - view.t0) / (view.t1 - view.t0) }));
""")
    assert result["ratio"] == pytest.approx(0.25)
    assert result["panned"]["t0"] == 0
