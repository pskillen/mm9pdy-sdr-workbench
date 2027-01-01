import { PlotZoom } from "./plot-zoom.js";
import htm from "htm";
import { h } from "preact";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { createAxis } from "../plots/axis.js";
import { axisLane, clipLane, traceLane, traceScale } from "../plots/lanes.js";
import { loadCapture } from "../results-cache.js";
import { Lane } from "./inspector.js";
import { MarkOverlay, useMarkPlot } from "./mark-plot.js";

const html = htm.bind(h);

const FLOOR_FROM = {
  capture: "Floor taken from the whole capture.",
  quiet: "Floor taken from the quiet windows only: a transmission filled most of the capture.",
  snr: "Almost nothing was quiet, so the floor is an estimate from power and SNR.",
};

// Power in dB sits anywhere from below zero to 70 dB: fit the lane to the series' own range, with a little room.
// A loop, not Math.min(...values): a long capture's series is too many arguments for one call (see plots/envelope.js).
function extent(series) {
  let lo = Infinity;
  let hi = -Infinity;
  for (const v of series?.y ?? []) {
    if (v == null) continue;
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  return lo <= hi ? { lo, hi } : null;
}

// Power in dB sits anywhere from below zero to 70 dB: fit the lane to the series' own range, with a little room.
function fitted(series) {
  const range = extent(series);
  if (!range) return { lo: 0, hi: 1 };
  const lo = Math.floor(range.lo - 3);
  const hi = Math.ceil(range.hi + 3);
  return { lo, hi: Math.max(hi, lo + 1) };
}

function peak(series) {
  return extent(series)?.hi ?? null;
}

// The whole capture on one time axis, from the detector's own series: what the Inspector shows when a revision has
// no key-ups, so you can still see what was on air. Takes the revision and run as props; reads no live signal.
export function CaptureView({ revision, run, marking, span, onPreview, onComplete }) {
  const rev = revision.rev;
  const [capture, setCapture] = useState(null);
  const plots = useRef(null);
  const canvases = { snr: useRef(null), channel: useRef(null), power: useRef(null), clip: useRef(null), axis: useRef(null) };

  useEffect(() => {
    let live = true;
    setCapture(null);
    loadCapture(run, rev).then((data) => live && setCapture(data), () => live && setCapture({ series: [], values: {} }));
    return () => { live = false; };
  }, [run, rev]);

  const series = (name) => capture?.series?.find((s) => s.name === name && typeof s.t0 === "number" && s.y?.length);
  const snr = series("snr");
  const channel = series("channel_power");
  const power = series("power");
  const clip = series("clip_frac");
  const total = capture?.values?.seconds;
  const axis = useMemo(() => (total ? createAxis(0, total, []) : null), [capture]);

  useMarkPlot(plots, canvases.axis, axis, marking, { lanes: true, onPreview, onComplete });

  useEffect(() => {
    if (!axis) return;
    const lanes = [];
    const add = (lane) => lane && lanes.push(lane);
    if (snr) add(traceLane(canvases.snr.current, axis, snr, { unit: snr.unit }));
    if (channel) add(traceLane(canvases.channel.current, axis, channel, { scale: fitted(channel), unit: channel.unit }));
    if (power) add(traceLane(canvases.power.current, axis, power, { scale: fitted(power), unit: power.unit }));
    if (clip) add(clipLane(canvases.clip.current, axis, clip));
    add(axisLane(canvases.axis.current, axis, 0));
    const refresh = () => lanes.forEach((lane) => lane.redraw());
    const scheme = matchMedia("(prefers-color-scheme: dark)");
    scheme.addEventListener("change", refresh);
    return () => {
      scheme.removeEventListener("change", refresh);
      lanes.forEach((lane) => lane.destroy());
    };
  }, [axis]);

  if (!capture) return html`<p class="live-muted">Loading the capture…</p>`;
  if (!total) return html`<p class="live-muted">This revision has no capture series to show.</p>`;
  const v = capture.values;
  const top = peak(snr);
  return html`<div class="capture-view">
    <p class="live-muted">The detector's series for the whole capture. A 10 ms window counts as on air when
      its ${v.floor_from === "snr" ? "SNR is the threshold above the noise's own reading" : "Power is the threshold above the floor"}.</p>
    <div class="tiles capture-tiles">
      ${[
        ["Floor", v.floor_db, "dB"],
        ["Threshold", v.threshold_db, "dB"],
        ["Peak SNR", top == null ? "—" : top.toFixed(1), "dB"],
        ["Length", total.toFixed(1), "s"],
      ].map(([label, value, unit]) => html`<div class="tile" key=${label}><span class="tile-label">${label}</span><strong>${value}</strong><span class="tile-unit">${unit}</span></div>`)}
    </div>
    <p class="live-muted">${FLOOR_FROM[v.floor_from] ?? FLOOR_FROM.capture}</p>
    <${PlotZoom} axis=${axis} />
    <div class=${marking ? "lanes is-marking" : "lanes"} ref=${plots} aria-label=${marking ? "Capture lanes. Ctrl+wheel to zoom. Drag or tap twice to mark a span." : "Capture lanes on one time axis. Ctrl+wheel to zoom, drag to pan."}>
      ${snr && html`<${Lane} kind="snr" name="SNR" sub=${`${Math.round(traceScale(snr).lo)} … ${traceScale(snr).hi} dB`} canvasRef=${canvases.snr} />`}
      ${channel && html`<${Lane} kind="snr" name="In-channel" sub=${`${fitted(channel).lo} … ${fitted(channel).hi} dB`} canvasRef=${canvases.channel} />`}
      ${power && html`<${Lane} kind="snr" name="Power" sub=${`${fitted(power).lo} … ${fitted(power).hi} dB`} canvasRef=${canvases.power} />`}
      ${clip && html`<${Lane} kind="clip" name="Clip" sub="over 1 %" canvasRef=${canvases.clip} />`}
      <div class="lane lane-axis"><div class="lane-label"><span>s from start</span></div><canvas ref=${canvases.axis} aria-label="Time axis"></canvas></div>
      ${span && html`<${MarkOverlay} axis=${axis} span=${span} />`}
    </div>
  </div>`;
}
