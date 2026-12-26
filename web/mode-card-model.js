// The shared digital mode card's pure parts (no DOM, so Node can test them): the eyes, figures table and histogram that
// NXDN, dPMR and P25 show up front. A mode supplies a spec (`views`, `matched`, `matchedTitle`, `stepHz`, ...); the rest is here.
import { eyeCaption, fittedLevels, fixed, unreliable, viewFigureRows, viewRow } from "./eye-model.js";

const num = (value) => typeof value === "number" && Number.isFinite(value);

// The figures rows a closed eye strikes through: the fitted levels and ratio are not measurements then.
export const CLOSED_ROWS = ["outer_hz", "inner_hz", "ratio"];

// A mode with two levels (2-FSK) supplies its own `figureRows`, `eyeLabel`, `caption`, `levels`, `closedRows`,
// `histogramTicks` and `eyeResult` in its spec; the rest read the four-level defaults here.

// The figures table of a mode's views, in the Eye card's rows.
export function modeFigureRows(result, spec) {
  return spec.figureRows ? spec.figureRows(result) : viewFigureRows(result, spec.views);
}

// The caption under one eye: "open 0.34 · 8.9 dB".
export const modeCaption = (result, spec, name) => (spec.caption ?? eyeCaption)(result, name);

// The fitted levels of one view, low to high, for the eye's ticks.
export const modeLevels = (result, spec, name) => (spec.levels ?? fittedLevels)(result, name);

// The figures rows a closed eye strikes through.
export const modeClosedRows = (spec) => spec.closedRows ?? CLOSED_ROWS;

// The result the eye block reads: a mode that keeps its eye values under a prefix gives them back unprefixed.
export const modeEyeResult = (result, spec) => (spec.eyeResult ? spec.eyeResult(result) : result);

// The words a screen reader gets for one eye canvas of a mode card: "Raw eye" or "Matched eye, <matchedTitle>".
export function modeEyeLabel(result, spec, name) {
  if (spec.eyeLabel) return spec.eyeLabel(result, name);
  const row = viewRow(result, name);
  const title = name === "raw" ? "Raw eye" : `Matched eye, ${spec.matchedTitle}`;
  if (!row) return `${title}: no figures`;
  const open = num(row.eye_open) ? row.eye_open.toFixed(2) : "unknown";
  if (unreliable(result.values)) return `${title}: open ${open}, levels not trusted (closed eye)`;
  return `${title}: open ${open}, levels ±${fixed(row.outer_hz)} and ±${fixed(row.inner_hz)} Hz`;
}

// The histogram's x tick marks (Hz): every 500 Hz when the nominal outer level is 1500 Hz or less, else every 1000 Hz,
// inside the drawn range.
export function histogramTicks(histogram, values) {
  const step = (values?.nominal_outer_hz ?? 0) > 1500 ? 1000 : 500;
  const lo = histogram.x[0];
  const hi = histogram.x.at(-1);
  const ticks = [];
  for (let t = -Math.floor(hi / step) * step; t <= hi; t += step) if (t >= lo) ticks.push(t);
  return ticks;
}

// The result the compact values disclosure gets: the same, without the density views and the histogram the card has
// already drawn (the disclosure draws what is left: the values, the table and the notes).
export function disclosedResult(result) {
  return { ...result, density: [], series: (result.series ?? []).filter((item) => item.name !== "histogram") };
}

// True when the card has at least one eye to draw.
export function hasEyes(result, spec) {
  return spec.views.some(({ name }) => result.density?.some((item) => item.name === name));
}
