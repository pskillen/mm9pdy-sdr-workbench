"""DTMF Decode text uses only valid result sequences."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_dtmf_decode_text():
    module = Path(__file__).resolve().parents[1] / "web/decode-model.js"
    source = f'''import {{ rowDecodeText }} from "{module}";
const row = (digits, count) => ({{decode_mode: {{mode: "dtmf", values: {{dtmf_digits: digits, dtmf_count: count}}}}}});
console.log(JSON.stringify([rowDecodeText(row("D661D", 5)), rowDecodeText(row("", 0)), rowDecodeText(row("Z", 1)), rowDecodeText(row("1", 2))]));'''
    result = subprocess.run(["node", "--input-type=module", "-e", source], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == ["DTMF D661D", "—", "—", "—"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_dtmf_uses_fm_player():
    module = Path(__file__).resolve().parents[1] / "web/inspector-audio.js"
    source = f'''import {{ inspectorAudio, detailSource }} from "{module}";
const results = {{audio: {{status: "ok", values: {{clip: "k01.wav", start_s: 1, duration_s: 2}}}}}};
const player = inspectorAudio(results, {{decode_mode: {{mode: "dtmf"}}}}, "default/run", 1, 1, {{}});
console.log(JSON.stringify([player.mode, player.digital, player.available, detailSource(player, player)]));'''
    result = subprocess.run(["node", "--input-type=module", "-e", source], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == ["dtmf", False, True, {"fm": True}]
