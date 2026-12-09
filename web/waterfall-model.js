// Pure helpers for the Waterfall explorer (views/waterfall-page.js, plots/waterfall-view.js): the page address, the
// FFT size the server picks, the window a key-up opens on, decoding and reading the body of
// `GET api/runs/{project}/{run}/waterfall`, the colour scale and its lock, and the text under the picture.
//
// Times are file seconds (the clock key-up `t0`/`t1` use); frequencies are Hz from the channel. The body is
// `{t0, t1, dt, f0, f1, col_hz, nfft, bin_hz, frames_per_row, rows, cols, row, gap_rows, carrier_dbfs, carrier_hz,
// levels, notes, rate, offset_hz, channel_hz, span, cuts, ...}`; `levels` is base64 of `rows` x `cols` u8 values,
// time first, frequency low to high, each `round(-2 x dBFS)`: 0 is 0 dBFS and 255 is -127.5 dBFS or less.

export const NFFT_MIN = 256;
export const NFFT_MAX = 65536;
export const NFFTS = Array.from({ length: 9 }, (_, i) => NFFT_MIN * 2 ** i);
export const LOCK_KEY = "sdr-workbench.waterfall.lock";
const KEYUP_LEAD_S = 3;
const KEYUP_TAIL_S = 0.5;
const KEYUP_BAND_HZ = 35_000;

const minus = (text) => text.replace(/-/g, "−");
const round = (value, step) => Math.round(value / step) * step;

// The smallest power of two whose bins are no wider than a column: the server's own rule, so the page can say
// what "Auto" will give before it asks.
export function autoNfft(rate, f0, f1, cols) {
  let nfft = NFFT_MIN;
  while (nfft < NFFT_MAX && rate / nfft > (f1 - f0) / cols) nfft *= 2;
  return nfft;
}

// ---- The address: #/waterfall?run=<project>/<id>&rev=&k=&t0=&t1=&f0=&f1=&nfft=&row=&scale=<lo>,<hi>&lock=1&flip=1

const number = (value) => {
  if (value == null || value === "") return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
};

export function parseAddress(query) {
  const scale = (query.get("scale") ?? "").split(",").map(number);
  const nfft = number(query.get("nfft"));
  const run = query.get("run") ?? "";
  const [project, id] = run.split("/");
  const rev = number(query.get("rev"));
  const k = number(query.get("k"));
  return {
    run: project && id ? `${project}/${id}` : null,
    project: project && id ? project : null,
    id: project && id ? id : null,
    rev: rev != null && rev >= 1 ? Math.trunc(rev) : null,
    k: k != null && k >= 1 ? Math.trunc(k) : null,
    t0: number(query.get("t0")),
    t1: number(query.get("t1")),
    f0: number(query.get("f0")),
    f1: number(query.get("f1")),
    nfft: NFFTS.includes(nfft) ? nfft : null, // null: Auto
    row: query.get("row") === "max" ? "max" : "mean",
    scale: scale.length === 2 && scale.every((v) => v != null) && scale[0] < scale[1] ? { lo: scale[0], hi: scale[1] } : null,
    lock: query.get("lock") === "1",
    flip: query.get("flip") === "1",
  };
}

// Times to 1 ms and frequencies to 1 Hz, so the same view asks for the same URL and the cache hits.
export function buildAddress(state) {
  const parts = [`run=${state.run}`];
  const add = (name, value) => value != null && parts.push(`${name}=${value}`);
  add("rev", state.rev);
  add("k", state.k);
  if (state.t0 != null) add("t0", round(state.t0, 0.001).toFixed(3).replace(/\.?0+$/, ""));
  if (state.t1 != null) add("t1", round(state.t1, 0.001).toFixed(3).replace(/\.?0+$/, ""));
  if (state.f0 != null) add("f0", Math.round(state.f0));
  if (state.f1 != null) add("f1", Math.round(state.f1));
  add("nfft", state.nfft);
  if (state.row === "max") parts.push("row=max");
  if (state.scale) parts.push(`scale=${state.scale.lo},${state.scale.hi}`);
  if (state.lock) parts.push("lock=1");
  if (state.flip) parts.push("flip=1");
  return `#/waterfall?${parts.join("&")}`;
}

// The server's request for a view: file seconds and Hz from the channel, rounded as the address is.
export function requestPath(run, view, { rows, cols, nfft, row }) {
  const q = new URLSearchParams({
    t0: String(round(view.t0, 0.001).toFixed(3)),
    t1: String(round(view.t1, 0.001).toFixed(3)),
    f0: String(Math.round(view.f0)),
    f1: String(Math.round(view.f1)),
    rows: String(rows),
    cols: String(cols),
    nfft: nfft == null ? "auto" : String(nfft),
    row,
  });
  return `api/runs/${run}/waterfall?${q}`;
}

// ---- Key-ups

// From three seconds before the key-up (but not into the previous key-up) to half a second after it.
export function keyupWindow(keyups, n, duration) {
  const sorted = [...keyups].sort((a, b) => a.t0 - b.t0);
  const index = sorted.findIndex((row) => row.n === n);
  if (index < 0) return null;
  const row = sorted[index];
  const previous = index > 0 ? sorted[index - 1].t1 : 0;
  return { t0: Math.max(row.t0 - KEYUP_LEAD_S, previous, 0), t1: Math.min(row.t1 + KEYUP_TAIL_S, duration) };
}

// The key-up window and the band round the channel the Key-up + gap preset shows.
export function keyupView(keyups, n, duration) {
  const window = keyupWindow(keyups, n, duration);
  return window && { ...window, f0: -KEYUP_BAND_HZ, f1: KEYUP_BAND_HZ };
}

export function keyupAt(keyups, t) {
  return keyups.find((row) => t >= row.t0 && t <= row.t1) ?? null;
}

// The key-up `step` places after (or before) the one at `n`, or null at the ends.
export function neighbour(keyups, n, step) {
  const sorted = [...keyups].sort((a, b) => a.t0 - b.t0);
  const index = sorted.findIndex((row) => row.n === n);
  return sorted[index + step]?.n ?? null;
}

// ---- Levels

export function decodeLevels(body) {
  const text = atob(body.levels);
  const levels = new Uint8Array(text.length);
  for (let i = 0; i < text.length; i++) levels[i] = text.charCodeAt(i);
  return levels;
}

export const dbfs = (level) => -level / 2;

// The colour scale of a picture: its 5th percentile to its maximum, in dBFS, leaving out the rows that fall in a
// recorder gap (their levels are the floor).
export function autoScale(levels, body) {
  const skip = new Set(body.gap_rows ?? []);
  const counts = new Float64Array(256);
  let total = 0;
  for (let r = 0; r < body.rows; r++) {
    if (skip.has(r)) continue;
    for (let c = 0; c < body.cols; c++) counts[levels[r * body.cols + c]]++;
    total += body.cols;
  }
  if (!total) return { lo: -100, hi: -20 };
  // Levels count down in dB: the 5th percentile in dB is the 95th in level.
  let seen = 0;
  let low = 255;
  for (let v = 0; v < 256; v++) {
    seen += counts[v];
    if (seen >= total * 0.05) {
      low = v;
      break;
    }
  }
  let floor = 255;
  seen = 0;
  for (let v = 255; v >= 0; v--) {
    seen += counts[v];
    if (seen >= total * 0.05) {
      floor = v;
      break;
    }
  }
  const hi = dbfs(low);
  return { lo: Math.min(dbfs(floor), hi - 1), hi };
}

// The 256-entry colour index of every level on a scale: below `lo` is 0, above `hi` is 255.
export function lookup(scale) {
  const span = Math.max(scale.hi - scale.lo, 0.5);
  const table = new Uint8Array(256);
  for (let level = 0; level < 256; level++) {
    table[level] = Math.max(0, Math.min(255, Math.round(((dbfs(level) - scale.lo) / span) * 255)));
  }
  return table;
}

export function lockLabel(scale, binHz) {
  const bin = binHz >= 100 ? binHz.toFixed(0) : binHz.toFixed(1);
  return minus(`${Math.round(scale.lo)} to ${Math.round(scale.hi)} dBFS per ${bin} Hz bin`);
}

export function loadLock(storage) {
  try {
    const found = JSON.parse(storage.getItem(LOCK_KEY));
    if (found && Number.isFinite(found.lo) && Number.isFinite(found.hi) && found.lo < found.hi && NFFTS.includes(found.nfft)) {
      return { lo: found.lo, hi: found.hi, nfft: found.nfft };
    }
  } catch {
    // Nothing saved, or not readable.
  }
  return null;
}

export function saveLock(storage, lock) {
  try {
    if (lock) storage.setItem(LOCK_KEY, JSON.stringify({ lo: lock.lo, hi: lock.hi, nfft: lock.nfft }));
    else storage.removeItem(LOCK_KEY);
  } catch {
    // Storage refused: the lock still holds for this page.
  }
}

// ---- Reading a picture

// The cell under file time `t` and frequency `f` (Hz from the channel), or null outside the picture.
export function cellAt(body, levels, t, f) {
  const row = Math.floor((t - body.t0) / body.dt);
  const col = Math.floor((f - body.f0) / body.col_hz);
  if (!(row >= 0 && row < body.rows && col >= 0 && col < body.cols)) return null;
  const level = levels[row * body.cols + col];
  const carrier = body.carrier_dbfs[row];
  return {
    row,
    col,
    t,
    f: body.f0 + (col + 0.5) * body.col_hz,
    dbfs: dbfs(level),
    floor: level === 255,
    carrier,
    dbc: carrier == null ? null : dbfs(level) - carrier,
    gap: body.gap_rows.includes(row),
  };
}

const sign = (value) => (value < 0 ? "−" : "+");

// "+17.42 kHz", "−850.0 Hz".
export function formatOffset(hz) {
  const abs = Math.abs(hz);
  return abs >= 1000 ? `${sign(hz)}${(abs / 1000).toFixed(2)} kHz` : `${sign(hz)}${abs.toFixed(1)} Hz`;
}

// 433417838 -> "433.417 838 MHz".
export function formatMhz(hz) {
  const [whole, fraction] = (hz / 1e6).toFixed(6).split(".");
  return `${whole}.${fraction.slice(0, 3)} ${fraction.slice(3)} MHz`;
}

// The frequency a key-up's carrier sits at, in Hz from the channel, or null when it was not measured.
export const carrierOffset = (keyup) => (Number.isFinite(keyup?.values?.offset_hz) ? keyup.values.offset_hz : null);

// "+4.21 s from key-up 8 start · +17.42 kHz from carrier (433.417 838 MHz) · −71.5 dBFS · −49.8 dBc". Outside a
// key-up the time is plain and the frequency is from the channel; where the row has no carrier it says so.
export function readout(cell, body, keyups) {
  if (!cell) return "";
  const keyup = keyupAt(keyups, cell.t);
  const time = keyup
    ? `${sign(cell.t - keyup.t0)}${Math.abs(cell.t - keyup.t0).toFixed(2)} s from key-up ${keyup.n} start`
    : `${cell.t.toFixed(2)} s`;
  const origin = carrierOffset(keyup);
  const where = origin == null ? "from channel" : "from carrier";
  const freq = `${formatOffset(cell.f - (origin ?? 0))} ${where}${body.channel_hz == null ? "" : ` (${formatMhz(body.channel_hz + cell.f)})`}`;
  const level = `${minus(`${cell.floor ? "≤ " : ""}${cell.dbfs.toFixed(1)}`)} dBFS`;
  const ratio = cell.gap ? "recorder gap" : cell.dbc == null ? "no carrier" : `${minus(cell.dbc.toFixed(1))} dBc`;
  return [time, freq, level, ratio].join(" · ");
}

// "4096-point FFT, 58.6 Hz bins, 4 frames averaged per row (17 ms)" and the server's own notes after it.
export function noteText(body) {
  const frames = body.frames_per_row;
  const how = body.row === "max" ? `${frames} frame${frames === 1 ? "" : "s"}, peak, per row` : `${frames} frame${frames === 1 ? "" : "s"} ${frames === 1 ? "" : "averaged "}per row`;
  const ms = (body.nfft / body.rate) * 1000;
  const bin = body.bin_hz >= 100 ? body.bin_hz.toFixed(0) : body.bin_hz.toFixed(1);
  return [`${body.nfft}-point FFT, ${bin} Hz bins, ${how} (${ms < 10 ? ms.toFixed(1) : ms.toFixed(0)} ms)`, ...body.notes].join(". ").replace(/\.\./g, ".");
}

// The mean (power) and the maximum of each column over rows `r0` to `r1`, in dBFS, leaving out the gap rows.
export function spectrumStrip(body, levels, r0, r1) {
  const first = Math.max(0, Math.floor(r0));
  const last = Math.min(body.rows, Math.ceil(r1));
  const skip = new Set(body.gap_rows);
  const power = new Float64Array(body.cols);
  const peak = new Float64Array(body.cols).fill(-200);
  let used = 0;
  for (let r = first; r < last; r++) {
    if (skip.has(r)) continue;
    used++;
    for (let c = 0; c < body.cols; c++) {
      const db = dbfs(levels[r * body.cols + c]);
      power[c] += 10 ** (db / 10);
      if (db > peak[c]) peak[c] = db;
    }
  }
  if (!used) return null;
  return { mean: Float64Array.from(power, (p) => 10 * Math.log10(p / used)), max: peak };
}

// The median carrier level of the rows on screen (for the strip's dBc scale), or null when none has a carrier.
export function medianCarrier(body, r0, r1) {
  const found = body.carrier_dbfs.slice(Math.max(0, Math.floor(r0)), Math.min(body.rows, Math.ceil(r1))).filter((v) => v != null).sort((a, b) => a - b);
  return found.length ? found[Math.floor(found.length / 2)] : null;
}
