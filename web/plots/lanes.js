// Canvas lanes for the inspector. Every lane draws against one shared time axis (plots/axis.js) and redraws only
// when that axis changes its view, the lane is resized, or the colour scheme flips. The playhead is not drawn here:
// it is a single overlay over all the lanes, so it never makes a spectrogram redraw.
const PALETTE_STOPS = [0, 0.22, 0.48, 0.78, 1];
const PALETTE_TOKENS = ["--wf-floor", "--wf-noise", "--wf-signal", "--wf-hot", "--wf-peak"];
const CLIP_FULL = 0.2;

export function token(style, name) {
  return style.getPropertyValue(name).trim();
}

export function buildPalette(style) {
  const ramp = document.createElement("canvas");
  ramp.width = 256;
  ramp.height = 1;
  const ctx = ramp.getContext("2d", { willReadFrequently: true });
  const gradient = ctx.createLinearGradient(0, 0, 256, 0);
  PALETTE_STOPS.forEach((stop, i) => gradient.addColorStop(stop, token(style, PALETTE_TOKENS[i])));
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, 256, 1);
  return new Uint32Array(ctx.getImageData(0, 0, 256, 1).data.buffer);
}

// Shared lane plumbing: backing-store size, one redraw per animation frame, axis and size subscriptions.
function mount(canvas, axis, paint) {
  let frame = 0;
  let dead = false;

  function draw() {
    frame = 0;
    // A draw queued before the canvas left the page would read an empty computed style.
    if (dead || !canvas.isConnected) return;
    const ratio = window.devicePixelRatio || 1;
    const box = canvas.getBoundingClientRect();
    const width = Math.max(1, Math.round(box.width * ratio));
    const height = Math.max(1, Math.round(box.height * ratio));
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, box.width, box.height);
    paint(ctx, box.width, box.height, getComputedStyle(canvas));
    // Key-up start and end, dashed, on every lane.
    ctx.save();
    ctx.setLineDash([3, 3]);
    ctx.strokeStyle = token(getComputedStyle(canvas), "--muted");
    ctx.lineWidth = 1;
    axis.marks.forEach((t) => {
      const x = Math.round(axis.toX(t, box.width)) + 0.5;
      if (x < 0 || x > box.width) return;
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, box.height);
      ctx.stroke();
    });
    ctx.restore();
  }

  const redraw = () => {
    if (!frame && !dead) frame = requestAnimationFrame(draw);
  };
  const unsubscribe = axis.subscribe(redraw);
  const observer = new ResizeObserver(redraw);
  observer.observe(canvas);
  redraw();
  return {
    redraw,
    destroy() {
      dead = true;
      unsubscribe();
      observer.disconnect();
      if (frame) cancelAnimationFrame(frame);
    },
  };
}

function label(ctx, text, x, y, style, align = "left") {
  ctx.font = `11px ${token(style, "--mono") || "monospace"}`;
  ctx.textAlign = align;
  ctx.textBaseline = "top";
  const width = ctx.measureText(text).width;
  ctx.fillStyle = token(style, "--wf-floor");
  ctx.globalAlpha = 0.6;
  ctx.fillRect(align === "right" ? x - width - 3 : x - 2, y - 1, width + 5, 14);
  ctx.globalAlpha = 1;
  ctx.fillStyle = "#fff";
  ctx.fillText(text, x, y);
}

// A spectrogram series is `{t0, dt, f0, f1, db, rows}`, rows of packed u8 (time down, frequency across). It is
// drawn with time across and frequency up. `ticks` are frequencies (Hz) to label.
export function spectrogramLane(canvas, axis, series, { ticks = [], unit = 1000, suffix = "kHz", timeRange } = {}) {
  const { t0, dt, f0, f1, rows } = series;
  let cached = null;

  function bitmap(style) {
    const signature = PALETTE_TOKENS.map((name) => token(style, name)).join();
    if (cached?.signature === signature) return cached.canvas;
    const palette = buildPalette(style);
    const columns = rows[0]?.length ?? 0;
    const offscreen = document.createElement("canvas");
    offscreen.width = Math.max(1, rows.length);
    offscreen.height = Math.max(1, columns);
    const ctx = offscreen.getContext("2d");
    const image = ctx.createImageData(offscreen.width, offscreen.height);
    const pixels = new Uint32Array(image.data.buffer);
    rows.forEach((row, x) => {
      for (let c = 0; c < columns; c++) pixels[(columns - 1 - c) * rows.length + x] = palette[row[c]];
    });
    ctx.putImageData(image, 0, 0);
    cached = { signature, canvas: offscreen };
    return offscreen;
  }

  return mount(canvas, axis, (ctx, width, height, style) => {
    ctx.fillStyle = token(style, "--wf-floor");
    ctx.fillRect(0, 0, width, height);
    if (rows.length) {
      const left = axis.toX(t0 - dt / 2, width);
      const right = axis.toX(t0 + (rows.length - 0.5) * dt, width);
      ctx.save();
      if (timeRange) {
        const start = axis.toX(timeRange.t0, width);
        const stop = axis.toX(timeRange.t1, width);
        ctx.beginPath();
        ctx.rect(start, 0, stop - start, height);
        ctx.clip();
      }
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(bitmap(style), left, 0, right - left, height);
      ctx.restore();
    }
    ctx.save();
    ctx.setLineDash([2, 4]);
    ctx.lineWidth = 1;
    ctx.strokeStyle = "#ffffff55";
    ticks.forEach((f) => {
      const y = Math.round(height * (1 - (f - f0) / (f1 - f0))) + 0.5;
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(width, y);
      ctx.stroke();
    });
    ctx.restore();
    let lastY = Infinity;
    ticks.forEach((f) => {
      const y = height * (1 - (f - f0) / (f1 - f0));
      // Skip a label that would sit on its neighbour (the phone's short audio lane).
      if (Math.abs(lastY - y) < 18) return;
      lastY = y;
      const text = `${f > 0 && f0 < 0 ? "+" : f < 0 ? "−" : ""}${Number(Math.abs(f / unit).toPrecision(4))} ${suffix}`;
      label(ctx, text, 3, Math.min(Math.max(y - 7, 1), height - 15), style);
    });
  });
}

function niceCeil(value) {
  if (value <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  return [1, 1.5, 2, 3, 4, 5, 7.5, 10].map((m) => m * power).find((v) => v >= value);
}

// The vertical range a trace lane will use, so the gutter can print it. A series with `zones` always shows the
// whole zone with room around it. A symmetric scale (deviation) fits the 99th percentile of |y|, so a one-sample
// click at the key-up's edge cannot flatten the rest; the lane clips what lies beyond.
export function traceScale(series, { symmetric = false, guides = [] } = {}) {
  const values = series.y.filter((v) => v != null);
  if (symmetric) {
    const sorted = values.map(Math.abs).sort((a, b) => a - b);
    const near = sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.99))] : 0;
    const zoneEdge = Math.max(0, ...(series.zones ?? []).flatMap((z) => [Math.abs(z.lo), Math.abs(z.hi)]));
    const guideEdge = Math.max(0, ...guides.map((guide) => Math.abs(guide.value)));
    const reach = niceCeil(Math.max(near * 1.15, zoneEdge * 1.5, guideEdge * 1.15, 1));
    return { lo: -reach, hi: reach };
  }
  const lo = values.reduce((a, b) => Math.min(a, b), 0);
  const hi = values.length ? values.reduce((a, b) => Math.max(a, b), -Infinity) : 0;
  return { lo, hi: niceCeil(Math.max(hi, 1) * 1.1) };
}

// Draw sampled traces, including irregular x/y pairs. Long regular series use a min/max envelope per pixel.
export function traceLane(canvas, axis, series, { scale = traceScale(series), unit = "", guides = [], markNegative = false } = {}) {
  const { t0, dt, x: times, y: values, zones = [] } = series;
  const { lo, hi } = scale;

  return mount(canvas, axis, (ctx, width, height, style) => {
    const yOf = (v) => height - ((v - lo) / (hi - lo)) * height;
    ctx.fillStyle = token(style, "--panel-alt");
    ctx.fillRect(0, 0, width, height);
    ctx.font = `11px ${token(style, "--mono") || "monospace"}`;
    ctx.textBaseline = "top";
    ctx.textAlign = "right";
    zones.forEach((zone) => {
      ctx.globalAlpha = 0.16;
      ctx.fillStyle = token(style, "--danger");
      // At a wide scale a +/-100 Hz zone is a hairline: keep it at least 6 px tall so it reads as a band.
      const mid = (yOf(zone.hi) + yOf(zone.lo)) / 2;
      const half = Math.max(3, (yOf(zone.lo) - yOf(zone.hi)) / 2);
      ctx.fillRect(0, mid - half, width, half * 2);
      ctx.globalAlpha = 0.7;
      ctx.strokeStyle = token(style, "--danger");
      ctx.setLineDash([4, 3]);
      [zone.lo, zone.hi].forEach((edge) => {
        ctx.beginPath();
        const edgeY = edge === zone.hi ? mid - half : mid + half;
        ctx.moveTo(0, Math.round(edgeY) + 0.5);
        ctx.lineTo(width, Math.round(edgeY) + 0.5);
        ctx.stroke();
      });
      ctx.setLineDash([]);
      ctx.globalAlpha = 1;
    });
    if (lo < 0 && hi > 0) {
      ctx.strokeStyle = token(style, "--line");
      ctx.beginPath();
      ctx.moveTo(0, Math.round(yOf(0)) + 0.5);
      ctx.lineTo(width, Math.round(yOf(0)) + 0.5);
      ctx.stroke();
    }
    const first = times ? 0 : Math.max(0, Math.floor((axis.view.t0 - t0) / dt) - 1);
    const last = times ? values.length - 1 : Math.min(values.length - 1, Math.ceil((axis.view.t1 - t0) / dt) + 1);
    const xOf = (i) => axis.toX(times ? times[i] : t0 + i * dt, width);
    ctx.strokeStyle = token(style, "--accent");
    ctx.lineWidth = 1.2;
    ctx.lineJoin = "round";
    const perPixel = (last - first) / width;
    ctx.beginPath();
    if (!times && perPixel > 2) {
      for (let px = 0; px < width; px++) {
        const a = Math.max(first, Math.ceil((axis.toT(px, width) - t0) / dt));
        const b = Math.min(last, Math.ceil((axis.toT(px + 1, width) - t0) / dt) - 1);
        let min = Infinity;
        let max = -Infinity;
        for (let i = a; i <= b; i++) {
          const v = values[i];
          if (v == null) continue;
          if (v < min) min = v;
          if (v > max) max = v;
        }
        if (min === Infinity) continue;
        ctx.moveTo(px + 0.5, yOf(min));
        ctx.lineTo(px + 0.5, Math.min(yOf(max), yOf(min) - 1));
      }
    } else {
      let pen = false;
      for (let i = first; i <= last; i++) {
        const v = values[i];
        if (v == null) {
          pen = false;
          continue;
        }
        const x = xOf(i);
        if (pen) ctx.lineTo(x, yOf(v));
        else ctx.moveTo(x, yOf(v));
        pen = true;
      }
    }
    ctx.stroke();
    if (markNegative) {
      ctx.strokeStyle = token(style, "--danger");
      ctx.beginPath();
      for (let i = first + 1; i <= last; i++) {
        const a = values[i - 1];
        const b = values[i];
        if (a == null || b == null || (a >= 0 && b >= 0)) continue;
        const x0 = xOf(i - 1);
        const x1 = xOf(i);
        const crossing = a < 0 && b < 0 ? x0 : x0 + (x1 - x0) * -a / (b - a);
        ctx.moveTo(a < 0 ? x0 : crossing, yOf(Math.min(a, 0)));
        ctx.lineTo(b < 0 ? x1 : crossing, yOf(Math.min(b, 0)));
      }
      ctx.stroke();
    }
    for (const guide of guides) {
      const y = Math.min(height - 1, Math.max(1, yOf(guide.value)));
      ctx.strokeStyle = token(style, guide.danger ? "--danger" : "--muted");
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(width, y);
      ctx.stroke();
      ctx.setLineDash([]);
      if (guide.label) label(ctx, guide.label, width - 5, Math.max(1, y - 15), style, "right");
    }
    // Zone names go on last, on a patch of the lane colour, so the trace never hides them.
    ctx.font = `11px ${token(style, "--mono") || "monospace"}`;
    ctx.textAlign = "right";
    ctx.textBaseline = "top";
    zones.forEach((zone) => {
      const text = `${zone.label ?? "zone"} ±${Math.abs(zone.hi)}${unit ? ` ${unit}` : ""}`;
      const room = yOf(zone.hi) >= 16;
      const y = room ? yOf(zone.hi) - 15 : yOf(zone.lo) + 3;
      const textWidth = ctx.measureText(text).width;
      ctx.fillStyle = token(style, "--panel-alt");
      ctx.fillRect(width - textWidth - 9, y - 1, textWidth + 7, 14);
      ctx.fillStyle = token(style, "--danger");
      ctx.fillText(text, width - 5, y);
    });
  });
}

// Bars for every step whose clipped share is over 1 %; full height is CLIP_FULL (20 %).
export function clipLane(canvas, axis, series) {
  const { t0, dt, y: values } = series;
  return mount(canvas, axis, (ctx, width, height, style) => {
    ctx.fillStyle = token(style, "--panel-alt");
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = token(style, "--band-on-air");
    const first = Math.max(0, Math.floor((axis.view.t0 - t0) / dt) - 1);
    const last = Math.min(values.length - 1, Math.ceil((axis.view.t1 - t0) / dt) + 1);
    let any = false;
    for (let i = first; i <= last; i++) {
      const v = values[i];
      if (v == null || v <= 0.01) continue;
      any = true;
      const x = axis.toX(t0 + i * dt, width);
      const w = Math.max(1.5, axis.toX(t0 + (i + 1) * dt, width) - x);
      const h = Math.max(3, Math.min(1, v / CLIP_FULL) * height);
      ctx.fillRect(x, height - h, w, h);
    }
    if (!any) {
      ctx.fillStyle = token(style, "--muted");
      ctx.font = `11px ${token(style, "--mono") || "monospace"}`;
      ctx.textBaseline = "middle";
      ctx.textAlign = "left";
      ctx.fillText("no clipping over 1 %", 6, height / 2);
    }
  });
}

// The time scale under the lanes, labelled in seconds from `origin` (the key-up start).
export function axisLane(canvas, axis, origin) {
  return mount(canvas, axis, (ctx, width, height, style) => {
    ctx.fillStyle = token(style, "--muted");
    ctx.strokeStyle = token(style, "--line");
    ctx.font = `11px ${token(style, "--mono") || "monospace"}`;
    ctx.textBaseline = "top";
    ctx.textAlign = "center";
    axis.ticks(width, origin).forEach(({ t, label: text }) => {
      const x = Math.round(axis.toX(t, width)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, 4);
      ctx.stroke();
      const half = ctx.measureText(text).width / 2;
      ctx.fillText(text, Math.min(Math.max(x, half + 1), width - half - 1), 5);
    });
  });
}

// Packet starts and ends are capture times. An old result with only a start gets a single stroke.
export function packetLane(canvas, axis, spans) {
  return mount(canvas, axis, (ctx, width, height, style) => {
    ctx.fillStyle = token(style, "--panel-alt");
    ctx.fillRect(0, 0, width, height);
    for (const { start, end } of spans) {
      const x = axis.toX(start, width);
      const right = end == null ? x : axis.toX(end, width);
      if (right < 0 || x > width) continue;
      ctx.fillStyle = token(style, end == null ? "--accent" : "--band-on-air");
      ctx.fillRect(x, height * 0.25, Math.max(2, right - x), height * 0.5);
      ctx.fillStyle = token(style, "--accent");
      ctx.fillRect(x, height * 0.25, 2, height * 0.5);
    }
  });
}

// Interval lane with the same capture coordinates and view changes as the canvas lanes.
export function voiceLane(strip, axis, runs) {
  const place = () => {
    runs.forEach((run, i) => {
      const left = Math.max(0, axis.toX(run.t0_s, 100));
      const right = Math.min(100, axis.toX(run.t1_s, 100));
      const bar = strip.children[i];
      bar.hidden = right <= left;
      if (bar.hidden) return;
      bar.style.left = `${left}%`;
      bar.style.right = `${100 - right}%`;
    });
  };
  place();
  return axis.subscribe(place);
}
