import { ysfRowText } from "./ysf-model.js";
import { dpmrRowText } from "./dpmr-model.js";
import { dmrText, m17Text } from "./eye-model.js";
import { nxdnRowText } from "./nxdn-model.js";

// Matches TONE_SHARE in analysis/builtins/fm.py.
const FM_TONE_SHARE = 0.8;

export function fmSquelch(v) {
  if (v?.dcs_code) {
    const code = v.dcs_code + (v.dcs_inverted ? "I" : "N");
    return v.dcs_alias ? `DCS ${code} / ${v.dcs_alias}I` : `DCS ${code}`;
  }
  if (Number.isFinite(v?.ctcss_hz)) return `CTCSS ${v.ctcss_hz.toFixed(1)} Hz`;
  if (Number.isFinite(v?.ctcss_measured_hz)) return `Tone ${v.ctcss_measured_hz} Hz`;
  return null;
}

export function decodeModeName(mode) {
  return { dpmr: "dPMR", meshtastic: "Meshtastic", meshcore: "MeshCore", text5rm: "5RM", textk5: "K5" }[mode] ?? mode.toUpperCase();
}

export function noFrameSync(result) {
  return (result.status ?? "ok") === "ok" && ["m17", "dmr", "nxdn", "dpmr", "p25", "ysf", "lora", "meshtastic", "meshcore", "text5rm", "textk5"].includes(result.name) && result.values?.sync === false;
}

export function decodeText(decode) {
  if (!decode?.sync_found) return "no sync";
  const parts = [`FSK ${decode.bit_rate_nominal ?? "?"}`, `CRC ${decode.crc_ok ? "ok" : "fail"}`];
  if (decode.crc_ok && decode.seq != null) parts.push(`seq ${decode.seq}`);
  return parts.join(" · ");
}

export function decodeOrEyeText(decode, eye) {
  if (!decode?.sync_found) {
    const other = m17Text(eye) ?? dmrText(eye);
    if (other) return other;
  }
  return decodeText(decode);
}

// Shared by the list and Compare. Only include call evidence that was actually read.
export function rowDecodeText(row) {
  const selected = row.decode_mode;
  if (!selected) return decodeOrEyeText(row.decode, row.eye);
  const { mode, values: v = {} } = selected;
  if (selected.sync === false) return `${decodeModeName(mode)} · no frame sync`;
  if (mode === "dtmf") return /^[0-9A-D*#]+$/.test(v.dtmf_digits ?? "") && v.dtmf_count === v.dtmf_digits.length ? `DTMF ${v.dtmf_digits}` : "—";
  if (mode === "text5rm") {
    const hex = (n) => `0x${Number(n).toString(16).toUpperCase().padStart(2, "0")}`;
    if (v.text5rm_format === "aes") return ["AES TEXT", "encrypted", v.text5rm_sender != null ? `${hex(v.text5rm_sender)} part ${v.text5rm_part + 1} of ${v.text5rm_parts}` : null].filter(Boolean).join(" · ");
    const parts = ["5RM"];
    if (v.text5rm_ok === false) parts.push((v.text5rm_check || "check").replace(" (", " fail ("));
    else {
      if (v.text5rm_weak) parts.push("weak");
      if (v.text5rm_kind === "reply") parts.push(`reply to ${hex(v.text5rm_reply_to_sender ?? v.text5rm_reply_to?.sender)} #${v.text5rm_reply_to_number ?? v.text5rm_reply_to?.number}`);
      else if (v.text5rm_sender != null) parts.push(`${hex(v.text5rm_sender)} #${v.text5rm_number}`);
      if (v.text5rm_text != null) parts.push(`"${String(v.text5rm_text).slice(0, 24)}"`);
    }
    return parts.join(" · ");
  }
  if (mode === "textk5") {
    const parts = ["K5"];
    if (v.textk5_text != null) parts.push(`"${String(v.textk5_text).slice(0, 24)}"`);
    parts.push(v.textk5_ok ? "CRC ok" : "CRC fail");
    return parts.join(" · ");
  }
  if (mode === "fsk2") return decodeText(v);
  if (mode === "m17") return m17Text(v) ?? "M17";
  if (mode === "dmr") return dmrText(v) ?? "DMR";
  if (mode === "nxdn") return nxdnRowText(v);
  if (mode === "dpmr") return dpmrRowText(v);
  if (mode === "ysf") return ysfRowText(v);
  if (mode === "p25") {
    const parts = ["P25"];
    if (v.p25_nac != null) parts.push(`NAC 0x${v.p25_nac.toString(16).toUpperCase().padStart(3, "0")}`);
    if (v.p25_call) {
      parts.push(`${v.p25_call} call ${v.p25_call === "group" ? `TG ${v.p25_tgid ?? "?"}` : `unit ${v.p25_dst ?? "?"}`} from ${v.p25_src ?? "?"}`);
      parts.push(v.p25_lc_ok === false ? "LC check failed" : v.p25_lc_ok === true ? "LC ok" : "LC unchecked");
    }
    return parts.join(" · ");
  }
  if (mode === "meshtastic") {
    const parts = ["Meshtastic"];
    if (v.meshtastic_from && v.meshtastic_to) parts.push(`${v.meshtastic_from} → ${v.meshtastic_to}`);
    if (v.meshtastic_port) parts.push(v.meshtastic_port.replace(/_MESSAGE_APP$|_APP$/, ""));
    return parts.join(" · ");
  }
  if (mode === "meshcore") {
    return ["MeshCore", v.meshcore_payload, v.meshcore_advert_name].filter(Boolean).join(" · ");
  }
  if (mode === "lora") {
    const parts = [v.lora_sf != null ? `LoRa SF${v.lora_sf}` : "LoRa"];
    if (v.lora_bw_hz != null) parts.push(`${v.lora_bw_hz / 1000} kHz`);
    parts.push(v.lora_crc_ok === true ? "CRC ok" : v.lora_crc_ok === false ? "CRC failed" : "cut off");
    if (v.lora_frames > 1) parts.push(`${v.lora_frames} frames`);
    return parts.join(" · ");
  }
  if (mode === "fm") {
    const label = v.tone_share >= FM_TONE_SHARE ? "FM tone" : "FM voice";
    const squelch = fmSquelch(v);
    return squelch ? `${label} · ${squelch}` : label;
  }
  if (mode === "ssb") return v.sideband ? String(v.sideband).toUpperCase() : "SSB";
  return decodeModeName(mode);
}
