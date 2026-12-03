import numpy as np
import pytest

from workbench.dsp import lora, lora_codec


def _capture(iq, *, rate, bw, snr_db=10, seed=45, start_s=0.017319):
    before = round(start_s * rate)
    capture = np.pad(iq, (before, round(0.023 * rate)))
    rng = np.random.default_rng(seed)
    noise = rng.standard_normal((2, len(capture)), dtype=np.float32)
    # Each quadrature supplies half the noise power, and BW/rate lies in the LoRa channel.
    capture += (noise[0] + 1j * noise[1]) * np.sqrt(rate / (2 * bw) * 10 ** (-snr_db / 10))
    return capture, before / rate


def _check_frame(result, *, payload, sf, bw, cr, sync_word, t0):
    (frame,) = result.frames
    assert (frame.sf, frame.bw_hz, frame.ldro) == (sf, bw, lora.ldro_for(sf, bw))
    assert (frame.header_ok, frame.length, frame.cr, frame.has_crc) == (True, len(payload), cr, True)
    assert frame.payload == payload
    assert frame.crc_ok is True
    assert frame.sync_word == sync_word
    assert frame.sync_shifts == (8 * (sync_word >> 4), 8 * (sync_word & 15))
    assert frame.preamble_symbols == pytest.approx(16, abs=1)
    assert frame.t0_s == pytest.approx(t0, abs=(1 << sf) / bw)
    assert frame.symbols == len(frame.shifts)
    symbols = frame.preamble_symbols + 4.25 + frame.symbols
    assert frame.time_on_air_s == pytest.approx(symbols * (1 << sf) / bw)
    return frame


def test_ldro_threshold():
    assert not lora.ldro_for(10, 125_000)
    assert lora.ldro_for(11, 125_000)
    assert lora.ldro_for(10, 62_500)
    assert not lora.ldro_for(11, 250_000)


@pytest.mark.parametrize("rate", [250_000, 1_024_000])
def test_modulated_length_and_phase_continuity(rate):
    sf, bw, cr = 7, 125_000, 1
    bins = 1 << sf
    payload = b"hello"
    shifts = lora_codec.encode(payload, sf=sf, cr=cr)
    iq = lora.frame_iq(payload, sf=sf, bw=bw, cr=cr, rate=rate)
    assert iq.dtype == np.complex64
    assert len(iq) == round((20.25 + len(shifts)) * bins * rate / bw)
    np.testing.assert_allclose(np.abs(iq), 1, atol=1e-7)
    # A continuous clean waveform never advances faster than BW/2, even at symbol edges.
    increments = np.angle(iq[1:] * iq[:-1].conj())
    assert np.max(np.abs(increments)) <= np.pi * bw / rate + 1e-6


def test_clean_chirps_have_the_encoded_shifts():
    sf, bw, cr = 7, 125_000, 1
    bins = 1 << sf
    shifts = lora_codec.encode(b"hello", sf=sf, cr=cr)
    iq = lora.modulate(shifts, sf=sf, bw=bw, rate=2 * bw, sync_word=0x34)
    data = iq[round(20.25 * 2 * bins) :].reshape(-1, 2 * bins)
    # At one sample per chip the two regions of a shifted chirp fold into the same FFT bin.
    chirp = iq[: 2 * bins : 2]
    peaks = np.argmax(np.abs(np.fft.fft(data[:, ::2] * chirp.conj(), axis=1)), axis=1)
    np.testing.assert_array_equal(peaks, shifts)
    sync = iq[32 * bins : 36 * bins].reshape(2, 2 * bins)
    sync_peaks = np.argmax(np.abs(np.fft.fft(sync[:, ::2] * chirp.conj(), axis=1)), axis=1)
    np.testing.assert_array_equal(sync_peaks, [24, 32])


@pytest.mark.parametrize("length", [1, 16, 200])
@pytest.mark.parametrize("sf", range(7, 13))
def test_round_trip(sf, length):
    payload = bytes(range(length))
    bw, rate, cr, sync_word = 125_000, 1_000_000, 1, 0x34
    iq = lora.frame_iq(payload, sf=sf, bw=bw, cr=cr, rate=rate, sync_word=sync_word)
    capture, start = _capture(iq, rate=rate, bw=bw)
    result = lora.scan(capture, rate, bws=(bw,), sfs=(sf,))
    frame = _check_frame(result, payload=payload, sf=sf, bw=bw, cr=cr, sync_word=sync_word, t0=start)
    assert frame.snr_db == pytest.approx(10, abs=2)
    assert result.best is not None
    assert (result.best["sf"], result.best["bw_hz"]) == (sf, bw)


@pytest.mark.parametrize("length", [1, 16, 200])
@pytest.mark.parametrize(
    "sf,bw,cr,rate,sync_word",
    [
        pytest.param(8, 62_500, 4, 240_000, 0x12, id="meshcore-240k"),
        pytest.param(8, 62_500, 4, 1_024_000, 0x12, id="meshcore-1024k"),
        pytest.param(11, 250_000, 1, 1_024_000, 0x2B, id="meshtastic-1024k"),
    ],
)
def test_presets(sf, bw, cr, rate, sync_word, length):
    payload = bytes(range(length))
    iq = lora.frame_iq(payload, sf=sf, bw=bw, cr=cr, rate=rate, sync_word=sync_word)
    capture, start = _capture(iq, rate=rate, bw=bw)
    _check_frame(lora.scan(capture, rate), payload=payload, sf=sf, bw=bw, cr=cr, sync_word=sync_word, t0=start)


@pytest.mark.parametrize("fraction", [-0.28, -0.05, 0, 0.05, 0.28])
def test_carrier_offset(fraction):
    sf, bw, rate = 11, 250_000, 1_024_000
    cfo = fraction * bw
    iq = lora.frame_iq(b"offset", sf=sf, bw=bw, cr=1, rate=rate, cfo_hz=cfo)
    capture, _ = _capture(iq, rate=rate, bw=bw)
    result = lora.scan(capture, rate, bws=(bw,), sfs=(sf,))
    (frame,) = result.frames
    assert frame.crc_ok is True
    assert frame.cfo_hz == pytest.approx(cfo, abs=0.02 * bw)
    assert bool(result.notes) == (abs(fraction) > 0.25)


@pytest.mark.parametrize("ppm", [-20, 20])
def test_clock_drift(ppm):
    sf, bw, rate = 11, 250_000, 1_024_000
    payload = bytes(range(200))
    iq = lora.frame_iq(payload, sf=sf, bw=bw, cr=1, rate=rate, cfo_hz=-12_500, clock_ppm=ppm)
    capture, _ = _capture(iq, rate=rate, bw=bw, snr_db=-14.5)
    (frame,) = lora.scan(capture, rate, bws=(bw,), sfs=(sf,)).frames
    assert frame.payload == payload
    assert frame.crc_ok is True
    assert frame.drift_ppm == pytest.approx(ppm, abs=5)


@pytest.mark.parametrize("sf,bw,cr,snr_db", [(7, 125_000, 1, -4.5), (8, 62_500, 4, -7), (11, 250_000, 1, -14.5)])
def test_weak_signal(sf, bw, cr, snr_db):
    rate = 1_024_000
    payload = bytes(range(16))
    iq = lora.frame_iq(payload, sf=sf, bw=bw, cr=cr, rate=rate)
    capture, start = _capture(iq, rate=rate, bw=bw, snr_db=snr_db)
    _check_frame(
        lora.scan(capture, rate, bws=(bw,), sfs=(sf,)),
        payload=payload,
        sf=sf,
        bw=bw,
        cr=cr,
        sync_word=0x12,
        t0=start,
    )


def test_filter_rejects_an_interferer_that_would_alias_into_the_channel():
    sf, bw, rate = 8, 62_500, 240_000
    iq = lora.frame_iq(b"filtered", sf=sf, bw=bw, cr=4, rate=rate)
    capture, _ = _capture(iq, rate=rate, bw=bw)
    out_of_band_hz = -2 * bw + 12_000
    capture += 10 * np.exp(2j * np.pi * out_of_band_hz * np.arange(len(capture)) / rate)
    (frame,) = lora.scan(capture, rate, bws=(bw,), sfs=(sf,)).frames
    assert frame.payload == b"filtered"
    assert frame.crc_ok is True


def test_two_frames_are_found_in_capture_order():
    sf, bw, rate = 8, 62_500, 240_000
    first = lora.frame_iq(b"one", sf=sf, bw=bw, cr=4, rate=rate)
    second = lora.frame_iq(b"two", sf=sf, bw=bw, cr=4, rate=rate, sync_word=0x2B)
    gap = round(0.03 * rate)
    capture, start = _capture(np.concatenate((first, np.zeros(gap), second)), rate=rate, bw=bw)
    result = lora.scan(capture, rate)
    assert [frame.payload for frame in result.frames] == [b"one", b"two"]
    assert all(frame.crc_ok is True for frame in result.frames)
    expected = [start, start + (len(first) + gap) / rate]
    assert [frame.t0_s for frame in result.frames] == pytest.approx(expected, abs=(1 << sf) / bw)
    assert len(lora.scan(capture, rate, max_frames=1).frames) == 1


@pytest.mark.parametrize("signal", ["noise", "fm", "carrier"])
def test_no_false_frames(signal):
    rate = 1_024_000
    rng = np.random.default_rng(42)
    noise = 0.1 * (rng.normal(size=rate) + 1j * rng.normal(size=rate))
    time = np.arange(rate) / rate
    iq = noise
    if signal == "fm":
        iq = noise + np.exp(1j * (2 * np.pi * 4000 * time + 2.5 * np.sin(2 * np.pi * 1300 * time)))
    if signal == "carrier":
        iq = noise + np.exp(2j * np.pi * 12_000 * time)
    assert lora.scan(iq, rate).frames == []


@pytest.mark.parametrize("changed", [1, 2])
def test_header_symbol_damage(changed):
    sf, bw, rate = 7, 125_000, 1_000_000
    shifts = lora_codec.encode(b"hello", sf=sf, cr=1)
    assert shifts[:2].tolist() == [17, 13]
    shifts[:changed] = 1
    iq = lora.modulate(shifts, sf=sf, bw=bw, rate=rate)
    capture, _ = _capture(iq, rate=rate, bw=bw)
    (frame,) = lora.scan(capture, rate, bws=(bw,), sfs=(sf,)).frames
    if changed == 1:
        assert frame.header_ok is True
        assert frame.payload == b"hello"
        assert frame.crc_ok is True
        assert frame.fixed_bits > 0
    else:
        assert frame.header_ok is False
        assert frame.payload == b""
        assert frame.crc_ok is frame.length is frame.cr is frame.has_crc is None
        assert frame.symbols == 8


def test_sync_word_filter_preserves_preamble_candidate():
    sf, bw, rate = 8, 62_500, 240_000
    iq = lora.frame_iq(b"meshcore", sf=sf, bw=bw, cr=4, rate=rate, sync_word=0x12)
    capture, _ = _capture(iq, rate=rate, bw=bw)
    result = lora.scan(capture, rate, sync_words=(0x2B,))
    assert result.frames == []
    assert result.best is not None
    assert (result.best["sf"], result.best["bw_hz"]) == (sf, bw)


def test_500_khz_requires_explicit_search_and_can_decode_without_crc():
    sf, bw, rate = 7, 500_000, 1_000_000
    iq = lora.frame_iq(b"a", sf=sf, bw=bw, cr=1, rate=rate, has_crc=False)
    assert lora.scan(iq, rate).frames == []
    (frame,) = lora.scan(iq, rate, bws=(bw,), sfs=(sf,)).frames
    assert frame.t0_s == 0
    assert frame.header_ok is True
    assert frame.payload == b"a"
    assert frame.has_crc is False
    assert frame.crc_ok is frame.drift_ppm is None


def test_fast_clock_frame_at_capture_edges():
    sf, bw, rate = 11, 250_000, 1_024_000
    iq = lora.frame_iq(b"bare span", sf=sf, bw=bw, rate=rate, cr=1, clock_ppm=20, preamble=5)
    (frame,) = lora.scan(iq, rate, bws=(bw,), sfs=(sf,)).frames
    assert frame.t0_s == pytest.approx(0, abs=1 / bw)
    assert frame.preamble_symbols == 5
    assert frame.payload == b"bare span"
    assert frame.crc_ok is True


def test_preamble_only_retains_the_candidate():
    sf, bw, rate = 8, 62_500, 240_000
    iq = lora.modulate([], sf=sf, bw=bw, rate=rate)
    preamble = iq[: round(16 * (1 << sf) * rate / bw)]
    capture, start = _capture(preamble, rate=rate, bw=bw)
    result = lora.scan(capture, rate)
    assert result.frames == []
    assert result.best is not None
    assert (result.best["sf"], result.best["bw_hz"]) == (sf, bw)
    assert result.best["t0_s"] == pytest.approx(start, abs=(1 << sf) / bw)
    assert result.best["chirps"] >= 5
