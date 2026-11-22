import htm from "htm";
import { h } from "preact";
import { useEffect, useRef } from "preact/hooks";
import { effect } from "@preact/signals";
import { spectrum } from "../plots/spectrum.js";
import { waterfall } from "../plots/waterfall.js";
import { liveKeyups, liveRun, serverState, waterfallFrames } from "../state.js";
import { useCapture } from "./freerun.js";
import { KeyupStrip } from "./keyup-strip.js";
import { Markers } from "./markers.js";

const html = htm.bind(h);
const EMPTY_MARKERS = [];

function usePlot(makePlot, interval) {
  const ref = useRef(null);
  useEffect(() => {
    const draw = makePlot(ref.current, interval);
    const theme = matchMedia("(prefers-color-scheme: dark)");
    let paint = 0;
    let themeChanged = true;
    function schedule() {
      if (paint) return;
      paint = requestAnimationFrame(() => {
        paint = 0;
        draw(waterfallFrames.peek(), liveKeyups.peek(), liveRun.peek(), themeChanged);
        themeChanged = false;
      });
    }
    const unsubscribe = effect(() => {
      waterfallFrames.value;
      liveKeyups.value;
      liveRun.value;
      schedule();
    });
    const changeTheme = () => {
      themeChanged = true;
      schedule();
    };
    theme.addEventListener("change", changeTheme);
    return () => {
      unsubscribe();
      cancelAnimationFrame(paint);
      theme.removeEventListener("change", changeTheme);
    };
  }, [makePlot, interval]);
  return ref;
}

export function WaterfallStrip() {
  const ref = usePlot(waterfall, 0.04);
  return html`<canvas class="band-waterfall" ref=${ref} width="143" height="42" role="img"
    aria-label="Live RF waterfall preview, newest at top"></canvas>`;
}

function SignalPlots({ phone, live }) {
  const fft = usePlot(spectrum);
  const ref = usePlot(waterfall, phone ? 0.04 : 0.02);
  const frequency = (hz) => Math.round(hz / 1000).toString().replace("-", "−");
  return html`<div class="signal-plots">
    <div class="spectrum-chart">
      <canvas ref=${fft} width="560" height="84" role="img" aria-label="FFT spectrum with decaying peak hold"></canvas>
      <span>FFT · dashed peak</span>
    </div>
    <div class="waterfall-chart">
      <canvas ref=${ref} width="143" height=${phone ? 150 : 300} role="img"
        aria-label="Live RF waterfall, newest at top"></canvas>
      <span>Newest at top</span>
    </div>
    <div class="frequency-axis">
      <span>${frequency(live?.f0 ?? -25000)} kHz</span><span>Channel</span>
      <span>+${frequency(live?.f1 ?? 25000)} kHz</span>
    </div>
  </div>`;
}

// The three numbers that set the gain, large enough to read from across the bench: the channel's level against full
// scale, the SNR and the share of I/Q bytes that clipped in the last second. Shown while recording.
function Readout({ label, unit, value, text, warn }) {
  return html`<div class=${"readout" + (warn ? " readout-warn" : "")} data-readout=${label}>
    <span class="readout-label">${label}</span>
    <strong class="readout-value">${value == null ? "—" : text}</strong>
    <span class="readout-unit">${unit}</span>
  </div>`;
}

function LiveReadouts({ live, clip }) {
  const snr = live && (waterfallFrames.value.at(-1)?.snr ?? live.snr_db);
  const level = live?.level_dbfs;
  const tidy = (number, digits) => number.toFixed(digits).replace("-", "−");
  return html`<div class="readouts" role="group" aria-label="Live levels">
    <${Readout} label="RX level" unit="dBFS" value=${level} text=${level == null ? "" : tidy(level, 1)} />
    <${Readout} label="SNR" unit="dB" value=${snr} text=${snr == null ? "" : tidy(snr, 1)} />
    <${Readout} label="Clip 1 s" unit="%" value=${clip} text=${clip == null ? "" : tidy(clip * 100, 1)} warn=${clip > .01} />
  </div>`;
}

function SnrMeter({ live }) {
  // The newest row carries its own SNR, so the meter moves with the plots. State only adds the run peak.
  const snr = live && (waterfallFrames.value.at(-1)?.snr ?? live.snr_db);
  const peak = live?.peak_snr_db == null ? null : Math.max(live.peak_snr_db, snr ?? -Infinity);
  const position = (db) => Math.min(100, Math.max(0, db * 2));
  return html`<div class="snr">
    <span>SNR</span>
    <div class="snr-track" aria-hidden="true">
      <div class="snr-fill" style=${{ width: position(snr ?? 0) + "%" }}></div>
      ${peak != null && html`<div class="snr-peak" style=${{ left: position(peak) + "%" }}></div>`}
    </div>
    <strong>${snr == null ? "—" : snr.toFixed(1) + " dB"}</strong>
    ${peak != null && html`<span>Peak ${peak.toFixed(1)} dB</span>`}
  </div>`;
}

export function Live({ phone }) {
  const { active, connected, current, recorder, recording, state } = useCapture();
  const parts = serverState.value;
  const run = liveRun.value;
  const shownRun = recording?.run ?? current;
  const matchesRun = shownRun && run === `${shownRun.project}/${shownRun.id}`;
  const live = matchesRun ? parts.live?.value : null;
  const stopped = !active && current?.state === "stopped";
  const settings = stopped ? current.dongle : recorder;
  const clip = stopped ? current.rec?.clip_frac_1s : recorder?.clip_frac_1s;
  const canMark = Boolean(matchesRun && connected && state === "recording" && recording.bytes > 0);

  return html`<section class="panel live-panel" aria-label="Live">
    <h2>Live</h2>
    <div class="live-content">
      ${active && html`<${LiveReadouts} live=${live} clip=${recorder?.clip_frac_1s} />`}
      <${SignalPlots} phone=${phone} live=${live} />
      <${SnrMeter} live=${live} />
      ${(active || stopped) && html`<div class="live-warnings">
        ${settings?.gain === "auto" && html`<span>Automatic gain</span>`}
        ${!active && clip > .01 && html`<strong>Clip ${(clip * 100).toFixed(1)}%</strong>`}
      </div>`}
      <${Markers} key=${run} run=${run} enabled=${canMark} phone=${phone}
        markers=${parts.project?.value.markers ?? EMPTY_MARKERS} />
      <${KeyupStrip} key=${"rows:" + run} rows=${liveKeyups.value} />
    </div>
  </section>`;
}
