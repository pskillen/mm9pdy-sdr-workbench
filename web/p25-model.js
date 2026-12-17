// The P25 card's words, as plain data (no DOM): the call line, the frames line, the eye line, the BER line and the
// voice line when the voice was not handed to a decoder. `values` is the p25 result's values.
import { fixed, unreliable } from "./eye-model.js";

const num = (value) => typeof value === "number" && Number.isFinite(value);

export const P25_VOICE = "Voice not decoded: P25 voice is IMBE, which the workbench does not decode. Set up a decoder: see Voice decoder in the guide.";
export const P25_BER_TITLE = "Counted from the bits the codes corrected in the parts the P25 spec protects: the frame sync, the NID, the Hamming and Golay words and the TSBK trellis. The voice bits are not counted, and frames that were not found are left out, so a poor link reads low: compare the frame count with the expected.";
const KINDS = ["HDU", "LDU1", "LDU2", "TDU", "TDULC", "TSBK", "PDU"];

const hex = (value, digits) => `0x${value.toString(16).toUpperCase().padStart(digits, "0")}`;

function callText(v) {
  if (!v.p25_call) return (v.p25_voice_frames ?? 0) > 0 ? "no call ID read" : "no voice call";
  const to = v.p25_call === "group" ? `TG ${v.p25_tgid ?? "?"}` : `unit ${v.p25_dst ?? "?"}`;
  return `${v.p25_call} call ${to} from ${v.p25_src ?? "?"}`;
}

function cryptoText(v) {
  if (v.p25_encrypted === undefined || v.p25_encrypted === null) return null;
  if (!v.p25_encrypted) return "clear";
  return `encrypted (ALGID ${hex(v.p25_algid, 2)}, key ${v.p25_kid})`;
}

export function p25Lines(values) {
  const v = values ?? {};
  const nac = num(v.p25_nac) ? `NAC ${hex(v.p25_nac, 3)}` : null;
  const lc = v.p25_call ? (v.p25_lc_ok === false ? "LC check failed" : "LC ok") : null;
  const head = ["P25", nac, callText(v), lc, cryptoText(v)].filter(Boolean).join(" · ");
  const counts = v.p25_duid_counts ?? {};
  const kinds = KINDS.filter((kind) => counts[kind] > 0).map((kind) => `${kind} ${counts[kind]}`);
  const expected = num(v.p25_frames_expected) && v.p25_frames_expected !== v.p25_frames ? ` of ~${v.p25_frames_expected}` : "";
  const lines = [head, `Frames ${v.p25_frames ?? 0}${expected}${kinds.length ? ` (${kinds.join(", ")})` : ""}`];
  if ((v.p25_nacs_seen ?? 1) > 1) lines.push(`${v.p25_nacs_seen} different NACs were read in this key-up.`);
  if (Array.isArray(v.p25_tsbk_opcodes) && v.p25_tsbk_opcodes.length) {
    lines.push(`Trunking blocks: opcode ${v.p25_tsbk_opcodes.map((op) => hex(op, 2)).join(", ")}`);
  }
  const closed = unreliable(v) ? " (levels unreliable, closed eye)" : "";
  const eye = num(v.outer_hz)
    ? `C4FM eye${closed}: outer ±${fixed(v.outer_hz)} Hz, inner ±${fixed(v.inner_hz)} Hz (1800 / 600 nominal)` +
      (num(v.outer_vs_nominal_pct) && !unreliable(v) ? `, outer ${v.outer_vs_nominal_pct > 0 ? "+" : ""}${fixed(v.outer_vs_nominal_pct, 1)} %` : "") +
      (num(v.eye_open) ? `, open ${fixed(v.eye_open, 2)}` : "")
    : null;
  if (eye) lines.push(eye);
  if (num(v.plain_rrc_eye_open) && num(v.eye_open)) {
    const gap = v.eye_open - v.plain_rrc_eye_open;
    const match = Math.max(v.eye_open, v.plain_rrc_eye_open) < 0.2 || Math.abs(gap) <= 0.03
      ? "Pulse shape uncertain" : gap > 0 ? "C4FM fits better" : "Plain RRC fits better than C4FM";
    lines.push(`${match} · plain RRC opening ${fixed(v.plain_rrc_eye_open, 3)} · difference ${fixed(Math.abs(gap), 3)}`);
  }
  let ber = null;
  if (num(v.ber_est) && v.ber_bits > 0) {
    ber = `FEC BER ≈ ${fixed(v.ber_est * 100, 2)} % (${fixed(Math.round(v.ber_est * v.ber_bits), 0, true)} of ${fixed(v.ber_bits, 0, true)} bits, ${v.ber_frames} frames: sync, NID, Hamming, Golay, TSBK; the voice bits are not counted; a lower bound)`;
  }
  const voiced = (v.p25_imbe_frames ?? 0) > 0;
  return { lines, ber, voice: voiced && v.voice_decoded === undefined ? P25_VOICE : null };
}


// The P25 card's two eyes: the raw discriminator, and the view through the C4FM receive filter (the headline one).
export const P25_VIEWS = [
  { name: "raw", title: "Raw", short: "Raw" },
  { name: "c4fm", title: "C4FM filter (matched)", short: "C4FM filter" },
];

// What the shared mode card (views/mode-card.js) needs from P25 besides its lines.
export const P25_MODE = {
  id: "p25",
  name: "P25",
  views: P25_VIEWS,
  matched: "c4fm",
  matchedTitle: "C4FM receive filter",
  valuesLabel: "p25 values",
  voiceAnalyser: undefined,
  berTitle: P25_BER_TITLE,
  histogramLabel: "Symbol histogram, matched view, four clusters",
};
