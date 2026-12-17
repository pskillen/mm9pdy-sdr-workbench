// The pure parts of the eye card, the results list's Eye column and Compare's eye rows. No DOM, so Node can test them.

export const T5_RULE = "Preamble (or a steady 2400 Hz tone). Read the outer deviation from RMS or Matched. A correct ±2400 Hz M17 preamble peaks near ±3.4 kHz raw (√2 × 2400), so a raw peak of about 3.4 kHz is right, not 40 % high.";

export const VIEWS = [
  { name: "raw", title: "Raw", short: "Raw" },
  { name: "rrc0.5", title: "RRC α 0.5 (matched)", short: "α 0.5" },
  { name: "rrc0.2", title: "RRC α 0.2", short: "α 0.2" },
];

// The headline ("matched") view's name: the analyser's `matched_view` (rrc0.2 on DMR), else the M17 pulse's rrc0.5.
export function matchedView(values) {
  return VIEWS.some(({ name }) => name === values?.matched_view) ? values.matched_view : "rrc0.5";
}

// A view's title, with "(matched)" on the headline view only.
export function viewTitle(name, values) {
  const base = name === "raw" ? "Raw" : name === "rrc0.5" ? "RRC α 0.5" : "RRC α 0.2";
  return name === matchedView(values) ? `${base} (matched)` : base;
}

const num = (value) => typeof value === "number" && Number.isFinite(value);

// 1234.5 -> "1235" ("1,235" with `group`); a real minus sign for negatives; null -> "—".
export function fixed(value, digits = 0, group = false) {
  if (!num(value)) return "—";
  const text = value.toLocaleString("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits, useGrouping: group });
  return /^-0(\.0+)?$/.test(text) ? text.slice(1) : text.replace("-", "−");
}

export function signedPct(value) {
  if (!num(value)) return "—";
  const text = fixed(Math.abs(value), 1);
  return value > 0 && text !== "0.0" ? `+${text} %` : value < 0 && text !== "0.0" ? `−${text} %` : `${text} %`;
}

// The results list's Eye figures for a summary row's `eye`: "±2402 / ±803 · 0.98", "pre 2412" or "—".
export function eyeFiguresText(eye) {
  if (!eye) return "—";
  if (eye.mode === "preamble") return num(eye.preamble_matched_hz) ? `pre ${fixed(eye.preamble_matched_hz)}` : "—";
  if (!num(eye.outer_hz)) return "—";
  const open = num(eye.eye_open) ? ` · ${eye.eye_open.toFixed(2)}` : "";
  return `±${fixed(eye.outer_hz)} / ±${fixed(eye.inner_hz)}${open}`;
}

// "closed eye, unreliable" when the figures are shown but the analyser does not trust its symbol decisions, else "".
export function eyeClosedNote(eye) {
  const shown = eye && eye.mode !== "preamble" && num(eye.outer_hz);
  return shown && eye.decisions_reliable === false ? "closed eye, unreliable" : "";
}

// The tooltip for a preamble Eye cell.
export function preambleTitle(eye) {
  if (eye?.mode !== "preamble") return "";
  return `Preamble: raw peak ${fixed(eye.preamble_raw_peak_hz)}, RMS ${fixed(eye.preamble_raw_rms_hz)}, matched ${fixed(eye.preamble_matched_hz)} Hz`;
}

// "M17 MM9PDY → @ALL · LSF ok" for the Decode cell, or null when no M17 sync was found.
export function m17Text(eye) {
  if (!eye?.m17_sync_found) return null;
  const who = eye.m17_src || eye.m17_dst ? ` ${eye.m17_src ?? "?"} → ${eye.m17_dst ?? "?"}` : "";
  const lsf = eye.m17_lsf_crc_ok === true ? "LSF ok" : eye.m17_lsf_crc_ok === false ? "LSF CRC fail" : "";
  return `M17${who}${lsf ? ` · ${lsf}` : ""}`;
}

// "DMR 2357910 → TG 9 · CC 1" for the Decode cell, or null when no DMR sync was found.
export function dmrText(eye) {
  if (!eye?.dmr_sync_found) return null;
  const who = eye.dmr_call === "group" ? ` ${eye.dmr_src ?? "?"} → TG ${eye.dmr_dst ?? "?"}`
    : eye.dmr_call === "private" ? ` ${eye.dmr_src ?? "?"} → ${eye.dmr_dst ?? "?"}` : "";
  const cc = num(eye.dmr_colour_code) ? ` · CC ${eye.dmr_colour_code}` : "";
  return `DMR${who}${cc}`;
}

// `[outer, inner]` nominal levels (Hz) when the protocol is known, else null.
export function nominalLevels(values) {
  return num(values?.nominal_outer_hz) && num(values?.nominal_inner_hz) ? [values.nominal_outer_hz, values.nominal_inner_hz] : null;
}

// True when the analyser says the symbol decisions cannot be trusted (a closed eye): H(f), the fitted outer and
// inner levels and the ratio are decision-directed, so they are not measurements then.
export function unreliable(values) {
  return values?.decisions_reliable === false && values.mode !== "preamble";
}

// The analyser's plain reason, or null when the decisions are trusted.
export function unreliableReason(result) {
  const v = result?.values ?? {};
  if (!unreliable(v)) return null;
  return v.decisions_reason ?? "The eye is too closed to trust the symbol decisions, so H(f), the fitted levels and the ratio are not measurements.";
}

// "±2402 / ±803 Hz · ratio 0.334 · open 0.98" (4fsk) or "Preamble" figures (preamble). On a closed eye the fitted
// levels and ratio are named as unreliable in the line itself.
export function headline(values) {
  if (values.mode === "preamble") return "Preamble";
  const parts = [`±${fixed(values.outer_hz)} / ±${fixed(values.inner_hz)} Hz`];
  if (num(values.ratio)) parts.push(`ratio ${values.ratio.toFixed(3)}`);
  if (num(values.eye_open)) parts.push(`open ${values.eye_open.toFixed(2)}`);
  return (unreliable(values) ? "Levels unreliable (closed eye): " : "") + parts.join(" · ");
}

// True for a key-up the DMR decode found SYNCs in.
export const isDmr = (values) => values?.dmr_sync_found === true;

export function legacyEye(result) {
  if (result.name !== "fsk4") return false;
  if (result.version) return Number(result.version.split(".")[0]) < 2;
  return ["protocol", "dmr_sync_found", "m17_sync_found", "voice_decoded"].some((key) => key in (result.values ?? {}));
}

export function eyeDecodeMode(result) {
  if (result.name === "dmr" || result.name === "m17") return result.name;
  if (!legacyEye(result)) return null;
  const v = result.values;
  return isDmr(v) || v?.protocol === "dmr" ? "dmr" : "m17";
}

// The mode chip's protocol part: "DMR bursts" for a bursty DMR key-up, else the protocol in capitals.
export function protocolText(values) {
  if (!values.protocol) return "";
  if (values.protocol === "nxdn48") return NXDN48_NAME;
  if (values.protocol === "dmr" && isDmr(values) && values.dmr_continuous !== true) return "DMR bursts";
  return String(values.protocol).toUpperCase();
}

export function modeText(values) {
  const baud = [2400, 4800].includes(values.baud) ? values.baud : values.symbol_rate_hz && Math.abs(values.symbol_rate_hz - 4800) < 50 ? 4800 : null;
  const rate = baud ? `${baud} Bd` : null;
  return ["4FSK", rate].filter(Boolean).join(" ");
}

// The view's table row by name.
export function viewRow(result, name) {
  const { columns, rows } = result?.table ?? {};
  if (!columns) return null;
  const row = rows.find((r) => r[0] === name);
  return row ? Object.fromEntries(columns.map((column, i) => [column, row[i]])) : null;
}

// The four fitted levels of a view, low to high, or [].
export function fittedLevels(result, name) {
  const row = viewRow(result, name);
  return row ? [row.level_m3_hz, row.level_m1_hz, row.level_p1_hz, row.level_p3_hz].filter(num) : [];
}

// A symbol-histogram axis label: kHz, one decimal unless whole, a real minus sign.
export function kiloLabel(hz) {
  const k = hz / 1000;
  return (Number.isInteger(k) ? k.toFixed(0) : k.toFixed(1)).replace("-", "−");
}

// The per-view figures table for any list of views: `{views, rows: [{key, label, unit, cells}]}`; a cell is text.
export function viewFigureRows(result, views) {
  const rows = [
    { key: "outer_hz", label: "Outer", unit: "Hz", digits: 0 },
    { key: "inner_hz", label: "Inner", unit: "Hz", digits: 0 },
    { key: "ratio", label: "Ratio", unit: "", digits: 3 },
    { key: "eye_snr_db", label: "Eye SNR", unit: "dB", digits: 1 },
    { key: "eye_open", label: "Opening", unit: "", digits: 2 },
  ];
  return {
    views,
    rows: rows.map(({ key, label, unit, digits }) => ({
      key, label, unit, cells: views.map(({ name }) => fixed(viewRow(result, name)?.[key], digits)),
    })),
  };
}

// The Eye card's per-view figures table.
export function figureRows(result) {
  return viewFigureRows(result, VIEWS);
}

// The caption under one eye: "open 0.34 · 8.9 dB".
export function eyeCaption(result, name) {
  const row = viewRow(result, name);
  if (!row) return "";
  return [num(row.eye_open) ? `open ${row.eye_open.toFixed(2)}` : null, num(row.eye_snr_db) ? `${fixed(row.eye_snr_db, 1)} dB` : null].filter(Boolean).join(" · ");
}

// The words a screen reader gets for one eye canvas.
export function eyeLabel(result, name) {
  const row = viewRow(result, name);
  const matched = name === matchedView(result.values);
  const alpha = name === "rrc0.5" ? "RRC alpha 0.5" : "RRC alpha 0.2";
  const title = name === "raw" ? "Raw eye" : matched ? `Matched eye, ${alpha}` : `${alpha} eye`;
  if (!row) return `${title}: no figures`;
  const open = num(row.eye_open) ? row.eye_open.toFixed(2) : "unknown";
  if (unreliable(result.values)) return `${title}: open ${open}, levels not trusted (closed eye)`;
  return `${title}: open ${open}, levels ±${fixed(row.outer_hz)} and ±${fixed(row.inner_hz)} Hz`;
}

// The T5 reading rule, word for word.
export function t5Text() {
  return T5_RULE;
}

// The nominal levels' protocol in words: "M17", "DMR", "NXDN48/dPMR".
const protocolName = (values) => {
  if (values.protocol === "m17") return "M17";
  if (values.protocol === "nxdn48") return NXDN48_NAME;
  return String(values.protocol ?? "").toUpperCase();
};

export function vsNominalText(values) {
  const nominal = nominalLevels(values);
  if (!nominal || values.mode === "preamble" || unreliable(values)) return null;
  const name = protocolName(values);
  return `vs ${name} nominal ±${fixed(nominal[0])} / ±${fixed(nominal[1])}: ${signedPct(values.outer_vs_nominal_pct)} / ${signedPct(values.inner_vs_nominal_pct)}`;
}

// The line under the figures when there is no "vs nominal" comparison: no protocol, or levels too unreliable to compare.
export function noNominalText(values) {
  const nominal = nominalLevels(values);
  if (nominal && unreliable(values)) {
    const name = protocolName(values);
    return `Levels unreliable (closed eye), so not compared with ${name} nominal ±${fixed(nominal[0])} / ±${fixed(nominal[1])} Hz.`;
  }
  return "No protocol, so no nominal levels to compare with.";
}

export function carrierText(values) {
  const parts = [];
  if (isDmr(values)) {
    if (num(values.symbol_rate_hz)) parts.push(`symbol clock ${fixed(values.symbol_rate_hz, 3)} Hz (from the SYNC train)`);
    if (num(values.carrier_offset_hz)) parts.push(`carrier ${fixed(values.carrier_offset_hz)} Hz`);
    if (num(values.symbols)) parts.push(`${fixed(values.symbols, 0, true)} symbols${num(values.dmr_bursts) ? ` over ${values.dmr_bursts} bursts` : ""}`);
    if (num(values.analysed_s)) parts.push(`${fixed(values.analysed_s, 1)} s analysed`);
    return parts.join(" · ");
  }
  if (num(values.symbol_rate_hz)) parts.push(`${fixed(values.symbol_rate_hz, 1)} Bd`);
  if (num(values.carrier_offset_hz)) parts.push(`carrier ${fixed(values.carrier_offset_hz)} Hz`);
  if (num(values.symbols)) parts.push(`${fixed(values.symbols)} symbols`);
  if (num(values.analysed_s)) parts.push(`${fixed(values.analysed_s, 1)} s analysed`);
  return parts.join(" · ");
}

// H(f)'s figures. A 2400 Bd result stops at 1.4 kHz, so it has no 2.4 kHz and 3 kHz readings and the line leaves them out.
export function responseText(values) {
  if (unreliable(values)) return "H(f) is not a measurement here: the eye is too closed, so no figures are given from it.";
  const db = (v) => (num(v) ? `${fixed(v, 1)} dB` : "—");
  const parts = [`Gain at 1 kHz: ${fixed(values.h_gain_hz_per_outer_1k)} Hz per outer symbol`, `35 Hz ${db(values.h_db_35hz)}`, `300 Hz ${db(values.h_db_300hz)}`];
  if (values.baud !== 2400) parts.push(`2.4 kHz ${db(values.h_db_2400hz)}`, `3 kHz ${db(values.h_db_3000hz)}`);
  return parts.join(" · ");
}

// The M17 block's lines: `{found, lines, ber, berTitle}`. Plain words, no markup.
export function m17Lines(values) {
  if (!values.m17_sync_found) return { found: false, lines: ["No M17 sync."], ber: null };
  const lines = [];
  const crc = values.m17_lsf_crc_ok === true ? "LSF CRC ok" : values.m17_lsf_crc_ok === false ? "LSF CRC failed" : "no LSF";
  const type = values.m17_type_hex ? ` · type ${values.m17_type_hex}` : "";
  lines.push(`M17 · ${values.m17_src ?? "?"} → ${values.m17_dst ?? "?"} · ${crc}${type}`);
  const kinds = [];
  if (values.m17_lsf_frames) kinds.push(`LSF ${values.m17_lsf_frames}`);
  if (values.m17_stream_frames) kinds.push(`stream ${values.m17_stream_frames}`);
  if (values.m17_packet_frames) kinds.push(`packet ${values.m17_packet_frames}`);
  if (values.m17_eot) kinds.push("EOT");
  const expected = num(values.m17_frames_expected) ? ` · ~${values.m17_frames_expected} elapsed slots including any preamble` : "";
  lines.push(`Frames ${values.m17_frames ?? 0}${expected}${kinds.length ? ` (${kinds.join(", ")})` : ""}`);
  if (num(values.m17_stream_missing)) lines.push(`Missing stream frames confirmed by sequence and timing · ${values.m17_stream_missing}`);
  if (values.m17_lich_src || values.m17_lich_dst) lines.push(`LICH: ${values.m17_lich_src ?? "?"} → ${values.m17_lich_dst ?? "?"}`);
  let ber = null;
  if (num(values.ber_est) && values.ber_bits > 0) {
    const covered = num(values.ber_frames) ? `, ${values.ber_frames} frames` : "";
    ber = `Pre-FEC BER ≈ ${fixed(values.ber_est * 100, 2)} % (${fixed(Math.round(values.ber_est * values.ber_bits), 0, true)} of ${fixed(values.ber_bits, 0, true)} bits${covered}, decoder estimate, a lower bound)`;
  }
  return { found: true, lines, ber };
}

export const BER_TITLE = "Counted from the bits the decoder corrected. Frames it could not decode are left out, so a poor link reads low: compare the frame count with the expected.";

export const DMR_VOICE = "Voice not decoded: DMR voice is AMBE+2, which the workbench does not decode. Set up a decoder: see Voice decoder in the guide.";
export const DMR_BER_TITLE = "Counted from the bits the decoder corrected in the parts the public DMR spec protects: the SYNC, slot type, BPTC payload, EMB and embedded LC. The vocoder's own bits are not counted, and bursts it could not decode are left out, so a poor link reads low: compare the burst count with the expected.";
export const DMR_UNITS_HELP = "Outer and inner are read through DMR's receive filter (α 0.2): an ideal DMR signal reads ±1944 / ±648 Hz. The raw view reads higher because the RRC pulse overshoots between symbols.";
const DMR_EYES_NOTE = "Eyes and levels are measured over the 132 symbols";
const DMR_EYES_LINE = "Eyes and levels are measured over the 132 symbols of each burst; the gaps between bursts are left out. Headline view: RRC α 0.2 (DMR's receive filter).";
const DMR_EYES_LINE_CONTINUOUS = "Eyes and levels are measured over the 132 symbols of each burst. Headline view: RRC α 0.2 (DMR's receive filter).";

// The line above a DMR key-up's eyes. A continuous key-up has no gaps to leave out.
export function dmrEyesLine(values) {
  return values?.dmr_continuous === true ? DMR_EYES_LINE_CONTINUOUS : DMR_EYES_LINE;
}

// "2357910 → TG 9" (group), "2351234 → 2357910" (private) or null.
const dmrIds = (v) => v.dmr_call === "group" ? `${v.dmr_src ?? "?"} → TG ${v.dmr_dst ?? "?"}` : v.dmr_call === "private" ? `${v.dmr_src ?? "?"} → ${v.dmr_dst ?? "?"}` : null;

// The DMR block's lines: `{found, lines, ber, voice}`. Plain words, no markup. `found` is false with no SYNC.
export function dmrLines(values) {
  const v = values ?? {};
  if (!v.dmr_sync_found) return { found: false, lines: ["No DMR sync."], ber: null, voice: null };
  const voiced = (v.dmr_voice_bursts ?? 0) > 0;
  const data = [["CSBK", v.dmr_csbk], ["idle", v.dmr_idle], ["PI header", v.dmr_pi_headers], ["other data", v.dmr_data_other]]
    .filter(([, count]) => count > 0).map(([name, count]) => `${name} ${count}`);
  const ids = dmrIds(v);
  const call = ids ? `${v.dmr_call} call ${ids}` : voiced ? "no call ID read" : `no voice call${data.length ? `: ${data.join(", ")}` : ""}`;
  const lcSent = (v.dmr_lc_headers ?? 0) + (v.dmr_terminators ?? 0) > 0;
  const lc = v.dmr_lc_ok === true ? `LC ${v.dmr_lc_from === "terminator" ? "terminator" : "header"} ok`
    : v.dmr_lc_from === "embedded" ? "from the embedded LC"
    : lcSent ? "LC check failed" : voiced ? "no LC read" : null;
  const head = ["DMR", v.dmr_sync ?? "?", num(v.dmr_colour_code) ? `CC ${v.dmr_colour_code}` : null, call, lc].filter(Boolean).join(" · ");

  const continuous = v.dmr_continuous === true;
  const expected = num(v.dmr_bursts_expected) && v.dmr_bursts_expected > 0 ? ` of ~${v.dmr_bursts_expected}` : "";
  const air = num(v.dmr_on_air_share) && !continuous ? `, ${fixed(v.dmr_on_air_share * 100)} % on air` : "";
  const kinds = [];
  if (v.dmr_lc_headers) kinds.push(`LC header ${v.dmr_lc_headers}`);
  if (voiced) kinds.push(`superframes ${v.dmr_superframes ?? 0}: A–F ${v.dmr_voice_bursts}`, `terminator ${v.dmr_terminators || "none"}`, `CSBK ${v.dmr_csbk ?? 0}`);
  else kinds.push(...(v.dmr_terminators ? [`terminator ${v.dmr_terminators}`] : []), ...data);
  const lines = [head, `Bursts ${v.dmr_bursts ?? 0}${expected} in ${continuous ? 30 : fixed(v.dmr_burst_period_ms ?? 60, 0)} ms frames${air}${kinds.length ? ` (${kinds.join(", ")})` : ""}`];

  // `dmr_embedded_lc_ok` counts complete blocks whose checksum passed AND that carried a group or private call; a block
  // with a talker alias or GPS, or a failed checksum, is not in it. The values hold no IDs of the embedded LC's own, so
  // they are named only when the over's IDs came from it.
  const blocks = v.dmr_embedded_lc_blocks ?? 0;
  if (blocks > 0) {
    const good = v.dmr_embedded_lc_ok ?? 0;
    const own = v.dmr_lc_from === "embedded" && ids ? `${ids} in ` : "";
    lines.push(good > 0 ? `Embedded LC: ${own}${good} of ${blocks} complete blocks carried a call ID (the rest: talker alias, GPS or a failed checksum)` : `Embedded LC: no call ID in any of ${blocks} complete blocks (talker alias and GPS are not read)`);
  }

  let ber = null;
  if (num(v.ber_est) && v.ber_bits > 0) {
    const covered = num(v.ber_frames) ? `, ${v.ber_frames} bursts` : "";
    ber = `FEC BER ≈ ${fixed(v.ber_est * 100, 2)} % (${fixed(Math.round(v.ber_est * v.ber_bits), 0, true)} of ${fixed(v.ber_bits, 0, true)} bits${covered}: sync, slot type, BPTC, EMB, embedded LC; the voice bits are not counted; a lower bound)`;
  }
  return { found: true, lines, ber, voice: voiced && v.voice_decoded === undefined ? DMR_VOICE : null };
}

export const NXDN48_NAME = "NXDN48/dPMR";
export const NXDN48_UNITS_HELP = "The headline uses plain RRC α 0.2. Standard NXDN48 and dPMR need the corrected view for ±1050 / ±350 Hz.";
export const UNITS_HELP = "Outer and inner are read through the M17 receive filter (α 0.5): an ideal M17 signal reads ±2400 / ±800 Hz. The raw view reads higher because the RRC pulse overshoots between symbols.";
export const RAW_WIDER = "The raw eye opens wider than the matched one: this transmitter may shape its symbols for a plain discriminator rather than M17's RRC.";

// Notes not already worded elsewhere in the card: the H(f) caveat sits under H(f) and the preamble sentence is the
// T5 rule.
export function otherNotes(result) {
  const reason = result.values?.decisions_reason;
  const voiced = result.values?.voice_decoded !== undefined;
  const dmr = isDmr(result.values);
  return (result.notes ?? []).filter((note) => !note.startsWith("H(f) is measured") && !note.startsWith("Preamble:") && !(dmr && note.startsWith(DMR_EYES_NOTE)) && note !== reason && !(voiced && voiceNoteKind(note)));
}

export function caveat(result) {
  return (result.notes ?? []).find((note) => note.startsWith("H(f) is measured")) ?? null;
}

// Compare's rows for two summary rows' `eye` (either may be null). Rows appear only for a mode either side has; a
// side without the value reads "—" and gives no difference.
const EYE_ROWS = [
  { key: "eye_outer_hz", from: "outer_hz", mode: "4fsk", levels: true, label: "Outer (matched)", unit: "Hz", digits: 0 },
  { key: "eye_inner_hz", from: "inner_hz", mode: "4fsk", levels: true, label: "Inner (matched)", unit: "Hz", digits: 0 },
  { key: "eye_ratio", from: "ratio", mode: "4fsk", levels: true, label: "Ratio", unit: "", digits: 3 },
  { key: "eye_open", from: "eye_open", mode: "4fsk", label: "Eye opening", unit: "", digits: 2 },
  { key: "eye_snr_db", from: "eye_snr_db", mode: "4fsk", label: "Eye SNR", unit: "dB", digits: 1 },
  { key: "ber_est", from: "ber_est", scale: 100, mode: "4fsk", label: "BER est.", unit: "%", digits: 2 },
  { key: "voice_rms_dbfs", from: "voice_rms_dbfs", mode: "4fsk", optional: true, label: "Voice RMS", unit: "dBFS", digits: 1 },
  { key: "voice_low_share", from: "voice_low_share", scale: 100, mode: "4fsk", optional: true, label: "Under 300 Hz", unit: "%", digits: 0 },
  { key: "c2_energy_median", from: "c2_energy_median", mode: "4fsk", optional: true, label: "C2 energy", unit: "", digits: 0 },
  { key: "preamble_raw_rms_hz", from: "preamble_raw_rms_hz", mode: "preamble", label: "Preamble RMS", unit: "Hz", digits: 0 },
  { key: "preamble_matched_hz", from: "preamble_matched_hz", mode: "preamble", label: "Preamble matched", unit: "Hz", digits: 0 },
];

export function eyeMetrics(eyeA, eyeB) {
  const pick = (eye, row) => {
    const value = eye?.mode === row.mode ? eye[row.from] : null;
    return num(value) ? value * (row.scale ?? 1) : null;
  };
  const rows = EYE_ROWS.filter((row) => eyeA?.mode === row.mode || eyeB?.mode === row.mode);
  // A voice row appears only when one side has a decoded voice reading.
  return rows.filter((row) => !row.optional || num(pick(eyeA, row)) || num(pick(eyeB, row))).map((row) => {
    const a = pick(eyeA, row);
    const b = pick(eyeB, row);
    const doubtful = row.levels && (eyeA?.decisions_reliable === false || eyeB?.decisions_reliable === false);
    return { key: row.key, label: doubtful ? `${row.label} (unreliable)` : row.label, unit: row.unit, digits: row.digits, a, b, delta: a == null || b == null ? null : b - a };
  });
}

// Why the fsk4 gate turned a key-up away: its `skipped` reason, capitalised, for the one line under the lanes.
export function skipText(reason) {
  const text = String(reason ?? "").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

// ---- The decoded M17 voice (the Eye card's Decoded voice row, the badges in the Inspector and the results list) ----

export const REPLACED = "These results were replaced by a newer analysis. Press Show on the \"Results updated\" notice to see them.";

// The three flags as warning badges. They are warnings, never a verdict: amber, not red. `values` is the fsk4
// result's values or a summary row's `eye`.
const VOICE_BADGES = [
  { key: "voice_silent", text: "silent voice", title: "Almost nothing above −55 dBFS in the decoded voice: a muted microphone. A warning, not a verdict." },
  { key: "voice_quiet", text: "quiet voice", title: "The decoded voice is under −36 dBFS: usually low microphone gain, or a limiter held down by something else in the signal. A warning, not a verdict." },
  { key: "voice_bass_heavy", text: "bass-heavy voice", title: "Over 70 % of the decoded voice's energy is under 300 Hz: usually a DC offset, hum or rumble on the microphone signal. A warning, not a verdict." },
];

export function voiceBadges(values) {
  return VOICE_BADGES.filter((badge) => values?.[badge.key] === true);
}

const HINT = /^(Quiet|Mostly bass|With the first LSP|Most of the energy|The encoder's energy|Nothing but silence)/;

// Which voice note a note is: "hint" (what the readings point at), "mp3" (no MP3 and why), "missing" (frames absent),
// or null (any other note, which stays in the card's notes).
export function voiceNoteKind(note) {
  if (note.startsWith("MP3 not made")) return "mp3";
  if (/voice frames were missing/.test(note)) return "missing";
  if (HINT.test(note)) return "hint";
  return null;
}

const NO_MP3 = "No MP3 was made for this voice.";

// The codec the voice line names, from `voice_codec` (bit/s): 2450 is AMBE+2 (DMR, NXDN), 7200 IMBE (P25), the rest
// Codec 2 (M17).
export function codecName(rate) {
  if (rate === 2450) return "AMBE+2";
  if (rate === 7200) return "IMBE";
  return `Codec 2 ${rate}`;
}

// The Decoded voice row as plain data, or null when the result has no voice values (an older fsk4, or a key-up with no
// M17 sync). `decoded` false carries only `reason`. Otherwise `line` is the level line, `hint` and `missing` the
// sentences under it, `wav` and `mp3` say which files exist, and `mp3Why` is the reason the MP3 button is disabled.
export function voiceRow(values, notes = []) {
  if (!values || values.voice_decoded === undefined) return null;
  if (values.voice_decoded !== true) return { decoded: false, reason: values.voice_reason ?? "The voice was not decoded." };
  const byKind = (kind) => notes.find((note) => voiceNoteKind(note) === kind) ?? null;
  const parts = [codecName(values.voice_codec)];
  if (values.voice_silent === true || !num(values.voice_rms_dbfs)) parts.push("no speech above −55 dBFS");
  else parts.push(`${fixed(values.voice_rms_dbfs, 1)} dBFS`);
  if (num(values.voice_low_share) && values.voice_silent !== true) parts.push(`${fixed(values.voice_low_share * 100)} % under 300 Hz`);
  if (num(values.c2_energy_median)) parts.push(`energy ${fixed(values.c2_energy_median, Number.isInteger(values.c2_energy_median) ? 0 : 1)}`);
  const wav = typeof values.voice_file === "string";
  const mp3 = typeof values.voice_mp3_file === "string";
  const missing = values.voice_frames_missing > 0
    ? `${values.voice_frames_missing} of ${values.voice_frames + values.voice_frames_missing} frames missing: silent in the audio.`
    : null;
  return {
    decoded: true, line: parts.join(" · "), seconds: num(values.voice_s) ? values.voice_s : null,
    badges: voiceBadges(values), hint: byKind("hint"), missing, wav,
    mp3, mp3Shown: wav && "voice_mp3_file" in values, mp3Why: mp3 ? null : byKind("mp3") ?? NO_MP3,
  };
}
