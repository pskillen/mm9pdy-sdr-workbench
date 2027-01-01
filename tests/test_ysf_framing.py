"""Exercise the receive chain with the independent wire encoder."""

import numpy as np
import pytest

from tests.reference_ysf import frame
from workbench.dsp import ysf


@pytest.mark.parametrize("dt", range(4))
def test_checked_header_and_terminator(dt):
    for fi in (0, 2):
        air = frame(fi, dt, narrow=True, dg=0)
        (result,) = ysf.inspect(air)
        assert result["fi"] == fi and result["dt"] == dt and result["narrow"] and result["dg_id"] == 0
        assert result["dst"] == "ALL" and result["src"] == "MM9PDY"
        assert result["downlink"] == "GB3GL" and result["uplink"] == "GB3CS"
        assert result["csd_ok"] == 2 and result["fich_errors"] == 0
        assert len(bytes.fromhex(result["air_hex"])) == 120


def test_tolerates_errors_but_requires_fich_crc_and_checks_each_csd():
    air = frame(0, bad_csd=True)
    air[1] ^= 3
    air[21] ^= 1
    (result,) = ysf.inspect(air)
    assert result["sync_errors"] == 2 and result["fich_errors"] == 1
    assert result["csd_failed"] == 1 and "src" not in result and "dst" not in result
    assert result["uplink"] == "GB3CS"
    assert not ysf.inspect(frame(0, bad_fich=True))
    air[4] ^= 3
    assert not ysf.inspect(air)


def test_short_and_incomplete_frames():
    air = frame()
    assert not ysf.inspect(air[:119])
    (result,) = ysf.inspect(air[:120])
    assert not result["complete"] and "air_hex" not in result and "dst" not in result


def test_late_entry_and_slot_types():
    results = ysf.inspect(np.concatenate([frame(fn=n) for n in range(6)]))
    assert [r["start"] for r in results] == [480 * i for i in range(6)]
    assert results[0]["dst"] == "ALL" and "src" not in results[0]
    assert results[1]["src"] == "MM9PDY" and results[2]["downlink"] == "GB3GL"
    assert results[3]["uplink"] == "GB3CS" and not results[4]["csd_ok"]
    assert ysf.inspect(frame(dt=0))[0]["src"] == "MM9PDY"
    assert ysf.inspect(frame(dt=1))[0]["src"] == "MM9PDY"
    assert not ysf.inspect(frame(dt=3))[0]["csd_ok"]
    assert ysf.inspect(frame(cm=1, dst="1234567890"))[0]["dst"] == "1234567890"
