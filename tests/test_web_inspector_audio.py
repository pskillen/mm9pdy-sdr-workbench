"""The Inspector chooses the measured audio and its capture-clock start."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def test_player_chooses_voice_then_falls_back_to_fm_clip():
    script = f'''import {{ inspectorAudio }} from "{WEB / "inspector-audio.js"}";
const row = {{t0: 1}};
const audio = {{values: {{clip: "k01.wav", start_s: 0.8}}}};
for (const results of [{{audio, am: {{status: "ok", values: {{voice_file: "v.wav"}}}}}},
                       {{audio, ssb: {{status: "ok", values: {{voice_file: "v.wav"}}}}}},
                       {{audio, am: {{status: "error", values: {{voice_file: "v.wav"}}}}}}, {{}}])
  console.log(JSON.stringify(inspectorAudio(results, row, "p/r", 1, 1)));
'''
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
    am, ssb, fm, empty = map(json.loads, out.stdout.splitlines())
    assert am["src"].endswith("/voice/1.wav?analyser=am") and am["start"] == 1.02
    assert ssb["src"].endswith("/voice/1.wav?analyser=ssb") and ssb["start"] == 1.02
    assert fm["src"].endswith("/clips/1.wav") and fm["start"] == 0.8
    assert am["genericClip"] and not empty["available"]


def test_selected_mode_controls_audio_and_explicit_raw_fm():
    script = (
        f'import {{ inspectorAudio }} from "{WEB / "inspector-audio.js"}";\n'
        + """
import assert from "node:assert/strict";

const ok = (values, fields = {}) => ({ status: "ok", values, ...fields });
const row = { t0: 2, t1: 3, decode_mode: { mode: "p25" } };
const results = {
  p25: ok({ voice_file: "p25/k01-voice.wav", voice_s: 0.54, voice_t0_s: 2.13 }),
  am: ok({ voice_file: "k01-voice.wav", voice_seconds: 0.96 }, { auto_mode_match: true }),
  ssb: ok({ voice_file: "k01-voice.wav", voice_seconds: 0.96 }),
  audio: ok({ clip: "clips/k01.wav", start_s: 1.8, duration_s: 1.4 }),
};
const choose = (stored = row, data = results, skipped, rev = 3) => inspectorAudio(data, stored, "proj/run", rev, 1, skipped);
const explicit = (analyser) => ({ ...row, analyse_as: { analyser } });
const stored = (mode) => ({ ...row, decode_mode: { mode } });

const source = ({ src, start, duration, label }) => ({ src, start, duration, label });
assert.deepEqual(source(choose()), {
  src: "api/runs/proj/run/revs/3/voice/1.wav?analyser=p25", start: 2.13, duration: 0.54, label: "P25 decoded voice",
});
assert.equal(choose(explicit("am")).start, 2.02);
assert.equal(choose(explicit("am")).duration, 0.96);
assert.match(choose(explicit("am")).src, /analyser=am$/);
assert.equal(choose(explicit("plugin")).mode, "p25");
assert.ok(choose(row, results, undefined, 2).src.includes("/revs/2/"));

const fm = choose(explicit("fm"));
assert.equal(fm.start, 1.8);
assert.equal(fm.src, "api/runs/proj/run/revs/3/clips/1.wav");
assert.equal(choose(stored("fm")).mode, "ssb");  // historical FM label with an older SSB WAV
assert.equal(choose({ t0: 2 }, { audio: results.audio }).mode, "fm");
const oldAm = ok({ voice_file: "old.wav" });
assert.equal(choose({ t0: 2 }, { ...results, am: oldAm }).mode, "am");
assert.equal(choose({ t0: 2 }, { am: { ...oldAm, source: "plugin" } }).mode, "fm");
assert.equal(choose(stored("ssb"), { ssb: ok({ voice_file: "old.wav" }, { source: "plugin" }) }).available, false);

const missed = choose(row, { ...results, p25: ok({ voice_reason: "No clear voice." }) });
assert.equal(missed.available, false);
assert.deepEqual(missed.raw, source(fm));
assert.equal(missed.reason, "No clear voice.");
const legacy = choose(row, { ...results, p25: ok({ voice_file: "old.wav", voice_s: 0.54 }) });
assert.equal(legacy.available, false);
assert.match(legacy.reason, /analyser card/);
assert.equal(legacy.raw.src, fm.src);
assert.equal(choose(row, { audio: results.audio }, { p25: "No P25 sync." }).reason, "No P25 sync.");
assert.equal(choose(row, {}).raw, null);
assert.equal(choose(row, { audio: ok({ clip: "custom.wav" }, { source: "plugin" }) }).raw, null);

for (const mode of ["lora", "meshtastic", "meshcore"]) {
  for (const selection of [explicit(mode), stored(mode)]) {
    const packet = choose(selection);
    assert.equal(packet.mode, mode);
    assert.equal(packet.packet, true);
    assert.equal(packet.available, false);
    assert.equal(packet.raw, undefined);
  }
}
"""
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30, check=False
    )
    assert out.returncode == 0, out.stderr


def test_2fsk_keeps_the_fm_clip_as_its_primary_audio():
    script = f"""import {{ inspectorAudio }} from "{WEB / "inspector-audio.js"}";
const row = {{ t0: 1, decode_mode: {{ mode: "fsk2" }} }};
const results = {{ audio: {{ status: "ok", values: {{ clip: "k02.wav", start_s: 0.8 }} }} }};
console.log(JSON.stringify(inspectorAudio(results, row, "p/r", 1, 2)));
"""
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
    player = json.loads(out.stdout)
    assert player["mode"] == "fsk2"
    assert player["available"]
    assert player["src"] == "api/runs/p/r/revs/1/clips/2.wav"
    assert player["start"] == 0.8
    assert player.get("raw") is None


def test_timeline_is_selected_for_joined_digital_spans():
    script = (
        f'import {{ inspectorAudio }} from "{WEB / "inspector-audio.js"}";\n'
        + """
import assert from "node:assert/strict";

const map = {
  voice_timeline_file: "dmr/k01-listen.wav",
  voice_timeline_t0_s: 2,
  voice_timeline_s: 3,
  transmissions: [{id: "over-01", reason: "No DMR burst sync was confirmed."}, {id: "over-02"}],
};
const primary = {voice_file: "dmr/k01-voice.wav", voice_t0_s: 2.23, voice_s: 1.12};
const choose = (values, voice_map, mode = "dmr", source) => inspectorAudio(
  {[mode]: {status: "ok", source, values, voice_map}}, {t0: 2, decode_mode: {mode}}, "p/r", 4, 1,
);
const joined = choose(primary, map);
assert.equal(joined.src, "api/runs/p/r/revs/4/voice/1.wav?analyser=dmr&timeline=1");
assert.equal(joined.start, 2);
assert.equal(joined.duration, 3);
assert.equal(joined.voiceMap, map);
assert.equal(choose({voice_reason: "No voice on the primary over"}, map).src, joined.src);
for (const mode of ["p25", "nxdn", "m17"]) {
  assert.equal(choose({}, map, mode).src, `api/runs/p/r/revs/4/voice/1.wav?analyser=${mode}&timeline=1`);
}
for (const other of [undefined, {...map, transmissions: [map.transmissions[0]]},
  {...map, voice_timeline_file: undefined}, {...map, voice_timeline_s: 0}]) {
  const player = choose(primary, other);
  assert.equal(player.src, "api/runs/p/r/revs/4/voice/1.wav?analyser=dmr");
  assert.equal(player.start, primary.voice_t0_s);
}
assert.equal(choose({}, map, "fsk4").available, false);
assert.equal(choose({}, map, "dmr", "plugin").available, false);
"""
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30, check=False
    )
    assert out.returncode == 0, out.stderr


def test_plot_follows_the_active_wav_with_only_a_historical_fm_fallback():
    script = (
        f'import {{ inspectorAudio, playbackPlot }} from "{WEB / "inspector-audio.js"}";\n'
        + """
import assert from "node:assert/strict";

const fm = { name: "playback audio", t0: 3 };
const am = { name: "playback audio", t0: 4 };
const historic = { name: "af", t0: 5 };
const results = {
  audio: { status: "ok", values: { clip: "k01.wav", start_s: 1.8 }, series: [fm] },
  am: { status: "ok", values: { voice_file: "k01-voice.wav", voice_t0_s: 2.020123 }, series: [am] },
  spectra: { status: "ok", series: [historic] },
};
const choose = (mode) => inspectorAudio(results, { t0: 2, analyse_as: { analyser: mode } }, "p/r", 1, 1);

const amPlayer = choose("am");
assert.equal(amPlayer.start, 2.020123);
assert.equal(playbackPlot(results, amPlayer, amPlayer), am);
const fmPlayer = choose("fm");
assert.equal(playbackPlot(results, fmPlayer, fmPlayer), fm);

const dmr = choose("dmr");
assert.equal(playbackPlot(results, dmr, null), null);
assert.equal(playbackPlot(results, dmr, dmr.raw), fm);
const older = { ...results, audio: { ...results.audio, series: [] }, am: { ...results.am, series: [] } };
assert.equal(playbackPlot(older, dmr, dmr.raw), historic);
assert.equal(playbackPlot(older, amPlayer, amPlayer), null);
"""
    )
    out = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30, check=False
    )
    assert out.returncode == 0, out.stderr


def test_expand_follows_the_audio_the_lane_plays():
    script = (
        f'import {{ detailSource, inspectorAudio }} from "{WEB / "inspector-audio.js"}";\n'
        + """
import assert from "node:assert/strict";

const ok = (values, fields = {}) => ({ status: "ok", values, ...fields });
const row = { t0: 2, t1: 3 };
const audio = ok({ clip: "clips/k01.wav", start_s: 1.8, duration_s: 1.4 });
const as = (mode, results) => {
  const player = inspectorAudio({ audio, ...results }, { ...row, decode_mode: { mode } }, "p/r", 1, 1);
  return [player, detailSource(player, player.available ? player : null)];
};
assert.deepEqual(as("fm", {})[1], { fm: true });
assert.deepEqual(as("fsk2", {})[1], { fm: true });
assert.deepEqual(as("am", { am: ok({ voice_file: "k01-voice.wav", voice_t0_s: 2.02 }) })[1],
  { analyser: "am", timeline: false, start: 2.02, label: "AM demodulated audio" });
// "Play raw FM" on a key-up whose mode has no audio: the lane shows the FM clip.
const [noVoice] = as("ssb", { ssb: ok({}) });
assert.deepEqual(detailSource(noVoice, noVoice.raw), { fm: true });
assert.equal(as("ssb", { ssb: ok({ voice_file: "k01-voice.wav" }) })[1].start, 2.02);
assert.deepEqual(as("dmr", { dmr: ok({ voice_file: "k01-voice.wav", voice_t0_s: 2.1 }) })[1],
  { analyser: "dmr", timeline: false, start: 2.1, label: "DMR decoded voice" });
const overs = { transmissions: [{}, {}], voice_timeline_file: "k01-listen.wav", voice_timeline_t0_s: 1.9, voice_timeline_s: 1 };
assert.deepEqual(as("m17", { m17: ok({}, { voice_map: overs }) })[1],
  { analyser: "m17", timeline: true, start: 1.9, label: "M17 decoded voice" });
// No audio for the key-up (or packets): no Expand.
assert.equal(as("p25", { p25: ok({ voice_reason: "encrypted" }) })[1], null);
assert.equal(as("lora", {})[1], null);
"""
    )
    subprocess.run(["node", "--input-type=module", "-e", script], check=True)


def test_filtered_fm_uses_its_own_audio_and_original_keeps_the_discriminator():
    script = (
        f'import {{ detailSource, inspectorAudio, playbackPlot }} from "{WEB / "inspector-audio.js"}";\n'
        f'import {{ rowDecodeText }} from "{WEB / "decode-model.js"}";\n'
        + """
import assert from "node:assert/strict";
const ok = (values, t0) => ({ status: "ok", values, series: [{ name: "playback audio", t0 }] });
const audio = ok({ clip: "k01.wav", start_s: 0.8, duration_s: 2.4 }, 1);
const fm = ok({ voice_file: "k01-voice.wav", voice_t0_s: 0.8, voice_seconds: 2.4 }, 2);
const results = { fm, audio };
const choose = (mode, data = results) => inspectorAudio(data, { t0: 1, decode_mode: { mode } }, "p/r", 7, 1);
const player = choose("fm");
assert.equal(player.src, "api/runs/p/r/revs/7/voice/1.wav?analyser=fm");
assert.equal(player.original.src, "api/runs/p/r/revs/7/clips/1.wav");
assert.equal(player.start, player.original.start);
assert.equal(player.duration, player.original.duration);
assert.equal(playbackPlot(results, player, player), fm.series[0]);
assert.equal(playbackPlot(results, player, player.original), audio.series[0]);
assert.equal(detailSource(player, player).analyser, "fm");
assert.deepEqual(detailSource(player, player.original), { fm: true });
assert.equal(choose("fm", { fm }).src, player.src);
for (const other of [ok({}), { ...fm, source: "plugin" }, { ...fm, status: "error" }]) {
  assert.equal(choose("fm", { fm: other, audio }).src, player.original.src);
}
for (const mode of ["dtmf", "fsk2", "text5rm", "textk5"]) assert.equal(choose(mode).src, player.original.src);
const label = (values) => rowDecodeText({ decode_mode: { mode: "fm", values } });
assert.equal(label({ ctcss_hz: 100 }), "FM voice · CTCSS 100.0 Hz");
assert.equal(label({ ctcss_hz: null, ctcss_measured_hz: 86.8 }), "FM voice · Tone 86.8 Hz");
assert.equal(label({ dcs_code: "023", dcs_alias: "047" }), "FM voice · DCS 023N / 047I");
assert.equal(label({ dcs_code: "025", dcs_inverted: true }), "FM voice · DCS 025I");
"""
    )
    subprocess.run(["node", "--input-type=module", "-e", script], check=True)
