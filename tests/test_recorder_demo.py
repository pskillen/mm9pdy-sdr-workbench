import json
import subprocess
import sys
import time

import pytest


@pytest.mark.parametrize("loop_file", [False, True])
def test_demo_for_one_second(tmp_path, loop_file):
    iq = tmp_path / "iq.u8"
    command = [
        sys.executable,
        "-I",
        "-m",
        "workbench.recorder",
        "--source",
        "demo",
        "--freq",
        "433350000",
        "--rate",
        "240000",
        "--gain",
        "auto",
        "--ppm",
        "0",
        "--dagc",
        "off",
        "--max-samples",
        "240000",
    ]
    if loop_file:
        demo = tmp_path / "demo.u8"
        demo.write_bytes(bytes([5, 10, 0, 255, 127, 128]))
        command.extend(["--demo-iq", str(demo)])
    started = time.monotonic()
    subprocess.run([*command, str(iq)], check=True, timeout=10)
    assert time.monotonic() - started >= 1
    assert iq.stat().st_size == 480000
    rec = json.loads((tmp_path / "rec.json").read_text())
    assert rec["samples"] == 240000
    assert rec["gaps"] == []
    assert rec["error"] is None
    assert rec["first_buffer_unix"] > time.time() - 10
    if loop_file:
        assert iq.read_bytes() == demo.read_bytes() * 80000
        assert rec["clip_samples"] == 160000


@pytest.mark.parametrize("data", [b"", b"\x00"])
def test_demo_rejects_incomplete_iq_input(tmp_path, data):
    demo = tmp_path / "demo.u8"
    demo.write_bytes(data)
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "workbench.recorder",
            "--source",
            "demo",
            "--freq",
            "433350000",
            "--rate",
            "240000",
            "--gain",
            "auto",
            "--ppm",
            "0",
            "--dagc",
            "off",
            "--max-samples",
            "2",
            "--demo-iq",
            str(demo),
            str(tmp_path / "iq.u8"),
        ],
        check=False,
        capture_output=True,
        timeout=5,
    )
    assert result.returncode == 1
    assert b"complete I and Q samples" in result.stderr
