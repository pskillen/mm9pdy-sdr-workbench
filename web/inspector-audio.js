import { clipUrl, voiceUrl } from "./results-cache.js";

// AM and SSB WAVs start after the analysers trim 20 ms from the key-up's leading edge.
export function inspectorAudio(results, row, run, rev, n) {
  const mode = ["am", "ssb"].find((name) => results?.[name]?.status === "ok" && results[name].values?.voice_file);
  const genericClip = Boolean(results?.audio?.values?.clip);
  return {
    mode,
    genericClip,
    available: Boolean(mode || genericClip),
    start: mode ? row.t0 + 0.02 : (results?.audio?.values?.start_s ?? row.t0 - 0.2),
    src: mode ? voiceUrl(run, rev, n, "wav", false, mode) : clipUrl(run, rev, n),
  };
}
