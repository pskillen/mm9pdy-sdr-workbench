"""YSF text and listening choices shared by the Inspector, Results and Compare."""

import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_ysf_card_and_row():
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            """
import assert from "node:assert/strict";
import { rowDecodeText, noFrameSync } from "./decode-model.js";
import { ysfLines, frameLabel } from "./ysf-model.js";
import { colourKey } from "./keyup-colour.js";
import { inspectorAudio } from "./inspector-audio.js";
const values = { ysf_mode: "V/D 2", ysf_dg_id: 0, ysf_src: "MM9PDY", ysf_dst: "ALL", ysf_frames: 6,
  ysf_frames_expected: 7, ysf_headers: 1, ysf_communications: 4, ysf_terminators: 1,
  ysf_csd_ok: 3, ysf_csd_failed: 1, ber_est: 0, ber_errors: 0, ber_bits: 1440,
  nominal_outer_hz: 2700, nominal_inner_hz: 900, outer_hz: 2680, inner_hz: 895 };
const row = { decode_mode: { mode: "ysf", values } };
assert.equal(rowDecodeText(row), "YSF · V/D 2 · DG-ID 0 · from MM9PDY · to ALL");
assert.equal(colourKey(row, "source"), "ysf MM9PDY");
assert.equal(rowDecodeText({decode_mode:{mode:"ysf",sync:false}}), "YSF · no frame sync");
assert(noFrameSync({name:"ysf",values:{sync:false}}));
const card = ysfLines(values);
assert.match(card.lines.join(" "), /Frames 6 of 7.*3\\/4 passed.*±2680/);
assert.match(card.ber, /0 of 1440/);
assert.match(ysfLines({...values, decisions_reliable:false}).lines.join(" "), /levels unreliable/);
assert.match(frameLabel({fi:1, dt:2, fn:0, ft:5, dg_id:0, t0_s:1.5, complete:false}), /1.500 s.*V\\/D 2.*cut short/);
const player = inspectorAudio({ysf:{status:"ok",values}}, row, "p/r", 1, 1);
assert.equal(player.mode, "ysf");
assert(player.digital && !player.available);
assert.match(ysfLines({...values,ysf_voice_frames:5,ysf_decoder_mode:"p25"}).voice, /P25/);
const voiced = {...values, voice_file:"ysf/k01-voice.wav", voice_s:0.6, voice_t0_s:0.36, voice_decoded:true};
const play = (voice_map) => inspectorAudio({ysf:{status:"ok",values:voiced,voice_map}}, row, "p/r", 1, 1);
assert(play().available);
assert.match(play().src, /analyser=ysf/);
assert.equal(play().start, 0.36);
const joined = play({transmissions:[{},{}],voice_timeline_file:"ysf/k01-listen.wav",voice_timeline_s:2,voice_timeline_t0_s:0});
assert.match(joined.src, /timeline=1/);
assert.equal(joined.start, 0);
""",
        ],
        cwd=Path(__file__).resolve().parents[1] / "web",
        check=True,
        timeout=30,
    )
