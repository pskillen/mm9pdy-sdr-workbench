import htm from "htm";
import { h } from "preact";
import { voiceRow } from "../eye-model.js";
import { P25_BER_TITLE, p25Lines } from "../p25-model.js";
import { AnalyserCard } from "./analyser-card.js";
import { VoiceRow } from "./eye-panel.js";

const html = htm.bind(h);

// The p25 analyser's result for one key-up: the call, the frames, the C4FM eye and the BER in the eye card's lines,
// the Decoded voice row (the owner's decoder, decoders.p25), then every value, plot and note on demand. Takes the
// stored result as props and reads no live signal. A failed or stale result is the plain analyser card.
export function P25Card({ result, run, rev, n, onRerun }) {
  if ((result.status ?? "ok") !== "ok" || result.values?.sync === false) {
    return html`<${AnalyserCard} result=${result} builtin run=${run} rev=${rev} label="P25" onRerun=${onRerun} />`;
  }
  const values = result.values ?? {};
  const { lines, ber, voice } = p25Lines(values);
  const row = voiceRow(values, result.notes);
  return html`<section class="acard p25-card" data-card="p25" aria-label="P25">
    <header class="acard-head">
      <h4 class="acard-name">P25</h4>
      <span class="badge badge-builtin" title="Built into the workbench">built-in</span>
      ${result.version && html`<span class="acard-version">p25 v${String(result.version).replace(/^v/, "")}</span>`}
    </header>
    <div class="acard-body">
      <div class="eye-m17 eye-p25" data-block="p25">
        ${lines.map((line, i) => html`<p key=${i} class=${i === 0 ? "eye-m17-head" : ""}>${line}</p>`)}
        ${ber && html`<p class="eye-ber" title=${P25_BER_TITLE}>${ber}</p>`}
        ${voice && html`<p class="eye-ber">${voice}</p>`}
      </div>
      ${row && html`<${VoiceRow} key=${`${rev}/${n}`} row=${row} run=${run} rev=${rev} n=${n} />`}
      <${AnalyserCard} result=${result} builtin compact run=${run} rev=${rev} label="p25 values" onRerun=${onRerun} />
    </div>
  </section>`;
}
