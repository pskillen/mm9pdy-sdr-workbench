import htm from "htm";
import { h } from "preact";
import { useEffect, useRef } from "preact/hooks";
import { eyeCaption, fittedLevels, nominalLevels, unreliable, unreliableReason, voiceRow } from "../eye-model.js";
import { NXDN_BER_TITLE, NXDN_VIEWS, nxdnEyeLabel, nxdnFigureRows, nxdnHistogramTicks, nxdnLines } from "../nxdn-model.js";
import { drawDensity } from "../plots/density.js";
import { drawXY } from "../plots/xy.js";
import { AnalyserCard } from "./analyser-card.js";
import { VoiceRow } from "./eye-panel.js";
import { EnlargeButton, enlargeable } from "./figure-modal.js";

const html = htm.bind(h);

const kilo = (hz) => {
  const k = hz / 1000;
  return (Number.isInteger(k) ? k.toFixed(0) : k.toFixed(1)).replace("-", "−");
};

const named = (list, name) => list?.find((item) => item.name === name);
const MATCHED = "nxdn";

// The card's canvas figures as `{name: draw(canvas, extra) -> mount}`: the two eyes and the symbol histogram, in the
// Eye card's look (the card and the enlarged figure call the same function).
function figureDraws(result, closed) {
  const nominal = nominalLevels(result.values);
  const draws = {};
  for (const { name } of NXDN_VIEWS) {
    const density = named(result.density, name);
    if (density) {
      draws[name] = (canvas, extra = {}) => drawDensity(canvas, density, { levels: closed ? [] : fittedLevels(result, name), nominal, label: nxdnEyeLabel(result, name), ...extra });
    }
  }
  const histogram = named(result.series, "histogram");
  if (histogram) {
    const refLines = nominal ? [nominal[0], nominal[1], -nominal[1], -nominal[0]].map((value) => ({ axis: "x", value })) : [];
    draws.histogram = (canvas, extra = {}) => drawXY(canvas, histogram, {
      kind: "bars", refLines, xFormat: kilo, xTicks: nxdnHistogramTicks(histogram, result.values),
      xLabel: "symbol level, kHz", yLabel: "symbols", label: "Symbol histogram, matched view, four clusters", ...extra,
    });
  }
  return draws;
}

// The two eyes, the symbol histogram and the figures table of one NXDN result, with the Eye card's closed-eye rules.
function NxdnEyes({ result }) {
  const closed = unreliable(result.values);
  const canvases = useRef({});
  const draws = figureDraws(result, closed);
  useEffect(() => {
    const mounts = Object.entries(draws).filter(([name]) => canvases.current[name]).map(([name, draw]) => draw(canvases.current[name]));
    return () => mounts.forEach((mount) => mount.destroy());
  }, [result]);
  const bind = (name) => (element) => { canvases.current[name] = element; };
  const enlarge = (name, title, ratio, tall = false) => draws[name] ? enlargeable({ title, kind: "canvas", ratio, tall, draw: draws[name] }) : {};
  const button = (name, title) => draws[name] && html`<${EnlargeButton} title=${title} />`;
  const hasEyes = NXDN_VIEWS.some(({ name }) => draws[name]);
  const figures = result.table && hasEyes ? nxdnFigureRows(result) : null;
  return html`<div class="eye-nxdn-figures" data-block="nxdn-eyes">
    ${closed && html`<p class="eye-unreliable" role="note"><strong>Unreliable.</strong> ${unreliableReason(result)}</p>`}
    ${hasEyes && html`<div class="eye-views eye-views-two">
      ${NXDN_VIEWS.map(({ name, title }) => html`<figure key=${name} class=${"eye-view" + (draws[name] ? " enlargeable" : "") + (name === MATCHED ? " is-matched" : "")} data-view=${name} ...${enlarge(name, title, 8 / 7)}>
        <figcaption class="eye-title">${title}</figcaption>
        <canvas ref=${bind(name)} role="img"></canvas>
        ${button(name, title)}
        <figcaption class="eye-caption">${eyeCaption(result, name)}</figcaption>
      </figure>`)}
    </div>`}
    ${figures && html`<table class="eye-figures">
      <thead><tr><th scope="col"></th>${figures.views.map(({ name, short }) => html`<th scope="col" key=${name} class=${name === MATCHED ? "is-matched" : ""}>${short}</th>`)}</tr></thead>
      <tbody>${figures.rows.map((row) => html`<tr key=${row.key} data-figure=${row.key} class=${closed && ["outer_hz", "inner_hz", "ratio"].includes(row.key) ? "is-unreliable" : ""}>
        <th scope="row">${row.label}${row.unit && html` <span class="unit">${row.unit}</span>`}</th>
        ${row.cells.map((cell, i) => html`<td key=${i} class=${figures.views[i].name === MATCHED ? "is-matched" : ""}>${cell}</td>`)}
      </tr>`)}</tbody>
    </table>`}
    ${draws.histogram && html`<figure class="eye-plot enlargeable" ...${enlarge("histogram", "Symbol histogram (matched)", 4 / 3, true)}>
      <figcaption class="eye-title">Symbol histogram (matched)</figcaption>
      <canvas ref=${bind("histogram")} role="img"></canvas>
      ${button("histogram", "Symbol histogram (matched)")}
    </figure>`}
  </div>`;
}

// The nxdn analyser's result for one key-up: the call, the frames, the eye and the BER in the eye card's lines, the
// Decoded voice row (the owner's decoder, decoders.nxdn), the two eyes and the symbol histogram, then every value, the table and the notes on demand. Takes the stored
// result as props and reads no live signal. A failed or stale result is the plain analyser card.
export function NxdnCard({ result, run, rev, n, onRerun }) {
  if ((result.status ?? "ok") !== "ok" || result.values?.sync === false) {
    return html`<${AnalyserCard} result=${result} builtin run=${run} rev=${rev} label="NXDN" onRerun=${onRerun} />`;
  }
  const values = result.values ?? {};
  const { lines, ber, voice } = nxdnLines(values, result.notes);
  const row = voiceRow(values, result.notes);
  // The eyes and the histogram are drawn above, so the disclosure keeps the values, the table and the notes.
  const disclosed = { ...result, density: [], series: (result.series ?? []).filter((item) => item.name !== "histogram") };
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
      <${NxdnEyes} result=${result} />
      <${AnalyserCard} result=${disclosed} builtin compact run=${run} rev=${rev} label="nxdn values" onRerun=${onRerun} />
    </div>
  </section>`;
}
