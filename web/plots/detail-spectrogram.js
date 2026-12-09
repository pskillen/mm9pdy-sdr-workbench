// The Inspector's detailed spectrogram, drawn into the figure modal: every FFT bin the server sent (time across,
// frequency up), a frequency axis in Hz on the left, time from the key-up's start along the bottom, and a dB colour
// bar on the right. Moving the pointer over the plot reports the time, frequency and level under it through
// `onReadout(text)`. Returns `{redraw, destroy}` (plots/canvas.js).
import { mountCanvas } from "./canvas.js";
import { buildPalette, token } from "./lanes.js";
import { cellAt, decodeLevels, formatHz, niceTicks, readout } from "../detail-spectrogram-model.js";

const PALETTE_TOKENS = ["--wf-floor", "--wf-noise", "--wf-signal", "--wf-hot", "--wf-peak"];

function layout(width, height, font) {
  const left = Math.round(font * 5.6);
  const right = Math.round(font * 4.8);
  const top = Math.round(font * 0.6);
  const bottom = Math.round(font * 2.2);
  return { x: left, y: top, w: Math.max(1, width - left - right), h: Math.max(1, height - top - bottom), right };
}

export function detailSpectrogram(canvas, body, { font = 12, origin = body.t0, end = null, onReadout = () => {} } = {}) {
  const levels = decodeLevels(body);
  let cached = null;
  let box = null;

  function bitmap(style) {
    const signature = PALETTE_TOKENS.map((name) => token(style, name)).join();
    if (cached?.signature === signature) return cached;
    const palette = buildPalette(style);
    const { width: columns, height: rows } = body;
    const plot = document.createElement("canvas");
    plot.width = Math.max(1, rows);
    plot.height = Math.max(1, columns);
    const ctx = plot.getContext("2d");
    const image = ctx.createImageData(plot.width, plot.height);
    const pixels = new Uint32Array(image.data.buffer);
    for (let r = 0; r < rows; r++) {
      const base = r * columns;
      for (let c = 0; c < columns; c++) pixels[(columns - 1 - c) * rows + r] = palette[levels[base + c]];
    }
    ctx.putImageData(image, 0, 0);
    const bar = document.createElement("canvas");
    bar.width = 1;
    bar.height = 256;
    const barCtx = bar.getContext("2d");
    const barImage = barCtx.createImageData(1, 256);
    const barPixels = new Uint32Array(barImage.data.buffer);
    for (let v = 0; v < 256; v++) barPixels[255 - v] = palette[v];
    barCtx.putImageData(barImage, 0, 0);
    cached = { signature, plot, bar };
    return cached;
  }

  const mount = mountCanvas(canvas, (ctx, width, height, style) => {
    const area = layout(width, height, font);
    box = { ...area, width, height };
    const ink = token(style, "--ink") || "#000";
    const muted = token(style, "--muted") || ink;
    const { plot, bar } = bitmap(style);
    ctx.fillStyle = token(style, "--wf-floor");
    ctx.fillRect(area.x, area.y, area.w, area.h);
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(plot, area.x, area.y, area.w, area.h);
    ctx.font = `${font}px ${token(style, "--mono") || "monospace"}`;
    ctx.lineWidth = 1;

    // Frequency: grid lines across the plot and labels to the left.
    const span = body.f1 - body.f0 + body.df;
    const yOf = (f) => area.y + area.h * (1 - (f - body.f0 + body.df / 2) / span);
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (const f of niceTicks(body.f0, body.f1, Math.max(3, Math.floor(area.h / (font * 3))))) {
      const y = Math.round(yOf(f)) + 0.5;
      ctx.strokeStyle = "#ffffff40";
      ctx.setLineDash([2, 4]);
      ctx.beginPath();
      ctx.moveTo(area.x, y);
      ctx.lineTo(area.x + area.w, y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = muted;
      ctx.fillText(formatHz(f, { signed: body.src === "rf" }), area.x - 4, y);
    }

    // Time: seconds from the key-up's start along the bottom.
    const t0 = body.t0 - body.dt / 2;
    const t1 = body.t0 + (body.height - 0.5) * body.dt;
    const xOf = (t) => area.x + ((t - t0) / (t1 - t0)) * area.w;
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    for (const t of niceTicks(t0 - origin, t1 - origin, Math.max(2, Math.floor(area.w / (font * 6))))) {
      const x = Math.round(xOf(t + origin)) + 0.5;
      ctx.strokeStyle = muted;
      ctx.beginPath();
      ctx.moveTo(x, area.y + area.h);
      ctx.lineTo(x, area.y + area.h + 4);
      ctx.stroke();
      ctx.fillStyle = muted;
      ctx.fillText(`${Number(t.toFixed(3))} s`.replace("-", "−"), x, area.y + area.h + 6);
    }
    // The key-up's own start and end, dashed, as on the lanes.
    ctx.setLineDash([3, 3]);
    ctx.strokeStyle = muted;
    for (const t of [origin, end].filter((value) => value != null)) {
      const x = Math.round(xOf(t)) + 0.5;
      if (x < area.x || x > area.x + area.w) continue;
      ctx.beginPath();
      ctx.moveTo(x, area.y);
      ctx.lineTo(x, area.y + area.h);
      ctx.stroke();
    }
    ctx.setLineDash([]);

    // Colour bar: the palette from the floor (5th percentile) to the maximum, in the body's unit.
    const barX = area.x + area.w + Math.round(font * 0.8);
    const barW = Math.round(font * 0.9);
    ctx.drawImage(bar, barX, area.y, barW, area.h);
    ctx.strokeStyle = muted;
    ctx.strokeRect(barX + 0.5, area.y + 0.5, barW - 1, area.h - 1);
    const [low, high] = body.db;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillStyle = muted;
    for (const db of niceTicks(low, high, Math.max(2, Math.floor(area.h / (font * 3))))) {
      const y = area.y + area.h * (1 - (db - low) / (high - low || 1));
      ctx.fillText(String(Math.round(db)).replace("-", "−"), barX + barW + 3, y);
    }
    ctx.textBaseline = "bottom";
    ctx.textAlign = "right";
    // The unit under the bar, kept inside the right margin (clear of the last time label): "dB re 1 Hz" wraps.
    const room = area.right - font * 1.6;
    const lines = ctx.measureText(body.unit).width <= room ? [body.unit] : body.unit.split(/ (?=\d)/);
    lines.forEach((line, i) => ctx.fillText(line, width - 2, height - 1 - (lines.length - 1 - i) * font, room));
  });

  // The pointer's place in the plot, through the modal's zoom transform: the canvas's own box is scaled with it.
  const move = (event) => {
    if (!box) return;
    const rect = canvas.getBoundingClientRect();
    const scale = rect.width / box.width || 1;
    const x = (event.clientX - rect.left) / scale;
    const y = (event.clientY - rect.top) / scale;
    if (x < box.x || x > box.x + box.w || y < box.y || y > box.y + box.h) {
      onReadout("");
      return;
    }
    const cell = cellAt(body, levels, (x - box.x) / box.w, 1 - (y - box.y) / box.h);
    onReadout(readout(cell, body, origin));
  };
  const leave = () => onReadout("");
  // Listened for on the modal's stage, which captures a finger for its pan: a touch reads out as it moves too.
  const target = canvas.parentElement ?? canvas;
  target.addEventListener("pointermove", move);
  target.addEventListener("pointerdown", move);
  target.addEventListener("pointerleave", leave);
  return {
    redraw: mount.redraw,
    destroy() {
      mount.destroy();
      target.removeEventListener("pointermove", move);
      target.removeEventListener("pointerdown", move);
      target.removeEventListener("pointerleave", leave);
    },
  };
}
