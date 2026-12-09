// Pure helpers for the Inspector's detailed spectrogram (views/detail-spectrogram.js): decoding the server's body,
// axis ticks, and the time, frequency and level under a point. The body is the one
// `GET .../keyups/{n}/spectrogram?src=rf|af` returns: `{t0, dt, f0, f1, df, db: [low, high], unit, height, width,
// levels}`, `levels` being base64 of `height` rows (time) of `width` u8 levels (frequency, low to high).

export function decodeLevels(body) {
  const text = atob(body.levels);
  const levels = new Uint8Array(text.length);
  for (let i = 0; i < text.length; i++) levels[i] = text.charCodeAt(i);
  return levels;
}

// Round steps (1, 2 or 5 times a power of ten) giving about `count` ticks across [lo, hi].
export function niceTicks(lo, hi, count = 6) {
  const span = hi - lo;
  if (!(span > 0)) return [lo];
  const rough = span / Math.max(1, count);
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((m) => m * power).find((s) => s >= rough) ?? 10 * power;
  const ticks = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) ticks.push(Math.abs(v) < step * 1e-9 ? 0 : v);
  return ticks;
}

const minus = (text) => text.replace("-", "−");

// "−2.5 kHz", "+800 Hz", "0 Hz": Hz below 1 kHz, kHz above; `signed` adds "+" (RF, around the channel centre).
export function formatHz(hz, { signed = false, digits } = {}) {
  const sign = signed && hz > 0 ? "+" : "";
  if (Math.abs(hz) >= 1000) {
    const kHz = hz / 1000;
    return minus(sign + (digits == null ? String(Number(kHz.toPrecision(4))) : kHz.toFixed(digits))) + " kHz";
  }
  return minus(sign + (digits == null ? String(Math.round(hz)) : hz.toFixed(digits))) + " Hz";
}

// The row, column and level under a point in the plot, as fractions across (time) and up (frequency), or null.
export function cellAt(body, levels, across, up) {
  if (!(across >= 0 && across <= 1 && up >= 0 && up <= 1)) return null;
  const row = Math.min(body.height - 1, Math.floor(across * body.height));
  const column = Math.min(body.width - 1, Math.floor(up * body.width));
  const level = levels[row * body.width + column];
  const [low, high] = body.db;
  return {
    t: body.t0 + row * body.dt,
    f: body.f0 + column * body.df,
    db: low + (level / 255) * (high - low),
    clipped: level === 0, // at or below the colour scale's floor (its 5th percentile)
  };
}

// "+0.82 s · +1 234.5 Hz · −38.2 dBFS", time from the key-up's start.
export function readout(cell, body, origin) {
  if (!cell) return "";
  const t = cell.t - origin;
  const time = minus(`${t >= 0 ? "+" : ""}${t.toFixed(3)} s`);
  const freq = minus(`${body.src === "rf" && cell.f > 0 ? "+" : ""}${cell.f.toFixed(1)} Hz`);
  const level = minus(`${cell.clipped ? "≤ " : ""}${cell.db.toFixed(1)} ${body.unit}`);
  return `${time} · ${freq} · ${level}`;
}
