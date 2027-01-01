import { decodeModeName } from "./decode-model.js";
import { clipUrl, voiceUrl } from "./results-cache.js";

const ANALOGUE = ["am", "ssb"];
const TIMELINE_MODES = ["dmr", "p25", "nxdn", "dpmr", "m17", "ysf"];
const DIGITAL = [...TIMELINE_MODES, "fsk4", "fsk2", "text5rm", "textk5"];
const PACKETS = { lora: "LoRa", meshtastic: "Meshtastic", meshcore: "MeshCore" };
const SUPPORTED = new Set(["fm", "dtmf", ...ANALOGUE, ...DIGITAL, ...Object.keys(PACKETS)]);

export function builtinResult(results, mode) {
  const result = results?.[mode];
  return result?.status === "ok" && result.source !== "plugin" ? result : null;
}

export function inspectorAudio(results, row, run, rev, n, skipped) {
  const explicit = row.analyse_as?.analyser;
  const stored = row.decode_mode?.mode;
  // Older summaries could say FM while the Inspector played a successful AM/SSB WAV.
  const legacy = (!stored || stored === "fm") && ANALOGUE.find((name) => {
    const result = builtinResult(results, name);
    return result?.auto_mode_match === undefined && result?.values?.voice_file;
  });
  const mode = SUPPORTED.has(explicit) ? explicit : legacy || (SUPPORTED.has(stored) ? stored : "fm");
  const digital = DIGITAL.includes(mode);
  const packet = Object.hasOwn(PACKETS, mode);
  const result = builtinResult(results, mode);
  const value = result?.values ?? {};
  const clipResult = results?.audio;
  const clip = clipResult?.source !== "plugin" && (clipResult?.status == null || clipResult.status === "ok")
    ? clipResult?.values : null;
  const raw = !packet && clip?.clip ? {
    src: clipUrl(run, rev, n), start: clip.start_s ?? row.t0 - 0.2,
    duration: clip.duration_s, label: "FM-demodulated clip",
  } : null;
  const voiceMap = TIMELINE_MODES.includes(mode) ? result?.voice_map : undefined;
  const model = { mode, digital, packet, genericClip: Boolean(raw), available: false, voiceMap };
  if (packet) return { ...model, reason: `${PACKETS[mode]} carries packets.` };
  if (mode === "fm" && value.voice_file && Number.isFinite(value.voice_t0_s)) {
    return {
      ...model, available: true, src: voiceUrl(run, rev, n, "wav", false, "fm"),
      start: value.voice_t0_s, duration: value.voice_seconds, label: "Filtered FM audio",
      detail: { analyser: "fm", timeline: false }, original: raw,
    };
  }
  // The 2-FSK profile decodes frames from the FM discriminator, which is also its listening source.
  if (mode === "fm" || ["fsk2", "text5rm", "textk5", "dtmf"].includes(mode)) {
    return { ...model, ...raw, available: Boolean(raw), reason: raw ? null : "No audio clip for this key-up." };
  }

  if (voiceMap?.transmissions?.length >= 2 && voiceMap.voice_timeline_file
      && Number.isFinite(voiceMap.voice_timeline_t0_s) && Number.isFinite(voiceMap.voice_timeline_s)
      && voiceMap.voice_timeline_s > 0) {
    return {
      ...model, available: true,
      src: voiceUrl(run, rev, n, "wav", false, mode, { timeline: true }),
      start: voiceMap.voice_timeline_t0_s, duration: voiceMap.voice_timeline_s,
      label: `${decodeModeName(mode)} decoded voice`, detail: { analyser: mode, timeline: true },
    };
  }

  // AM/SSB WAVs start after the analysers trim 20 ms from the leading edge.
  const start = value.voice_t0_s ?? (digital ? null : row.t0 + 0.02);
  const duration = value.voice_s ?? value.voice_seconds;
  if (value.voice_file && Number.isFinite(start)) {
    const label = `${decodeModeName(mode)} ${digital ? "decoded voice" : "demodulated audio"}`;
    return {
      ...model, available: true, src: voiceUrl(run, rev, n, "wav", false, mode), start, duration, label,
      detail: { analyser: mode, timeline: false },
    };
  }
  const reason = value.voice_file && digital
    ? "Play the voice in its analyser card. This recording has no capture time for the voice."
    : value.voice_reason || skipped?.[mode] || "No audio is available for this mode.";
  return { ...model, reason, raw };
}

// What the Inspector's audio Expand computes from for the audio playing, or null when nothing is: the FM
// discriminator from the IQ for an original FM clip or the 2-FSK profile, or the selected playback WAV
// (`{analyser, timeline}`) and the capture time that WAV starts at.
export function detailSource(player, activeAudio) {
  if (!activeAudio) return null;
  if (!activeAudio.detail) return { fm: true };
  if (!Number.isFinite(activeAudio.start)) return null;
  return { ...activeAudio.detail, start: activeAudio.start, label: activeAudio.label };
}

// A historical FM clip can use the saved discriminator plot. Voice has its own PCM and clock.
export function playbackPlot(results, player, activeAudio) {
  if (!activeAudio) return null;
  const fromClip = !activeAudio.detail;
  const plots = (mode) => builtinResult(results, mode)?.series ?? [];
  return plots(fromClip ? "audio" : player.mode).find((item) => item.name === "playback audio")
    ?? (fromClip ? plots("spectra").find((item) => item.name === "af") : null);
}

export function decodedVoiceSeconds(player, values) {
  const overs = player.voiceMap?.transmissions;
  if (!(overs?.length >= 2)) return values.voice_s ?? values.voice_seconds;
  return overs.reduce((total, over) => total + over.runs.reduce(
    (seconds, run) => seconds + (run.state === "decoded" ? run.t1_s - run.t0_s : 0), 0,
  ), 0);
}
