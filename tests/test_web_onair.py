"""The ON AIR latch (pure, under Node): rising edges are immediate, a falling edge waits out the hold, so a DMR key-up's
30 ms bursts and 30 ms gaps keep the title ON AIR throughout and it drops once, shortly after the last burst."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

DRIVER = """
import { holdOnAir, HOLD_MS } from "%s";
// A fake clock: timers fire in order as `advance` moves time forward.
let now = 0, next = 1; const timers = new Map();
const fake = {
  setTimeout: (fn, ms) => { const id = next++; timers.set(id, { at: now + ms, fn }); return id; },
  clearTimeout: (id) => timers.delete(id),
};
function advance(to) {
  for (;;) {
    const due = [...timers.entries()].filter(([, t]) => t.at <= to).sort((a, b) => a[1].at - b[1].at)[0];
    if (!due) break;
    timers.delete(due[0]); now = due[1].at; due[1].fn();
  }
  now = to;
}
const shown = [];
const raw = holdOnAir((value) => shown.push([now, value]), HOLD_MS, fake);
%s
console.log(JSON.stringify({ shown, hold: HOLD_MS }));
"""


def drive(script: str) -> dict:
    code = DRIVER % (WEB / "onair-model.js", script)
    done = subprocess.run(
        ["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60, check=False
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_dmr_key_up_stays_on_air_through_its_bursts_and_drops_once_after_the_last():
    out = drive(
        """
for (let burst = 0; burst < 40; burst++) {   // 30 ms on, 30 ms off, 40 bursts: 2.4 s
  advance(burst * 60); raw(true);
  advance(burst * 60 + 30); raw(false);
}
advance(40 * 60 + 1000);
"""
    )
    assert out["shown"] == [
        [0, True],
        [39 * 60 + 30 + 200, False],
    ]  # one rise at the first burst, one fall after the last


def test_rising_edges_are_immediate_and_a_falling_edge_waits_the_hold():
    out = drive("advance(100); raw(true); advance(150); raw(false); advance(349); advance(350);")
    assert out["shown"] == [[100, True], [350, False]]


def test_a_gap_longer_than_the_hold_drops_and_the_next_burst_rises_again():
    out = drive("raw(true); advance(30); raw(false); advance(500); raw(true); advance(530); raw(false); advance(900);")
    assert out["shown"] == [[0, True], [230, False], [500, True], [730, False]]


def test_immediate_resets_skip_the_hold():
    out = drive("raw(true); advance(10); raw(false, true); advance(11);")
    assert out["shown"] == [[0, True], [10, False]]


def test_the_socket_only_sets_the_signal_through_the_latch():
    source = (WEB / "ws.js").read_text(encoding="utf-8")
    assert source.count("onAir.value =") == 1 and "holdOnAir((value) => { onAir.value = value; })" in source
    assert "setOnAir(message.on);" in source  # the live "onair" event is held, not applied raw


def test_the_default_timers_survive_being_called_as_methods_of_another_object():
    """A browser throws "Illegal invocation" for `{setTimeout}.setTimeout(...)`: model it with a global that checks."""
    script = """
import { holdOnAir } from "%s";
const real = globalThis.setTimeout;
globalThis.setTimeout = function (fn, ms) { if (this !== undefined && this !== globalThis) throw new TypeError("Illegal invocation"); return real(fn, ms); };
const set = holdOnAir(() => {});
set(true); set(false); set(true);
console.log("ok");
""" % (WEB / "onair-model.js")
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert done.returncode == 0 and "ok" in done.stdout, done.stderr
