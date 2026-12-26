// The dPMR card's words, as plain data (no DOM): the call line, the frames line, the eye line, the line comparing the
// standard filter with plain RRC, the BER line and the voice line when the voice was not handed to a decoder. `values`
// is the dpmr result's values: every figure is read through the standard receive filter except the `plain_rrc_*` ones.
import { fixed, unreliable } from "./eye-model.js";
import { histogramTicks, modeEyeLabel, modeFigureRows } from "./mode-card-model.js";

const num = (value) => typeof value === "number" && Number.isFinite(value);

export const DPMR_VOICE = "Voice not decoded: dPMR voice is AMBE+2, which the workbench does not decode. Set up a decoder: see Voice decoder in the guide.";
export const DPMR_BER_TITLE = "Signalling disagreements include the frame sync words, the colour codes and the header, control channel and end blocks that passed their CRC. Voice, lost frames and failed checks are excluded. The transmitted bits can cause disagreements even with perfect reception.";

// An ID as the card shows it: what the spec makes of it, then the raw 24 bits. Only an ID whose CRC passed is here.
export function idText(text, raw) {
  if (text == null && raw == null) return null;
  if (text == null) return raw;
  return raw == null ? text : `${text} (${raw})`;
}

// "to <called> from <own>", with "not read" for a side no CRC-passing block carried.
export function callText(v) {
  const called = idText(v.dpmr_called, v.dpmr_called_id);
  const own = idText(v.dpmr_own, v.dpmr_own_id);
  if (!called && !own) return "no ID read";
  return `to ${called ?? "ID not read"} from ${own ?? "ID not read"}`;
}

function colourText(v) {
  if (!v.dpmr_colour_code) return "colour code not read";
  const group = v.dpmr_colour_group ? `, group ${v.dpmr_colour_group}` : "";
  return `colour code ${v.dpmr_colour_number ?? "?"} (${v.dpmr_colour_code}${group})`;
}

const percent = (errors, bits) => (bits > 0 ? `${fixed((100 * errors) / bits, 2)} %` : "no estimate");

// The comparison line: the standard filter's signalling errors (the reported ones) beside the plain RRC filter's, the
// plain RRC view's eye, and whether the transmitter looks off standard. Plain RRC is a comparison only: nothing else on
// the card comes from it.
function comparisonLine(v) {
  const parts = [];
  if (num(v.plain_rrc_ber_bits) && v.plain_rrc_ber_bits > 0 && num(v.ber_bits)) {
    parts.push(`Signalling errors ${percent(v.ber_errors ?? 0, v.ber_bits)} through the standard filter, ${percent(v.plain_rrc_ber_errors ?? 0, v.plain_rrc_ber_bits)} through plain RRC`);
  }
  if (num(v.plain_rrc_frames) && num(v.dpmr_frames) && v.plain_rrc_frames !== v.dpmr_frames) {
    parts.push(`frames ${v.dpmr_frames} standard, ${v.plain_rrc_frames} plain RRC`);
  }
  if (v.dpmr_shaping === "plain_rrc") parts.push("this transmitter looks off standard (plain RRC pulse)");
  else if (v.dpmr_shaping === "spec") parts.push("the pulse matches the standard");
  else if (num(v.plain_rrc_eye_open)) parts.push("pulse shape uncertain");
  if (num(v.plain_rrc_outer_hz)) {
    const snr = num(v.plain_rrc_eye_snr_db) ? `, ${fixed(v.plain_rrc_eye_snr_db, 1)} dB` : "";
    const open = num(v.plain_rrc_eye_open) ? `, open ${fixed(v.plain_rrc_eye_open, 2)}` : "";
    parts.push(`plain RRC view ±${fixed(v.plain_rrc_outer_hz)} / ±${fixed(v.plain_rrc_inner_hz)} Hz${snr}${open}`);
  }
  return parts.length ? parts.join(" · ") : null;
}

function eyeLine(v) {
  if (!num(v.outer_hz)) return null;
  const nominal = num(v.nominal_outer_hz) ? ` (${fixed(v.nominal_outer_hz)} / ${fixed(v.nominal_inner_hz)} nominal)` : "";
  const closed = unreliable(v) ? " (levels unreliable, closed eye)" : "";
  return `Eye${closed}: outer ±${fixed(v.outer_hz)} Hz, inner ±${fixed(v.inner_hz)} Hz${nominal}` +
    (num(v.outer_vs_nominal_pct) && !unreliable(v) ? `, outer ${v.outer_vs_nominal_pct > 0 ? "+" : ""}${fixed(v.outer_vs_nominal_pct, 1)} %` : "") +
    (num(v.eye_open) ? `, open ${fixed(v.eye_open, 2)}` : "");
}

export const DPMR_UNREAD = "dPMR · not readable through the standard receive filter";

// A key-up that only the plain RRC comparison identifies as dPMR: nothing was read through the standard filter, so
// there are no IDs, no error estimate and no voice. What plain RRC read is shown, labelled as such.
function unreadLines(v) {
  const seen = [`plain RRC found ${v.plain_rrc_frames ?? 0} frames (comparison only)`];
  if (v.plain_rrc_colour_code) seen.push(`colour code ${v.plain_rrc_colour_code} through plain RRC`);
  if (v.plain_rrc_called_id || v.plain_rrc_own_id) seen.push(`to ${v.plain_rrc_called_id ?? "ID not read"} from ${v.plain_rrc_own_id ?? "ID not read"} through plain RRC`);
  const lines = [DPMR_UNREAD, `Frames 0 through the standard filter · ${seen.join(" · ")}`, "No IDs, no error estimate and no voice: none was read through the standard filter. This transmitter looks off standard."];
  const eye = eyeLine(v);
  if (eye) lines.push(eye);
  const comparison = comparisonLine(v);
  if (comparison) lines.push(comparison);
  return { lines, ber: null, voice: null };
}

export function dpmrLines(values) {
  const v = values ?? {};
  if (v.dpmr_standard_read === false) return unreadLines(v);
  const kind = [v.dpmr_mode, v.dpmr_format].filter(Boolean).join(", ");
  const head = ["dPMR", colourText(v), kind || null, callText(v), v.dpmr_emergency ? "emergency priority" : null].filter(Boolean).join(" · ");
  // Without the header or the end frame, frames lost at that edge cannot be counted: the count is a minimum.
  const edges = [v.dpmr_start_known === false ? "start" : null, v.dpmr_end_known === false ? "end" : null].filter(Boolean);
  const least = edges.length ? "at least " : "";
  const expected = num(v.dpmr_frames_expected) && (edges.length || v.dpmr_frames_expected !== v.dpmr_frames) ? ` of ${least}${v.dpmr_frames_expected}` : "";
  const frames = [`Frames ${v.dpmr_frames ?? 0}${expected}${edges.length ? ` (${edges.join(" and ")} of the call not known)` : ""}`];
  if (num(v.dpmr_cch_ok)) frames.push(`control channel ${v.dpmr_cch_ok}/${v.dpmr_cch_ok + (v.dpmr_cch_failed ?? 0)} passed`);
  if (num(v.dpmr_header_ok)) frames.push(v.dpmr_header_ok ? `header ${v.dpmr_header_ok}/2 passed` : "no header read");
  if (num(v.dpmr_end_ok)) frames.push(v.dpmr_end_ok ? `end ${v.dpmr_end_ok}/2 passed` : "no end frame read");
  if (v.dpmr_ids_from) frames.push(`IDs from the ${v.dpmr_ids_from === "cch" ? "control channel" : v.dpmr_ids_from}`);
  const lines = [head, frames.join(" · ")];
  if ((v.dpmr_colour_codes_seen ?? 1) > 1) lines.push(`${v.dpmr_colour_codes_seen} different colour codes were each read more than once in this key-up.`);
  if (num(v.dpmr_version) && v.dpmr_version !== 0) lines.push(`Not marked as standard content (version ${v.dpmr_version}): the voice is not handed to the decoder.`);
  const eye = eyeLine(v);
  if (eye) lines.push(eye);
  const comparison = comparisonLine(v);
  if (comparison) lines.push(comparison);
  let ber = null;
  if (num(v.ber_est) && v.ber_bits > 0) {
    ber = `FEC BER ≈ ${fixed(v.ber_est * 100, 2)} % (${fixed(v.ber_errors ?? Math.round(v.ber_est * v.ber_bits), 0, true)} of ${fixed(v.ber_bits, 0, true)} bits, ${v.ber_frames} frames), read through the standard filter. Signalling only. This cannot isolate RF errors.`;
    const failed = (v.dpmr_cch_excluded ?? 0) + (v.dpmr_header_excluded ?? 0) + (v.dpmr_end_excluded ?? 0);
    if (failed > 0) ber += ` A lower bound: ${failed} block${failed === 1 ? "" : "s"} failed the CRC and ${failed === 1 ? "is" : "are"} outside it.`;
  }
  const voice = (v.dpmr_voice_frames ?? 0) > 0 && v.voice_decoded === undefined ? DPMR_VOICE : null;
  return { lines, ber, voice };
}

// The dPMR card's two eyes: the raw discriminator, and the view through the standard receive filter (the headline).
export const DPMR_VIEWS = [
  { name: "raw", title: "Raw", short: "Raw" },
  { name: "dpmr", title: "dPMR filter (matched)", short: "dPMR filter" },
];

// What the shared mode card (views/mode-card.js) needs from dPMR besides its lines.
export const DPMR_MODE = {
  id: "dpmr",
  name: "dPMR",
  views: DPMR_VIEWS,
  matched: "dpmr",
  matchedTitle: "dPMR receive filter",
  valuesLabel: "dpmr values",
  voiceAnalyser: "dpmr",
  berTitle: DPMR_BER_TITLE,
  histogramLabel: "Symbol histogram, matched view, four clusters",
};

export const dpmrFigureRows = (result) => modeFigureRows(result, DPMR_MODE);
export const dpmrEyeLabel = (result, name) => modeEyeLabel(result, DPMR_MODE, name);
export const dpmrHistogramTicks = histogramTicks;

// The decode cell of the results list and Compare: only what was read.
export function dpmrRowText(v) {
  if (v.dpmr_standard_read === false) return DPMR_UNREAD;
  const parts = ["dPMR"];
  if (v.dpmr_colour_number != null) parts.push(`CC ${v.dpmr_colour_number}`);
  if (v.dpmr_mode) parts.push(v.dpmr_mode);
  if (v.dpmr_called != null || v.dpmr_own != null) parts.push(`to ${v.dpmr_called ?? "?"} from ${v.dpmr_own ?? "?"}`);
  return parts.join(" · ");
}
