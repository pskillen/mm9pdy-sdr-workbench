"""The text of "Copy unique reference" (web/id-model.js) runs under Node."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

RUNS = "/home/me/.local/share/sdr-workbench/runs"
HOW = "how to read: docs/guide/agents-reading-results.md in the sdr-workbench repo"
RUN = f'{{ project: "d890-take3", id: "20261122-131500-take3", label: "B4 voice", rev: 2, runsDir: "{RUNS}" }}'


def run_module(source: str):
    script = f"""
import * as model from "{WEB / "id-model.js"}";
{source}
"""
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_keyup_block_names_what_is_on_screen_and_where_to_read_it():
    text = run_module(f"""
console.log(JSON.stringify(model.keyupBlock({RUN}, {{ n: 3, t0: 1.7, length_s: 0.44 }})));
""")
    assert text.split("\n") == [
        "SDR Workbench key-up d890-take3/20261122-131500-take3/2/3",
        "project: d890-take3",
        'run: 20261122-131500-take3 "B4 voice"',
        "revision: 2",
        "key-up: 3, at 1.70 s, 0.44 s long",
        f"run folder: {RUNS}/d890-take3/20261122-131500-take3",
        f"revision folder: {RUNS}/d890-take3/20261122-131500-take3/analysis/rev-2",
        "api: /api/runs/d890-take3/20261122-131500-take3/revs/2/keyups/3",
        HOW,
    ]


def test_a_label_with_a_quote_and_a_newline_stays_on_one_line_and_a_provisional_revision_says_so():
    text = run_module(f"""
const run = {{ ...{RUN}, label: 'say "hi"\\nsecond', provisional: true }};
console.log(JSON.stringify(model.runBlock(run)));
""")
    lines = text.split("\n")
    assert lines[2] == 'run: 20261122-131500-take3 "say \\"hi\\"\\nsecond"'
    assert lines[3] == "revision: 2 (provisional: covers the capture so far)"
    assert len(lines) == 8
    assert lines[-1] == HOW


def test_a_run_with_no_revision_leaves_the_revision_lines_out():
    text = run_module(f"""
console.log(JSON.stringify(model.runBlock({{ ...{RUN}, rev: null, label: "" }})));
""")
    assert text.split("\n") == [
        "SDR Workbench run d890-take3/20261122-131500-take3",
        "project: d890-take3",
        "run: 20261122-131500-take3",
        f"run folder: {RUNS}/d890-take3/20261122-131500-take3",
        HOW,
    ]


def test_the_project_block_and_a_block_without_the_runs_folder():
    result = run_module(f"""
const project = {{ id: "d890-take3", name: "D890 take 3", path: "/home/me/projects/d890" }};
console.log(JSON.stringify({{
  full: model.projectBlock({{ ...project, runsDir: "{RUNS}/" }}),
  bare: model.keyupBlock({{ project: "p", id: "r1", rev: 1 }}, {{ n: 1, t0: 0, length_s: 2 }}),
}}));
""")
    assert result["full"].split("\n") == [
        "SDR Workbench project d890-take3",
        'project: d890-take3 "D890 take 3"',
        "project folder: /home/me/projects/d890",
        f"runs folder: {RUNS}/d890-take3",
        "api: /api/projects/d890-take3",
        HOW,
    ]
    assert "folder" not in result["bare"]


def test_compare_gives_both_blocks_and_its_address_and_the_four_part_ref_round_trips():
    result = run_module(f"""
const a = {{ run: {RUN}, row: {{ n: 1, t0: 0.5, length_s: 1 }} }};
const b = {{ run: {{ ...{RUN}, id: "20261122-140000-x", label: "" }}, row: {{ n: 2, t0: 3, length_s: 0.5 }} }};
const text = model.compareBlock([a, b]);
const first = text.split("\\n")[0];
console.log(JSON.stringify({{ text, only: model.compareBlock([a, null]), ref: model.parseRef(first.split(" ").at(-1)) }}));
""")
    blocks = result["text"].split("\n\n")
    assert len(blocks) == 3
    assert blocks[0].startswith("SDR Workbench key-up d890-take3/20261122-131500-take3/2/1\n")
    assert blocks[1].startswith("SDR Workbench key-up d890-take3/20261122-140000-x/2/2\n")
    assert (
        blocks[2] == f"page: #/compare?a=d890-take3/20261122-131500-take3/2/1&b=d890-take3/20261122-140000-x/2/2\n{HOW}"
    )
    assert result["only"].endswith(f"page: #/compare?a=d890-take3/20261122-131500-take3/2/1\n{HOW}")
    assert result["text"].count(HOW) == 1
    assert result["ref"] == {"run": "d890-take3/20261122-131500-take3", "rev": 2, "n": 1}


def test_every_line_separator_in_a_label_is_escaped_so_the_value_stays_on_one_line():
    text = run_module(f"""
const run = {{ ...{RUN}, label: "a\\u2028b\\u2029c\\u0085d\\ne\\rf" }};
console.log(JSON.stringify(model.runBlock(run)));
""")
    line = text.split("\n")[2]
    assert line == 'run: 20261122-131500-take3 "a\\u2028b\\u2029c\\u0085d\\ne\\rf"'
    assert not any(ch in text for ch in "\u2028\u2029\u0085\r")
