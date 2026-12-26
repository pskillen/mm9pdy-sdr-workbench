"""The pure parts of Compare (web/compare-model.js) and linked axes (web/plots/axis.js) run under Node."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run_module(source: str):
    script = f"""
import * as model from "{WEB / "compare-model.js"}";
import {{ createAxis, linkAxes }} from "{WEB / "plots/axis.js"}";
{source}
"""
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_address_of_a_comparison_round_trips_and_rejects_nonsense():
    result = run_module("""
const { parseRef, refText, compareHash } = model;
const a = parseRef("default/20261118-131941-free/2/1");
console.log(JSON.stringify({
  a, text: refText(a), both: compareHash(a, parseRef("other/x1/1/12")), onlyA: compareHash(a, null), none: compareHash(null, null),
  bad: ["", "default/x/1", "default/x/0/1", "default/x/1/0", "../x/1/1", "default/X/1/1", "default/x/1/1/1", "default/x/1.5/1", null]
    .map((text) => parseRef(text)),
}));
""")
    assert result["a"] == {"run": "default/20261118-131941-free", "rev": 2, "n": 1}
    assert result["text"] == "default/20261118-131941-free/2/1"
    assert result["both"] == "#/compare?a=default/20261118-131941-free/2/1&b=other/x1/1/12"
    assert result["onlyA"] == "#/compare?a=default/20261118-131941-free/2/1"
    assert result["none"] == "#/compare"
    assert result["bad"] == [None] * 9


def test_delta_is_b_minus_a_and_missing_values_have_no_delta():
    result = run_module("""
const { metricRows, signed, plain } = model;
const row = (values, length_s) => ({ length_s, values });
const rows = metricRows(
  row({ level_db: 49.9, snr_db: 54.8, offset_hz: 379, peak_dev_hz: 357, rms_dev_audio_hz: 32.8, clip_frac: 0.02 }, 3.63),
  row({ level_db: 49.7, snr_db: 54.8, offset_hz: 363, peak_dev_hz: 43, rms_dev_audio_hz: null, clip_frac: 0 }, 4.09),
);
console.log(JSON.stringify({
  rows: Object.fromEntries(rows.map((r) => [r.key, [r.a, r.b, r.delta, signed(r.delta, r.digits)]])),
  noB: metricRows(row({ level_db: 1 }, 1), null).map((r) => r.delta),
  signs: [signed(1.234, 1), signed(-3.449, 1), signed(0.04, 1), signed(-0.04, 1), signed(null, 1), plain(-2, 0)],
}));
""")
    rows = result["rows"]
    assert rows["level_db"][2] == pytest.approx(-0.2) and rows["level_db"][3] == "−0.2"
    assert rows["snr_db"][3] == "0.0"
    assert rows["offset_hz"][2] == -16 and rows["peak_dev_hz"][3] == "−314"
    assert rows["rms_dev_audio_hz"][2] is None and rows["rms_dev_audio_hz"][3] == "—"
    assert rows["length_s"][2] == pytest.approx(0.46) and rows["length_s"][3] == "+0.46"
    assert rows["clip_pct"][2] == pytest.approx(-2) and rows["clip_pct"][3] == "−2.0"
    assert result["noB"] == [None] * 7
    assert result["signs"] == ["+1.2", "−3.4", "0.0", "0.0", "—", "−2"]


def test_spectrograms_are_moved_onto_one_db_range_without_changing_what_they_show():
    result = run_module("""
const { dbRange, remapSpectrogram, sharedSpan } = model;
const quiet = { db: [-100, -60], rows: [[0, 128, 255]] };
const loud = { db: [-80, -20], rows: [[0, 255]] };
const range = dbRange([quiet, loud, { rows: [] }, undefined]);
const a = remapSpectrogram(quiet, range);
const b = remapSpectrogram(loud, range);
console.log(JSON.stringify({
  range, a: Array.from(a.rows[0]), b: Array.from(b.rows[0]), db: [a.db, b.db],
  same: remapSpectrogram(quiet, [-100, -60]) === quiet, none: dbRange([{}]), span: sharedSpan([{ length_s: 3.63 }, { length_s: 4.09 }, null]),
}));
""")
    assert result["range"] == [-100, -20]
    # On -100..-20 dB: the quiet one's floor stays 0 and its -60 dB peak (its top level) lands halfway.
    assert result["a"] == [0, 64, 128]
    assert result["b"] == [64, 255]
    assert result["db"] == [[-100, -20], [-100, -20]]
    assert result["same"] is True and result["none"] is None
    assert result["span"] == pytest.approx(4.09)


def test_linked_axes_follow_each_other_in_both_directions_without_looping():
    result = run_module("""
const { widest } = model;
const a = createAxis(10, 14);
const b = createAxis(100, 104);
let calls = 0;
a.subscribe(() => calls++);
const unlink = linkAxes(a, b);
a.zoom(2, 12);
const afterZoom = [a.view, b.view];
b.pan(0.5);
const afterPan = [a.view, b.view];
b.reset();
const afterReset = [a.view, b.view, a.zoomed(), b.zoomed()];
const linkedCalls = calls;
unlink();
a.zoom(2, 12);
console.log(JSON.stringify({
  afterZoom, afterPan, afterReset, calls: linkedCalls, unlinked: [a.view, b.view], widest: widest([{ lo: -5, hi: 5 }, { lo: -7, hi: 3 }]),
}));
""")
    (za, zb) = result["afterZoom"]
    assert (za["t1"] - za["t0"]) == pytest.approx(2) and zb["t0"] - 100 == pytest.approx(za["t0"] - 10)
    (pa, pb) = result["afterPan"]
    assert pa["t0"] - 10 == pytest.approx(pb["t0"] - 100) and pa["t0"] > za["t0"]
    (ra, rb, a_zoomed, b_zoomed) = result["afterReset"]
    assert ra == {"t0": 10, "t1": 14} and rb == {"t0": 100, "t1": 104} and not a_zoomed and not b_zoomed
    assert result["calls"] == 3  # zoom, pan and reset each moved A exactly once: no ping-pong
    assert result["unlinked"][1] == {"t0": 100, "t1": 104}  # unlinked: B stays where it was
    assert result["widest"] == {"lo": -7, "hi": 5}


def test_a_value_that_rounds_to_zero_never_prints_a_minus_sign():
    result = run_module("""
const { plain } = model;
console.log(JSON.stringify([plain(-0.04, 1), plain(-0.4, 0), plain(-0.6, 0), plain(0, 1)]));
""")
    assert result == ["0.0", "0", "−1", "0.0"]


def test_shared_decode_formatter_uses_mode_details_and_legacy_fallback():
    script = f'''
import {{ rowDecodeText }} from "{WEB / "decode-model.js"}";
const rows = [
  {{decode: {{sync_found: false}}}},
  {{decode_mode: {{mode: "fm", values: {{}}}}}},
  {{decode_mode: {{mode: "nxdn", sync: false, values: {{}}}}}},
  {{decode_mode: {{mode: "nxdn", values: {{nxdn_rate: 96, nxdn_standard_read: true, nxdn_ran: 1, nxdn_call: "group", nxdn_dst: 10, nxdn_src: 42}}}}}},
  {{decode_mode: {{mode: "nxdn", values: {{nxdn_rate: 48, nxdn_standard_read: false}}}}}},
  {{decode_mode: {{mode: "p25", values: {{p25_nac: 659, p25_call: "group", p25_tgid: 1, p25_src: 42, p25_lc_ok: false}}}}}},
  {{decode_mode: {{mode: "ssb", values: {{sideband: "lsb"}}}}}}
];
console.log(JSON.stringify(rows.map(rowDecodeText)));
'''
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [
        "no sync",
        "FM voice",
        "NXDN · no frame sync",
        "NXDN96 · RAN 1 · group call to group 10 from 42",
        "NXDN48 · not readable through the standard receive filter",
        "P25 · NAC 0x293 · group call TG 1 from 42 · LC check failed",
        "LSB",
    ]


def test_fm_decode_distinguishes_tone_and_preserves_old_revisions():
    script = f'''
import {{ rowDecodeText }} from "{WEB / "decode-model.js"}";
const shares = [undefined, 0.7999, 0.8, 1];
console.log(JSON.stringify(shares.map(tone_share => rowDecodeText({{decode_mode: {{mode: "fm", values: {{tone_share}}}}}}))));
'''
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == ["FM voice", "FM voice", "FM tone", "FM tone"]


def test_all_four_digital_diagnostics_get_the_warning_without_changing_failures():
    script = f'''
import {{ noFrameSync }} from "{WEB / "decode-model.js"}";
const modes = ["m17", "dmr", "nxdn", "p25"];
console.log(JSON.stringify({{
  diagnostics: modes.map(name => noFrameSync({{name, status: "ok", values: {{sync: false, eye_snr_db: 7}}}})),
  failed: modes.map(name => noFrameSync({{name, status: "error", values: {{sync: false}}}})),
  synced: modes.map(name => noFrameSync({{name, status: "ok", values: {{sync: true}}}})),
  analogue: noFrameSync({{name: "fm", values: {{sync: false}}}}),
}}));
'''
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {
        "diagnostics": [True] * 4,
        "failed": [False] * 4,
        "synced": [False] * 4,
        "analogue": False,
    }


def test_lora_decode_formatter():
    script = """
import { rowDecodeText, noFrameSync } from './web/decode-model.js';
const row = values => ({decode_mode: {mode: 'lora', values}});
console.log(JSON.stringify([
  rowDecodeText(row({lora_sf: 8, lora_bw_hz: 62500, lora_crc_ok: true, lora_frames: 2})),
  rowDecodeText(row({lora_crc_ok: false})),
  rowDecodeText(row({lora_crc_ok: null})),
  noFrameSync({name: 'lora', values: {sync: false}})
]));
"""
    import json
    import subprocess

    result = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == [
        "LoRa SF8 · 62.5 kHz · CRC ok · 2 frames",
        "LoRa · CRC failed",
        "LoRa · cut off",
        True,
    ]


def test_mesh_decode_text_and_sync_diagnostics():
    result = run_module(f"""
import {{ rowDecodeText, noFrameSync }} from "{WEB / "decode-model.js"}";
const meshtastic = {{ meshtastic_from: "!1a83cf89", meshtastic_to: "all", meshtastic_port: "TEXT_MESSAGE_APP" }};
const meshcore = {{ meshcore_payload: "ADVERT", meshcore_advert_name: "MM9PDY rpt" }};
const text = (mode, values, sync) => rowDecodeText({{ decode_mode: {{ mode, values, sync }} }});
console.log(JSON.stringify([
  text("meshtastic", meshtastic), text("meshcore", meshcore), text("meshcore", {{}}, false),
  noFrameSync({{name: "meshtastic", values: {{sync: false}}}})
]));
""")
    assert result == [
        "Meshtastic · !1a83cf89 → all · TEXT",
        "MeshCore · ADVERT · MM9PDY rpt",
        "MeshCore · no frame sync",
        True,
    ]


def test_text_decode_labels_and_no_sync():
    result = run_module(f'''
const {{ rowDecodeText, noFrameSync }} = await import("{WEB / "decode-model.js"}");
const row = (mode, values, sync = true) => rowDecodeText({{decode_mode: {{mode, values, sync}}}});
console.log(JSON.stringify([
  row("text5rm", {{text5rm_ok: true, text5rm_sender: 194, text5rm_number: 91, text5rm_text: "LOUD DEER 83:PING"}}),
  row("text5rm", {{text5rm_ok: true, text5rm_weak: true, text5rm_text: "abcdefghijklmnopqrstuvwxyz"}}),
  row("text5rm", {{text5rm_format: "aes", text5rm_sender: 194, text5rm_part: 0, text5rm_parts: 3}}),
  row("text5rm", {{text5rm_ok: true, text5rm_kind: "reply", text5rm_reply_to: {{sender: 194, number: 91}}}}),
  row("text5rm", {{text5rm_ok: false, text5rm_check: "checksum (byte 29)"}}),
  row("textk5", {{textk5_ok: true, textk5_text: "HELLO"}}),
  row("textk5", {{}}, false),
  noFrameSync({{name: "text5rm", values: {{sync: false}}}}),
]));
''')
    assert result == [
        '5RM · 0xC2 #91 · "LOUD DEER 83:PING"',
        '5RM · weak · "abcdefghijklmnopqrstuvwx"',
        "AES TEXT · encrypted · 0xC2 part 1 of 3",
        "5RM · reply to 0xC2 #91",
        "5RM · checksum fail (byte 29)",
        'K5 · "HELLO" · CRC ok',
        "K5 · no frame sync",
        True,
    ]
