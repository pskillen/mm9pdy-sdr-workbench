// The Waterfall explorer (#/waterfall): one run's iq.u8 as captured, recomputed by the server for whatever window and
// width is on screen (api/runs/{project}/{run}/waterfall). Time runs up the side with the newest at the top, frequency
// along the bottom; Ctrl+wheel zooms time, Shift+wheel frequency, a drag pans, a pinch zooms both. The view, FFT size,
// row mode and colour scale live in the address, so a link reopens the same picture. Nothing is written to the run.
import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { attachGestures2d, createAxis } from "../plots/axis.js";
import { plotRect, stripPlot, waterfallPlot } from "../plots/waterfall-view.js";
import { loadSummary } from "../results-cache.js";
import {
  NFFTS, autoScale, buildAddress, cellAt, decodeLevels, keyupAt, keyupView, loadLock, lockLabel, neighbour, noteText,
  parseAddress, readout, requestPath, saveLock,
} from "../waterfall-model.js";
import { RunName, useRunRow } from "./run-header.js";

const html = htm.bind(h);
const KEEP_BODIES = 4;
const SETTLE_MS = 150;
const BAND_HZ = 35_000;
const HINT = "Point at the picture to read time, frequency and level.";
const RETRY_MS = [1000, 2000, 4000, 8000]; // a busy server is asked again for the newest view, slower each time

async function getJson(url, signal) {
  let response;
  try {
    response = await fetch(url, { signal });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("Could not reach the workbench. Check the connection and try again.");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(body.error ?? "Could not compute the waterfall."), { status: response.status });
  return body;
}

export function Waterfall({ query, phone }) {
  const address = parseAddress(query);
  if (!address.run) {
    return html`<section class="panel" aria-label="Waterfall">
      <div class="panel-head"><h2>Waterfall</h2></div>
      <p class="panel-note">Open a run's waterfall from its header (Bench, or a run opened from Runs) or from the RF lane of a key-up in the Inspector.</p>
    </section>`;
  }
  return html`<${Explorer} key=${query.toString()} address=${address} phone=${phone} />`;
}

function Explorer({ address, phone }) {
  const row = useRunRow(address.run);
  const [setup, setSetup] = useState({ status: "loading" });
  const rev = address.rev ?? row?.current_rev ?? null;
  useEffect(() => {
    if (row === undefined) return;
    if (row === null) {
      setSetup({ status: "error", message: "This run is not in the library." });
      return;
    }
    let live = true;
    const request = new AbortController();
    // A tiny whole-run view tells the page the run's length, span and tuning before it asks for a real one.
    const probe = getJson(`api/runs/${address.run}/waterfall?rows=16&cols=16`, request.signal);
    const summary = rev == null ? Promise.resolve({ keyups: [] }) : loadSummary(address.project, address.id, rev).catch(() => ({ keyups: [] }));
    Promise.all([probe, summary]).then(
      ([meta, found]) => live && setSetup({ status: "ready", meta, keyups: found.keyups ?? [], rev }),
      (error) => live && error.name !== "AbortError" && setSetup({ status: "error", message: error.message }),
    );
    return () => {
      live = false;
      request.abort();
    };
  }, [row?.id, row?.current_rev, rev]);

  return html`<section class="panel waterfall" aria-label="Waterfall">
    <div class="panel-head">
      <h2>Waterfall</h2>
      <span class="waterfall-run">${row && html`<${RunName} row=${row} />`}</span>
    </div>
    ${setup.status === "loading" && html`<p class="panel-note">Loading the capture…</p>`}
    ${setup.status === "error" && html`<p class="panel-note" role="alert">${setup.message}</p>`}
    ${setup.status === "ready" && html`<${Board} address=${address} phone=${phone} setup=${setup} />`}
  </section>`;
}

const round = (value) => Math.round(value);

function initialUi(address) {
  const stored = !address.scale && !address.nfft ? loadLock(localStorage) : null;
  const locked = address.lock && address.scale ? { ...address.scale, nfft: address.nfft } : stored;
  return {
    nfft: locked?.nfft ?? address.nfft,
    row: address.row,
    mode: locked ? "locked" : address.scale ? "manual" : "auto",
    scale: locked ? { lo: locked.lo, hi: locked.hi } : address.scale,
    flip: address.flip,
    note: "",
    readout: HINT,
    busy: true,
    autoLabel: "Auto",
    shown: address.scale ?? { lo: -100, hi: -20 },
    binHz: null,
  };
}

function Board({ address, phone, setup }) {
  const canvasRef = useRef(null);
  const stripRef = useRef(null);
  const control = useRef(null);
  const [ui, setUi] = useState(() => initialUi(address));

  useEffect(() => {
    const { meta, keyups } = setup;
    const canvas = canvasRef.current;
    const stripCanvas = stripRef.current;
    const run = address.run;
    const time = createAxis(0, meta.duration_s, [], { minSpan: 0.01 });
    const freq = createAxis(meta.span[0], meta.span[1], [], { minSpan: 20 });
    const S = { ...initialUi(address), k: address.k };
    const scene = { body: null, levels: null, scale: S.scale ?? { lo: -100, hi: -20 }, time, freq, flip: S.flip, keyups, cursor: null };
    const picture = waterfallPlot(canvas, scene);
    const strip = stripPlot(stripCanvas, scene);
    const bodies = new Map();
    let timer = 0;
    let abort = null;
    let retries = 0;
    let dead = false;

    const patch = (next) => {
      Object.assign(S, next);
      setUi((before) => ({ ...before, ...next }));
    };
    const redraw = () => {
      picture.redraw();
      strip.redraw();
    };

    // The view the page opened on: what the address says, else the key-up and its gap, else the whole run.
    const wholeRun = { t0: 0, t1: meta.duration_s, f0: meta.span[0], f1: meta.span[1] };
    const opened = (() => {
      if ([address.t0, address.t1, address.f0, address.f1].some((v) => v != null)) {
        return { t0: address.t0 ?? wholeRun.t0, t1: address.t1 ?? wholeRun.t1, f0: address.f0 ?? wholeRun.f0, f1: address.f1 ?? wholeRun.f1 };
      }
      return (address.k && keyupView(keyups, address.k, meta.duration_s)) || wholeRun;
    })();
    const goTo = (view) => {
      time.setView(view.t0, view.t1);
      freq.setView(view.f0, view.f1);
    };

    const writeAddress = () => {
      const state = {
        run, rev: setup.rev, k: S.k, t0: time.view.t0, t1: time.view.t1, f0: freq.view.t0, f1: freq.view.t1, nfft: S.nfft,
        row: S.row, scale: S.mode === "auto" ? null : S.scale, lock: S.mode === "locked", flip: S.flip,
      };
      history.replaceState(null, "", buildAddress(state));
    };

    function effectiveScale(entry) {
      if (S.mode !== "auto") return S.scale;
      const found = autoScale(entry.levels, entry.body);
      return { lo: Math.floor(found.lo), hi: Math.ceil(found.hi) };
    }

    function show(entry) {
      scene.body = entry.body;
      scene.levels = entry.levels;
      scene.scale = effectiveScale(entry);
      const next = { note: noteText(entry.body), busy: false, shown: scene.scale, binHz: entry.body.bin_hz };
      if (S.mode === "locked" && S.nfft == null) {
        // A lock without an FFT size (a hand-edited address) pins the size this picture was computed at.
        next.nfft = entry.body.nfft;
        saveLock(localStorage, { ...S.scale, nfft: next.nfft });
      }
      // The pointer has not moved but the cell under it has: read it again from the new picture.
      const cell = scene.cursor ? cellAt(entry.body, entry.levels, scene.cursor.t, scene.cursor.f) : null;
      if (scene.cursor) next.readout = cell ? readout(cell, entry.body, keyups) : HINT;
      if (S.nfft == null) next.autoLabel = `Auto: ${entry.body.nfft} · ${entry.body.bin_hz >= 100 ? entry.body.bin_hz.toFixed(0) : entry.body.bin_hz.toFixed(1)} Hz`;
      patch(next);
      redraw();
      writeAddress();
    }

    async function fetchView() {
      if (dead) return;
      const ratio = window.devicePixelRatio || 1;
      const area = plotRect(canvas.clientWidth, canvas.clientHeight);
      const cols = Math.min(2048, Math.max(16, Math.round(area.w * ratio)));
      const rows = Math.min(1200, Math.max(1, Math.round(area.h * ratio)));
      const url = requestPath(run, { t0: time.view.t0, t1: time.view.t1, f0: freq.view.t0, f1: freq.view.t1 }, { rows, cols, nfft: S.nfft, row: S.row });
      if (bodies.has(url)) {
        const kept = bodies.get(url);
        bodies.delete(url);
        bodies.set(url, kept);
        show(kept);
        return;
      }
      abort?.abort();
      abort = new AbortController();
      patch({ busy: true });
      try {
        const body = await getJson(url, abort.signal);
        const entry = { body, levels: decodeLevels(body) };
        bodies.set(url, entry);
        while (bodies.size > KEEP_BODIES) bodies.delete(bodies.keys().next().value);
        retries = 0;
        if (!dead) show(entry);
      } catch (error) {
        if (error.name === "AbortError" || dead) return;
        // The picture stays; the server's own sentence says why. A busy server is asked again for whatever view is
        // newest by then; a gesture meanwhile reschedules and starts the backoff over.
        patch({ busy: false, note: error.message });
        if (error.status === 503 && retries < RETRY_MS.length) {
          timer = setTimeout(fetchView, RETRY_MS[retries]);
          retries += 1;
        }
      }
    }
    const schedule = (delay = SETTLE_MS) => {
      clearTimeout(timer);
      retries = 0;
      timer = setTimeout(fetchView, delay);
    };

    const stopTime = time.subscribe(() => {
      redraw();
      schedule();
    });
    const stopFreq = freq.subscribe(() => {
      redraw();
      schedule();
    });

    // Pointer to time and frequency. The plot area is the canvas without its label gutters.
    const proxy = {
      getBoundingClientRect() {
        const box = canvas.getBoundingClientRect();
        const area = plotRect(box.width, box.height);
        return { left: box.left + area.x, top: box.top + area.y, width: area.w, height: area.h };
      },
    };
    const pointAt = (event) => {
      const box = proxy.getBoundingClientRect();
      const x = (event.clientX - box.left) / box.width;
      const y = (event.clientY - box.top) / box.height;
      if (!(x >= 0 && x <= 1 && y >= 0 && y <= 1)) return null;
      return {
        t: time.view.t0 + (S.flip ? y : 1 - y) * (time.view.t1 - time.view.t0),
        f: freq.view.t0 + x * (freq.view.t1 - freq.view.t0),
      };
    };
    const read = (point) => {
      scene.cursor = point;
      picture.redraw();
      const cell = point && scene.body ? cellAt(scene.body, scene.levels, point.t, point.f) : null;
      patch({ readout: cell ? readout(cell, scene.body, keyups) : HINT });
    };
    const onMove = (event) => read(pointAt(event));
    const onLeave = (event) => event.pointerType !== "touch" && read(null);
    canvas.addEventListener("pointermove", onMove);
    canvas.addEventListener("pointerleave", onLeave);
    const stopGestures = attachGestures2d(canvas, time, freq, {
      plot: proxy,
      flip: () => S.flip,
      onTap: (t, f) => read({ t, f }),
      onReset: () => goTo(opened),
    });

    const nearestKeyup = () => {
      const middle = (time.view.t0 + time.view.t1) / 2;
      const inside = keyupAt(keyups, middle);
      if (inside) return inside.n;
      return keyups.reduce((best, item) => (best == null || Math.abs(item.t0 - middle) < Math.abs(best.t0 - middle) ? item : best), null)?.n ?? null;
    };
    const showKeyup = (n) => {
      const view = keyupView(keyups, n, meta.duration_s);
      if (!view) return;
      S.k = n;
      time.setView(view.t0, view.t1);
      freq.setView(freq.view.t0, freq.view.t1); // frequency kept
    };
    const onKey = (event) => {
      const target = event.target;
      if (event.ctrlKey || event.metaKey || event.altKey || target.closest?.("input[type=number], input[type=text], select, textarea, [contenteditable]")) return;
      const middle = (time.view.t0 + time.view.t1) / 2;
      const second = (time.view.t1 - time.view.t0) * 0.1;
      const hertz = (freq.view.t1 - freq.view.t0) * 0.1;
      const newer = S.flip ? -1 : 1;
      let handled = true;
      if (event.key === "+" || event.key === "=") time.zoom(1.25, middle);
      else if (event.key === "-") time.zoom(0.8, middle);
      else if (event.key === "ArrowLeft") freq.pan(-hertz);
      else if (event.key === "ArrowRight") freq.pan(hertz);
      else if (event.key === "ArrowUp") time.pan(newer * second);
      else if (event.key === "ArrowDown") time.pan(-newer * second);
      else if (event.key === "[" || event.key === "]") {
        const current = S.k ?? nearestKeyup();
        const next = current == null ? null : neighbour(keyups, current, event.key === "[" ? -1 : 1);
        if (next != null) showKeyup(next);
      } else handled = false;
      if (handled) event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    const resize = new ResizeObserver(() => schedule(300));
    resize.observe(canvas);

    control.current = {
      whole: () => { S.k = null; goTo(wholeRun); },
      keyup: () => { const n = nearestKeyup(); if (n != null) { showKeyup(n); freq.setView(-BAND_HZ, BAND_HZ); } },
      band: () => freq.setView(-BAND_HZ, BAND_HZ),
      full: () => freq.setView(meta.span[0], meta.span[1]),
      flip: (on) => { patch({ flip: on }); scene.flip = on; redraw(); writeAddress(); },
      row: (value) => { patch({ row: value }); schedule(0); },
      nfft: (value) => { patch({ nfft: value }); schedule(0); },
      scale: (lo, hi) => {
        if (!(Number.isFinite(lo) && Number.isFinite(hi) && lo < hi)) return;
        const mode = S.mode === "locked" ? "locked" : "manual";
        patch({ mode, scale: { lo, hi }, shown: { lo, hi } });
        scene.scale = { lo, hi };
        if (mode === "locked") saveLock(localStorage, { lo, hi, nfft: S.nfft });
        redraw();
        writeAddress();
      },
      auto: () => {
        patch({ mode: "auto", scale: null });
        if (scene.body) {
          scene.scale = effectiveScale({ body: scene.body, levels: scene.levels });
          patch({ shown: scene.scale });
        }
        redraw();
        writeAddress();
      },
      lock: (on) => {
        if (on) {
          const found = { lo: round(scene.scale.lo), hi: round(scene.scale.hi) };
          const pinned = scene.body?.nfft ?? S.nfft;
          patch({ mode: "locked", scale: found, shown: found, nfft: pinned });
          scene.scale = found;
          saveLock(localStorage, { ...found, nfft: pinned });
        } else {
          patch({ mode: "manual" });
          saveLock(localStorage, null);
        }
        redraw();
        writeAddress();
      },
    };

    goTo(opened);
    schedule(0);
    return () => {
      dead = true;
      clearTimeout(timer);
      abort?.abort();
      stopTime();
      stopFreq();
      stopGestures();
      canvas.removeEventListener("pointermove", onMove);
      canvas.removeEventListener("pointerleave", onLeave);
      window.removeEventListener("keydown", onKey);
      resize.disconnect();
      picture.destroy();
      strip.destroy();
      control.current = null;
    };
  }, [setup]);

  const act = (name, ...args) => control.current?.[name](...args);
  const hasKeyups = setup.keyups.length > 0;
  const locked = ui.mode === "locked";
  const number = (field) => html`<input type="number" step="1" value=${round(ui.shown[field])} aria-label=${`Colour scale ${field === "lo" ? "low" : "high"} (dBFS)`}
    onChange=${(event) => act("scale", field === "lo" ? Number(event.target.value) : ui.shown.lo, field === "hi" ? Number(event.target.value) : ui.shown.hi)} />`;
  const presets = html`
    <button type="button" onClick=${() => act("whole")}>Whole run</button>
    <button type="button" disabled=${!hasKeyups} title=${hasKeyups ? undefined : "This run has no analysed key-ups"} onClick=${() => act("keyup")}>Key-up + gap</button>
    <button type="button" onClick=${() => act("band")}>±35 kHz</button>
    <button type="button" onClick=${() => act("full")}>Full width</button>`;
  const flip = html`<label class="wf-check"><input type="checkbox" checked=${ui.flip} onChange=${(event) => act("flip", event.target.checked)} /> Flip time</label>`;
  const lock = html`<label class="wf-check"><input type="checkbox" checked=${locked} onChange=${(event) => act("lock", event.target.checked)} /> Lock</label>`;
  // On the phone the readout sits above the picture: below it, a tap's reading would be under the tab bar.
  const readoutLine = html`<p class="wf-readout" aria-live="off">${ui.readout}</p>`;
  return html`<div class="wf-board">
    ${phone
      ? html`<details class="wf-sheet"><summary>Controls</summary><div class="wf-bar">${presets}${flip}${lock}</div></details>`
      : html`<div class="wf-bar">
        <span class="wf-group" role="group" aria-label="View">${presets}</span>
        <label class="wf-field">FFT
          <select value=${ui.nfft ?? "auto"} disabled=${locked} title=${locked ? "Unlock the colour scale to change the FFT size." : undefined}
            onChange=${(event) => act("nfft", event.target.value === "auto" ? null : Number(event.target.value))}>
            <option value="auto">${ui.autoLabel}</option>
            ${NFFTS.map((size) => html`<option value=${size}>${size}</option>`)}
          </select></label>
        <label class="wf-field">Rows
          <select value=${ui.row} onChange=${(event) => act("row", event.target.value)}>
            <option value="mean">Average</option><option value="max">Peak</option>
          </select></label>
        <span class="wf-group wf-colour" role="group" aria-label="Colour">Colour
          <button type="button" disabled=${locked || ui.mode === "auto"} onClick=${() => act("auto")}>Auto</button>
          ${number("lo")} to ${number("hi")} dBFS ${lock}
        </span>
        ${flip}
      </div>`}
    ${phone && readoutLine}
    <canvas class="wf-canvas" ref=${canvasRef} aria-label="Waterfall of the run" title="Ctrl+wheel zooms time · Shift+wheel zooms frequency"></canvas>
    <canvas class="wf-strip" ref=${stripRef} aria-label="Spectrum of the rows on screen"></canvas>
    ${!phone && readoutLine}
    <p class="wf-note" role="status">${ui.note}${locked && ui.binHz ? html`${ui.note ? " · " : ""}<strong class="wf-lock-label">${lockLabel(ui.shown, ui.binHz)}</strong>` : ""}</p>
  </div>`;
}
