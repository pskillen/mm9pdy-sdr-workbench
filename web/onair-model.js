// The ON AIR indicator is a latch with a hold. The detector reports every TDMA burst of a DMR key-up as its own on and
// off (30 ms of carrier, 30 ms of gap), so the raw signal flips about 16 times a second. A rising edge shows at once; a
// falling edge only counts once the carrier has stayed away for HOLD_MS, which is longer than a DMR gap (60 ms) and
// short enough that analogue and M17 key-ups still drop the title promptly.
export const HOLD_MS = 200;
// Wrapped, because a browser's timer functions throw "Illegal invocation" when called as methods of another object.
const BROWSER_TIMERS = { setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout: (id) => clearTimeout(id) };

// `set(value)` publishes the shown state. The returned function takes the raw state; `immediate` skips the hold
// (a new run, a lost connection). `timers` is injectable for tests.
export function holdOnAir(set, hold = HOLD_MS, timers = BROWSER_TIMERS) {
  let pending = null;
  let shown = false;
  const show = (value) => {
    if (value !== shown) {
      shown = value;
      set(value);
    }
  };
  return (on, immediate = false) => {
    if (pending !== null) {
      timers.clearTimeout(pending);
      pending = null;
    }
    if (on || immediate) return show(on);
    pending = timers.setTimeout(() => {
      pending = null;
      show(false);
    }, hold);
  };
}
