import csv
import io
import json
from pathlib import Path

import numpy as np
import pytest

from workbench.analysis import table, worker
from workbench.sdk import synthetic
from workbench.store.export import table_csv

PROJECT = json.loads(
    (Path(__file__).parent / "fixtures/projects/uv5r-mini-messaging/project.json").read_text(encoding="utf-8")
)


def _step(uid, t, *, status="done", expect=1, block="prompt"):
    return {
        "uid": f"{uid}#1",
        "step_id": uid,
        "block": block,
        "status": status,
        "t_start": t,
        "expect": {"keyups": expect} if expect else None,
    }


def _keyup(n, t0, tags, *, crc=True, rx=None, superseded=False):
    return {
        "n": n,
        "t0": t0,
        "t1": t0 + 0.5,
        "tags": tags,
        "superseded": superseded,
        "decode": {"crc_ok": crc},
        "input": {"rx": rx} if rx else {},
    }


def _vote(verdict):
    return {"verdict": {"verdict": verdict}}


def scene():
    """The UV-5R Bench 2 shape: Radio A voice (two heard, one skipped), Radio A 450/16 off (three sends, one redone
    attempt set aside), Radio B 450/16 off (three sends, one never heard)."""
    voice = {"radio": "A", "kind": "voice", "bandwidth": 12500}
    a_data = {"radio": "A", "kind": "data", "rate": 450, "length": 16, "irq": "off", "bandwidth": 12500}
    b_data = {**a_data, "radio": "B"}
    record = {
        "project_snapshot": {"manifest": PROJECT},
        "tags_timeline": [
            {"t": None, "tags": voice, "source": "kv#1"},
            {"t": 20.0, "tags": a_data, "source": "r1#1"},
            {"t": 40.0, "tags": b_data, "source": "r2#1"},
        ],
        "steps": [
            _step("v1", 1.0),
            _step("v2", 5.0),
            _step("v3", 9.0, status="skipped"),
            _step("s1", 21.0),
            _step("s2", 25.0),
            _step("s3", 29.0),
            _step("s4", 41.0),
            _step("s5", 45.0),
            _step("s6", 49.0),
            _step("i1", 50.0, expect=0, block="input"),
        ],
    }
    keyups = [
        _keyup(1, 1.2, voice, crc=False),
        _keyup(2, 5.2, voice, crc=False),
        _keyup(3, 21.2, a_data, rx="Good"),
        _keyup(4, 25.2, a_data, rx="Bad", crc=False),
        _keyup(5, 29.2, a_data, rx="Good"),
        _keyup(6, 22.0, a_data, rx="Good", superseded=True),  # a redone attempt: left out of everything
        _keyup(7, 41.2, b_data, rx="Good"),
        _keyup(8, 45.2, b_data, rx="Drop", crc=False),
    ]
    tests = {
        "keyups": {
            "1": _vote("pass"),
            "2": _vote("unrated"),
            "3": _vote("pass"),
            "4": _vote("fail"),
            "5": _vote("warn"),
            "6": {"verdict": None, "votes": [], "superseded": True},
            "7": _vote("pass"),
            "8": _vote("pass"),
        }
    }
    return record, {"rev": 1, "keyups": keyups}, tests


def test_every_cell_of_the_uv5r_table_is_right():
    record, summary, tests = scene()
    found = table.build_table(record, summary, tests)
    assert found["timeline"] is True  # the run walked a timeline: the page opens on this table
    assert found["group_by"] == ["radio", "kind", "rate", "length", "irq"]
    assert [column["id"] for column in found["columns"]] == [
        "sent",
        "on_air",
        "decoded",
        "rx_good",
        "rx_bad",
        "rx_drop",
        "verdict",
    ]
    voice, a_data, b_data = found["rows"]
    assert voice["key"] == {"radio": "A", "kind": "voice", "rate": "—", "length": "—", "irq": "—"}
    assert voice["cells"] == {
        "sent": 2,  # the skipped v3 was not sent
        "on_air": 2,
        "decoded": 0,
        "rx_good": 0,
        "rx_bad": 0,
        "rx_drop": 0,
        "verdict": "unrated",
    }
    assert a_data["key"] == {"radio": "A", "kind": "data", "rate": 450, "length": 16, "irq": "off"}
    assert a_data["cells"] == {
        "sent": 3,
        "on_air": 3,  # key-up 6 is superseded
        "decoded": 2,
        "rx_good": 2,
        "rx_bad": 1,
        "rx_drop": 0,
        "verdict": "fail",
    }
    assert a_data["keyups"] == [3, 4, 5]
    assert a_data["counts"] == {"pass": 1, "unrated": 0, "warn": 1, "fail": 1}
    assert b_data["key"]["radio"] == "B"
    assert b_data["cells"] == {
        "sent": 3,  # one never heard: sent still counts it
        "on_air": 2,
        "decoded": 1,
        "rx_good": 1,
        "rx_bad": 0,
        "rx_drop": 1,
        "verdict": "pass",
    }
    assert found["totals"]["cells"] == {
        "sent": 8,
        "on_air": 7,
        "decoded": 3,
        "rx_good": 3,
        "rx_bad": 1,
        "rx_drop": 1,
        "verdict": "fail",
    }
    assert found["totals"]["counts"] == {"pass": 4, "unrated": 1, "warn": 1, "fail": 1}


def test_a_row_where_everything_was_dropped_still_has_its_row_and_an_unrated_verdict():
    record, summary, tests = scene()
    summary["keyups"] = [k for k in summary["keyups"] if k["n"] not in (7, 8)]
    last = table.build_table(record, summary, tests)["rows"][-1]
    assert last["key"]["radio"] == "B" and last["cells"]["sent"] == 3 and last["cells"]["on_air"] == 0
    assert last["verdict"] == "unrated"


def test_a_count_column_with_a_missing_ref_does_not_count():
    record, summary, tests = scene()
    config = {
        "group_by": ["radio"],
        "columns": [
            {"id": "good", "label": "Good", "count": 'input.rx == "Good"'},
            {"id": "ghost", "label": "Ghost", "count": "input.nothing_typed == 1"},
            {"id": "ok", "label": "CRC", "count": "fsk2.crc_ok == true"},
            {"id": "broken", "label": "Broken", "count": "input.rx =="},
        ],
    }
    results = {
        "fsk2": {
            str(k["n"]): {"status": "ok", "values": {"crc_ok": bool(k["decode"]["crc_ok"])}} for k in summary["keyups"]
        }
    }
    found = table.build_table(record, summary, tests, config, results)
    by = {row["key"]["radio"]: row["cells"] for row in found["rows"]}
    assert by["A"]["good"] == 2 and by["A"]["ghost"] == 0 and by["A"]["ok"] == 2
    assert by["B"]["good"] == 1 and by["B"]["ok"] == 1
    assert "not valid" in found["columns"][3]["error"] and by["A"]["broken"] == 0
    assert found["totals"]["cells"]["good"] == 3


def test_without_a_results_table_the_table_groups_by_every_tag_a_keyup_carries():
    record, summary, tests = scene()
    record["project_snapshot"]["manifest"] = {k: v for k, v in PROJECT.items() if k != "results_table"}
    found = table.build_table(record, summary, tests)
    # In declared order (radio, kind, rate, length, irq, bandwidth); only tags some key-up carries.
    assert found["group_by"] == ["radio", "kind", "rate", "length", "irq", "bandwidth"]
    assert [column["id"] for column in found["columns"]] == ["sent", "on_air", "decoded", "verdict"]
    assert len(found["rows"]) == 3


def test_mode_counts_use_result_expressions_and_decoded_still_counts_fsk_crc():
    rows = [_keyup(1, 1.0, {"radio": "A"}, crc=False), _keyup(2, 2.0, {"radio": "B"}, crc=False)]
    rows.append(_keyup(3, 3.0, {"radio": "A"}))
    results = {
        "dmr": {"1": {"status": "ok", "values": {"dmr_sync_found": True}}},
        "m17": {"2": {"status": "ok", "values": {"m17_lsf_crc_ok": True}}},
    }
    config = {
        "group_by": ["radio"],
        "columns": [
            "decoded",
            {"id": "dmr_sync", "label": "DMR sync", "count": "dmr.dmr_sync_found == true"},
            {"id": "m17_crc", "label": "M17 CRC", "count": "m17.m17_lsf_crc_ok == true"},
        ],
    }
    found = table.build_table({}, {"rev": 1, "keyups": rows}, {}, config, results)
    measures = ("decoded", "dmr_sync", "m17_crc")
    assert [tuple(row["cells"][key] for key in measures) for row in found["rows"]] == [(1, 1, 0), (0, 0, 1)]
    assert tuple(found["totals"]["cells"][key] for key in measures) == (1, 1, 1)


def test_analog_counts_use_succeeded_measurements_and_leave_decoded_on_fsk_crc():
    summary = {
        "rev": 1,
        "keyups": [
            _keyup(1, 1.0, {"radio": "A"}, crc=False),
            _keyup(2, 2.0, {"radio": "A"}, crc=True),
            _keyup(3, 3.0, {"radio": "B"}, crc=False),
            _keyup(4, 4.0, {"radio": "B"}, crc=False),
        ],
    }
    config = {
        "group_by": ["radio"],
        "columns": [
            "decoded",
            {"id": "am_clean", "label": "Clean AM", "count": "am.over_modulation == false"},
            {"id": "usb", "label": "USB", "count": 'ssb.sideband == "usb"'},
            {"id": "carrier", "label": "Carrier measured", "count": "ssb.residual_carrier_dbc < -20"},
        ],
    }
    results = {
        "am": {
            "1": {"status": "ok", "values": {"over_modulation": False}},
            "2": {"status": "ok", "values": {"carrier_dbfs": -15}},
        },
        "ssb": {
            "3": {"status": "ok", "values": {"sideband": "usb"}},
            "4": {"status": "error", "values": {"sideband": "usb", "residual_carrier_dbc": -28}},
        },
    }
    found = table.build_table({}, summary, {}, config, results)
    columns = ("decoded", "am_clean", "usb", "carrier")
    assert [tuple(row["cells"][column] for column in columns) for row in found["rows"]] == [(1, 1, 0, 0), (0, 0, 1, 0)]
    assert tuple(found["totals"]["cells"][column] for column in columns) == (1, 1, 1, 0)


def test_a_free_run_has_no_group_by_and_no_rows():
    found = table.build_table({}, {"rev": 1, "keyups": [_keyup(1, 1.0, {})]}, {"keyups": {"1": _vote("pass")}})
    assert found["group_by"] == [] and found["totals"]["cells"]["on_air"] == 1
    assert found["timeline"] is False


def test_a_keyup_without_a_group_by_tag_goes_in_a_dash_row():
    record, summary, tests = scene()
    summary["keyups"].append(_keyup(9, 55.0, {"radio": "B"}))
    found = table.build_table(record, summary, tests)
    assert found["rows"][-1]["key"] == {"radio": "B", "kind": "—", "rate": "—", "length": "—", "irq": "—"}


def test_table_csv_with_no_group_by_has_only_a_labelled_totals_row():
    found = table.build_table({}, {"rev": 1, "keyups": [_keyup(1, 1.0, {}), _keyup(2, 2.0, {})]}, {"keyups": {}})
    rows = list(csv.reader(io.StringIO(table_csv(found))))
    assert rows == [["row", "sent", "on_air", "decoded", "verdict"], ["total", "0", "2", "2", "unrated"]]
    empty = table_csv({"group_by": [], "columns": [{"id": "sent"}], "rows": [], "totals": {"cells": {"sent": 0}}})
    assert empty == "row,sent\ntotal,0\n"


def test_table_csv_quotes_tag_values_a_spreadsheet_would_run_as_a_formula():
    record, summary, tests = scene()
    summary["keyups"].append(_keyup(9, 60.0, {"radio": "=HYPERLINK(1)", "kind": "@x", "rate": -5}))
    text = table_csv(table.build_table(record, summary, tests))
    assert "'=HYPERLINK(1),'@x,-5," in text  # a number stays numeric: -5 is not quoted


def test_table_csv_has_the_tags_the_columns_and_a_totals_row():
    record, summary, tests = scene()
    rows = list(csv.reader(io.StringIO(table_csv(table.build_table(record, summary, tests)))))
    assert rows[0] == [
        "tag_radio",
        "tag_kind",
        "tag_rate",
        "tag_length",
        "tag_irq",
        "sent",
        "on_air",
        "decoded",
        "rx_good",
        "rx_bad",
        "rx_drop",
        "verdict",
    ]
    assert rows[2] == ["A", "data", "450", "16", "off", "3", "3", "2", "2", "1", "0", "fail"]
    assert rows[-1] == ["total", "", "", "", "", "8", "7", "3", "3", "1", "1", "fail"]
    assert len(rows) == 5


# -- through the worker ----------------------------------------------------------------------------------------------


@pytest.fixture
def run(make_run):
    iq = np.concatenate(
        [
            synthetic.tone_burst(1.0, 0.5, 300.0, 2000.0, 1000.0, amp=50, seed=3),
            synthetic.fsk_burst(44, 5, 1200, pad=0.4, seed=4),
        ]
    )
    folder = make_run(iq)
    record = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    record.update(
        project_snapshot={"manifest": PROJECT},
        tags_timeline=[{"t": None, "tags": {"radio": "A", "kind": "voice"}, "source": "kv#1"}],
        steps=[_step("v1", 0.0)],
    )
    (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
    return folder


def _read(folder, rev, name="table.json"):
    return json.loads((folder / "analysis" / f"rev-{rev}" / name).read_text(encoding="utf-8"))


def test_a_restore_changes_the_counts_in_the_next_revision_and_table_csv_follows(run):
    worker.analyse_run(run, 1)
    first = _read(run, 1)
    assert first["rows"][0]["cells"]["on_air"] == 2 and first["rows"][0]["cells"]["sent"] == 1
    record = json.loads((run / "run.json").read_text(encoding="utf-8"))
    first, second = [k["t0"] for k in _read(run, 1, "summary.json")["keyups"]]
    record["superseded"] = [{"attempt_uid": "v1#1", "t_from": 0.0, "t_to": (first + second) / 2}]
    (run / "run.json").write_text(json.dumps(record), encoding="utf-8")
    worker.retest_run(run, 2)  # what Redo's re-test does
    redone = _read(run, 2)
    assert redone["rows"][0]["cells"]["on_air"] == 1  # the first key-up is set aside
    assert redone["rows"][0]["keyups"] == [2]
    record["restored"] = [first]
    (run / "run.json").write_text(json.dumps(record), encoding="utf-8")
    worker.retest_run(run, 3)  # what Restore does
    assert _read(run, 3)["rows"][0]["cells"]["on_air"] == 2
    rows = list(csv.DictReader(io.StringIO((run / "export" / "table.csv").read_text(encoding="utf-8"))))
    assert rows[0]["on_air"] == "2" and rows[-1]["tag_radio"] == "total"
    assert (run / "export" / "table.csv").exists()


def test_a_revision_without_a_table_has_no_table_csv(run):
    worker.analyse_run(run, 1)
    (run / "analysis" / "rev-1" / "table.json").unlink()
    from workbench.store.export import write_export

    write_export(run, 1)
    assert not (run / "export" / "table.csv").exists()


def test_a_timeline_walked_through_the_run_engine_gives_the_table_counts(tmp_path):
    """The run engine writes the tags, steps, inputs and the redo into run.json; the worker's table reads them back."""
    from run_helpers import make_engine, prompt

    from workbench.profiles import resolve_profile

    manifest = {
        "results_table": {
            "group_by": ["radio", "kind"],
            "columns": ["sent", "on_air", "decoded", {"id": "good", "label": "Good", "count": 'input.rx == "Good"'}],
        }
    }
    fields = [{"name": "rx", "type": "choice", "options": ["Good", "Bad"]}]
    steps = [
        {"id": "ra", "block": "set-tags", "text": "A data", "tags": {"radio": "A", "kind": "data"}},
        prompt("s1", expect={"keyups": 1}),
        {"id": "i1", "block": "input", "text": "Q", "bind": "latest-keyup", "fields": fields},
        prompt("s2", expect={"keyups": 1}),
        prompt("s3", expect={"keyups": 1}),
    ]
    engine, recorder, _, _, store = make_engine(tmp_path, steps, manifest=manifest)
    profile = resolve_profile("bk4819-2fsk@1", None, None)
    frames = [synthetic.fsk_frame(profile, 16, seq, 1200, pad=0.5, seed=seq) for seq in (1, 2, 3)]
    spans, clock = [], 0.0
    for frame in frames:
        spans.append((clock, clock + len(frame) / 2 / 240_000))
        clock = spans[-1][1]

    def press(verb="next", body=None):
        engine.command(engine.view()["current"]["uid"], verb, body)

    ref = engine.start(None, "t")
    recorder.t = spans[0][0]
    press()  # the set-tags step
    recorder.keyups = [{"t0": spans[0][0] + 0.5, "t1": spans[0][1] - 0.5}]
    press()  # s1 heard
    recorder.t = spans[1][0]  # submitting the answer activates s2
    press("input", {"values": {"rx": "Good"}})  # answers the key-up of frame 1
    recorder.t = spans[2][0]
    press("redo")  # s2 attempt 1 is set aside: frame 2 belongs to it
    press()  # s2#2
    press()  # s3
    np.concatenate(frames).astype(np.uint8).tofile(ref.dir / "iq.u8")
    store.update(ref, dongle={"sample_rate": 240_000, "offset_hz": 50_000})
    record = json.loads((ref.dir / "run.json").read_text(encoding="utf-8"))
    assert ("s2#1", "overridden") in [(s["uid"], s["status"]) for s in record["steps"]] and record["superseded"]
    worker.analyse_run(ref.dir, 1)
    found = json.loads((ref.dir / "analysis" / "rev-1" / "table.json").read_text(encoding="utf-8"))
    [row] = found["rows"]
    assert row["key"] == {"radio": "A", "kind": "data"}
    assert row["cells"]["good"] == 1 and found["timeline"] is True
    assert (row["cells"]["sent"], row["cells"]["on_air"], row["cells"]["decoded"]) == (3, 2, 2)  # frame 2 set aside
