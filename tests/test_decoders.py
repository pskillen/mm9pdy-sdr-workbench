"""The DMR voice decoder contract: the config setting, the placeholders, every way the program can fail, and the
alignment of the audio with the frames file."""

import hashlib
import io
import json
import os
import re
import time
import wave

import numpy as np
import pytest

from tests.decoder_helpers import fake_decoder, frames_file, setting, write_config
from workbench import decoders
from workbench.config import ConfigError, load_config
from workbench.decoders import DecoderError


def test_a_good_setting_is_normalised_with_the_default_timeout(tmp_path):
    script = fake_decoder(tmp_path)
    assert decoders.validate_dmr(setting(script)) == {"argv": [str(script), "{frames}", "{wav}"], "timeout_s": 60}
    assert decoders.validate_dmr(setting(script, 5))["timeout_s"] == 5


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda s, p: "text", "must be a JSON object"),
        (lambda s, p: {**s, "shell": True}, "unknown key shell"),
        (lambda s, p: {"argv": []}, "argv must be a list"),
        (lambda s, p: {"argv": ["prog", "{frames}", "{wav}"]}, "absolute path"),
        (lambda s, p: {"argv": [str(p / "missing"), "{frames}", "{wav}"]}, "not an existing file"),
        (lambda s, p: {"argv": [str(p), "{frames}", "{wav}"]}, "not an existing file"),
        (lambda s, p: {"argv": [s["argv"][0], "{wav}"]}, "{frames}"),
        (lambda s, p: {"argv": [s["argv"][0], "{frames}"]}, "{wav}"),
        (lambda s, p: {**s, "timeout_s": 0}, "timeout_s"),
        (lambda s, p: {**s, "timeout_s": True}, "timeout_s"),
        (lambda s, p: {**s, "timeout_s": 100000}, "timeout_s"),
    ],
)
def test_a_bad_setting_says_what_is_wrong(tmp_path, change, message):
    good = setting(fake_decoder(tmp_path))
    with pytest.raises(ValueError, match=re.escape(message)):
        decoders.validate_dmr(change(good, tmp_path))


def test_a_program_that_is_not_executable_is_refused(tmp_path):
    script = fake_decoder(tmp_path)
    script.chmod(0o644)
    with pytest.raises(ValueError, match="not executable"):
        decoders.validate_dmr(setting(script))


def test_the_config_loads_and_validates_the_setting(tmp_path):
    script = fake_decoder(tmp_path)
    path = write_config(tmp_path / "config.json", decoders={"dmr": setting(script)}, public_url=None)
    assert load_config(path).decoders == {"dmr": {"argv": [str(script), "{frames}", "{wav}"], "timeout_s": 60}}
    assert load_config(write_config(tmp_path / "none.json")).decoders == {}


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("dmr", "decoders must be a JSON object"),
        ({"gsm": {}}, "Unknown decoders key: gsm"),
        ({"nxdn": {}}, "decoders.nxdn: argv must be a list"),
        ({"dmr": {"argv": ["/nonexistent/prog", "{frames}", "{wav}"]}}, "decoders.dmr: argv"),
    ],
)
def test_a_bad_config_is_a_config_error(tmp_path, value, message):
    with pytest.raises(ConfigError, match=re.escape(message)):
        load_config(write_config(tmp_path / "config.json", decoders=value))


def test_frames_become_slots_with_none_for_an_erasure(tmp_path):
    slots = decoders.read_frames(frames_file(tmp_path / "1.frames", ".x."))
    assert slots == [bytes([0]) * 9, None, bytes([2]) * 9]


@pytest.mark.parametrize("data", [b"", b"\x00" * 11, b"\x07" + bytes(9)])
def test_a_damaged_frames_file_is_refused(tmp_path, data):
    (tmp_path / "1.frames").write_bytes(data)
    with pytest.raises(DecoderError):
        decoders.read_frames(tmp_path / "1.frames")


def test_the_placeholders_are_filled_inside_any_argument(tmp_path):
    marker = tmp_path / "args.json"
    script = tmp_path / "echo-args"
    script.write_text(
        "#!/usr/bin/env python3\nimport json, sys, wave\n"
        f"json.dump(sys.argv[1:], open({str(marker)!r}, 'w'))\n"
        "w = wave.open(sys.argv[2].split('=')[1], 'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)\n"
        "w.writeframes(bytes(320)); w.close()\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    frames = frames_file(tmp_path / "7.frames", "..")
    run = decoders.validate_dmr({"argv": [str(script), "--in={frames}", "--out={wav}", "tag-{frames}-end", "plain"]})
    decoded = decoders.run_dmr(run, frames)
    given = json.loads(marker.read_text())
    assert given[0] == f"--in={frames}" and given[2] == f"tag-{frames}-end" and given[3] == "plain"
    assert given[1].startswith("--out=") and given[1].endswith("voice.wav") and str(frames) not in given[1]
    assert len(decoded.pcm) == 320 and decoded.pcm.any() == 0


def test_a_good_decoder_gives_one_tone_per_frame_and_silence_for_an_erasure(tmp_path):
    frames = frames_file(tmp_path / "1.frames", "..x.")
    decoded = decoders.run_dmr(decoders.validate_dmr(setting(fake_decoder(tmp_path))), frames)
    assert len(decoded.pcm) == 4 * 160 and decoded.slots[2] is None and decoded.slots[3] is not None
    blocks = decoded.pcm.reshape(4, 160)
    assert [bool(np.abs(block).max() > 1000) for block in blocks] == [True, True, False, True]
    assert "decoded 4 frames" in decoded.stderr
    with wave.open(io.BytesIO(decoded.wav)) as wav:
        assert wav.getframerate() == 8000


@pytest.mark.parametrize(
    ("mode", "timeout", "reason"),
    [
        ("exit", 30, "exited with code 3"),
        ("hang", 0.5, "did not finish within 0.5 s"),
        ("wrong-rate", 30, "mono, 16-bit, 16000 Hz"),
        ("stereo", 30, "stereo, 16-bit, 8000 Hz"),
        ("no-output", 30, "finished without writing the WAV"),
        ("garbage", 30, "not a WAV the workbench can read"),
    ],
)
def test_every_failure_has_its_own_plain_reason(tmp_path, mode, timeout, reason):
    frames = frames_file(tmp_path / "1.frames", "...")
    run = decoders.validate_dmr(setting(fake_decoder(tmp_path, mode), timeout))
    with pytest.raises(DecoderError) as caught:
        decoders.run_dmr(run, frames)
    assert reason in str(caught.value) and f"fake-dmr-{mode}" in str(caught.value)
    if mode == "exit":
        assert "no good" in caught.value.stderr


def test_a_program_that_disappears_after_validation_could_not_be_started(tmp_path):
    script = fake_decoder(tmp_path)
    run = decoders.validate_dmr(setting(script))
    script.unlink()
    with pytest.raises(DecoderError, match="could not be started"):
        decoders.run_dmr(run, frames_file(tmp_path / "1.frames", "."))


def test_the_error_output_is_cut_to_the_last_4_kb(tmp_path):
    script = tmp_path / "noisy"
    script.write_text("#!/usr/bin/env python3\nimport sys\nsys.stderr.write('a' * 20000 + 'END')\nsys.exit(1)\n")
    script.chmod(0o755)
    run = decoders.validate_dmr({"argv": [str(script), "{frames}", "{wav}"]})
    with pytest.raises(DecoderError) as caught:
        decoders.run_dmr(run, frames_file(tmp_path / "1.frames", "."))
    assert len(caught.value.stderr) == 4096 and caught.value.stderr.endswith("END")


def test_audio_of_the_wrong_length_is_cut_or_padded_to_the_frames():
    pcm = np.ones(500, np.int16)
    padded, note = decoders.align(pcm, 4)
    assert len(padded) == 640 and padded[499] == 1 and padded[500] == 0 and "padded" in note
    cut, note = decoders.align(pcm, 2)
    assert len(cut) == 320 and "cut" in note
    same, note = decoders.align(np.ones(320, np.int16), 2)
    assert len(same) == 320 and note is None


def test_the_program_hash_is_the_files_sha256(tmp_path):
    script = fake_decoder(tmp_path)
    run = decoders.validate_dmr(setting(script))
    assert decoders.program_sha256(run) == hashlib.sha256(script.read_bytes()).hexdigest()
    assert decoders.program_name(run) == "fake-dmr-ok"


def test_a_flood_of_output_is_cut_to_the_last_4_kb_of_each_stream(tmp_path):
    run = decoders.validate_dmr(setting(fake_decoder(tmp_path, "flood"), 30))
    decoded = decoders.run_dmr(run, frames_file(tmp_path / "1.frames", ".."))
    assert len(decoded.stderr) <= 4096 and "ERR-END" in decoded.stderr.splitlines()[-2:]
    assert len(decoded.stdout) <= 4096 and decoded.stdout.endswith("OUT-END")


def test_a_relative_frames_path_reaches_the_decoder_as_an_absolute_one(tmp_path, monkeypatch):
    frames_file(tmp_path / "rel.frames", "..")
    run = decoders.validate_dmr(setting(fake_decoder(tmp_path), 30))
    monkeypatch.chdir(tmp_path)
    assert len(decoders.run_dmr(run, __import__("pathlib").Path("rel.frames")).pcm) == 320


def test_audio_of_another_length_comes_back_aligned_with_a_note(tmp_path):
    run = decoders.validate_dmr(setting(fake_decoder(tmp_path, "short"), 30))
    decoded = decoders.run_dmr(run, frames_file(tmp_path / "1.frames", "......."))
    assert len(decoded.pcm) == 7 * 160 and "padded" in decoded.note


def test_a_timeout_also_stops_what_the_decoder_started(tmp_path, monkeypatch):
    marker = tmp_path / "child.pid"
    monkeypatch.setenv("FAKE_DECODER_PIDFILE", str(marker))
    run = decoders.validate_dmr(setting(fake_decoder(tmp_path, "hang-child"), 1))
    with pytest.raises(DecoderError, match="did not finish"):
        decoders.run_dmr(run, frames_file(tmp_path / "1.frames", "."))
    pid = int(marker.read_text())
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
