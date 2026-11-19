import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from workbench.recorder.fallback import build_argv, capture, classify_rtl


def test_argv_is_fixed_and_auto_is_zero():
    assert build_argv(433350000, 240000, "auto", -12, 240000, "-") == [
        "rtl_sdr",
        "-f",
        "433350000",
        "-s",
        "240000",
        "-g",
        "0",
        "-p",
        "-12",
        "-b",
        "32768",
        "-n",
        "240000",
        "-",
    ]
    assert build_argv(433350000, 240000, 28.8, 0, 1, "-")[6] == "28.8"
    assert build_argv(433350000, 240000, 28.0, 0, 1, "-")[6] == "28"


@pytest.mark.parametrize(
    ("stderr", "user_stop", "nbytes", "rc", "elapsed", "max_s", "expected"),
    [
        ("No supported devices found", False, 0, 1, 0.4, 30, "Dongle missing"),
        ("Failed to open rtlsdr device", False, 0, 1, 0.4, 30, "Dongle missing"),
        ("usb_claim_interface error -6\nFailed to open", False, 0, 1, 0.4, 30, "Dongle busy"),
        ("No space left on device", False, 100, 1, 0.4, 30, "Disk full"),
        ("read failed", False, 0, 1, 0.4, 30, "rtl_sdr exited early"),
        ("", False, 10000, 1, 1, 30, "rtl_sdr exited early"),
        ("", False, 0, 0, 0.4, 30, "rtl_sdr wrote nothing"),
        ("", True, 0, -15, 2, 30, None),
        ("", False, 2000000, 0, 10, 10, None),
        ("", False, 2000000, 1, 10, 10, None),
    ],
)
def test_classify(stderr, user_stop, nbytes, rc, elapsed, max_s, expected):
    result = classify_rtl(stderr, user_stop=user_stop, nbytes=nbytes, returncode=rc, elapsed=elapsed, max_s=max_s)
    if expected is None:
        assert result is None
    else:
        assert result.startswith(expected)
        assert stderr not in result or not stderr


def test_fallback_copies_stdout_and_keeps_stderr(tmp_path, monkeypatch):
    fake = tmp_path / "rtl_sdr"
    fake.write_text(
        f"#!{sys.executable}\nimport os\nassert __import__('sys').argv[-1] == '-'\n"
        "os.write(1, bytes([0, 255, 127, 128]))\nos.write(2, b'fake dongle')\n"
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    iq = tmp_path / "iq.u8"
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "workbench.recorder",
            "--source",
            "rtl_sdr",
            "--freq",
            "433350000",
            "--rate",
            "240000",
            "--gain",
            "auto",
            "--ppm",
            "0",
            "--dagc",
            "on",
            "--max-samples",
            "2",
            str(iq),
        ],
        capture_output=True,
        check=True,
        timeout=5,
    )
    assert iq.read_bytes() == bytes([0, 255, 127, 128])
    assert result.stderr == b"fake dongle"
    rec = json.loads((tmp_path / "rec.json").read_text())
    assert rec["samples"] == 2
    assert rec["clip_samples"] == 2
    assert rec["clip_frac_1s"] == 0.5
    assert rec["source"] == "rtl_sdr"
    assert rec["digital_agc"] is False
    assert rec["state"] == "stopped"


@pytest.mark.parametrize(("exit_code", "diagnostics"), [(1, ""), (0, "Library error -1, exiting...")])
def test_stop_after_fallback_failure_keeps_the_error(tmp_path, monkeypatch, exit_code, diagnostics):
    fake = tmp_path / "rtl_sdr"
    fake.write_text(
        f"#!{sys.executable}\nimport os\nos.write(1, b'0123')\nos.write(2, {diagnostics.encode()!r})\n"
        f"raise SystemExit({exit_code})\n"
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    processes = []
    popen = subprocess.Popen

    def launch(*args, **kwargs):
        child = popen(*args, **kwargs)
        processes.append(child)
        return child

    monkeypatch.setattr("workbench.recorder.fallback.subprocess.Popen", launch)
    args = SimpleNamespace(freq=433350000, rate=240000, gain="auto", ppm=0, max_samples=2400000)
    output = bytearray()

    def write(data):
        output.extend(data)
        return len(data)

    with pytest.raises(RuntimeError, match="rtl_sdr exited early"):
        capture(args, write, lambda: processes[0].returncode is not None)
    assert output == b"0123"
