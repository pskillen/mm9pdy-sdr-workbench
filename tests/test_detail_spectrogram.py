"""The Inspector's detailed spectrogram: computed on request from `iq.u8`, never stored."""

import base64

import numpy as np
import pytest

from tests.fsk4_helpers import build_run, load
from tests.test_runs_api import authorize, make_client
from workbench.analysis import derived_gate as gate
from workbench.analysis import detail_spectrogram as detail
from workbench.analysis import worker
from workbench.sdk import synthetic

RATE = 48_000


def _peak(body: dict) -> float:
    levels = np.frombuffer(base64.b64decode(body["levels"]), np.uint8).reshape(body["height"], body["width"])
    column = int(np.argmax(levels.astype(np.int64).sum(axis=0)))
    return body["f0"] + column * body["df"]


def test_a_baseband_tone_lands_in_its_bin():
    t = np.arange(RATE * 2) / RATE
    x = (60 * np.exp(2j * np.pi * 3_200.0 * t)).astype(np.complex64)
    rows, freqs, hop = detail.spectrogram(x, RATE, 4096, 480, -12_500, 12_500)
    assert hop == 480
    assert rows.shape == ((len(x) - 4096) // 480 + 1, len(freqs))
    assert freqs[0] >= -12_500 and freqs[-1] <= 12_500
    assert np.allclose(np.diff(freqs), RATE / 4096)
    assert abs(freqs[np.argmax(rows.mean(axis=0))] - 3_200) <= RATE / 4096
    # dBFS: an amplitude of 60 against a full scale of 127.5.
    assert rows.max() == pytest.approx(20 * np.log10(60 / 127.5), abs=1.5)


def test_an_audio_tone_reads_its_amplitude_and_the_rows_are_capped():
    t = np.arange(RATE * 30) / RATE
    x = 1_000 * np.sin(2 * np.pi * 1_000.0 * t)
    rows, freqs, hop = detail.spectrogram(x, RATE, 4096, 480, 0, 8_000)
    assert freqs[0] == 0 and freqs[-1] <= 8_000
    assert len(rows) <= detail.MAX_ROWS and hop > 480
    assert abs(freqs[np.argmax(rows.mean(axis=0))] - 1_000) <= RATE / 4096
    assert rows.max() == pytest.approx(60, abs=1.5)


def test_too_short_gives_nothing():
    assert detail.spectrogram(np.zeros(100, np.complex64), RATE, 4096, 480, -1, 1) is None


@pytest.fixture(scope="module")
def tone_run(tmp_path_factory):
    """One FM key-up: a 1 kHz tone at 300 Hz deviation on a carrier 3.2 kHz above the channel."""
    iq = synthetic.tone_burst(2.0, 0.5, offset_hz=3_200, deviation_hz=300, tone_hz=1_000, amp=60, sigma=1.0)
    folder = build_run(tmp_path_factory.mktemp("detail"), iq)
    worker.analyse_run(folder, 1)
    return folder


def test_rf_and_audio_from_a_run(tone_run):
    import json

    record = json.loads((tone_run / "run.json").read_text())
    row = load(tone_run, "summary.json")["keyups"][0]
    rf, exact = detail.for_keyup(tone_run, record, 1, row["n"], "rf")
    af, _ = detail.for_keyup(tone_run, record, 1, row["n"], "af")
    assert exact
    assert abs(_peak(rf) - 3_200) <= rf["df"]
    assert abs(_peak(af) - 1_000) <= af["df"]
    assert rf["df"] == pytest.approx(RATE / 4096)
    assert rf["f0"] == pytest.approx(-12_500, abs=rf["df"]) and rf["f1"] == pytest.approx(12_500, abs=rf["df"])
    assert af["f0"] == 0 and af["f1"] == pytest.approx(8_000, abs=af["df"])
    assert rf["dt"] == pytest.approx(0.01)
    # The span is the key-up plus 200 ms either side, as the Inspector's axis shows it.
    assert rf["t0"] == pytest.approx(row["t0"] - 0.2 + 2048 / RATE, abs=0.011)
    assert rf["t0"] + rf["height"] * rf["dt"] == pytest.approx(row["t1"] + 0.2, abs=0.1)
    assert len(base64.b64decode(rf["levels"])) == rf["width"] * rf["height"]
    assert rf["unit"] == "dBFS" and af["unit"] == "dB re 1 Hz"
    assert rf["db"][0] < rf["db"][1]
    # Nothing is written into the revision.
    assert not any("spectrogram" in path.name for path in tone_run.rglob("*"))


def test_route(tmp_path):
    iq = synthetic.tone_burst(1.0, 0.5, offset_hz=3_200, deviation_hz=300, tone_hz=1_000, amp=60)
    with make_client(tmp_path) as client:
        store = client.app.state.wb.recording.store
        ref = store.create("default", "free", {})
        iq.tofile(ref.dir / "iq.u8")
        store.update(ref, state="stopped", dongle={"sample_rate": 240_000, "offset_hz": 50_000})
        worker.analyse_run(ref.dir, 1)
        base = f"/api/runs/{ref.project}/{ref.id}/revs/1/keyups"
        assert client.get(base + "/1/spectrogram?src=rf").status_code == 401
        authorize(client)
        response = client.get(base + "/1/spectrogram?src=rf")
        assert response.status_code == 200
        assert "immutable" in response.headers["cache-control"]
        assert abs(_peak(response.json()) - 3_200) <= response.json()["df"]
        assert client.get(base + "/1/spectrogram?src=xx").status_code == 422
        for nfft in (512, 3000, 32768):
            assert client.get(base + f"/1/spectrogram?src=rf&nfft={nfft}").status_code == 400
        assert client.get(base + "/9/spectrogram?src=rf").status_code == 404
        assert client.get(f"/api/runs/{ref.project}/{ref.id}/revs/7/keyups/1/spectrogram?src=rf").status_code == 404
        assert client.get(f"/api/runs/{ref.project}/nope/revs/1/keyups/1/spectrogram?src=rf").status_code == 404


def test_a_long_keyup_is_cut_and_says_so(tone_run, monkeypatch):
    import json

    monkeypatch.setattr(detail, "MAX_KEYUP_S", 1.0)
    monkeypatch.setattr(detail, "_CACHE", type(detail._CACHE)())
    record = json.loads((tone_run / "run.json").read_text())
    row = load(tone_run, "summary.json")["keyups"][0]
    body, _ = detail.for_keyup(tone_run, record, 1, 1, "rf")
    assert body["t0"] + body["height"] * body["dt"] == pytest.approx(row["t0"] + 1.0 + 0.2, abs=0.1)
    assert body["notes"] == ["Key-up longer than 1 s: only the first 1 s is shown."]


def test_a_cached_keyup_answers_while_another_is_computed_and_waiters_are_capped(tone_run, monkeypatch):
    import json

    monkeypatch.setattr(detail, "_CACHE", type(detail._CACHE)())
    monkeypatch.setattr(gate, "GATE_TIMEOUT_S", 0.2)
    record = json.loads((tone_run / "run.json").read_text())
    cached, _ = detail.for_keyup(tone_run, record, 1, 1, "rf")
    assert gate._GATE.acquire(timeout=1)  # a cold computation in progress
    try:
        hit, exact = detail.for_keyup(tone_run, record, 1, 1, "af")
        assert exact and hit["src"] == "af"
        assert detail.for_keyup(tone_run, record, 1, 1, "rf")[0] is cached
        # A cold request waits at most GATE_TIMEOUT_S, then is told to try again.
        with pytest.raises(detail.DetailError) as busy:
            detail.for_keyup(tone_run, record, 1, 1, "rf", nfft=8192)
        assert busy.value.status == 503 and "try again" in str(busy.value).lower()
        assert gate._waiting == 0
        # Past MAX_WAITERS a request is turned away at once.
        monkeypatch.setattr(gate, "_waiting", gate.MAX_WAITERS)
        with pytest.raises(detail.DetailError) as full:
            detail.for_keyup(tone_run, record, 1, 1, "rf", nfft=8192)
        assert full.value.status == 503
    finally:
        gate._GATE.release()


def test_a_revision_without_saved_geometry_is_not_cached(tone_run, monkeypatch):
    import json

    monkeypatch.setattr(detail, "_CACHE", type(detail._CACHE)())
    monkeypatch.setattr(worker, "_saved_geometry", lambda record, rev: None)
    record = json.loads((tone_run / "run.json").read_text())
    body, exact = detail.for_keyup(tone_run, record, 1, 1, "rf")
    assert not exact and body["height"] > 0
    assert not detail._CACHE


def test_the_cache_is_capped_by_bytes(monkeypatch):
    monkeypatch.setattr(detail, "_CACHE", type(detail._CACHE)())
    monkeypatch.setattr(detail, "_CACHE_BYTES", 250)
    for i in range(4):
        detail._remember((i,), {"rf": {"levels": "x" * 100}, "af": {"levels": "y" * 20}})
    assert list(detail._CACHE) == [(2,), (3,)]


def _write_tone(path, rate: int, tone_hz: float, seconds: float = 2.0, amplitude: float = 0.25) -> None:
    from workbench.store.wav import write_wav

    t = np.arange(round(rate * seconds)) / rate
    path.parent.mkdir(parents=True, exist_ok=True)
    write_wav(path, np.rint(amplitude * 32_767 * np.sin(2 * np.pi * tone_hz * t)).astype("<i2"), rate)


@pytest.mark.parametrize(
    ("analyser", "timeline", "rate", "tone_hz"),
    [
        ("am", False, 16_000, 1_200.0),
        ("ssb", False, 16_000, 700.0),
        ("dmr", False, 8_000, 1_000.0),
        ("m17", False, 8_000, 450.0),
        ("p25", False, 8_000, 2_100.0),
        ("nxdn", False, 8_000, 3_000.0),
        ("dpmr", False, 8_000, 2_600.0),
        ("fsk4", False, 8_000, 800.0),
        ("dmr", True, 8_000, 1_500.0),
    ],
)
def test_a_tone_in_each_modes_wav_lands_in_its_bin(tone_run, monkeypatch, analyser, timeline, rate, tone_hz):
    import json

    from workbench.analysis import revs
    from workbench.analysis.framed_voice import listen_name

    monkeypatch.setattr(detail, "_CACHE", type(detail._CACHE)())
    name = listen_name(1) if timeline else "k01-voice.wav"
    path = revs.rev_dir(tone_run, 1) / analyser / name
    _write_tone(path, rate, tone_hz)
    try:
        record = json.loads((tone_run / "run.json").read_text())
        body, exact = detail.for_keyup(tone_run, record, 1, 1, "af", analyser=analyser, timeline=timeline)
    finally:
        path.unlink()
    assert exact and body["clock"] == "wav" and body["unit"] == "dBFS" and body["rate"] == rate
    assert body["nfft"] == detail.wav_nfft(detail.NFFT_DEFAULT, rate)
    assert body["df"] == pytest.approx(rate / body["nfft"])
    # The axis stops at what the rate can carry: 4 kHz for 8 kHz voice, the 8 kHz audio cap for 16 kHz AM and SSB.
    assert body["f0"] == 0 and body["f1"] == pytest.approx(min(detail.AF_MAX_HZ, rate / 2), abs=body["df"])
    assert abs(_peak(body) - tone_hz) <= body["df"]
    assert body["db"][1] == pytest.approx(20 * np.log10(0.25), abs=1.5)  # dBFS of the sine's amplitude
    assert body["t0"] == pytest.approx(body["nfft"] / 2 / rate)
    assert body["t0"] + body["height"] * body["dt"] == pytest.approx(2.0 - body["nfft"] / 2 / rate, abs=0.05)
    assert detail._CACHE  # a revision's WAV never changes, so the body is kept


def test_wav_fft_keeps_about_the_same_length_in_time():
    assert detail.wav_nfft(4096, 48_000) == 4096
    assert detail.wav_nfft(4096, 8_000) == 512
    assert detail.wav_nfft(4096, 16_000) == 1024
    assert detail.wav_nfft(1024, 8_000) == 256
    assert detail.wav_nfft(16384, 8_000) == 2048


def test_a_long_wav_is_cut_and_says_so(tone_run, monkeypatch):
    import json

    from workbench.analysis import revs

    monkeypatch.setattr(detail, "_CACHE", type(detail._CACHE)())
    monkeypatch.setattr(detail, "MAX_KEYUP_S", 1.0)
    path = revs.rev_dir(tone_run, 1) / "m17" / "k01-voice.wav"
    _write_tone(path, 8_000, 1_000.0, seconds=3.0)
    try:
        record = json.loads((tone_run / "run.json").read_text())
        body, _ = detail.for_keyup(tone_run, record, 1, 1, "af", analyser="m17")
    finally:
        path.unlink()
    assert body["t0"] + body["height"] * body["dt"] <= 1.0
    assert body["notes"] == ["Audio longer than 1 s: only the first 1 s is shown."]


def test_wav_requests_that_cannot_be_served(tone_run, monkeypatch):
    import json

    monkeypatch.setattr(detail, "_CACHE", type(detail._CACHE)())
    record = json.loads((tone_run / "run.json").read_text())
    for kwargs, status in (
        ({"src": "rf", "analyser": "am"}, 400),
        ({"src": "af", "analyser": "unknown"}, 400),
        ({"src": "af", "analyser": "am", "timeline": True}, 400),
        ({"src": "af", "analyser": "am"}, 404),  # this FM run has no AM audio
    ):
        with pytest.raises(detail.DetailError) as error:
            detail.for_keyup(tone_run, record, 1, 1, **kwargs)
        assert error.value.status == status


def test_route_with_a_modes_audio(tmp_path):
    from workbench.analysis import revs

    iq = synthetic.tone_burst(1.0, 0.5, offset_hz=3_200, deviation_hz=300, tone_hz=1_000, amp=60)
    with make_client(tmp_path) as client:
        store = client.app.state.wb.recording.store
        ref = store.create("default", "free", {})
        iq.tofile(ref.dir / "iq.u8")
        store.update(ref, state="stopped", dongle={"sample_rate": 240_000, "offset_hz": 50_000})
        worker.analyse_run(ref.dir, 1)
        _write_tone(revs.rev_dir(ref.dir, 1) / "ssb" / "k01-voice.wav", 16_000, 900.0)
        base = f"/api/runs/{ref.project}/{ref.id}/revs/1/keyups/1/spectrogram"
        assert client.get(base + "?src=af&analyser=ssb").status_code == 401
        authorize(client)
        response = client.get(base + "?src=af&analyser=ssb")
        assert response.status_code == 200
        assert "immutable" in response.headers["cache-control"]
        assert abs(_peak(response.json()) - 900) <= response.json()["df"]
        assert client.get(base + "?src=af&analyser=am").status_code == 404
        assert client.get(base + "?src=af&analyser=ssb&timeline=1").status_code == 400
        assert client.get(base + "?src=af&analyser=xx").status_code == 422
