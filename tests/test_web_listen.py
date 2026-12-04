"""Listen playback and spectrum calculations use the saved capture clock."""

import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run_listen(script):
    source = (
        'import assert from "node:assert/strict";\n'
        f'import * as listen from "{WEB / "listen-model.js"}";\n'
        f'import {{ decodedVoiceSeconds, inspectorAudio }} from "{WEB / "inspector-audio.js"}";\n' + script
    )
    result = subprocess.run(
        ["node", "--input-type=module", "-e", source], capture_output=True, text=True, timeout=30, check=False
    )
    assert result.returncode == 0, result.stderr


def test_real_time_and_skip_gaps_share_capture_coordinates():
    run_listen("""
const { captureToMedia, playbackPosition, playbackWindow, seekPosition } = listen;
const over = (t0_s, t1_s, state) => ({ t0_s, t1_s, runs: [{ t0_s, t1_s, state }] });
const wav = { start: 8, duration: 8 };
const first = over(9, 11, "decoded");
first.runs.push({ t0_s: 10, t1_s: 10.5, state: "lost" });
const windows = [first, over(12, 13, "unavailable"), over(14, 15, "decoded")]
  .map((candidate) => playbackWindow(candidate, wav)).filter(Boolean);
assert.deepEqual(windows, [{ start: 9, end: 11 }, { start: 14, end: 15 }]);

assert.equal(captureToMedia(playbackPosition(12.5, []).at, wav.start, wav.duration), 4.5);
assert.equal(captureToMedia(seekPosition(12.5, windows).at, wav.start, wav.duration), 6);
assert.deepEqual(playbackPosition(10.25, windows), { at: 10.25, stop: false });
assert.deepEqual(playbackPosition(11, windows), { at: 14, stop: false });
assert.deepEqual(playbackPosition(15.5, windows), { at: 15, stop: true });
assert.equal(seekPosition(13.95, windows, true).at, 10.99);
assert.equal(captureToMedia(4, wav.start, wav.duration), 0);
assert.equal(captureToMedia(18, wav.start, wav.duration), wav.duration);
""")


def test_selected_over_playback_is_bounded():
    run_listen("""
const { playbackPosition, playbackWindow } = listen;
const single = { t0_s: 4, t1_s: 6, runs: [{ t0_s: 5, t1_s: 5.5, state: "decoded" }] };
const primary = { start: 4.75, duration: 0.875 };
const selected = playbackWindow(single, primary);
assert.deepEqual(selected, { start: 4.75, end: 5.625 });
const next = { start: 8, end: 9 };
assert.deepEqual(playbackPosition(4, [selected, next], selected), { at: 4.75, stop: false });
assert.deepEqual(playbackPosition(5, [selected, next], selected), { at: 5, stop: false });
assert.deepEqual(playbackPosition(5.7, [selected, next], selected), { at: 5.625, stop: true });
assert.equal(playbackWindow(single, { start: 4, duration: 0.5 }), null);
""")


def test_cursor_spectrum_and_voice_average_follow_coverage():
    run_listen("""
const series = { t0: 2, dt: 0.5, f0: 0, f1: 1000, db: [-30, 0],
  rows: [[0, 255], [255, 255], [255, 255], [255, 0], [255, 255]] };
const coverage = [{ t0_s: 1.9, t1_s: 2.2 }, { t0_s: 3.4, t1_s: 3.7 }];
const { x, rowAt, row, average } = listen.spectrumModel(series, coverage);
assert.deepEqual(x, [0, 1000]);
assert.equal(rowAt(2.1), 0);
assert.equal(rowAt(2.3), -1);
assert.equal(rowAt(3), -1);
assert.equal(rowAt(3.5), 3);
assert.equal(rowAt(null), -1);
assert.deepEqual(row(3), [0, -30]);
const expected = 10 * Math.log10((1 + 0.001) / 2);
assert.ok(average.every((value) => Math.abs(value - expected) < 1e-10));
assert.equal(listen.spectrumModel(series, []).average, null);
""")


def test_joined_voice_tile_sums_only_decoded_runs():
    run_listen("""
const values = { voice_s: 0.75, voice_file: "primary.wav", voice_t0_s: 1 };
const first = { runs: [
  { t0_s: 1, t1_s: 1.5, state: "decoded" },
  { t0_s: 1.5, t1_s: 1.75, state: "lost" },
] };
const middle = { runs: [{ t0_s: 2, t1_s: 3, state: "unavailable" }] };
const last = { runs: [{ t0_s: 5, t1_s: 6, state: "decoded" }] };
function player(transmissions) {
  const voice_map = { transmissions, voice_timeline_file: "listen.wav", voice_timeline_t0_s: 1, voice_timeline_s: 5 };
  return inspectorAudio({dmr: { status: "ok", voice_map, values }},
    { t0: 1, t1: 6, decode_mode: { mode: "dmr" } }, "p/r", 1, 1);
}
assert.equal(decodedVoiceSeconds(player([first, middle, last]), values), 1.5);
assert.equal(decodedVoiceSeconds(player([first]), values), 0.75);
assert.equal(decodedVoiceSeconds({}, { voice_seconds: 1.25 }), 1.25);
""")
