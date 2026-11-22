// The pure parts of Compare: the address of a comparison, the shared scales and the numbers table. No DOM, so Node
// can test them.
import { eyeMetrics } from "./eye-model.js";

const SLUG = /^[a-z0-9][a-z0-9_-]*$/;

// "project/id/rev/n" -> {run: "project/id", rev, n}, or null for anything else.
export function parseRef(text) {
  const parts = typeof text === "string" ? text.split("/") : [];
  if (parts.length !== 4 || !SLUG.test(parts[0]) || !SLUG.test(parts[1])) return null;
  const [rev, n] = [parts[2], parts[3]].map((part) => (/^[1-9][0-9]{0,8}$/.test(part) ? Number(part) : null));
  return rev && n ? { run: `${parts[0]}/${parts[1]}`, rev, n } : null;
}

export function refText(ref) {
  return `${ref.run}/${ref.rev}/${ref.n}`;
}

// The address that reopens a comparison. A side that is not chosen yet is left out.
export function compareHash(a, b) {
  const query = [a && `a=${refText(a)}`, b && `b=${refText(b)}`].filter(Boolean).join("&");
  return `#/compare${query ? `?${query}` : ""}`;
}

// The numbers table: one row per measure, with B - A. Null when either side lacks the value.
export const METRICS = [
  { key: "level_db", label: "Level", unit: "dB", digits: 1 },
  { key: "snr_db", label: "SNR", unit: "dB", digits: 1 },
  { key: "offset_hz", label: "Offset", unit: "Hz", digits: 0 },
  { key: "peak_dev_hz", label: "Peak deviation", unit: "Hz", digits: 0 },
  { key: "rms_dev_audio_hz", label: "RMS deviation", unit: "Hz", digits: 1 },
  { key: "length_s", label: "Length", unit: "s", digits: 2 },
  { key: "clip_pct", label: "Clipped", unit: "%", digits: 1 },
];

function measure(row, key) {
  if (!row) return null;
  const value = key === "length_s" ? row.length_s : key === "clip_pct" ? row.values?.clip_frac * 100 : row.values?.[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function metricRows(rowA, rowB) {
  const rows = METRICS.map(({ key, label, unit, digits }) => {
    const a = measure(rowA, key);
    const b = measure(rowB, key);
    return { key, label, unit, digits, a, b, delta: a == null || b == null ? null : b - a };
  });
  // The eye figures, only when either side has an fsk4 result: a voice pair keeps exactly the rows above.
  return rowA?.eye || rowB?.eye ? [...rows, ...eyeMetrics(rowA?.eye, rowB?.eye)] : rows;
}

// 1.234 -> "1.2", -3 -> "−3" (a real minus sign), null -> "—".
export function plain(value, digits) {
  if (value == null) return "—";
  const text = value.toFixed(digits);
  if (Number(text) === 0) return text.replace("-", "");
  return text.startsWith("-") ? `−${text.slice(1)}` : text;
}

// A difference, always signed: "+1.2", "−3.4", "0.0" (a zero is neither).
export function signed(value, digits) {
  if (value == null) return "—";
  const text = plain(value, digits);
  return Number(value.toFixed(digits)) === 0 ? text.replace("−", "") : value > 0 ? `+${text}` : text;
}

// The span of time both sides share, from each key-up's own start: the longer key-up sets it.
export function sharedSpan(rows) {
  return rows.reduce((span, row) => Math.max(span, row?.length_s ?? 0), 0);
}

// The one dB range two spectrograms (or one) are drawn in: the lowest floor to the highest peak, from their own
// `db: [low, high]` scales. Null when none has a scale.
export function dbRange(seriesList) {
  let lo = Infinity;
  let hi = -Infinity;
  for (const series of seriesList) {
    if (!series?.db) continue;
    lo = Math.min(lo, series.db[0]);
    hi = Math.max(hi, series.db[1]);
  }
  return lo < hi ? [lo, hi] : null;
}

// The same spectrogram with its 8-bit levels moved onto `range` (dB), so two spectrograms with different own
// scales show the same colour for the same power. The shape and time base are unchanged.
export function remapSpectrogram(series, range) {
  if (!series?.db || !range) return series;
  const [low, high] = series.db;
  const [lo, hi] = range;
  if (low === lo && high === hi) return series;
  const table = new Uint8Array(256);
  for (let level = 0; level < 256; level++) {
    const db = low + (level / 255) * (high - low);
    table[level] = Math.min(255, Math.max(0, Math.round(((db - lo) / (hi - lo)) * 255)));
  }
  return { ...series, db: [lo, hi], rows: series.rows.map((row) => Uint8Array.from(row, (level) => table[level])) };
}

// A symmetric range (deviation) or zero-based range (SNR) that fits every side: the widest of the sides' own.
export function widest(scales) {
  return {
    lo: Math.min(...scales.map((scale) => scale.lo)),
    hi: Math.max(...scales.map((scale) => scale.hi)),
  };
}
