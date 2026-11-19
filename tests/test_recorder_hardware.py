import json
import os
import subprocess
import sys

import pytest


@pytest.mark.hardware
@pytest.mark.skipif(os.environ.get("WORKBENCH_HARDWARE") != "1", reason="Requires explicit access to an RTL-SDR")
def test_librtlsdr_capture_is_gapless(tmp_path):
    iq = tmp_path / "iq.u8"
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "workbench.recorder",
            "--source",
            "librtlsdr",
            "--freq",
            "433350000",
            "--rate",
            "240000",
            "--gain",
            "28",
            "--ppm",
            "0",
            "--dagc",
            "on",
            "--max-samples",
            "720000",
            str(iq),
        ],
        check=True,
        timeout=15,
    )
    rec = json.loads((tmp_path / "rec.json").read_text())
    assert rec["source"] == "librtlsdr"
    assert rec["digital_agc"] is True
    assert rec["samples"] == 720000
    assert rec["gaps"] == []
    assert iq.stat().st_size == 1440000
