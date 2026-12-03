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

from tests.decoder_helpers import fake_decoder, setting
from tests.fsk4_helpers import lab_capture
from tests.test_fsk4_trust import CLOSED, capture
from workbench import decoders
from workbench.analysis import builtins, keyup_audio
from workbench.analysis.builtins import am, audio, detector, dmr, fm, fsk2, fsk4, levels, m17, nxdn, p25, spectra, ssb
from workbench.analysis.declare import OPTION_TYPES
from workbench.analysis.result import SCOPES
from workbench.analysis.stream import detect
from workbench.dsp import codec2
from workbench.profiles import resolve_profile
from workbench.project.schema import BUILTIN_ANALYSERS
from workbench.sdk import synthetic

FS = 240_000
MODULES = {
    "am": am,
    "audio": audio,
    "detector": detector,
    "fm": fm,
    "fsk2": fsk2,
    "fsk4": fsk4,
    "dmr": dmr,
    "m17": m17,
    "levels": levels,
    "nxdn": nxdn,
    "p25": p25,
    "spectra": spectra,
    "ssb": ssb,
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
    clear and an encrypted P25 call (with a fake P25 voice decoder), and an NXDN48 and an NXDN96 call (with a fake
    NXDN voice decoder)."""
    profile = resolve_profile("bk4819-2fsk@1")
    voice = synthetic.tone_burst(1.0, 0.5, 300.0, 2500.0, 1000.0, amp=50, seed=3)
    dead = synthetic.dead_carrier(1.0, 0.5, 300.0, amp=50, seed=4)
    frame = synthetic.fsk_frame(profile, 44, 7, 1200)
    return [
        _write(tmp_path, "voice", np.concatenate([voice, dead, frame])),
        _write(tmp_path, "ideal", lab_capture("ideal")),
        _write(tmp_path, "lossy", lab_capture("lossy")),
        _write(tmp_path, "closed", capture(**CLOSED)),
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
            heard = keyup_audio.load(det, keyup, path)
            seen["spectra"] |= set(spectra.run(heard)["values"])
            seen["audio"] |= set(audio.run(keyup.n, heard, tmp_path / "clips")["values"])
            seen["fsk2"] |= set(fsk2.run(heard, profiles)["values"])
            result = fm.run(heard, ctcss_hz=88.5)
            if not isinstance(result, fsk4.Skipped):
                seen["fm"] |= set(result["values"])
            if path.stem in ("am", "ssb"):
                analyser = MODULES[path.stem]
                result = analyser.run(heard, n=keyup.n, voice_dir=tmp_path / path.stem)
                if not isinstance(result, fsk4.Skipped):
                    seen[path.stem] |= set(result["values"])
            for analyser in (fsk4, m17):
                opts = {"explicit": True} if analyser is m17 else {}
                result = analyser.run(heard, **opts)
                if not isinstance(result, fsk4.Skipped):
                    seen[analyser.NAME] |= set(result["values"])
            if path.stem in ("ideal", "continuous"):
                result = dmr.run(heard, explicit=True)
                if not isinstance(result, fsk4.Skipped):
                    seen["dmr"] |= set(result["values"])
            if path.stem == "p25":  # with the owner's P25 decoder (a fake one here): the voice values
                decoder = decoders.validate("p25", setting(fake_decoder(tmp_path, name="fake-p25", record=19), 30))
                folder = tmp_path / "p25"
                result = p25.run(heard, n=keyup.n, frames_dir=folder, voice_dir=folder, decoder=decoder)
                if not isinstance(result, fsk4.Skipped):
                    seen["p25"] |= set(result["values"])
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
    return seen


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
        accepted = set(inspect.signature(module.run).parameters)
        for option in module.OPTIONS:
            assert option["name"] in accepted, f"{name} declares option {option['name']} that run() does not take"
    for analyser in (fsk4, dmr, m17):
        assert analyser.OPTIONS == ()
        assert "protocol" not in inspect.signature(analyser.run).parameters
    assert {"protocol", "dmr_sync_found", "m17_sync_found", "ber_est", "voice_decoded"}.isdisjoint(fsk4.VALUES)
