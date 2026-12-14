"""DTMF digit analysis of the shared FM discriminator. See dtmf.md."""

from workbench.analysis.declare import units, value
from workbench.analysis.result import make_result, source_sha256
from workbench.dsp import dtmf

NAME = "dtmf"
VERSION = "1.0.0"
SCOPE = "keyup"
SHA256 = source_sha256(__file__)
SUMMARY = "Finds DTMF digits in FM audio. Off unless the project turns it on."
OPTIONS = ()
VALUES = {
    "dtmf_digits": value(None, "Detected DTMF digits in time order."),
    "dtmf_count": value(None, "Number of detected DTMF digits."),
}


def run(key, *, expect=False):
    digits = dtmf.detect(key.core_freq - key.offset, key.rate, key.t0 + key.a0 / key.rate)
    notes = []
    if key.truncated_s is not None:
        notes.append(f"Only the first {key.truncated_s:.0f} s of this key-up were analysed.")
    if any(d.edge_truncated for d in digits):
        notes.append("A digit touches the edge of the analysed audio and may be cut off.")
    if any(d.uncertain for d in digits):
        notes.append("Some digits have uncertain measurements.")
    rows = [
        [
            d.digit,
            d.start_s,
            d.end_s,
            d.end_s - d.start_s,
            d.low_hz,
            d.high_hz,
            d.twist_db,
            d.edge_truncated,
            d.uncertain,
        ]
        for d in digits
    ]
    return make_result(
        NAME,
        VERSION,
        SHA256,
        SCOPE,
        values={"dtmf_digits": "".join(d.digit for d in digits), "dtmf_count": len(digits)},
        units=units(VALUES),
        table={
            "columns": [
                "digit",
                "start_s",
                "end_s",
                "duration_s",
                "low_hz",
                "high_hz",
                "twist_db",
                "edge_truncated",
                "uncertain",
            ],
            "rows": rows,
        },
        notes=notes,
    )
