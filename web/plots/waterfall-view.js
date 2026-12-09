// The Waterfall explorer's picture and its spectrum strip, drawn from a `scene` the page keeps current:
//   {body, levels, scale: {lo, hi}, time, freq (the two axes, plots/axis.js), flip, keyups, cursor: {t, f} | null}
// The newest body is drawn into whatever view the axes hold now, stretched, so a gesture moves the picture at once
// and the next body replaces it when it arrives. Time runs up the side (newest at the top unless `flip`), frequency
// along the bottom. Both draw functions return `{redraw, destroy}` (plots/canvas.js).
import { mountCanvas } from "./canvas.js";
import { buildPalette, token } from "./lanes.js";
import { carrierOffset, keyupAt, lookup, medianCarrier, spectrumStrip } from "../waterfall-model.js";
import { formatHz, niceTicks } from "../detail-spectrogram-model.js";

export const GUTTER = { left: 62, right: 34, top: 8, bottom: 34 };
const PALETTE_TOKENS = ["--wf-floor", "--wf-noise", "--wf-signal", "--wf-hot", "--wf-peak"];

export function plotRect(width, height, gutter = GUTTER) {
  return { x: gutter.left, y: gutter.top, w: Math.max(1, width - gutter.left - gutter.right), h: Math.max(1, height - gutter.top - gutter.bottom) };
}

// The key-up holding the middle of the view, and the origin the axes are labelled from.
export function originOf(scene) {
  const middle = (scene.time.view.t0 + scene.time.view.t1) / 2;
  const keyup = keyupAt(scene.keyups, middle);
  return { keyup, t: keyup ? keyup.t0 : 0, f: carrierOffset(keyup) ?? 0, fromCarrier: carrierOffset(keyup) != null };
}

const minus = (text) => text.replace(/-/g, "−");
const plainTime = (value, origin) => minus(`${origin && value > 0 ? "+" : ""}${Number(value.toFixed(3))}`);

export function waterfallPlot(canvas, scene, font = 11) {
  let cached = null;

  function bitmap(style) {
    const body = scene.body;
    const signature = [PALETTE_TOKENS.map((name) => token(style, name)).join(), scene.scale.lo, scene.scale.hi, scene.flip].join("|");
    if (cached && cached.body === body && cached.signature === signature) return cached.canvas;
    const colour = buildPalette(style);
    const lut = lookup(scene.scale);
    const image = document.createElement("canvas");
    image.width = body.cols;
    image.height = body.rows;
    const ctx = image.getContext("2d");
    const data = ctx.createImageData(body.cols, body.rows);
    const pixels = new Uint32Array(data.data.buffer);
    for (let r = 0; r < body.rows; r++) {
      const y = scene.flip ? r : body.rows - 1 - r;
      for (let c = 0; c < body.cols; c++) pixels[y * body.cols + c] = colour[lut[scene.levels[r * body.cols + c]]];
    }
    ctx.putImageData(data, 0, 0);
    cached = { body, signature, canvas: image };
    return image;
  }

  const mount = mountCanvas(canvas, (ctx, width, height, style) => {
    const area = plotRect(width, height);
    const ink = token(style, "--ink") || "#000";
    const muted = token(style, "--muted") || ink;
    const { time, freq } = scene;
    const tv = time.view;
    const fv = freq.view;
    const xOf = (f) => area.x + ((f - fv.t0) / (fv.t1 - fv.t0)) * area.w;
    const yOf = (t) => {
      const along = (t - tv.t0) / (tv.t1 - tv.t0);
      return area.y + area.h * (scene.flip ? along : 1 - along);
    };
    ctx.save();
    ctx.beginPath();
    ctx.rect(area.x, area.y, area.w, area.h);
    ctx.clip();
    ctx.fillStyle = token(style, "--wf-floor");
    ctx.fillRect(area.x, area.y, area.w, area.h);
    if (scene.body) {
      const b = scene.body;
      const left = xOf(b.f0);
      const right = xOf(b.f1);
      const a = yOf(b.t0);
      const z = yOf(b.t1);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(bitmap(style), left, Math.min(a, z), right - left, Math.abs(a - z));
    }
    const origin = originOf(scene);
    ctx.font = `${font}px ${token(style, "--mono") || "monospace"}`;
    ctx.textBaseline = "bottom";
    ctx.textAlign = "left";
    // Key-up starts and ends, dashed, labelled with the key-up and its tags.
    const keyupColour = token(style, "--wf-keyup") || "#94faca";
    ctx.strokeStyle = keyupColour;
    ctx.fillStyle = keyupColour;
    ctx.lineWidth = 1;
    for (const keyup of scene.keyups) {
      for (const [t, edge] of [[keyup.t0, "start"], [keyup.t1, "end"]]) {
        if (t < tv.t0 || t > tv.t1) continue;
        const y = Math.round(yOf(t)) + 0.5;
        ctx.setLineDash([5, 4]);
        ctx.beginPath();
        ctx.moveTo(area.x, y);
        ctx.lineTo(area.x + area.w, y);
        ctx.stroke();
        ctx.setLineDash([]);
        if (edge === "start") {
          const label = [`k${keyup.n}`, ...Object.entries(keyup.tags ?? {}).map(([key, value]) => `${key}=${value}`)].join(" ");
          ctx.lineWidth = 3;
          ctx.setLineDash([]);
          ctx.strokeStyle = token(style, "--wf-floor");
          ctx.strokeText(label, area.x + 4, y - 2);
          ctx.fillText(label, area.x + 4, y - 2);
          ctx.strokeStyle = keyupColour;
          ctx.lineWidth = 1;
        }
      }
    }
    // Recorder cuts: hatched lines at the instant the file skips.
    ctx.strokeStyle = token(style, "--wf-peak") || "#ffdb78";
    for (const cut of scene.body?.cuts ?? []) {
      if (cut.t < tv.t0 || cut.t > tv.t1) continue;
      const y = Math.round(yOf(cut.t)) + 0.5;
      ctx.setLineDash([2, 2]);
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(area.x, y);
      ctx.lineTo(area.x + area.w, y);
      ctx.stroke();
    }
    ctx.lineWidth = 1;
    ctx.setLineDash([]);
    // The dongle's own lines: DC at the tuner centre, and the carrier's mirror image across it.
    if (scene.body) {
      ctx.fillStyle = "#ffffffcc";
      ctx.strokeStyle = "#ffffff80";
      ctx.textBaseline = "top";
      for (const [f, name] of [[-scene.body.offset_hz, "DC"], [-2 * scene.body.offset_hz, "mirror"]]) {
        if (f < fv.t0 || f > fv.t1) continue;
        const x = Math.round(xOf(f)) + 0.5;
        ctx.setLineDash([1, 5]);
        ctx.beginPath();
        ctx.moveTo(x, area.y);
        ctx.lineTo(x, area.y + area.h);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillText(name, x + 3, area.y + 2);
      }
    }
    if (scene.cursor) {
      const x = Math.round(xOf(scene.cursor.f)) + 0.5;
      const y = Math.round(yOf(scene.cursor.t)) + 0.5;
      ctx.strokeStyle = "#ffffffb0";
      ctx.setLineDash([]);
      ctx.beginPath();
      ctx.moveTo(x, area.y);
      ctx.lineTo(x, area.y + area.h);
      ctx.moveTo(area.x, y);
      ctx.lineTo(area.x + area.w, y);
      ctx.stroke();
    }
    ctx.restore();

    // Axes: seconds from the key-up's start (or plain file seconds) up the side, Hz from the carrier (or channel) along the bottom.
    ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    ctx.fillStyle = muted;
    ctx.strokeStyle = muted;
    for (const rel of niceTicks(tv.t0 - origin.t, tv.t1 - origin.t, Math.max(2, Math.floor(area.h / (font * 4))))) {
      const y = Math.round(yOf(rel + origin.t)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(area.x - 4, y);
      ctx.lineTo(area.x, y);
      ctx.stroke();
      ctx.fillText(`${plainTime(rel, Boolean(origin.keyup))} s`, area.x - 6, y);
    }
    ctx.textBaseline = "top";
    ctx.textAlign = "center";
    for (const rel of niceTicks(fv.t0 - origin.f, fv.t1 - origin.f, Math.max(2, Math.floor(area.w / (font * 8))))) {
      const x = Math.round(xOf(rel + origin.f)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(x, area.y + area.h);
      ctx.lineTo(x, area.y + area.h + 4);
      ctx.stroke();
      ctx.fillText(formatHz(rel, { signed: true }), x, area.y + area.h + 6);
    }
    ctx.textAlign = "right";
    ctx.fillText(origin.fromCarrier ? `from carrier (key-up ${origin.keyup.n})` : "from channel", area.x + area.w, area.y + area.h + 6 + font + 3);
    ctx.textAlign = "left";
    ctx.fillText(origin.keyup ? `s from key-up ${origin.keyup.n} start` : "file seconds", 4, area.y + area.h + 6 + font + 3);
    ctx.strokeStyle = token(style, "--line") || muted;
    ctx.strokeRect(area.x + 0.5, area.y + 0.5, area.w - 1, area.h - 1);
  }, { font });
  return mount;
}

// The spectrum strip under the picture: the mean and the max of the rows on screen, at the same frequency scale.
// dBFS on the left; on the right dBc against the median carrier level of those rows.
export function stripPlot(canvas, scene, font = 11) {
  return mountCanvas(canvas, (ctx, width, height, style) => {
    const area = plotRect(width, height, { ...GUTTER, top: 4, bottom: 4 });
    const muted = token(style, "--muted") || "#666";
    const body = scene.body;
    ctx.fillStyle = token(style, "--wf-floor") || "#081127";
    ctx.fillRect(area.x, area.y, area.w, area.h);
    ctx.font = `${font}px ${token(style, "--mono") || "monospace"}`;
    if (!body) return;
    const { time, freq } = scene;
    const first = (time.view.t0 - body.t0) / body.dt;
    const last = (time.view.t1 - body.t0) / body.dt;
    const strip = spectrumStrip(body, scene.levels, first, last);
    if (!strip) return;
    const { lo, hi } = scene.scale;
    const fv = freq.view;
    const xOf = (f) => area.x + ((f - fv.t0) / (fv.t1 - fv.t0)) * area.w;
    const yOf = (db) => area.y + area.h * (1 - (db - lo) / Math.max(hi - lo, 1));
    ctx.save();
    ctx.beginPath();
    ctx.rect(area.x, area.y, area.w, area.h);
    ctx.clip();
    for (const [series, colour] of [[strip.max, token(style, "--wf-noise") || "#5577cc"], [strip.mean, token(style, "--wf-hot") || "#53dfd0"]]) {
      ctx.strokeStyle = colour;
      ctx.lineWidth = 1.25;
      ctx.beginPath();
      series.forEach((db, c) => {
        const x = xOf(body.f0 + (c + 0.5) * body.col_hz);
        if (c === 0) ctx.moveTo(x, yOf(db));
        else ctx.lineTo(x, yOf(db));
      });
      ctx.stroke();
    }
    ctx.restore();
    ctx.fillStyle = muted;
    ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    const carrier = medianCarrier(body, first, last);
    for (const db of niceTicks(lo, hi, Math.max(2, Math.floor(area.h / (font * 3))))) {
      const y = yOf(db);
      if (y < area.y + font * 1.6) continue; // the unit labels sit at the top
      ctx.fillText(minus(String(Math.round(db))), area.x - 6, y);
      if (carrier != null) {
        ctx.textAlign = "left";
        ctx.fillText(minus(String(Math.round(db - carrier))), area.x + area.w + 4, y);
        ctx.textAlign = "right";
      }
    }
    ctx.textBaseline = "top";
    ctx.textAlign = "right";
    ctx.fillText("dBFS", area.x - 6, area.y);
    if (carrier != null) {
      ctx.textAlign = "left";
      ctx.fillText("dBc", area.x + area.w + 4, area.y);
    }
    ctx.strokeStyle = token(style, "--line") || muted;
    ctx.strokeRect(area.x + 0.5, area.y + 0.5, area.w - 1, area.h - 1);
  });
}
