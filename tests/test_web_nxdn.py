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
    assert out["ber"].startswith("FEC BER ≈ 0.00 % (0 of 2,160 bits, 18 frames). Signalling only")
    assert out["voice"] == run("nxdn.NXDN_VOICE")  # voice frames and no decoder set: point at the guide


def test_the_shaping_line_names_the_transmit_shape_the_decoding_view_and_the_plain_view():
    spec = {
        "nxdn_shaping": "spec",
        "nxdn_decode_view": "spec",
        "plain_rrc_outer_hz": 870.8,
        "plain_rrc_inner_hz": 281.2,
    }
    out = run(with_changes({**spec, "plain_rrc_eye_snr_db": 10.2}))
    assert out["lines"][3] == (
        "Closer pulse match · spec · decoded through spec view · plain RRC view ±871 / ±281 Hz, 10.2 dB"
    )
    plain = {"nxdn_shaping": "plain_rrc", "nxdn_decode_view": "plain_rrc"}
    assert run(with_changes(plain))["lines"][3] == ("Closer pulse match · plain RRC · decoded through plain RRC view")
    assert len(run("nxdn.nxdnLines(CLEAN)")["lines"]) == 3  # older results have no shaping line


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


RESULT = {
    "values": {**CLEAN, "eye_snr_db": 18.0},
    "table": {
        "columns": ["view", "outer_hz", "inner_hz", "ratio", "eye_snr_db", "eye_open"],
        "rows": [["raw", 1180.4, 400.2, 0.339, 11.2, 0.61], ["nxdn", 1051.3, 351.1, 0.334, 18.0, 0.924]],
    },
}


def test_the_figures_table_has_a_raw_and_an_nxdn_column():
    out = run(f"nxdn.nxdnFigureRows({json.dumps(RESULT)})")
    assert [view["name"] for view in out["views"]] == ["raw", "nxdn"]
    rows = {row["key"]: row["cells"] for row in out["rows"]}
    assert rows["outer_hz"] == ["1,180", "1,051"] or rows["outer_hz"] == ["1180", "1051"]
    assert rows["eye_snr_db"] == ["11.2", "18.0"] and rows["eye_open"] == ["0.61", "0.92"]


def test_a_closed_eye_flags_the_eye_line_and_the_canvas_label():
    closed = {**RESULT, "values": {**RESULT["values"], "decisions_reliable": False}}
    out = run(
        f"[nxdn.nxdnLines({json.dumps(closed['values'])}).lines[2], nxdn.nxdnEyeLabel({json.dumps(closed)}, 'nxdn'), nxdn.nxdnEyeLabel({json.dumps(RESULT)}, 'nxdn'), eye.unreliable({json.dumps(closed['values'])}), eye.unreliable(CLEAN)]"
    )
    assert out[0].startswith("Eye (levels unreliable, closed eye): outer ±1051 Hz")
    assert out[1] == "Matched eye, NXDN receive filter: open 0.92, levels not trusted (closed eye)"
    assert out[2] == "Matched eye, NXDN receive filter: open 0.92, levels ±1051 and ±351 Hz"
    assert out[3] is True and out[4] is False


def test_a_closed_eye_leaves_the_percentage_against_nominal_out():
    values = {**RESULT["values"], "outer_vs_nominal_pct": 0.1}
    closed = {**values, "decisions_reliable": False}
    out = run(f"[nxdn.nxdnLines({json.dumps(values)}).lines[2], nxdn.nxdnLines({json.dumps(closed)}).lines[2]]")
    assert "outer +0.1 %" in out[0]
    assert "nominal" in out[1] and "outer +" not in out[1] and " %" not in out[1]


def test_the_histogram_ticks_follow_the_rate():
    hist = {"x": [-1600, 1600]}
    assert run(f"nxdn.nxdnHistogramTicks({json.dumps(hist)}, {{ nominal_outer_hz: 1050 }})") == [
        -1500,
        -1000,
        -500,
        0,
        500,
        1000,
        1500,
    ]
    wide = {"x": [-3200, 3200]}
    assert run(f"nxdn.nxdnHistogramTicks({json.dumps(wide)}, {{ nominal_outer_hz: 2400 }})") == [
        -3000,
        -2000,
        -1000,
        0,
        1000,
        2000,
        3000,
    ]


def test_d890_card_separates_crc_exclusions_from_disagreements():
    values = {
        "nxdn_rate": 96,
        "nxdn_frames": 123,
        "nxdn_frames_expected": 123,
        "nxdn_sacch_ok": 93,
        "nxdn_sacch_excluded": 30,
        "nxdn_zero_sacch": 30,
        "nxdn_facch1_ok": 126,
        "nxdn_facch1_first_excluded": 0,
        "nxdn_facch1_second_excluded": 0,
        "nxdn_sync_errors": 0,
        "nxdn_lich_filler_errors": 0,
        "nxdn_sacch_errors": 0,
        "nxdn_facch1_first_errors": 280,
        "nxdn_facch1_second_errors": 0,
        "ber_errors": 280,
        "ber_bits": 27168,
        "ber_frames": 123,
        "ber_est": 280 / 27168,
    }
    out = run(with_changes(values))
    assert "SACCH 93/123 passed · 30 excluded · 30 all zero" in out["lines"]
    assert "FACCH1 126/126 passed · 0 excluded" in out["lines"]
    assert "FACCH1 first 280, second 0" in out["lines"][-1]
    assert "280 of 27,168 bits" in out["ber"] and "cannot isolate RF errors" in out["ber"]
