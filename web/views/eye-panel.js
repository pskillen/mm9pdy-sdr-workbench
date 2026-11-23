import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import {
  BER_TITLE, RAW_WIDER, UNITS_HELP, VIEWS, carrierText, caveat, eyeCaption, eyeLabel, figureRows, fittedLevels,
  fixed, headline, m17Lines, modeText, skipText, nominalLevels, otherNotes, responseText, t5Text, unreliable, unreliableReason, vsNominalText,
} from "../eye-model.js";
import { drawDensity } from "../plots/density.js";
import { drawXY } from "../plots/xy.js";
import { AnalyserCard } from "./analyser-card.js";
import { EnlargeButton, enlargeable } from "./figure-modal.js";

const html = htm.bind(h);
const MATCHED = "rrc0.5";

const kilo = (hz) => {
  const k = hz / 1000;
  return (Number.isInteger(k) ? k.toFixed(0) : k.toFixed(1)).replace("-", "−");
};

function named(list, name) {
  return list?.find((item) => item.name === name);
}

// A note with `code` spans: the backtick-quoted parts are set in the mono face.
function Note({ text }) {
  return html`<li>${text.split("`").map((part, i) => (i % 2 ? html`<code key=${i}>${part}</code>` : part))}</li>`;
}

function M17Block({ values }) {
  const { found, lines, ber } = m17Lines(values);
  return html`<div class="eye-m17">
    ${lines.map((line, i) => html`<p key=${i} class=${i === 0 ? "eye-m17-head" : ""}>${line}</p>`)}
    ${ber && html`<p class="eye-ber" title=${BER_TITLE}>${ber}</p>`}
    ${found && !ber && html`<p class="eye-ber">No bit error estimate: no frame was decoded.</p>`}
  </div>`;
}

// One line for a key-up the fsk4 gate turned away (`reason` is its `skipped` text), where 4FSK is in play.
export function EyeSkipped({ reason }) {
  return html`<p class="eye-skipped" role="status" data-analyser="fsk4"><strong>Eye:</strong> none. ${skipText(reason)}.</p>`;
}

// The eye card's canvas figures as `{name: draw(canvas, extra) -> mount}`: the three eyes, the symbol histogram and
// H(f), each only where the result holds its data.
function figureDraws(result, closed, preamble) {
  const v = result.values ?? {};
  const nominal = nominalLevels(v);
  const draws = {};
  for (const { name } of VIEWS) {
    const density = named(result.density, name);
    if (density) {
      draws[name] = (canvas, extra = {}) => drawDensity(canvas, density, { levels: closed ? [] : fittedLevels(result, name), nominal, label: eyeLabel(result, name), ...extra });
    }
  }
  const histogram = named(result.series, "histogram");
  if (histogram) {
    const refLines = nominal ? [nominal[0], nominal[1], -nominal[1], -nominal[0]].map((value) => ({ axis: "x", value })) : [];
    draws.histogram = (canvas, extra = {}) => drawXY(canvas, histogram, {
      kind: "bars", refLines, xFormat: (x) => kilo(x), xTicks: [-3000, -2000, -1000, 0, 1000, 2000, 3000].filter((t) => t >= histogram.x[0] && t <= histogram.x.at(-1)),
      xLabel: "symbol level, kHz", yLabel: "symbols", label: `Symbol histogram, matched view, ${preamble ? "two clusters" : "four clusters"}`, ...extra,
    });
  }
  const response = named(result.series, "response");
  const coherence = named(result.series, "coherence");
  if (response) {
    draws.response = (canvas, extra = {}) => drawXY(canvas, response, {
      kind: "line", logX: true, xMin: 10, xMax: 3600, yMin: -20, yMax: 6, yTicks: [-20, -15, -10, -5, 0, 5],
      refLines: [{ axis: "y", value: 0 }], dimWhere: coherence ? (i) => coherence.y[i] < 0.5 : null,
      xFormat: (x) => (x >= 1000 ? `${x / 1000}k` : String(x)), xLabel: "Hz", yLabel: "dB re 1 kHz",
      unreliable: closed || response.unreliable === true,
      label: closed ? "H of f, the FM path's response: not a measurement, the eye is too closed" : `H of f, the FM path's response: ${fixed(v.h_db_300hz, 1)} dB at 300 Hz, ${fixed(v.h_db_3000hz, 1)} dB at 3 kHz`,
      ...extra,
    });
  }
  return draws;
}

// The fsk4 analyser's result for one key-up (`{values, table, series, density, notes}`) as props. Reads no live
// signal. 4FSK mode draws the three eyes, the figures, the symbol histogram and H(f); preamble mode the three
// level figures and the reading rule. Both end with the M17 decode.
export function EyePanel({ result, run, rev, onRerun }) {
  const v = result.values ?? {};
  const failed = Boolean(result.status && result.status !== "ok");
  const usable = !failed && Boolean(v.mode);
  const preamble = v.mode === "preamble";
  const closed = unreliable(v);
  const [view, setView] = useState(MATCHED);
  const canvases = useRef({});
  const onSwitchKey = (event) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const at = VIEWS.findIndex(({ name }) => name === view);
    const next = VIEWS[(at + step + VIEWS.length) % VIEWS.length].name;
    setView(next);
    const buttons = event.currentTarget.querySelectorAll("button");
    requestAnimationFrame(() => buttons[VIEWS.findIndex(({ name }) => name === next)]?.focus());
  };
  const bind = (name) => (element) => { canvases.current[name] = element; };

  // One draw function per figure: the card's canvas and the enlarged modal both call it (`extra` adds a larger font).
  const draws = usable ? figureDraws(result, closed, preamble) : {};
  useEffect(() => {
    if (!usable) return undefined;
    const mounts = Object.entries(draws).filter(([name]) => canvases.current[name]).map(([name, draw]) => draw(canvases.current[name]));
    return () => mounts.forEach((mount) => mount.destroy());
  }, [result]);
  // The props that make a figure open larger, and the enlarge icon inside it.
  const enlarge = (name, title, ratio, tall = false) => draws[name] ? enlargeable({ title, kind: "canvas", ratio, tall, draw: draws[name] }) : {};
  const button = (name, title) => draws[name] && html`<${EnlargeButton} title=${title} />`;

  const card = (extra, children) => html`<${AnalyserCard} result=${result} builtin className="eye-panel" label="Eye diagram" run=${run} rev=${rev} onRerun=${onRerun} extra=${extra}>${children}<//>`;
  if (!usable) {
    const notes = result.notes ?? [];
    return card(null, html`
      <p class="live-muted" role="alert">This key-up has no eye figures.</p>
      ${notes.length > 0 && html`<ul class="eye-notes">${notes.map((note) => html`<${Note} key=${note} text=${note} />`)}</ul>`}`);
  }
  const figures = !preamble && result.table ? figureRows(result) : null;
  const vs = vsNominalText(v);
  const notes = otherNotes(result);
  const hasResponse = Boolean(named(result.series, "response"));
  const hasHistogram = Boolean(named(result.series, "histogram"));
  const rawWider = !preamble && v.eye_open_raw > v.eye_open;
  return card(html`<span class="eye-mode">${preamble ? "Preamble" : modeText(v)}${v.protocol ? ` · ${String(v.protocol).toUpperCase()}` : ""}</span>`, html`
    ${result.status && result.status !== "ok" && html`<p class="live-muted" role="alert">This analyser reported: ${result.status}.</p>`}
    ${!preamble && html`<p class=${"eye-headline" + (closed ? " is-unreliable" : "")}>${headline(v)}</p>`}
    ${closed && html`<p class="eye-unreliable" role="note"><strong>Unreliable.</strong> ${unreliableReason(result)}</p>`}
    ${preamble && html`<div class="eye-preamble">
      <dl class="eye-preamble-figures">
        <div><dt>Raw peak</dt><dd>${fixed(v.preamble_raw_peak_hz / 1000, 2)} kHz</dd></div>
        <div><dt>RMS</dt><dd>${fixed(v.preamble_raw_rms_hz / 1000, 2)} kHz</dd></div>
        <div class="is-matched"><dt>Matched (RRC α 0.5)</dt><dd>${fixed(v.preamble_matched_hz / 1000, 2)} kHz</dd></div>
      </dl>
      <p class="eye-rule">${t5Text(v)}</p>
    </div>`}
    ${!preamble && result.density && html`
      <div class="eye-switch" role="radiogroup" aria-label="Eye view" onKeyDown=${onSwitchKey}>
        ${VIEWS.map(({ name, short }) => html`<button type="button" role="radio" key=${name} aria-checked=${view === name} tabindex=${view === name ? 0 : -1}
          class=${view === name ? "is-on" : ""} onClick=${() => setView(name)}>${short}</button>`)}
      </div>
      <div class="eye-views">
        ${VIEWS.map(({ name, title }) => html`<figure key=${name} class=${"eye-view" + (draws[name] ? " enlargeable" : "") + (name === MATCHED ? " is-matched" : "")} data-view=${name} data-active=${view === name} ...${enlarge(name, title, 8 / 7)}>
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
        ${row.cells.map((cell, i) => html`<td key=${i} class=${VIEWS[i].name === MATCHED ? "is-matched" : ""}>${cell}</td>`)}
      </tr>`)}</tbody>
    </table>`}
    ${!preamble && vs && html`<p class="eye-vs">${vs}</p>`}
    ${!preamble && !vs && html`<p class="eye-vs live-muted">No protocol, so no nominal levels to compare with.</p>`}
    ${figures && html`<p class="eye-help">${UNITS_HELP}</p>`}
    ${rawWider && html`<p class="eye-help">${RAW_WIDER}</p>`}
    <p class="eye-carrier">${carrierText(v)}</p>
    ${(hasHistogram || hasResponse) && html`<div class="eye-plots">
      ${hasHistogram && html`<figure class=${"eye-plot" + (draws.histogram ? " enlargeable" : "")} ...${enlarge("histogram", "Symbol histogram (matched)", 4 / 3, true)}><figcaption class="eye-title">Symbol histogram (matched)</figcaption><canvas ref=${bind("histogram")} role="img"></canvas>${button("histogram", "Symbol histogram (matched)")}${preamble && html`<figcaption class="eye-caption">Bars depend on the sampling phase; read the figures above.</figcaption>`}</figure>`}
      ${hasResponse && html`<figure class=${"eye-plot" + (draws.response ? " enlargeable" : "")} ...${enlarge("response", "H(f), the FM path" + (closed ? " · not a measurement" : ""), 4 / 3, true)}><figcaption class="eye-title">H(f), the FM path${closed ? " · not a measurement" : ""}</figcaption><canvas ref=${bind("response")} role="img"></canvas>${button("response", "H(f), the FM path")}</figure>`}
    </div>`}
    ${hasResponse && html`<p class="eye-response">${responseText(v)}</p>`}
    ${hasResponse && caveat(result) && html`<p class="eye-help">${caveat(result)}</p>`}
    <${M17Block} values=${v} />
    ${notes.length > 0 && html`<ul class="eye-notes">${notes.map((note) => html`<${Note} key=${note} text=${note} />`)}</ul>`}
  `);
}
