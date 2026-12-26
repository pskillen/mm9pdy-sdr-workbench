"""The dPMR card's words (pure, no DOM), under Node: the colour code and IDs, the frames, the eye, the receive filter
line and the BER line, the results list's decode cell, the colour-by source and the voice player's label."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

CLEAN = {
    "outer_hz": 1051.3,
    "inner_hz": 351.1,
    "eye_open": 0.924,
    "outer_vs_nominal_pct": 0.1,
    "nominal_outer_hz": 1050.0,
    "nominal_inner_hz": 350.0,
    "dpmr_frames": 24,
    "dpmr_frames_expected": 24,
    "dpmr_cch_ok": 24,
    "dpmr_cch_failed": 0,
    "dpmr_header_ok": 2,
    "dpmr_end_ok": 2,
    "dpmr_colour_code": "577577",
    "dpmr_colour_number": 1,
    "dpmr_colour_group": "A",
    "dpmr_colour_codes_seen": 1,
    "dpmr_called": "Common ID 1",
    "dpmr_called_id": "0x01FFFF",
    "dpmr_own": "Common ID 1",
    "dpmr_own_id": "0x01FFFF",
    "dpmr_addressing": "isf",
    "dpmr_ids_from": "header",
    "dpmr_mode": "voice",
    "dpmr_format": "peer-to-peer",
    "dpmr_version": 0,
    "dpmr_emergency": False,
    "dpmr_shaping": "spec",
    "dpmr_standard_read": True,
    "plain_rrc_frames": 24,
    "plain_rrc_ber_errors": 0,
    "plain_rrc_ber_bits": 2712,
    "ber_est": 0.0,
    "ber_errors": 0,
    "ber_bits": 2712,
    "ber_frames": 24,
    "dpmr_voice_frames": 96,
}


def run(expression: str):
    script = f"""
import * as dpmr from "{WEB / "dpmr-model.js"}";
import * as decode from "{WEB / "decode-model.js"}";
import * as colour from "{WEB / "keyup-colour.js"}";
import * as mode from "{WEB / "mode-card-model.js"}";
import {{ inspectorAudio }} from "{WEB / "inspector-audio.js"}";
const CLEAN = {json.dumps(CLEAN)};
console.log(JSON.stringify({expression}));
"""
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def with_changes(changes: dict, drop=()) -> str:
    return (
        f"dpmr.dpmrLines(Object.fromEntries(Object.entries({{ ...CLEAN, ...{json.dumps(changes)} }})"
        f".filter(([key]) => !{json.dumps(list(drop))}.includes(key))))"
    )


def test_a_clean_call_reads_its_colour_code_ids_frames_and_ber():
    out = run("dpmr.dpmrLines(CLEAN)")
    assert out["lines"][0] == (
        "dPMR · colour code 1 (577577, group A) · voice, peer-to-peer"
        " · to Common ID 1 (0x01FFFF) from Common ID 1 (0x01FFFF)"
    )
    assert out["lines"][1] == (
        "Frames 24 · control channel 24/24 passed · header 2/2 passed · end 2/2 passed · IDs from the header"
    )
    assert out["lines"][2].startswith("Eye: outer ±1051 Hz, inner ±351 Hz (1050 / 350 nominal), outer +0.1 %")
    assert out["lines"][3] == (
        "Signalling errors 0.00 % through the standard filter, 0.00 % through plain RRC"
        " · the pulse matches the standard"
    )
    assert out["ber"].startswith("FEC BER ≈ 0.00 % (0 of 2,712 bits, 24 frames), read through the standard filter.")
    assert out["voice"] == run("dpmr.DPMR_VOICE")  # voice frames and no decoder set: point at the guide


def test_the_card_puts_the_standard_filters_errors_beside_plain_rrcs_and_says_off_standard():
    plain = {
        "dpmr_shaping": "plain_rrc",
        "ber_est": 0.00553,
        "ber_errors": 15,
        "plain_rrc_outer_hz": 991.3,
        "plain_rrc_inner_hz": 335.0,
        "plain_rrc_eye_snr_db": 17.0,
        "plain_rrc_eye_open": 0.678,
    }
    out = run(with_changes(plain))
    assert out["lines"][3] == (
        "Signalling errors 0.55 % through the standard filter, 0.00 % through plain RRC"
        " · this transmitter looks off standard (plain RRC pulse)"
        " · plain RRC view ±991 / ±335 Hz, 17.0 dB, open 0.68"
    )
    assert out["ber"].startswith("FEC BER ≈ 0.55 % (15 of 2,712 bits, 24 frames), read through the standard filter.")
    fewer = run(with_changes({**plain, "dpmr_frames": 20, "dpmr_frames_expected": 24}))
    assert "frames 20 standard, 24 plain RRC" in fewer["lines"][3]
    unsure = run(with_changes({"dpmr_shaping": None, "plain_rrc_eye_open": 0.5}))
    assert unsure["lines"][3].endswith("· pulse shape uncertain")
    bare = run(
        with_changes({}, drop=("dpmr_shaping", "plain_rrc_frames", "plain_rrc_ber_errors", "plain_rrc_ber_bits"))
    )
    assert len(bare["lines"]) == 3


def test_a_key_up_only_plain_rrc_can_read_is_named_and_labelled():
    values = {
        "sync": True,
        "dpmr_standard_read": False,
        "dpmr_frames": 0,
        "dpmr_frames_expected": 0,
        "dpmr_cch_ok": 0,
        "plain_rrc_frames": 24,
        "plain_rrc_colour_code": "577577",
        "plain_rrc_called_id": "0x01FFFF",
        "plain_rrc_own_id": "0x01FFFF",
        "plain_rrc_ber_errors": 0,
        "plain_rrc_ber_bits": 2712,
        "dpmr_shaping": "plain_rrc",
        "outer_hz": 1300.0,
        "inner_hz": 500.0,
        "eye_open": 0.02,
    }
    out = run(f"dpmr.dpmrLines({json.dumps(values)})")
    assert out["lines"][0] == "dPMR · not readable through the standard receive filter"
    assert out["lines"][1] == (
        "Frames 0 through the standard filter · plain RRC found 24 frames (comparison only)"
        " · colour code 577577 through plain RRC · to 0x01FFFF from 0x01FFFF through plain RRC"
    )
    assert out["lines"][2].startswith("No IDs, no error estimate and no voice")
    assert out["ber"] is None and out["voice"] is None
    row = run(f"decode.rowDecodeText({{decode_mode: {{mode: 'dpmr', values: {json.dumps(values)}}}}})")
    assert row == "dPMR · not readable through the standard receive filter"


def test_an_id_that_was_not_read_is_never_shown_as_read():
    half = run(with_changes({"dpmr_ids_from": "cch"}, drop=("dpmr_called", "dpmr_called_id")))
    assert half["lines"][0].endswith("to ID not read from Common ID 1 (0x01FFFF)")
    assert half["lines"][1].endswith("IDs from the control channel")
    nothing = run(
        with_changes(
            {"dpmr_header_ok": 0, "dpmr_end_ok": 0},
            drop=("dpmr_called", "dpmr_called_id", "dpmr_own", "dpmr_own_id", "dpmr_colour_code", "dpmr_ids_from"),
        )
    )
    assert nothing["lines"][0] == "dPMR · colour code not read · voice, peer-to-peer · no ID read"
    assert nothing["lines"][1] == "Frames 24 · control channel 24/24 passed · no header read · no end frame read"
    dialled = run(with_changes({"dpmr_called": "1234567", "dpmr_called_id": "0x1B91FD", "dpmr_colour_group": "B"}))
    assert "to 1234567 (0x1B91FD) from Common ID 1 (0x01FFFF)" in dialled["lines"][0]


def test_lost_frames_failed_checks_and_other_colour_codes_show():
    out = run(with_changes({"dpmr_frames": 20, "dpmr_cch_ok": 17, "dpmr_cch_failed": 3, "dpmr_colour_codes_seen": 2}))
    assert out["lines"][1].startswith("Frames 20 of 24 · control channel 17/20 passed")
    assert out["lines"][2] == "2 different colour codes were each read more than once in this key-up."
    assert "lower bound" not in out["ber"]
    bound = run(with_changes({"dpmr_cch_ok": 23, "dpmr_cch_failed": 1, "dpmr_cch_excluded": 1}))
    assert bound["ber"].endswith("A lower bound: 1 block failed the CRC and is outside it.")


def test_an_edge_of_the_call_that_was_not_read_is_said_and_the_count_is_a_minimum():
    """Without the header or the end frame nothing says how many frames were lost there: never "24 of 24"."""
    whole = run(with_changes({"dpmr_start_known": True, "dpmr_end_known": True}))
    assert whole["lines"][1].startswith("Frames 24 · control channel")
    late = run(with_changes({"dpmr_header_ok": 0, "dpmr_start_known": False, "dpmr_end_known": True}))
    assert late["lines"][1].startswith("Frames 24 of at least 24 (start of the call not known) · control channel")
    cut = run(with_changes({"dpmr_frames": 20, "dpmr_start_known": False, "dpmr_end_known": False}))
    assert cut["lines"][1].startswith("Frames 20 of at least 24 (start and end of the call not known) · ")
    lost = run(
        with_changes({"dpmr_frames": 20, "dpmr_frames_expected": 40, "dpmr_start_known": True, "dpmr_end_known": True})
    )
    assert lost["lines"][1].startswith("Frames 20 of 40 · control channel")


def test_a_call_that_is_not_standard_content_or_carries_data_has_no_decoder_hint():
    odd = run(with_changes({"dpmr_version": 3, "voice_decoded": False}))
    assert odd["lines"][2] == "Not marked as standard content (version 3): the voice is not handed to the decoder."
    assert odd["voice"] is None
    data = run(with_changes({"dpmr_mode": "data type 1"}, drop=("dpmr_voice_frames",)))
    assert "data type 1, peer-to-peer" in data["lines"][0] and data["voice"] is None
    assert run(with_changes({"voice_decoded": True}))["voice"] is None
    assert run(with_changes({"dpmr_emergency": True}))["lines"][0].endswith("· emergency priority")


def test_a_closed_eye_is_marked_and_has_no_percentage():
    out = run(with_changes({"decisions_reliable": False, "decisions_reason": "too closed"}))
    assert out["lines"][2].startswith("Eye (levels unreliable, closed eye): outer ±1051 Hz")
    assert "%" not in out["lines"][2]


def test_the_mode_card_spec_and_the_eye_label():
    spec = run("dpmr.DPMR_MODE")
    assert (spec["id"], spec["name"], spec["matched"], spec["voiceAnalyser"]) == ("dpmr", "dPMR", "dpmr", "dpmr")
    assert [view["name"] for view in spec["views"]] == ["raw", "dpmr"]
    label = run("dpmr.dpmrEyeLabel({ values: {}, table: null }, 'dpmr')")
    assert label == "Matched eye, dPMR receive filter: no figures"


def test_the_list_compare_colour_by_and_player_know_dpmr():
    out = run(
        """({
  name: decode.decodeModeName("dpmr"),
  nosync: decode.rowDecodeText({decode_mode: {mode: "dpmr", sync: false, values: {}}}),
  row: decode.rowDecodeText({decode_mode: {mode: "dpmr", values: CLEAN}}),
  bare: decode.rowDecodeText({decode_mode: {mode: "dpmr", values: {}}}),
  half: decode.rowDecodeText({decode_mode: {mode: "dpmr", values: {dpmr_colour_number: 48, dpmr_own: "0123460"}}}),
  diagnostic: decode.noFrameSync({name: "dpmr", status: "ok", values: {sync: false}}),
  nxdn: decode.rowDecodeText({decode_mode: {mode: "nxdn", values: {}}}),
  source: colour.colourKey({n: 1, decode_mode: {mode: "dpmr", values: CLEAN}}, "source"),
  unread: colour.colourKey({n: 1, decode_mode: {mode: "dpmr", values: {}}}, "source"),
  voice: inspectorAudio(
    {dpmr: {status: "ok", values: {voice_file: "dpmr/k01-voice.wav", voice_t0_s: 1.2, voice_s: 1.9}}},
    {t0: 1, decode_mode: {mode: "dpmr"}}, "p/r", 4, 1),
})"""
    )
    assert out["name"] == "dPMR" and out["nosync"] == "dPMR · no frame sync" and out["diagnostic"] is True
    assert out["row"] == "dPMR · CC 1 · voice · to Common ID 1 from Common ID 1"
    assert out["bare"] == "dPMR" and out["half"] == "dPMR · CC 48 · to ? from 0123460"
    assert out["nxdn"] == "NXDN"
    assert "Common ID 1" in str(out["source"]) and out["unread"] != out["source"]
    assert out["voice"]["label"] == "dPMR decoded voice" and out["voice"]["digital"] is True
    assert out["voice"]["src"] == "api/runs/p/r/revs/4/voice/1.wav?analyser=dpmr"
    assert out["voice"]["start"] == 1.2


def test_compare_puts_a_dpmr_keyup_in_the_standard_rows_and_never_against_plain_rrc():
    """A dPMR result's eye figures are read through the standard receive filter. Beside a generic 2400 Bd eye they
    belong in the "(standard)" rows; the generic side's plain RRC figures have nothing of dPMR's to be compared with."""
    script = f"""
import * as model from "{WEB / "eye-model.js"}";
const generic = {{ mode: "4fsk", baud: 2400, protocol: "nxdn48", matched_view: "rrc0.2", outer_hz: 991.4, inner_hz: 330.8, ratio: 0.334, eye_open: 0.664, eye_snr_db: 16.7,
  shaped_outer_hz: 1157.8, shaped_inner_hz: 399.0, shaped_ratio: 0.345, shaped_eye_open: 0.179, shaped_eye_snr_db: 8.9, decisions_reliable: true, shaped_decisions_reliable: true }};
const dpmr = {{ mode: "4fsk", eye_mode: "dpmr", outer_hz: 1169.8, inner_hz: 402.0, ratio: 0.344, eye_open: 0.155, eye_snr_db: 8.4, decisions_reliable: true }};
const m17 = {{ mode: "4fsk", outer_hz: 2401.9, inner_hz: 802.6, ratio: 0.334, eye_open: 0.978, eye_snr_db: 40.2 }};
const rows = (a, b) => Object.fromEntries(model.eyeMetrics(a, b).map((row) => [row.label, [row.a, row.b, row.delta]]));
console.log(JSON.stringify({{ mixed: rows(generic, dpmr), pair: Object.keys(rows(dpmr, dpmr)), other: rows(dpmr, m17) }}));
"""
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    result = json.loads(out.stdout)
    mixed = result["mixed"]
    assert mixed["Outer (standard)"][:2] == [1157.8, 1169.8] and mixed["Outer (standard)"][2] == pytest.approx(12.0)
    assert mixed["Eye opening (standard)"][:2] == [0.179, 0.155]
    assert mixed["Outer (plain RRC)"] == [991.4, None, None] and mixed["Eye opening (plain RRC)"] == [0.664, None, None]
    assert not any("matched" in label for label in mixed)  # no row mixes the two filters
    # Two dPMR key-ups, or dPMR beside another mode, compare as before: each side's own matched filter.
    assert result["pair"][:5] == ["Outer (matched)", "Inner (matched)", "Ratio", "Eye opening", "Eye SNR"]
    assert result["other"]["Outer (matched)"][:2] == [1169.8, 2401.9]
