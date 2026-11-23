// A small x-y plot with axis labels and units, drawn on the card colours (`--ink`, `--muted`, `--line`, `--accent`).
// Generic on purpose: analyser cards reuse it for any `{x, y}` series.
import { mountCanvas } from "./canvas.js";
import { token } from "./lanes.js";

const PAD = { left: 48, right: 8, top: 8, bottom: 30 };

// Round tick values from `lo` to `hi`, about `count` of them, at 1, 2 or 5 times a power of ten.
export function niceTicks(lo, hi, count = 5) {
  if (!(hi > lo)) return [lo];
  const raw = (hi - lo) / Math.max(1, count);
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * power).find((s) => s >= raw * 0.999) ?? 10 * power;
  const ticks = [];
  for (let t = Math.ceil(lo / step - 1e-9) * step; t <= hi + step * 1e-9; t += step) ticks.push(Math.round(t / step) * step);
  return ticks;
}

// Tick values on a log axis: 1, 2 and 5 times each power of ten inside `lo` … `hi`.
export function logTicks(lo, hi) {
  const ticks = [];
  for (let power = 10 ** Math.floor(Math.log10(lo)); power <= hi; power *= 10) {
    for (const m of [1, 2, 5]) {
      const t = m * power;
      if (t >= lo * 0.999 && t <= hi * 1.001) ticks.push(t);
    }
  }
  return ticks;
}

function plain(value, digits = 0) {
  const text = Number(value.toFixed(digits)).toString();
  return text.replace("-", "−");
}

// `series`: `{x, y}`. Options: `kind` "bars" | "line"; `logX`; `xMin`, `xMax`, `yMin`, `yMax` (default: the data);
// `xTicks`, `yTicks` (values; default: nice or log ticks); `xFormat`, `yFormat` (value to text); `xLabel`,
// `yLabel` (axis captions with units); `refLines` `[{axis: "x" | "y", value, dashed = true}]`; `dimWhere(i)` marks
// points to draw faintly (a line segment is faint when either end is); `unreliable` greys the plot out and
// hatches it (the curve is not a measurement); `label` is the aria text; `font` the label size in px (default 10:
// the margins grow with it, so a larger redraw of the same plot keeps its labels readable).
export function drawXY(canvas, series, options = {}) {
  const { kind = "line", logX = false, refLines = [], dimWhere = null, label = "" } = options;
  if (label) canvas.setAttribute("aria-label", label);
  const xs = series.x;
  const ys = series.y;
  const finite = (value) => typeof value === "number" && Number.isFinite(value);
  const step = kind === "bars" && xs.length > 1 ? (xs[1] - xs[0]) / 2 : 0;
  const top = (values, seed) => values.reduce((a, b) => (finite(b) && b > a ? b : a), seed);
  const xMin = options.xMin ?? xs.reduce((a, b) => Math.min(a, b), Infinity) - step;
  const xMax = options.xMax ?? top(xs, -Infinity) + step;
  const yMin = options.yMin ?? Math.min(0, ys.reduce((a, b) => (finite(b) ? Math.min(a, b) : a), 0));
  const yMax = options.yMax ?? (top(ys, 0) * 1.05 || 1);
  const xTicks = options.xTicks ?? (logX ? logTicks(xMin, xMax) : niceTicks(xMin, xMax, 5));
  const yTicks = options.yTicks ?? niceTicks(yMin, yMax, 4);
  const xFormat = options.xFormat ?? ((v) => plain(v, 0));
  const yFormat = options.yFormat ?? ((v) => plain(v, 0));
  const scale = (options.font ?? 10) / 10;
  const pad = { left: PAD.left * scale, right: PAD.right, top: PAD.top, bottom: PAD.bottom * scale };

  return mountCanvas(canvas, (ctx, width, height, style) => {
    const ink = token(style, "--ink");
    const muted = token(style, "--muted");
    const line = token(style, "--line");
    const accent = token(style, "--accent");
    const left = pad.left;
    const top = pad.top;
    const w = width - pad.left - pad.right;
    const h = height - pad.top - pad.bottom;
    if (w < 10 || h < 10) return;
    const fx = logX ? (x) => (Math.log(x) - Math.log(xMin)) / (Math.log(xMax) - Math.log(xMin)) : (x) => (x - xMin) / (xMax - xMin);
    const px = (x) => left + fx(x) * w;
    const py = (y) => top + (1 - (y - yMin) / (yMax - yMin)) * h;
    ctx.font = `${options.font ?? 10}px ${token(style, "--mono") || "monospace"}`;

    ctx.lineWidth = 1;
    ctx.fillStyle = muted;
    ctx.strokeStyle = line;
    ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    yTicks.forEach((t) => {
      const y = Math.round(py(t)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(left, y);
      ctx.lineTo(left + w, y);
      ctx.stroke();
      ctx.fillText(yFormat(t), left - 4, y);
    });
    ctx.textBaseline = "top";
    ctx.textAlign = "center";
    let lastLabel = -Infinity;
    xTicks.forEach((t) => {
      const x = px(t);
      ctx.beginPath();
      ctx.moveTo(Math.round(x) + 0.5, top);
      ctx.lineTo(Math.round(x) + 0.5, top + h);
      ctx.stroke();
      // On a log axis only the 1s and 5s are labelled, so a short axis stays readable.
      const mantissa = logX ? Number(String(t)[0]) : 1;
      if ((mantissa === 1 || mantissa === 5) && x - lastLabel >= 20 && x > left - 1 && x < left + w + 1) {
        ctx.fillText(xFormat(t), x, top + h + 4);
        lastLabel = x;
      }
    });
    ctx.strokeStyle = muted;
    ctx.strokeRect(left + 0.5, top + 0.5, w, h);
    if (options.xLabel) {
      ctx.textAlign = "center";
      ctx.fillText(options.xLabel, left + w / 2, top + h + 17 * scale);
    }
    if (options.yLabel) {
      ctx.save();
      ctx.translate(8 * scale, top + h / 2);
      ctx.rotate(-Math.PI / 2);
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(options.yLabel, 0, 0);
      ctx.restore();
    }

    ctx.save();
    ctx.beginPath();
    ctx.rect(left, top, w, h);
    ctx.clip();
    ctx.strokeStyle = ink;
    ctx.globalAlpha = 0.6;
    ctx.setLineDash([4, 3]);
    refLines.forEach(({ axis, value, dashed = true }) => {
      ctx.setLineDash(dashed ? [4, 3] : []);
      ctx.beginPath();
      if (axis === "x") {
        const x = Math.round(px(value)) + 0.5;
        ctx.moveTo(x, top);
        ctx.lineTo(x, top + h);
      } else {
        const y = Math.round(py(value)) + 0.5;
        ctx.moveTo(left, y);
        ctx.lineTo(left + w, y);
      }
      ctx.stroke();
    });
    ctx.restore();

    ctx.save();
    ctx.beginPath();
    ctx.rect(left, top, w, h);
    ctx.clip();
    if (kind === "bars") {
      ctx.fillStyle = accent;
      const base = py(Math.max(yMin, 0));
      xs.forEach((x, i) => {
        if (!finite(ys[i])) return;
        const x0 = px(x - step);
        const x1 = px(x + step);
        ctx.globalAlpha = dimWhere?.(i) ? 0.3 : 0.9;
        ctx.fillRect(x0 + 0.5, py(ys[i]), Math.max(1, x1 - x0 - 1), base - py(ys[i]));
      });
    } else {
      ctx.strokeStyle = accent;
      ctx.lineWidth = 1.75;
      ctx.lineJoin = "round";
      for (let i = 1; i < xs.length; i++) {
        if (!finite(ys[i]) || !finite(ys[i - 1])) continue;
        ctx.globalAlpha = dimWhere?.(i) || dimWhere?.(i - 1) ? 0.3 : 1;
        ctx.beginPath();
        ctx.moveTo(px(xs[i - 1]), py(ys[i - 1]));
        ctx.lineTo(px(xs[i]), py(ys[i]));
        ctx.stroke();
      }
    }
    if (options.unreliable) {
      // Grey wash and diagonal hatching over the plot area: the curve underneath is drawn, but not a measurement.
      ctx.fillStyle = token(style, "--panel") || "#888";
      ctx.globalAlpha = 0.55;
      ctx.fillRect(left, top, w, h);
      ctx.globalAlpha = 0.5;
      ctx.strokeStyle = muted;
      ctx.lineWidth = 1;
      ctx.beginPath();
      for (let x = left - h; x < left + w; x += 9) {
        ctx.moveTo(x, top + h);
        ctx.lineTo(x + h, top);
      }
      ctx.stroke();
    }
    ctx.restore();
  });
}
