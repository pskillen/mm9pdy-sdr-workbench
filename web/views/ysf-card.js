import htm from "htm";
import { h } from "preact";
import { frameLabel, YSF_MODE, ysfLines } from "../ysf-model.js";
import { disclosedResult } from "../mode-card-model.js";
import { AnalyserCard } from "./analyser-card.js";
import { ModeCard } from "./mode-card.js";

const html = htm.bind(h);

function FrameLog({ overs }) {
  return html`<details class="ysf-log">
    <summary>YSF frame log</summary>
    ${overs.map((frames, i) => html`<section key=${i}>
      ${overs.length > 1 && html`<h5>Over ${i + 1}</h5>`}
      ${frames.map((f) => html`<details key=${f.start}>
        <summary>${frameLabel(f)}</summary>
        <p>Sync errors ${f.sync_errors} · FICH errors ${f.fich_errors} · FICH <code>${f.fich}</code></p>
        ${f.air_hex && html`<p>Received frame <code>${f.air_hex}</code></p>`}
      </details>`)}
    </section>`)}
  </details>`;
}

export function YsfCard({ result, run, rev, n, onRerun }) {
  const details = html`<${AnalyserCard} result=${disclosedResult(result)} builtin compact run=${run} rev=${rev}
    label=${YSF_MODE.valuesLabel} onRerun=${onRerun} beforeValues=${result.ysf_overs && html`<${FrameLog} overs=${result.ysf_overs} />`} />`;
  return html`<${ModeCard} spec=${YSF_MODE} lines=${ysfLines(result.values ?? {})} result=${result}
    run=${run} rev=${rev} n=${n} onRerun=${onRerun} details=${details} />`;
}
