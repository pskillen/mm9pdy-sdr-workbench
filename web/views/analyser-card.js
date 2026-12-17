import htm from "htm";
import { noFrameSync } from "../decode-model.js";
import { textCardValue } from "../text-card-values.js";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { createAxis } from "../plots/axis.js";
import { spectrogramLane } from "../plots/lanes.js";
import { drawDensity } from "../plots/density.js";
import { drawXY } from "../plots/xy.js";
import { revisionPath } from "../results-cache.js";
import { analysisJob } from "../state.js";
import { ActionFiles, Checks, Provenance } from "./action-result.js";
import { EnlargeButton, enlargeable } from "./figure-modal.js";

const html = htm.bind(h);
const TAIL_LINES = 40;
const TABLE_ROWS = 100;
const VERDICTS = { pass: "pass", warn: "warn", fail: "fail", unrated: "unrated" };

// One shape for every analyser's result, built-in or the project's own (plug-in): header (name, badge, version,
// status, verdict), then the values, x-y plots, images, table, notes and density it holds. An error shows in place
// with the last lines of its log and Re-run; a stale result shows STALE with the reason and Re-run. The card takes
// the stored result as props and reads no live signal, so a new revision elsewhere cannot change it.
//
// Props: `result`; `builtin` (a built-in analyser: no Re-run of a plug-in's file, badge "built-in"); `run`
// ("project/id"), `rev` and `lanes` (series names drawn in lanes instead of here); `compact` (one line, values on
// demand); `open` (a compact card starts open); `extra` (a node after the badges, for the fsk4 card's mode); `label` and `className` (the section's aria
// text and extra class); children replace the default body. `onRerun(name)` returns a promise; the card shows its
// progress and the result arrives through the toast like any other.

// Re-run the named analyser, or the full run when no analyser is supplied.
export async function rerunAnalyser(run, name) {
  const response = await fetch(`api/runs/${run}/analyse`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ only: name }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.error || "Could not start the re-run. Try again.");
  }
}

function number(value) {
  if (typeof value !== "number") return String(value);
  if (Number.isInteger(value)) return value.toLocaleString("en-GB").replace("-", "−");
  const rounded = Math.abs(value) >= 100 ? Math.round(value * 10) / 10 : Math.round(value * 1000) / 1000;
  return String(rounded).replace("-", "−");
}

function Value({ name, value, values, analyser }) {
  const warning = textCardValue(name, value, values, analyser);
  if (warning) return html`<span class=${warning.className}>${warning.label}</span>`;
  if (value === true || value === false) {
    return html`<span class=${"chip " + (value ? "chip-on" : "chip-off")}>${value ? "yes" : "no"}</span>`;
  }
  if (value == null) return html`<span class="muted">—</span>`;
  if (name === "silent" && value) return html`<span class="badge badge-silent">silent</span>`;
  return typeof value === "number" ? number(value) : String(value);
}

export function ValuesTable({ values, units, analyser }) {
  const rows = Object.entries(values ?? {});
  if (rows.length === 0) return null;
  return html`<table class="decode-fields acard-values"><tbody>${rows.map(([name, value]) => html`<tr key=${name}>
    <th scope="row">${name}</th>
    <td><${Value} name=${name} value=${value} values=${values} analyser=${analyser} />${units?.[name] && value != null && typeof value !== "boolean" ? html` <span class="unit">${units[name]}</span>` : ""}</td>
  </tr>`)}</tbody></table>`;
}

// The plot `{x, y}` of a series: an x-y series as it is, a time series (`t0`, `dt`) against seconds.
function plotted(series) {
  if (series.kind === "spectrogram") return null;
  if (Array.isArray(series.x)) return { x: series.x, y: series.y, xUnit: series.x_unit };
  if (typeof series.t0 === "number" && typeof series.dt === "number") {
    return { x: series.y.map((_, i) => series.t0 + i * series.dt), y: series.y, xUnit: "s" };
  }
  return null;
}

function XYPlot({ series }) {
  const canvas = useRef(null);
  const data = plotted(series);
  // The one draw function: the card's canvas and the enlarged modal both call it (the modal adds a larger `font`).
  const draw = (target, extra = {}) => {
    const finite = data.y.filter((v) => typeof v === "number" && Number.isFinite(v));
    const lo = finite.length ? Math.min(...finite) : 0;
    const hi = finite.length ? Math.max(...finite) : 1;
    const pad = (hi - lo) * 0.05 || Math.abs(hi) * 0.05 || 1;
    return drawXY(target, { x: data.x, y: data.y }, {
      kind: "line",
      yMin: lo - pad,
      yMax: hi + pad,
      xLabel: data.xUnit ?? "",
      yLabel: series.unit ?? "",
      label: `${series.name}: ${series.unit || "value"} against ${data.xUnit || "x"}`,
      ...extra,
    });
  };
  useEffect(() => {
    if (!canvas.current || !data) return undefined;
    const mount = draw(canvas.current);
    return () => mount.destroy();
  }, [series]);
  if (!data) return null;
  return html`<figure class="acard-plot enlargeable" data-series=${series.name} ...${enlargeable({ title: series.name, kind: "canvas", ratio: 16 / 9, tall: true, draw })}>
    <figcaption class="eye-title">${series.name}</figcaption>
    <canvas ref=${canvas} role="img"></canvas>
    <${EnlargeButton} title=${series.name} />
  </figure>`;
}

function SpectrogramPlot({ series }) {
  const canvas = useRef(null);
  const draw = (target) => {
    const axis = createAxis(series.t0, series.t0 + series.rows.length * series.dt);
    const half = (series.f1 - series.f0) * 0.4;
    const mount = spectrogramLane(target, axis, series, { ticks: [-half, 0, half] });
    const scheme = matchMedia("(prefers-color-scheme: dark)");
    scheme.addEventListener("change", mount.redraw);
    return { destroy() { scheme.removeEventListener("change", mount.redraw); mount.destroy(); } };
  };
  useEffect(() => {
    if (!canvas.current) return undefined;
    const mount = draw(canvas.current);
    return () => mount.destroy();
  }, [series]);
  return html`<figure class="acard-plot enlargeable" data-series=${series.name} ...${enlargeable({ title: series.name, kind: "canvas", ratio: 16 / 9, tall: true, draw })}>
    <figcaption class="eye-title">${series.name}</figcaption>
    <canvas ref=${canvas} role="img" aria-label=${`${series.name} spectrogram`}></canvas>
    <${EnlargeButton} title=${series.name} />
  </figure>`;
}

function DensityPlot({ entry }) {
  const canvas = useRef(null);
  const draw = (target, extra = {}) => drawDensity(target, entry, { label: `${entry.name} density plot`, plain: true, ...extra });
  useEffect(() => {
    if (!canvas.current) return undefined;
    const mount = draw(canvas.current);
    return () => mount.destroy();
  }, [entry]);
  return html`<figure class="acard-plot acard-density enlargeable" data-density=${entry.name} ...${enlargeable({ title: entry.name, kind: "canvas", ratio: 8 / 7, draw })}>
    <figcaption class="eye-title">${entry.name}</figcaption>
    <canvas ref=${canvas} role="img"></canvas>
    <${EnlargeButton} title=${entry.name} />
  </figure>`;
}

// An image is only ever an <img> source (never inlined), so an SVG cannot run anything. Click to open it larger.
function Images({ images, run, rev }) {
  return html`<div class="acard-images">${images.map((image) => {
    const url = `${revisionPath(run, rev)}/${image.path.split("/").map(encodeURIComponent).join("/")}`;
    const title = image.caption || image.file;
    return html`<figure key=${image.file} class="acard-image enlargeable" ...${enlargeable({ title, kind: "image", src: url, alt: title })}>
      <button type="button" class="acard-zoom" aria-label=${`Enlarge ${title}`}><img src=${url} alt=${title} loading="lazy" /></button>
      ${image.caption && html`<figcaption>${image.caption}</figcaption>`}
    </figure>`;
  })}</div>`;
}

export function ResultTable({ table, limit = TABLE_ROWS }) {
  const rows = table.rows.slice(0, limit);
  const labels = table.columns.map((column) => typeof column === "string" ? column : column?.name ?? column?.label ?? "");
  return html`<div class="acard-table"><table class="decode-fields">
    <thead><tr>${labels.map((label, i) => html`<th scope="col" key=${i}>${label}</th>`)}</tr></thead>
    <tbody>${rows.map((row, i) => html`<tr key=${i}>${(Array.isArray(row) ? row : table.columns.map((c) => row?.[c])).map((cell, j) => html`<td key=${j} data-label=${labels[j]}>${cell == null ? "—" : typeof cell === "number" ? number(cell) : String(cell)}</td>`)}</tr>`)}</tbody>
  </table>${table.rows.length > rows.length && html`<p class="muted">${table.rows.length - rows.length} more rows not shown.</p>`}</div>`;
}

function Notes({ notes }) {
  const inferred = notes.includes("inferred");
  const rest = notes.filter((note) => note !== "inferred");
  return html`<div class="acard-notes">
    ${inferred && html`<span class="badge badge-inferred" title="Decoded with a profile nobody has verified against a real capture yet">inferred</span>`}
    ${rest.length > 0 && html`<ul class="decode-notes">${rest.map((note, i) => html`<li key=${i}>${note}</li>`)}</ul>`}
  </div>`;
}

// `error` is the reason, then (when the analyser's process wrote any) the end of its log. Message: the first line.
export function splitError(error, plain = null) {
  const lines = String(error ?? "").split("\n");
  const raw = /^(Traceback|\s*File ")/.test(lines[0]);
  if (raw && plain) return { message: plain, tail: lines.filter((line) => line !== "").slice(-TAIL_LINES) };
  const message = lines[0] || "It failed";
  return { message, tail: lines.slice(1).filter((line, i, all) => line !== "" || i < all.length - 1).slice(-TAIL_LINES) };
}

export function RerunButton({ name, run, onRerun, state, setState }) {
  // Progress only: when the analysis job for this run ends (done or failed) the button is free again.
  useEffect(() => {
    if (state !== "queued") return undefined;
    let first = true;
    let seen = false;
    const give = setTimeout(() => setState(null), 120_000);
    const stop = analysisJob.subscribe((job) => {
      if (first) { first = false; return; }
      const mine = job && job.run === run;
      if (mine) seen = true;
      if (mine && job.status === "error") setState({ error: job.error || "The re-run failed. Try again." });
      else if ((mine && job.status === "done") || (!mine && seen)) setState(null);
    });
    return () => { clearTimeout(give); stop(); };
  }, [state]);
  if (!onRerun) return null;
  const busy = state === "queued";
  return html`<button type="button" class="acard-rerun" disabled=${busy} onClick=${async () => {
    setState("queued");
    try {
      await onRerun(name);
    } catch (failure) {
      setState({ error: failure?.message || "Could not start the re-run" });
    }
  }}>${busy ? "Re-running…" : "Re-run"}</button>`;
}

export function AnalyserCard({ result, builtin = false, run, rev, lanes = [], spectrograms = true, compact = false, open = false, extra = null, label, className = "", onRerun: askRerun, beforeValues, children }) {
  let onRerun = askRerun;
  const [rerun, setRerun] = useState(null);
  const [opened, setOpened] = useState(open || (Boolean(result.status) && result.status !== "ok")); // a compact card that failed opens
  const [tailOpen, setTailOpen] = useState(() => !matchMedia("(max-width: 700px)").matches);
  const status = result.status ?? "ok";
  const noSync = noFrameSync(result);
  const failed = status === "error" || status === "timeout";
  const stale = status === "stale";
  const verdict = result.verdict;
  const inLanes = new Set(lanes);
  const series = (result.series ?? []).filter((item) => !inLanes.has(item.name));
  const plots = series.filter((item) => plotted(item) || (spectrograms && item.kind === "spectrogram"));
  const images = result.images ?? [];
  const notes = result.notes ?? [];
  // A tool run as an action (a results file): the same card with an "action" badge, where it came from, its own
  // checks and its files. Its error carries the end of the command's output as `tail`; the card has no Re-run
  // (Redo the step during the run instead).
  const action = result.source === "action";
  const looksRaw = /^(Traceback|\s*File ")/.test(String(result.error ?? ""));
  const { message, tail } = failed
    ? (action ? { message: String(result.error ?? "It failed"), tail: result.tail ?? [] } : splitError(result.error, looksRaw ? notes[0] : null))
    : { message: "", tail: [] };
  if (action) onRerun = undefined;
  // On a failed card the notes still show, minus the one used as the message and a plug-in's echo of its own reason.
  const failNotes = failed ? notes.filter((note, i) => !(looksRaw && i === 0) && !note.endsWith(message)) : [];
  const rerunning = rerun === "queued";
  const head = html`<h4 class="acard-name">${result.name}</h4>
      ${action
        ? html`<span class="badge badge-action" title="Written by a tool this run started as an action">action</span>`
        : html`<span class=${"badge " + (builtin ? "badge-builtin" : "badge-custom")} title=${builtin ? "Built into the workbench" : "This project's own analyser"}>${builtin ? "built-in" : "custom"}</span>`}
      ${action && result.producer?.name && result.producer.name !== result.name && html`<span class="acard-version">${result.producer.name}</span>`}
      ${result.version && html`<span class="acard-version">v${String(result.version).replace(/^v/, "")}</span>`}
      <span class=${"badge acard-status " + (noSync ? "badge-warn" : status === "ok" ? "badge-on" : stale ? "badge-stale" : "badge-silent")}>${noSync ? "no frame sync" : stale ? "STALE" : status}</span>
      ${verdict && html`<span class=${"badge acard-verdict acard-verdict-" + (VERDICTS[verdict.status] ?? "unrated")} title=${verdict.reason}>${verdict.status}</span>
        ${verdict.reason && html`<span class="acard-reason">${verdict.reason}</span>`}`}
      ${extra}`;
  const body = html`
    ${stale && html`<div class="acard-stale" role="status"><p><b>STALE</b> ${result.stale ?? "This result no longer matches the analyser."}</p></div>`}
    ${failed && html`<div class="acard-error" role="alert">
      <p>${message}</p>
      ${tail.length > 0 && html`<details open=${tailOpen} onToggle=${(event) => setTailOpen(event.currentTarget.open)}>
        <summary>Last ${tail.length} line${tail.length === 1 ? "" : "s"} of ${action ? "its output" : "its log"}</summary>
        <pre class="acard-tail" tabindex="0">${tail.join("\n")}</pre>
      </details>`}
      ${failNotes.length > 0 && html`<ul class="decode-notes">${failNotes.map((note, i) => html`<li key=${i}>${note}</li>`)}</ul>`}
    </div>`}
    ${action && html`<${Provenance} result=${result} />`}
    ${(failed || stale) && onRerun && html`<div class="acard-actions">
      <${RerunButton} name=${result.name} run=${run} onRerun=${onRerun} state=${rerun} setState=${setRerun} />
      ${rerunning && html`<span class="acard-progress" role="status">Queued. A "Results updated" notice appears when it is done; this card changes when you press Show.</span>`}
      ${rerun?.error && html`<span class="acard-progress" role="alert">${rerun.error}</span>`}
    </div>`}
    ${!failed && html`${children ?? html`
      ${action && html`<${Checks} checks=${result.checks} />`}
      ${beforeValues}
      <${ValuesTable} values=${result.values} units=${result.units} analyser=${result.name} />
      ${plots.length > 0 && html`<div class="acard-plots">${plots.map((item) => html`${item.kind === "spectrogram" ? html`<${SpectrogramPlot} key=${item.name} series=${item} />` : html`<${XYPlot} key=${item.name} series=${item} />`}`)}</div>`}
      ${(result.density ?? []).length > 0 && html`<div class="acard-plots">${result.density.map((entry) => html`<${DensityPlot} key=${entry.name} entry=${entry} />`)}</div>`}
      ${images.length > 0 && html`<${Images} images=${images} run=${run} rev=${rev} />`}
      ${action && html`<${ActionFiles} files=${result.files} run=${run} rev=${rev} />`}
      ${result.table && html`<${ResultTable} table=${result.table} />`}
      ${notes.length > 0 && html`<${Notes} notes=${notes} />`}
      ${inLanes.size > 0 && html`<p class="muted acard-lanes">Drawn in the lanes above: ${[...inLanes].join(", ")}.</p>`}
    `}`}
  `;
  const props = { "data-analyser": result.name, "data-status": status };
  if (compact) {
    return html`<details class=${`acard acard-compact ${className}`} ...${props} aria-label=${label ?? `${result.name} analyser`}
      open=${opened} onToggle=${(event) => setOpened(event.currentTarget.open)}>
      <summary class="acard-head">${head}</summary>
      ${opened && html`<div class="acard-body">${body}</div>`}
    </details>`;
  }
  return html`<section class=${`acard ${className}`} ...${props} aria-label=${label ?? `${result.name} analyser`}>
    <header class="acard-head">${head}</header>
    <div class="acard-body">${body}</div>
  </section>`;
}
