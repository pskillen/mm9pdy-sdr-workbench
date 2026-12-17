// A density plot (an eye diagram): `density` is `{x0, dx, y0, dy, counts}`, `counts` being rows of integers from
// `y0` upwards (Hz) over columns from `x0` rightwards (symbols). Counts map through log1p into the same `--wf-*`
// palette as the spectrogram lanes, so an eye reads as part of the same family in light and dark.
import { mountCanvas } from "./canvas.js";
import { buildPalette, token } from "./lanes.js";

const PAD = { left: 40, right: 8, top: 8, bottom: 18 };
const INK = "#dbe7f2";

// Counts to pixels: one uint32 per cell (the palette's own packing), the highest y on the first row so it draws
// upright. `palette` is 256 colours (index 0 the floor, 255 the peak). Zero counts take the floor colour.
export function densityToRgba(counts, palette) {
  const height = counts.length;
  const width = height ? counts[0].length : 0;
  let max = 0;
  for (const row of counts) for (const value of row) if (value > max) max = value;
  const scale = max > 0 ? 1 / Math.log1p(max) : 0;
  const pixels = new Uint32Array(width * height);
  for (let r = 0; r < height; r++) {
    const row = counts[r];
    const out = (height - 1 - r) * width;
    for (let c = 0; c < width; c++) {
      pixels[out + c] = palette[Math.min(255, Math.round(Math.log1p(row[c]) * scale * 255))];
    }
  }
  return { width, height, pixels };
}

function number(value) {
  return String(Number(value.toPrecision(3))).replace("-", "−");
}

export function kilo(hz) {
  const k = hz / 1000;
  const text = Math.abs(k) < 0.05 ? "0" : Math.abs(k) >= 10 || Number.isInteger(k) ? k.toFixed(0) : String(Number(k.toFixed(2)));
  return text.replace("-", "−");
}

// `levels`: the view's fitted levels (Hz; four, or two for a 2-FSK eye); `nominal`: `[outer, inner]` (Hz) or null; `label`: the aria text.
// `plain`: an analyser's own density in whatever units it chose: no symbol-instant line, no Hz scaling, numbers as given.
export function drawDensity(canvas, density, { levels = [], nominal = null, label = "", plain = false, font = 10 } = {}) {
  const scale = font / 10;
  const pad = { left: PAD.left * scale, right: PAD.right, top: PAD.top, bottom: PAD.bottom * scale };
  if (label) canvas.setAttribute("aria-label", label);
  const { x0, dx, y0, dy, counts } = density;
  const rows = counts.length;
  const columns = rows ? counts[0].length : 0;
  const yTop = y0 + rows * dy;
  const x1 = x0 + columns * dx;
  let cached = null;

  function bitmap(style) {
    const signature = ["--wf-floor", "--wf-noise", "--wf-signal", "--wf-hot", "--wf-peak"].map((name) => token(style, name)).join();
    if (cached?.signature === signature) return cached.canvas;
    const { width, height, pixels } = densityToRgba(counts, buildPalette(style));
    const offscreen = document.createElement("canvas");
    offscreen.width = Math.max(1, width);
    offscreen.height = Math.max(1, height);
    const ctx = offscreen.getContext("2d");
    const image = ctx.createImageData(offscreen.width, offscreen.height);
    new Uint32Array(image.data.buffer).set(pixels);
    ctx.putImageData(image, 0, 0);
    cached = { signature, canvas: offscreen };
    return offscreen;
  }

  return mountCanvas(canvas, (ctx, width, height, style) => {
    ctx.fillStyle = token(style, "--wf-floor");
    ctx.fillRect(0, 0, width, height);
    const left = pad.left;
    const top = pad.top;
    const w = width - pad.left - pad.right;
    const h = height - pad.top - pad.bottom;
    if (w < 10 || h < 10 || !rows) return;
    const px = (x) => left + ((x - x0) / (x1 - x0)) * w;
    const py = (y) => top + (1 - (y - y0) / (yTop - y0)) * h;
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(bitmap(style), left, top, w, h);

    ctx.font = `${font}px ${token(style, "--mono") || "monospace"}`;
    ctx.fillStyle = INK;
    ctx.strokeStyle = INK;
    ctx.lineWidth = 1;

    // The symbol instant at x = 0, a faint solid line.
    ctx.save();
    ctx.globalAlpha = plain ? 0 : 0.35;
    const zero = Math.round(px(0)) + 0.5;
    ctx.beginPath();
    ctx.moveTo(zero, top);
    ctx.lineTo(zero, top + h);
    ctx.stroke();
    ctx.restore();

    // Nominal levels, dashed, with their labels on the y axis; otherwise label the fitted levels.
    const marks = nominal ? [nominal[0], nominal[1], -nominal[1], -nominal[0]] : levels.length >= 2 ? [...levels].reverse() : [];
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    ctx.save();
    ctx.setLineDash([4, 3]);
    ctx.globalAlpha = nominal ? 0.75 : 0;
    marks.forEach((y) => {
      const line = Math.round(py(y)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(left, line);
      ctx.lineTo(left + w, line);
      ctx.stroke();
    });
    ctx.restore();
    const yText = plain ? number : kilo;
    marks.forEach((y) => ctx.fillText(yText(y), left - 4, py(y)));
    if (!marks.length) {
      (plain ? [yTop, y0] : [yTop, 0, y0]).forEach((y) => ctx.fillText(yText(y), left - 4, Math.min(Math.max(py(y), top + 5), top + h - 5)));
    }

    // The view's own four fitted levels: short solid ticks at the right edge.
    ctx.save();
    ctx.lineWidth = 2;
    ctx.strokeStyle = token(style, "--wf-peak");
    levels.forEach((y) => {
      const line = Math.round(py(y)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(left + w - 9, line);
      ctx.lineTo(left + w, line);
      ctx.stroke();
    });
    ctx.restore();

    // The x axis in symbols: one before the symbol instant, the instant, one after.
    ctx.textBaseline = "top";
    ctx.textAlign = "left";
    ctx.fillText(plain ? number(x0) : "−1 sym", left, top + h + 4);
    if (w >= 120 && !plain) {
      ctx.textAlign = "center";
      ctx.fillText("0", px(0), top + h + 4);
    }
    ctx.textAlign = "right";
    ctx.fillText(plain ? number(x1) : "+1 sym", left + w, top + h + 4);
    ctx.textAlign = "right";
    if (!plain) ctx.fillText("kHz", left - 4, 1);
  });
}
