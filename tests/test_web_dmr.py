"""The DMR parts of the eye card and the results list (pure, no DOM), under Node. The values are what fsk4 1.4.0 (and 1.5.0)
writes for the committed `dmr-silent-short` and `dmr-speech-short` slices of the owner's DM-32UV run."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

SILENT = {
    "mode": "4fsk",
    "protocol": "dmr",
    "matched_view": "rrc0.2",
    "symbol_rate_hz": 4799.964,
    "carrier_offset_hz": 27.7,
    "symbols": 3300,
    "analysed_s": 1.48,
    "ber_est": 0.01208,
    "ber_bits": 1656,
    "ber_frames": 25,
    "dmr_sync_found": True,
    "dmr_sync": "MS sourced",
    "dmr_colour_code": 1,
    "dmr_colour_codes_seen": 1,
    "dmr_bursts": 25,
    "dmr_bursts_expected": 25,
    "dmr_burst_share": 1.0,
    "dmr_superframes": 4,
    "dmr_voice_bursts": 22,
    "dmr_lc_headers": 3,
    "dmr_terminators": 0,
    "dmr_csbk": 0,
    "dmr_idle": 0,
    "dmr_pi_headers": 0,
    "dmr_data_other": 0,
    "dmr_burst_period_ms": 60.0,
    "dmr_continuous": False,
    "dmr_on_air_share": 0.486,
    "dmr_call": "group",
    "dmr_src": 2357910,
    "dmr_dst": 9,
    "dmr_lc_from": "header",
    "dmr_lc_ok": True,
    "dmr_embedded_lc_ok": 0,
    "dmr_embedded_lc_blocks": 3,
}
SPEECH = {
    **SILENT,
    "symbol_rate_hz": 4799.972,
    "carrier_offset_hz": 41.5,
    "ber_est": 0.02114,
    "dmr_on_air_share": 0.488,
}


def run(source: str):
    script = f"""
import * as model from "{WEB / "eye-model.js"}";
const SILENT = {json.dumps(SILENT)};
const SPEECH = {json.dumps(SPEECH)};
{source}
"""
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def lines_for(overrides: dict | None, base: str = "SILENT"):
    return run(f"console.log(JSON.stringify(model.dmrLines({{ ...{base}, ...{json.dumps(overrides or {})} }})));")


def test_a_silent_over_reads_its_ids_bursts_and_fec_ber():
    out = lines_for(None)
    assert out["found"] is True
    assert out["lines"] == [
        "DMR · MS sourced · CC 1 · group call 2357910 → TG 9 · LC header ok",
        "Bursts 25 of ~25 in 60 ms frames, 49 % on air (LC header 3, superframes 4: A–F 22, terminator none, CSBK 0)",
        "Embedded LC: no call ID in any of 3 complete blocks (talker alias and GPS are not read)",
    ]
    assert out["ber"] == (
        "FEC BER ≈ 1.21 % (20 of 1,656 bits, 25 bursts: sync, slot type, BPTC, EMB, embedded LC; "
        "the voice bits are not counted; a lower bound)"
    )
    assert out["voice"] == (
        "Voice not decoded: DMR voice is AMBE+2, which the workbench does not decode. "
        "Set up a decoder: see Voice decoder in the guide."
    )


def test_a_decoder_result_replaces_the_not_decoded_line():
    for decoded in (True, False):
        assert lines_for({"voice_decoded": decoded})["voice"] is None


def test_an_ambe_voice_row_names_the_codec_and_has_no_codec_2_readings():
    row = run(
        "console.log(JSON.stringify(model.voiceRow({ voice_decoded: true, voice_codec: 2450, voice_rms_dbfs: -15.3, "
        "voice_low_share: 0.1, c2_energy_median: null, voice_s: 1.44, voice_file: 'fsk4/k01-voice.wav', "
        "voice_frames: 66, voice_frames_missing: 6 })));"
    )
    assert row["line"] == "AMBE+2 · −15.3 dBFS · 10 % under 300 Hz"
    assert row["missing"] == "6 of 72 frames missing: silent in the audio."


def test_a_speech_over_reads_the_worse_ber():
    assert "FEC BER ≈ 2.11 % (35 of 1,656 bits" in lines_for(None, "SPEECH")["ber"]


def test_a_failed_lc_says_so_and_names_no_call():
    out = lines_for({"dmr_lc_ok": False, "dmr_lc_from": None, "dmr_call": None, "dmr_src": None, "dmr_dst": None})
    assert out["lines"][0] == "DMR · MS sourced · CC 1 · no call ID read · LC check failed"


def test_an_embedded_lc_only_over_takes_its_ids_from_the_embedded_lc():
    out = lines_for(
        {
            "dmr_lc_ok": False,
            "dmr_lc_from": "embedded",
            "dmr_lc_headers": 0,
            "dmr_embedded_lc_ok": 5,
            "dmr_embedded_lc_blocks": 6,
            "dmr_superframes": 6,
        }
    )
    assert out["lines"][0] == "DMR · MS sourced · CC 1 · group call 2357910 → TG 9 · from the embedded LC"
    assert out["lines"][1].endswith("(superframes 6: A–F 22, terminator none, CSBK 0)")
    assert out["lines"][2].startswith("Embedded LC: 2357910 → TG 9 in 5 of 6 complete blocks carried a call ID")


def test_a_good_header_does_not_lend_its_ids_to_the_embedded_lc_line():
    out = lines_for({"dmr_embedded_lc_ok": 5, "dmr_embedded_lc_blocks": 6})
    assert out["lines"][2].startswith("Embedded LC: 5 of 6 complete blocks carried a call ID (the rest:")
    assert "2357910" not in out["lines"][2]


def test_a_private_call_and_a_terminator():
    out = lines_for({"dmr_call": "private", "dmr_src": 2351234, "dmr_dst": 2357910, "dmr_terminators": 1})
    assert out["lines"][0].endswith("private call 2351234 → 2357910 · LC header ok")
    assert "terminator 1" in out["lines"][1]


def test_a_data_only_key_up_has_no_voice_line_and_names_its_bursts():
    out = lines_for(
        {
            "dmr_call": None,
            "dmr_src": None,
            "dmr_dst": None,
            "dmr_lc_ok": False,
            "dmr_lc_from": None,
            "dmr_lc_headers": 0,
            "dmr_voice_bursts": 0,
            "dmr_superframes": 0,
            "dmr_csbk": 2,
            "dmr_bursts": 2,
            "dmr_bursts_expected": 0,
            "dmr_embedded_lc_blocks": 0,
            "ber_est": 0.0,
            "ber_bits": 528,
            "ber_frames": 2,
        }
    )
    assert out["lines"][0] == "DMR · MS sourced · CC 1 · no voice call: CSBK 2"
    assert out["lines"][1].startswith("Bursts 2 in 60 ms frames, 49 % on air (CSBK 2)")
    assert out["voice"] is None and len(out["lines"]) == 2


def test_a_continuous_key_up_has_30_ms_frames_and_no_on_air_share():
    out = lines_for({"dmr_continuous": True, "dmr_burst_period_ms": 30.0, "dmr_on_air_share": 1.0})
    assert out["lines"][1].startswith("Bursts 25 of ~25 in 30 ms frames (LC header 3")


def test_no_dmr_is_one_plain_line_and_no_ber():
    out = run('console.log(JSON.stringify(model.dmrLines({ mode: "4fsk", dmr_sync_found: false })));')
    assert out == {"found": False, "lines": ["No DMR sync."], "ber": None, "voice": None}


def test_a_ber_with_no_bits_is_left_out():
    assert lines_for({"ber_est": None, "ber_bits": 0})["ber"] is None


def test_dmr_text_is_for_the_decode_cell():
    texts = run(
        """console.log(JSON.stringify([
  model.dmrText(SILENT),
  model.dmrText({ ...SILENT, dmr_call: "private", dmr_src: 2351234, dmr_dst: 2357910, dmr_colour_code: 3 }),
  model.dmrText({ ...SILENT, dmr_call: null, dmr_colour_code: null }),
  model.dmrText({ dmr_sync_found: false }),
  model.dmrText(null),
]));"""
    )
    assert texts == ["DMR 2357910 → TG 9 · CC 1", "DMR 2351234 → 2357910 · CC 3", "DMR", None, None]


def test_the_mode_chip_the_carrier_line_and_the_eyes_note_follow_dmr():
    out = run(
        """console.log(JSON.stringify({
  chip: model.protocolText(SILENT),
  continuous: model.protocolText({ ...SILENT, dmr_continuous: true }),
  m17: model.protocolText({ protocol: "m17" }),
  carrier: model.carrierText({ ...SILENT, symbol_rate_hz: 4799.998, symbols: 11352, dmr_bursts: 86, analysed_s: 5.9 }),
  notes: model.otherNotes({ values: SILENT, notes: [model.dmrEyesLine(SILENT), "BER covers only 1656 bits, so the rate is coarse."] }),
  eyes: model.dmrEyesLine(SILENT),
  eyesContinuous: model.dmrEyesLine({ dmr_continuous: true }),
  units: model.DMR_UNITS_HELP,
}));"""
    )
    assert out["chip"] == "DMR bursts" and out["continuous"] == "DMR" and out["m17"] == "M17"
    assert out["carrier"] == (
        "symbol clock 4799.998 Hz (from the SYNC train) · carrier 28 Hz · 11,352 symbols over 86 bursts · 5.9 s analysed"
    )
    assert out["notes"] == ["BER covers only 1656 bits, so the rate is coarse."]
    assert "gaps between bursts" in out["eyes"] and "gaps" not in out["eyesContinuous"]
    assert "±1944 / ±648" in out["units"] and "α 0.2" in out["units"]


def test_the_matched_view_follows_the_analyser_and_only_it_is_titled_matched():
    out = run(
        """console.log(JSON.stringify({
  dmr: model.matchedView(SILENT), m17: model.matchedView({ matched_view: "rrc0.5" }), none: model.matchedView({}),
  titles: ["raw", "rrc0.5", "rrc0.2"].map((n) => model.viewTitle(n, SILENT)),
  m17Titles: ["raw", "rrc0.5", "rrc0.2"].map((n) => model.viewTitle(n, {})),
  label: model.eyeLabel({ values: SILENT, table: null }, "rrc0.5"),
}));"""
    )
    assert (out["dmr"], out["m17"], out["none"]) == ("rrc0.2", "rrc0.5", "rrc0.5")
    assert out["titles"] == ["Raw", "RRC α 0.5", "RRC α 0.2 (matched)"]
    assert out["m17Titles"] == ["Raw", "RRC α 0.5 (matched)", "RRC α 0.2"]
    assert out["label"].startswith("RRC alpha 0.5 eye")


def test_a_closed_dmr_eye_is_not_called_protocol_less():
    out = run(
        """console.log(JSON.stringify([
  model.noNominalText({ ...SILENT, mode: "4fsk", decisions_reliable: false, nominal_outer_hz: 1944, nominal_inner_hz: 648 }),
  model.noNominalText({ mode: "4fsk", protocol: null }),
  model.noNominalText({ ...SILENT, mode: "4fsk", decisions_reliable: false, protocol: "m17", nominal_outer_hz: 2400, nominal_inner_hz: 800 }),
]));"""
    )
    assert out == [
        "Levels unreliable (closed eye), so not compared with DMR nominal ±1944 / ±648 Hz.",
        "No protocol, so no nominal levels to compare with.",
        "Levels unreliable (closed eye), so not compared with M17 nominal ±2400 / ±800 Hz.",
    ]
