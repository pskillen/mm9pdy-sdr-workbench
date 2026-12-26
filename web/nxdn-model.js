// The NXDN card's words, as plain data (no DOM): the call line, the frames line, the eye line, the line comparing the
// standard filter with plain RRC, the BER line and the voice line when the voice was not handed to a decoder. `values`
// is the nxdn result's values: every figure is read through the standard receive filter except the `plain_rrc_*` ones.
// A result stored by nxdn 1.4.0 or earlier has `nxdn_decode_view` instead: when it reads plain_rrc, its frames, BER,
// IDs and voice came through plain RRC, and the card says so.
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
const percent = (errors, bits) => (bits > 0 ? `${fixed((100 * errors) / bits, 2)} %` : "no estimate");
const rateName = (v) => (num(v.nxdn_rate) ? `NXDN${v.nxdn_rate}` : "NXDN");

// True for a result stored before the analyser read everything through the standard filter, whose frames, BER, IDs
// and voice came through plain RRC.
export const readThroughPlain = (v) => v?.nxdn_standard_read === undefined && v?.nxdn_decode_view === "plain_rrc";
export const NXDN_OLD_PLAIN = "This older result read its frames, error estimate, IDs and voice through plain RRC, not the standard receive filter: the transmitter looked off standard and plain RRC suited it. Analyse the run again for the standard filter's figures.";

function plainView(v) {
  if (!num(v.plain_rrc_outer_hz)) return null;
  const snr = num(v.plain_rrc_eye_snr_db) ? `, ${fixed(v.plain_rrc_eye_snr_db, 1)} dB` : "";
  const open = num(v.plain_rrc_eye_open) ? `, open ${fixed(v.plain_rrc_eye_open, 2)}` : "";
  return `plain RRC view ±${fixed(v.plain_rrc_outer_hz)} / ±${fixed(v.plain_rrc_inner_hz)} Hz${snr}${open}`;
}

// The comparison line: the standard filter's signalling errors (the reported ones) beside the plain RRC filter's, the
// plain RRC view's eye, and whether the transmitter looks off standard. Plain RRC is a comparison only: nothing else on
// the card comes from it.
function comparisonLine(v) {
  const parts = [];
  if (num(v.plain_rrc_ber_bits) && v.plain_rrc_ber_bits > 0 && num(v.ber_bits)) {
    parts.push(`Signalling errors ${percent(v.ber_errors ?? 0, v.ber_bits)} through the standard filter, ${percent(v.plain_rrc_ber_errors ?? 0, v.plain_rrc_ber_bits)} through plain RRC`);
  }
  if (num(v.plain_rrc_frames) && num(v.nxdn_frames) && v.plain_rrc_frames !== v.nxdn_frames) {
    parts.push(`frames ${v.nxdn_frames} standard, ${v.plain_rrc_frames} plain RRC`);
  }
  if (v.nxdn_shaping === "plain_rrc") parts.push("this transmitter looks off standard (plain RRC pulse)");
  else if (v.nxdn_shaping === "spec") parts.push("the pulse matches the standard");
  else if (num(v.plain_rrc_eye_open)) parts.push("pulse shape uncertain");
  const plain = plainView(v);
  if (plain) parts.push(plain);
  return parts.length ? parts.join(" · ") : null;
}

// The same line for a result stored by nxdn 1.4.0 or earlier, which named the view it decoded through.
function storedShapingLine(v) {
  if (!v.nxdn_shaping && !v.nxdn_decode_view) return null;
  const parts = [];
  if (v.nxdn_shaping) parts.push(`Closer pulse match · ${VIEW_WORDS[v.nxdn_shaping] ?? v.nxdn_shaping}`);
  else parts.push("Pulse shape uncertain");
  if (num(v.nxdn_eye_margin)) parts.push(`opening difference ${fixed(v.nxdn_eye_margin, 3)}`);
  if (v.nxdn_decode_view) parts.push(`decoded through ${VIEW_WORDS[v.nxdn_decode_view] ?? v.nxdn_decode_view} view`);
  const plain = plainView(v);
  if (plain) parts.push(plain);
  return parts.join(" · ");
}

function eyeLine(v) {
  if (!num(v.outer_hz)) return null;
  const nominal = num(v.nominal_outer_hz) ? ` (${fixed(v.nominal_outer_hz)} / ${fixed(v.nominal_inner_hz)} nominal)` : "";
  const closed = unreliable(v) ? " (levels unreliable, closed eye)" : "";
  return `Eye${closed}: outer ±${fixed(v.outer_hz)} Hz, inner ±${fixed(v.inner_hz)} Hz${nominal}` +
    (num(v.outer_vs_nominal_pct) && !unreliable(v) ? `, outer ${v.outer_vs_nominal_pct > 0 ? "+" : ""}${fixed(v.outer_vs_nominal_pct, 1)} %` : "") +
    (num(v.eye_open) ? `, open ${fixed(v.eye_open, 2)}` : "");
}

export const NXDN_UNREAD = "not readable through the standard receive filter";

// A key-up that only the plain RRC comparison identifies as NXDN: nothing was read through the standard filter, so
// there are no IDs, no error estimate and no voice. What plain RRC read is shown, labelled as such.
function unreadLines(v) {
  const seen = [`plain RRC found ${v.plain_rrc_frames ?? 0} frames (comparison only)`];
  if (num(v.plain_rrc_ran)) seen.push(`RAN ${v.plain_rrc_ran} through plain RRC`);
  if (num(v.plain_rrc_src) || num(v.plain_rrc_dst)) seen.push(`to ${v.plain_rrc_dst ?? "ID not read"} from ${v.plain_rrc_src ?? "ID not read"} through plain RRC`);
  const lines = [`${rateName(v)} · ${NXDN_UNREAD}`, `Frames 0 through the standard filter · ${seen.join(" · ")}`, `No IDs, no error estimate and no voice: none was read through the standard filter.${v.nxdn_shaping === "plain_rrc" ? " This transmitter looks off standard." : ""}`];
  const eye = eyeLine(v);
  if (eye) lines.push(eye);
  const comparison = comparisonLine(v);
  if (comparison) lines.push(comparison);
  return { lines, ber: null, voice: null };
}

function frameText(v) {
  const lost = num(v.nxdn_frames_expected) ? v.nxdn_frames_expected - v.nxdn_frames : 0;
  const edges = ["start", "end"].filter((edge) => v[`nxdn_${edge}_known`] === false);
  const count = lost > 0 ? `${v.nxdn_frames} of ${v.nxdn_frames_expected}` : v.nxdn_frames ?? 0;
  const parts = [`Frames ${count}`];
  if (lost > 0 && v.nxdn_start_known != null) parts.push(`${lost} lost`);
  if (edges.length) parts.push(`${edges.join(" and ")} unknown`);
  return parts.join(" · ");
}

export function nxdnLines(values, notes = []) {
  const v = values ?? {};
  if (v.nxdn_standard_read === false) return unreadLines(v);
  const rate = rateName(v);
  const ran = num(v.nxdn_ran) ? `RAN ${v.nxdn_ran}` : null;
  const head = [rate, ran, callText(v), cipherText(v)].filter(Boolean).join(" · ");
  const messages = Object.entries(v.nxdn_messages ?? {}).map(([name, count]) => `${name} ${count}`);
  const where = [v.nxdn_rf_channel, v.nxdn_direction].filter(Boolean).join(" ");
  const lines = [
    head,
    `${frameText(v)}${where ? ` · ${where}` : ""}${messages.length ? ` (${messages.join(", ")})` : ""}`,
  ];
  if ((v.nxdn_rans_seen ?? 1) > 1) lines.push(`${v.nxdn_rans_seen} different RANs were read in this key-up.`);
  const eye = eyeLine(v);
  if (eye) lines.push(eye);
  // nxdn 2.0.0 on says what the standard filter read; an older result names the view it decoded through.
  const shaping = v.nxdn_standard_read === undefined ? storedShapingLine(v) : comparisonLine(v);
  if (shaping) lines.push(shaping);
  if (readThroughPlain(v)) lines.push(NXDN_OLD_PLAIN);
  if (num(v.nxdn_sacch_excluded)) {
    const checked = v.nxdn_sacch_ok + v.nxdn_sacch_excluded;
    const excluded = v.nxdn_facch1_first_excluded + v.nxdn_facch1_second_excluded;
    lines.push(`SACCH ${v.nxdn_sacch_ok}/${checked} passed · ${v.nxdn_sacch_excluded} excluded · ${v.nxdn_zero_sacch} all zero`);
    lines.push(`FACCH1 ${v.nxdn_facch1_ok}/${v.nxdn_facch1_ok + excluded} passed · ${excluded} excluded`);
    if (v.ber_errors) lines.push(`Disagreements · sync ${v.nxdn_sync_errors} · LICH filler ${v.nxdn_lich_filler_errors} · SACCH ${v.nxdn_sacch_errors} · FACCH1 first ${v.nxdn_facch1_first_errors}, second ${v.nxdn_facch1_second_errors}`);
  }
  let ber = null;
  if (num(v.ber_est) && v.ber_bits > 0) {
    // Which filter the figure was read through: always the standard one from nxdn 2.0.0; an older result says.
    const through = readThroughPlain(v) ? "read through plain RRC, not the standard filter" : v.nxdn_standard_read === true || v.nxdn_decode_view === "spec" ? "read through the standard filter" : "filter not recorded";
    ber = `FEC BER ≈ ${fixed(v.ber_est * 100, 2)} % (${fixed(v.ber_errors ?? Math.round(v.ber_est * v.ber_bits), 0, true)} of ${fixed(v.ber_bits, 0, true)} bits, ${v.ber_frames} frames), ${through}. Signalling only. This cannot isolate RF errors.`;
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

// The decode cell of the results list and Compare: only what was read through the standard filter.
export function nxdnRowText(v) {
  const parts = [rateName(v)];
  if (v.nxdn_standard_read === false) return `${parts[0]} · ${NXDN_UNREAD}`;
  if (v.nxdn_ran != null) parts.push(`RAN ${v.nxdn_ran}`);
  if (v.nxdn_call) parts.push(`${v.nxdn_call} call to ${v.nxdn_call === "group" ? "group" : "unit"} ${v.nxdn_dst ?? "?"} from ${v.nxdn_src ?? "?"}`);
  if (v.nxdn_start_known != null) parts.push(frameText(v));
  // Stored before nxdn 2.0.0: the RAN and IDs may have been read through plain RRC, and the row cannot say.
  if (v.nxdn_standard_read == null && parts.length > 1) parts.push(NXDN_ROW_OLD);
  return parts.join(" · ");
}
export const NXDN_ROW_OLD = "filter not recorded: re-analyse";
