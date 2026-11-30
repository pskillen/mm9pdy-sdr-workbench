import htm from "htm";
import { h } from "preact";
import { formatFrequency } from "../format.js";
import { liveKeyups } from "../state.js";
import { useCapture, sampleRate } from "./freerun.js";
import { captureTime } from "./keyup-strip.js";
import { StepsMarkers } from "./markers.js";
import { Analysis, NextButton } from "./step-card.js";

const html = htm.bind(h);

// The settings in force, as one line: "438.800 MHz · gain auto · 240 kS/s".
function settingsLine(run) {
  const dongle = run?.dongle;
  return [run?.frequency_hz != null && formatFrequency(run.frequency_hz),
    dongle && (dongle.gain === "auto" || dongle.gain === 0 ? "gain auto" : `gain ${dongle.gain} dB`),
    dongle?.sample_rate && sampleRate(dongle.sample_rate)].filter(Boolean).join(" · ");
}

// The card of a free run, where the greyed-out form used to be: "Key up when you are ready" while it records, and
// "Run stopped" with the next step after it. `recording` says which; the Run form follows below once it has stopped.
export function FreeRunCard({ phone, recording }) {
  const { bench, benchKey } = useCapture();
  const newest = liveKeyups.value.at(-1);
  const settings = settingsLine(bench);
  const analysis = benchKey && { run: { project: benchKey.split("/")[0], id: benchKey.split("/")[1] } };
  return html`<section class="panel run-panel rstep-panel" aria-label="Free run">
    <h2>Free run</h2>
    <div class="rstep-body">
      ${recording ? html`
        <p class="rstep-text" role="status">Key up when you are ready</p>
        <p class="rstep-hint">${phone ? "Press a marker below when something happens, then Stop."
          : "Watch the FFT on the right. Press a marker when something happens, then Stop."}</p>
        <p class="rstep-reason">${newest
          ? `Key-up #${newest.live_id} heard · ${(newest.t1 - newest.t0).toFixed(2)} s · ${captureTime(newest.t0)}`
          : "No key-up yet"}</p>
        ${settings && html`<p class="rstep-reason">${settings}</p>`}`
      : html`
        <p class="rstep-text" role="status">Run stopped</p>
        ${settings && html`<p class="rstep-reason">${settings}</p>`}
        ${analysis && html`<${Analysis} run=${analysis} />`}
        <div class="rstep-actions"><${NextButton} phone=${phone} analysable=${bench?.bytes > 0} /></div>`}
    </div>
  </section>
  ${phone && recording && html`<${StepsMarkers} />`}`;
}
