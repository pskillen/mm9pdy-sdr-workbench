"""The pure helpers of the results-by-tag views (no DOM) run under Node, when it is installed."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run_module(source: str):
    script = (
        "import { rowLabel, rowId, findRow, supersededText, filterText, visibleKeyups, stepKeyup } "
        f'from "{WEB / "table-model.js"}";\n{source}'
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


TABLE = """
const table = { group_by: ["radio", "kind", "rate"], rows: [
  { key: { radio: "A", kind: "data", rate: 450 }, keyups: [3, 4] },
  { key: { radio: "A", kind: "voice", rate: "—" }, keyups: [1] },
] };
"""


def test_a_row_reads_as_its_group_by_values_and_is_found_again_by_them():
    found = run_module(
        TABLE
        + """
const id = rowId(table, table.rows[0]);
const newer = { ...table, rows: [table.rows[1], { key: { radio: "A", kind: "data", rate: 450 }, keyups: [3, 4, 9] }] };
console.log(JSON.stringify([rowLabel(table, table.rows[1]), findRow(newer, id).keyups, findRow(table, "nope"), findRow(table, null)]));
"""
    )
    assert found == ["A · voice · —", [3, 4, 9], None, None]


def test_the_filter_chip_and_the_visible_key_ups():
    found = run_module(
        TABLE
        + """
const rows = [{ n: 1 }, { n: 3 }, { n: 4 }];
console.log(JSON.stringify([filterText(table, table.rows[0]), filterText(table, table.rows[1]),
  visibleKeyups(rows, [3, 4]).map((r) => r.n), visibleKeyups(rows, null).length]));
"""
    )
    assert found == ["Row A · data · 450 · 2 key-ups", "Row A · voice · — · 1 key-up", [3, 4], 3]


def test_a_redone_key_up_names_its_attempt():
    found = run_module(
        'console.log(JSON.stringify([supersededText("send#1"), supersededText("send#12"), supersededText(null)]));'
    )
    assert found == ["attempt 1 (redone)", "attempt 12 (redone)", "redone"]


def test_stepping_walks_the_shown_key_ups_and_stops_at_either_end():
    found = run_module(
        """
const rows = [{ n: 1 }, { n: 3 }, { n: 4 }];
console.log(JSON.stringify([stepKeyup(rows, null, 1), stepKeyup(rows, null, -1), stepKeyup(rows, 3, 1),
  stepKeyup(rows, 3, -1), stepKeyup(rows, 4, 1), stepKeyup(rows, 1, -1), stepKeyup(rows, 2, 1), stepKeyup([], null, 1),
  stepKeyup([], null, -1), stepKeyup([{ n: 5 }], null, -1), stepKeyup([{ n: 5 }], 5, 1), stepKeyup([{ n: 5 }], 5, -1)]));
"""
    )
    assert found == [1, 4, 4, 1, None, None, 1, None, None, 5, None, None]
