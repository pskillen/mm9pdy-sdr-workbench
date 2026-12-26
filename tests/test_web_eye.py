"""The pure parts of the eye card (no DOM) run under Node, when it is installed."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

SAMPLE = {
    "values": {
        "mode": "4fsk",
        "symbol_rate_hz": 4799.99,
        "carrier_offset_hz": -114.0,
        "symbols": 9735,
        "analysed_s": 2.03,
        "outer_hz": 2401.9,
        "inner_hz": 802.6,
        "ratio": 0.3342,
        "eye_snr_db": 40.2,
        "eye_open": 0.978,
        "eye_open_raw": 0.341,
        "protocol": "m17",
        "nominal_outer_hz": 2400.0,
        "nominal_inner_hz": 800.0,
        "outer_vs_nominal_pct": 0.1,
        "inner_vs_nominal_pct": 0.3,
        "m17_sync_found": True,
        "m17_frames": 50,
        "m17_lsf_frames": 1,
        "m17_stream_frames": 48,
        "m17_packet_frames": 0,
        "m17_eot": True,
        "m17_frames_expected": 51,
        "m17_src": "MM9PDY",
        "m17_dst": "@ALL",
        "m17_lsf_crc_ok": True,
        "m17_type_hex": "0005",
        "m17_lich_src": "MM9PDY",
        "m17_lich_dst": "@ALL",
        "ber_est": 0.0,
        "ber_bits": 13424,
        "ber_frames": 49,
        "h_gain_hz_per_outer_1k": 2402.9,
        "h_db_35hz": -0.01,
        "h_db_300hz": 0.0,
        "h_db_2400hz": 0.01,
        "h_db_3000hz": 0.09,
    },
    "table": {
        "columns": [
            "view",
            "outer_hz",
            "inner_hz",
            "ratio",
            "eye_snr_db",
            "eye_open",
            "level_m3_hz",
            "level_m1_hz",
            "level_p1_hz",
            "level_p3_hz",
            "phase",
        ],
        "rows": [
            ["raw", 2576.4, 864.9, 0.3357, 8.9, 0.341, -2571.2, -870.1, 859.6, 2581.7, 37],
            ["rrc0.5", 2401.9, 802.6, 0.3342, 40.2, 0.978, -2401.8, -802.7, 802.5, 2401.9, 31],
            ["rrc0.2", 2363.4, 791.4, 0.3349, 23.6, 0.836, -2361.2, -793.7, 789.2, 2365.6, 31],
        ],
    },
    "notes": [
        (
            "H(f) is measured against ideal M17 RRC: a transmitter that shapes its symbols differently shows that "
            "shaping here as response."
        ),
        "BER covers 49 of 51 frames; the true rate is higher.",
    ],
}


def run_module(source: str):
    script = f"""
import {{ densityToRgba, kilo }} from "{WEB / "plots/density.js"}";
import {{ niceTicks, logTicks }} from "{WEB / "plots/xy.js"}";
import * as model from "{WEB / "eye-model.js"}";
import {{ metricRows }} from "{WEB / "compare-model.js"}";
const SAMPLE = {json.dumps(SAMPLE)};
{source}
"""
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_density_maps_zero_to_the_floor_and_the_maximum_to_the_peak_with_log_scaling():
    result = run_module("""
const palette = Uint32Array.from({ length: 256 }, (_, i) => i);
const { width, height, pixels } = densityToRgba([[0, 1, 10], [100, 1000, 7]], palette);
console.log(JSON.stringify({ width, height, pixels: Array.from(pixels) }));
""")
    assert (result["width"], result["height"]) == (3, 2)
    top, bottom = result["pixels"][:3], result["pixels"][3:]  # the highest y (last row of counts) draws first
    assert top[1] == 255  # the maximum is the peak colour
    assert bottom[0] == 0  # a zero count is the floor colour
    # log1p order: 1 < 7 < 10 < 100 < 1000, and 1 of 1000 is far above 1/1000 of the range.
    assert bottom[1] < top[2] < bottom[2] < top[0] < top[1]
    assert bottom[1] > 255 * 0.001 * 50


def test_density_is_monotone_in_the_count():
    levels = run_module("""
const palette = Uint32Array.from({ length: 256 }, (_, i) => i);
const counts = [[0, 1, 2, 5, 20, 100, 1000, 100000]];
console.log(JSON.stringify(Array.from(densityToRgba(counts, palette).pixels)));
""")
    assert levels == sorted(levels) and levels[0] == 0 and levels[-1] == 255 and len(set(levels)) == len(levels)


def test_an_all_zero_density_is_all_floor():
    assert run_module("""
const palette = Uint32Array.from({ length: 256 }, (_, i) => i + 7);
console.log(JSON.stringify(Array.from(densityToRgba([[0, 0], [0, 0]], palette).pixels)));
""") == [7, 7, 7, 7]


def test_ticks_for_a_frequency_response_axis_and_a_symbol_axis():
    result = run_module("""
console.log(JSON.stringify({
  log: logTicks(10, 4000),
  db: niceTicks(-20, 6, 4),
  hz: niceTicks(-3500, 3500, 7),
  one: niceTicks(5, 5),
}));
""")
    assert result["log"] == [10, 20, 50, 100, 200, 500, 1000, 2000]
    assert result["db"][0] == -20 and result["db"][-1] <= 6 and 0 in result["db"]
    assert result["hz"] == [-3000, -2000, -1000, 0, 1000, 2000, 3000]
    assert result["one"] == [5]


def test_the_list_text_for_a_4fsk_a_preamble_and_a_missing_eye():
    result = run_module("""
const four = { mode: "4fsk", outer_hz: 2401.9, inner_hz: 802.6, eye_open: 0.978 };
const pre = { mode: "preamble", preamble_raw_peak_hz: 3489.5, preamble_raw_rms_hz: 2407.6, preamble_matched_hz: 2412.2 };
console.log(JSON.stringify([model.eyeFiguresText(four), model.eyeFiguresText(pre), model.eyeFiguresText(null),
  model.preambleTitle(pre), model.preambleTitle(four)]));
""")
    assert result == [
        "±2402 / ±803 · 0.98",
        "pre 2412",
        "—",
        "Preamble: raw peak 3490, RMS 2408, matched 2412 Hz",
        "",
    ]


def test_the_m17_text_for_the_decode_cell():
    result = run_module("""
console.log(JSON.stringify([
  model.m17Text({ m17_sync_found: true, m17_src: "MM9PDY", m17_dst: "@ALL", m17_lsf_crc_ok: true }),
  model.m17Text({ m17_sync_found: true, m17_src: "MM9PDY", m17_dst: "ECHO", m17_lsf_crc_ok: false }),
  model.m17Text({ m17_sync_found: false }),
  model.m17Text(null),
]));
""")
    assert result == ["M17 MM9PDY → @ALL · LSF ok", "M17 MM9PDY → ECHO · LSF CRC fail", None, None]


def test_the_t5_rule_is_worded_as_the_docs_have_it():
    text = run_module("console.log(JSON.stringify(model.t5Text({})));")
    for part in ("RMS", "Matched", "3.4 kHz", "√2 × 2400", "not 40 % high", "steady 2400 Hz tone"):
        assert part in text


def test_figure_rows_from_a_sample_result():
    result = run_module("console.log(JSON.stringify(model.figureRows(SAMPLE)));")
    assert [view["short"] for view in result["views"]] == ["Raw", "α 0.5", "α 0.2"]
    rows = {row["key"]: row["cells"] for row in result["rows"]}
    assert rows["outer_hz"] == ["2576", "2402", "2363"]
    assert rows["inner_hz"] == ["865", "803", "791"]
    assert rows["ratio"] == ["0.336", "0.334", "0.335"]
    assert rows["eye_snr_db"] == ["8.9", "40.2", "23.6"]
    assert rows["eye_open"] == ["0.34", "0.98", "0.84"]


def test_the_texts_the_card_builds_from_the_values():
    result = run_module("""
const v = SAMPLE.values;
console.log(JSON.stringify({
  headline: model.headline(v), vs: model.vsNominalText(v), carrier: model.carrierText(v),
  response: model.responseText(v), m17: model.m17Lines(v), nominal: model.nominalLevels(v),
  caption: model.eyeCaption(SAMPLE, "raw"), label: model.eyeLabel(SAMPLE, "rrc0.5"),
  fitted: model.fittedLevels(SAMPLE, "rrc0.5"), notes: model.otherNotes(SAMPLE), caveat: model.caveat(SAMPLE),
}));
""")
    assert result["headline"] == "±2402 / ±803 Hz · ratio 0.334 · open 0.98"
    assert result["vs"] == "vs M17 nominal ±2400 / ±800: +0.1 % / +0.3 %"
    assert result["carrier"] == "4800.0 Bd · carrier −114 Hz · 9735 symbols · 2.0 s analysed"
    assert result["response"].startswith("Gain at 1 kHz: 2403 Hz per outer symbol · 35 Hz 0.0 dB")
    assert result["m17"]["lines"][0] == "M17 · MM9PDY → @ALL · LSF CRC ok · type 0005"
    assert result["m17"]["lines"][1] == "Frames 50 · ~51 elapsed slots including any preamble (LSF 1, stream 48, EOT)"
    assert result["m17"]["lines"][2] == "LICH: MM9PDY → @ALL"
    assert result["m17"]["ber"].startswith("Pre-FEC BER ≈ 0.00 % (0 of 13,424 bits, 49 frames")
    assert result["nominal"] == [2400.0, 800.0]
    assert result["caption"] == "open 0.34 · 8.9 dB"
    assert result["label"] == "Matched eye, RRC alpha 0.5: open 0.98, levels ±2402 and ±803 Hz"
    assert result["fitted"] == [-2401.8, -802.7, 802.5, 2401.9]
    assert result["notes"] == ["BER covers 49 of 51 frames; the true rate is higher."]
    assert result["caveat"].startswith("H(f) is measured against ideal M17 RRC")


def test_a_2400_bd_result_reads_as_nxdn48_dpmr_with_its_own_units_and_an_h_of_f_that_stops_at_1_5_khz():
    result = run_module("""
const v = {
  mode: "4fsk", baud: 2400, symbol_rate_hz: 2399.8, carrier_offset_hz: 12.0, symbols: 5000, analysed_s: 2.1,
  outer_hz: 1046.0, inner_hz: 349.2, ratio: 0.3338, eye_snr_db: 21.0, eye_open: 0.8, matched_view: "rrc0.2",
  protocol: "nxdn48", nominal_outer_hz: 1050.0, nominal_inner_hz: 350.0, outer_vs_nominal_pct: -0.4,
  inner_vs_nominal_pct: -0.2, decisions_reliable: true, h_gain_hz_per_outer_1k: 1051.0, h_db_35hz: -0.1,
  h_db_300hz: 0.2,
};
const quiet = { ...v, symbol_rate_hz: undefined, baud: 4800, protocol: undefined };
console.log(JSON.stringify({
  mode: model.modeText(v), protocol: model.protocolText(v), carrier: model.carrierText(v), vs: model.vsNominalText(v),
  matched: model.matchedView(v), title: model.viewTitle("rrc0.2", v), response: model.responseText(v),
  units: model.NXDN48_UNITS_HELP, noNominal: model.noNominalText({ ...v, decisions_reliable: false }),
  legacy: model.modeText({ symbol_rate_hz: 4799.9 }), at4800: model.modeText(quiet), response4800: model.responseText(quiet),
}));
""")
    assert result["mode"] == "4FSK 2400 Bd" and result["protocol"] == "NXDN48/dPMR"
    assert result["carrier"] == "2399.8 Bd · carrier 12 Hz · 5000 symbols · 2.1 s analysed"
    assert result["vs"] == "vs NXDN48/dPMR nominal ±1050 / ±350: −0.4 % / −0.2 %"
    # A 2400 Bd result without standard-view figures keeps its plain headline; no view is called "matched" there.
    assert result["matched"] == "rrc0.2" and result["title"] == "Plain RRC α 0.2"
    assert result["response"] == "Gain at 1 kHz: 1051 Hz per outer symbol · 35 Hz -0.1 dB · 300 Hz 0.2 dB".replace(
        "-0.1", "−0.1"
    )
    assert "±1050 / ±350 Hz" in result["units"]
    assert result["noNominal"].startswith("Levels unreliable (closed eye), so not compared with NXDN48/dPMR nominal")
    assert result["legacy"] == "4FSK 4800 Bd" and result["at4800"] == "4FSK 4800 Bd"
    assert "2.4 kHz" in result["response4800"] and "3 kHz" in result["response4800"]


def test_no_sync_reads_plainly():
    result = run_module("""
console.log(JSON.stringify(model.m17Lines({ m17_sync_found: false })));
""")
    assert result == {"found": False, "lines": ["No M17 sync."], "ber": None, "old": None}


def test_compare_eye_rows_with_one_side_missing_and_for_a_voice_pair():
    result = run_module("""
const ideal = { mode: "4fsk", outer_hz: 2401.9, inner_hz: 802.6, ratio: 0.334, eye_open: 0.978, eye_snr_db: 40.2, ber_est: 0.0 };
const lossy = { mode: "4fsk", outer_hz: 2274.1, inner_hz: 740.7, ratio: 0.326, eye_open: 0.251, eye_snr_db: 12.0, ber_est: 0.0098 };
const row = (eye) => ({ n: 1, length_s: 1, values: { level_db: -30 }, eye });
const both = model.eyeMetrics(ideal, lossy);
const missing = model.eyeMetrics(ideal, null);
const pair = metricRows(row(ideal), row(lossy)).map((m) => m.key);
const voice = metricRows(row(null), row(null)).map((m) => m.key);
const pre = model.eyeMetrics({ mode: "preamble", preamble_raw_rms_hz: 2407.6, preamble_matched_hz: 2412.2 }, null);
console.log(JSON.stringify({ both, missing, pair, voice, pre }));
""")
    opening = next(row for row in result["both"] if row["key"] == "eye_open")
    assert opening["delta"] == pytest.approx(0.251 - 0.978)
    ber = next(row for row in result["both"] if row["key"] == "ber_est")
    assert ber["unit"] == "%" and ber["b"] == pytest.approx(0.98)
    assert [row["key"] for row in result["missing"]][:2] == ["eye_outer_hz", "eye_inner_hz"]
    assert all(row["b"] is None and row["delta"] is None for row in result["missing"])
    assert "eye_open" in result["pair"] and "eye_ratio" in result["pair"]
    assert result["voice"] == [
        "level_db",
        "snr_db",
        "offset_hz",
        "peak_dev_hz",
        "rms_dev_audio_hz",
        "length_s",
        "clip_pct",
    ]
    assert [row["key"] for row in result["pre"]] == ["preamble_raw_rms_hz", "preamble_matched_hz"]


def test_a_closed_eye_is_named_unreliable_in_the_card_and_the_list():
    result = run_module("""
const v = { ...SAMPLE.values, decisions_reliable: false, decisions_reason: "The eye is too closed to trust the symbol decisions: its SNR is 3.0 dB." };
const closed = { ...SAMPLE, values: v, notes: [...SAMPLE.notes, v.decisions_reason] };
console.log(JSON.stringify({
  flag: [model.unreliable(v), model.unreliable(SAMPLE.values), model.unreliable({ ...v, mode: "preamble" })],
  reason: model.unreliableReason(closed), none: model.unreliableReason(SAMPLE),
  headline: model.headline(v), vs: model.vsNominalText(v), response: model.responseText(v),
  notes: model.otherNotes(closed), note: model.eyeClosedNote({ ...v }), ok: model.eyeClosedNote(SAMPLE.values),
}));
""")
    assert result["flag"] == [True, False, False]
    assert result["reason"].startswith("The eye is too closed") and result["none"] is None
    assert result["headline"].startswith("Levels unreliable (closed eye): ±2402 / ±803 Hz")
    assert result["vs"] is None
    assert result["response"].startswith("H(f) is not a measurement here")
    assert result["notes"] == ["BER covers 49 of 51 frames; the true rate is higher."]  # the reason is shown once
    assert result["note"] == "closed eye, unreliable" and result["ok"] == ""


def test_a_closed_eye_canvas_label_and_compare_rows_say_unreliable():
    result = run_module("""
const v = { ...SAMPLE.values, decisions_reliable: false };
const closed = { ...SAMPLE, values: v };
const ideal = { mode: "4fsk", outer_hz: 2401.9, inner_hz: 802.6, ratio: 0.334, eye_open: 0.978, eye_snr_db: 40.2, ber_est: 0.0, decisions_reliable: true };
const rows = model.eyeMetrics(ideal, { ...ideal, decisions_reliable: false }).map((r) => r.label);
const same = model.eyeMetrics(ideal, ideal).map((r) => r.label);
console.log(JSON.stringify({ label: model.eyeLabel(closed, "rrc0.5"), ok: model.eyeLabel(SAMPLE, "rrc0.5"), rows, same }));
""")
    assert result["label"] == "Matched eye, RRC alpha 0.5: open 0.98, levels not trusted (closed eye)"
    assert result["ok"].endswith("levels ±2402 and ±803 Hz")
    assert result["rows"][:4] == [
        "Outer (matched) (unreliable)",
        "Inner (matched) (unreliable)",
        "Ratio (unreliable)",
        "Eye opening",
    ]
    assert result["same"][:3] == ["Outer (matched)", "Inner (matched)", "Ratio"]


def test_a_skipped_keyup_reads_in_plain_words():
    result = run_module("""
console.log(JSON.stringify([model.skipText("too short (0.12 s)"), model.skipText("no 4800 Bd symbol clock (strongest line 1200 Hz)")]));
""")
    assert result == ["Too short (0.12 s)", "No 4800 Bd symbol clock (strongest line 1200 Hz)"]


VOICE = {
    "voice_decoded": True,
    "voice_reason": None,
    "voice_codec": 3200,
    "voice_s": 3.12,
    "voice_frames": 74,
    "voice_frames_missing": 4,
    "voice_rms_dbfs": -19.2,
    "voice_low_share": 0.123,
    "c2_energy_median": 22.0,
    "voice_silent": False,
    "voice_quiet": False,
    "voice_bass_heavy": False,
    "voice_file": "fsk4/k01-voice.wav",
    "voice_mp3_file": "fsk4/k01-voice.mp3",
}


def voice_row(values: dict, notes: list[str] | None = None):
    return run_module(f"""
console.log(JSON.stringify(model.voiceRow({json.dumps(values)}, {json.dumps(notes or [])})));
""")


def test_a_decoded_voice_row_reads_the_level_line_and_the_missing_frames():
    row = voice_row(VOICE, ["4 of 78 voice frames were missing: they are silent in the decoded audio."])
    assert row["line"] == "Codec 2 3200 · −19.2 dBFS · 12 % under 300 Hz · energy 22"
    assert row["missing"] == "4 of 78 frames missing: silent in the audio."
    assert (row["wav"], row["mp3"], row["mp3Why"], row["badges"], row["hint"]) == (True, True, None, [], None)
    assert row["seconds"] == 3.12


def test_the_three_voice_badges_are_warnings_and_the_hint_comes_from_the_notes():
    flags = {
        "voice_quiet": True,
        "voice_bass_heavy": True,
        "voice_rms_dbfs": -38.9,
        "voice_low_share": 0.95,
        "c2_energy_median": 8,
    }
    hint = "Quiet and mostly bass, with the first LSP at its minimum in 98 % of frames: the microphone signal likely sits on a DC offset."
    row = voice_row({**VOICE, **flags, "voice_frames_missing": 0}, [hint])
    assert [b["text"] for b in row["badges"]] == ["quiet voice", "bass-heavy voice"]
    assert all("warning, not a verdict" in b["title"] for b in row["badges"])
    assert row["hint"] == hint and row["missing"] is None
    mute = {"voice_silent": True, "voice_rms_dbfs": None, "voice_low_share": None, "c2_energy_median": None}
    silent = voice_row({**VOICE, **mute})
    assert silent["line"] == "Codec 2 3200 · no speech above −55 dBFS"
    assert [b["text"] for b in silent["badges"]] == ["silent voice"]


def test_a_1600_voice_has_no_energy_and_a_missing_mp3_library_is_said_plainly():
    values = {**VOICE, "voice_codec": 1600, "c2_energy_median": None, "voice_mp3_file": None, "voice_frames_missing": 0}
    row = voice_row(values, ["MP3 not made: the LAME library (libmp3lame) is not installed on the workbench computer."])
    assert row["line"] == "Codec 2 1600 · −19.2 dBFS · 12 % under 300 Hz"
    assert row["mp3"] is False and row["mp3Shown"] is True
    assert row["mp3Why"].startswith("MP3 not made: the LAME library (libmp3lame) is not installed")


def test_the_states_with_no_audio_say_why_and_an_older_revision_has_no_row():
    reason = "Encrypted (AES 128): the voice cannot be decoded without the key."
    assert voice_row({"voice_decoded": False, "voice_reason": reason}) == {"decoded": False, "reason": reason}
    old = {k: v for k, v in VOICE.items() if not k.startswith(("voice_", "c2_"))}
    assert voice_row(old) is None
    no_mp3_key = {k: v for k, v in VOICE.items() if k != "voice_mp3_file"}
    assert voice_row(no_mp3_key)["mp3Shown"] is False  # an analysis from before MP3 downloads: WAV only


def test_voice_notes_leave_the_notes_list_and_the_badges_read_a_summary_row():
    result = run_module("""
const notes = ["4 of 78 voice frames were missing: they are silent in the decoded audio.", "Mostly bass, with the first LSP at its minimum in 98 % of frames: x", "MP3 not made: nope", "The decoded voice covers the first 10 s of the key-up."];
console.log(JSON.stringify({
  kept: model.otherNotes({ values: { voice_decoded: true }, notes }),
  old: model.otherNotes({ values: {}, notes: [notes[0]] }),
  badges: model.voiceBadges({ voice_quiet: true, voice_silent: false }).map((b) => b.key), none: model.voiceBadges(null),
}));
""")
    assert result["kept"] == ["The decoded voice covers the first 10 s of the key-up."]
    assert result["old"] == ["4 of 78 voice frames were missing: they are silent in the decoded audio."]
    assert result["badges"] == ["voice_quiet"] and result["none"] == []


def test_compare_shows_the_voice_rows_only_when_a_side_has_a_voice():
    result = run_module("""
const a = { mode: "4fsk", outer_hz: 2400, voice_rms_dbfs: -19.2, voice_low_share: 0.12, c2_energy_median: 22 };
const b = { mode: "4fsk", outer_hz: 2400, voice_rms_dbfs: -38.9, voice_low_share: 0.95, c2_energy_median: 8 };
const keys = (x, y) => model.eyeMetrics(x, y).map((r) => r.key);
console.log(JSON.stringify({ both: model.eyeMetrics(a, b).filter((r) => r.key.startsWith("voice") || r.key.startsWith("c2")),
  none: keys({ mode: "4fsk", outer_hz: 1 }, { mode: "4fsk", outer_hz: 2 }) }));
""")
    rows = {row["key"]: row for row in result["both"]}
    assert rows["voice_low_share"]["unit"] == "%" and rows["voice_low_share"]["b"] == pytest.approx(95)
    assert rows["voice_rms_dbfs"]["delta"] == pytest.approx(-19.7) and rows["c2_energy_median"]["label"] == "C2 energy"
    assert not [key for key in result["none"] if key.startswith(("voice", "c2"))]


def test_every_voice_note_the_python_can_write_is_classified_by_the_web_card():
    """The card finds the voice notes by their wording (web/eye-model.js voiceNoteKind): feed it every sentence the
    analyser can produce, so rewording one in Python without the JS fails here."""
    import itertools

    from workbench.analysis import voice_hook
    from workbench.dsp import voice
    from workbench.store import mp3

    expected: dict[str, str | None] = {}
    for quiet, bass, pinned, energy, silent in itertools.product(
        (False, True), (False, True), (None, 0.0, 0.9, 1.0), (None, 22.0, 9.0), (False, True)
    ):
        marks = {"voice_silent": silent, "voice_quiet": quiet, "voice_bass_heavy": bass}
        sentence = voice.hint({"c2_lsp1_min_share": pinned, "c2_energy_median": energy}, marks)
        if sentence:
            expected[sentence] = "hint"
    assert len(expected) >= 7  # every rule of the hint, with the three leads of the pinned LSP
    for note in voice_hook.frame_notes(74, 4, 0, False):
        expected[note] = "missing"
    for note in voice_hook.frame_notes(74, 0, 5, True):
        expected[note] = None  # the skipped and cap notes stay in the card's notes
    expected[mp3.MISSING] = "mp3"
    expected["MP3 not made: libmp3lame returned error -1."] = "mp3"
    result = run_module(f"""
const notes = {json.dumps(list(expected))};
console.log(JSON.stringify(notes.map((note) => model.voiceNoteKind(note))));
""")
    assert dict(zip(expected, result, strict=True)) == expected


def test_decode_blocks_follow_the_stored_analyser_and_version():
    assert run_module("""
        const cases = [
          {name: "fsk4", version: "2.0.0", values: SAMPLE.values},
          {name: "dmr"},
          {name: "m17"},
          {name: "fsk4", version: "1.5.0", values: SAMPLE.values},
          {name: "fsk4", version: "1.5.0", values: {protocol: "dmr"}},
          {name: "fsk4", version: "1.0.0"},
        ];
        console.log(JSON.stringify(cases.map(model.eyeDecodeMode)));
    """) == [None, "dmr", "m17", "m17", "dmr", "m17"]


def test_voice_urls_select_the_new_cards_own_files_and_keep_legacy_urls():
    assert run_module(f"""
        const {{voiceUrl}} = await import("{WEB / "results-cache.js"}");
        const run = "project/run";
        console.log(JSON.stringify([
          voiceUrl(run, 2, 1),
          voiceUrl(run, 2, 1, "mp3", true),
          voiceUrl(run, 2, 1, "wav", false, "dmr"),
          voiceUrl(run, 2, 1, "mp3", true, "m17"),
        ]));
    """) == [
        "api/runs/project/run/revs/2/voice/1.wav",
        "api/runs/project/run/revs/2/voice/1.mp3?download=1",
        "api/runs/project/run/revs/2/voice/1.wav?analyser=dmr",
        "api/runs/project/run/revs/2/voice/1.mp3?download=1&analyser=m17",
    ]


def test_density_axis_labels_read_sub_kilohertz_nominals_to_two_decimals():
    labels = run_module("console.log(JSON.stringify([1050, 350, -1050, 2400, 800, 0, 12000].map(kilo)))")
    assert labels == ["1.05", "0.35", "−1.05", "2.4", "0.8", "0", "12"]


def test_an_m17_ber_from_before_1_2_0_is_labelled_on_the_card():
    result = run_module("""
const v = SAMPLE.values;
console.log(JSON.stringify({
  old: model.m17Lines({ ...v, ber_timing: undefined }), now: model.m17Lines({ ...v, ber_timing: "eye" }),
  none: model.m17Lines({ ...v, ber_est: null, ber_timing: undefined }), note: model.M17_BER_OLD,
}));
""")
    assert result["old"]["ber"] == result["now"]["ber"] and result["old"]["ber"].startswith("Pre-FEC BER")
    assert result["old"]["old"] == result["note"] and "m17 before 1.2.0" in result["note"]
    assert "reads a little low" in result["note"] and "Analyse the run again" in result["note"]
    assert result["now"]["old"] is None and result["none"]["old"] is None
