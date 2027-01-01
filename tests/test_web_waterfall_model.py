"""The Waterfall explorer's page model: its address, FFT choice, key-up windows, levels, readouts and lock."""

import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run_model(script):
    source = (
        'import assert from "node:assert/strict";\n'
        f'import * as model from "{WEB / "waterfall-model.js"}";\n'
        f'import {{ createAxis, attachWheelZoom, attachGestures2d }} from "{WEB / "plots" / "axis.js"}";\n' + script
    )
    result = subprocess.run(
        ["node", "--input-type=module", "-e", source], capture_output=True, text=True, timeout=30, check=False
    )
    assert result.returncode == 0, result.stderr


def test_the_address_round_trips_and_rounds_for_the_cache():
    run_model("""
const state = { run: "default/20261208-215550-step5", rev: 7, k: 8, t0: 12.34567, t1: 20, f0: -35000.4, f1: 35000.6,
  nfft: 4096, row: "max", scale: { lo: -92, hi: -60 }, lock: true, flip: true };
const hash = model.buildAddress(state);
assert.equal(hash, "#/waterfall?run=default/20261208-215550-step5&rev=7&k=8&t0=12.346&t1=20&f0=-35000&f1=35001&nfft=4096&row=max&scale=-92,-60&lock=1&flip=1");
const back = model.parseAddress(new URLSearchParams(hash.split("?")[1]));
assert.deepEqual([back.project, back.id, back.rev, back.k, back.t0, back.t1, back.f0, back.f1], ["default", "20261208-215550-step5", 7, 8, 12.346, 20, -35000, 35001]);
assert.deepEqual([back.nfft, back.row, back.scale, back.lock, back.flip], [4096, "max", { lo: -92, hi: -60 }, true, true]);
const bare = model.parseAddress(new URLSearchParams("run=p/r&nfft=1000&scale=5,1"));
assert.deepEqual([bare.nfft, bare.row, bare.scale, bare.lock, bare.flip, bare.t0], [null, "mean", null, false, false, null]);
assert.equal(model.parseAddress(new URLSearchParams("")).run, null);
assert.equal(model.requestPath("p/r", { t0: 1.23456, t1: 2, f0: -100.2, f1: 100 }, { rows: 600, cols: 1024, nfft: null, row: "mean" }),
  "api/runs/p/r/waterfall?t0=1.235&t1=2.000&f0=-100&f1=100&rows=600&cols=1024&nfft=auto&row=mean");
""")


def test_auto_fft_is_the_servers_table():
    run_model("""
assert.equal(model.autoNfft(240000, -180000, 60000, 1024), 1024);
assert.equal(model.autoNfft(240000, -35000, 35000, 1024), 4096);
assert.equal(model.autoNfft(240000, -8000, 8000, 1024), 16384);
assert.equal(model.autoNfft(240000, 0, 10, 1024), 65536);
assert.equal(model.autoNfft(240000, -100000, 100000, 16), 256);
""")


def test_key_up_windows_stop_at_the_previous_key_up():
    run_model("""
const far = [{ n: 1, t0: 10, t1: 12 }, { n: 2, t0: 30, t1: 33 }];
assert.deepEqual(model.keyupWindow(far, 2, 100), { t0: 27, t1: 33.5 });
const near = [{ n: 1, t0: 10, t1: 12 }, { n: 2, t0: 13, t1: 20 }];
assert.deepEqual(model.keyupWindow(near, 2, 100), { t0: 12, t1: 20.5 });
assert.deepEqual(model.keyupWindow(near, 1, 100), { t0: 7, t1: 12.5 });
assert.deepEqual(model.keyupWindow(far, 1, 12.2), { t0: 7, t1: 12.2 });
assert.deepEqual(model.keyupWindow([{ n: 1, t0: 1, t1: 2 }], 1, 100), { t0: 0, t1: 2.5 });
assert.equal(model.keyupWindow(far, 9, 100), null);
assert.deepEqual(model.keyupView(far, 2, 100), { t0: 27, t1: 33.5, f0: -35000, f1: 35000 });
assert.equal(model.keyupAt(far, 31).n, 2);
assert.equal(model.keyupAt(far, 20), null);
assert.equal(model.neighbour(far, 1, 1), 2);
assert.equal(model.neighbour(far, 2, 1), null);
assert.equal(model.neighbour(far, 1, -1), null);
""")


BODY = """
const levelsRaw = Uint8Array.from([
  255, 255, 255, 255,   // row 0: a gap row
  200, 100, 20, 100,    // row 1: -100, -50, -10, -50 dBFS
  180, 120, 24, 120,    // row 2
]);
const body = { rows: 3, cols: 4, t0: 10, dt: 1, f0: -2000, f1: 2000, col_hz: 1000, gap_rows: [0], nfft: 4096, bin_hz: 58.59,
  frames_per_row: 4, rate: 240000, row: "mean", notes: ["Zoomed past the bin width (58.6 Hz)."], channel_hz: 433400000,
  carrier_dbfs: [null, -10, -12], levels: Buffer.from(levelsRaw).toString("base64") };
const levels = model.decodeLevels(body);
"""


def test_levels_decode_and_the_cell_reads_dbfs_and_dbc():
    run_model(
        BODY
        + """
assert.deepEqual([...levels], [...levelsRaw]);
const cell = model.cellAt(body, levels, 11.5, 1500);
assert.deepEqual([cell.row, cell.col, cell.f, cell.dbfs, cell.carrier, cell.dbc], [1, 3, 1500, -50, -10, -40]);
const gap = model.cellAt(body, levels, 10.5, 0);
assert.equal(gap.gap, true);
assert.equal(model.cellAt(body, levels, 9, 0), null);
assert.equal(model.cellAt(body, levels, 11, 2500), null);
const keyups = [{ n: 8, t0: 10.5, t1: 12, values: { offset_hz: 500 } }];
assert.equal(model.readout(model.cellAt(body, levels, 11.5, 1500), body, keyups),
  "+1.00 s from key-up 8 start · +1.00 kHz from carrier (433.401 500 MHz) · −50.0 dBFS · −40.0 dBc");
assert.equal(model.readout(model.cellAt(body, levels, 12.5, 1500), body, keyups),
  "12.50 s · +1.50 kHz from channel (433.401 500 MHz) · −60.0 dBFS · −48.0 dBc");
assert.match(model.readout(model.cellAt(body, levels, 10.2, 0), body, keyups), /recorder gap$/);
const none = { ...body, carrier_dbfs: [null, null, null] };
assert.match(model.readout(model.cellAt(none, levels, 11.5, 0), none, []), /^11\\.50 s · \\+500\\.0 Hz from channel .* · no carrier$/);
assert.equal(model.readout(null, body, keyups), "");
assert.equal(model.formatOffset(-850), "−850.0 Hz");
assert.equal(model.formatMhz(433417838), "433.417 838 MHz");
"""
    )


def test_notes_and_the_lock_label_are_plain():
    run_model(
        BODY
        + """
assert.equal(model.noteText(body), "4096-point FFT, 58.6 Hz bins, 4 frames averaged per row (17 ms). Zoomed past the bin width (58.6 Hz).");
assert.match(model.noteText({ ...body, row: "max", frames_per_row: 1 }), /1 frame, peak, per row/);
assert.equal(model.lockLabel({ lo: -92, hi: -60 }, 58.59375), "−92 to −60 dBFS per 58.6 Hz bin");
"""
    )


def test_the_auto_scale_skips_gap_rows_and_the_lookup_clamps():
    run_model(
        BODY
        + """
const scale = model.autoScale(levels, body);
assert.equal(scale.hi, -10);
assert.ok(scale.lo < scale.hi && scale.lo >= -100, JSON.stringify(scale));
// The top is the loudest cell, not a percentile: 99 cells at -50 dBFS and one at -5.
const spike = Uint8Array.from([...Array(99).fill(100), 10]);
const big = model.autoScale(spike, { rows: 1, cols: 100, gap_rows: [] });
assert.deepEqual([big.lo, big.hi], [-50, -5]);
const table = model.lookup({ lo: -100, hi: -20 });
assert.equal(table[255], 0);   // -127.5 dBFS is below the scale
assert.equal(table[0], 255);   // 0 dBFS is above it
assert.equal(table[120], Math.round(((-60 + 100) / 80) * 255));
"""
    )


def test_the_lock_is_saved_and_read_back():
    run_model("""
const store = new Map();
const storage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: (k) => store.delete(k) };
assert.equal(model.loadLock(storage), null);
model.saveLock(storage, { lo: -92, hi: -60, nfft: 4096 });
assert.deepEqual(model.loadLock(storage), { lo: -92, hi: -60, nfft: 4096 });
store.set(model.LOCK_KEY, JSON.stringify({ lo: -1, hi: -9, nfft: 4096 }));
assert.equal(model.loadLock(storage), null);
store.set(model.LOCK_KEY, "not json");
assert.equal(model.loadLock(storage), null);
model.saveLock(storage, null);
assert.equal(store.size, 0);
""")


def test_the_spectrum_strip_averages_power_and_keeps_the_peak():
    run_model(
        BODY
        + """
const strip = model.spectrumStrip(body, levels, 0, 3);
assert.equal(strip.max[2], -10);
assert.ok(Math.abs(strip.mean[1] - 10 * Math.log10((10 ** -5 + 10 ** -6) / 2)) < 1e-9);
assert.equal(model.spectrumStrip(body, levels, 0, 1), null);
assert.equal(model.medianCarrier(body, 0, 3), -10);
assert.equal(model.medianCarrier(body, 0, 1), null);
"""
    )


def test_axes_take_a_minimum_span_and_the_two_axis_gestures_zoom_and_pan():
    run_model("""
const wide = createAxis(0, 100, [], { minSpan: 2 });
wide.setView(10, 10.5);
assert.equal(wide.view.t1 - wide.view.t0, 2);
const narrow = createAxis(0, 100);
narrow.setView(1, 1.01);
assert.ok(Math.abs(narrow.view.t1 - narrow.view.t0 - 0.05) < 1e-9);

const listeners = {};
const el = { addEventListener: (n, f) => (listeners[n] = f), removeEventListener() {}, setPointerCapture() {} };
const plot = { getBoundingClientRect: () => ({ left: 0, top: 0, width: 100, height: 100 }) };
const time = createAxis(0, 100, [], { minSpan: 1 });
const freq = createAxis(-1000, 1000, [], { minSpan: 10 });
let flipped = false;
let tapped = null;
let reset = 0;
attachGestures2d(el, time, freq, { plot, flip: () => flipped, onTap: (t, f) => (tapped = [t, f]), onReset: () => reset++ });
// Ctrl+wheel up at the top (newest, t = 100) zooms time round t = 100 and leaves frequency alone.
listeners.wheel({ deltaY: -1, preventDefault() { assert.fail("Plain wheel belongs to the panel"); } });
assert.deepEqual(time.view, time.domain);
listeners.wheel({ deltaY: -1, ctrlKey: true, shiftKey: false, clientX: 50, clientY: 0, preventDefault() {} });
assert.ok(Math.abs(time.view.t1 - 100) < 1e-9 && time.view.t0 > 0);
assert.deepEqual([freq.view.t0, freq.view.t1], [-1000, 1000]);
listeners.wheel({ deltaY: -1, shiftKey: true, clientX: 50, clientY: 0, preventDefault() {} });
assert.ok(freq.view.t0 > -1000 && Math.abs(freq.view.t0 + freq.view.t1) < 1e-6);
// A tap reads time and frequency (newest at the top, then flipped).
time.reset(); freq.reset();
listeners.pointerdown({ pointerId: 1, clientX: 75, clientY: 25 });
listeners.pointerup({ pointerId: 1, type: "pointerup", clientX: 75, clientY: 25 });
assert.deepEqual(tapped, [75, 500]);
flipped = true;
listeners.pointerdown({ pointerId: 1, clientX: 75, clientY: 25 });
listeners.pointerup({ pointerId: 1, type: "pointerup", clientX: 75, clientY: 25 });
assert.deepEqual(tapped, [25, 500]);
// A drag pans both axes with the content.
flipped = false;
time.setView(20, 40); freq.setView(-200, 200);
listeners.pointerdown({ pointerId: 1, clientX: 50, clientY: 50 });
listeners.pointermove({ pointerId: 1, clientX: 40, clientY: 40 });
assert.ok(Math.abs(freq.view.t0 - -160) < 1e-6, String(freq.view.t0));
assert.ok(Math.abs(time.view.t0 - 18) < 1e-6, String(time.view.t0));
tapped = null;
listeners.pointerup({ pointerId: 1, type: "pointerup", clientX: 40, clientY: 40 });
assert.equal(tapped, null);
listeners.dblclick();
assert.equal(reset, 1);
""")


def test_plain_wheel_scrolls_over_lanes_and_ctrl_zooms():
    run_model("""
let wheel;
const axis = createAxis(0, 10);
attachWheelZoom({addEventListener: (_, f) => { wheel = f; }, getBoundingClientRect: () => ({left:0, width:100})}, axis);
let blocked = false;
const event = {clientX: 50, deltaY: -1, preventDefault() {blocked = true;}};
wheel(event);
assert.equal(blocked, false);
assert.deepEqual(axis.view, axis.domain);
wheel({...event, ctrlKey:true});
assert.equal(blocked, true);
assert.deepEqual(axis.view, {t0:1,t1:9});
""")
