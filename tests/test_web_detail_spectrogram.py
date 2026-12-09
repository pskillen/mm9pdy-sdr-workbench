"""The detailed spectrogram's axis ticks and pointer readout."""

import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run_model(script):
    source = (
        'import assert from "node:assert/strict";\n'
        f'import * as model from "{WEB / "detail-spectrogram-model.js"}";\n' + script
    )
    result = subprocess.run(
        ["node", "--input-type=module", "-e", source], capture_output=True, text=True, timeout=30, check=False
    )
    assert result.returncode == 0, result.stderr


def test_ticks_and_hz_labels():
    run_model("""
assert.deepEqual(model.niceTicks(-12500, 12500, 6), [-10000, -5000, 0, 5000, 10000]);
assert.deepEqual(model.niceTicks(0, 8000, 4), [0, 2000, 4000, 6000, 8000]);
assert.deepEqual(model.niceTicks(-0.19, 1.2, 3), [0, 0.5, 1]);
assert.equal(model.formatHz(-2500, { signed: true }), "−2.5 kHz");
assert.equal(model.formatHz(800, { signed: true }), "+800 Hz");
assert.equal(model.formatHz(0, { signed: true }), "0 Hz");
""")


def test_levels_decode_and_the_cell_under_the_pointer():
    run_model("""
// Two rows of three bins; level 255 is the top of the colour scale.
const levels = Uint8Array.from([0, 128, 255, 10, 20, 30]);
const body = { src: "rf", t0: 10, dt: 0.01, f0: -11.7, df: 11.7, db: [-80, -20], unit: "dBFS", height: 2, width: 3,
  levels: Buffer.from(levels).toString("base64") };
assert.deepEqual([...model.decodeLevels(body)], [...levels]);
const top = model.cellAt(body, levels, 0.2, 0.9);
assert.deepEqual([top.t, Number(top.f.toFixed(1)), top.db], [10, 11.7, -20]);
assert.equal(model.readout(top, body, 9.5), "+0.500 s · +11.7 Hz · −20.0 dBFS");
const floor = model.cellAt(body, levels, 0.2, 0.1);
assert.equal(model.readout(floor, body, 10.5), "−0.500 s · −11.7 Hz · ≤ −80.0 dBFS");
assert.equal(model.cellAt(body, levels, 1.2, 0.5), null);
assert.equal(model.readout(null, body, 0), "");
""")
