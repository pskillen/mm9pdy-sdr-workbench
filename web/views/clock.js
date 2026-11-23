import htm from "htm";
import { h } from "preact";
import { useEffect, useState } from "preact/hooks";

const html = htm.bind(h);

// "00:07" for whole seconds; "00:04.2" with a tenth.
export function mmss(seconds, tenths = false) {
  const value = Math.max(0, seconds);
  const whole = tenths ? Math.floor(value * 10) / 10 : Math.floor(value);
  const minutes = Math.floor(whole / 60);
  const rest = whole - minutes * 60;
  const text = tenths ? rest.toFixed(1).padStart(4, "0") : String(Math.floor(rest)).padStart(2, "0");
  return `${String(minutes).padStart(2, "0")}:${text}`;
}

// A ticking `Date.now()` while `active`, four times a second (ten while tenths are on screen).
export function useNow(active, every = 250) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), every);
    return () => clearInterval(timer);
  }, [active, every]);
  return now;
}

// The one in-card clock. A timer counts down; an action counts up. Both show a bar of the time since the start, from
// 0 to `total` seconds, and an optional target tick at `cue` seconds. Display only.
//
//   mode     "down" (timer) or "up" (action)
//   elapsed  seconds since the start
//   total    the scale of the bar: the timer's seconds, or the action's scale
//   cue      seconds into the scale where the tick sits (optional), with `cueText` as its label
//   note     a line under the number ("started 23:36.0", "running since 00:31.6")
//   label    what an upward clock says it is doing, "running" unless told ("ready", "finished")
export function Clock({ mode, elapsed, total, cue, cueText, note, label }) {
  const down = mode === "down";
  const shown = down ? Math.ceil(Math.max(0, total - elapsed)) : elapsed;
  const fraction = total > 0 ? Math.min(1, Math.max(0, elapsed / total)) : 0;
  const toCue = cue == null ? null : cue - elapsed;
  // The label sits over the tick; in the last 3 s before it a badge counts down to it.
  const cueLabel = cue == null ? null : cueText ?? "cue";
  const soon = toCue != null && toCue > 0 && toCue <= 3 ? `in ${toCue.toFixed(1)} s` : null;
  const ticks = [0, 0.2, 0.4, 0.6, 0.8, 1].map((part) => Math.round(total * part));
  return html`<div class=${"clock clock-" + mode} data-cue-active=${toCue != null && toCue <= 0 && toCue > -1 ? "1" : undefined}>
    <div class="clock-read">
      <time class="clock-number" aria-label=${down ? "Seconds left" : "Seconds running"}>${
        down ? mmss(shown) : mmss(shown, true)}</time>
      <span class="clock-sub">${down ? `left of ${total} s` : (label ?? "running")}${note ? " · " + note : ""}</span>
    </div>
    <div class="clock-scale">
      ${cueLabel && html`<span class=${"clock-cue" + (toCue < 0 ? " done" : "")}
        style=${{ left: Math.min(94, (cue / total) * 100) + "%" }}><span aria-hidden="true">▼</span> ${cueLabel}${
        soon && html` <b class="clock-soon">${soon}</b>`}</span>`}
      <div class="clock-bar" role="presentation">
        <div class="clock-fill" style=${{ width: fraction * 100 + "%" }}></div>
        ${cue != null && html`<div class=${"clock-tick" + (toCue < 0 ? " done" : "")}
          style=${{ left: Math.min(100, (cue / total) * 100) + "%" }}></div>`}
      </div>
      <div class="clock-axis" aria-hidden="true">${ticks.map((tick) => html`<span key=${tick}>${tick} s</span>`)}</div>
    </div>
  </div>`;
}
