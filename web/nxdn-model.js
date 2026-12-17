// The NXDN card's words, as plain data (no DOM): the call line, the frames line, the eye line, the BER line and the
// voice line when the voice was not handed to a decoder. `values` is the nxdn result's values.
import { fixed, unreliable } from "./eye-model.js";
import { histogramTicks, modeEyeLabel, modeFigureRows } from "./mode-card-model.js";

const num = (value) => typeof value === "number" && Number.isFinite(value);

export const NXDN_VOICE = "Voice not decoded: NXDN voice is AMBE+2, which the workbench does not decode. Set up a decoder: see Voice decoder in the guide.";
export const NXDN_BER_TITLE = "Signalling disagreements include sync, LICH filler and CRC-passing SACCH and FACCH1 blocks. Voice, lost frames and failed checks are excluded. The transmitted bits can cause disagreements even with perfect reception.";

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

const VIEW_WORDS = { spec: "spec", plain_rrc: "plain RRC" };

// The transmit-shape line: which shape the eye matches, the view that decoded, and the plain-RRC view's figures. The
// headline eye above stays the spec view's, so an off-spec radio shows its off-spec numbers.
function shapingLine(v) {
  if (!v.nxdn_shaping && !v.nxdn_decode_view) return null;
  const parts = [];
  if (v.nxdn_shaping) parts.push(`Closer pulse match · ${VIEW_WORDS[v.nxdn_shaping] ?? v.nxdn_shaping}`);
  else parts.push("Pulse shape uncertain");
  if (num(v.nxdn_eye_margin)) parts.push(`opening difference ${fixed(v.nxdn_eye_margin, 3)}`);
  if (v.nxdn_decode_view) parts.push(`decoded through ${VIEW_WORDS[v.nxdn_decode_view] ?? v.nxdn_decode_view} view`);
  if (num(v.plain_rrc_outer_hz)) {
    const snr = num(v.plain_rrc_eye_snr_db) ? `, ${fixed(v.plain_rrc_eye_snr_db, 1)} dB` : "";
    parts.push(`plain RRC view ±${fixed(v.plain_rrc_outer_hz)} / ±${fixed(v.plain_rrc_inner_hz)} Hz${snr}`);
  }
  return parts.join(" · ");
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
  const shaping = shapingLine(v);
  if (shaping) lines.push(shaping);
  if (num(v.nxdn_sacch_excluded)) {
    const checked = v.nxdn_sacch_ok + v.nxdn_sacch_excluded;
    const excluded = v.nxdn_facch1_first_excluded + v.nxdn_facch1_second_excluded;
    lines.push(`SACCH ${v.nxdn_sacch_ok}/${checked} passed · ${v.nxdn_sacch_excluded} excluded · ${v.nxdn_zero_sacch} all zero`);
    lines.push(`FACCH1 ${v.nxdn_facch1_ok}/${v.nxdn_facch1_ok + excluded} passed · ${excluded} excluded`);
    if (v.ber_errors) lines.push(`Disagreements · sync ${v.nxdn_sync_errors} · LICH filler ${v.nxdn_lich_filler_errors} · SACCH ${v.nxdn_sacch_errors} · FACCH1 first ${v.nxdn_facch1_first_errors}, second ${v.nxdn_facch1_second_errors}`);
  }
  let ber = null;
  if (num(v.ber_est) && v.ber_bits > 0) {
    ber = `FEC BER ≈ ${fixed(v.ber_est * 100, 2)} % (${fixed(v.ber_errors ?? Math.round(v.ber_est * v.ber_bits), 0, true)} of ${fixed(v.ber_bits, 0, true)} bits, ${v.ber_frames} frames). Signalling only. This cannot isolate RF errors.`;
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

// What the shared mode card (views/mode-card.js) needs from NXDN besides its lines.
export const NXDN_MODE = {
  id: "nxdn",
  name: "NXDN",
  views: NXDN_VIEWS,
  matched: "nxdn",
  matchedTitle: "NXDN receive filter",
  valuesLabel: "nxdn values",
  voiceAnalyser: "nxdn",
  berTitle: NXDN_BER_TITLE,
  histogramLabel: "Symbol histogram, matched view, four clusters",
};

// The figures table for the two views, in the Eye card's rows: `{views, rows: [{key, label, unit, cells}]}`.
export const nxdnFigureRows = (result) => modeFigureRows(result, NXDN_MODE);

// The words a screen reader gets for one NXDN eye canvas.
export const nxdnEyeLabel = (result, name) => modeEyeLabel(result, NXDN_MODE, name);

// The histogram's x tick marks (Hz): every 500 Hz at NXDN48, every 1000 Hz at NXDN96, inside the drawn range.
export const nxdnHistogramTicks = histogramTicks;
