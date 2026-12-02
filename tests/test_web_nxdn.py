"""The NXDN card's words (pure, no DOM), under Node: the call, frames, eye and BER lines, the line for a key-up whose
voice no decoder read or that is NXDN96, and the codec the Decoded voice row names."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

CLEAN = {
    "nxdn_rate": 48,
    "outer_hz": 1051.3,
    "inner_hz": 351.1,
    "eye_open": 0.924,
    "outer_vs_nominal_pct": 0.1,
    "nominal_outer_hz": 1050.0,
    "nominal_inner_hz": 350.0,
    "nxdn_frames": 18,
    "nxdn_frames_expected": 18,
    "nxdn_ran": 1,
    "nxdn_rans_seen": 1,
    "nxdn_rf_channel": "RDCH",
    "nxdn_direction": "inbound",
    "nxdn_messages": {"TX_REL": 2, "VCALL": 2},
    "nxdn_call": "group",
    "nxdn_src": 1234,
    "nxdn_dst": 100,
    "nxdn_call_from": "facch1",
    "nxdn_cipher": "none",
    "nxdn_key_id": 0,
    "ber_est": 0.0,
    "ber_bits": 2160,
    "ber_frames": 18,
    "nxdn_voice_frames": 64,
}


def run(expression: str):
    script = f"""
import * as nxdn from "{WEB / "nxdn-model.js"}";
import * as eye from "{WEB / "eye-model.js"}";
const CLEAN = {json.dumps(CLEAN)};
console.log(JSON.stringify({expression}));
"""
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def with_changes(changes: dict, notes=()) -> str:
    return f"nxdn.nxdnLines({{ ...CLEAN, ...{json.dumps(changes)} }}, {json.dumps(notes)})"


def test_a_clean_group_call_reads_its_ran_ids_frames_and_ber():
    out = run("nxdn.nxdnLines(CLEAN)")
    assert out["lines"][0] == "NXDN48 · RAN 1 · group call to group 100 from 1234 · clear"
    assert out["lines"][1] == "Frames 18 · RDCH inbound (TX_REL 2, VCALL 2)"
    assert out["lines"][2].startswith("Eye: outer ±1051 Hz, inner ±351 Hz (1050 / 350 nominal), outer +0.1 %")
    assert out["ber"].startswith("FEC BER ≈ 0.00 % (0 of 2,160 bits, 18 frames: sync, LICH, SACCH, FACCH1")
    assert out["voice"] == run("nxdn.NXDN_VOICE")  # voice frames and no decoder set: point at the guide


def test_an_individual_ciphered_call_with_lost_frames_and_two_rans():
    changes = {
        "nxdn_call": "individual",
        "nxdn_dst": 12,
        "nxdn_cipher": "aes",
        "nxdn_key_id": 9,
        "nxdn_frames": 15,
        "nxdn_rans_seen": 2,
        "voice_decoded": False,
        "voice_reason": "The call is encrypted: its voice is not handed to the decoder.",
    }
    out = run(with_changes(changes))
    assert out["lines"][0] == "NXDN48 · RAN 1 · individual call to unit 12 from 1234 · encrypted (aes, key 9)"
    assert out["lines"][1].startswith("Frames 15 of 18 · ")
    assert "2 different RANs were read in this key-up." in out["lines"]
    assert out["voice"] is None  # the voice row says why instead


def test_a_call_whose_cipher_was_not_read_and_an_nxdn96_key_up():
    unread = run(with_changes({"nxdn_cipher": None, "nxdn_key_id": None}))
    assert unread["lines"][0].endswith("from 1234 · cipher not read")
    fast = run(with_changes({"nxdn_rate": 96, "nominal_outer_hz": 2400.0, "nominal_inner_hz": 800.0}))
    assert fast["lines"][0].startswith("NXDN96 · ") and "(2400 / 800 nominal)" in fast["lines"][2]
    assert fast["voice"] == run("nxdn.NXDN_VOICE")


@pytest.mark.parametrize(
    "note",
    [
        "Voice not handled: NXDN96 full-rate voice is unsupported.",
        "Voice not extracted: the NXDN96 voice option could not be read.",
        "NXDN96 voice is not handled: its voice frames are a different size, so no frames file is written",
    ],
)
def test_an_nxdn96_voice_note_comes_from_the_stored_result(note):
    fast = run(with_changes({"nxdn_rate": 96, "nxdn_voice_frames": None}, [note]))
    assert fast["voice"] == note


def test_the_voice_row_names_ambe_for_2450_bits_a_second():
    values = {
        "nxdn_rate": 96,
        "voice_decoded": True,
        "voice_codec": 2450,
        "voice_rms_dbfs": -20.0,
        "voice_low_share": 0.1,
    }
    assert run(with_changes(values))["voice"] is None
    assert run(f"eye.voiceRow({json.dumps(values)}, []).line").startswith("AMBE+2 · ")
