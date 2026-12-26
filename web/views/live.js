import htm from "htm";
import { h } from "preact";
import { useEffect, useRef } from "preact/hooks";
import { effect } from "@preact/signals";
import { spectrum } from "../plots/spectrum.js";
import { waterfall } from "../plots/waterfall.js";
import { liveKeyups, liveRun, serverState, waterfallFrames } from "../state.js";
import { steady } from "../steady-model.js";
import { useCapture } from "./freerun.js";
import { KeyupStrip } from "./keyup-strip.js";
import { Markers, useCanMark } from "./markers.js";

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
  return html`<canvas class="band-waterfall" ref=${ref} width="143" height="64" role="img"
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

function LiveReadouts({ levels, clip }) {
  const { snr, level } = levels;
  const tidy = (number, digits) => number.toFixed(digits).replace("-", "−");
  return html`<div class="readouts" role="group" aria-label="Live levels">
    <${Readout} label="RX level" unit="dBFS" value=${level} text=${level == null ? "" : tidy(level, 1)} />
    <${Readout} label="SNR" unit="dB" value=${snr} text=${snr == null ? "" : tidy(snr, 1)} />
    <${Readout} label="Clip 1 s" unit="%" value=${clip} text=${clip == null ? "" : tidy(clip * 100, 1)} warn=${clip > .01} />
  </div>`;
}

function SnrMeter({ live, levels }) {
  // The meter shows the same steadied SNR as the readout. State only adds the run peak, which is of the raw
  // readings: the shown value is never above the highest of them.
  const { snr } = levels;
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

const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");

// The SNR and the RX level as shown: steadied for display (steady-model.js), so a bursty signal such as DMR reads
// as one level. This is the only place the live numbers are worked out; the readouts and the meter both take
// the result, so they always agree. Nothing else reads it: signals, plots and the run peak keep the raw readings.
//
// The newest waterfall row carries its own SNR and in-channel power, so both numbers move with the plots (state
// arrives ten times a second and would sample a burst at random). The level in dBFS is the row's power plus a
// constant, taken from a state that has both and kept, so its rounding (0.1 dB) does not make the number
// twitch. `resetKey` changes when a recording starts or stops, or the run, frequency or project changes: the held
// level is dropped and the next reading shows as it is.
function useSteadyLevels(live, resetKey) {
  const key = `${resetKey}|${reducedMotion.matches}`;
  const held = useRef(null);
  if (held.current?.key !== key) {
    const options = reducedMotion.matches ? { fallDbPerS: Infinity } : {};
    held.current = { key, snr: steady(options), level: steady(options), toDbfs: null };
  }
  const meters = held.current;
  const row = waterfallFrames.value.at(-1);
  if (live?.level_dbfs != null && live.power_db != null) {
    const toDbfs = live.level_dbfs - live.power_db;
    if (meters.toDbfs == null || Math.abs(toDbfs - meters.toDbfs) > 0.11) meters.toDbfs = toDbfs;
  }
  const rawSnr = live ? row?.snr ?? live.snr_db : null;
  const rowLevel = row && meters.toDbfs != null ? row.power + meters.toDbfs : live?.level_dbfs;
  const rawLevel = live?.level_dbfs == null ? null : rowLevel;
  const now = performance.now();
  return { snr: meters.snr.update(rawSnr, now, row?.seq), level: meters.level.update(rawLevel, now, row?.seq) };
}

// The parts of the panel that follow every row, kept apart so the markers and the key-up list do not render with them.
function LiveLevels({ phone, live, active, clip, resetKey }) {
  const levels = useSteadyLevels(live, resetKey);
  return html`${active && html`<${LiveReadouts} levels=${levels} clip=${clip} />`}
    <${SignalPlots} phone=${phone} live=${live} />
    <${SnrMeter} live=${live} levels=${levels} />`;
}

export function Live({ phone }) {
  const { active, bench, recorder, recording } = useCapture();
  const parts = serverState.value;
  const run = liveRun.value;
  const shownRun = recording?.run ?? bench;
  const matchesRun = shownRun && run === `${shownRun.project}/${shownRun.id}`;
  const live = matchesRun ? parts.live?.value : null;
  const stopped = !active && bench?.state === "stopped";
  const settings = stopped ? bench.dongle : recorder;
  const clip = stopped ? bench.rec?.clip_frac_1s : recorder?.clip_frac_1s;
  const canMark = useCanMark();
  const resetKey = [run, active, shownRun?.frequency_hz, parts.project?.value.id].join("|");

  return html`<section class="panel live-panel" aria-label="Live">
    <h2>Live</h2>
    <div class="live-content">
      <${LiveLevels} phone=${phone} live=${live} active=${active} clip=${recorder?.clip_frac_1s} resetKey=${resetKey} />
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
