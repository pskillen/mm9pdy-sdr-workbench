// Display damping for the live level numbers. A DMR handset sends 30 ms of carrier and 30 ms of gap, and the live feed
// has a row every 20 ms, so the raw SNR reads 35, 36, 0, 35, 36, 0 dB. Shown raw, the readouts and the meter flicker
// over the whole range about 18 times a second.
//
// The shown value is the highest raw reading of the last HOLD_MS, or the previous shown value eased down at
// FALL_DB_PER_S, whichever is higher. So a rise shows at once, a gap shorter than the hold is never seen, and when
// the signal ends the number holds, then falls in a straight line until it meets the raw reading.
//
// HOLD_MS spans five DMR cycles, so it also covers a phone's thinned feed and a late row. At FALL_DB_PER_S a 35 dB
// signal reads idle about 0.9 s after its last burst and a 55 dB one after about 1.2 s.
//
// Display only. The page's signals, the plots, the run peak and everything the server stores keep the raw readings.
export const HOLD_MS = 300;
export const FALL_DB_PER_S = 60;

// `update(value, now, stamp)` takes a raw reading and the time in ms and returns what to show. It works on elapsed
// time, never on the number of calls. A call whose `stamp` equals the last one's (a re-render with no new reading)
// only moves time on. A null reading shows as null and clears the history, as `reset()` does.
// `fallDbPerS: Infinity` steps down when the hold ends (prefers-reduced-motion).
export function steady({ holdMs = HOLD_MS, fallDbPerS = FALL_DB_PER_S } = {}) {
  let recent = []; // [time, value] of the last holdMs, newest last
  let shown = null;
  let last = 0;
  let lastStamp;
  const reset = () => {
    recent = [];
    shown = null;
    lastStamp = undefined;
  };
  function update(value, now, stamp) {
    if (value == null || Number.isNaN(value)) {
      reset();
      return null;
    }
    if (stamp === undefined || stamp !== lastStamp || !recent.length) recent.push([now, value]);
    lastStamp = stamp;
    while (recent.length > 1 && recent[0][0] < now - holdMs) recent.shift();
    let held = value;
    for (const [at, reading] of recent) if (at >= now - holdMs && reading > held) held = reading;
    // No time passed (two renders in one clock tick) is no fall: Infinity * 0 would be NaN.
    const elapsed = now - last;
    const eased = shown == null ? -Infinity : elapsed > 0 ? shown - (fallDbPerS * elapsed) / 1000 : shown;
    shown = Math.max(held, eased);
    last = now;
    return shown;
  }
  return { update, reset };
}
