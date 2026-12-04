// Playback seeks within one WAV. All intervals and decisions use capture seconds.
export function playbackWindow(over, media) {
  if (!media || !over.runs.some(({ state }) => state === "decoded")) return null;
  const start = Math.max(over.t0_s, media.start);
  const end = Math.min(over.t1_s, media.start + (media.duration ?? Infinity));
  const hasVoice = over.runs.some((run) => run.state === "decoded" && run.t0_s < end && run.t1_s > start);
  return hasVoice && end > start ? { start, end } : null;
}

export function captureToMedia(at, start, duration) {
  return Math.min(Math.max(at - start, 0), duration);
}

export function playbackPosition(at, windows, selected = null) {
  if (selected) return { at: Math.min(Math.max(at, selected.start), selected.end), stop: at >= selected.end };
  if (!windows.length) return { at, stop: false };
  const next = windows.find(({ end }) => end > at);
  return next ? { at: Math.max(at, next.start), stop: false } : { at: windows.at(-1).end, stop: true };
}

export function seekPosition(at, windows, backwards = false) {
  const target = playbackPosition(at, windows);
  if (!backwards || target.at <= at) return target;
  const previous = windows.findLast(({ start }) => start <= at);
  // An interval ends just before the gap, so seek inside it.
  return previous ? { at: Math.max(previous.start, previous.end - 0.01), stop: false } : target;
}

export function spectrumModel(series, coverage) {
  const { t0, dt, f0, f1, rows, db: [lo, hi] } = series;
  const bins = rows[0]?.length ?? 0;
  const x = Array.from({ length: bins }, (_, i) => f0 + i * (f1 - f0) / Math.max(1, bins - 1));
  const unpack = (byte) => lo + (hi - lo) * byte / 255;
  const covered = (t) => coverage.some(({ t0_s, t1_s }) => t >= t0_s && t < t1_s);
  const sum = new Float64Array(bins);
  let count = 0;
  rows.forEach((row, i) => {
    if (!covered(t0 + i * dt)) return;
    row.forEach((byte, j) => { sum[j] += 10 ** (unpack(byte) / 10); });
    count++;
  });
  return {
    x,
    average: count ? Array.from(sum, (power) => 10 * Math.log10(power / count)) : null,
    rowAt(t) {
      if (t == null || !covered(t)) return -1;
      const i = Math.round((t - t0) / dt);
      return i >= 0 && i < rows.length && covered(t0 + i * dt) ? i : -1;
    },
    row: (i) => rows[i].map(unpack),
  };
}
