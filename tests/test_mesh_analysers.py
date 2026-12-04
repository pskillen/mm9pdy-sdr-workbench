import csv
import gzip
import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from tests.fsk4_helpers import analyse_to, load, whole
from workbench.analysis import keyup_iq
from workbench.analysis.builtins import meshcore, meshtastic
from workbench.analysis.builtins.fsk4 import Skipped
from workbench.dsp import lora as phy
from workbench.sdk import synthetic

IQ = Path(__file__).parent / "fixtures" / "iq"


def _manifest(sf, bw, **settings):
    analysers = {"lora": {"options": {"sf": sf, "bw_hz": bw}}, **settings}
    return {
        "analysers": {
            name: analysers.get(name, {"mode": "off"})
            for name in ("lora", "meshcore", "meshtastic", "fm", "am", "ssb", "dmr", "m17", "p25", "nxdn")
        }
    }


@pytest.mark.parametrize("sf,bw,cr", [(8, 62_500, 2), (11, 250_000, 1)], ids=["NarrowSlow", "LongFast"])
def test_meshtastic_worker_shares_scan(tmp_path, monkeypatch, sf, bw, cr):
    calls = 0
    scan = phy.scan

    def counted(*args, **kwargs):
        nonlocal calls
        calls += 1
        return scan(*args, **kwargs)

    monkeypatch.setattr(phy, "scan", counted)
    payload = synthetic.meshtastic_frame()
    rate, offset = 1_024_000, 250_000
    iq = synthetic.lora_packet(payload, sf=sf, bw=bw, cr=cr, sync_word=0x2B, fs=rate, rf_hz=offset, pad=1.5, snr_db=28)
    run = analyse_to(
        tmp_path,
        iq,
        sample_rate=rate,
        offset_hz=offset,
        manifest=_manifest(sf, bw, meshtastic={"mode": "detect"}, meshcore={"mode": "detect"}),
    )
    assert calls == 1
    assert whole(run, analyser="lora")[0]["1"]["values"]["lora_crc_ok"] is True
    results, skipped = whole(run, analyser="meshtastic")
    assert not skipped
    assert results["1"]["values"] == {
        "sync": True,
        "meshtastic_packets": 1,
        "meshtastic_decrypted": 1,
        "meshtastic_encrypted": 0,
        "meshtastic_from": "!1a83cf89",
        "meshtastic_to": "all",
        "meshtastic_packet_id": 1,
        "meshtastic_hop_limit": 3,
        "meshtastic_hop_start": 3,
        "meshtastic_channel_hash": "0x08",
        "meshtastic_port": "TEXT_MESSAGE_APP",
        "meshtastic_text": "hello from the bench",
        "meshtastic_decrypted_with": "public key",
    }
    assert load(run, "summary.json")["keyups"][0]["decode_mode"]["mode"] == "meshtastic"
    assert load(run, "meshcore.json")["skipped"] == {"1": "LoRa sync word 0x2B is not MeshCore's (0x12)"}
    with (run / "export" / "keyups.csv").open(newline="") as source:
        assert next(csv.DictReader(source))["meshtastic_from"] == "!1a83cf89"


@pytest.mark.parametrize("kind", ["advert", "group"])
def test_meshcore_worker(tmp_path, kind):
    payload = synthetic.meshcore_advert(lat=55, lon=-3) if kind == "advert" else synthetic.meshcore_group_text()
    iq = synthetic.lora_packet(payload, sync_word=0x12)
    run = analyse_to(tmp_path, iq, manifest=_manifest(8, 62_500, meshcore={}, meshtastic={}))
    result = whole(run, analyser="meshcore")[0]["1"]
    values = result["values"]
    assert values["meshcore_packets"] == 1
    assert values["meshcore_route"] == "flood"
    assert values["meshcore_hops"] == 0
    summary = result["table"]["rows"][0][-1]
    if kind == "advert":
        assert values["meshcore_payload"] == "ADVERT"
        assert values["meshcore_advert_name"] == "MM9PDY rpt"
        assert values["meshcore_advert_type"] == "repeater"
        assert values["meshcore_signature_ok"] is True
        assert result["packets"][0]["content"]["lat"] == 55
        assert "position 55, -3" in summary
        exported = json.loads((run / "export/results.json").read_text(encoding="utf-8"))
        assert exported["keyups"][0]["values"]["meshcore"]["packets"] == result["packets"]
        assert "packets" not in load(run, "meshcore.json")["keyups"]["1"]
    else:
        assert values["meshcore_payload"] == "GRP_TXT"
        assert values["meshcore_text"] == "hello from the bench"
        assert values["meshcore_decrypted"] == 1
        assert "unverified sender" in summary and "decrypted with the public key" in summary
    assert load(run, "summary.json")["keyups"][0]["decode_mode"]["mode"] == "meshcore"
    assert load(run, "meshtastic.json")["skipped"] == {"1": "LoRa sync word 0x12 is not Meshtastic's (0x2B)"}


@pytest.mark.parametrize(
    "analyser,payload,sync",
    [
        (meshtastic, synthetic.meshtastic_frame, 0x2B),
        (meshcore, synthetic.meshcore_group_text, 0x12),
    ],
)
def test_modes_without_lora_result(tmp_path, analyser, payload, sync):
    wrong_sync = 0x12 if sync == 0x2B else 0x2B
    iq = synthetic.lora_packet(payload(), sync_word=wrong_sync)
    other = "meshcore" if analyser is meshtastic else "meshtastic"
    run = analyse_to(
        tmp_path,
        iq,
        manifest=_manifest(
            8,
            62_500,
            lora={"mode": "off", "options": {"sf": 8, "bw_hz": 62_500}},
            **{analyser.NAME: {"mode": "expect", "options": {"decrypt": "off"}}},
        ),
    )
    assert not (run / "analysis/rev-1/lora.json").exists()
    assert not (run / f"analysis/rev-1/{other}.json").exists()
    result = whole(run, analyser=analyser.NAME)[0]["1"]
    assert result["values"]["sync"] is True
    assert result["values"][f"{analyser.NAME}_text"] is None
    assert result["packets"][0]["encrypted"] is True

    iq = synthetic.lora_packet(payload(), sync_word=sync)
    detect_run = analyse_to(
        tmp_path,
        iq,
        name="detect",
        manifest=_manifest(8, 62_500, lora={"mode": "off"}, **{analyser.NAME: {"mode": "detect"}}),
    )
    assert not (detect_run / "analysis/rev-1/lora.json").exists()
    detected = whole(detect_run, analyser=analyser.NAME)[0]["1"]
    assert detected["values"][f"{analyser.NAME}_text"] == "hello from the bench"

    sdk_keyup, _ = synthetic.make_keyup(
        iq,
        builtins=("lora", analyser.NAME, other),
        builtin_options={
            "lora": {"mode": "off", "options": {"sf": 8, "bw_hz": 62_500}},
            other: {"mode": "off"},
        },
    )
    assert set(sdk_keyup.values) == {analyser.NAME}
    assert sdk_keyup.values[analyser.NAME][f"{analyser.NAME}_text"] == "hello from the bench"


@pytest.mark.parametrize(
    "analyser,payload,sync",
    [
        (meshtastic, synthetic.meshtastic_frame, 0x2B),
        (meshcore, synthetic.meshcore_group_text, 0x12),
    ],
)
def test_gate_handles_crc_and_invalid_headers(analyser, payload, sync):
    frame = phy.LoraFrame(
        t0_s=0.25,
        sf=8,
        bw_hz=62_500,
        ldro=False,
        preamble_symbols=16,
        sync_word=sync,
        sync_shifts=(0, 0),
        header_ok=True,
        length=None,
        cr=4,
        has_crc=True,
        crc_ok=False,
        payload=payload(),
        cfo_hz=0,
        drift_ppm=None,
        snr_db=20,
        symbols=0,
        time_on_air_s=0.25,
        fixed_bits=0,
        parity_errors=0,
        shifts=[],
    )
    key = keyup_iq.KeyIQ(np.zeros(0, np.complex64), 240_000, 0, 0, 0, None, {})
    key.lora_scan = phy.ScanResult([frame], None, [])
    assert analyser.run(key) == Skipped("LoRa frame failed its CRC")
    assert "LoRa CRC failed" in analyser.run(key, expect=True)["table"]["rows"][0][-1]
    key.lora_scan.frames[:] = [replace(frame, header_ok=False)]
    assert analyser.run(key) == Skipped("no LoRa frame")
    assert analyser.run(key, expect=True)["values"]["sync"] is False
    key.lora_scan.frames[:] = [replace(frame, crc_ok=True, payload=b"")]
    assert isinstance(analyser.run(key), Skipped)
    assert analyser.run(key, expect=True)["values"]["sync"] is False


@pytest.mark.parametrize("channel,text", [("public", "Howdy!"), ("scotland", None)])
def test_real_meshcore_fixture(tmp_path, channel, text):
    stem = IQ / f"lora-meshcore-{channel}"
    meta = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8"))
    expected = meta["expected"]
    raw = np.frombuffer(gzip.decompress(stem.with_suffix(".u8.gz").read_bytes()), np.uint8)
    run = analyse_to(
        tmp_path,
        raw,
        sample_rate=meta["sample_rate"],
        offset_hz=meta["offset_hz"],
        manifest=_manifest(expected["sf"], expected["bw_hz"], meshcore={}),
        threshold_db=6,
    )
    results, skipped = whole(run, analyser="meshcore")
    assert not skipped
    (packet,) = results["1"]["packets"]
    assert packet["ok"] and packet["payload_name"] == "GRP_TXT"
    assert packet["encrypted"] is (text is None)
    assert packet["decrypted_with"] == ("public key" if text is not None else None)
    assert packet["content"].get("text") == text
    assert whole(run, analyser="lora")[0]["1"]["values"]["lora_payload_hex"] == expected["payload_hex"]


def test_real_meshcore_hashtag_fixture_opens_with_its_hashtag(tmp_path):
    stem = IQ / "lora-meshcore-scotland"
    meta = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8"))
    expected = meta["expected"]
    raw = np.frombuffer(gzip.decompress(stem.with_suffix(".u8.gz").read_bytes()), np.uint8)
    run = analyse_to(
        tmp_path,
        raw,
        sample_rate=meta["sample_rate"],
        offset_hz=meta["offset_hz"],
        manifest=_manifest(expected["sf"], expected["bw_hz"], meshcore={"options": {"hashtags": ["#scotland"]}}),
        threshold_db=6,
    )
    results, skipped = whole(run, analyser="meshcore")
    assert not skipped
    (packet,) = results["1"]["packets"]
    assert packet["encrypted"] is False
    assert packet["decrypted_with"] == "#scotland (hashtag)"
    assert packet["content"]["text"]
    assert results["1"]["values"]["meshcore_decrypted_with"] == "#scotland (hashtag)"


@pytest.mark.parametrize(
    ("analyser", "sync", "payloads"),
    [
        (meshtastic, 0x2B, [synthetic.meshtastic_frame(data=b"x" * length) for length in (4, 42)]),
        (meshcore, 0x12, [synthetic.meshcore_group_text(text="x" * length) for length in (4, 42)]),
    ],
)
def test_mesh_packets_carry_their_matching_frame_airtime(analyser, sync, payloads):
    from workbench.dsp.core import _complex_from

    rate = 240_000
    raw = np.concatenate([synthetic.lora_packet(payload, sync_word=sync, rf_hz=0, pad=0.04) for payload in payloads])
    key = keyup_iq.KeyIQ(
        _complex_from(raw, 0, rate, 0), rate, 4.2, 0, len(raw) // 2, None, {"sfs": (8,), "bws": (62_500,)}
    )
    first, second = key.lora_scan.frames
    assert first.time_on_air_s < second.time_on_air_s
    result = analyser.run(key)
    table = result["table"]
    starts, times = (table["columns"].index(name) for name in ("t_s", "airtime_ms"))
    for packet, row, frame in zip(result["packets"], table["rows"], (first, second), strict=True):
        assert packet["t_s"] == row[starts] == pytest.approx(key.t0 + frame.t0_s)
        assert packet["airtime_ms"] == row[times] == pytest.approx(1000 * frame.time_on_air_s)
