import { PlotZoom } from "./plot-zoom.js";
import htm from "htm";
import { h } from "preact";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import {
  compareHash, dbRange, metricRows, parseRef, plain, refText, remapSpectrogram, sharedSpan, signed, widest,
} from "../compare-model.js";
import { compareBlock } from "../id-model.js";
import { fetchRuns } from "../library.js";
import { attachGestures, createAxis, linkAxes } from "../plots/axis.js";
import { axisLane, spectrogramLane, traceLane, traceScale } from "../plots/lanes.js";
import { loadKeyup, loadSummary } from "../results-cache.js";
import { nameParts } from "../run-name.js";
import { libraryNotice, serverState } from "../state.js";
import { clipText, isClipped } from "../verdict-model.js";
import { CopyRef, runFields } from "./copy-ref.js";
import { rowDecodeText } from "./results-list.js";
import { Lane, REPLACED } from "./inspector.js";
import { captureTime } from "./keyup-strip.js";

const html = htm.bind(h);
const MARGIN_S = 0.2;

function when(started) {
  const date = new Date(started);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

// One side of the comparison, read from the cache: the summary row and every analyser's result for the key-up.
function useSide(ref) {
  const key = ref ? refText(ref) : "";
  const [state, setState] = useState({ key: "", status: "empty" });
  useEffect(() => {
    if (!ref) {
      setState({ key, status: "empty" });
      return;
    }
    let live = true;
    setState({ key, status: "loading" });
    const [project, id] = ref.run.split("/");
    // The summary first: a key-up that is not in it is a wrong address, not a replaced revision.
    loadSummary(project, id, ref.rev).then(async (summary) => {
      const row = summary.keyups.find((item) => item.n === ref.n);
      if (!row) return { key, status: "error", summary, message: "That key-up is not in this revision." };
      const keyup = await loadKeyup(ref.run, ref.rev, ref.n);
      return { key, status: "ready", row, summary, results: keyup.results };
    }).catch((failure) => ({
      key, status: "error", message: failure?.status === 404 ? REPLACED : "Could not load this key-up.",
    })).then((next) => live && setState(next));
    return () => { live = false; };
  }, [key]);
  return state.key === key ? state : { key, status: ref ? "loading" : "empty" };
}

function useRuns() {
  const [runs, setRuns] = useState(null);
  const refresh = libraryNotice.value?.seq;
  useEffect(() => {
    const request = new AbortController();
    fetchRuns({ signal: request.signal }).then(
      (found) => setRuns(found.filter((row) => row.current_rev != null)),
      () => { if (!request.signal.aborted) setRuns([]); },
    );
    return () => request.abort();
  }, [refresh]);
  return runs;
}

function runTitle(runs, run) {
  const row = runs?.find((item) => `${item.project}/${item.id}` === run);
  return row ? nameParts(row).text : `Run ${run.split("/")[1]}`;
}

// The runs under their project: the selected project first, then the others by their newest run.
export function groupRuns(runs, selected) {
  const groups = new Map();
  for (const row of runs) {
    if (!groups.has(row.project)) groups.set(row.project, { project: row.project, name: row.project_name || row.project, rows: [], newest: 0 });
    const group = groups.get(row.project);
    group.rows.push(row);
    group.newest = Math.max(group.newest, new Date(row.started).getTime() || 0);
  }
  return [...groups.values()].sort((x, y) => (y.project === selected) - (x.project === selected) || y.newest - x.newest);
}

// Choose the run, then the key-up, for one side. A change goes into the address, which is the state.
function Picker({ side, target, runs, summary, onChange }) {
  const pickRun = async (event) => {
    const row = runs.find((item) => `${item.project}/${item.id}` === event.target.value);
    if (!row) return;
    try {
      const opened = await loadSummary(row.project, row.id, row.current_rev);
      const first = opened.keyups[0];
      onChange(first ? { run: event.target.value, rev: row.current_rev, n: first.n } : null);
    } catch {
      onChange(null);
    }
  };
  const known = target && runs?.some((item) => `${item.project}/${item.id}` === target.run);
  return html`<div class="compare-pick">
    <select aria-label=${`Run for ${side}`} value=${target?.run ?? ""} onChange=${pickRun} disabled=${!runs}>
      <option value="" disabled>Choose a run…</option>
      ${target && !known && html`<option value=${target.run}>${runTitle(runs, target.run)}</option>`}
      ${groupRuns(runs ?? [], serverState.value.project?.value.id).map((group) => html`<optgroup key=${group.project} label=${group.name}>
        ${group.rows.map((row) => {
          const parts = nameParts(row);
          return html`<option key=${row.id} value=${`${row.project}/${row.id}`}>${parts.label || parts.time || `Run ${row.id}`} · ${when(row.started)}</option>`;
        })}
      </optgroup>`)}
    </select>
    <select aria-label=${`Key-up for ${side}`} value=${target?.n ?? ""} disabled=${!summary}
      onChange=${(event) => onChange({ ...target, n: Number(event.target.value) })}>
      ${!target && html`<option value="">Key-up…</option>`}
      ${(summary?.keyups ?? []).map((row) => html`<option key=${row.n} value=${row.n}>Key-up ${row.n} · ${captureTime(row.t0)} · ${row.length_s.toFixed(2)} s${row.values.silent ? " · silent" : ""}</option>`)}
    </select>
  </div>`;
}

function range(series, kind) {
  const lo = series.f0 / 1000;
  return kind === "rf" ? `${lo < 0 ? "−" : ""}${Math.abs(lo).toFixed(1)} … ${(series.f1 / 1000).toFixed(1)} kHz` : `0 … ${(series.f1 / 1000).toFixed(1)} kHz`;
}

function dbText(db) {
  return db ? `${db[0].toFixed(0)} … ${db[1].toFixed(0)} dB` : "";
}

// The lanes of one side, drawn against the shared axis and the shared scales.
function Lanes({ data, axis, scales }) {
  const plots = useRef(null);
  const canvases = { rf: useRef(null), af: useRef(null), deviation: useRef(null), snr: useRef(null), axis: useRef(null) };
  const { row, results } = data;
  const series = (result, name) => result?.series?.find((item) => item.name === name);
  const rf = series(results.spectra, "rf");
  const af = series(results.spectra, "af");
  const deviation = series(results.levels, "deviation");
  const snr = series(results.levels, "snr");

  useEffect(() => {
    const lanes = [];
    const add = (lane) => lane && lanes.push(lane);
    if (rf) add(spectrogramLane(canvases.rf.current, axis, remapSpectrogram(rf, scales.rf), { ticks: [-10000, 0, 10000] }));
    if (af) add(spectrogramLane(canvases.af.current, axis, remapSpectrogram(af, scales.af), { ticks: [0, 1000, 2000, 3000] }));
    if (deviation) add(traceLane(canvases.deviation.current, axis, deviation, { scale: scales.deviation, unit: deviation.unit }));
    if (snr) add(traceLane(canvases.snr.current, axis, snr, { scale: scales.snr, unit: snr.unit }));
    add(axisLane(canvases.axis.current, axis, row.t0));
    const refresh = () => lanes.forEach((lane) => lane.redraw());
    const scheme = matchMedia("(prefers-color-scheme: dark)");
    scheme.addEventListener("change", refresh);
    const detach = attachGestures(plots.current, axis, null, canvases.axis.current);
    // The visible window in seconds from the start of the domain, for anything that wants to read it (the e2e tests).
    const publish = () => {
      plots.current.dataset.view = `${(axis.view.t0 - axis.domain.t0).toFixed(3)} ${(axis.view.t1 - axis.domain.t0).toFixed(3)}`;
    };
    publish();
    const unsubscribe = axis.subscribe(publish);
    return () => {
      unsubscribe();
      detach();
      scheme.removeEventListener("change", refresh);
      lanes.forEach((lane) => lane.destroy());
    };
  }, [data, axis, scales]);

  return html`<${PlotZoom} axis=${axis} />
    <div class="lanes" ref=${plots} aria-label="Lanes. Ctrl+wheel to zoom, drag to pan. The other side follows.">
    ${rf && html`<${Lane} kind="rf" name="RF" sub=${`${range(rf, "rf")}\n${dbText(scales.rf)}`} canvasRef=${canvases.rf} />`}
    ${af && html`<${Lane} kind="af" name="Audio" sub=${`${range(af, "af")}\n${dbText(scales.af)}`} canvasRef=${canvases.af} />`}
    ${deviation && html`<${Lane} kind="deviation" name="Deviation" sub=${`±${scales.deviation.hi} Hz · red = dead carrier`} canvasRef=${canvases.deviation} />`}
    ${snr && html`<${Lane} kind="snr" name="SNR" sub=${`0 … ${scales.snr.hi} dB`} canvasRef=${canvases.snr} />`}
    <div class="lane lane-axis"><div class="lane-label"><span>s from start</span></div><canvas ref=${canvases.axis} aria-label="Time axis"></canvas></div>
  </div>`;
}

function Pane({ side, label, target, runs, data, axis, scales, onChange }) {
  const row = data.row;
  return html`<section class=${`panel compare-pane compare-${side.toLowerCase()}`} aria-label=${`Key-up ${side}`} data-side=${side}>
    <h2><span class="compare-chip">${side}</span> ${label}</h2>
    <div class="compare-body">
      <${Picker} side=${side} target=${target} runs=${runs} summary=${data.summary} onChange=${onChange} />
      ${data.status === "empty" && html`<p class="live-muted">${side === "A" ? "Choose the first key-up." : "Choose the key-up to compare it with."}</p>`}
      ${data.status === "loading" && html`<p class="live-muted">Loading key-up…</p>`}
      ${data.status === "error" && html`<p class="live-muted" role="alert">${data.message}</p>`}
      ${data.status === "ready" && html`
        <p class="compare-flags">
          <strong>Key-up ${row.n}</strong> ${captureTime(row.t0)} · ${row.length_s.toFixed(2)} s
          ${row.values.silent && html` <span class="badge badge-silent" title="Carrier present but no audio: a dead carrier">silent</span>`}
          ${isClipped(row.values.clip_frac) && html` <span class="badge badge-clip">${clipText(row.values.clip_frac)}</span>`}
          ${row.after_gap && html` <span class="badge">after gap</span>`}
        </p>
        <${Lanes} data=${data} axis=${axis} scales=${scales} />`}
    </div>
  </section>`;
}

function Numbers({ a, b }) {
  const rows = metricRows(a.row, b.row);
  const decode = (side) => (side.row ? rowDecodeText(side.row) : "—");
  return html`<section class="panel" aria-label="Numbers">
    <h2>Numbers <small>B − A</small></h2>
    <div class="compare-table-wrap"><table class="compare-table">
      <thead><tr><th scope="col">Measure</th><th scope="col" class="num">A</th><th scope="col" class="num">B</th><th scope="col" class="num">B − A</th></tr></thead>
      <tbody>
        ${rows.map((metric) => html`<tr key=${metric.key} data-metric=${metric.key}>
          <th scope="row">${metric.label}</th>
          <td class="num cell-a">${plain(metric.a, metric.digits)} <span class="unit">${metric.unit}</span></td>
          <td class="num cell-b">${plain(metric.b, metric.digits)} <span class="unit">${metric.unit}</span></td>
          <td class="num cell-delta"><strong>${signed(metric.delta, metric.digits)}</strong> <span class="unit">${metric.unit}</span></td>
        </tr>`)}
        <tr data-metric="decode"><th scope="row">Decode</th><td class="cell-a">${decode(a)}</td><td class="cell-b">${decode(b)}</td><td></td></tr>
        <tr data-metric="silent"><th scope="row">Dead carrier</th>
          <td class="cell-a">${a.row ? (a.row.values.silent ? "yes" : "no") : "—"}</td><td class="cell-b">${b.row ? (b.row.values.silent ? "yes" : "no") : "—"}</td><td></td></tr>
      </tbody>
    </table></div>
  </section>`;
}

export function Compare({ query }) {
  const refA = parseRef(query.get("a"));
  const refB = parseRef(query.get("b"));
  const a = useSide(refA);
  const b = useSide(refB);
  const runs = useRuns();
  const go = (nextA, nextB) => { location.hash = compareHash(nextA, nextB); };
  const [zoomed, setZoomed] = useState(false);

  const ready = [a, b].filter((side) => side.status === "ready");
  const span = sharedSpan(ready.map((side) => side.row));
  const sideKey = [a, b].map((side) => (side.status === "ready" ? side.key : "")).join("|");
  // Both sides share one length of time, from each key-up's own start, so a change of either side builds new axes.
  const axes = useMemo(() => {
    const make = (side) => side.status === "ready" ? createAxis(side.row.t0 - MARGIN_S, side.row.t0 + span + MARGIN_S, [side.row.t0, side.row.t1]) : null;
    const made = { a: make(a), b: make(b), unlink: null };
    if (made.a && made.b) made.unlink = linkAxes(made.a, made.b);
    return made;
  }, [sideKey]);
  useEffect(() => {
    const first = axes.a ?? axes.b;
    setZoomed(false);
    const stop = first?.subscribe(() => setZoomed(first.zoomed()));
    return () => { stop?.(); axes.unlink?.(); };
  }, [axes]);

  const scales = useMemo(() => {
    const kinds = (name) => ready.map((side) => side.results.spectra?.series?.find((item) => item.name === name));
    const levels = (name, options) => ready.map((side) => side.results.levels?.series?.find((item) => item.name === name)).filter(Boolean).map((series) => traceScale(series, options));
    const deviation = levels("deviation", { symmetric: true });
    const snr = levels("snr");
    return {
      rf: dbRange(kinds("rf")),
      af: dbRange(kinds("af")),
      deviation: deviation.length ? widest(deviation) : { lo: -1, hi: 1 },
      snr: snr.length ? widest(snr) : { lo: 0, hi: 1 },
    };
  }, [sideKey]);

  const label = (target) => (target ? runTitle(runs, target.run) : "Not chosen");
  const swap = () => go(refB, refA);
  const reset = () => (axes.a ?? axes.b)?.reset();
  return html`<div class="compare">
    <section class="panel compare-bar" aria-label="Compare">
      <div class="panel-head">
        <h2>Compare</h2>
        <${CopyRef} watch=${[refA?.run, refB?.run].filter(Boolean)} disabled=${!ready.length} make=${(runs) => compareBlock([[a, refA], [b, refB]].map(([side, ref]) => (side.status === "ready" ? { run: runFields(runs, ref.run, ref.rev, Boolean(side.summary.provisional)), row: side.row } : null)))} />
      </div>
      <div class="compare-bar-body">
        <span class="compare-note">${span ? `Same time scale (${span.toFixed(2)} s from each key-up's start), the same RF and audio dB range and the same deviation range on both sides.` : "Choose two key-ups, from any runs, to put them on the same scales."}</span>
        <span class="compare-actions">
          ${zoomed && html`<button type="button" onClick=${reset}>Reset zoom</button>`}
          <button type="button" disabled=${!refA && !refB} onClick=${swap}>Swap A ↔ B</button>
        </span>
      </div>
    </section>
    <${Numbers} a=${a} b=${b} />
    <div class="compare-grid">
      <${Pane} side="A" label=${label(refA)} target=${refA} runs=${runs} data=${a} axis=${axes.a} scales=${scales} onChange=${(next) => go(next, refB)} />
      <${Pane} side="B" label=${label(refB)} target=${refB} runs=${runs} data=${b} axis=${axes.b} scales=${scales} onChange=${(next) => go(refA, next)} />
    </div>
  </div>`;
}
