// The two-level (2-FSK) eye's pure parts, no DOM: what fsk2 (the Decode panel) and the text5rm and textk5 cards show
// through the shared mode card's eye block. A result carries two density entries ("raw", then "decoder": the signal
// the decoder slices on), each with its own `figures` (fitted low and high tone, eye SNR, opening), and a histogram.
import { fixed, unreliable } from "./eye-model.js";

const num = (value) => typeof value === "number" && Number.isFinite(value);

export const TWO_LEVEL_VIEWS = [
  { name: "raw", title: "Raw", short: "Raw" },
  { name: "decoder", title: "Decoder view (matched)", short: "Decoder" },
];

// The figures rows a closed eye strikes through: the fitted tones are not measurements then.
export const TWO_LEVEL_CLOSED_ROWS = ["level_low_hz", "level_high_hz", "separation_hz"];

const EYE_VALUES = ["eye_snr_db", "eye_open", "level_low_hz", "level_high_hz", "decisions_reliable", "decisions_reason"];

// The result the shared eye block reads: the eye values under their plain names. A TEXT analyser keeps them under its
// own prefix (`text5rm_eye_snr_db`); fsk2 keeps them as they are.
export function eyeResult(result, prefix = "") {
  if (!prefix) return result;
  const values = { ...(result.values ?? {}) };
  for (const key of EYE_VALUES) if (`${prefix}${key}` in values) values[key] = values[`${prefix}${key}`];
  return { ...result, values };
}

// One view's figures `{level_low_hz, level_high_hz, eye_snr_db, eye_open}`, or null.
export const eyeFigures = (result, name) => result?.density?.find((item) => item.name === name)?.figures ?? null;

// The two fitted tones of a view, low to high, or [].
export function twoLevelLevels(result, name) {
  const figures = eyeFigures(result, name);
  return figures ? [figures.level_low_hz, figures.level_high_hz].filter(num) : [];
}

// The caption under one eye: "open 0.84 · 23.4 dB".
export function twoLevelCaption(result, name) {
  const figures = eyeFigures(result, name);
  if (!figures) return "";
  return [num(figures.eye_open) ? `open ${figures.eye_open.toFixed(2)}` : null, num(figures.eye_snr_db) ? `${fixed(figures.eye_snr_db, 1)} dB` : null].filter(Boolean).join(" · ");
}

// The words a screen reader gets for one eye canvas.
export function twoLevelEyeLabel(result, name, matchedTitle) {
  const figures = eyeFigures(result, name);
  const title = name === "raw" ? "Raw eye" : `Matched eye, ${matchedTitle}`;
  if (!figures) return `${title}: no figures`;
  const open = num(figures.eye_open) ? figures.eye_open.toFixed(2) : "unknown";
  if (unreliable(result.values)) return `${title}: open ${open}, levels not trusted (closed eye)`;
  return `${title}: open ${open}, tones ${fixed(figures.level_low_hz)} and ${fixed(figures.level_high_hz)} Hz`;
}

// The figures table for the two views, in the Eye card's rows: `{views, rows: [{key, label, unit, cells}]}`.
export function twoLevelFigureRows(result, views = TWO_LEVEL_VIEWS) {
  const of = (name) => eyeFigures(result, name) ?? {};
  const separation = (name) => {
    const { level_low_hz: low, level_high_hz: high } = of(name);
    return num(low) && num(high) ? high - low : null;
  };
  const rows = [
    { key: "level_low_hz", label: "Low tone", unit: "Hz", digits: 0, cell: (name) => of(name).level_low_hz },
    { key: "level_high_hz", label: "High tone", unit: "Hz", digits: 0, cell: (name) => of(name).level_high_hz },
    { key: "separation_hz", label: "Separation", unit: "Hz", digits: 0, cell: separation },
    { key: "eye_snr_db", label: "Eye SNR", unit: "dB", digits: 1, cell: (name) => of(name).eye_snr_db },
    { key: "eye_open", label: "Opening", unit: "", digits: 2, cell: (name) => of(name).eye_open },
  ];
  return { views, rows: rows.map(({ key, label, unit, digits, cell }) => ({ key, label, unit, cells: views.map(({ name }) => fixed(cell(name), digits)) })) };
}

// The histogram's x tick marks (Hz): the first of 500, 1000, 2000, 5000 Hz that gives six or fewer inside the range.
export function twoLevelHistogramTicks(histogram) {
  const lo = histogram.x[0];
  const hi = histogram.x.at(-1);
  const step = [500, 1000, 2000, 5000].find((s) => (hi - lo) / s <= 6) ?? 5000;
  const ticks = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) ticks.push(t);
  return ticks;
}

// The eye line: "Eye: tones −2,200 / +2,200 Hz, open 0.84, 23.4 dB", or its closed-eye form naming the levels unreliable.
export function twoLevelEyeLine(values) {
  const v = values ?? {};
  if (!num(v.level_low_hz) && !num(v.eye_open)) return null;
  const parts = [];
  if (num(v.level_low_hz) && num(v.level_high_hz)) parts.push(`tones ${fixed(v.level_low_hz, 0, true)} / ${fixed(v.level_high_hz, 0, true)} Hz`);
  if (num(v.eye_open)) parts.push(`open ${fixed(v.eye_open, 2)}`);
  if (num(v.eye_snr_db)) parts.push(`${fixed(v.eye_snr_db, 1)} dB`);
  return `Eye${unreliable(v) ? " (levels unreliable, closed eye)" : ""}: ${parts.join(", ")}`;
}

// What the shared mode card needs from a two-level mode besides its lines. `prefix` is where its result keeps the eye values.
export function twoLevelSpec({ id, name, valuesLabel, prefix = "", matchedTitle }) {
  return {
    id,
    name,
    views: TWO_LEVEL_VIEWS,
    matched: "decoder",
    matchedTitle,
    valuesLabel,
    histogramLabel: "Symbol histogram, decoder view, two clusters",
    eyeResult: (result) => eyeResult(result, prefix),
    figureRows: (result) => twoLevelFigureRows(result),
    eyeLabel: (result, view) => twoLevelEyeLabel(result, view, matchedTitle),
    caption: twoLevelCaption,
    levels: twoLevelLevels,
    closedRows: TWO_LEVEL_CLOSED_ROWS,
    histogramTicks: twoLevelHistogramTicks,
  };
}

export const FSK2_MODE = twoLevelSpec({ id: "fsk2", name: "Decode", valuesLabel: "fsk2 values", matchedTitle: "the decoder's median filter" });
export const TEXT5RM_MODE = twoLevelSpec({ id: "text5rm", name: "5RM", valuesLabel: "text5rm values", prefix: "text5rm_", matchedTitle: "the TEXT decoder's half-bit mean" });
export const TEXTK5_MODE = twoLevelSpec({ id: "textk5", name: "K5", valuesLabel: "textk5 values", prefix: "textk5_", matchedTitle: "the TEXT decoder's half-bit mean" });
