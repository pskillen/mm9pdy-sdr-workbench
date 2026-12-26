"""The eye card's pure parts for a generic 2400 Bd key-up judged against the standard dPMR and NXDN48 pulse, run under
Node: the headline, the view names, the pulse verdict, results stored before the standard view, the list and Compare."""

import shutil

import pytest

from tests.test_web_eye import run_module

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

# A DM-32 key-up as fsk4 2.2.0 stores it, and the DM-1701 (off standard) and an old 2.1.1 result made from it.
SETUP = """
const columns = ["view", "outer_hz", "inner_hz", "ratio", "eye_snr_db", "eye_open", "level_m3_hz", "level_m1_hz", "level_p1_hz", "level_p3_hz", "phase"];
const dm32 = {
  name: "fsk4", version: "2.2.0",
  values: {
    mode: "4fsk", baud: 2400, symbol_rate_hz: 2400.02, symbols: 15000, analysed_s: 6.6, matched_view: "rrc0.2", protocol: "nxdn48",
    outer_hz: 923.1, inner_hz: 301.8, ratio: 0.3269, eye_snr_db: 8.4, eye_open: 0.158, eye_open_raw: 0.046,
    decisions_reliable: true, decisions_reason: null, nominal_outer_hz: 1050, nominal_inner_hz: 350,
    outer_vs_nominal_pct: -12.1, inner_vs_nominal_pct: -13.8,
    shaped_outer_hz: 1054.6, shaped_inner_hz: 349.4, shaped_ratio: 0.3313, shaped_eye_open: 0.438, shaped_eye_snr_db: 13.0,
    shaped_decisions_reliable: true, shaped_outer_vs_nominal_pct: 0.4, shaped_inner_vs_nominal_pct: -0.2, pulse_fit: "standard",
  },
  table: { columns, rows: [
    ["raw", 1010.0, 330.0, 0.3267, 4.1, 0.046, -1010, -330, 330, 1010, 3],
    ["rrc0.5", 960.0, 318.0, 0.3313, 6.9, 0.098, -960, -318, 318, 960, 3],
    ["rrc0.2", 923.1, 301.8, 0.3269, 8.4, 0.158, -923, -302, 302, 923, 3],
    ["standard", 1054.6, 349.4, 0.3313, 13.0, 0.438, -1054.5, -349.5, 349.3, 1054.7, 3],
  ] },
  series: [{ name: "histogram" }, { name: "histogram_standard" }],
  notes: [
    "The standard view reads through the dPMR and NXDN48 receive filter (root-raised cosine alpha 0.2 divided by sinc).",
    "Only the first 10 s of the key-up was analysed.",
  ],
};
const dm1701 = { ...dm32, values: { ...dm32.values, outer_hz: 991.4, inner_hz: 330.8, eye_snr_db: 16.7, eye_open: 0.664,
  shaped_outer_hz: 1157.8, shaped_inner_hz: 391.7, shaped_ratio: 0.3383, shaped_eye_open: 0.179, shaped_eye_snr_db: 8.9,
  shaped_outer_vs_nominal_pct: 10.3, shaped_inner_vs_nominal_pct: 11.9, pulse_fit: "plain_rrc" },
  notes: [...dm32.notes, "Plain RRC gives the more open eye (0.66 against 0.18 through the standard filter): this transmitter looks off standard."] };
// fsk4 2.1.1: the shaped_ levels, opening and SNR only; three table rows, no verdict.
const strip = ({ shaped_ratio, shaped_decisions_reliable, shaped_outer_vs_nominal_pct, shaped_inner_vs_nominal_pct, pulse_fit, ...rest }) => rest;
const old = (result) => ({ ...result, version: "2.1.1", values: strip(result.values), table: { columns, rows: result.table.rows.slice(0, 3) }, series: [{ name: "histogram" }] });
"""


def test_the_headline_and_the_comparison_come_from_the_standard_view():
    result = run_module(
        SETUP
        + """
const v = dm32.values;
console.log(JSON.stringify({
  judged: model.standardJudged(v), matched: model.matchedView(v), headline: model.headline(v), vs: model.vsNominalText(v),
  views: model.eyeViews(dm32).map((view) => view.name), titles: model.eyeViews(dm32).map((view) => model.viewTitle(view.name, v)),
  shorts: model.eyeViews(dm32).map((view) => view.short),
  labels: model.eyeViews(dm32).map((view) => model.eyeLabel(dm32, view.name)),
  figures: model.figureRows(dm32).rows.map((row) => [row.key, ...row.cells]),
  fitted: model.fittedLevels(dm32, "standard"), caption: model.eyeCaption(dm32, "standard"),
  units: model.NXDN48_UNITS_HELP, notes: model.otherNotes(dm32), reason: model.unreliableReason(dm32),
}));
"""
    )
    assert result["judged"] is True and result["matched"] == "standard"
    assert result["headline"] == "±1055 / ±349 Hz · ratio 0.331 · open 0.44"
    assert result["vs"] == "vs NXDN48/dPMR nominal ±1050 / ±350: +0.4 % / −0.2 %"
    assert result["views"] == ["standard", "rrc0.2", "raw", "rrc0.5"]
    assert result["titles"] == ["Standard (dPMR/NXDN48)", "Plain RRC α 0.2", "Raw", "RRC α 0.5"]
    everything = " ".join([*result["titles"], *result["shorts"], *result["labels"], result["units"]]).lower()
    assert "matched" not in everything  # neither view is called matched, whatever the signal
    assert result["labels"][0] == "Standard dPMR and NXDN48 eye: open 0.44, levels ±1055 and ±349 Hz"
    assert result["labels"][1] == "Plain RRC alpha 0.2 eye: open 0.16, levels ±923 and ±302 Hz"
    assert result["labels"][2] == "Raw eye: open 0.05, levels not trusted (closed eye)"  # 4.1 dB: its own eye
    assert result["figures"][0] == ["outer_hz", "1055", "923", "1010", "960"]
    assert result["figures"][4] == ["eye_open", "0.44", "0.16", "0.05", "0.10"]
    assert result["fitted"] == [-1054.5, -349.5, 349.3, 1054.7] and result["caption"] == "open 0.44 · 13.0 dB"
    assert "standard dPMR and NXDN48 receive filter" in result["units"] and "±1050 / ±350 Hz" in result["units"]
    assert result["notes"] == ["Only the first 10 s of the key-up was analysed."] and result["reason"] is None


def test_the_pulse_verdict_is_stated_in_plain_words():
    result = run_module(
        SETUP
        + """
const unsure = { ...dm32.values, pulse_fit: "uncertain", eye_open: 0.03, shaped_eye_open: 0.05 };
console.log(JSON.stringify({
  fits: [dm32, dm1701].map((r) => model.pulseFit(r.values)), standard: model.pulseText(dm32.values),
  plain: model.pulseText(dm1701.values), unsure: model.pulseText(unsure), at4800: model.pulseText({ mode: "4fsk", baud: 4800, eye_open: 0.9 }),
  plainHeadline: model.headline(dm1701.values), plainNotes: model.otherNotes(dm1701),
  badge: [model.eyePulseNote(dm1701.values)?.text, model.eyePulseNote(dm32.values), model.eyePulseNote(unsure), model.eyePulseNote(null)],
}));
"""
    )
    assert result["fits"] == ["standard", "plain_rrc"]
    assert result["standard"] == (
        "The standard pulse fits better: the eye opens 0.44 through the standard filter and 0.16 through plain RRC."
    )
    assert result["plain"].startswith("Plain RRC fits better: the eye opens 0.66 through plain RRC and only 0.18")
    assert "This transmitter looks off standard" in result["plain"] and "±991 / ±331 Hz" in result["plain"]
    assert result["unsure"].startswith("Can't tell which pulse this transmitter uses")
    assert result["at4800"] is None
    # The headline is still the standard view's: an off-standard radio shows its off-standard numbers.
    assert result["plainHeadline"] == "±1158 / ±392 Hz · ratio 0.338 · open 0.18"
    assert result["plainNotes"] == ["Only the first 10 s of the key-up was analysed."]  # the card words the verdict
    assert result["badge"] == ["off standard", None, None, None]


def test_a_result_stored_before_the_standard_view_is_judged_by_the_same_rule():
    result = run_module(
        SETUP
        + """
const [a, b] = [old(dm32), old(dm1701)];
const tie = { ...a.values, eye_open: 0.42 };
const shut = { ...a.values, eye_open: 0.03, shaped_eye_open: 0.19 };
const noisy = { ...a.values, shaped_eye_snr_db: 5.9 };
console.log(JSON.stringify({
  fits: [a.values, b.values, tie, shut, noisy].map((v) => model.pulseFit(v)),
  headline: model.headline(a.values), vs: model.vsNominalText(a.values), matched: model.matchedView(a.values),
  views: model.eyeViews(a).map((view) => view.name), row: model.viewRow(a, "standard"),
  cells: model.figureRows(a).rows.map((row) => row.cells[0]), fitted: model.fittedLevels(a, "standard"),
  caption: model.eyeCaption(a, "standard"), text: model.pulseText(b.values),
  noisy: [model.headlineUnreliable(noisy), model.headline(noisy).slice(0, 32), model.vsNominalText(noisy), model.unreliableReason({ values: noisy })],
  bare: model.eyeViews({ values: { mode: "4fsk", baud: 2400, outer_hz: 1046 } }).map((view) => view.name),
  missing: model.STANDARD_NOT_DRAWN,
}));
"""
    )
    assert result["fits"] == ["standard", "plain_rrc", "uncertain", "uncertain", "uncertain"]
    assert result["headline"] == "±1055 / ±349 Hz · ratio 0.331 · open 0.44" and result["matched"] == "standard"
    assert result["vs"] == "vs NXDN48/dPMR nominal ±1050 / ±350: +0.4 % / −0.2 %"  # worked out from the levels
    assert result["views"] == ["standard", "rrc0.2", "raw", "rrc0.5"]
    assert result["row"]["outer_hz"] == 1054.6 and result["row"]["ratio"] == pytest.approx(0.3313, abs=1e-4)
    assert result["cells"] == ["1055", "349", "0.331", "13.0", "0.44"] and result["fitted"] == []
    assert result["caption"] == "open 0.44 · 13.0 dB" and "looks off standard" in result["text"]
    unreliable, headline, vs, reason = result["noisy"]
    assert unreliable is True and headline == "Levels unreliable (closed eye): " and vs is None
    assert reason == "The standard view's eye is too closed to trust its levels: its SNR is 5.9 dB, under 6 dB."
    assert result["bare"] == ["rrc0.2", "raw", "rrc0.5"]  # no standard figures at all: the plain card, three views
    assert "analysed before the standard view had a picture" in result["missing"]


def test_each_2400_bd_view_is_trusted_on_its_own_eye():
    result = run_module(
        SETUP
        + """
const reason = "The plain RRC eye is too closed to trust the symbol decisions: its SNR is 5.4 dB, under 6 dB.";
const closed = "The standard view's eye is too closed to trust its levels: its SNR is 4.5 dB, under 6 dB.";
const plainShut = { ...dm32, values: { ...dm32.values, decisions_reliable: false, decisions_reason: reason }, notes: [...dm32.notes, reason] };
const bothShut = { ...plainShut, values: { ...plainShut.values, shaped_decisions_reliable: false, shaped_eye_snr_db: 4.5 }, notes: [...plainShut.notes, closed] };
console.log(JSON.stringify({
  plain: [model.headlineUnreliable(plainShut.values), model.unreliable(plainShut.values), model.unreliableReason(plainShut), model.otherNotes(plainShut), model.responseText(plainShut.values).slice(0, 30)],
  both: [model.headlineUnreliable(bothShut.values), model.unreliableReason(bothShut), model.otherNotes(bothShut), model.vsNominalText(bothShut.values), model.noNominalText(bothShut.values).slice(0, 31)],
  doubtful: ["standard", "rrc0.2", "raw", "rrc0.5"].map((name) => model.viewDoubtful(dm32, name)),
  at4800: model.viewDoubtful(SAMPLE, "raw"),
  list: [model.eyeClosedNote(plainShut.values), model.eyeClosedNote(bothShut.values)],
}));
"""
    )
    headline_shut, response_shut, reason, notes, response = result["plain"]
    # The standard headline stands; H(f) is from the plain decisions, and the plain view's reason stays in the notes.
    assert (headline_shut, response_shut, reason) == (False, True, None)
    assert notes[-1].startswith("The plain RRC eye is too closed") and response == "H(f) is not a measurement here"
    headline_shut, reason, notes, vs, no_nominal = result["both"]
    assert headline_shut is True and reason.startswith("The standard view's eye is too closed") and vs is None
    assert reason not in notes and no_nominal == "Levels unreliable (closed eye),"
    assert result["doubtful"] == [False, False, True, False]  # the raw view reads 4.1 dB
    assert result["at4800"] is False and result["list"] == ["", "closed eye, unreliable"]


def test_the_results_list_and_compare_read_the_standard_figures():
    result = run_module(
        SETUP
        + """
const [a, b] = [dm32.values, dm1701.values];
const m17 = { mode: "4fsk", outer_hz: 2401.9, inner_hz: 802.6, ratio: 0.334, eye_open: 0.978, eye_snr_db: 40.2, ber_est: 0.0 };
const stored = { mode: "4fsk", outer_hz: 923.1, inner_hz: 301.8, ratio: 0.327, eye_open: 0.158, eye_snr_db: 8.4, protocol: "nxdn48", matched_view: "rrc0.2" };
const pair = model.eyeMetrics(a, b);
const mixed = model.eyeMetrics(a, m17);
console.log(JSON.stringify({
  list: [model.eyeFiguresText(a), model.eyeFiguresText(b), model.eyeFiguresText(stored), model.eyeFiguresText(m17)],
  labels: pair.map((row) => row.label), outer: pair.find((row) => row.key === "eye_standard_outer_hz"),
  plainOuter: pair.find((row) => row.key === "eye_outer_hz"),
  mixed: mixed.map((row) => row.label), mixedOuter: mixed.find((row) => row.key === "eye_standard_outer_hz"),
  storedPair: model.eyeMetrics(stored, stored).map((row) => row.label),
  doubtful: model.eyeMetrics(a, { ...b, shaped_decisions_reliable: false }).map((row) => row.label).filter((label) => label.includes("standard")),
}));
"""
    )
    assert result["list"] == ["±1055 / ±349 · 0.44", "±1158 / ±392 · 0.18", "±923 / ±302 · 0.16", "±2402 / ±803 · 0.98"]
    assert result["labels"] == [
        "Outer (plain RRC)",
        "Inner (plain RRC)",
        "Ratio",
        "Eye opening (plain RRC)",
        "Eye SNR (plain RRC)",
        "Outer (standard)",
        "Inner (standard)",
        "Eye opening (standard)",
        "Eye SNR (standard)",
        "BER est.",
    ]
    assert (result["outer"]["a"], result["outer"]["b"]) == (1054.6, 1157.8)
    assert result["outer"]["delta"] == pytest.approx(103.2) and result["plainOuter"]["a"] == 923.1  # old meaning kept
    # Against a 4800 Bd eye the shared rows keep their names and the standard rows have one side.
    assert result["mixed"][:2] == ["Outer (matched)", "Inner (matched)"] and "Eye opening" in result["mixed"]
    assert (result["mixedOuter"]["a"], result["mixedOuter"]["b"], result["mixedOuter"]["delta"]) == (1054.6, None, None)
    # Summaries stored before the change compare exactly as they did.
    assert result["storedPair"] == ["Outer (matched)", "Inner (matched)", "Ratio", "Eye opening", "Eye SNR", "BER est."]
    assert result["doubtful"] == [
        "Outer (standard) (unreliable)",
        "Inner (standard) (unreliable)",
        "Eye opening (standard)",
        "Eye SNR (standard)",
    ]
