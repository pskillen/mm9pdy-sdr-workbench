import json

import numpy as np
import pytest

from workbench.analysis import keyup_iq
from workbench.analysis.builtins import lora
from workbench.analysis.builtins.fsk4 import Skipped
from workbench.analysis.result import validate
from workbench.analysis.stream import Detection, KeyUp, detect, window_raw
from workbench.dsp import core
from workbench.dsp.lora import frame_iq
from workbench.sdk import synthetic

PAYLOAD = b"Workbench LoRa"


def _load(path, iq, rate=240_000, offset=50_000, **options):
    iq.tofile(path)
    det = detect(path, rate, offset)
    assert len(det.keyups) == 1
    return keyup_iq.load(det, det.keyups[0], path, scan_options=lora.scan_options(**options))


@pytest.mark.parametrize(
    "rate,offset,sf,bw,sync", [(1_024_000, 250_000, 11, 250_000, 0x2B), (240_000, 50_000, 8, 62_500, 0x12)]
)
def test_detect_loads_full_rate_and_decodes(tmp_path, rate, offset, sf, bw, sync):
    path = tmp_path / "iq.u8"
    key = _load(
        path, synthetic.lora_packet(PAYLOAD, fs=rate, rf_hz=offset, sf=sf, bw=bw, sync_word=sync, pad=1.5), rate, offset
    )
    result = lora.run(key)
    assert key.iq.dtype == np.complex64
    assert key.rate == rate
    assert key.a0 == rate // 5
    assert key.lora_scan is key.lora_scan
    values = result["values"]
    assert values["sync"] is True
    assert values["lora_sf"] == sf and values["lora_bw_hz"] == bw and values["lora_sync_word"] == f"0x{sync:02X}"
    assert values["lora_crc_ok"] is True and values["lora_payload_hex"] == PAYLOAD.hex()
    assert result["table"]["rows"][0][0] == pytest.approx(1.5, abs=0.01)
    assert result["series"][0]["y"] == key.lora_scan.frames[0].shifts
    validate(result)
    chirps = result["series"][1]
    assert chirps["name"] == "chirps" and chirps["kind"] == "spectrogram"
    assert len(chirps["rows"]) <= 240 and len(chirps["rows"][0]) <= 96
    assert len(json.dumps(chirps)) < 100_000
    assert chirps["t0"] >= key.t0
    # The plot covers the channel symmetrically and spans about 16 symbols around the sync word.
    assert chirps["f0"] == pytest.approx(-chirps["f1"]) and chirps["f1"] == pytest.approx(0.625 * bw)
    symbol_s = (1 << sf) / bw
    frame = key.lora_scan.frames[0]
    sync_t = key.t0 + frame.t0_s + frame.preamble_symbols * symbol_s
    assert chirps["t0"] == pytest.approx(sync_t - 4 * symbol_s, abs=symbol_s / 4)
    assert len(chirps["rows"]) * chirps["dt"] == pytest.approx(16.25 * symbol_s, rel=0.1)


@pytest.mark.parametrize(
    "capture",
    [lambda: synthetic.tone_burst(0.8, 0.4, 300, 2500, 1000), lambda: synthetic.dmr_voice(4)],
    ids=["FM tone", "DMR burst train"],
)
def test_detect_skips_other_signals(tmp_path, capture):
    path = tmp_path / "iq.u8"
    capture().tofile(path)
    det = detect(path, 240_000, 50_000)
    assert det.keyups
    for keyup in det.keyups:
        key = keyup_iq.load(det, keyup, path, scan_options=lora.scan_options())
        assert lora.run(key) == Skipped("no LoRa preamble")


def test_detect_skips_noise_and_expect_still_reports():
    raw = synthetic.noise(0.5)
    key = keyup_iq.KeyIQ(
        core._complex_from(raw, 0, 240_000, 0), 240_000, 0, 0, len(raw) // 2, None, lora.scan_options()
    )
    assert lora.run(key) == Skipped("no LoRa preamble")
    result = lora.run(key, expect=True)
    assert result["values"]["sync"] is False
    assert result["series"] == []
    assert "No LoRa preamble." in result["notes"]


def test_preamble_without_header(tmp_path):
    rate = 240_000
    bw = 62_500
    path = tmp_path / "iq.u8"
    raw = synthetic.lora_packet(PAYLOAD, pad=0.2)
    stop = 2 * (round(0.2 * rate) + round(16 * 256 / bw * rate))
    key = _load(path, np.r_[raw[:stop], synthetic.noise(0.2, seed=10)], sf=8, bw_hz=bw)
    assert lora.run(key) == Skipped("LoRa preamble (SF8, 62.5 kHz) but no valid header")
    values = lora.run(key, expect=True)["values"]
    assert values["sync"] is False
    assert values["lora_sf"] == 8 and values["lora_bw_hz"] == bw
    assert values["lora_preamble_symbols"] >= 5 and "lora_snr_db" in values


def test_search_options_and_two_frames(tmp_path):
    path = tmp_path / "iq.u8"
    rate = 256_000
    capture = synthetic.lora_packet(b"a" * 100, fs=rate, frames=2, pad=5.0)
    key = _load(path, capture, rate, sf=8, bw_hz=62_500, bandwidth_hint=250_000)
    result = lora.run(key)
    assert key.scan_options == {"sfs": (8,), "bws": (62_500,)}
    assert len(result["table"]["rows"]) == result["values"]["lora_frames_crc_ok"] == 2
    assert result["values"]["lora_payload_hex"] == (b"a" * 64).hex()
    assert result["table"]["rows"][0][-1] == (b"a" * 16).hex() + "…"
    for options in ({"sf": 9}, {"bw_hz": 125_000}):
        key = _load(path, capture, rate, **options)
        assert isinstance(lora.run(key), Skipped)
    assert lora.scan_options(bandwidth_hint=250_000.0)["bws"] == (250_000, 62_500, 125_000)


def test_cut_off_frame_keeps_header_and_crc_unavailable(tmp_path):
    rate, bw, sf = 240_000, 62_500, 8
    packet = frame_iq(b"a" * 100, sf=sf, bw=bw, cr=4, rate=rate)
    stop = round(32 * (1 << sf) * rate / bw)
    raw = np.r_[synthetic.noise(0.2), synthetic.to_u8(45 * packet[:stop])]
    key = _load(tmp_path / "iq.u8", raw, offset=0, sf=sf, bw_hz=bw)
    result = lora.run(key)
    assert result["values"]["lora_header_ok"] is True
    assert result["values"]["lora_crc_ok"] is None
    assert result["values"]["lora_frames_crc_failed"] == 0
    assert result["table"]["rows"][0][7] is None
    assert "Frame 1 was cut off before the payload ended." in result["notes"]


def test_load_caps_long_keyup_and_reports_truncation(tmp_path):
    rate = 240_000
    win = window_raw(rate)
    size = 22 * rate
    path = tmp_path / "iq.u8"
    with path.open("wb") as out:
        out.truncate(2 * size)
    keyup = KeyUp(1, 0, 22, False, 0, 0, size // win)
    det = Detection(rate, 0, 10, 1, [(0, size)], [keyup], total_samples=size)
    key = keyup_iq.load(det, keyup, path, scan_options={"bws": ()})
    assert key.a1 == 20 * rate
    assert len(key.iq) == round(20.2 * rate)
    assert "Only the first 20 s of this key-up were analysed." in lora.run(key, expect=True)["notes"]


def test_each_lora_packet_has_its_own_airtime():
    rate = 240_000
    raw = np.concatenate([synthetic.lora_packet(payload, rf_hz=0, pad=0.04) for payload in (b"short", b"longer" * 9)])
    key = keyup_iq.KeyIQ(
        core._complex_from(raw, 0, rate, 0), rate, 3.25, 0, len(raw) // 2, None, lora.scan_options(sf=8, bw_hz=62_500)
    )
    first, second = key.lora_scan.frames
    assert first.time_on_air_s < second.time_on_air_s
    table = lora.run(key)["table"]
    start, airtime = (table["columns"].index(name) for name in ("t_s", "airtime_ms"))
    for row, frame in zip(table["rows"], (first, second), strict=True):
        assert row[start] == pytest.approx(key.t0 + frame.t0_s)
        assert row[airtime] == pytest.approx(1000 * frame.time_on_air_s)


@pytest.mark.parametrize("db", [15, 25])
@pytest.mark.parametrize("sf,bw", [(11, 125_000), (12, 500_000)])
def test_wide_sweep_stays_one_keyup_with_short_quiet_pads(tmp_path, db, sf, bw):
    rate = 4 * bw
    payload = bytes(range(24))
    wave = frame_iq(payload, sf=sf, bw=bw, cr=4, rate=rate, cfo_hz=375)
    iq = np.pad(wave, rate // 4)
    rng = np.random.default_rng(954)
    iq += (rng.normal(size=len(iq)) + 1j * rng.normal(size=len(iq))) * np.sqrt(rate / (2 * bw) * 10 ** (-db / 10))
    path = tmp_path / "iq.u8"
    synthetic.to_u8(32 * iq).tofile(path)
    options = lora.scan_options(bw_hz=bw if sf == 12 else "auto")
    det = detect(path, rate, 0, wide_bws=options["bws"])
    (key,) = det.keyups
    assert key.t0 == pytest.approx(0.25, abs=0.01)
    assert key.length_s == pytest.approx(len(wave) / rate, abs=0.02)
    result = lora.run(keyup_iq.load(det, key, path, scan_options=options))
    assert result["values"]["lora_crc_ok"] and result["values"]["lora_payload_hex"] == payload.hex()
