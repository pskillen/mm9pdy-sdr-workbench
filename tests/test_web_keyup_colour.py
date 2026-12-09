"""Colour by (web/keyup-colour.js): which colour each key-up gets in the overview strip and the tables, under Node."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

NAMES = (
    "colourOptions, defaultColourBy, chooseColourBy, colourKey, keyupColours, rowColours, "
    "rememberColourBy, rememberedColourBy"
)


def run_module(source: str):
    script = f'import {{ {NAMES} }} from "{WEB / "keyup-colour.js"}";\n{source}'
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


KEYUPS = """
const table = { timeline: "check", group_by: ["radio", "kind"], rows: [
  { key: { radio: "A", kind: "voice" }, keyups: [2] },
  { key: { radio: "A", kind: "data" }, keyups: [1, 3] },
  { key: { radio: "B", kind: "data" }, keyups: [] },
] };
const keyups = [
  { n: 1, step: "send#1", tags: { radio: "A", kind: "data" }, verdict: { status: "pass" },
    decode_mode: { mode: "dmr", values: { dmr_src: 2350123 } } },
  { n: 2, step: "talk#2", tags: { radio: "A", kind: "voice" }, verdict: { status: "fail" },
    decode_mode: { mode: "m17", values: { m17_src: "MM9PDY" } } },
  { n: 3, step: "send#2", tags: { radio: "A", kind: "data" }, verdict: { status: "warn" },
    decode_mode: { mode: "dmr", values: { dmr_src: 2350123 } } },
  { n: 4, superseded: true },
];
const pick = (map) => map && Object.fromEntries([...map].map(([n, c]) => [n, c.token]));
"""


def test_the_choices_follow_what_the_revision_carries():
    found = run_module(
        KEYUPS
        + """
console.log(JSON.stringify([colourOptions(keyups, table).map((o) => o.id), colourOptions([{ n: 1 }], null).map((o) => o.id)]));
"""
    )
    assert found == [
        ["off", "row", "step", "tag:radio", "tag:kind", "verdict", "mode", "source"],
        ["off", "verdict", "mode", "source"],
    ]


def test_table_row_by_default_for_a_timeline_run_off_for_a_free_one_and_a_stale_choice_falls_back():
    found = run_module(
        KEYUPS
        + """
const options = colourOptions(keyups, table);
const free = colourOptions([{ n: 1 }], null);
console.log(JSON.stringify([defaultColourBy(table), defaultColourBy(null), defaultColourBy({ group_by: ["radio"], rows: [] }),
  chooseColourBy("", options, table), chooseColourBy("step", options, table), chooseColourBy("row", free, null),
  chooseColourBy("mode", free, null)]));
"""
    )
    assert found == ["row", "off", "off", "row", "step", "off", "mode"]


def test_each_key_takes_the_next_slot_in_order_and_the_same_value_keeps_its_colour():
    found = run_module(
        KEYUPS
        + """
console.log(JSON.stringify([pick(keyupColours(keyups, "row", table)), pick(keyupColours(keyups, "step")),
  pick(keyupColours(keyups, "tag:kind")), pick(keyupColours(keyups, "source")), pick(keyupColours(keyups, "verdict")),
  keyupColours(keyups, "off"), Object.fromEntries([...rowColours(table, "row")].map(([id, c]) => [c.key, c.token])),
  rowColours(table, "step")]));
"""
    )
    rows, steps, kinds, sources, verdicts, off, table_rows, not_rows = found
    # Table rows take slots in the table's order; key-up 4 belongs to no row.
    assert rows == {"1": "--key-2", "2": "--key-1", "3": "--key-2", "4": "--key-other"}
    assert steps == {"1": "--key-1", "2": "--key-2", "3": "--key-1", "4": "--key-other"}  # the attempt is dropped
    assert kinds == {"1": "--key-1", "2": "--key-2", "3": "--key-1", "4": "--key-other"}
    assert sources == {"1": "--key-1", "2": "--key-2", "3": "--key-1", "4": "--key-other"}
    assert verdicts == {"1": "--connected", "2": "--danger", "3": "--warn-line", "4": "--key-other"}
    assert off is None
    assert table_rows == {"A · voice": "--key-1", "A · data": "--key-2", "B · data": "--key-3"}
    assert not_rows is None


def test_past_eight_keys_the_rest_share_the_other_colour():
    found = run_module(
        """
const keyups = Array.from({ length: 10 }, (_, i) => ({ n: i + 1, decode_mode: { mode: "dmr", values: { dmr_src: 100 + i } } }));
const colours = keyupColours(keyups, "source");
console.log(JSON.stringify([...colours.values()].map((c) => c.token)));
"""
    )
    assert found == [*(f"--key-{i}" for i in range(1, 9)), "--key-other", "--key-other"]


def test_the_key_text_names_what_the_colour_stands_for():
    found = run_module(
        KEYUPS
        + """
console.log(JSON.stringify([colourKey(keyups[0], "source"), colourKey(keyups[1], "mode"), colourKey(keyups[1], "step"),
  colourKey(keyups[0], "tag:radio"), colourKey(keyups[3], "tag:radio"), colourKey({ n: 9, decode_mode: { mode: "fm", values: {} } }, "source")]));
"""
    )
    assert found == ["dmr 2350123", "m17", "talk", "A", None, None]


def test_the_choice_is_remembered_per_project_and_kind_of_run():
    found = run_module(
        """
const store = new Map();
globalThis.localStorage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) };
rememberColourBy("p1", true, "verdict");
const kept = [rememberedColourBy("p1", true), rememberedColourBy("p1", false), rememberedColourBy("p2", true)];
globalThis.localStorage = { getItem: () => { throw new Error("private"); }, setItem: () => { throw new Error("private"); } };
rememberColourBy("p1", true, "mode");
console.log(JSON.stringify([...kept, rememberedColourBy("p1", true)]));
"""
    )
    assert found == ["verdict", "", "", ""]
