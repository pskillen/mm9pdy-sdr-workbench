"""The live readings' display damping (pure, under Node): a rise shows at once, a fall is held and then eased, so a
DMR key-up's 30 ms bursts and 30 ms gaps read as one steady level and the number still reaches idle about a second
after the last burst. All of it on elapsed time, whatever the update rate."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

DRIVER = """
import { steady, HOLD_MS, FALL_DB_PER_S } from "%s";
// The live feed's rows on a DMR key-up, as measured on the d890-round1-dmr fixture: a row every 20 ms, 60 ms cycle.
const dmr = (t) => [35.2, 36.1, 0.3][Math.round(t / 20) %% 3];
// Feed `raw(t)` every `step` ms from `from` to `to` and return [t, shown] pairs.
function run(meter, raw, from, to, step) {
  const out = [];
  for (let t = from; t <= to; t += step) out.push([t, meter.update(raw(t), t, t)]);
  return out;
}
const spread = (rows) => Math.max(...rows.map((row) => row[1])) - Math.min(...rows.map((row) => row[1]));
%s
"""


def drive(script: str):
    code = DRIVER % (WEB / "steady-model.js", script)
    done = subprocess.run(
        ["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60, check=False
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_figures_are_a_tad_not_a_lot():
    out = drive("console.log(JSON.stringify({ hold: HOLD_MS, fall: FALL_DB_PER_S }));")
    assert 100 <= out["hold"] <= 500  # longer than a DMR gap (30 ms) with room for a thinned feed, still live
    assert 55 / out["fall"] + out["hold"] / 1000 <= 2  # the strongest signal is idle within two seconds


@pytest.mark.parametrize("step", [20, 40, 100])
def test_a_dmr_key_up_reads_as_one_steady_level_at_any_update_rate(step):
    """Raw, these rows swing 36 dB. 20 ms is the desktop feed, 40 ms the phone's, 100 ms the coalesced state."""
    out = drive(
        f"const rows = run(steady(), dmr, 0, 3000, {step});"
        "console.log(JSON.stringify({ spread: spread(rows), first: rows[0][1], low: Math.min(...rows.map((r) => r[1])) }));"
    )
    assert out["first"] == 35.2  # the first row shows at once
    assert out["spread"] <= 1.0 and out["low"] >= 35.2


def test_a_rise_shows_at_once():
    out = drive(
        "const m = steady(); const a = m.update(0.5, 0, 1); const b = m.update(30, 20, 2); const c = m.update(41.5, 40, 3);"
        "console.log(JSON.stringify([a, b, c]));"
    )
    assert out == [0.5, 30, 41.5]


def test_a_steady_signal_passes_through_within_its_own_noise():
    out = drive(
        "const raw = (t) => 30 + 0.2 * Math.sin(t / 7);"
        "const rows = run(steady(), raw, 0, 2000, 20);"
        "console.log(JSON.stringify({ spread: spread(rows), worst: Math.max(...rows.map(([t, v]) => v - raw(t))) }));"
    )
    assert out["spread"] <= 0.4 and 0 <= out["worst"] <= 0.4  # never below the raw value, never far above it


def test_key_down_holds_then_eases_to_idle_within_about_a_second():
    out = drive(
        """
const m = steady();
const raw = (t) => t < 1000 ? dmr(t) : 0.3;     // the last burst ends at 1 s, then noise
const rows = run(m, raw, 0, 3000, 20);
const at = (t) => rows.find((row) => row[0] === t)[1];
const idle = rows.find(([t, v]) => t > 1000 && v <= 0.3)[0];
const falling = rows.filter(([t]) => t > 1300 && t < idle).map((row) => row[1]);
console.log(JSON.stringify({ held: at(1000 + HOLD_MS - 40), easing: at(1000 + HOLD_MS + 100), idle,
  steps: falling.slice(1).map((v, i) => falling[i] - v), hold: HOLD_MS, fall: FALL_DB_PER_S }));
"""
    )
    assert out["held"] >= 35.2  # still the burst level just before the hold runs out
    assert 20 < out["easing"] < 35.2  # easing down, not stepped to idle
    assert 1000 + out["hold"] < out["idle"] <= 2000  # idle about a second after the last burst
    assert out["steps"] and all(step == pytest.approx(out["fall"] * 0.02) for step in out["steps"])  # a straight line


@pytest.mark.parametrize("step", [20, 40, 100, 250])
def test_the_fall_takes_the_same_time_at_any_update_rate(step):
    """Time based: the fall is measured in elapsed ms, so a slower feed does not stretch it."""
    out = drive(
        f"""
const m = steady(); m.update(36, 0, 0);
const rows = run(m, () => 0, {step}, 3000, {step});
console.log(JSON.stringify({{ idle: rows.find((row) => row[1] === 0)[0], hold: HOLD_MS, fall: FALL_DB_PER_S }}));
"""
    )
    due = out["hold"] + 36 / out["fall"] * 1000
    assert due <= out["idle"] <= due + step


def test_a_re_render_with_no_new_reading_does_not_extend_the_hold():
    """The page calls `update` on every render. The same stamp means the same reading: only time moves on."""
    out = drive(
        """
const m = steady(); m.update(36, 0, "row 1"); m.update(0, 20, "row 2");
const shown = [];
for (let t = 40; t <= 1500; t += 20) shown.push([t, m.update(0, t, "row 2")]);
console.log(JSON.stringify({ idle: shown.find((row) => row[1] === 0)[0], hold: HOLD_MS, fall: FALL_DB_PER_S }));
"""
    )
    assert out["idle"] == pytest.approx(out["hold"] + 36 / out["fall"] * 1000, abs=20)


def test_reset_and_null_forget_the_held_level():
    out = drive(
        """
const m = steady(); m.update(36, 0, 1); m.reset();
const afterReset = m.update(2, 20, 2);          // a new recording: the first reading shows as it is
m.update(40, 40, 3);
const gone = m.update(null, 60, 4);             // no reading: shown as no reading, as before
const afterNull = m.update(1, 80, 5);
console.log(JSON.stringify({ afterReset, gone, afterNull, nan: steady().update(NaN, 0, 1) }));
"""
    )
    assert out == {"afterReset": 2, "gone": None, "afterNull": 1, "nan": None}


def test_reduced_motion_holds_then_steps_down_without_an_ease():
    out = drive(
        """
const m = steady({ fallDbPerS: Infinity }); m.update(36, 0, 0);
const rows = run(m, () => 0, 20, 600, 20);
console.log(JSON.stringify({ values: [...new Set(rows.map((row) => row[1]))], drop: rows.find((row) => row[1] === 0)[0], hold: HOLD_MS }));
"""
    )
    assert out["values"] == [36, 0] and out["drop"] == out["hold"] + 20


def test_negative_levels_damp_the_same_way():
    """RX level is in dBFS: -24 in a burst, -59 in the gap."""
    out = drive(
        "const rows = run(steady(), (t) => [-24.1, -23.8, -59.2][Math.round(t / 20) % 3], 0, 2000, 20);"
        "console.log(JSON.stringify({ spread: spread(rows), low: Math.min(...rows.map((r) => r[1])) }));"
    )
    assert out["spread"] <= 0.5 and out["low"] >= -24.1


@pytest.mark.parametrize("fall", ["Infinity", "undefined"])
def test_two_updates_in_the_same_clock_tick_change_nothing(fall):
    """The page renders more than once in a millisecond. With no ease (Infinity) that once gave Infinity * 0 = NaN,
    and the readout showed NaN for the rest of the run."""
    out = drive(
        f"""
const m = steady({{ fallDbPerS: {fall} }});
const shown = [m.update(36, 100, 1), m.update(36, 100, 1), m.update(0.4, 100, 2), m.update(0.4, 100, 2), m.update(0.4, 120, 3)];
console.log(JSON.stringify(shown));
"""
    )
    assert out == [36, 36, 36, 36, 36]
