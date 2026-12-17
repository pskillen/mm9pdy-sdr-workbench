"""The P25 card's words (pure, no DOM), under Node: the call, frames, eye and BER lines, the line for a key-up whose
voice no decoder read, and the codec the Decoded voice row names."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

CLEAN = {
    "outer_hz": 1801.7,
    "inner_hz": 600.8,
    "eye_open": 0.919,
    "outer_vs_nominal_pct": 0.1,
    "p25_nac": 659,
    "p25_nacs_seen": 1,
    "p25_frames": 6,
    "p25_frames_expected": 6,
    "p25_duid_counts": {"HDU": 1, "LDU1": 2, "LDU2": 2, "TDULC": 1},
    "p25_voice_frames": 4,
    "p25_tsbk_opcodes": [],
    "p25_call": "group",
    "p25_src": 1234567,
    "p25_tgid": 1001,
    "p25_dst": None,
    "p25_lc_ok": True,
    "p25_encrypted": False,
    "p25_algid": 128,
    "p25_kid": 0,
    "ber_est": 0.0,
    "ber_bits": 2562,
    "ber_frames": 6,
    "p25_imbe_frames": 36,
}


def run(expression: str):
    script = f"""
import * as p25 from "{WEB / "p25-model.js"}";
import * as eye from "{WEB / "eye-model.js"}";
const CLEAN = {json.dumps(CLEAN)};
console.log(JSON.stringify({expression}));
"""
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_clean_group_call_reads_its_nac_ids_frames_and_ber():
    out = run("p25.p25Lines(CLEAN)")
    assert out["lines"][0] == "P25 · NAC 0x293 · group call TG 1001 from 1234567 · LC ok · clear"
    assert out["lines"][1] == "Frames 6 (HDU 1, LDU1 2, LDU2 2, TDULC 1)"
    assert out["lines"][2].startswith("C4FM eye: outer ±1802 Hz, inner ±601 Hz")
    assert out["ber"].startswith("FEC BER ≈ 0.00 % (0 of 2,562 bits, 6 frames")
    assert out["voice"] == run("p25.P25_VOICE")  # voice frames and no decoder set: point at the guide


def test_a_private_encrypted_call_with_lost_frames_and_a_trunking_block():
    changes = {
        "p25_call": "private",
        "p25_tgid": None,
        "p25_dst": 7654321,
        "p25_encrypted": True,
        "p25_algid": 0x84,
        "p25_kid": 5,
        "p25_frames": 7,
        "p25_frames_expected": 8,
        "p25_tsbk_opcodes": [0x3A],
        "p25_lc_ok": False,
        "voice_decoded": False,
        "voice_reason": "The call is encrypted: its voice is not handed to the decoder.",
    }
    out = run(f"p25.p25Lines({{ ...CLEAN, ...{json.dumps(changes)} }})")
    assert out["lines"][0] == (
        "P25 · NAC 0x293 · private call unit 7654321 from 1234567 · LC check failed · encrypted (ALGID 0x84, key 5)"
    )
    assert out["lines"][1].startswith("Frames 7 of ~8")
    assert "Trunking blocks: opcode 0x3A" in out["lines"]
    assert out["voice"] is None  # the voice row says why instead


def test_the_voice_row_names_imbe_for_7200_bits_a_second():
    assert run("[7200, 2450, 3200].map(eye.codecName)") == ["IMBE", "AMBE+2", "Codec 2 3200"]
    values = {"voice_decoded": True, "voice_codec": 7200, "voice_rms_dbfs": -20.0, "voice_low_share": 0.1}
    assert run(f"eye.voiceRow({json.dumps(values)}, []).line").startswith("IMBE · ")


def test_a_p25_or_nxdn_summary_eye_renders_in_the_list_and_compare():
    eye = {
        "mode": "4fsk",
        "eye_mode": "p25",
        "outer_hz": 1801.7,
        "inner_hz": 600.8,
        "eye_open": 0.919,
        "eye_snr_db": 21.5,
    }
    script = f"""
import * as model from {json.dumps((WEB / "eye-model.js").as_uri())};
const eye = {json.dumps(eye)};
const rows = model.eyeMetrics(eye, {{ ...eye, eye_mode: "nxdn", outer_hz: 1050 }});
console.log(JSON.stringify([model.eyeFiguresText(eye), model.eyeClosedNote(eye), rows.map((r) => [r.key, r.a, r.b])]));
"""
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
    text, note, rows = json.loads(out.stdout)
    assert text == "±1802 / ±601 · 0.92"
    assert note == ""
    assert ["eye_outer_hz", 1801.7, 1050] in rows and any(r[0] == "eye_snr_db" for r in rows)


@pytest.mark.parametrize(
    "opening,plain,label",
    [
        (0.92, 0.6, "C4FM fits better"),
        (0.6, 0.92, "Plain RRC fits better"),
        (0.19, 0.1, "uncertain"),
        (0.75, 0.76, "uncertain"),
    ],
)
def test_pulse_comparison(opening, plain, label):
    out = run(f"p25.p25Lines({{ ...CLEAN, eye_open: {opening}, plain_rrc_eye_open: {plain} }})")
    assert label in out["lines"][-1]
