// The NXDN card's words, as plain data (no DOM): the call line, the frames line, the eye line, the BER line and the
// voice line when the voice was not handed to a decoder. `values` is the nxdn result's values.
import { fixed, unreliable, viewRow } from "./eye-model.js";

const num = (value) => typeof value === "number" && Number.isFinite(value);

export const NXDN_VOICE = "Voice not decoded: NXDN voice is AMBE+2, which the workbench does not decode. Set up a decoder: see Voice decoder in the guide.";
export const NXDN_BER_TITLE = "Counted from the bits the codes corrected in the parts the NXDN spec protects: the frame sync word, the LICH and the SACCH and FACCH1 blocks whose CRC passed. The voice bits are not counted, and frames that were not found are left out, so a poor link reads low: compare the frame count with the expected.";

function callText(v) {
  if (!v.nxdn_call) return (v.nxdn_voice_frames ?? 0) > 0 ? "no call ID read" : "no call message read";
  const to = v.nxdn_call === "group" ? `group ${v.nxdn_dst ?? "?"}` : `unit ${v.nxdn_dst ?? "?"}`;
  return `${v.nxdn_call} call to ${to} from ${v.nxdn_src ?? "?"}`;
}

function cipherText(v) {
  if (!v.nxdn_call) return null;
  if (v.nxdn_cipher === null || v.nxdn_cipher === undefined) return "cipher not read";
  if (v.nxdn_cipher === "none") return "clear";
  return `encrypted (${v.nxdn_cipher}, key ${v.nxdn_key_id ?? "?"})`;
}

export function nxdnLines(values, notes = []) {
  const v = values ?? {};
  const rate = num(v.nxdn_rate) ? `NXDN${v.nxdn_rate}` : "NXDN";
  const ran = num(v.nxdn_ran) ? `RAN ${v.nxdn_ran}` : null;
  const head = [rate, ran, callText(v), cipherText(v)].filter(Boolean).join(" · ");
  const expected = num(v.nxdn_frames_expected) && v.nxdn_frames_expected !== v.nxdn_frames ? ` of ${v.nxdn_frames_expected}` : "";
  const messages = Object.entries(v.nxdn_messages ?? {}).map(([name, count]) => `${name} ${count}`);
  const where = [v.nxdn_rf_channel, v.nxdn_direction].filter(Boolean).join(" ");
  const lines = [
    head,
    `Frames ${v.nxdn_frames ?? 0}${expected}${where ? ` · ${where}` : ""}${messages.length ? ` (${messages.join(", ")})` : ""}`,
  ];
  if ((v.nxdn_rans_seen ?? 1) > 1) lines.push(`${v.nxdn_rans_seen} different RANs were read in this key-up.`);
  const nominal = num(v.nominal_outer_hz) ? ` (${fixed(v.nominal_outer_hz)} / ${fixed(v.nominal_inner_hz)} nominal)` : "";
  const closed = unreliable(v) ? " (levels unreliable, closed eye)" : "";
  const eye = num(v.outer_hz)
    ? `Eye${closed}: outer ±${fixed(v.outer_hz)} Hz, inner ±${fixed(v.inner_hz)} Hz${nominal}` +
      (num(v.outer_vs_nominal_pct) && !unreliable(v) ? `, outer ${v.outer_vs_nominal_pct > 0 ? "+" : ""}${fixed(v.outer_vs_nominal_pct, 1)} %` : "") +
      (num(v.eye_open) ? `, open ${fixed(v.eye_open, 2)}` : "")
    : null;
  if (eye) lines.push(eye);
  let ber = null;
  if (num(v.ber_est) && v.ber_bits > 0) {
    ber = `FEC BER ≈ ${fixed(v.ber_est * 100, 2)} % (${fixed(Math.round(v.ber_est * v.ber_bits), 0, true)} of ${fixed(v.ber_bits, 0, true)} bits, ${v.ber_frames} frames: sync, LICH, SACCH, FACCH1; the voice bits are not counted; a lower bound)`;
  }
  let voice = null;
  if ((v.nxdn_voice_frames ?? 0) > 0 && v.voice_decoded === undefined) voice = NXDN_VOICE;
  else if (v.nxdn_rate === 96 && v.voice_decoded === undefined) {
    voice = notes.find((note) => note.startsWith("Voice not handled: NXDN96") ||
      note.startsWith("Voice not extracted: the NXDN96") ||
      note.startsWith("NXDN96 voice is not handled:")) ?? null;
  }
  return { lines, ber, voice };
}

// The NXDN card's two eyes: the raw discriminator, and the view through the NXDN receive filter (the headline one).
export const NXDN_VIEWS = [
  { name: "raw", title: "Raw", short: "Raw" },
  { name: "nxdn", title: "NXDN filter (matched)", short: "NXDN filter" },
];

// The figures table for the two views, in the Eye card's rows: `{views, rows: [{key, label, unit, cells}]}`.
export function nxdnFigureRows(result) {
  const rows = [
    { key: "outer_hz", label: "Outer", unit: "Hz", digits: 0 },
    { key: "inner_hz", label: "Inner", unit: "Hz", digits: 0 },
    { key: "ratio", label: "Ratio", unit: "", digits: 3 },
    { key: "eye_snr_db", label: "Eye SNR", unit: "dB", digits: 1 },
    { key: "eye_open", label: "Opening", unit: "", digits: 2 },
  ];
  return {
    views: NXDN_VIEWS,
    rows: rows.map(({ key, label, unit, digits }) => ({
      key, label, unit, cells: NXDN_VIEWS.map(({ name }) => fixed(viewRow(result, name)?.[key], digits)),
    })),
  };
}

// The words a screen reader gets for one NXDN eye canvas.
export function nxdnEyeLabel(result, name) {
  const row = viewRow(result, name);
  const title = name === "raw" ? "Raw eye" : "Matched eye, NXDN receive filter";
  if (!row) return `${title}: no figures`;
  const open = num(row.eye_open) ? row.eye_open.toFixed(2) : "unknown";
  if (unreliable(result.values)) return `${title}: open ${open}, levels not trusted (closed eye)`;
  return `${title}: open ${open}, levels ±${fixed(row.outer_hz)} and ±${fixed(row.inner_hz)} Hz`;
}

// The histogram's x tick marks (Hz): every 500 Hz at NXDN48, every 1000 Hz at NXDN96, inside the drawn range.
export function nxdnHistogramTicks(histogram, values) {
  const step = (values?.nominal_outer_hz ?? 0) > 1500 ? 1000 : 500;
  const lo = histogram.x[0];
  const hi = histogram.x.at(-1);
  const ticks = [];
  for (let t = -Math.floor(hi / step) * step; t <= hi; t += step) if (t >= lo) ticks.push(t);
  return ticks;
}
