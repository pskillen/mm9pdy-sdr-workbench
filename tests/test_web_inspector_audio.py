"""The Inspector chooses the measured audio and its capture-clock start."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def test_player_chooses_voice_then_falls_back_to_fm_clip():
    script = f'''import {{ inspectorAudio }} from "{WEB / "inspector-audio.js"}";
const row = {{t0: 1}};
const audio = {{values: {{clip: "k01.wav", start_s: 0.8}}}};
for (const results of [{{audio, am: {{status: "ok", values: {{voice_file: "v.wav"}}}}}},
                       {{audio, ssb: {{status: "ok", values: {{voice_file: "v.wav"}}}}}},
                       {{audio, am: {{status: "error", values: {{voice_file: "v.wav"}}}}}}, {{}}])
  console.log(JSON.stringify(inspectorAudio(results, row, "p/r", 1, 1)));
'''
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
    am, ssb, fm, empty = map(json.loads, out.stdout.splitlines())
    assert am["src"].endswith("/voice/1.wav?analyser=am") and am["start"] == 1.02
    assert ssb["src"].endswith("/voice/1.wav?analyser=ssb") and ssb["start"] == 1.02
    assert fm["src"].endswith("/clips/1.wav") and fm["start"] == 0.8
    assert am["genericClip"] and not empty["available"]
