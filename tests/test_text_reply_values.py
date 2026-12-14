"""A measured 5RM reply produces scalar card and list values."""

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from workbench.analysis.builtins import text5rm
from workbench.analysis.text_results import run
from workbench.dsp.text_codec import decode_5rm

AIR = "1089094180be3264c88d070e1c3870e0dda753a651a259b279f2f9efc3a67e03"


def test_measured_reply_values():
    decoded = decode_5rm(bytes.fromhex(AIR))
    assert decoded["ok"] is True
    assert decoded["kind"] == "reply"
    assert decoded["sender"] == 222
    assert decoded["reply_to"] == {"sender": 2, "number": 167}
    packet = {"kind": "5rm", "result": decoded, "t_start_s": 0, "t_end_s": 1}
    key = SimpleNamespace(text_scan=[packet], t0=0, a0=0, a1=48000, rate=48000)
    values = run(text5rm, key, "5rm", False)["values"]
    assert values["text5rm_reply_to_sender"] == 2
    assert values["text5rm_reply_to_number"] == 167
    assert "text5rm_reply_to" not in values
    assert all(value is None or isinstance(value, (str, int, float, bool)) for value in values.values())
    assert decoded["reply_to"] == {"sender": 2, "number": 167}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_reply_decode_column():
    module = Path(__file__).resolve().parents[1] / "web" / "decode-model.js"
    script = f'''import {{ rowDecodeText }} from "{module}";
const values = {{text5rm_ok: true, text5rm_kind: "reply", text5rm_reply_to_sender: 2, text5rm_reply_to_number: 167}};
console.log(JSON.stringify(rowDecodeText({{decode_mode: {{mode: "text5rm", values}}}})));'''
    result = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == "5RM · reply to 0x02 #167"
