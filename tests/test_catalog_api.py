"""`GET /api/catalog`: built from the code, token-checked, and complete against the things it lists."""

import inspect
import json

import pytest

from tests.test_runs_api import authorize, make_client
from workbench import sdk
from workbench.analysis import builtins, external
from workbench.project import schema
from workbench.server import catalog


@pytest.fixture
def api(tmp_path):
    with make_client(tmp_path) as client:
        authorize(client)
        yield client


def test_the_catalog_needs_the_token(tmp_path):
    with make_client(tmp_path) as client:
        for path in ("/api/catalog", "/api/catalog/results-schema.json"):
            assert client.get(path).status_code == 401
        client.headers["Authorization"] = "Bearer wrong"
        assert client.get("/api/catalog").status_code == 401


def test_every_builtin_analyser_is_there_with_version_scope_and_values(api):
    body = api.get("/api/catalog").json()
    assert [row["name"] for row in body["analysers"]] == sorted(schema.BUILTIN_ANALYSERS)
    for row in body["analysers"]:
        assert row["version"] and row["scope"] in ("keyup", "capture") and row["summary"]
        assert row["values"], row["name"]
        assert row["doc_html"] and "<" in row["doc_html"], f"{row['name']} has no rendered sidecar"
    levels = next(row for row in body["analysers"] if row["name"] == "levels")
    assert levels["version"] == "1.2.0" and levels["scope"] == "keyup"
    assert {item["name"] for item in levels["options"]} == {"silent_rms_hz", "bandwidth_hz"}
    value = next(item for item in levels["values"] if item["name"] == "rms_dev_audio_hz")
    assert value["unit"] == "Hz" and value["meaning"]


def test_the_values_a_test_can_read_come_from_the_declarations(api):
    body = api.get("/api/catalog").json()["values"]
    refs = {item["ref"]: item for item in body["refs"]}
    assert refs["levels.rms_dev_audio_hz"]["unit"] == "Hz"
    declared = sum(len(row["values"]) for row in builtins.declared())
    assert len(refs) == declared
    names = [item["name"] for item in body["namespaces"]]
    assert {"tags.<name>", "input.<name>", "<analyser>", "<action>"} <= set(names)


def test_both_test_kinds_and_the_expression_language_are_there(api):
    tests = api.get("/api/catalog").json()["tests"]
    assert [item["kind"] for item in tests["kinds"]] == ["threshold", "python"]
    threshold = tests["kinds"][0]
    assert {"id", "kind"} <= {field["name"] for field in threshold["fields"]} | {"kind"}
    assert [field["name"] for field in threshold["fields"] if field["required"]] == ["id", "pass"]
    assert tests["operators"] == ["==", "!=", "<=", ">=", "<", ">"]
    assert {item["kind"] for item in tests["literals"]} == {"number", "text", "flag"}
    assert tests["functions"][0]["name"] == "abs"
    assert tests["python_contract"]["signature"] == "check(keyup, run)"


def test_every_timeline_block_and_action_kind_is_there_with_its_fields(api):
    body = api.get("/api/catalog").json()
    assert [block["name"] for block in body["blocks"]] == list(schema.BLOCKS)
    blocks = {block["name"]: block for block in body["blocks"]}
    for block in blocks.values():
        assert block["meaning"] and {"id", "text"} <= {field["name"] for field in block["fields"]}
    timer = {field["name"]: field for field in blocks["timer"]["fields"]}
    assert timer["seconds"]["required"] is True and timer["hint"]["required"] is False
    assert "block" not in timer
    assert [kind["kind"] for kind in body["actions"]["kinds"]] == ["check", "action", "results"]
    assert {"argv", "kind"} <= {field["name"] for field in body["actions"]["fields"]}


def test_the_screen_presets_section_lists_the_field_types_and_the_built_in_preset(api):
    body = api.get("/api/catalog").json()
    assert {"id": "screens", "title": "Screen presets"} in body["sections"]
    screens = body["screens"]
    declared = schema.InputField.model_fields["type"].annotation.__args__
    assert [item["type"] for item in screens["field_types"]] == list(declared)
    assert all(item["meaning"] for item in screens["field_types"]) and "screen-log" in declared
    (preset,) = screens["presets"]
    assert (
        preset["ref"] == "d890-list@1" and preset["rows"] == 4 and preset["max_chars"] == 16 and preset["text_x"] == 23
    )
    assert preset["size"] == [160, 128] and len(preset["row_boxes"]) == 4
    assert preset["badge_boxes"][1] == [5, 44, 15, 13]  # row 2 starts at y 40 (18 + 22); the badge is 4 below it
    assert {"label", "size", "regions", "rows"} <= {field["name"] for field in screens["preset_fields"]}


def test_the_sdk_names_are_listed_with_signatures_and_summaries(api):
    rows = {row["name"]: row for row in api.get("/api/catalog").json()["sdk"]}
    assert set(rows) == set(sdk.__all__)
    assert rows["verdict"]["signature"].startswith("(status: str, reason: str")
    assert rows["verdict"]["summary"].startswith("A verdict for the result")
    assert rows["smooth_mean"]["kind"] == "function"
    assert {"keyups", "previous", "between", "tags_at"} <= {item["name"] for item in rows["Run"]["members"]}
    assert "tone_burst" in {item["name"] for item in rows["synthetic"]["members"]}
    for row in rows.values():
        assert row["summary"], row["name"]


def test_the_results_file_summary_and_download(api):
    body = api.get("/api/catalog").json()["results"]
    keys = {item["name"]: item for item in body["keys"]}
    assert {"schema", "producer", "values", "series", "checks", "verdict", "keyups", "files", "notes"} <= set(keys)
    assert keys["schema"]["required"] and keys["producer"]["required"] and not keys["values"]["required"]
    assert all(item["meaning"] for item in keys.values())
    assert {item["name"] for item in keys["checks"]["shape"]} == {"id", "status", "reason"}
    download = api.get(body["download"])
    assert download.status_code == 200 and download.headers["content-type"] == "application/json"
    assert json.loads(download.text) == json.loads(external.SCHEMA_FILE.read_text(encoding="utf-8"))


def test_the_catalog_is_built_once_and_nothing_is_a_signature_string_of_a_private_thing():
    assert catalog.build() is catalog.build()
    text = json.dumps(catalog.build())
    assert "_iq_u8" not in text and "object at 0x" not in text
    assert inspect.signature(catalog.first_sentence)  # exercised below
    assert catalog.first_sentence("One line. More text.\n\nSecond paragraph.") == "One line."
    assert catalog.first_sentence("Wraps over\ntwo lines, then ends. Next.") == "Wraps over two lines, then ends."
