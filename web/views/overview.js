import htm from "htm";
import { h } from "preact";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { columnMaxima, maxOf } from "../plots/envelope.js";
import { createAxis } from "../plots/axis.js";
import { MarkOverlay, useMarkPlot } from "./mark-plot.js";
import { loadCapture } from "../results-cache.js";

const html = htm.bind(h);
const CLIP_FULL = 0.2;
// Narrowest key-up bar in CSS px; the selection outline uses the same minimum so the two line up.
const MIN_BAR = 2;
// Height of the solid colour band along the bottom of a coloured span, in CSS px.
const KEY_BAND = 4;

function token(style, name) {
  return style.getPropertyValue(name).trim();
}

// `colours` (from keyup-colour.js) fills each span in its key's colour with a solid band along the bottom, so the colour
// still reads under the SNR bars; without it every span is a faint accent.
function paint(canvas, capture, keyups, selected, colours) {
  const ratio = window.devicePixelRatio || 1;
  const box = canvas.getBoundingClientRect();
  canvas.width = Math.max(1, Math.round(box.width * ratio));
  canvas.height = Math.max(1, Math.round(box.height * ratio));
  const ctx = canvas.getContext("2d");
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  const style = getComputedStyle(canvas);
  const total = capture.values.seconds;
  const { width, height } = box;
  const x = (t) => (t / total) * width;
  ctx.fillStyle = token(style, "--panel-alt");
  ctx.fillRect(0, 0, width, height);
  keyups.forEach(({ n, t0, t1 }) => {
    const colour = colours?.get(n);
    const w = Math.max(MIN_BAR, x(t1) - x(t0));
    ctx.fillStyle = token(style, colour ? colour.token : "--accent");
    if (colour) ctx.globalAlpha = n === selected ? 0.45 : 0.25;
    else ctx.globalAlpha = n === selected ? 0.3 : 0.12;
    ctx.fillRect(x(t0), 0, w, height);
  });
  ctx.globalAlpha = 1;
  const snr = capture.series.find((s) => s.name === "snr");
  if (snr) {
    const top = maxOf(snr.y, 10);
    ctx.fillStyle = token(style, "--accent");
    // One bar per pixel column (the largest SNR in it), however long the capture.
    const first = x(snr.t0);
    const span = x(snr.t0 + snr.y.length * snr.dt) - first;
    const columns = Math.max(1, Math.min(Math.ceil(span), Math.ceil(width)));
    columnMaxima(snr.y, columns).forEach((v, c) => {
      if (v == null || v <= 0) return;
      const bar = Math.min(1, v / top) * (height - 2);
      ctx.fillRect(first + (c / columns) * span, height - bar, Math.max(1, span / columns), bar);
    });
  }
  const clip = capture.series.find((s) => s.name === "clip_frac");
  if (clip) {
    ctx.fillStyle = token(style, "--band-on-air");
    const first = x(clip.t0);
    const span = x(clip.t0 + clip.y.length * clip.dt) - first;
    const columns = Math.max(1, Math.min(Math.ceil(span), Math.ceil(width)));
    columnMaxima(clip.y, columns).forEach((v, c) => {
      if (v == null || v <= 0.01) return;
      ctx.fillRect(first + (c / columns) * span, 0, Math.max(1.5, span / columns), Math.max(4, Math.min(1, v / CLIP_FULL) * height * 0.5));
    });
  }
  // The colour bands go on top of the SNR bars, which would otherwise hide them.
  if (colours) {
    ctx.globalAlpha = 1;
    keyups.forEach(({ n, t0, t1 }) => {
      const colour = colours.get(n);
      if (!colour) return;
      ctx.fillStyle = token(style, colour.token);
      ctx.fillRect(x(t0), height - KEY_BAND, Math.max(MIN_BAR, x(t1) - x(t0)), KEY_BAND);
    });
  }
}

// The whole capture at a glance: SNR (teal) and clipping (orange, along the top) with every key-up's span shaded.
// A span is a button that selects that key-up. Takes the revision and selection as props; reads no live signal.
export function Overview({ revision, run, selected, onSelect, colours = null, marking, span, onPreview, onComplete }) {
  const surface = useRef(null);
  const canvas = useRef(null);
  const [capture, setCapture] = useState(null);
  const { keyups, rev } = revision;

  useEffect(() => {
    let live = true;
    setCapture(null);
    loadCapture(run, rev).then((data) => live && setCapture(data), () => {});
    return () => { live = false; };
  }, [run, rev]);

  useEffect(() => {
    const node = canvas.current;
    if (!capture?.values?.seconds || !node) return;
    const draw = () => paint(node, capture, keyups, selected, colours);
    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(node);
    const scheme = matchMedia("(prefers-color-scheme: dark)");
    scheme.addEventListener("change", draw);
    return () => {
      observer.disconnect();
      scheme.removeEventListener("change", draw);
    };
  }, [capture, keyups, selected, colours]);

  const total = capture?.values?.seconds;
  const axis = useMemo(() => total ? createAxis(0, total) : null, [total]);
  useMarkPlot(surface, canvas, axis, marking, { onPreview, onComplete });
  if (!total) return null;
  // The selection outline is drawn over the bar itself, not on the (wider) tap target.
  const chosen = keyups.find((k) => k.n === selected);
  return html`<div class=${marking ? "overview is-marking" : "overview"} role="group" aria-label="Capture overview" ref=${surface}>
    <canvas ref=${canvas}></canvas>
    ${keyups.map(({ n, t0, t1, manual }) => html`<button type="button" key=${n} class=${"overview-span" + (n === selected ? " is-selected" : "") + (t0 / total > 0.75 ? " near-end" : "")}
      style=${`left:${(t0 / total) * 100}%;width:max(8px, ${((t1 - t0) / total) * 100}%)`}
      aria-label=${`Key-up ${n}${manual ? ", manual" : ""}`} aria-pressed=${n === selected} disabled=${marking} title=${`Key-up ${n}${manual ? " · manual" : ""}`} onClick=${() => onSelect(n)}>${manual && html`<span class="badge">manual</span>`}</button>`)}
    ${chosen && html`<span class="overview-selection" aria-hidden="true"
      style=${`left:${(chosen.t0 / total) * 100}%;width:max(${MIN_BAR}px, ${((chosen.t1 - chosen.t0) / total) * 100}%)`}></span>`}
    ${span && html`<${MarkOverlay} axis=${axis} span=${span} />`}
    <span class="overview-scale">0 s</span><span class="overview-scale overview-end">${total.toFixed(0)} s</span>
  </div>`;
}
