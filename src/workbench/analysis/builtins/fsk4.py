"""Key-up-scope built-in: generic four-level FSK at 4800 or 2400 symbols/s. See fsk4.md."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from scipy.signal import butter, sosfilt

from workbench.analysis import pulse
from workbench.analysis.declare import units, value
from workbench.analysis.keyup_audio import KeyAudio
from workbench.analysis.result import make_result, source_sha256
from workbench.analysis.transmissions import TransmissionCandidate
from workbench.dsp import fsk4 as dsp
from workbench.dsp.fm import clock_line
from workbench.dsp.nxdn import rx_taps as shaped_taps

NAME = "fsk4"
VERSION = "2.2.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)

MAX_ANALYSED_S = 10.0  # the generic analyser always uses this cap
MIN_S = 0.29  # a shorter key-up is not analysed (0.3 s less the detector window rounding: a 0.3 s burst gets in)
MIN_CLOCK_S = 0.009  # one detector window is enough to sample the clock band for Expect
RATE_TOLERANCE_HZ = 48.0
MIN_LINE = 10.0  # how far the 4800 or 2400 Bd clock line must stand above the spectrum's median
PREAMBLE_SHARE = 0.10  # under this share of symbols near zero, the key-up is the preamble tone
MIN_DECISION_SNR_DB = 6.0  # under this matched eye SNR the symbol decisions are not trusted (see `reliability`)
VIEWS = (("raw", None), ("rrc0.5", 0.5), ("rrc0.2", 0.2))
NO_EYE = "There were too few usable symbols to fit an eye."
SYNC_VALUE = value(None, "Whether frame sync was confirmed in an Expect diagnostic.")
H_BAND = (5.0, 4000.0)
H_BAND_2400 = (5.0, 1400.0)  # 2400 x (1 + 0.2) / 2 = 1440 Hz: the estimate is junk from about 1450 Hz up, so end below
RATES = (dsp.BAUD_2400, dsp.BAUD)  # the symbol rates the generic analyser measures
NXDN48_PROTOCOL = "nxdn48"
NXDN48_NOMINAL = (1050.0, 350.0)
NXDN48_ALPHA = 0.2
TWO_LEVEL_SHARE = 0.5  # a 2400 Bd candidate whose 1200 Hz line stands this share as high is a 1200 Bd clock
STANDARD_VIEW = "standard"  # the 2400 Bd view through the dPMR and NXDN48 receive filter (RRC alpha 0.2 over sinc)
FILTERED_BAND = (0.9, 1.1)  # of the baud: where a receive-filtered clock line is compared with its local median
MIN_LEVEL_SHARE = 0.10  # a rescued clock needs each of the four levels to hold this share of the symbols
WEAK_CLOCK_DECIMATION = 4  # the weak-clock check runs at 12 kS/s: the filtered signal stops at 1.44 kHz
WEAK_CLOCK_RESPONSE_BINS = 8192  # the receive filter's response is read from a transform this long
H_MIN_S = 0.4
SUMMARY = (
    "Measures the eye, levels, preamble and H(f) of a four-level FSK key-up at 4800 symbols/s, or at 2400 "
    "symbols/s (NXDN48 and dPMR)."
)
OPTIONS = ()
_PREAMBLE = "preamble mode (the key-up is a 2400 Hz tone)"
_FSK = "4fsk mode"
_TRUSTED = "4fsk mode, and the eye is open enough to trust the decisions"
SHARED_VALUES = {  # DMR and M17 declare these too
    "mode": value(None, "preamble (a 2400 Hz tone) or 4fsk (symbols)."),
    "symbol_rate_hz": value(
        "Hz", "Measured symbol clock (the baud on a correct transmitter); left out when the clock line is too weak."
    ),
    "symbol_line": value("x median", "How far the clock line stands above the spectrum's median."),
    "carrier_offset_hz": value("Hz", "Carrier offset found from the spectral centroid."),
    "inner_share": value("fraction", "Share of matched symbols near zero (the inner levels)."),
    "symbols": value("symbols", "Symbols the matched eye was fitted on."),
    "analysed_s": value("s", "How much of the key-up was analysed (at most 10 s)."),
    "preamble_raw_peak_hz": value("Hz", "Peak of the raw discriminator on the preamble tone.", _PREAMBLE),
    "preamble_raw_rms_hz": value("Hz", "RMS of the raw discriminator on the preamble tone.", _PREAMBLE),
    "preamble_matched_hz": value("Hz", "Level of the preamble tone through the matched filter.", _PREAMBLE),
    "outer_hz": value("Hz", "Outer symbol deviation through the matched filter."),
    "inner_hz": value("Hz", "Inner symbol deviation through the matched filter.", _FSK),
    "ratio": value("ratio", "Inner over outer deviation.", _FSK),
    "eye_snr_db": value("dB", "Closest level gap over twice the RMS error, from the matched eye.", _FSK),
    "eye_open": value("fraction", "Matched eye opening: 1 is fully open, 0 or below is closed.", _FSK),
    "eye_open_raw": value("fraction", "Eye opening of the raw discriminator view.", _FSK),
    "eye_open_rrc02": value("fraction", "Eye opening of the alpha 0.2 root-raised-cosine view.", _FSK),
    "eye_open_rrc05": value("fraction", "Eye opening of the alpha 0.5 root-raised-cosine view.", _FSK),
    "matched_view": value(
        None,
        "The eye view the headline numbers (outer, inner, ratio, eye SNR, eye opening) come from.",
        _FSK,
    ),
    "decisions_reliable": value(
        None, "False when the matched eye SNR is under 6 dB: the fitted levels are not measurements.", _FSK
    ),
    "decisions_reason": value(None, "The plain reason the decisions are not trusted, or null.", _FSK),
    "h_gain_hz_per_outer_1k": value(
        "Hz", "FM path gain at 1 kHz, per outer-level unit, from H(f).", _TRUSTED + ", 0.4 s or more"
    ),
    "h_db_35hz": value("dB", "FM path response at 35 Hz.", _TRUSTED + ", 0.4 s or more"),
    "h_db_300hz": value("dB", "FM path response at 300 Hz.", _TRUSTED + ", 0.4 s or more"),
    "h_db_2400hz": value("dB", "FM path response at 2400 Hz.", _TRUSTED + ", 0.4 s or more, at 4800 Bd"),
    "h_db_3000hz": value("dB", "FM path response at 3000 Hz.", _TRUSTED + ", 0.4 s or more, at 4800 Bd"),
}
NOMINAL_VALUES = {
    "protocol": value(None, "The mode whose nominal deviation is used."),
    "nominal_outer_hz": value("Hz", "That protocol's nominal outer deviation.", "a protocol is set or found"),
    "nominal_inner_hz": value("Hz", "That protocol's nominal inner deviation.", "a protocol is set or found"),
    "outer_vs_nominal_pct": value(
        "%",
        "Outer deviation against the nominal, in percent.",
        "a protocol is set or found, and in 4fsk mode the eye is open enough to trust the decisions",
    ),
    "inner_vs_nominal_pct": value(
        "%", "Inner deviation against the nominal, in percent.", _TRUSTED + ", a protocol is set or found"
    ),
}

_AT_2400 = "4fsk mode at 2400 Bd"
BAUD_VALUE = {"baud": value("Bd", "The symbol rate measured: 4800, or 2400 (NXDN48 and dPMR).")}
VALUES = {
    **SHARED_VALUES,
    **BAUD_VALUE,
    **NOMINAL_VALUES,
    "shaped_outer_hz": value("Hz", "Outer deviation through the dPMR and NXDN48 receive filter at 2400 Bd.", _AT_2400),
    "shaped_inner_hz": value("Hz", "Inner deviation through the dPMR and NXDN48 receive filter at 2400 Bd.", _AT_2400),
    "shaped_ratio": value("ratio", "Inner over outer deviation through the dPMR and NXDN48 receive filter.", _AT_2400),
    "shaped_eye_open": value("fraction", "Eye opening through the dPMR and NXDN48 receive filter.", _AT_2400),
    "shaped_eye_snr_db": value("dB", "Eye SNR through the dPMR and NXDN48 receive filter.", _AT_2400),
    "shaped_decisions_reliable": value(
        None,
        "False when the eye SNR through the dPMR and NXDN48 receive filter is under 6 dB: that view's fitted levels "
        "are not measurements.",
        _AT_2400,
    ),
    "shaped_outer_vs_nominal_pct": value(
        "%",
        "Outer deviation through the dPMR and NXDN48 receive filter against the nominal 1050 Hz, in percent.",
        _AT_2400 + ", and that view's eye is open enough to trust the decisions",
    ),
    "shaped_inner_vs_nominal_pct": value(
        "%",
        "Inner deviation through the dPMR and NXDN48 receive filter against the nominal 350 Hz, in percent.",
        _AT_2400 + ", and that view's eye is open enough to trust the decisions",
    ),
    "pulse_fit": value(
        None,
        "Which pulse fits better at 2400 Bd: standard (the dPMR and NXDN48 pulse), plain_rrc (the transmitter looks "
        "off standard) or uncertain (the two eyes are too close, or too closed, to tell).",
        _AT_2400,
    ),
    "symbol_line_filtered": value(
        "x local median",
        "How far the 2400 Hz clock line stands above its local median through the receive filter.",
        "the raw clock line was too weak and the clock was found through the receive filter",
    ),
}
UNITS = units(VALUES)

UNRELIABLE_PLAIN = (
    "H(f), the fitted outer and inner levels and the ratio are worked out from those decisions, so they are "
    "unreliable here and are not measurements."
)
GAP_NOTE = "Samples may be missing near the end of this key-up; the eye may be smeared."
HF_NOTE = (
    "H(f) is measured against ideal M17 RRC: a transmitter that shapes its symbols differently shows that "
    "shaping here as response."
)
HF_NOTE_2400 = (
    "H(f) is measured against plain NXDN48/dPMR RRC: a transmitter that shapes its symbols differently shows that "
    "shaping here as response. It is drawn only up to 1.4 kHz, the band a 2400 Bd signal fills."
)
PREAMBLE_NOTE = (
    "Preamble: a near-pure 2400 Hz tone. At the correct +-2400 Hz outer deviation it peaks at about 3.4 kHz raw "
    "and reads about 2400 Hz as RMS or matched: judge the outer level from those, not from the raw peak."
)
PREAMBLE_NO_PROTOCOL_NOTE = (
    'To compare this preamble with M17\'s nominal deviation, set `analysers.m17.mode` to "expect".'
)
TWO_LEVEL = "two-level or unknown 4800 Bd signal (not a 2400 Hz preamble tone)"
TWO_LEVEL_2400 = "two-level or unknown 2400 Bd signal (the symbols do not fall into four levels)"
FOUR_LEVEL_SHARE = (0.25, 0.75)  # four equally likely levels put about half the symbols near zero
FILTER_NOTE_2400 = (
    "The standard view reads through the dPMR and NXDN48 receive filter (root-raised cosine alpha 0.2 divided by "
    "sinc): a transmitter that follows the standard reads +-1050 Hz outer and +-350 Hz inner there, and about 14 % "
    "low through plain RRC alpha 0.2. `outer_hz`, `inner_hz`, `ratio`, `eye_open` and `eye_snr_db` are the plain RRC "
    "view's; the `shaped_` values are the standard view's."
)
PLAIN_FITS_NOTE = (
    "Plain RRC gives the more open eye ({plain:.2f} against {standard:.2f} through the standard filter): this "
    "transmitter looks off standard. The standard view overstates the deviation of a plain RRC pulse."
)
UNCERTAIN_NOTE = (
    "Can't tell which pulse this transmitter uses: the standard and plain RRC eyes are too close, or too closed, to "
    "choose between."
)
PLAIN_CONSEQUENCE = (
    "H(f) and the plain RRC view's fitted levels and ratio are worked out from those decisions, so they are "
    "unreliable here and are not measurements."
)
STANDARD_UNRELIABLE = (
    "The standard view's eye is too closed to trust its levels: its SNR is {snr} dB, under "
    f"{MIN_DECISION_SNR_DB:g} dB."
)
WEAK_CLOCK_NOTE = (
    "The raw clock line was too weak ({reason}). Through the receive filter the 2400 Hz line stands {line:.0f} "
    "times above its local median and the symbols hold a steady four-level grid, so the key-up was measured."
)
TONE_BAND_HZ = (2250.0, 2550.0)
TONE_SHARE = 0.8


@dataclass
class Skipped:
    """The gate said no: the analyser has no result for this key-up."""

    reason: str


@dataclass
class WeakClock(Skipped):
    """The raw clock check said no, but the 2400 Hz line stands clear through the receive filter. The generic
    analyser measures the key-up only if its eye then confirms a steady four-level symbol grid."""

    rate: float = float(dsp.BAUD_2400)  # the clock read through the receive filter, Hz
    filtered_line: float = 0.0  # how far it stands above its local median there


def _clean(value, digits: int | None = None):
    """A JSON-safe scalar: non-finite numbers become None."""
    if value is None or isinstance(value, bool | str):
        return value
    value = float(value)
    if not math.isfinite(value):
        return None
    return round(value, digits) if digits is not None else value


def gate(audio: KeyAudio) -> tuple[Skipped | None, float | None, float, int]:
    """The cheap check on the key-up's 48 kHz discriminator. Returns (a reason to skip or None, symbol rate, clock
    line, samples of the key-up that fall inside the cap)."""
    return _ANALYSER.gate(audio)


def _is_tone(core: np.ndarray) -> bool:
    """At least 80 % of the power within 150 Hz of 2400 Hz: the M17 preamble, or any such steady tone."""
    spectrum = np.abs(np.fft.rfft(core * np.hanning(len(core)))) ** 2
    freq = np.fft.rfftfreq(len(core), 1 / dsp.F4)
    near = (freq >= TONE_BAND_HZ[0]) & (freq <= TONE_BAND_HZ[1])
    total = float(spectrum.sum())
    return total > 0 and float(spectrum[near].sum()) / total >= TONE_SHARE


def reliability(eye_snr_db: float | None, consequence: str | None = None, eye: str = "eye") -> tuple[bool, str | None]:
    """Can the symbol decisions be trusted? H(f), the fitted levels and the ratio are decision-directed: they rebuild
    the ideal signal from the symbols the matched view decided, so on a closed eye they describe the wrong symbols.

    The test is the matched eye's SNR (the closest level gap over twice the RMS error): under `MIN_DECISION_SNR_DB`
    (6 dB, about one symbol in thirty wrong if the error were Gaussian, and in practice far worse) it fails. The
    eye opening (a 1st to 99th percentile measure) is stricter than the decisions need, so it is not the test.
    `consequence` replaces the sentence on what is then unreliable (the 2-FSK eye names its own levels) and `eye`
    names the eye when a result holds more than one judged view.
    Returns (reliable, a plain reason or None)."""
    if eye_snr_db is not None and not math.isnan(eye_snr_db) and eye_snr_db >= MIN_DECISION_SNR_DB:
        return True, None  # includes inf: zero error
    reading = (
        f"{math.floor(eye_snr_db * 10) / 10:.1f} dB"
        if eye_snr_db is not None and math.isfinite(eye_snr_db)
        else "unknown"
    )
    return False, (
        f"The {eye} is too closed to trust the symbol decisions: its SNR is {reading}, under "
        f"{MIN_DECISION_SNR_DB:g} dB, so many symbols are decided wrongly. {consequence or UNRELIABLE_PLAIN}"
    )


def _in_band(key: str, h_band: tuple[float, float]) -> bool:
    """False for an `h_db_<hz>hz` value whose frequency lies beyond the H(f) band: left out, not reported as junk."""
    hz = key.removeprefix("h_db_").removesuffix("hz")
    return not hz.isdigit() or float(hz) <= h_band[1]


def _response(
    full: np.ndarray,
    reliable: bool = True,
    alpha: float = 0.5,
    *,
    sps: int = dsp.SPS,
    h_band: tuple[float, float] = H_BAND,
) -> tuple[dict, list[dict]]:
    fr, h, coh, ref = dsp.dd_response(full, alpha, sps)
    db = 20 * np.log10(np.maximum(h, 1e-6))
    band = (fr > h_band[0]) & (fr <= h_band[1])
    x = [round(float(v), 2) for v in fr[band]]

    def at(hz: float) -> float | None:
        return _clean(db[int(np.argmin(np.abs(fr - hz)))], 2)

    values = {
        "h_gain_hz_per_outer_1k": _clean(ref, 1),
        "h_db_35hz": at(35),
        "h_db_300hz": at(300),
        "h_db_2400hz": at(2400),
        "h_db_3000hz": at(3000),
    }
    values = {key: reading for key, reading in values.items() if _in_band(key, h_band)}
    series = [
        {
            "name": "response",
            "unit": "dB",
            "x_unit": "Hz",
            "x": x,
            "y": [_clean(v, 2) for v in db[band]],
        },
        {"name": "coherence", "unit": "", "x_unit": "Hz", "x": x, "y": [_clean(v, 3) for v in coh[band]]},
    ]
    if not reliable:  # the curve stays for the page to draw hatched; no number from it is a measurement
        series[0]["unreliable"] = True
        values = {}
    return values, series


class Fsk4Analyser:
    """Shared four-level FSK measurements and the generic analyser."""

    name = NAME
    version = VERSION
    sha256 = SHA256
    scope = SCOPE
    units = UNITS

    def __init__(self, max_analysed_s: float = MAX_ANALYSED_S) -> None:
        self.max_analysed_s = max_analysed_s

    def select_clocks(
        self, audio: KeyAudio, *, expect: bool = False
    ) -> tuple[Skipped | None, list[tuple[float | None, float]], int]:
        """Check the capped span before passing it to the mode's clock gate."""
        x = audio.core_freq[: int(self.max_analysed_s * audio.rate)]
        if len(x) < (MIN_CLOCK_S if expect else MIN_S) * audio.rate:
            return Skipped(f"too short ({len(x) / audio.rate:.2f} s)"), [], len(x)
        skipped, candidates = self.clock_candidates(x, audio.rate, expect=expect)
        return skipped, candidates, len(x)

    def clock_candidates(
        self, x: np.ndarray, sample_rate: int, *, expect: bool = False
    ) -> tuple[Skipped | None, list[tuple[float | None, float]]]:
        """Default 4,800 Bd gate. Keep the rejected reading for DMR burst recovery."""
        rate, line = dsp.sym_rate(x, sample_rate)
        candidates = [(rate, line)]
        if abs(rate - dsp.BAUD) > RATE_TOLERANCE_HZ:
            if expect:
                candidates = [(None, clock_line(x, sample_rate, dsp.BAUD, RATE_TOLERANCE_HZ))]
            return Skipped(f"no 4800 Bd symbol clock (strongest line {rate:.0f} Hz)"), candidates
        if line < MIN_LINE:
            return Skipped(f"4800 Bd clock line too weak ({line:.0f} x the median, needs {MIN_LINE:.0f})"), candidates
        return None, candidates

    def gate(self, audio: KeyAudio, *, expect: bool = False) -> tuple[Skipped | None, float | None, float, int]:
        skipped, candidates, n_cap = self.select_clocks(audio, expect=expect)
        rate, line = candidates[0] if candidates else (0.0, 0.0)
        return skipped, rate, line, n_cap

    @staticmethod
    def capped_baseband(
        audio: KeyAudio, n_cap: int, *, candidate: TransmissionCandidate | None = None
    ) -> tuple[np.ndarray, float, bool]:
        """Return the capped prefix or a candidate's decode context, with the prefix's duration and cap flag."""
        count = audio.capped_sample_count(n_cap)
        capped = count < audio.a1 - audio.a0 or audio.truncated_s is not None
        start, stop = (0, count) if candidate is None else (candidate.context_start, min(candidate.context_stop, count))
        return audio.bb[audio.a0 + start : audio.a0 + stop], count / audio.rate, capped

    @staticmethod
    def discriminator(bb: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
        offset, full = dsp.front_end(bb)
        return offset, full, full[dsp.TRIM : -dsp.TRIM]

    @staticmethod
    def fit_matched_eye(core: np.ndarray, taps: np.ndarray, *, sps: int = dsp.SPS):
        """A mode's matched eye, whose clock slope is used to look for frame sync."""
        if len(core) < 40 * sps:
            return None
        try:
            return dsp.eye(core, None, taps=taps, sps=sps)
        except ValueError as error:
            if str(error) != "too short for an eye":
                raise
            return None

    @staticmethod
    def fit_synced_views(core, matched_view, name, *, sps=dsp.SPS):
        slope = matched_view[0]["slope"]
        return {"raw": dsp.eye(core, None, slope, sps=sps), name: matched_view}

    @staticmethod
    def fit_rrc_views(
        discriminator: np.ndarray,
        headline_alpha: float,
        say: Callable[[float], None],
        *,
        instants: np.ndarray | None = None,
        keep: np.ndarray | None = None,
        sps: int = dsp.SPS,
    ):
        made = {}
        slope = None  # the headline fit finds the clock drift and the other views follow it
        order = sorted(VIEWS, key=lambda view: view[1] != headline_alpha)
        for step, (name, alpha) in enumerate(order):
            if instants is not None:
                search = 0 if alpha == headline_alpha else 4
                made[name] = dsp.eye(discriminator, alpha, instants=instants, search=search, sps=sps)
            else:
                made[name] = dsp.eye(discriminator, alpha, slope, keep=keep, sps=sps)
                slope = made[name][0]["slope"] if slope is None else slope
            say(0.1 + 0.15 * (step + 1))
        return {name: made[name] for name, _ in VIEWS}

    @staticmethod
    def diagnostic_clock(rate, line, offset, analysed_s, *, rate_digits=2) -> dict:
        return {
            "symbol_rate_hz": _clean(rate, rate_digits),
            "symbol_line": _clean(line, 1),
            "carrier_offset_hz": _clean(offset, 1),
            "analysed_s": _clean(analysed_s, 3),
        }

    def clock_values(self, rate, line, offset, matched, analysed_s, *, rate_digits=2) -> dict:
        values = self.diagnostic_clock(rate, line, offset, analysed_s, rate_digits=rate_digits)
        values["symbols"] = matched["symbols"]
        if rate is None:
            values.pop("symbol_rate_hz")
        return values

    @staticmethod
    def eye_values(matched: dict, raw: dict) -> dict:
        return {
            "outer_hz": _clean(matched["outer_hz"], 1),
            "inner_hz": _clean(matched["inner_hz"], 1),
            "ratio": _clean(matched["ratio"], 4),
            "eye_snr_db": _clean(matched["eye_snr_db"], 1),
            "eye_open": _clean(matched["eye_open"], 3),
            "eye_open_raw": _clean(raw["eye_open"], 3),
        }

    def capture_notes(
        self, capped: bool, near_gap: bool, *, clock_rate: float | None = None, baud: int = dsp.BAUD
    ) -> list[str]:
        notes = []
        if capped:
            notes.append(f"Only the first {self.max_analysed_s:g} s of the key-up was analysed.")
        if near_gap:
            notes.append(GAP_NOTE)
        if clock_rate is not None and abs(clock_rate - baud) > 0.1:
            notes.append(
                f"The symbol clock reads {clock_rate:.2f} Hz, not {baud}: the transmitter or the dongle clock is off."
            )
        return notes

    @staticmethod
    def add_reliability(
        values: dict, notes: list[str], matched: dict, *, consequence: str | None = None, eye: str = "eye"
    ) -> None:
        reliable, reason = reliability(matched["eye_snr_db"], consequence, eye)
        values.update(decisions_reliable=reliable, decisions_reason=reason)
        if reason:
            notes.append(reason)

    @staticmethod
    def add_nominal(values: dict, nominal: tuple[float, float]) -> None:
        values["nominal_outer_hz"], values["nominal_inner_hz"] = nominal

    @staticmethod
    def compare_nominal(values: dict, readings: dict) -> None:
        if values.get("decisions_reliable") is False:
            return
        for level in ("outer", "inner"):
            hz = f"{level}_hz"
            if hz in readings:
                values[f"{level}_vs_nominal_pct"] = _clean((readings[hz] / values[f"nominal_{hz}"] - 1) * 100, 1)

    @staticmethod
    def render_views(
        views: dict, radius: float, *, sps: int = dsp.SPS, phase_column: bool = False
    ) -> tuple[dict, list]:
        columns = [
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
        ]
        if phase_column:
            columns.append("phase")
        rows, density = [], []
        for name, (info, filtered, _) in views.items():
            density.append(
                {
                    "name": name,
                    "x0": -1.0,
                    "dx": 1 / dsp.SPS,  # displayed axis spacing stays fixed, including for NXDN48
                    "y0": -radius,
                    "dy": 2 * radius / dsp.DENSITY_ROWS,
                    "counts": dsp.eye_density(filtered, info["instants"], radius, sps),
                }
            )
            row = [
                name,
                _clean(info["outer_hz"], 1),
                _clean(info["inner_hz"], 1),
                _clean(info["ratio"], 4),
                _clean(info["eye_snr_db"], 1),
                _clean(info["eye_open"], 3),
                *(_clean(v, 1) for v in info["levels_hz"]),
            ]
            if phase_column:
                row.append(info["phase"])
            rows.append(row)
        return {"columns": columns, "rows": rows}, density

    @staticmethod
    def histogram(symbols: np.ndarray, radius: float) -> dict:
        centres, counts = dsp.histogram(symbols, radius)
        return {"name": "histogram", "unit": "symbols", "x_unit": "Hz", "x": centres, "y": counts}

    def result(self, values, series, table, density, notes) -> dict:
        if "sync" in values:  # The digital diagnostics omit unavailable readings.
            values = {key: reading for key, reading in values.items() if reading is not None}
        return make_result(
            self.name,
            self.version,
            self.sha256,
            self.scope,
            values=values,
            units={key: unit for key, unit in self.units.items() if key in values},
            series=series,
            table=table,
            density=density,
            notes=notes,
        )

    def diagnostic(self, values, notes, say, *, sync=False) -> dict:
        say(1.0)
        return self.result({"sync": sync, **values}, None, None, None, notes)

    def short_diagnostic(self, skipped, n_cap, audio, near_gap, say) -> dict:
        notes = [f"No frame sync search was possible. The signal was {skipped.reason}.", NO_EYE]
        notes.extend(self.capture_notes(audio.truncated_s is not None, near_gap))
        return self.diagnostic({"analysed_s": _clean(n_cap / audio.rate, 3)}, notes, say)

    @staticmethod
    def diagnostic_notes(clock_skip, sync_message) -> list[str]:
        notes = [sync_message]
        if clock_skip is not None:
            notes.append(f"The clock check reported {clock_skip.reason}.")
        return notes

    def finish_synced(
        self, views, symbols, values, notes, say, *, sps: int = dsp.SPS, playback_series: list[dict] | None = None
    ) -> dict:
        radius = dsp.view_radius(views["raw"][0]["levels_hz"])
        table, density = self.render_views(views, radius, sps=sps)
        series = [self.histogram(symbols, radius), *(playback_series or [])]
        say(1.0)
        return self.result(values, series, table, density, notes)

    alpha = 0.5

    def measure_eye(
        self,
        full,
        core,
        offset,
        rate,
        line,
        analysed_s,
        capped,
        near_gap,
        say,
        *,
        instants=None,
        keep=None,
        expect=False,
        sps: int = dsp.SPS,
        alpha: float | None = None,
    ) -> Eye | Skipped:
        say(0.1)
        alpha = self.alpha if alpha is None else alpha
        baud = dsp.F4 // sps
        span = full if instants is not None else core
        if len(span) < 40 * sps or (keep is not None and not keep[16 * sps : -16 * sps].any()):
            return Skipped(NO_EYE)
        try:
            views = self.fit_rrc_views(span, alpha, say, instants=instants, keep=keep, sps=sps)
        except ValueError as error:
            if str(error) != "too short for an eye":
                raise
            return Skipped(NO_EYE)
        headline = f"rrc{alpha}"
        matched, _, symbols = views[headline]
        share = dsp.inner_share(symbols)
        tone = baud == dsp.BAUD and instants is None and _is_tone(core)  # the M17 preamble is a 4800 Bd signal
        preamble = tone or (share < PREAMBLE_SHARE and instants is None)
        values: dict = {
            "mode": "preamble" if preamble else "4fsk",
        }
        clock = self.clock_values(rate, line, offset, matched, analysed_s, rate_digits=3 if instants is not None else 2)
        values.update(clock, inner_share=_clean(share, 3))
        density = None
        table = None
        notes = self.capture_notes(capped, near_gap, clock_rate=rate, baud=baud)
        if baud == dsp.BAUD_2400 and not expect and instants is None and not preamble:
            lower, upper = FOUR_LEVEL_SHARE
            if not reliability(matched["eye_snr_db"])[0] and not lower <= share <= upper:
                return Skipped(TWO_LEVEL_2400)
        if preamble and not tone:
            if expect:
                values.pop("mode")
                values["eye_snr_db"] = _clean(matched["eye_snr_db"], 1)
                return Eye(values, None, None, [*notes, TWO_LEVEL], [])
            return Skipped(TWO_LEVEL)
        view_radius = dsp.view_radius(views["raw"][0]["levels_hz"], 1800.0 if baud != dsp.BAUD else 3600.0)
        if preamble:
            tone = dsp.preamble_levels(core)
            values.update(
                preamble_raw_peak_hz=_clean(tone["raw_peak_hz"], 1),
                preamble_raw_rms_hz=_clean(tone["raw_rms_hz"], 1),
                preamble_matched_hz=_clean(tone["matched_hz"], 1),
                outer_hz=_clean(tone["matched_hz"], 1),
            )
            notes.append(PREAMBLE_NOTE)
        else:
            values.update(self.eye_values(matched, views["raw"][0]))
            values.update(
                eye_open_rrc02=_clean(views["rrc0.2"][0]["eye_open"], 3),
                eye_open_rrc05=_clean(views["rrc0.5"][0]["eye_open"], 3),
                matched_view=headline,
            )
            if baud == dsp.BAUD_2400:
                self.add_reliability(values, notes, matched, consequence=PLAIN_CONSEQUENCE, eye="plain RRC eye")
            else:
                self.add_reliability(values, notes, matched)
            table, density = self.render_views(views, view_radius, sps=sps, phase_column=True)
        say(0.6)
        return Eye(values, table, density, notes, [self.histogram(symbols, view_radius)], view_radius, matched)

    def finish_eye(
        self,
        eye: Eye,
        full,
        core,
        say,
        *,
        response_skip: str | None = None,
        sps: int = dsp.SPS,
        alpha: float | None = None,
    ) -> dict:
        if eye.values.get("mode") == "4fsk" and len(core) >= H_MIN_S * dsp.F4:
            if response_skip is not None:
                eye.notes.append(response_skip)
            else:
                at_2400 = sps != dsp.SPS
                readings, series = _response(
                    full,
                    eye.values["decisions_reliable"],
                    self.alpha if alpha is None else alpha,
                    sps=sps,
                    h_band=H_BAND_2400 if at_2400 else H_BAND,
                )
                eye.values.update(readings)
                eye.series[:0] = series
                eye.notes.append(HF_NOTE_2400 if at_2400 else HF_NOTE)
        say(1.0)
        return self.result(eye.values, eye.series, eye.table, eye.density, eye.notes)


@dataclass
class Eye:
    values: dict
    table: dict | None
    density: list | None
    notes: list[str]
    series: list[dict]
    radius: float | None = None  # the level range the pictures and the histogram use, Hz
    matched: dict | None = None  # the headline view's eye measurements


class GenericFsk4Analyser(Fsk4Analyser):
    """The generic analyser: four-level FSK at 4800 Bd (alpha 0.5, M17's pulse) or at 2400 Bd (alpha 0.2, NXDN48
    and dPMR). DMR, M17, P25 and NXDN keep `Fsk4Analyser`'s 4800 Bd gate (or their own)."""

    def clock_candidates(
        self, x: np.ndarray, sample_rate: int, *, expect: bool = False
    ) -> tuple[Skipped | None, list[tuple[float | None, float]]]:
        """The strongest clock line must lie within 48 Hz of 2400 or 4800 Hz and stand 10 times above the median, as
        the 4800 Bd gate of the other 4FSK analysers does. A 2400 Hz line with a 1200 Hz line over half its height is
        the second harmonic of a 1200 Bd two-level clock, not 4FSK. With `expect` a key-up that fails still gets the
        stronger of the 2400 and 4800 Bd lines, even if weak (the owner forced a mode that reads it).

        A standard dPMR or NXDN48 pulse can bury its clock on the raw discriminator. A key-up that fails for a
        missing or weak clock is looked at again through the receive filter (`weak_clock`); the skip is then a
        `WeakClock`, which `run` measures only when the eye confirms a steady four-level symbol grid."""
        raw = x
        rate, line = dsp.sym_rate(x, sample_rate)
        # Differentiation can bury the clock under high-frequency noise.
        # Only accept a strong, near-nominal fallback and keep the harmonic veto.
        if line < MIN_LINE or min(abs(rate - b) for b in RATES) > RATE_TOLERANCE_HZ:
            filtered = sosfilt(butter(5, 5000, fs=sample_rate, output="sos"), x)
            candidate, strength = dsp.sym_rate(filtered, sample_rate)
            if strength >= 2 * MIN_LINE and min(abs(candidate - b) for b in RATES) <= 2:
                rate, line, x = candidate, strength, filtered
        baud = next((b for b in RATES if abs(rate - b) <= RATE_TOLERANCE_HZ), None)
        skipped = None
        if baud is None:
            skipped = Skipped(f"no 2400 or 4800 Bd symbol clock (strongest line {rate:.0f} Hz)")
        elif line < MIN_LINE:
            skipped = Skipped(f"{baud} Bd clock line too weak ({line:.0f} x the median, needs {MIN_LINE:.0f})")
        elif baud == dsp.BAUD_2400 and clock_line(x, sample_rate, 1200, RATE_TOLERANCE_HZ) >= TWO_LEVEL_SHARE * line:
            # The harmonic veto stands: a two-level clock is not looked at again.
            return Skipped("the 2400 Hz line is the harmonic of a 1200 Bd clock (a two-level signal, not 4FSK)"), [
                (rate, line)
            ]
        else:
            return None, [(rate, line)]
        if not expect:
            return self.weak_clock(raw, sample_rate, skipped.reason) or skipped, [(rate, line)]
        readings = sorted(
            (dsp.clock_reading(x, sample_rate, b, RATE_TOLERANCE_HZ) for b in RATES), key=lambda item: -item[1]
        )
        return skipped, readings

    @staticmethod
    def weak_clock(x: np.ndarray, sample_rate: int, reason: str) -> WeakClock | None:
        """Look for the 2400 Bd clock through the dPMR and NXDN48 receive filter, as the NXDN gate does: the line must
        stand `MIN_LINE` above its local median (most of the usual band is now in the stopband), and a 1200 Hz line
        half as prominent means a 1200 Bd two-level clock. Returns None when there is no such line."""
        baud = dsp.BAUD_2400
        # The filter passes nothing above 1.44 kHz, so it is applied in the frequency domain and the result kept at a
        # quarter of the rate: one large transform, not a convolution and a transform (a skipped key-up pays this).
        taps = shaped_taps(sample_rate // baud)
        n = 1 << int(np.ceil(np.log2(max(len(x), 8))))
        keep = n // (2 * WEAK_CLOCK_DECIMATION) + 1
        response = np.abs(np.fft.rfft(taps, WEAK_CLOCK_RESPONSE_BINS))
        bins = np.arange(keep) * (WEAK_CLOCK_RESPONSE_BINS / n)
        shaped = np.fft.rfft(x, n)[:keep] * np.interp(bins, np.arange(len(response)), response)
        sample_rate //= WEAK_CLOCK_DECIMATION
        n //= WEAK_CLOCK_DECIMATION
        filtered = np.fft.irfft(shaped, n)[: len(x) // WEAK_CLOCK_DECIMATION]
        d = np.diff(filtered) ** 2
        d -= d.mean()
        spectrum = np.abs(np.fft.rfft(d * np.hanning(len(d)), n))  # one transform serves both lines
        f = np.fft.rfftfreq(n, 1 / sample_rate)

        def local(centre: float) -> tuple[float, int]:
            """(the line's height over the median of its own band, its bin)."""
            low, high = FILTERED_BAND
            median = float(np.median(spectrum[(f > low * centre) & (f < high * centre)]))
            near = np.flatnonzero(np.abs(f - centre) <= RATE_TOLERANCE_HZ)
            if median <= 0 or not len(near):
                return 0.0, 0
            k = int(near[np.argmax(spectrum[near])])
            return float(spectrum[k] / median), k

        line, k = local(baud)
        if line < MIN_LINE or local(baud / 2)[0] >= TWO_LEVEL_SHARE * line:
            return None
        peak = float(k)
        if 0 < k < len(spectrum) - 1:  # parabolic refinement, as in `dsp.sym_rate`
            a, b, c = spectrum[k - 1 : k + 2]
            if a - 2 * b + c != 0:
                peak = k + 0.5 * (a - c) / (a - 2 * b + c)
        return WeakClock(reason, peak * sample_rate / n, line)

    @staticmethod
    def four_level_grid(view: tuple | None) -> bool:
        """Does this eye show a steady four-level symbol grid? Its SNR must reach `MIN_DECISION_SNR_DB` in each half
        of the key-up on the one fitted clock, about half the symbols must be inner ones (`FOUR_LEVEL_SHARE`) and each
        level must hold `MIN_LEVEL_SHARE` of them."""
        if view is None:
            return False
        info, _, symbols = view
        levels = info["levels_hz"] - np.mean(info["levels_hz"])
        gap = float(np.min(np.diff(levels)))
        if gap <= 0 or len(symbols) < 8:
            return False
        decided = np.argmin(np.abs(symbols[:, None] - levels[None, :]), 1)
        if np.bincount(decided, minlength=4).min() < MIN_LEVEL_SHARE * len(symbols):
            return False
        lower, upper = FOUR_LEVEL_SHARE
        if not lower <= dsp.inner_share(symbols) <= upper:
            return False
        error = symbols - levels[decided]
        middle = len(symbols) // 2
        for part in (error[:middle], error[middle:]):
            rms = float(np.sqrt(np.mean(part**2)))
            if rms > 0 and 20 * math.log10(gap / 2 / rms) < MIN_DECISION_SNR_DB:
                return False
        return True

    def add_standard_view(self, eye: Eye, standard: tuple | None, sps: int) -> None:
        """The 2400 Bd standard view (the dPMR and NXDN48 receive filter) beside the plain RRC one: its picture, table
        row, histogram, `shaped_` values and which pulse fits better. Both ETSI TS 102 490 figure 12b and NXDN
        TS 1-A specify the same inverse-sinc receive correction for the symbol hold."""
        values, notes = eye.values, eye.notes
        notes.append(FILTER_NOTE_2400)
        self.add_nominal(values, NXDN48_NOMINAL)
        self.compare_nominal(values, values)
        if standard is None:
            return
        info, _, symbols = standard
        for key, digits in (("outer_hz", 1), ("inner_hz", 1), ("ratio", 4), ("eye_open", 3), ("eye_snr_db", 1)):
            values["shaped_" + key] = _clean(info[key], digits)
        table, density = self.render_views({STANDARD_VIEW: standard}, eye.radius, sps=sps, phase_column=True)
        eye.table["rows"].extend(table["rows"])
        eye.density.extend(density)
        eye.series.append({**self.histogram(symbols, eye.radius), "name": "histogram_" + STANDARD_VIEW})
        reliable = reliability(info["eye_snr_db"])[0]
        values["shaped_decisions_reliable"] = reliable
        if reliable:
            nominal_outer, nominal_inner = NXDN48_NOMINAL
            values["shaped_outer_vs_nominal_pct"] = _clean((info["outer_hz"] / nominal_outer - 1) * 100, 1)
            values["shaped_inner_vs_nominal_pct"] = _clean((info["inner_hz"] / nominal_inner - 1) * 100, 1)
        else:
            snr = info["eye_snr_db"]
            reading = f"{math.floor(snr * 10) / 10:.1f}" if math.isfinite(snr) else "unknown"
            notes.append(STANDARD_UNRELIABLE.format(snr=reading))
        fit = pulse.fit(info, eye.matched)
        values["pulse_fit"] = fit or "uncertain"
        if fit == pulse.PLAIN_RRC:
            notes.append(PLAIN_FITS_NOTE.format(plain=eye.matched["eye_open"], standard=info["eye_open"]))
        elif fit is None:
            notes.append(UNCERTAIN_NOTE)

    def run(self, audio: KeyAudio, *, near_gap: bool = False, progress=None, expect: bool = False) -> dict | Skipped:
        """Gate and measure. With `expect` (the owner forced a mode that shares this eye, like NXDN) a weak clock
        line does not stop the measurement: the stronger of the 2400 and 4800 Bd lines is taken. Without it, a weak
        clock that stands clear through the receive filter is measured when the eye confirms a four-level grid."""
        say = progress or (lambda frac: None)
        skipped, candidates, n_cap = self.select_clocks(audio, expect=expect)
        weak = skipped if isinstance(skipped, WeakClock) and not expect else None
        if skipped is not None and weak is None and not (expect and candidates):
            return skipped
        reading, line = candidates[0]
        baud = dsp.BAUD_2400 if weak else min(RATES, key=lambda b: abs(b - reading))
        sps = dsp.F4 // baud
        alpha = NXDN48_ALPHA if baud == dsp.BAUD_2400 else self.alpha
        rate = reading if line >= MIN_LINE else None  # a clock line under the gate is not a reading of the rate
        bb, analysed_s, capped = self.capped_baseband(audio, n_cap)
        say(0.0)
        offset, full, core = self.discriminator(bb)
        standard = self.fit_matched_eye(core, shaped_taps(sps), sps=sps) if baud == dsp.BAUD_2400 else None
        if weak:
            plain = self.fit_matched_eye(core, shaped_taps(sps, plain=True), sps=sps)
            if not (self.four_level_grid(standard) or self.four_level_grid(plain)):
                return Skipped(weak.reason)
            rate, line = weak.rate, clock_line(audio.core_freq[:n_cap], audio.rate, baud, RATE_TOLERANCE_HZ)
        eye = self.measure_eye(
            full, core, offset, rate, line, analysed_s, capped, near_gap, say, expect=expect, sps=sps, alpha=alpha
        )
        if isinstance(eye, Skipped):
            return eye
        eye.values["baud"] = baud
        if weak:
            eye.values["symbol_line_filtered"] = _clean(weak.filtered_line, 1)
            eye.notes.append(WEAK_CLOCK_NOTE.format(reason=weak.reason, line=weak.filtered_line))
        elif skipped is not None:
            eye.notes.append(
                f"The clock check reported {skipped.reason}. The {baud} Bd line, the higher of the 2400 and 4800 Bd "
                "lines, was measured anyway."
            )
        if eye.values.get("mode") == "preamble":
            eye.notes.append(PREAMBLE_NO_PROTOCOL_NOTE)
        elif baud == dsp.BAUD_2400 and eye.values.get("mode") == "4fsk":
            eye.values["protocol"] = NXDN48_PROTOCOL
            self.add_standard_view(eye, standard, sps)
        say(0.7)
        say(0.8)
        return self.finish_eye(eye, full, core, say, sps=sps, alpha=alpha)


_ANALYSER = GenericFsk4Analyser()


def run(audio: KeyAudio, *, near_gap: bool = False, progress=None, expect: bool = False) -> dict | Skipped:
    """Gate and measure a generic four-level FSK key-up (2400 or 4800 Bd)."""
    return _ANALYSER.run(audio, near_gap=near_gap, progress=progress, expect=expect)
