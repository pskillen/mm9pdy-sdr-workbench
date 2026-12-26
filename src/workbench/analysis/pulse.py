"""Which transmit pulse a four-level key-up fits, judged from two receive views of the same key-up.

NXDN48, NXDN96 and dPMR specify a root-raised cosine times sin(x)/x on transmit, read through a root-raised cosine
divided by sinc (the standard view). Some radios send a plain root-raised cosine instead, which a plain RRC receive
filter reads. The NXDN analyser and the generic 2400 Bd eye both ask the question, so the rule lives here once.
"""

from __future__ import annotations

TIE_OPEN = 0.03  # eye-open difference under which two views count as equally open
MIN_SHAPING_SNR_DB = 6.0  # under this neither eye says anything about the shape
MIN_SHAPING_OPEN = 0.2  # nor does a better eye that is this closed

STANDARD = "standard"
PLAIN_RRC = "plain_rrc"


def fit(standard: dict, plain: dict) -> str | None:
    """`STANDARD` or `PLAIN_RRC`, whichever view has the more open eye, or None when the evidence cannot say: the
    openings are within `TIE_OPEN`, or the better eye is under `MIN_SHAPING_SNR_DB` or `MIN_SHAPING_OPEN`.

    Each argument is an eye's measurements (`eye_open`, `eye_snr_db`). A larger eye compares two hypotheses only:
    it does not prove the transmitter's pulse."""
    gap = plain["eye_open"] - standard["eye_open"]
    best = plain if gap > TIE_OPEN else standard
    if abs(gap) <= TIE_OPEN or best["eye_snr_db"] < MIN_SHAPING_SNR_DB or best["eye_open"] < MIN_SHAPING_OPEN:
        return None
    return PLAIN_RRC if gap > 0 else STANDARD
