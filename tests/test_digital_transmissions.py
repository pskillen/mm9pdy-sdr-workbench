"""Independent frame synchronization on the capture clock."""

import json
import wave

import numpy as np
import pytest

from tests.decoder_helpers import fake_decoder, setting
from tests.fsk4_helpers import build_run, lab_tables, load
from tests.test_m17_voice import _result, _setup, _stream
from workbench import decoders
from workbench.analysis import keyup_audio, worker
from workbench.analysis.builtins import dmr, m17, nxdn, p25
from workbench.analysis.stream import WINDOW_AUDIO, detect
from workbench.dsp import codec2
from workbench.dsp import m17 as dsp_m17
from workbench.sdk import synthetic

FS = 240_000
MODES = pytest.mark.parametrize("mode", ["p25", "nxdn48", "nxdn96"])


def _call(mode, repeats, pad, *, seed=1, level=1, late=False, **call):
    if mode == "p25":
        frames = synthetic.p25_frames(repeats, header=not late, seed=seed, src=1000 + seed, **call)
        iq = synthetic.p25_voice(frames=frames, pad=pad, seed=seed)
        baud, voice_label, records = 4800, "LDU1", repeats * 18
    else:
        rate = int(mode[4:])
        frames = synthetic.nxdn_frames(repeats, mode=2, header=not late, seed=seed, src=1000 + seed, **call)
        if rate == 96:
            control = synthetic.nxdn_frames(0, mode=2, src=1000 + seed)[0]
            # Half-rate voice alternates with a signalling frame at the 4800 Bd rate.
            frames = [slot for frame in frames for slot in ((frame, control) if frame[0] == "V" else (frame,))]
        # Plain RRC: a short spec-shaped NXDN48 over can have too weak a 2400 Bd line for the clock gate (gap, see the
        # nxdn feature doc); these tests are about timing and joined overs, not the gate.
        iq = synthetic.nxdn_voice(rate=rate, frames=frames, pad=pad, seed=seed, plain_rrc=True)
        baud, voice_label, records = rate * 50, "V", repeats * 16
    first = next(i for i, (kind, _) in enumerate(frames) if kind == voice_label)
    onset = pad + (24 + sum(len(dibits) for _, dibits in frames[:first])) / baud
    edge = 2 * round(pad * FS)
    iq[edge:-edge] = np.rint(127.5 + (iq[edge:-edge].astype(float) - 127.5) * level).astype(np.uint8)
    return iq, onset, records, len(frames)


def _load(tmp_path, iq, *, whole_capture=False):
    path = tmp_path / "digital.u8"
    iq.tofile(path)
    det = detect(path, FS, 50_000.0, threshold_db=10.0, whole_capture=whole_capture, hang_s=1.0)
    assert len(det.keyups) == 1
    return keyup_audio.load(det, det.keyups[0], path)


@MODES
@pytest.mark.parametrize("pad", [0.2, 0.5])
def test_p25_and_nxdn_decode_late_entry_with_dead_air(tmp_path, mode, pad):
    iq, onset, records, frame_count = _call(mode, 2, pad, late=True)
    audio = _load(tmp_path, iq, whole_capture=True)
    analyser = p25 if mode == "p25" else nxdn
    result = analyser.run(audio, expect=True, n=1, frames_dir=tmp_path / "frames")
    described = json.loads((tmp_path / "frames" / "1.json").read_text())
    assert result["values"][f"{analyser.NAME}_frames"] == frame_count
    assert described["frames"] == records and described["erasures"] == 0
    assert described["t0"] == pytest.approx(onset, abs=0.001)


@MODES
@pytest.mark.parametrize("count", [2, 3])
def test_p25_and_nxdn_decode_each_joined_over(tmp_path, mode, count, monkeypatch):
    parts, expected = [], []
    length = 0
    for i in range(count):
        iq, onset, records, frames = _call(mode, i + 3, 0.2, seed=i + 1, level=[1.0, 0.6, 0.8][i])
        expected.append((length / FS + onset, records, frames))
        shift = synthetic.noise((17 + 19 * i) / FS, seed=i + 9)
        length += (len(iq) + len(shift)) // 2
        parts.extend([iq, shift])
    audio = _load(tmp_path, np.concatenate(parts))
    analyser = p25 if mode == "p25" else nxdn
    record = decoders.MODES[analyser.NAME]["record"]
    decoder = decoders.validate(analyser.NAME, setting(fake_decoder(tmp_path, record=record), 30))
    folder = tmp_path / analyser.NAME
    calls = []
    decode = decoders.run

    def track(*args):
        calls.append(args[1])
        return decode(*args)

    monkeypatch.setattr(decoders, "run", track)
    result = analyser.run(audio, n=1, frames_dir=folder, voice_dir=folder, decoder=decoder)
    keyup_t0 = audio.t0 + audio.a0 / audio.rate
    overs = result["voice_map"]["transmissions"]
    assert len(overs) == len(calls) == count
    assert calls[0] == folder / "1.frames"
    assert result["values"][f"{analyser.NAME}_frames"] == expected[0][2]
    assert result["values"][f"{analyser.NAME}_src"] == 1001
    assert result["values"]["voice_frames"] == expected[0][1]
    assert (folder / "k01-voice.wav").is_file()
    payload_offset = p25.VOICE_PAYLOAD_OFFSET_S if mode == "p25" else nxdn.VOICE_PAYLOAD_OFFSET_S[int(mode[4:])]
    for over, (onset, records, _) in zip(overs, expected, strict=True):
        per_over = folder / "transmissions" / "k01" / over["id"]
        description = json.loads((per_over / "1.json").read_text())
        assert (per_over / "1.frames").stat().st_size == records * record
        assert over["frames"] == records and over["frames_missing"] == 0 and over["reason"] is None
        assert over["voice_t0_s"] == pytest.approx(onset + payload_offset, abs=0.001)
        assert keyup_t0 + description["t0"] == pytest.approx(onset, abs=0.001)
        assert keyup_t0 + description["record_t0_s"][0] == pytest.approx(over["voice_t0_s"], abs=1e-6)
        assert {"decoded", "non_voice"} <= {run["state"] for run in over["runs"]}
        assert len(description["record_t0_s"]) == records


@MODES
def test_fallback_recovers_voice_without_detector_evidence(tmp_path, mode):
    iq, _, records, _ = _call(mode, 2, 0.2)
    audio = _load(tmp_path, iq)
    audio.hot_windows[:] = False
    analyser = p25 if mode == "p25" else nxdn
    result = analyser.run(audio)
    (over,) = result["voice_map"]["transmissions"]
    assert over["frames"] == records
    assert over["reason"] == f"No {analyser.NAME.upper()} voice decoder is configured."


def test_p25_secondary_failure_and_encryption_are_scoped_to_each_over(tmp_path, monkeypatch):
    iq = np.concatenate(
        [
            _call("p25", 1, 0.2, seed=1, algid=0x84)[0],
            _call("p25", 2, 0.2, seed=2)[0],
            _call("p25", 3, 0.2, seed=3)[0],
        ]
    )
    audio = _load(tmp_path, iq)
    folder = tmp_path / "p25"
    decoder = decoders.validate("p25", setting(fake_decoder(tmp_path, record=19), 30))
    original = decoders.run
    calls = []

    def fail_middle(settings, frames_file, mode):
        calls.append(frames_file)
        if frames_file.parent.name == "over-02":
            raise decoders.DecoderError("The P25 voice decoder exited with code 3.")
        return original(settings, frames_file, mode)

    monkeypatch.setattr(decoders, "run", fail_middle)
    result = p25.run(audio, n=1, frames_dir=folder, voice_dir=folder, decoder=decoder)
    first, middle, last = result["voice_map"]["transmissions"]
    assert [file.parent.name for file in calls] == ["over-02", "over-03"]
    assert "encrypted" in first["reason"]
    assert "exited with code 3" in middle["reason"]
    assert last["reason"] is None and any(run["state"] == "decoded" for run in last["runs"])
    assert result["values"]["p25_src"] == 1001 and result["values"]["voice_decoded"] is False
    assert (folder / "1.frames").is_file() and not (folder / "k01-voice.wav").exists()


def test_p25_primary_is_first_over_with_voice_and_unsynced_over_has_a_reason(tmp_path):
    header = synthetic.p25_frames(1)[0]
    signalling = synthetic.p25_voice(frames=[header] * 8, pad=0.2)
    unrelated = synthetic.fm_voice(0.8, pad=0.2)
    voice = _call("p25", 2, 0.2, seed=3)[0]
    audio = _load(tmp_path, np.concatenate([signalling, unrelated, voice]))
    result = p25.run(audio, expect=True, n=1, frames_dir=tmp_path)
    first, middle, last = result["voice_map"]["transmissions"]
    assert any(run["state"] == "non_voice" for run in first["runs"])
    assert middle["frames"] == 0 and "No P25 frame sync" in middle["reason"]
    assert {run["state"] for run in middle["runs"]} == {"unavailable"}
    assert result["values"]["p25_src"] == 1003
    assert result["values"]["p25_imbe_frames"] == last["frames"] == 36
    assert (tmp_path / "1.frames").read_bytes() == (
        tmp_path / "transmissions" / "k01" / last["id"] / "1.frames"
    ).read_bytes()


def test_p25_recovers_unclaimed_voice_after_a_confirmed_over(tmp_path):
    first = _call("p25", 1, 0.1, seed=1)[0]
    second = _call("p25", 3, 0.1, seed=2)[0]
    audio = _load(tmp_path, np.concatenate([first, second]))
    candidates = audio.transmission_candidates(len(audio.core_freq))
    assert len(candidates) == 2
    audio.hot_windows[candidates[1].start // WINDOW_AUDIO :] = False

    result = p25.run(audio)
    first, second = result["voice_map"]["transmissions"]
    assert (first["frames"], second["frames"]) == (18, 54)
    assert first["t1_s"] < second["t0_s"] < second["voice_t0_s"]


def test_dmr_late_entry_and_in_over_loss_keep_frame_positions(tmp_path):
    iq = synthetic.dmr_voice(5, drop=(0, 1, 2, 3, 9, *range(13, 19)), seed=2)
    audio = _load(tmp_path, iq, whole_capture=True)
    result = dmr.run(audio, n=1, frames_dir=tmp_path)
    (over,) = result["voice_map"]["transmissions"]
    description = json.loads((tmp_path / "1.json").read_text())
    assert over["voice_t0_s"] == pytest.approx(0.921, abs=0.001)
    assert over["t0_s"] < over["voice_t0_s"]
    assert (over["frames"], over["frames_missing"]) == (51, 21)
    records = (tmp_path / "1.frames").read_bytes()
    assert list(records[::10]) == [0] * 6 + [1] * 3 + [0] * 9 + [1] * 18 + [0] * 36
    assert description["record_t0_s"][36] == pytest.approx(0.921 + 0.72, abs=0.001)


@pytest.mark.parametrize("gap", [0, 0.007, 0.011, 0.015, 0.017, 0.020, 0.050, 0.320, 1.007, 1.040])
def test_dmr_decodes_each_over_on_and_off_the_slot_grid(tmp_path, gap, monkeypatch):
    signalling = gap != 0.017  # Exercise the RF candidate split without a checked boundary.
    first = synthetic.dmr_voice(2 if gap == 0.011 else 3, seed=2, src=1002, header=signalling, terminator=signalling)
    second = synthetic.dmr_voice(5 if gap == 0.011 else 3, seed=4, src=1004, header=signalling, terminator=signalling)
    audio = _load(tmp_path, np.concatenate([first, synthetic.noise(gap, sigma=1), second]), whole_capture=True)
    if gap == 0.320:  # Calls share the full superframe cadence. Only the checked signalling separates them.
        audio.hot_windows[:] = False
    calls = []
    original = decoders.run

    def track(*args):
        calls.append(args[1])
        return original(*args)

    monkeypatch.setattr(decoders, "run", track)
    decoder = decoders.validate("dmr", setting(fake_decoder(tmp_path, record=10), 30))
    result = dmr.run(audio, n=1, frames_dir=tmp_path, voice_dir=tmp_path, decoder=decoder)
    left, right = result["voice_map"]["transmissions"]
    assert len(calls) == 2
    assert result["values"]["dmr_src"] == 1002
    assert (left["frames"], right["frames"]) == ((36, 90) if gap == 0.011 else (54, 54))
    assert left["frames_missing"] == right["frames_missing"] == 0
    onset = 0.561 if signalling else 0.501
    assert left["voice_t0_s"] == pytest.approx(onset, abs=0.001)
    assert right["voice_t0_s"] == pytest.approx(len(first) / 2 / FS + gap + onset, abs=0.001)
    for over in (left, right):
        states = {run["state"] for run in over["runs"]}
        assert "decoded" in states and ("non_voice" in states) == signalling
        folder = tmp_path / "transmissions" / "k01" / over["id"]
        description = json.loads((folder / "1.json").read_text())
        assert description["record_t0_s"][0] == pytest.approx(over["voice_t0_s"])
        assert (folder / "1.frames").stat().st_size == 10 * over["frames"]


def _m17_lab_iq(crop=None):
    burst, _ = lab_tables()
    if crop is not None:
        start, stop = crop
        burst = burst[round(start * 8000) : round(stop * 8000) if stop is not None else None]
    return synthetic.m17_lab_capture(burst, np.empty(0))


def test_m17_decodes_each_off_grid_stream_with_its_own_setup(tmp_path, monkeypatch):
    if not codec2.available()[0]:
        pytest.skip("libcodec2 is unavailable")
    first = _m17_lab_iq()
    second = _m17_lab_iq((0.25, None))  # The LSF is gone, but later LICH cycles are intact.
    third = _m17_lab_iq((0.25, 0.39))  # Fewer than six LICH fragments cannot provide a setup.
    isolated_root = tmp_path / "isolated"
    isolated_root.mkdir()
    isolated = m17.run(_load(isolated_root, second, whole_capture=True))
    (late,) = isolated["voice_map"]["transmissions"]
    assert late["frames"] == 43 and late["reason"] is None
    shift = synthetic.noise(0.013, sigma=1)
    audio = _load(tmp_path, np.concatenate([first, shift, second, shift, third]), whole_capture=True)
    calls = []
    original = codec2.decode

    def track(slots, rate):
        calls.append((len(slots), rate))
        return original(slots, rate)

    monkeypatch.setattr(codec2, "decode", track)
    result = m17.run(audio, expect=True, n=1, voice_dir=tmp_path)
    left, right, missing = result["voice_map"]["transmissions"]
    assert calls == [(96, 3200), (86, 3200)]
    assert result["values"]["m17_src"] == "MM9PDY"
    assert result["values"]["voice_frames"] == left["frames"] == 48
    assert right["frames"] == 43 and right["reason"] is None
    assert missing["frames"] == 0 and missing["reason"] == dsp_m17.NO_SETUP
    second_origin = (len(first) + len(shift)) / 2 / FS
    assert right["voice_t0_s"] == pytest.approx(second_origin + late["voice_t0_s"], abs=0.001)
    assert right["voice_t0_s"] == pytest.approx(second_origin + 0.531, abs=0.001)
    assert right["t0_s"] < right["voice_t0_s"]
    assert {"decoded", "non_voice"} <= {run["state"] for run in left["runs"]}
    assert any(run["state"] == "decoded" for run in right["runs"])
    sidecar = tmp_path / "transmissions" / "k01" / right["id"] / "1.json"
    saved = json.loads(sidecar.read_text())
    assert all(frame["kind"] != "LSF" for frame in saved["frames"])
    assert saved["lich_lsf"][0]["source"] == "MM9PDY"
    assert saved["slot_t0_s"][0] == pytest.approx(right["voice_t0_s"])
    assert (tmp_path / "k01-voice.wav").is_file()


@pytest.mark.parametrize(("setup", "width"), [("0805", 160), ("0807", 320)])
def test_m17_late_entry_does_not_shift_later_voice(setup, width, tmp_path, monkeypatch):
    # A late entry into a signed stream, followed by signature frames, a wrap,
    # one lost frame and a large counter jump. The decoded blocks mark each slot.
    frames = [
        {**_stream(number), "time_s": at}
        for number, at in [(0x7FFA, 0.12), (0x7FFB, 0.16), (0x7FFC, 0.20), (0, 0.36), (2, 0.44), (5000, 1.12)]
    ]
    plan = dsp_m17.voice_plan(_result(frames, lich=[_setup(setup, kind="lich")]))
    assert (plan.frames, plan.missing, plan.skipped) == (4, 1, 2)
    assert plan.non_voice_times_s == [0.16, 0.20]
    blocks = np.repeat([1000 * index if slot else 0 for index, slot in enumerate(plan.slots, 1)], width).astype("<i2")
    monkeypatch.setattr(codec2, "available", lambda: (True, None))
    monkeypatch.setattr(codec2, "decode", lambda slots, rate: blocks)
    values, _ = m17._voice(plan, 1, tmp_path, False, keyup_t0_s=0, max_analysed_s=10, analysed_s=1.16)
    assert values["voice_decoded"] is True and values["voice_active_share"] == 1.0
    assert values["voice_s"] == pytest.approx(1.04)
    with wave.open(str(tmp_path / "k01-voice.wav"), "rb") as audio:
        placed = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2")
    assert len(placed) == round((1.16 - 0.12) * 8000)
    stride = 320 // width
    for index, at in enumerate((0.12, 0.36, 0.40, 0.44, 1.12)):
        start = round((at - 0.12) * 8000)
        assert np.array_equal(placed[start : start + 320], blocks[index * stride * width : (index + 1) * 320])
    assert not placed[320 : round((0.36 - 0.12) * 8000)].any()
    assert not placed[round((0.48 - 0.12) * 8000) : round((1.12 - 0.12) * 8000)].any()


def test_m17_checked_link_setups_scope_encryption_to_their_stream(monkeypatch):
    frames = [
        {**frame, "time_s": at, "sync_quality": 1.0, "bit_errors": 0}
        for frame, at in [
            (_setup("0015"), 0.10),
            (_stream(0), 0.14),
            (_stream(1), 0.18),
            (_setup("0007"), 0.231),
            (_stream(0), 0.271),
            (_stream(1), 0.311),
        ]
    ]
    monkeypatch.setattr(dsp_m17, "_frame_candidates", lambda audio, rate: [(1.0, frame) for frame in frames])
    encrypted, clear = dsp_m17.inspect_streams([], 48000)
    assert dsp_m17.has_voice(encrypted)
    assert dsp_m17.voice_plan(encrypted).reason.startswith("Encrypted (AES 128)")
    plan = dsp_m17.voice_plan(clear)
    assert plan.reason is None and plan.rate == 1600 and plan.slot_times_s == [0.271, 0.311]


@pytest.mark.parametrize("mode", ["dmr", "m17"])
def test_worker_finds_each_over_when_only_its_mode_runs(tmp_path, mode):
    if mode == "dmr":
        # Without headers or terminators the detector candidates separate the off-grid overs.
        first = synthetic.dmr_voice(3, seed=2, header=False, terminator=False)
        second = synthetic.dmr_voice(3, seed=4, header=False, terminator=False)
        counts, anchors = (54, 54), (0.501, 0.501)
    else:
        first = _m17_lab_iq()
        second = _m17_lab_iq((0.25, None))
        counts, anchors = (48, 43), (0.581, 0.531)
    gap = synthetic.noise(0.017, sigma=1)
    second_start = (len(first) + len(gap)) / (2 * FS)
    iq = np.concatenate([first, gap, second])
    manifest = {"analysers": {"detector": {"options": {"whole_capture": True}}}}
    folder = build_run(tmp_path, iq, manifest=manifest)

    worker.analyse_run(folder, 1, only=mode, export=False)
    assert len(load(folder, "summary.json")["keyups"]) == 1
    worker.analyse_keyup(folder, 2, base_rev=1, number=1, analyser=mode, export=False)

    for rev in (1, 2):
        overs = load(folder, f"{mode}/k01.json", rev)["voice_map"]["transmissions"]
        assert len(overs) == 2
        left, right = overs
        assert (left["frames"], right["frames"]) == counts
        assert left["voice_t0_s"] == pytest.approx(anchors[0], abs=0.001)
        assert right["voice_t0_s"] == pytest.approx(second_start + anchors[1], abs=0.001)
        # The RF candidate supplies the onset before the first retained frame of the late-entry M17 stream.
        assert right["t0_s"] == pytest.approx(second_start + 0.5, abs=0.015)
