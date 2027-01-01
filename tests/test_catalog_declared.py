"""The anti-drift guarantee behind the catalog: each built-in analyser declares its values and options in code, and
this test runs every one on synthetic captures and compares what it emits with what it declares.

It fails when an analyser emits a value it does not declare (a new value nobody documented) and when it declares a
value that no scene makes it emit (a value that was removed or renamed). Values that only appear in a situation the
scenes below do not reach go in `NOT_REACHED`, each with the reason; the list is part of the review.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import numpy as np
import pytest

from tests import reference_modulation, reference_ysf
from tests.decoder_helpers import fake_decoder, setting
from tests.fsk4_helpers import analyse_to, lab_capture, load, rev_dir
from tests.test_fsk4_trust import CLOSED, capture
from tests.test_receiver_controls import _record
from workbench import decoders
from workbench.analysis import builtins, keyup_audio, keyup_iq
from workbench.analysis.builtins import (
    am,
    audio,
    detector,
    dmr,
    dpmr,
    fm,
    fsk2,
    fsk4,
    levels,
    lora,
    m17,
    meshcore,
    meshtastic,
    nxdn,
    p25,
    spectra,
    ssb,
    ysf,
)
from workbench.analysis.declare import OPTION_TYPES
from workbench.analysis.result import SCOPES
from workbench.analysis.stream import detect
from workbench.dsp import codec2
from workbench.profiles import resolve_profile
from workbench.project.schema import BUILTIN_ANALYSERS
from workbench.sdk import synthetic

FS = 240_000
DIGITAL = [(m17, "m17_frames"), (dmr, "dmr_bursts"), (nxdn, "nxdn_frames"), (p25, "p25_frames"), (ysf, "ysf_frames")]
# dPMR runs at 2400 Bd only, so the 4800 Bd unframed scene does not pass its clock test: it has its own.
FRAMED = [*DIGITAL, (dpmr, "dpmr_frames")]
MODULES = {
    "am": am,
    "audio": audio,
    "detector": detector,
    "fm": fm,
    "fsk2": fsk2,
    "fsk4": fsk4,
    "dmr": dmr,
    "dpmr": dpmr,
    "m17": m17,
    "levels": levels,
    "lora": lora,
    "meshtastic": meshtastic,
    "meshcore": meshcore,
    "nxdn": nxdn,
    "p25": p25,
    "spectra": spectra,
    "ssb": ssb,
    "ysf": ysf,
}
# Declared values no scene here can make an analyser emit, and why. Empty means every declared value was seen.
NOT_REACHED: dict[str, set[str]] = {}
if not codec2.available()[
    0
]:  # without libcodec2 no voice is decoded, so the values that only a decoded voice has never appear
    NOT_REACHED["m17"] = {key for key, item in m17.VALUES.items() if item.get("when") == m17._VOICE}


def _write(tmp_path: Path, name: str, iq: np.ndarray) -> Path:
    path = tmp_path / f"{name}.u8"
    np.asarray(iq, np.uint8).tofile(path)
    return path


def _scenes(tmp_path: Path) -> list[Path]:
    """Captures that between them make every analyser's every value appear: voice, a dead carrier and a CTCSS-only
    carrier, a clean 2-FSK frame and a noise burst, the lab M17 burst and preamble (ideal, lossy, closed eye), a
    synthetic DMR voice over (also with a fake DMR voice decoder), FM voice with a CTCSS tone and a DCS code, and a
    clear and an encrypted P25 call (with a fake P25 voice decoder), an NXDN48 and an NXDN96 call (with a fake
    NXDN voice decoder), and a standard 2400 Bd signal whose raw clock is too weak for the gate."""
    profile = resolve_profile("bk4819-2fsk@1")
    voice = synthetic.tone_burst(1.0, 0.5, 300.0, 2500.0, 1000.0, amp=50, seed=3)
    dead = synthetic.dead_carrier(1.0, 0.5, 300.0, amp=50, seed=4)
    frame = synthetic.fsk_frame(profile, 44, 7, 1200)
    return [
        _write(tmp_path, "ysf", reference_ysf.capture()),
        _write(tmp_path, "voice", np.concatenate([voice, dead, frame])),
        _write(tmp_path, "ideal", lab_capture("ideal")),
        _write(tmp_path, "lossy", lab_capture("lossy")),
        _write(tmp_path, "closed", capture(**CLOSED)),
        _write(tmp_path, "unframed", unframed()),
        _write(tmp_path, "weak2400", weak_2400()),
        _write(tmp_path, "dmr", synthetic.dmr_voice(4)),
        _write(tmp_path, "continuous", synthetic.dmr_voice(10, period="continuous")),
        _write(
            tmp_path, "fm", np.concatenate([synthetic.fm_voice(1.0, ctcss_hz=88.5), synthetic.fm_voice(1.0, dcs=0o023)])
        ),
        _write(
            tmp_path,
            "p25",
            np.concatenate(
                [
                    synthetic.p25_voice(2),
                    synthetic.p25_voice(1, dst=7654321, algid=0x84, kid=5, terminator="TDU", tsbk_opcodes=(0x3A,)),
                ]
            ),
        ),
        _write(tmp_path, "nxdn", np.concatenate([synthetic.nxdn_voice(2), synthetic.nxdn_voice(1, rate=96, cipher=3)])),
        _write(
            tmp_path,
            "dpmr",
            np.concatenate([synthetic.dpmr_voice(2), synthetic.dpmr_voice(2, plain_rrc=True, version=1, code=48)]),
        ),
        _write(tmp_path, "unframed2400", synthetic.fsk4_burst(2.0, 0.3, baud=2400.0, alpha=0.2, outer_hz=1050, seed=5)),
        _write(tmp_path, "lora", synthetic.lora_packet(b"catalogue")),
        _write(tmp_path, "am", synthetic.am_voice(1.25)),
        _write(tmp_path, "ssb", synthetic.ssb_voice(1.05, pauses=False, mirror_dbc=-17, residual_carrier_dbc=-19)),
    ]


def _emitted(tmp_path: Path) -> dict[str, set[str]]:
    seen: dict[str, set[str]] = {name: set() for name in MODULES}
    profiles = [resolve_profile("bk4819-2fsk@1")]
    for path in _scenes(tmp_path):
        det = detect(path, FS, 50_000.0, threshold_db=10.0)
        seen["detector"] |= set(detector.run(det)["values"])
        for keyup in det.keyups:
            seen["levels"] |= set(levels.run(det, keyup, path)["values"])
            if path.stem == "lora":
                result = lora.run(keyup_iq.load(det, keyup, path, scan_options=lora.scan_options()))
                assert not isinstance(result, fsk4.Skipped)
                seen["lora"] |= set(result["values"])
            heard = keyup_audio.load(det, keyup, path)
            seen["spectra"] |= set(spectra.run(heard)["values"])
            seen["audio"] |= set(audio.run(keyup.n, heard, tmp_path / "clips")["values"])
            seen["fsk2"] |= set(fsk2.run(heard, profiles)["values"])
            result = fm.run(heard, ctcss_hz=88.5, n=keyup.n, voice_dir=tmp_path / "fm")
            if not isinstance(result, fsk4.Skipped):
                seen["fm"] |= set(result["values"])
            if path.stem in ("am", "ssb"):
                analyser = MODULES[path.stem]
                result = analyser.run(heard, n=keyup.n, voice_dir=tmp_path / path.stem)
                if not isinstance(result, fsk4.Skipped):
                    seen[path.stem] |= set(result["values"])
            for analyser in (fsk4, m17):
                opts = {"expect": True} if analyser is m17 else {}
                result = analyser.run(heard, **opts)
                if not isinstance(result, fsk4.Skipped):
                    seen[analyser.NAME] |= set(result["values"])
            if path.stem in ("ideal", "continuous"):
                result = dmr.run(heard, expect=True)
                if not isinstance(result, fsk4.Skipped):
                    seen["dmr"] |= set(result["values"])
            if path.stem in ("ysf", "closed"):
                folder = tmp_path / "ysf"
                decoder = decoders.validate_dmr(setting(fake_decoder(tmp_path, name="fake-ysf"), 30))
                result = ysf.run(
                    heard, expect=True, n=keyup.n, frames_dir=folder, voice_dir=folder, voice_decoders={"dmr": decoder}
                )
                seen["ysf"] |= set(result["values"])
            if path.stem == "unframed":
                for analyser, _ in DIGITAL:
                    result = analyser.run(heard, expect=True)
                    seen[analyser.NAME] |= set(result["values"])
            if path.stem == "p25":  # with the owner's P25 decoder (a fake one here): the voice values
                decoder = decoders.validate("p25", setting(fake_decoder(tmp_path, name="fake-p25", record=19), 30))
                folder = tmp_path / "p25"
                result = p25.run(heard, n=keyup.n, frames_dir=folder, voice_dir=folder, decoder=decoder)
                if not isinstance(result, fsk4.Skipped):
                    seen["p25"] |= set(result["values"])
            if path.stem == "unframed2400":
                seen["dpmr"] |= set(dpmr.run(heard, expect=True)["values"])
            if path.stem == "dpmr":  # with the owner's dPMR decoder (a fake one here): the voice values
                decoder = decoders.validate("dpmr", setting(fake_decoder(tmp_path, name="fake-dpmr"), 30))
                folder = tmp_path / "dpmr"
                result = dpmr.run(heard, n=keyup.n, frames_dir=folder, voice_dir=folder, decoder=decoder)
                if not isinstance(result, fsk4.Skipped):
                    seen["dpmr"] |= set(result["values"])
            if path.stem == "nxdn":  # with the owner's NXDN decoder (a fake one here): the voice values
                decoder = decoders.validate("nxdn", setting(fake_decoder(tmp_path, name="fake-nxdn"), 30))
                folder = tmp_path / "nxdn"
                result = nxdn.run(heard, n=keyup.n, frames_dir=folder, voice_dir=folder, decoder=decoder)
                if not isinstance(result, fsk4.Skipped):
                    seen["nxdn"] |= set(result["values"])
            if path.stem == "dmr":  # the owner's decoder (a fake one here) adds the DMR voice values
                decoder = decoders.validate_dmr(setting(fake_decoder(tmp_path), 30))
                result = dmr.run(
                    heard,
                    n=keyup.n,
                    voice_dir=tmp_path / "voice",
                    frames_dir=tmp_path / "frames",
                    decoder=decoder,
                )
                seen["dmr"] |= set(result["values"])
    for analyser, payload, sync in (
        (meshtastic, synthetic.meshtastic_frame(), 0x2B),
        (meshcore, synthetic.meshcore_advert(), 0x12),
        (meshcore, synthetic.meshcore_group_text(), 0x12),
    ):
        path = _write(tmp_path, analyser.NAME, synthetic.lora_packet(payload, sync_word=sync))
        det = detect(path, FS, 50_000.0)
        key = keyup_iq.load(det, det.keyups[0], path, scan_options=lora.scan_options(sf=8, bw_hz=62_500))
        seen[analyser.NAME] |= set(analyser.run(key)["values"])
    return seen


def unframed():
    return synthetic.fsk4_burst(2.0, 0.3, outer_hz=1944, seed=5)


def weak_2400():
    """Random 2400 Bd symbols through the standard dPMR and NXDN48 pulse, 20 dB over the noise in 25 kHz."""
    symbols = np.random.default_rng(2).choice([1, 3, -1, -3], 4800)
    hz, _ = reference_modulation.shape_hz(symbols * 350, 100, "sinc")
    return _record(hz, 20)


@pytest.fixture
def unframed_audio(tmp_path):
    path = _write(tmp_path, "unframed", unframed())
    det = detect(path, FS, 50_000.0, threshold_db=10.0)
    return keyup_audio.load(det, det.keyups[0], path)


@pytest.mark.parametrize(("analyser", "count"), DIGITAL, ids=[mode.NAME for mode, _ in DIGITAL])
def test_detect_needs_frame_sync_and_expect_reports_the_completed_search(tmp_path, unframed_audio, analyser, count):
    skipped = analyser.run(unframed_audio)
    assert isinstance(skipped, fsk4.Skipped) and "sync" in skipped.reason
    artifacts = tmp_path / "artifacts"
    options = {"frames_dir": artifacts} if analyser is not m17 else {}
    options.update(n=1, voice_dir=artifacts)
    result = analyser.run(unframed_audio, expect=True, **options)
    values = result["values"]
    assert result["status"] == "ok" and values["sync"] is False
    assert values[count] == 0 and values["symbol_line"] >= fsk4.MIN_LINE
    assert values["eye_snr_db"] is not None and any("sync" in note for note in result["notes"])
    assert not any(key.startswith(("ber_", "voice_")) or key.endswith(("_src", "_dst", "_call")) for key in values)
    assert not artifacts.exists()


@pytest.mark.parametrize(
    ("analyser", "capture"),
    [
        pytest.param(m17, lab_capture, id="m17"),
        pytest.param(dmr, synthetic.dmr_voice, id="dmr"),
        pytest.param(nxdn, synthetic.nxdn_voice, id="nxdn"),
        pytest.param(dpmr, synthetic.dpmr_voice, id="dpmr"),
        pytest.param(ysf, reference_ysf.capture, id="ysf"),
        pytest.param(p25, synthetic.p25_voice, id="p25"),
    ],
)
def test_expect_keeps_the_confirmed_detect_result(tmp_path, monkeypatch, analyser, capture):
    # The M17 audio synthesis can vary between calls even with identical frames.
    monkeypatch.setattr(m17, "_voice", lambda *_, **__: ({}, []))
    path = _write(tmp_path, analyser.NAME, capture())
    det = detect(path, FS, 50_000.0, threshold_db=10.0)
    heard = keyup_audio.load(det, det.keyups[0], path)
    confirmed = analyser.run(heard)
    assert not isinstance(confirmed, fsk4.Skipped)
    assert analyser.run(heard, expect=True) == confirmed


@pytest.mark.parametrize(("analyser", "count"), FRAMED, ids=[mode.NAME for mode, _ in FRAMED])
def test_expect_reports_a_clock_reading_when_the_span_cannot_fit_an_eye(analyser, count):
    t = np.arange(480) / 48_000
    iq = np.exp(2j * np.pi * 1000 * t).astype(np.complex64)
    heard = keyup_audio.KeyAudio(iq, 0, 0, len(iq))
    assert isinstance(analyser.run(heard), fsk4.Skipped)
    result = analyser.run(heard, expect=True, near_gap=True)
    assert result["status"] == "ok" and result["values"]["sync"] is False
    assert "symbol_line" in result["values"]
    assert {count, "eye_snr_db"}.isdisjoint(result["values"])
    assert fsk4.NO_EYE in result["notes"] and fsk4.GAP_NOTE in result["notes"]


def test_p25_expect_reaches_worker_and_sdk(tmp_path):
    iq = unframed()
    manifest = {"analysers": {"p25": {"mode": "expect"}}}
    run = analyse_to(tmp_path, iq, manifest=manifest)
    result = load(run, "p25.json")
    assert result["skipped"] == {}
    assert result["keyups"]["1"]["status"] == "ok"
    assert result["keyups"]["1"]["values"]["sync"] is False
    assert not list((rev_dir(run) / "p25").glob("*.frames"))
    keyup, _ = synthetic.make_keyup(iq, builtins=("p25",))
    assert keyup.values["p25"]["sync"] is False


def test_every_builtin_emits_exactly_the_values_it_declares(tmp_path):
    seen = _emitted(tmp_path)
    problems = []
    for name, module in MODULES.items():
        declared = set(module.VALUES)
        undeclared = seen[name] - declared
        never = declared - seen[name] - NOT_REACHED.get(name, set())
        if undeclared:
            problems.append(f"{name} emits {sorted(undeclared)} but does not declare it in VALUES")
        if never:
            problems.append(f"{name} declares {sorted(never)} but no scene made it emit them")
    assert not problems, "\n".join(problems)


def test_declared_units_are_the_units_in_the_result(tmp_path):
    path = _write(tmp_path, "voice", synthetic.tone_burst(1.0, 0.5, 300.0, 2500.0, 1000.0, amp=50, seed=3))
    det = detect(path, FS, 50_000.0, threshold_db=10.0)
    result = levels.run(det, det.keyups[0], path)
    assert result["units"] == {key: item["unit"] for key, item in levels.VALUES.items() if item["unit"]}
    assert detector.run(det)["units"] == {"floor_db": "dB", "threshold_db": "dB", "seconds": "s"}


def test_the_registry_lists_every_builtin_module():
    on_disk = sorted(p.stem for p in builtins.FOLDER.glob("*.py") if p.stem != "__init__")
    assert list(builtins.NAMES) == on_disk
    assert sorted(builtins.NAMES) == sorted(BUILTIN_ANALYSERS)
    assert [row["name"] for row in builtins.declared()] == sorted(builtins.NAMES)
    for name in builtins.NAMES:
        assert (builtins.FOLDER / f"{name}.md").is_file(), f"{name}.md sidecar is missing"


@pytest.mark.parametrize("name", sorted(MODULES))
def test_declarations_are_well_formed(name):
    module = MODULES[name]
    assert module.NAME == name
    assert module.SCOPE in SCOPES
    assert module.SUMMARY.endswith(".") and module.VERSION
    for key, item in module.VALUES.items():
        assert item["meaning"].strip(), f"{name}.{key} has no meaning"
        assert set(item) <= {"unit", "meaning", "when"}
    for option in module.OPTIONS:
        assert option["type"] in OPTION_TYPES and option["meaning"].strip()
        assert (option["type"] == "choice") == ("choices" in option)


def test_declared_options_are_arguments_of_run():
    for name, module in MODULES.items():
        # LoRa's options set the search on the shared input before run() reads it.
        entrypoint = lora.scan_options if module is lora else module.run
        accepted = set(inspect.signature(entrypoint).parameters)
        for option in module.OPTIONS:
            assert option["name"] in accepted, (
                f"{name} declares option {option['name']} that {entrypoint.__name__}() does not take"
            )
    assert fsk4.OPTIONS == ()
    for analyser in (dmr, dpmr, m17, nxdn, p25):
        assert [option["name"] for option in analyser.OPTIONS] == ["max_analysed_s"]
    for analyser in (fsk4, dmr, m17):
        assert "protocol" not in inspect.signature(analyser.run).parameters
    assert {"dmr_sync_found", "m17_sync_found", "ber_est", "voice_decoded"}.isdisjoint(fsk4.VALUES)
    assert fsk4.VALUES["protocol"]["meaning"] == "The mode whose nominal deviation is used."  # NXDN48/dPMR at 2400 Bd
