"""The Catalog page's pure helpers (web/catalog-model.js) run under Node, on the real catalog the server builds."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from workbench.server import catalog

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def narrowed(query: str) -> dict:
    script = (
        f'import {{ narrow }} from "{WEB / "catalog-model.js"}";\n'
        'import { readFileSync } from "node:fs";\n'
        "const catalog = JSON.parse(readFileSync(0, 'utf8'));\n"
        f"console.log(JSON.stringify(narrow(catalog, {json.dumps(query)})));"
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        input=json.dumps(catalog.build()),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_an_empty_query_keeps_everything():
    whole = narrowed("")
    assert [row["name"] for row in whole["analysers"]] == [row["name"] for row in catalog.build()["analysers"]]
    assert whole["counts"]["blocks"] == len(catalog.build()["blocks"])


def test_every_word_must_match_and_only_matching_values_stay():
    found = narrowed("rms_dev")
    assert [row["name"] for row in found["analysers"]] == ["levels"]
    assert [item["name"] for item in found["analysers"][0]["values"]] == ["rms_dev_audio_hz"]
    assert [item["ref"] for item in found["values"]["refs"]] == ["levels.rms_dev_audio_hz"]
    assert found["counts"]["blocks"] == 0 and found["counts"]["sdk"] == 0


def test_an_analyser_name_keeps_all_its_values():
    found = narrowed("detector")
    assert [row["name"] for row in found["analysers"]] == ["detector"]
    assert len(found["analysers"][0]["values"]) == len(
        next(r for r in catalog.build()["analysers"] if r["name"] == "detector")["values"]
    )


def test_filtering_by_a_preset_name_keeps_the_preset_and_the_screen_log_type():
    found = narrowed("d890")
    assert [item["ref"] for item in found["screens"]["presets"]] == ["d890-list@1"]
    assert found["counts"]["screens"] >= 1
    assert [item["type"] for item in narrowed("screen-log")["screens"]["field_types"]] == ["screen-log"]
    assert narrowed("zzzz")["screens"]["presets"] == []


def test_a_query_reaches_every_section():
    assert narrowed("timer")["counts"]["blocks"] >= 1
    assert narrowed("verdict")["counts"]["sdk"] >= 1
    assert narrowed("argv")["counts"]["actions"] >= 1
    assert narrowed("producer")["counts"]["results"] >= 1
    assert narrowed("threshold")["counts"]["tests"] >= 1
    assert narrowed("badge")["counts"]["screens"] >= 1
    assert narrowed("zzzz")["counts"] == dict.fromkeys(narrowed("zzzz")["counts"], 0)
