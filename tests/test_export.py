import csv
import io
import itertools
import json
import wave

import numpy as np
import pytest

from tests.test_results_api import _poll
from tests.test_runs_api import authorize, make_client, wait_for_run
from workbench.analysis.worker import analyse_run
from workbench.sdk import synthetic
from workbench.store.export import EXPORT_NAMES, KEYUP_COLUMNS, build_results, keyups_csv

KEYUPS_HEADER = "n,t0_s,length_s,marker,level_db,snr_db,offset_hz,peak_dev_hz,rms_dev_audio_hz,silent,clip_frac,fsk_crc_ok,fsk_text,verdict,verdict_reason"


def _scene():
    return np.concatenate(
        [
            synthetic.tone_burst(1.0, 0.5, 300.0, 2000.0, 1000.0, amp=50, seed=3),
            synthetic.fsk_burst(44, 5, 1200, pad=0.4, seed=4),
        ]
    )


@pytest.fixture
def exported(make_run):
    folder = make_run(_scene())
    record = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    record.update(
        id="20261122-120000-free",
        project="default",
        label="Bench",
        started="2026-11-22T12:00:00+00:00",
        frequency_hz=433400000,
        workbench={"version": "0.1.0", "git_sha": "abc"},
        marks=[
            {"t": 0.2, "key": "1", "label": "Voice (marker)", "nonce": "a"},
            {"t": 3.0, "key": "3", "label": "Armed send 1200/16", "nonce": "b"},
        ],
    )
    (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
    analyse_run(folder, 1)
    return folder


def _results(folder):
    return json.loads((folder / "export" / "results.json").read_text(encoding="utf-8"))


def _rows(folder, name):
    return list(csv.DictReader(io.StringIO((folder / "export" / name).read_text(encoding="utf-8"))))


def test_edit_provenance_is_exported_conditionally(exported):
    summary_path = exported / "analysis" / "rev-1" / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["keyups"][0].update(
        manual="manual-1",
        identity={"kind": "manual", "id": "manual-1"},
        analyse_as={"identity": {"kind": "manual", "id": "manual-1"}, "analyser": "p25"},
    )
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    results = build_results(exported, 1)
    assert results["keyups"][0]["manual"] == "manual-1"
    assert results["keyups"][0]["analyse_as"]["analyser"] == "p25"
    rows = list(csv.DictReader(io.StringIO(keyups_csv(results))))
    assert (rows[0]["manual"], rows[0]["analyse_as"]) == ("manual-1", "p25")
    assert (rows[1]["manual"], rows[1]["analyse_as"]) == ("", "")


def test_the_three_files_exist_after_analysis(exported):
    assert sorted(p.name for p in (exported / "export").iterdir()) == sorted(EXPORT_NAMES)
    assert not list((exported / "export").glob(".*"))  # no temp files left behind


def test_keyups_csv_has_the_header_and_one_row_per_keyup(exported):
    text = (exported / "export" / "keyups.csv").read_text(encoding="utf-8")
    assert text.splitlines()[0] == KEYUPS_HEADER == ",".join(KEYUP_COLUMNS)
    rows = _rows(exported, "keyups.csv")
    assert [row["n"] for row in rows] == ["1", "2"]
    voice, data = rows
    assert voice["marker"] == "Voice (marker)"
    assert (
        data["marker"] == "Voice (marker)"
    )  # the nearest mark at or before the key-up (the 3.0 s mark comes after it)
    assert voice["silent"] == "false"
    assert float(voice["length_s"]) == pytest.approx(1.0, abs=0.08)
    assert float(voice["peak_dev_hz"]) > 1000
    assert voice["fsk_crc_ok"] == "false"
    assert voice["fsk_text"] == ""
    assert data["fsk_crc_ok"] == "true"
    assert data["fsk_text"] == "MM9PDY TEST 005"


def test_power_snr_csv_is_the_prototype_format(exported):
    text = (exported / "export" / "power_snr.csv").read_text(encoding="utf-8")
    assert text.splitlines()[0] == "t_s,power_db,snr_db,transmission"
    rows = _rows(exported, "power_snr.csv")
    times = [float(r["t_s"]) for r in rows]
    assert len(rows) == pytest.approx(max(times) / 0.02, rel=0.02)
    assert [round(b - a, 3) for a, b in itertools.pairwise(times)][:5] == [0.02] * 5
    on = [float(r["t_s"]) for r in rows if r["transmission"] == "1"]
    keyups = _results(exported)["keyups"]
    assert min(on) >= keyups[0]["t0"] - 0.02
    assert any(r["transmission"] == "0" for r in rows)
    assert float(next(r for r in rows if r["transmission"] == "1")["snr_db"]) > 10


def test_results_json_has_the_documented_shape(exported):
    results = _results(exported)
    assert set(results) == {"run", "rev", "provisional", "verdict", "keyups", "analysers"}
    assert results["run"] == {
        "project": "default",
        "id": "20261122-120000-free",
        "label": "Bench",
        "started": "2026-11-22T12:00:00+00:00",
        "frequency_hz": 433400000,
        "dongle": {"sample_rate": 240000, "offset_hz": 50000},
        "workbench": {"version": "0.1.0", "git_sha": "abc"},
    }
    assert results["rev"] == 1
    assert results["provisional"] is False
    voice, data = results["keyups"]
    for keyup in (voice, data):
        assert set(keyup) >= {"n", "t0", "t1", "length_s", "tags", "marker", "values"}
        assert keyup["tags"] == {}
        assert set(keyup["values"]) - {"fm"} == {"levels", "spectra", "audio", "fsk2"}  # fm only where it is voice
        assert all(set(found) == {"values", "status"} for found in keyup["values"].values())
    assert voice["values"]["audio"]["values"]["clip"] == "k01.wav"
    assert data["values"]["fsk2"]["values"]["crc_ok"] is True
    assert data["values"]["fsk2"]["values"]["fields"]["seq"] == 5
    assert data["values"]["levels"]["values"]["level_db"] > 20
    names = [a["name"] for a in results["analysers"]]
    assert names == ["detector", "levels", "spectra", "audio", "fsk2", "fm"]  # p25, nxdn and fsk4 skipped every key-up
    assert all(set(a) == {"name", "version", "sha256", "status"} and a["status"] == "ok" for a in results["analysers"])
    assert all(len(a["sha256"]) == 64 for a in results["analysers"])
    json.dumps(results, allow_nan=False)  # no NaN or Infinity: any JSON reader takes it


def test_the_export_is_rewritten_for_each_revision(exported):
    assert _results(exported)["rev"] == 1
    analyse_run(exported, 2, upto_bytes=2 * 240_000 * 2)  # a provisional pass over the first two seconds
    results = _results(exported)
    assert results["rev"] == 2 and results["provisional"] is True
    assert [k["n"] for k in results["keyups"]] == [1]
    assert [r["n"] for r in _rows(exported, "keyups.csv")] == ["1"]
    assert not list((exported / "export").glob(".*"))


def test_a_failed_export_does_not_fail_the_analysis(make_run, monkeypatch, capsys):
    from workbench.analysis import worker

    def broken(*args):
        raise OSError("read-only")

    monkeypatch.setattr(worker, "write_export", broken)
    folder = make_run(_scene())
    worker.analyse_run(folder, 1)
    last = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert last["export_error"] == "OSError: read-only"
    assert (folder / "analysis" / "rev-1" / "summary.json").is_file()


def test_no_export_flag_leaves_the_folder_alone(make_run):
    folder = make_run(_scene())
    analyse_run(folder, 1, export=False)
    assert not (folder / "export").exists()


def test_a_run_with_no_keyups_exports_headers_only(make_run):
    folder = make_run(synthetic.noise(2, sigma=1.0, seed=9))
    analyse_run(folder, 1)
    assert (folder / "export" / "keyups.csv").read_text(encoding="utf-8").splitlines() == [KEYUPS_HEADER]
    assert _results(folder)["keyups"] == []


def test_download_and_clip_routes(tmp_path):
    with make_client(tmp_path) as client:
        # Every route needs the token.
        for url in (
            "/api/runs/current/export/results.json",
            "/api/runs/default/x/export/keyups.csv",
            "/api/runs/current/revs/1/clips/1.wav",
        ):
            assert client.get(url).status_code == 401
        authorize(client)
        assert client.get("/api/runs/current/export/results.json").status_code == 404  # no run yet
        ref = client.post("/api/runs", json={"label": "Export"}).json()
        wait_for_run(client, lambda run: run["rec"] and run["rec"]["samples"] >= 4 * 240_000)
        assert client.post("/api/runs/current/stop").status_code == 204
        _poll(client, lambda run: run.get("analysis", {}).get("current_rev") == 1)
        base = f"/api/runs/{ref['project']}/{ref['id']}"

        listing = client.get(f"{base}/export/keyups.csv")
        assert listing.status_code == 200
        assert listing.headers["content-type"].startswith("text/csv")
        assert f'filename="{ref["id"]}-keyups.csv"' in listing.headers["content-disposition"]
        assert listing.headers["content-disposition"].startswith("attachment")
        assert listing.text.splitlines()[0] == KEYUPS_HEADER
        assert len(listing.text.splitlines()) >= 2
        results = client.get("/api/runs/current/export/results.json")
        assert results.status_code == 200
        assert results.headers["content-type"].startswith("application/json")
        assert results.headers["cache-control"] == "no-store"
        assert results.json()["run"]["id"] == ref["id"]
        assert client.get(f"{base}/export/power_snr.csv").status_code == 200
        record = client.get(f"{base}/export/run.json")
        assert record.json()["id"] == ref["id"]
        capture = client.get(f"{base}/export/iq.u8")
        assert capture.status_code == 200
        assert capture.headers["content-type"] == "application/octet-stream"
        assert len(capture.content) >= 4 * 240_000 * 2

        # Only the five names are served, and nothing can leave the run folder.
        for name in (
            "rec.json",
            "rtl.log",
            "..%2Frun.json",
            "..%2F..%2Fother%2Frun.json",
            "analysis",
            "%2e%2e%2frun.json",
        ):
            assert client.get(f"{base}/export/{name}").status_code == 404, name
        assert client.get("/api/runs/default/..%2F..%2Fetc/export/results.json").status_code == 404
        assert client.get("/api/runs/default/nothing/export/results.json").status_code == 404

        # Clips: the second key-up of the demo scene is the data burst.
        summary = client.get(f"{base}/revs/1/summary").json()
        assert len(summary["keyups"]) >= 2
        clip = client.get(f"{base}/revs/1/clips/1.wav")
        assert clip.status_code == 200
        assert clip.headers["content-type"] == "audio/wav"
        assert clip.content[:4] == b"RIFF" and clip.content[8:12] == b"WAVE"
        assert clip.headers["cache-control"] == "private, max-age=31536000, immutable"
        assert client.get("/api/runs/current/revs/1/clips/1.wav").headers["cache-control"] == "no-store"
        assert client.get(f"{base}/revs/1/clips/99.wav").status_code == 404
        assert client.get(f"{base}/revs/9/clips/1.wav").status_code == 404
        assert client.get(f"{base}/revs/1/clips/0.wav").status_code == 422
        assert client.get(f"{base}/revs/1/clips/..%2Frun.wav").status_code in (404, 422)
        # Decoded voice: served from the revision's fsk4 folder, same checks as a clip (this scene has no M17, so the
        # file is made here).
        from workbench.store.wav import write_wav

        folder = tmp_path / "runs" / ref["project"] / ref["id"] / "analysis" / "rev-1" / "fsk4"
        folder.mkdir(parents=True, exist_ok=True)
        write_wav(folder / "k02-voice.wav", np.zeros(800, "<i2"), 8000)
        assert client.get(f"{base}/revs/1/voice/1.wav").status_code == 404  # key-up 1 has no voice file
        voice = client.get(f"{base}/revs/1/voice/2.wav")
        assert voice.status_code == 200 and voice.headers["content-type"] == "audio/wav"
        assert voice.content[:4] == b"RIFF" and "content-disposition" not in voice.headers
        assert voice.headers["cache-control"] == "private, max-age=31536000, immutable"
        assert client.get("/api/runs/current/revs/1/voice/2.wav").headers["cache-control"] == "no-store"
        # P25, NXDN and dPMR write their voice beside their own frames files: the same route finds it.
        for mode, number in (("p25", 5), ("nxdn", 6), ("dpmr", 8)):
            (folder.parent / mode).mkdir(exist_ok=True)
            write_wav(folder.parent / mode / f"k{number:02d}-voice.wav", np.zeros(800, "<i2"), 8000)
            found = client.get(f"{base}/revs/1/voice/{number}.wav")
            assert found.status_code == 200 and found.content[:4] == b"RIFF", mode
            assert client.get(f"{base}/revs/1/voice/{number}.mp3").status_code == 404
        assert client.get(f"{base}/revs/1/voice/7.wav").status_code == 404
        saved = client.get(f"{base}/revs/1/voice/2.wav?download=1")
        assert saved.headers["content-disposition"] == f'attachment; filename="{ref["id"]}-k02-voice.wav"'
        assert client.get(f"{base}/revs/9/voice/2.wav").status_code == 404
        assert client.get(f"{base}/revs/1/voice/0.wav").status_code == 422
        assert client.get(f"{base}/revs/1/voice/..%2Frun.wav").status_code in (404, 422)
        assert client.get(f"{base}/revs/1/voice/2.wav", headers={"Authorization": ""}).status_code == 401
        # The MP3 goes through the same checks, with its own type and file name.
        assert client.get(f"{base}/revs/1/voice/2.mp3").status_code == 404  # no MP3 made for it
        (folder / "k02-voice.mp3").write_bytes(b"\xff\xf3\x38\xc4" + bytes(40))
        mp3 = client.get(f"{base}/revs/1/voice/2.mp3?download=1")
        assert mp3.status_code == 200 and mp3.headers["content-type"] == "audio/mpeg"
        assert mp3.headers["content-disposition"] == f'attachment; filename="{ref["id"]}-k02-voice.mp3"'
        assert client.get(f"{base}/revs/1/voice/0.mp3").status_code == 422
        assert client.get(f"{base}/revs/1/voice/2.mp3", headers={"Authorization": ""}).status_code == 401
        # The decode shows in the summary rows.
        decoded = [k["decode"] for k in summary["keyups"] if k["decode"] and k["decode"]["crc_ok"]]
        assert decoded and decoded[0]["seq"] == 3 and decoded[0]["profile"] == "bk4819-2fsk@1"
        assert decoded[0]["inferred"] is True and decoded[0]["bit_rate_nominal"] == 1200


def test_power_db_is_the_in_channel_power_of_the_bench_trace(make_run):
    from workbench.dsp import core

    iq = _scene()
    folder = make_run(iq)
    analyse_run(folder, 1)
    timeline = core.analyse(iq, {"sample_rate": 240_000, "offset_hz": 50_000.0})["timeline"]
    rows = _rows(folder, "power_snr.csv")
    count = min(len(rows), len(timeline["power_db"])) - 5
    assert count > 100
    ours = np.array([float(r["power_db"]) for r in rows[:count]])
    assert ours == pytest.approx(np.array(timeline["power_db"][:count]), abs=0.05)
    assert np.array([float(r["snr_db"]) for r in rows[:count]]) == pytest.approx(
        np.array(timeline["snr_db"][:count]), abs=0.1
    )


def test_text_a_spreadsheet_would_run_as_a_formula_is_quoted(make_run):
    from workbench.store.export import _cell

    quoted = [_cell(v) for v in ("=1+1", "+x", "-x", "@sum", "plain", None, 3)]
    assert quoted == ["'=1+1", "'+x", "'-x", "'@sum", "plain", "", "3"]
    folder = make_run(_scene())
    record = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    record["marks"] = [{"t": 0.1, "key": None, "label": "=HYPERLINK(1)", "nonce": "a"}]
    (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
    analyse_run(folder, 1)
    assert _rows(folder, "keyups.csv")[0]["marker"] == "'=HYPERLINK(1)"
    assert _results(folder)["keyups"][0]["marker"] == "=HYPERLINK(1)"  # JSON keeps the real label


def test_the_capture_cannot_be_downloaded_while_it_is_still_being_written(tmp_path):
    with make_client(tmp_path) as client:
        authorize(client)
        ref = client.post("/api/runs", json={}).json()
        wait_for_run(client, lambda run: run["rec"] and run["rec"]["samples"] >= 240_000)
        url = f"/api/runs/{ref['project']}/{ref['id']}/export/iq.u8"
        assert client.get(url).status_code == 409
        client.post("/api/runs/current/stop")
        wait_for_run(client, lambda run: run["state"] == "stopped")
        assert client.get(url).status_code == 200


def _keyup_row(n, values, tags=None):
    return {
        "n": n,
        "t0": float(n),
        "t1": n + 0.5,
        "length_s": 0.5,
        "marker": None,
        "values": values,
        "tags": tags or {},
        "input": {},
        "step": None,
        "superseded": False,
        "verdict": None,
    }


def test_plugin_columns_cover_a_missing_value_a_collision_and_formula_text():
    from workbench.store.export import keyups_csv

    lab = {"status": "ok", "verdict": None}
    results = {
        "keyups": [
            _keyup_row(
                1,
                {
                    "lab": {**lab, "values": {"x": 1, "only_first": 5, "words": "=SUM(1)", "flag": True, "none": None}},
                    "tag": {**lab, "values": {"kind": "ours"}},
                    "levels": {"status": "ok", "values": {"level_db": -3.0}},
                },
                {"kind": "voice"},
            ),
            _keyup_row(2, {"lab": {**lab, "values": {"x": 2, "words": "plain", "flag": False}}}),
        ]
    }
    rows = list(csv.DictReader(io.StringIO(keyups_csv(results))))
    header = list(rows[0])
    # Sorted by analyser then value; `tag_kind` is the real tag column, so the plug-in's gets `_2`.
    assert [name for name in header if name.startswith(("lab_", "tag_"))] == [
        "lab_flag",
        "lab_none",
        "lab_only_first",
        "lab_words",
        "lab_x",
        "tag_kind_2",
        "tag_kind",
    ]
    first, second = rows
    assert first["tag_kind"] == "voice" and first["tag_kind_2"] == "ours" and second["tag_kind_2"] == ""
    assert first["lab_x"] == "1" and second["lab_x"] == "2"
    assert first["lab_only_first"] == "5" and second["lab_only_first"] == ""  # missing on key-up 2
    assert first["lab_none"] == "" and first["lab_flag"] == "true" and second["lab_flag"] == "false"
    assert first["lab_words"] == "'=SUM(1)" and second["lab_words"] == "plain"


def test_mixed_mode_csv_groups_keep_the_legacy_header_and_reserve_new_mode_columns():
    from workbench.store.export import FSK4_COLUMNS, KEYUP_COLUMNS, keyups_csv

    results = {
        "keyups": [
            _keyup_row(
                1,
                {
                    "m17": {"values": {"m17_dst": "@ALL", "m17_sync_found": True, "voice_quiet": False}},
                    "fsk4": {"values": {"mode": "4fsk"}},
                    "dmr_voice": {"verdict": None, "values": {"rms_dbfs": -12}},
                },
                {"radio": "A"},
            ),
            _keyup_row(2, {"dmr": {"values": {"dmr_src": 2357910, "dmr_lc_ok": True, "voice_rms_dbfs": -20}}}),
            _keyup_row(3, {}),
        ]
    }
    rows = list(csv.DictReader(io.StringIO(keyups_csv(results))))
    header = list(rows[0])
    legacy_header = [*KEYUP_COLUMNS, *(column for column, _ in FSK4_COLUMNS)]
    assert header[: len(legacy_header)] == legacy_header
    assert header[len(legacy_header)] == "dmr_mode"
    assert header.index("dmr_src") < header.index("m17_mode") < header.index("m17_dst")
    assert header[-2:] == ["dmr_voice_rms_dbfs_2", "tag_radio"]
    assert len(header) == len(set(header))
    assert not any(name.startswith(("dmr_dmr_", "m17_m17_")) for name in header)
    first, second, blank = rows
    assert (first["m17_dst"], first["m17_sync_found"], first["m17_voice_quiet"]) == ("'@ALL", "true", "false")
    assert (second["dmr_src"], second["dmr_lc_ok"], second["dmr_voice_rms_dbfs"]) == ("2357910", "true", "-20")
    assert first["dmr_src"] == second["m17_dst"] == ""
    assert first["dmr_voice_rms_dbfs_2"] == "-12" and second["dmr_voice_rms_dbfs_2"] == ""
    assert all(blank[column] == "" for column in header[len(KEYUP_COLUMNS) :])


def test_a_legacy_plugin_named_for_a_mode_still_exports_its_plugin_columns():
    from workbench.store.export import KEYUP_COLUMNS, keyups_csv

    results = {"keyups": [_keyup_row(1, {"dmr": {"verdict": None, "values": {"src": 123}}})]}
    rows = list(csv.reader(io.StringIO(keyups_csv(results))))
    assert rows[0] == [*KEYUP_COLUMNS, "dmr_src"]
    assert rows[1][-1] == "123"


def test_analog_csv_keeps_historical_plugin_columns_separate_from_builtin_measurements():
    from workbench.store.export import keyups_csv

    plugin = {
        "am": {"status": "ok", "verdict": None, "values": {"carrier_dbfs": 9}},
        "ssb": {"status": "ok", "verdict": None, "values": {"sideband": "custom"}},
    }
    failed = {"am": {"status": "error", "values": {"carrier_dbfs": -8}}}
    rows = list(csv.reader(io.StringIO(keyups_csv({"keyups": [_keyup_row(1, plugin), _keyup_row(2, failed)]}))))
    assert rows[0] == [*KEYUP_COLUMNS, "am_carrier_dbfs", "ssb_sideband"]
    assert rows[1][-2:] == ["9", "custom"]
    assert rows[2][-2:] == ["", ""]

    actual = {
        "am": {"status": "ok", "values": {"carrier_dbfs": -22, "over_modulation": False}},
        "ssb": {"status": "ok", "values": {"sideband": "usb"}},
    }
    results = {"keyups": [_keyup_row(1, plugin), _keyup_row(2, failed), _keyup_row(3, actual)]}
    legacy, error, measured = csv.DictReader(io.StringIO(keyups_csv(results)))
    assert legacy["am_carrier_dbfs"] == legacy["ssb_sideband"] == error["am_carrier_dbfs"] == ""
    assert (legacy["am_carrier_dbfs_2"], legacy["ssb_sideband_2"]) == ("9", "custom")
    assert (measured["am_carrier_dbfs"], measured["am_over_modulation"], measured["ssb_sideband"]) == (
        "-22",
        "false",
        "usb",
    )
    assert measured["ssb_residual_carrier_dbc"] == measured["am_carrier_dbfs_2"] == measured["ssb_sideband_2"] == ""


def test_analog_exports_and_revision_wav_reads(tmp_path):
    client = make_client(tmp_path)
    store = client.app.state.wb.recording.store
    ref = store.create("default", "free", {"dongle": {"sample_rate": 240_000, "offset_hz": 50_000}})
    am = synthetic.am_voice(1.8, depth=1.25, amp=38, offset_hz=85, seed=21)
    ssb = synthetic.ssb_voice(1.8, sideband="lsb", pauses=False, residual_carrier_dbc=-26, seed=22)
    np.concatenate([am, ssb]).tofile(ref.dir / "iq.u8")
    store.update(ref, state="stopped")
    analyse_run(ref.dir, 1)
    analyse_run(ref.dir, 2, only="am")
    directory = ref.dir / "analysis" / "rev-1"
    outside = tmp_path / "outside.wav"
    outside.write_bytes(b"outside")
    (directory / "am" / "k09-voice.wav").symlink_to(outside)
    (directory / "ssb" / "k02-voice.mp3").write_bytes(b"analog playback is WAV only")
    base = f"/api/runs/{ref.project}/{ref.id}/revs"

    with client:
        assert client.get(f"{base}/1/voice/1.wav?analyser=am").status_code == 401
        assert client.get("/api/runs/current/revs/1/voice/2.wav?analyser=ssb").status_code == 401
        authorize(client)
        assert client.get(f"{base}/1/voice/1.wav").status_code == 404
        assert client.get(f"{base}/1/voice/1.wav?analyser=ssb").status_code == 404
        assert client.get(f"{base}/1/voice/1.wav?analyser=../am").status_code == 422
        assert client.get(f"{base}/1/voice/9.wav?analyser=am").status_code == 404
        assert client.get(f"{base}/1/voice/2.mp3?analyser=ssb").status_code == 422
        for n, mode, other in ((1, "am", "ssb"), (2, "ssb", "am")):
            query = f"/voice/{n}.wav?analyser={mode}"
            old = client.get(f"{base}/1{query}")
            assert old.status_code == 200 and old.headers["content-type"] == "audio/wav"
            assert old.headers["cache-control"] == "private, max-age=31536000, immutable"
            assert "content-disposition" not in old.headers
            with wave.open(io.BytesIO(old.content)) as pcm:
                assert (pcm.getnchannels(), pcm.getsampwidth(), pcm.getframerate()) == (1, 2, 16_000)
            current = client.get(f"/api/runs/current/revs/2{query}&download=1")
            assert current.content == old.content and current.headers["cache-control"] == "no-store"
            assert current.headers["content-disposition"] == f'attachment; filename="{ref.id}-k{n:02d}-voice.wav"'
            detail = client.get(f"{base}/1/keyups/{n}").json()
            assert [series["name"] for series in detail["results"][mode]["series"]] == {
                "am": ["signed envelope", "audio spectrum", "playback audio"],
                "ssb": ["RF spectrum", "envelope power", "playback audio"],
            }[mode]
            assert detail["skipped"][other]

    exported = _results(ref.dir)
    am_row, ssb_row = exported["keyups"]
    assert am_row["values"]["am"]["values"]["over_modulation"] is True
    assert ssb_row["values"]["ssb"]["values"]["sideband"] == "lsb"
    am_csv, ssb_csv = _rows(ref.dir, "keyups.csv")
    assert am_csv["am_over_modulation"] == "true" and am_csv["ssb_sideband"] == ""
    assert ssb_csv["ssb_sideband"] == "lsb" and ssb_csv["am_carrier_dbfs"] == ""
    assert ssb_csv["ssb_opposite_sideband_suppression_db"] == ""


def test_analog_skip_visibility_follows_the_revision_and_enabled_project_intent(tmp_path):
    with make_client(tmp_path) as client:
        authorize(client)
        store = client.app.state.wb.recording.store
        ref = store.create(
            "default",
            "free",
            {"project_snapshot": {"manifest": {"analysers": {"am": {}, "ssb": {"enabled": False}}}}},
        )
        url = f"/api/runs/{ref.project}/{ref.id}/revs"
        for rev in (1, 2):
            directory = ref.dir / "analysis" / f"rev-{rev}"
            directory.mkdir(parents=True)
            (directory / "levels.json").write_text(json.dumps({"keyups": {"1": {"name": "levels"}}}))
            (directory / "am.json").write_text(json.dumps({"skipped": {"1": "AM reason."}, "keyups": {}}))
            (directory / "ssb.json").write_text(
                json.dumps(
                    {
                        "explicit": rev == 2,
                        "skipped": {"1": "SSB reason."},
                        "keyups": {"2": {"name": "ssb", "status": "error"}},
                    }
                )
            )
        assert client.get(f"{url}/1/keyups/1").json()["skipped"] == {"am": "AM reason."}
        assert client.get(f"{url}/2/keyups/1").json()["skipped"] == {"am": "AM reason.", "ssb": "SSB reason."}

        historical = ref.dir / "analysis" / "rev-3" / "plugins"
        historical.mkdir(parents=True)
        for mode in ("am", "ssb"):
            result = {"name": mode, "source": "plugin", "status": "ok", "values": {"voice_file": "k01-voice.wav"}}
            (historical / f"{mode}.json").write_text(json.dumps({"keyups": {"1": result}}))
        old = client.get(f"{url}/3/keyups/1")
        assert old.headers["cache-control"] == "no-store"
        assert "skipped" not in old.json()
        assert all(result["source"] == "plugin" for result in old.json()["results"].values())


def test_lora_export_and_keyup_details(tmp_path):
    with make_client(tmp_path) as client:
        authorize(client)
        store = client.app.state.wb.recording.store
        ref = store.create("default", "free", {"dongle": {"sample_rate": 240_000, "offset_hz": 50_000}})
        tone = synthetic.tone_burst(0.8, 0.5, 300, 2500, 1000)
        packet = synthetic.lora_packet(b"export")
        np.concatenate([tone, packet]).tofile(ref.dir / "iq.u8")
        store.update(ref, state="stopped")
        analyse_run(ref.dir, 1)

        base = f"/api/runs/{ref.project}/{ref.id}/revs/1/keyups"
        assert client.get(f"{base}/1").json()["skipped"]["lora"] == "no LoRa preamble"
        full = client.get(f"{base}/2").json()["results"]["lora"]
        assert full["series"][0]["name"] == "symbols"
        assert full["table"]["rows"][0][-1] == b"export".hex()

    blank, row = _rows(ref.dir, "keyups.csv")
    assert blank["lora_sync"] == ""
    assert row["lora_sync"] == "true"
    assert row["lora_sf"] == "8" and row["lora_bw_hz"] == "62500"
    assert row["lora_crc_ok"] == "true" and row["lora_payload_hex"] == b"export".hex()
    assert {"lora_symbols", "lora_table"}.isdisjoint(row)
    exported = _results(ref.dir)["keyups"][1]["values"]["lora"]
    assert exported["values"]["lora_payload_hex"] == b"export".hex()


def test_protocol_eye_exports_skip_diagnostics_and_keep_older_plugin_data_separate():
    from workbench.store.export import keyups_csv

    for mode in ("p25", "nxdn", "dpmr"):
        entries = [
            {"verdict": None, "values": {"outer_hz": 42}},
            {"status": "ok", "values": {"sync": False, "outer_hz": 500}},
            {"status": "stale", "values": {"outer_hz": 800}},
            {"status": "ok", "values": {"outer_hz": 1800, "decisions_reliable": False}},
        ]
        rows = [_keyup_row(i, {mode: entry}) for i, entry in enumerate(entries, start=1)]
        data = list(csv.DictReader(io.StringIO(keyups_csv({"keyups": rows}))))
        assert [row[f"{mode}_outer_hz"] for row in data] == ["", "", "", "1800"]
        assert [row[f"{mode}_outer_hz_2"] for row in data] == ["42", "", "", ""]
        assert data[-1][f"{mode}_decisions_reliable"] == "false"


def test_fm_filtered_playback_and_original_stay_aligned_across_revisions(tmp_path):
    client = make_client(tmp_path)
    store = client.app.state.wb.recording.store
    ref = store.create("default", "free", {"dongle": {"sample_rate": 240_000, "offset_hz": 50_000}})
    np.concatenate([synthetic.fm_voice(1.5, ctcss_hz=254.1), synthetic.fm_voice(1.5, dcs=0o023)]).tofile(
        ref.dir / "iq.u8"
    )
    store.update(ref, state="stopped")
    analyse_run(ref.dir, 1)
    analyse_run(ref.dir, 2, only="levels")
    base = f"/api/runs/{ref.project}/{ref.id}/revs"

    def samples(content):
        with wave.open(io.BytesIO(content)) as wav:
            assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (48_000, 1, 2)
            return np.frombuffer(wav.readframes(wav.getnframes()), "<i2")

    with client:
        assert client.get(f"{base}/1/voice/1.wav?analyser=fm").status_code == 401
        authorize(client)
        assert client.get(f"{base}/1/voice/1.mp3?analyser=fm").status_code == 422
        rows = client.get(f"{base}/1/summary").json()["keyups"]
        assert rows[0]["decode_mode"]["values"]["ctcss_hz"] == 254.1
        assert rows[1]["decode_mode"]["values"]["dcs_code"] == "023"
        for n in (1, 2):
            result = client.get(f"{base}/1/keyups/{n}").json()["results"]
            fm, original = result["fm"]["values"], result["audio"]["values"]
            assert fm["voice_t0_s"] == original["start_s"]
            assert fm["voice_seconds"] == pytest.approx(original["duration_s"], abs=0.001)
            assert result["fm"]["series"][-1]["name"] == "playback audio"
            detail = client.get(f"{base}/1/keyups/{n}/spectrogram?src=af&analyser=fm").json()
            assert detail["clock"] == "wav" and detail["rate"] == 48_000
            path = f"voice/{n}.wav?analyser=fm"
            filtered = client.get(f"{base}/1/{path}").content
            assert client.get(f"{base}/2/{path}").content == filtered
            raw, clean = samples(client.get(f"{base}/1/clips/{n}.wav").content), samples(filtered)
            assert len(raw) == len(clean)
            # Compare the same second inside the signal, clear of receiver noise in the context.
            start = len(raw) // 2 - 24_000
            spectra = [np.abs(np.fft.rfft(x[start : start + 48_000] * np.hanning(48_000))) for x in (raw, clean)]
            before, after = spectra
            assert np.linalg.norm(after[:261]) < 0.002 * np.linalg.norm(before[:261])
            assert np.linalg.norm(after[350:3000] - before[350:3000]) < 0.02 * np.linalg.norm(before[350:3000])
