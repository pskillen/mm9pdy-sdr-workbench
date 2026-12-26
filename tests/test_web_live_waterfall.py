"""A live waterfall can leave the Bench between a theme change and the queued paint."""

import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_queued_theme_paint_skips_a_detached_waterfall():
    script = """
import assert from "node:assert/strict";
import { waterfall } from "./plots/waterfall.js";

let reads = 0, paints = 0;
const image = () => ({ data: new Uint8ClampedArray(256 * 4) });
const ctx = {
  createImageData: image, getImageData: image, fillRect() {},
  putImageData() { paints++; },
  createLinearGradient() {
    return { addColorStop(_, colour) { assert.notEqual(colour, "", "empty gradient colour"); } };
  },
};
const canvas = { isConnected: true, width: 143, height: 1, getContext: () => ctx };
globalThis.document = { createElement: () => ({ getContext: () => ctx }) };
globalThis.getComputedStyle = el => {
  reads++;
  return { getPropertyValue: () => el.isConnected ? "#123456" : "" };
};
const paint = waterfall(canvas, 0.02);
paint([], [], null, true);
canvas.isConnected = false;
paint([], [], null, true);
assert.deepEqual([reads, paints], [1, 1]);
canvas.isConnected = true;
paint([], [], null, true);
assert.deepEqual([reads, paints], [2, 2]);
"""
    result = subprocess.run(
        ["node", "--input-type=module", "-e", script], cwd=WEB, capture_output=True, text=True, timeout=10, check=False
    )
    assert result.returncode == 0, result.stderr
