// Helpers for long series. Never spread a series into a function call: above about 125k elements that overflows
// the stack, and a long capture has that many 20 ms steps.

// The largest value (nulls ignored), or `floor` when nothing is larger.
export function maxOf(values, floor = -Infinity) {
  let top = floor;
  for (const v of values) if (v != null && v > top) top = v;
  return top;
}

// The largest value in each of `columns` equal slices of a series laid across them, null where a slice holds no
// value. A long series is drawn with one bar per pixel column instead of one per sample.
export function columnMaxima(values, columns) {
  const out = new Array(columns).fill(null);
  if (!values.length || columns < 1) return out;
  for (let i = 0; i < values.length; i++) {
    const v = values[i];
    if (v == null) continue;
    const c = Math.min(columns - 1, Math.floor((i / values.length) * columns));
    if (out[c] == null || v > out[c]) out[c] = v;
  }
  return out;
}
