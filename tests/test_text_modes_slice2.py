"""TEXT analyser integration through the synthetic key-up harness."""

import numpy as np

from workbench.analysis.builtins import text5rm, textk5
from workbench.analysis.builtins.fsk4 import Skipped
from workbench.analysis.keyup_audio import KeyAudio
from workbench.dsp.text_codec import seal_5rm, seal_aes_header, seal_k5
from workbench.sdk.synthetic import make_keyup, text_packet


def test_named_synthetic_modes():
    for mode, kind, payload, expected in (
        ("text5rm", "5rm", seal_5rm("BAR", 1, 2), "BAR"),
        ("textk5", "k5", seal_k5("HELLO"), "HELLO"),
    ):
        key, _ = make_keyup(text_packet(payload, kind=kind), builtins=(mode,))
        assert key.values[mode][f"{mode}_text"] == expected
        assert key.values[mode][f"{mode}_ok"] is True


def test_gate_and_expect():
    key = KeyAudio(np.ones(48000, dtype=np.complex64), 0, 0, 48000)
    for module in (text5rm, textk5):
        assert isinstance(module.run(key), Skipped)
        assert module.run(key, expect=True)["values"]["sync"] is False


def test_aes_withholds_body():
    key, _ = make_keyup(text_packet(seal_aes_header(3, 4)), builtins=("text5rm",))
    values = key.values["text5rm"]
    assert values["text5rm_format"] == "aes"
    assert values["text5rm_ok"] is None
    assert "text5rm_raw_hex" not in values
    assert "text5rm_text" not in values


def test_real_fixtures():
    import gzip
    from pathlib import Path

    folder = Path(__file__).parent / "fixtures" / "iq"
    for mode, file, expected in (("text5rm", "text5rm-bar", "BOLD GOAT 22:BAR"), ("textk5", "textk5-hello", "HELLO")):
        iq = np.frombuffer(gzip.decompress((folder / f"{file}.u8.gz").read_bytes()), dtype=np.uint8)
        key, _ = make_keyup(iq, n=2 if mode == "textk5" else 1, builtins=(mode,))
        assert key.values[mode][f"{mode}_text"] == expected
        assert key.values[mode][f"{mode}_ok"] is True


def test_available_named_modes_respect_off():
    from workbench.server.routes_results import _available

    assert {"text5rm", "textk5"} <= set(_available({}))
    record = {"project_snapshot": {"manifest": {"analysers": {"text5rm": {"mode": "off"}}}}}
    assert "text5rm" not in _available(record)
    assert "textk5" in _available(record)


def test_automatic_synthetic_modes_are_opt_in():
    iq = text_packet(seal_5rm("BAR", 1, 2))
    key, _ = make_keyup(iq, builtins="all")
    assert "text5rm" not in key.values
    key, _ = make_keyup(iq, builtins="all", builtin_options={"text5rm": {"mode": "detect"}})
    assert key.values["text5rm"]["text5rm_text"] == "BAR"


def test_full_run_and_named_rerun(tmp_path):
    from tests.fsk4_helpers import analyse_to, load
    from workbench.analysis.builtins import MODES
    from workbench.analysis.worker import analyse_keyup, analyse_run

    settings = {name: {"mode": "off"} for name in MODES if name not in ("text5rm", "textk5")}
    folder = analyse_to(tmp_path, text_packet(seal_5rm("BAR", 1, 2)), manifest={"analysers": settings}, export=False)
    assert not (folder / "analysis/rev-1/text5rm.json").exists()
    analyse_keyup(folder, 2, base_rev=1, number=1, analyser="text5rm", export=False)
    assert load(folder, "text5rm.json", 2)["keyups"]["1"]["values"]["text5rm_text"] == "BAR"
    analyse_run(folder, 3, only="text5rm", export=False)
    result = load(folder, "text5rm.json", 3)["keyups"]["1"]["values"]
    assert result["text5rm_text"] == "BAR"


def test_analyse_api_refuses_explicit_off(monkeypatch):
    from types import SimpleNamespace

    from workbench.server import routes_results

    monkeypatch.setattr(routes_results, "_resolve", lambda *args: object())
    monkeypatch.setattr(routes_results, "_project_analysers", lambda ref: {"text5rm": {"mode": "off"}})
    response = routes_results._analyse(SimpleNamespace(), routes_results.AnalyseRequest(only="text5rm"), "default")
    assert response.status_code == 409


def test_geometry_change_reapplies_automatic_opt_in(tmp_path, monkeypatch):
    from tests.fsk4_helpers import analyse_to
    from workbench.analysis import worker
    from workbench.analysis.builtins import MODES

    settings = {name: {"mode": "off"} for name in MODES if name not in ("text5rm", "textk5")}
    folder = analyse_to(tmp_path, text_packet(seal_5rm("BAR", 1, 2)), manifest={"analysers": settings}, export=False)
    monkeypatch.setattr(worker, "_same_geometry", lambda *args: False)
    worker.analyse_run(folder, 2, only="text5rm", export=False)
    assert not (folder / "analysis/rev-2/text5rm.json").exists()


def test_catalog_schema_and_export_declare_modes():
    from tests.test_project_schema import MINIMAL
    from workbench.analysis.builtins import declared
    from workbench.project.schema import Manifest
    from workbench.store.export import _MODE_COLUMN_VALUES

    rows = {row["name"]: row for row in declared()}
    for name in ("text5rm", "textk5"):
        assert rows[name]["options"][0]["name"] == "rates"
        assert f"{name}_text" in _MODE_COLUMN_VALUES[name]
    manifest = Manifest.model_validate(
        {**MINIMAL, "analysers": {"text5rm": {"mode": "detect", "options": {"rates": [450]}}}}
    )
    assert manifest.analysers["text5rm"].mode == "detect"


def test_explicit_off_blocks_named_and_automatic_selftest(monkeypatch):
    from workbench.sdk import synthetic

    monkeypatch.setattr(
        synthetic,
        "_selftest_context",
        lambda: {"project_dir": None, "references": {}, "options": {}, "builtin_options": {"text5rm": {"mode": "off"}}},
    )
    iq = text_packet(seal_5rm("BAR", 1, 2))
    for builtins in (("text5rm",), "all"):
        key, _ = make_keyup(iq, builtins=builtins, builtin_options={"text5rm": {"mode": "detect"}})
        assert "text5rm" not in key.values
