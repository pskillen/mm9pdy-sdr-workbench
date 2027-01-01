"""One archived D890 session. All four cuts run in Detect, without an external decoder."""

import csv
import gzip
import io
import json

import numpy as np
import pytest

from tests.conftest import FIXTURES
from tests.fsk4_helpers import analyse_to, whole
from workbench.analysis.builtins import DIGITAL_MODES
from workbench.sdk import synthetic
from workbench.store.export import build_results, keyups_csv


def _cut(mode):
    base = FIXTURES / f"d890-round1-{mode}"
    meta = json.loads(base.with_suffix(".json").read_text())
    assert meta["sample_rate"] == 240000 and meta["offset_hz"] == 60000
    return np.frombuffer(gzip.decompress(base.with_suffix(".u8.gz").read_bytes()), "u1")


@pytest.fixture(scope="module")
def mixed(tmp_path_factory):
    cuts = [_cut(mode) for mode in ("fm", "nxdn48", "nxdn96", "dmr")]
    cuts.append(synthetic.p25_voice(2, rf_hz=60000))
    return analyse_to(tmp_path_factory.mktemp("round1"), np.concatenate(cuts), offset_hz=60000)


def test_d890_detects_each_mode_and_rejects_fm(mixed):
    for mode in DIGITAL_MODES:
        results, _ = whole(mixed, analyser=mode)
        assert (
            sorted(results) == {"dmr": ["4"], "dpmr": [], "m17": [], "nxdn": ["2", "3"], "p25": ["5"], "ysf": []}[mode]
        )
    dmr = whole(mixed, analyser="dmr")[0]["4"]["values"]
    assert dmr["dmr_sync_found"] and dmr["dmr_lc_ok"] and dmr["ber_est"] == 0
    assert (dmr["outer_hz"], dmr["inner_hz"]) == pytest.approx((1817, 607), rel=0.03)


@pytest.mark.parametrize(
    "number,rate,frames,outer,inner,snr,ber",
    [("2", 48, 46, 1000.5, 329.9, 21.0, 0), ("3", 96, 123, 2307.8, 771.7, 24.8, 0.01031)],
)
def test_d890_nxdn_readings(mixed, number, rate, frames, outer, inner, snr, ber):
    v = whole(mixed, analyser="nxdn")[0][number]["values"]
    assert v["nxdn_shaping"] == "spec" and v["nxdn_rate"] == rate
    assert v["nxdn_frames"] == v["nxdn_frames_expected"] == frames
    assert (v["outer_hz"], v["inner_hz"]) == pytest.approx((outer, inner), rel=0.05)
    assert v["eye_snr_db"] == pytest.approx(snr, abs=1)
    assert v["ber_est"] == pytest.approx(ber, abs=0.00001)


def test_export_has_protocol_eyes_only_on_matching_rows(mixed):
    rows = list(csv.DictReader(io.StringIO(keyups_csv(build_results(mixed, 1)))))
    assert len(rows) == 5
    for mode in ("p25", "nxdn"):
        results, _ = whole(mixed, analyser=mode)
        for row in rows:
            values = results.get(row["n"], {}).get("values", {})
            for key in ("outer_hz", "inner_hz", "ratio", "eye_open", "eye_snr_db"):
                cell = row[f"{mode}_{key}"]
                if values:
                    assert float(cell) == values[key]
                else:
                    assert cell == ""
    assert [r["nxdn_rate"] for r in rows] == ["", "48", "96", "", ""]


def test_d890_nxdn96_disagreements_are_in_first_facch1(mixed):
    v = whole(mixed, analyser="nxdn")[0]["3"]["values"]
    assert v["nxdn_sacch_ok"] == 93 and v["nxdn_facch1_ok"] == 126
    assert v["nxdn_sacch_excluded"] == v["nxdn_zero_sacch"] == 30
    assert v["ber_errors"] == v["nxdn_facch1_first_errors"] == 280
    assert v["nxdn_facch1_second_errors"] == v["nxdn_sacch_errors"] == 0
    assert v["ber_bits"] == 27168
