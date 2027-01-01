import { fixed, unreliable } from "./eye-model.js";

export const YSF_MODE = {
  id: "ysf",
  name: "YSF",
  voiceAnalyser: "ysf",
  views: [
    { name: "raw", title: "Raw", short: "Raw" },
    { name: "ysf", title: "RRC α 0.2 (matched)", short: "RRC α 0.2" },
  ],
  matched: "ysf",
  matchedTitle: "YSF root-raised cosine filter",
  valuesLabel: "ysf values",
  berTitle: "Compared with sync and the re-encoded FICH on checked frames only. Missing frames and payload bits are excluded.",
  histogramLabel: "YSF symbol histogram, matched view",
};

const join = (fields) => fields.filter(Boolean).join(" · ");

export function ysfRowText(v) {
  return join(["YSF", v.ysf_mode, v.ysf_dg_id != null && `DG-ID ${v.ysf_dg_id}`,
    v.ysf_src && `from ${v.ysf_src}`, v.ysf_dst && `to ${v.ysf_dst}`]);
}

export function ysfLines(v) {
  const lines = [ysfRowText(v)];
  const route = join([v.ysf_call, v.ysf_uplink && `uplink ${v.ysf_uplink}`, v.ysf_downlink && `downlink ${v.ysf_downlink}`]);
  if (route) lines.push(route);
  const checked = v.ysf_csd_ok + v.ysf_csd_failed;
  lines.push(join([`Frames ${v.ysf_frames} of ${v.ysf_frames_expected}`, `headers ${v.ysf_headers}`,
    `communication ${v.ysf_communications}`, `terminators ${v.ysf_terminators}`,
    checked && `callsign blocks ${v.ysf_csd_ok}/${checked} passed`]));
  if (Number.isFinite(v.outer_hz)) {
    const actual = unreliable(v) ? "closed eye, levels unreliable" : `outer ±${fixed(v.outer_hz)} Hz, inner ±${fixed(v.inner_hz)} Hz`;
    lines.push(join([v.ysf_narrow ? "Narrow C4FM" : "Wide C4FM", actual, `nominal ±${v.nominal_outer_hz} / ±${v.nominal_inner_hz} Hz`]));
  }
  const ber = v.ber_bits > 0 ? `Signalling BER ≈ ${fixed(v.ber_est * 100, 2)} % (${v.ber_errors} of ${v.ber_bits} sync and FICH bits)` : null;
  const voice = v.ysf_voice_frames && v.voice_decoded === undefined
    ? `Set up the ${v.ysf_decoder_mode === "p25" ? "P25" : "DMR"} voice decoder to hear these ${v.ysf_voice_frames} voice frames.`
    : null;
  return { lines, ber, voice };
}

export function frameLabel(f) {
  const kind = ["Header", "Communication", "Terminator", "Test"][f.fi];
  const data = ["V/D 1", "Data FR", "V/D 2", "Voice FR"][f.dt];
  return join([`${fixed(f.t0_s, 3)} s`, kind, data, `DG-ID ${f.dg_id}`, f.fi === 1 && `FN ${f.fn}/${f.ft}`,
    f.src && `from ${f.src}`, f.dst && `to ${f.dst}`, f.uplink && `uplink ${f.uplink}`, f.downlink && `downlink ${f.downlink}`,
    f.csd_failed && "callsign CRC failed", !f.complete && "cut short"]);
}
