import htm from "htm";
import { h } from "preact";
import { voiceRow } from "../eye-model.js";
import { NXDN_BER_TITLE, nxdnLines } from "../nxdn-model.js";
import { AnalyserCard } from "./analyser-card.js";
import { VoiceRow } from "./eye-panel.js";

const html = htm.bind(h);

// The nxdn analyser's result for one key-up: the call, the frames, the eye and the BER in the eye card's lines, the
// Decoded voice row (the owner's decoder, decoders.nxdn), then every value, plot and note on demand. Takes the stored
// result as props and reads no live signal. A failed or stale result is the plain analyser card.
export function NxdnCard({ result, run, rev, n, onRerun }) {
  if ((result.status ?? "ok") !== "ok" || result.values?.sync === false) {
    return html`<${AnalyserCard} result=${result} builtin run=${run} rev=${rev} label="NXDN" onRerun=${onRerun} />`;
  }
  const values = result.values ?? {};
  const { lines, ber, voice } = nxdnLines(values, result.notes);
  const row = voiceRow(values, result.notes);
  return html`<section class="acard nxdn-card" data-card="nxdn" aria-label="NXDN">
    <header class="acard-head">
      <h4 class="acard-name">NXDN</h4>
      <span class="badge badge-builtin" title="Built into the workbench">built-in</span>
      ${result.version && html`<span class="acard-version">nxdn v${String(result.version).replace(/^v/, "")}</span>`}
    </header>
    <div class="acard-body">
      <div class="eye-m17 eye-nxdn" data-block="nxdn">
        ${lines.map((line, i) => html`<p key=${i} class=${i === 0 ? "eye-m17-head" : ""}>${line}</p>`)}
        ${ber && html`<p class="eye-ber" title=${NXDN_BER_TITLE}>${ber}</p>`}
        ${voice && html`<p class="eye-ber">${voice}</p>`}
      </div>
      ${row && html`<${VoiceRow} key=${`${rev}/${n}`} row=${row} run=${run} rev=${rev} n=${n} analyser="nxdn" />`}
      <${AnalyserCard} result=${result} builtin compact run=${run} rev=${rev} label="nxdn values" onRerun=${onRerun} />
    </div>
  </section>`;
}
