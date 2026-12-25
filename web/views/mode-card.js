import htm from "htm";
import { h } from "preact";
import { useEffect, useRef } from "preact/hooks";
import { unreliable, unreliableReason, voiceRow } from "../eye-model.js";
import { disclosedResult, hasEyes, histogramTicks, modeCaption, modeClosedRows, modeEyeLabel, modeEyeResult, modeFigureRows, modeLevels } from "../mode-card-model.js";
import { AnalyserCard } from "./analyser-card.js";
import { densityDraws, histogramDraw } from "./eye-draws.js";
import { VoiceRow } from "./eye-panel.js";
import { EnlargeButton, enlargeable } from "./figure-modal.js";

const html = htm.bind(h);

// The framed card the digital modes share (NXDN, dPMR, P25): the two eyes, the figures table and the symbol histogram of one
// result, with the Eye card's closed-eye rules. `spec` is the mode's `*_MODE` (views, matched view, labels).
export function ModeEyes({ result, spec }) {
  const closed = unreliable(result.values);
  const canvases = useRef({});
  const draws = densityDraws(result, spec.views, closed, (name) => modeEyeLabel(result, spec, name), (_, name) => modeLevels(result, spec, name));
  const histogram = histogramDraw(result, { xTicks: (plot) => (spec.histogramTicks ?? histogramTicks)(plot, result.values), label: spec.histogramLabel });
  if (histogram) draws.histogram = histogram;
  useEffect(() => {
    const mounts = Object.entries(draws).filter(([name]) => canvases.current[name]).map(([name, draw]) => draw(canvases.current[name]));
    return () => mounts.forEach((mount) => mount.destroy());
  }, [result]);
  const bind = (name) => (element) => { canvases.current[name] = element; };
  const enlarge = (name, title, ratio, tall = false) => draws[name] ? enlargeable({ title, kind: "canvas", ratio, tall, draw: draws[name] }) : {};
  const button = (name, title) => draws[name] && html`<${EnlargeButton} title=${title} />`;
  const eyes = hasEyes(result, spec);
  const figures = eyes && (spec.figureRows || result.table) ? modeFigureRows(result, spec) : null;
  return html`<div class="eye-mode-figures" data-block=${`${spec.id}-eyes`}>
    ${closed && html`<p class="eye-unreliable" role="note"><strong>Unreliable.</strong> ${unreliableReason(result)}</p>`}
    ${eyes && html`<div class="eye-views eye-views-two">
      ${spec.views.map(({ name, title }) => html`<figure key=${name} class=${"eye-view" + (draws[name] ? " enlargeable" : "") + (name === spec.matched ? " is-matched" : "")} data-view=${name} ...${enlarge(name, title, 8 / 7)}>
        <figcaption class="eye-title">${title}</figcaption>
        <canvas ref=${bind(name)} role="img"></canvas>
        ${button(name, title)}
        <figcaption class="eye-caption">${modeCaption(result, spec, name)}</figcaption>
      </figure>`)}
    </div>`}
    ${figures && html`<table class="eye-figures">
      <thead><tr><th scope="col"></th>${figures.views.map(({ name, short }) => html`<th scope="col" key=${name} class=${name === spec.matched ? "is-matched" : ""}>${short}</th>`)}</tr></thead>
      <tbody>${figures.rows.map((row) => html`<tr key=${row.key} data-figure=${row.key} class=${closed && modeClosedRows(spec).includes(row.key) ? "is-unreliable" : ""}>
        <th scope="row">${row.label}${row.unit && html` <span class="unit">${row.unit}</span>`}</th>
        ${row.cells.map((cell, i) => html`<td key=${i} class=${figures.views[i].name === spec.matched ? "is-matched" : ""}>${cell}</td>`)}
      </tr>`)}</tbody>
    </table>`}
    ${draws.histogram && html`<figure class="eye-plot enlargeable" ...${enlarge("histogram", "Symbol histogram (matched)", 4 / 3, true)}>
      <figcaption class="eye-title">Symbol histogram (matched)</figcaption>
      <canvas ref=${bind("histogram")} role="img"></canvas>
      ${button("histogram", "Symbol histogram (matched)")}
    </figure>`}
  </div>`;
}

// One digital mode's result for one key-up: header, the mode's headline lines, the BER line, the Decoded voice row, the
// eyes with the figures table and histogram, then the values, table and notes on demand (the disclosure does not draw
// the plots again). `lines` is `{lines, ber, voice}` from the mode's model. Takes the stored result as props and reads
// no live signal. A failed or stale result, or one with `sync === false`, is the plain analyser card.
export function ModeCard({ spec, lines: words, result, run, rev, n, onRerun, open, details }) {
  if ((result.status ?? "ok") !== "ok" || result.values?.sync === false) {
    return html`<${AnalyserCard} result=${result} builtin run=${run} rev=${rev} label=${spec.name} onRerun=${onRerun} />`;
  }
  const { lines, ber, voice } = words;
  const row = voiceRow(result.values ?? {}, result.notes);
  return html`<section class=${`acard ${spec.id}-card mode-card`} data-card=${spec.id} data-analyser=${details ? spec.id : undefined} aria-label=${spec.name}>
    <header class="acard-head">
      <h4 class="acard-name">${spec.name}</h4>
      <span class="badge badge-builtin" title="Built into the workbench">built-in</span>
      ${result.version && html`<span class="acard-version">${spec.id} v${String(result.version).replace(/^v/, "")}</span>`}
    </header>
    <div class="acard-body">
      <div class=${`eye-m17 eye-${spec.id}`} data-block=${spec.id}>
        ${lines.map((line, i) => html`<p key=${i} class=${i === 0 ? "eye-m17-head" : ""}>${line}</p>`)}
        ${ber && html`<p class="eye-ber" title=${spec.berTitle}>${ber}</p>`}
        ${voice && html`<p class="eye-ber">${voice}</p>`}
      </div>
      ${row && html`<${VoiceRow} key=${`${rev}/${n}`} row=${row} run=${run} rev=${rev} n=${n} analyser=${spec.voiceAnalyser} />`}
      ${spec.views && html`<${ModeEyes} result=${modeEyeResult(result, spec)} spec=${spec} />`}
      ${details ?? html`<${AnalyserCard} result=${disclosedResult(result)} builtin compact open=${open} run=${run} rev=${rev} label=${spec.valuesLabel} onRerun=${onRerun} />`}
    </div>
  </section>`;
}
