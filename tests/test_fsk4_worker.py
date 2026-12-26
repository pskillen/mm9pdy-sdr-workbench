"""fsk4 in the worker: per-key-up files, the skipped map, --only and carry-over, the summary, the export and the project."""

import csv
import io
import json

import numpy as np
import pytest

from tests.fsk4_helpers import analyse_to, build_run, lab_capture, legacy_fsk4, load, rev_dir, whole
from tests.project_helpers import DM32, copy_project, edit_manifest
from workbench.analysis import revs, worker
from workbench.analysis.builtins import fsk4
from workbench.analysis.worker import analyse_run
from workbench.project import validate_project
from workbench.sdk import synthetic
from workbench.store.export import write_export

FS = 240_000


def _scene():
    """A voice key-up, then the lab burst, then the lab preamble: key-ups 1, 2 and 3."""
    voice = synthetic.tone_burst(1.0, 0.5, 300.0, 2000.0, 1000.0, amp=45, seed=3)
    return np.concatenate([voice, lab_capture("ideal")])


@pytest.fixture(scope="module")
def scene(tmp_path_factory):
    return analyse_to(tmp_path_factory.mktemp("scene"), _scene(), name="scene")


def test_light_copies_in_the_shared_file_and_the_whole_result_in_its_own(scene):
    body = load(scene, "fsk4.json")
    assert sorted(body) == ["keyups", "skipped"]
    assert sorted(body["keyups"]) == ["2", "3"] and list(body["skipped"]) == ["1"]
    assert body["skipped"]["1"].startswith("no 2400 or 4800 Bd symbol clock")
    for n, light in body["keyups"].items():
        assert light["series"] == [] and light["series_file"] == f"fsk4/k{int(n):02d}.json"
        assert "density" not in light and "table" not in light
        assert len(json.dumps(light)) < 2_048, len(json.dumps(light))
        whole_result = load(scene, light["series_file"])
        assert (rev_dir(scene) / light["series_file"]).stat().st_size < 300_000
        assert whole_result["values"] == light["values"] and "series_file" not in whole_result
    k2 = load(scene, "fsk4/k02.json")
    assert [s["name"] for s in k2["series"]] == ["response", "coherence", "histogram"]
    assert [d["name"] for d in k2["density"]] == ["raw", "rrc0.5", "rrc0.2"] and k2["table"]["rows"]


@pytest.fixture
def legacy_scene(tmp_path):
    folder = legacy_fsk4(tmp_path / "runs" / "default", "lab")
    write_export(folder, 1)
    return folder


def test_a_stored_summary_row_carries_the_eye_for_analysed_keyups_and_null_for_the_rest(tmp_path, legacy_scene):
    from tests.test_runs_api import authorize, make_client

    with make_client(tmp_path) as client:
        authorize(client)
        response = client.get(f"/api/runs/default/{legacy_scene.name}/revs/1/summary")
        assert response.status_code == 200
    rows = {row["n"]: row for row in response.json()["keyups"]}
    assert rows[1]["eye"] is None
    burst, preamble = rows[2]["eye"], rows[3]["eye"]
    # A stored summary keeps the shape it was written with: it has none of the later standard-view fields.
    later = {key for key in worker.EYE_VALUES if key.startswith("shaped_")} | {
        "baud",
        "pulse_fit",
        "nxdn_rate",
        "nxdn_standard_read",
        "ber_timing",
    }
    assert set(burst) == set(worker.EYE_VALUES) - later
    assert burst["mode"] == "4fsk" and burst["m17_src"] == "MM9PDY" and burst["m17_dst"] == "@ALL"
    assert burst["m17_lsf_crc_ok"] is True and burst["ber_est"] == 0.0 and burst["preamble_raw_peak_hz"] is None
    assert preamble["mode"] == "preamble" and preamble["preamble_matched_hz"] == pytest.approx(2412, rel=0.02)
    assert preamble["inner_hz"] is None and preamble["m17_sync_found"] is False


@pytest.mark.parametrize("expect", [False, True])
def test_full_reanalysis_of_a_legacy_snapshot_keeps_keyups_and_uses_m17_for_the_summary(legacy_scene, expect):
    folder = legacy_scene
    (folder / "iq.u8").write_bytes(_scene().tobytes())
    record_path = folder / "run.json"
    record = json.loads(record_path.read_text())
    record["project_snapshot"] = {"manifest": {"analysers": {"fsk4": {"options": {"protocol": "m17"}}}}}
    if expect:
        record["project_snapshot"]["manifest"]["analysers"]["m17"] = {"mode": "expect"}
    record_path.write_text(json.dumps(record), encoding="utf-8")
    revs.point_run_json(folder, revs.analysis_block(folder, 1, provisional=False, upto_bytes=None, threshold_db=10))
    original = {path.name: path.read_bytes() for path in rev_dir(folder).iterdir()}
    csv_before = (folder / "export" / "keyups.csv").read_bytes()

    analyse_run(folder, 2)

    old_rows = load(folder, "summary.json")["keyups"]
    new_rows = load(folder, "summary.json", 2)["keyups"]
    assert [(row["n"], row["t0"], row["t1"]) for row in new_rows] == [
        (row["n"], row["t0"], row["t1"]) for row in old_rows
    ]
    assert new_rows[0]["eye"] is None
    eye = new_rows[1]["eye"]
    assert set(eye) == set(worker.EYE_VALUES)
    mode_values = whole(folder, 2, analyser="m17")[0]["2"]["values"]
    assert eye == {key: mode_values.get(key) for key in worker.EYE_VALUES}
    stable = (
        "outer_hz",
        "inner_hz",
        "ratio",
        "eye_open",
        "eye_snr_db",
        "ber_est",
        "m17_src",
        "m17_dst",
        "m17_lsf_crc_ok",
    )
    assert {key: eye[key] for key in stable} == {key: old_rows[1]["eye"][key] for key in stable}
    generic = whole(folder, 2)[0]
    assert "m17_src" not in generic["2"]["values"]
    measured, skipped = whole(folder, 2, analyser="m17")
    if expect:
        assert measured["3"]["values"]["m17_sync_found"] is False
    else:
        assert "3" not in measured and skipped["3"]
    assert new_rows[2]["eye"] == {key: generic["3"]["values"].get(key) for key in worker.EYE_VALUES}
    assert {path.name: path.read_bytes() for path in rev_dir(folder).iterdir()} == original
    write_export(folder, 1)
    assert (folder / "export" / "keyups.csv").read_bytes() == csv_before


def test_the_keyup_route_returns_the_whole_m17_result(tmp_path):
    from tests.test_results_api import _poll
    from tests.test_runs_api import authorize, make_client, wait_for_run

    iq = tmp_path / "lab.u8"
    iq.write_bytes(lab_capture("ideal").tobytes())
    with make_client(tmp_path / "data", demo_iq=iq) as client:
        authorize(client)
        ref = client.post("/api/runs", json={}).json()
        wait_for_run(client, lambda run: run["rec"] and run["rec"]["samples"] >= int(4.7 * FS))
        client.post("/api/runs/current/stop")
        _poll(client, lambda run: run.get("analysis", {}).get("current_rev") == 1)
        base = f"/api/runs/{ref['project']}/{ref['id']}/revs/1"
        found = client.get(f"{base}/keyups/1").json()["results"]["m17"]
        assert "series_file" not in found and found["values"]["mode"] == "4fsk"
        assert [s["name"] for s in found["series"]] == ["response", "coherence", "histogram", "playback audio"]
        assert [d["name"] for d in found["density"]] == ["raw", "rrc0.5", "rrc0.2"]
        assert found["values"]["m17_src"] == "MM9PDY"
        summary = client.get(f"{base}/summary").json()
        assert summary["keyups"][0]["eye"]["mode"] == "4fsk"
        assert summary["keyups"][0]["eye"]["m17_src"] == "MM9PDY"
        assert client.get(f"{base}/keyups/1").json()["skipped"]["fm"] == "M17 frame sync on this key-up"


def _keyup_bodies(tmp_path, samples, n=(1,), project=None, projects=()):
    """Record `samples` through the demo source, analyse, and return `{n: GET .../keyups/n body}`."""
    from tests.test_results_api import _poll
    from tests.test_runs_api import authorize, make_client, wait_for_run

    iq = tmp_path / "scene.u8"
    iq.write_bytes(np.asarray(samples, np.uint8).tobytes())
    with make_client(tmp_path / "data", demo_iq=iq, projects=list(projects)) as client:
        authorize(client)
        if project:
            client.post("/api/projects/current", json={"id": project})
        ref = client.post("/api/runs", json={}).json()
        wait_for_run(client, lambda run: run["rec"] and run["rec"]["samples"] >= len(samples) // 2)
        client.post("/api/runs/current/stop")
        _poll(client, lambda run: run.get("analysis", {}).get("current_rev") == 1)
        base = f"/api/runs/{ref['project']}/{ref['id']}/revs/1"
        return {k: client.get(f"{base}/keyups/{k}").json() for k in n}


def test_the_keyup_route_says_why_a_keyup_has_no_fsk4_result_when_4fsk_is_in_play(tmp_path):
    """Another key-up of the revision got an eye, so the voice key-up's reason is worth showing."""
    bodies = _keyup_bodies(tmp_path, _scene(), n=(1, 2))
    assert "fsk4" not in bodies[1]["results"]
    assert bodies[1]["skipped"]["fsk4"].startswith("no 2400 or 4800 Bd symbol clock")
    assert bodies[1]["skipped"]["m17"].startswith("no 4800 Bd symbol clock")
    assert bodies[2]["skipped"]["fm"] == "M17 frame sync on this key-up"


def test_a_run_with_no_4fsk_anywhere_and_no_fsk4_setup_says_nothing_about_an_eye(tmp_path):
    voice = synthetic.tone_burst(1.0, 0.5, 300.0, 2000.0, 1000.0, amp=45, seed=3)
    [body] = _keyup_bodies(tmp_path, voice).values()
    assert "fsk4" not in body["results"] and "skipped" not in body


def test_a_project_that_sets_up_fsk4_hears_why_even_when_no_key_up_has_an_eye(tmp_path):
    from tests.project_helpers import UV5R

    folder = copy_project(UV5R, tmp_path / "project")
    edit_manifest(folder, lambda m: m["analysers"].update(fsk4={"options": {"protocol": "m17"}}))
    voice = synthetic.tone_burst(1.0, 0.5, 300.0, 2000.0, 1000.0, amp=45, seed=3)
    [body] = _keyup_bodies(tmp_path, voice, project="uv5r-mini-messaging", projects=[folder]).values()
    assert body["skipped"]["fsk4"].startswith("no 2400 or 4800 Bd symbol clock")
    assert body["skipped"]["m17"].startswith("no 4800 Bd symbol clock")


def test_only_fsk4_rewrites_fsk4_and_carries_the_others_over(tmp_path):
    folder = analyse_to(tmp_path, _scene(), name="only")
    before = {
        name: (rev_dir(folder) / name).read_bytes()
        for name in ("levels.json", "fsk2.json", "audio.json", "m17.json", "m17/k02.json")
    }
    analyse_run(folder, 2, only="fsk4")
    for name, content in before.items():
        assert (rev_dir(folder, 2) / name).read_bytes() == content, name
    assert (rev_dir(folder, 2) / "clips").is_dir() and (rev_dir(folder, 2) / "spectra" / "k02.json").exists()
    assert load(folder, "fsk4.json", 2)["keyups"].keys() == {"2", "3"}
    assert (rev_dir(folder, 2) / "fsk4" / "k02.json").exists()
    assert whole(folder, 2) == whole(folder, 1)


def test_only_m17_rewrites_its_result_and_carries_the_generic_eye(tmp_path):
    folder = analyse_to(tmp_path, _scene(), name="only-m17")
    analyse_run(folder, 2, only="m17")
    assert whole(folder, 2) == whole(folder, 1)
    assert load(folder, "summary.json", 2)["keyups"][1]["eye"]["m17_src"] == "MM9PDY"
    first = whole(folder, analyser="m17")[0]["2"]["values"]
    again = whole(folder, 2, analyser="m17")[0]["2"]["values"]
    # Codec 2's random phase for unvoiced sound runs on within a process, so two analyses in one process may differ a
    # little in the level readings made from the decoded samples (a fresh worker process reproduces them exactly).
    soft = {"voice_rms_dbfs", "voice_low_share", "voice_peak_dbfs", "voice_active_share"}
    assert first["voice_decoded"] is True and again["voice_decoded"] is True
    assert soft <= first.keys() and soft <= again.keys()
    assert {k: v for k, v in again.items() if k not in soft} == {k: v for k, v in first.items() if k not in soft}
    for key in soft:
        assert again[key] == pytest.approx(
            first[key], abs=3.0 if key == "voice_peak_dbfs" else 1.0 if key.endswith("dbfs") else 0.05
        )


def test_only_levels_carries_fsk4_and_its_folder_over(tmp_path):
    folder = analyse_to(tmp_path, _scene(), name="carry")
    analyse_run(folder, 2, only="levels")
    assert (rev_dir(folder, 2) / "fsk4.json").read_bytes() == (rev_dir(folder, 1) / "fsk4.json").read_bytes()
    for n in ("k02", "k03"):
        assert (rev_dir(folder, 2) / "fsk4" / f"{n}.json").read_bytes() == (
            rev_dir(folder, 1) / "fsk4" / f"{n}.json"
        ).read_bytes()
    assert load(folder, "summary.json", 2)["keyups"][1]["eye"]["mode"] == "4fsk"


def test_a_voice_only_run_leaves_the_csv_header_alone_and_writes_no_fsk4(tmp_path):
    from workbench.store.export import KEYUP_COLUMNS

    voice = synthetic.tone_burst(1.0, 0.5, 300.0, 2000.0, 1000.0, amp=45, seed=3)
    folder = analyse_to(tmp_path, voice, name="voice")
    header = next(csv.reader(io.StringIO((folder / "export" / "keyups.csv").read_text())))
    assert tuple(header) == KEYUP_COLUMNS
    assert load(folder, "fsk4.json")["keyups"] == {}
    assert all(not name.startswith("fsk4") for name in header)


def test_keyups_csv_gains_the_fsk4_columns_before_the_tags_only_when_a_keyup_has_fsk4(legacy_scene):
    from workbench.store.export import FSK4_COLUMNS, KEYUP_COLUMNS

    rows = list(csv.DictReader(io.StringIO((legacy_scene / "export" / "keyups.csv").read_text())))
    assert list(rows[0])[: len(KEYUP_COLUMNS)] == list(KEYUP_COLUMNS)
    assert list(rows[0])[len(KEYUP_COLUMNS) :] == [name for name, _ in FSK4_COLUMNS]
    voice, burst, preamble = rows
    assert voice["fsk4_mode"] == "" and voice["fsk4_outer_hz"] == ""
    assert (
        burst["fsk4_mode"] == "4fsk" and burst["fsk4_m17_src"] == "MM9PDY" and burst["fsk4_m17_dst"] == "'@ALL"
    )  # formula-safe: _cell quotes a leading @
    assert float(burst["fsk4_ratio"]) == pytest.approx(0.334, abs=0.005) and burst["fsk4_ber_est"] == "0.0"
    assert preamble["fsk4_mode"] == "preamble" and preamble["fsk4_ratio"] == "" and preamble["fsk4_m17_src"] == ""
    peak, matched = float(preamble["fsk4_preamble_raw_peak_hz"]), float(preamble["fsk4_preamble_matched_hz"])
    assert peak / matched == pytest.approx(1.41, abs=0.05)
    assert float(preamble["fsk4_preamble_raw_rms_hz"]) == pytest.approx(matched, rel=0.02)


def test_results_json_holds_the_mode_values_and_no_nan(scene):
    results = json.loads((scene / "export" / "results.json").read_text())
    json.dumps(results, allow_nan=False)
    by_n = {keyup["n"]: keyup for keyup in results["keyups"]}
    assert "fsk4" not in by_n[1]["values"]
    assert by_n[2]["values"]["m17"]["values"]["m17_src"] == "MM9PDY" and by_n[2]["values"]["m17"]["status"] == "ok"
    assert by_n[3]["values"]["fsk4"]["values"]["mode"] == "preamble"
    assert {a["name"] for a in results["analysers"]} >= {"fsk4", "m17", "levels", "fsk2"}
    for n in ("k02", "k03"):
        json.dumps(load(scene, f"fsk4/{n}.json"), allow_nan=False)


def test_an_exception_in_fsk4_is_an_error_result_for_that_keyup_and_the_others_still_run(tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("deliberate")

    monkeypatch.setattr(fsk4, "run", broken)
    folder = analyse_to(tmp_path, _scene(), name="broken")
    body = load(folder, "fsk4.json")
    assert sorted(body["keyups"]) == ["1", "2", "3"] and body["skipped"] == {}
    assert all(r["status"] == "error" and "deliberate" in r["error"] for r in body["keyups"].values())
    assert all(r["status"] == "ok" for r in load(folder, "levels.json")["keyups"].values())
    assert load(folder, "fsk2.json")["keyups"].keys() == {"1", "2", "3"}
    summary = load(folder, "summary.json")
    # fsk4's failure no longer blanks the eye: m17 confirms its own sync on the lab burst and supplies it.
    eyes = [row["eye"] for row in summary["keyups"]]
    assert eyes[0] is None and eyes[2] is None and summary["errors"] == 3
    assert eyes[1]["protocol"] == "m17" and eyes[1]["m17_sync_found"] is True


@pytest.mark.parametrize(
    ("hint", "mode"), [("dmr", "dmr"), ("m17", "m17"), ("nxdn96", "nxdn"), ("auto", None), ("p25", None)]
)
@pytest.mark.parametrize("expect", [False, True])
def test_a_legacy_project_hint_defaults_to_detect_unless_a_mode_is_expected(tmp_path, hint, mode, expect):
    manifest = {"analysers": {"fsk4": {"options": {"protocol": hint}}}}
    expected = mode if expect else None
    if expected is not None:
        manifest["analysers"][expected] = {"mode": "expect"}
    folder = analyse_to(tmp_path, synthetic.fsk4_burst(2.0, 0.3, outer_hz=1944.0, seed=5), manifest=manifest)
    assert whole(folder)[0]["1"]["values"]["mode"] == "4fsk"
    for name in ("dmr", "m17", "nxdn"):
        found, skipped = whole(folder, analyser=name)
        assert (list(found), list(skipped)) == ((["1"], []) if name == expected else ([], ["1"]))
        if name == expected:
            assert found["1"]["values"]["nominal_outer_hz"] == (1944.0 if name == "dmr" else 2400.0)
            if name == "nxdn":
                values = found["1"]["values"]
                assert values["nxdn_rate"] == 96 and values["sync"] is False and values["nxdn_frames"] == 0
            else:
                assert found["1"]["values"]["protocol"] == mode


@pytest.mark.parametrize(
    ("protocol", "fix"),
    [
        ("auto", "gate automatically"),
        ("m17", "`analysers.m17`"),
        ("dmr", "`analysers.dmr`"),
        ("nxdn96", "`analysers.nxdn`"),
        ("p25", "Available mode analysers"),
    ],
)
def test_validate_warns_about_obsolete_fsk4_protocol(tmp_path, protocol, fix):
    folder = copy_project(DM32, tmp_path / "p")
    edit_manifest(folder, lambda m: m.setdefault("analysers", {}).update(fsk4={"options": {"protocol": protocol}}))
    report = validate_project(folder)
    [warning] = [e for e in report.warnings if "fsk4" in e.where]
    assert warning.where == "project.json: analysers.fsk4.options.protocol"
    assert repr(protocol) in warning.message and fix in warning.fix
    assert not [e for e in report.errors if "fsk4" in e.where]


def test_validate_still_rejects_an_unknown_fsk4_option(tmp_path):
    folder = copy_project(DM32, tmp_path / "p")
    edit_manifest(folder, lambda m: m.setdefault("analysers", {}).update(fsk4={"options": {"depth": 3}}))
    [error] = [e for e in validate_project(folder).errors if "fsk4" in e.where]
    assert error.where == "project.json: analysers.fsk4.options.depth" and error.fix == "Remove this option"


def test_a_run_with_no_snapshot_still_works(tmp_path):
    folder = build_run(tmp_path, synthetic.fsk4_burst(2.0, 0.3, seed=5), name="plain")
    analyse_run(folder, 1)
    assert whole(folder)[0]["1"]["values"]["mode"] == "4fsk"


@pytest.mark.parametrize("entry", [None, False, [], {}, {"enabled": False}, {"enabled": True}, {"mode": ["off"]}])
def test_legacy_and_malformed_mode_entries_default_to_detect(entry):
    from workbench.analysis.builtins import mode_intent

    assert mode_intent(entry) == "detect"
    assert mode_intent(entry, named=True) == "expect"


def test_off_modes_are_never_run_or_carried_forward(tmp_path):
    from workbench.analysis.builtins import MODES

    folder = analyse_to(tmp_path, lab_capture())
    assert (rev_dir(folder) / "m17" / "k01.json").is_file()
    record_path = folder / "run.json"
    record = json.loads(record_path.read_text())
    manifest = {"analysers": {name: {"mode": "off", "enabled": True} for name in MODES}}
    record_path.write_text(json.dumps({**record, "project_snapshot": {"manifest": manifest}}))

    with pytest.raises(ValueError, match="m17 analyser is off"):
        analyse_run(folder, 2, only="m17")
    assert not rev_dir(folder, 2).exists()

    for rev, only in ((2, "levels"), (3, None)):
        analyse_run(folder, rev, only=only)
        assert (rev_dir(folder, rev) / "levels.json").is_file()
        for name in MODES:
            assert not (rev_dir(folder, rev) / f"{name}.json").exists()
            assert not (rev_dir(folder, rev) / name).exists()


def test_off_mode_is_rejected_before_analyse_is_queued(tmp_path):
    from tests.test_runs_api import authorize, make_client

    with make_client(tmp_path) as client:
        authorize(client)
        wb = client.app.state.wb
        manifest = {"analysers": {"m17": {"mode": "off"}}}
        ref = wb.recording.store.create("default", "free", {"project_snapshot": {"manifest": manifest}})
        response = client.post(f"/api/runs/{ref.project}/{ref.id}/analyse", json={"only": "m17"})
        assert response.status_code == 409
        assert response.json()["error"] == "The m17 analyser is off for this run."
