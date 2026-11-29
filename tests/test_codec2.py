"""The Codec 2 library loader and the decode against the `c2dec` reference tool. These skip cleanly without libcodec2 or
the Codec 2 command-line tools (the tools are used by tests only; the workbench never runs them)."""

import gzip
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy import signal

from workbench.analysis import keyup_audio
from workbench.analysis.stream import detect
from workbench.dsp import codec2, m17
from workbench.dsp import fsk4 as dsp

IQ = Path(__file__).parent / "fixtures" / "iq"
needs_library = pytest.mark.skipif(not codec2.available()[0], reason="libcodec2 not installed")
needs_tools = pytest.mark.skipif(
    shutil.which("c2dec") is None or shutil.which("c2enc") is None, reason="c2dec not installed"
)


def _plan(tmp_path, name="m17-155000-short", offset=50_000.0):
    raw = tmp_path / f"{name}.u8"
    raw.write_bytes(gzip.decompress((IQ / f"{name}.u8.gz").read_bytes()))
    det = detect(raw, 240_000, offset, threshold_db=10.0)
    heard = keyup_audio.load(det, det.keyups[0], raw)
    _, full = dsp.front_end(heard.bb[heard.a0 : heard.a1])
    return m17.voice_plan(m17.inspect(signal.resample_poly(full, 1, 4).astype(np.float32), dsp.IN_RATE))


@needs_library
def test_the_library_loads_with_the_sizes_the_decoder_relies_on():
    assert codec2.available() == (True, None)
    out = codec2.decode([bytes(8)] * 3 + [None], 3200)
    assert out.dtype == np.dtype("<i2") and len(out) == 4 * 160 and not out[3 * 160 :].any()
    assert len(codec2.decode([bytes(8), None], 1600)) == 2 * 320


@needs_library
def test_a_bad_frame_or_rate_is_refused():
    with pytest.raises(ValueError, match="8 bytes"):
        codec2.decode([bytes(7)], 3200)
    with pytest.raises(ValueError, match="3200 or 1600"):
        codec2.decode([bytes(8)], 2400)


def test_a_missing_library_gives_the_plain_reason_and_decode_raises_it(monkeypatch):
    monkeypatch.setattr(codec2, "_try", lambda name: None)
    codec2.reset()
    try:
        assert codec2.available() == (False, codec2.MISSING)
        with pytest.raises(RuntimeError, match="libcodec2"):
            codec2.decode([bytes(8)])
    finally:
        monkeypatch.undo()
        codec2.reset()


def test_a_library_with_other_frame_sizes_is_refused(monkeypatch):
    class Odd:
        def __getattr__(self, name):
            return lambda *a: 0

    monkeypatch.setattr(codec2, "_try", lambda name: Odd())
    monkeypatch.setattr(codec2, "_bind", lambda lib: None)
    codec2.reset()
    try:
        assert codec2.available() == (False, codec2.UNEXPECTED)
    finally:
        monkeypatch.undo()
        codec2.reset()


_FRESH = (
    "import sys, numpy as np\n"
    "from workbench.dsp import codec2\n"
    "data = open(sys.argv[1], 'rb').read()\n"
    "frames = [data[i:i + 8] for i in range(0, len(data), 8)]\n"
    "sys.stdout.buffer.write(codec2.decode(frames, int(sys.argv[2])).tobytes())\n"
)


def _fresh_decode(bits: Path, rate: int) -> bytes:
    """Decode in a new interpreter: the first decode in a process matches the reference tool bit for bit."""
    done = subprocess.run([sys.executable, "-I", "-c", _FRESH, str(bits), str(rate)], capture_output=True, check=True)
    return done.stdout


@needs_library
@needs_tools
def test_3200_matches_c2dec_bit_for_bit_in_a_fresh_process(tmp_path):
    plan = _plan(tmp_path)
    assert plan.rate == 3200 and plan.missing == 0
    bits = tmp_path / "voice.bit"
    bits.write_bytes(b"".join(plan.slots))
    subprocess.run(["c2dec", "3200", str(bits), str(tmp_path / "ref.raw")], check=True, capture_output=True)
    assert _fresh_decode(bits, 3200) == (tmp_path / "ref.raw").read_bytes()


@needs_library
@needs_tools
def test_in_process_the_20_ms_levels_stay_within_a_db_of_c2dec(tmp_path):
    plan = _plan(tmp_path)
    bits = tmp_path / "voice.bit"
    bits.write_bytes(b"".join(plan.slots))
    subprocess.run(["c2dec", "3200", str(bits), str(tmp_path / "ref.raw")], check=True, capture_output=True)
    reference = np.fromfile(tmp_path / "ref.raw", dtype="<i2").astype(float)
    codec2.decode(plan.slots, 3200)  # a first decode in this process moves the random phase for the next
    ours = codec2.decode(plan.slots, 3200).astype(float)

    def levels(x):
        blocks = x.reshape(-1, 160)
        return 20 * np.log10(np.maximum(np.sqrt((blocks**2).mean(axis=1)), 1.0))

    assert len(ours) == len(reference)
    assert np.mean(np.abs(levels(ours) - levels(reference)) <= 1.0) >= 0.9
    assert 20 * np.log10(ours.std() / reference.std()) == pytest.approx(0, abs=0.5)


@needs_library
@needs_tools
def test_1600_round_trips_through_c2enc_and_matches_c2dec(tmp_path):
    plan = _plan(tmp_path)
    source = codec2.decode(plan.slots, 3200)
    raw = tmp_path / "speech.raw"
    raw.write_bytes(source.tobytes())
    bits = tmp_path / "voice1600.bit"
    subprocess.run(["c2enc", "1600", str(raw), str(bits)], check=True, capture_output=True)
    subprocess.run(["c2dec", "1600", str(bits), str(tmp_path / "ref.raw")], check=True, capture_output=True)
    assert _fresh_decode(bits, 1600) == (tmp_path / "ref.raw").read_bytes()


def test_finding_the_library_starts_no_external_command(monkeypatch):
    """ctypes.util.find_library runs ldconfig, gcc and ld; the loader must not (AGENTS.md: no other commands)."""

    def forbidden(*args, **kwargs):
        raise AssertionError("an external command was started")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr("os.system", forbidden)
    codec2.reset()
    try:
        available, reason = codec2.available()
        assert available or reason == codec2.MISSING
        monkeypatch.setattr(codec2, "_try", lambda name: None)  # and cleanly missing when nothing loads
        codec2.reset()
        assert codec2.available() == (False, codec2.MISSING)
    finally:
        monkeypatch.undo()
        codec2.reset()


def test_a_library_with_the_wrong_sizes_is_passed_over_for_the_next_candidate(monkeypatch):
    class Bare:  # loads, but has no codec2_* symbols, so _checked refuses it
        pass

    present = codec2.available()[0]
    real = codec2._try
    seen = []

    def fake(name):
        seen.append(name)
        return Bare() if len(seen) == 1 else real(name)

    monkeypatch.setattr(codec2, "_try", fake)
    codec2.reset()
    try:
        assert codec2.available()[0] is present
    finally:
        monkeypatch.undo()
        codec2.reset()
