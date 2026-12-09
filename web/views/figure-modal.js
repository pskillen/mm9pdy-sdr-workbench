import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { signal } from "@preact/signals";

const html = htm.bind(h);

// Static figures (a picture, or a plot drawn once from a stored result) open larger in one shared modal on a native
// <dialog>. A figure marks itself with `enlargeable(spec)` and an `EnlargeButton`; a click anywhere on it opens the
// modal. The figures of the same card (`.acard`) are collected, in page order, when it opens, and the modal keeps that
// snapshot: a new analysis arriving while it is open changes nothing in it, because each spec was made from the
// revision its card showed.
//
// A spec is either `{title, kind: "canvas", ratio, tall, draw(canvas, extra) -> mount}` (the card's own draw function,
// called again on a bigger canvas with `extra` options: a larger label font; `tall` lets a phone held upright use the
// height instead of `ratio`) or `{title, kind: "image", src, alt}` (an <img> source, never inlined).
//
// `ZoomView` shows one spec and is exported on its own: pinch (or ctrl-wheel) zooms about the fingers, one finger (or
// the mouse) pans when zoomed, double-tap goes between fit and 2.5x, and "Reset" returns. All of it stays inside the
// view; the page behind never zooms. A plot is transformed during the gesture, then redrawn at the zoomed size.
// `openFigureImage({src, title, subtitle})` opens one picture from anywhere, with no card around it, and
// `openFigureSpec({spec, subtitle})` one spec. A canvas spec with `readout` (the text shown until the pointer is on the
// plot) gets a line under the figure: its draw's `extra` also carries `onReadout(text)` for that line and
// `onNote(text)` for a note about the figure.

const opened = signal(null);
const MAX_ZOOM = 8; // a plot's top zoom; a picture's is twice its natural size
const BACKING_LIMIT = 4096; // most device pixels a plot's canvas may have on a side
const DOUBLE_TAP_ZOOM = 2.5;

// Props for a figure element (which also needs class "enlargeable"): where the spec lives, and the click that opens.
export function enlargeable(spec) {
  return {
    ref: (element) => { if (element) element._enlarge = spec; },
    "data-enlarge": "",
    onClick: (event) => {
      if (event.defaultPrevented || event.target.closest("a, input, select, textarea")) return;
      openFigure(event.currentTarget);
    },
  };
}

function openFigure(element) {
  const card = element.closest(".acard") ?? element.parentElement;
  // Specs and their elements stay paired, so the opened index is the figure's place among those that can open.
  const pairs = [...card.querySelectorAll("[data-enlarge]")].filter((node) => node._enlarge).map((node) => [node, node._enlarge]);
  if (pairs.length === 0) return;
  const index = Math.max(0, pairs.findIndex(([node]) => node === element));
  const name = card.dataset?.analyser ?? "";
  const keyup = card.closest("[data-keyup]")?.dataset.keyup;
  const opener = element.querySelector("button.enlarge, button.acard-zoom");
  opened.value = {
    items: pairs.map(([, spec]) => spec), index, opener, card, name, label: opener?.getAttribute("aria-label") ?? "",
    subtitle: [name, keyup ? `key-up ${keyup}` : ""].filter(Boolean).join(" · "),
  };
}

// Open one picture by its address, with no card around it (for a view that is not a card).
export function openFigureImage({ src, title, alt, subtitle = "", opener = null }) {
  opened.value = {
    items: [{ kind: "image", title, src, alt: alt ?? title }], index: 0, opener, card: null, name: "", label: "", subtitle,
  };
}

// Open one spec, with no card around it (for a figure that is not on a card, such as the Inspector's Expand).
export function openFigureSpec({ spec, subtitle = "", opener = null }) {
  opened.value = { items: [spec], index: 0, opener, card: null, name: "", label: "", subtitle };
}

// Focus goes back to the figure that opened the modal. If a newer revision re-drew it meanwhile, to the same figure in
// the card with the same analyser name, or failing that the card itself.
function restoreFocus(closing) {
  if (!closing) return;
  let target = closing.opener?.isConnected ? closing.opener : null;
  if (!target && closing.name) {
    const card = closing.card?.isConnected ? closing.card : document.querySelector(`[data-analyser="${CSS.escape(closing.name)}"]`);
    if (card) {
      target = [...card.querySelectorAll("button.enlarge, button.acard-zoom")].find((b) => b.getAttribute("aria-label") === closing.label) ?? card;
    }
  }
  if (!target) return;
  if (!target.matches("button, a, input, summary")) target.tabIndex = -1;
  target.focus();
}

// A small enlarge icon, shown on hover and focus (always on a touch screen). The figure's own click opens the modal.
export function EnlargeButton({ title }) {
  return html`<button type="button" class="enlarge" aria-label=${`Enlarge ${title}`} title="Enlarge">
    <span aria-hidden="true">⤢</span>
  </button>`;
}

const fontNow = () => (matchMedia("(max-width: 700px)").matches ? 12 : 14);
const clamp = (value, lo, hi) => Math.min(hi, Math.max(lo, value));

// One figure, zoomable. `item` is a spec (see above). The zoom lives in `view` (scale `s`, offset `tx`, `ty` from the
// centre) and is written straight to the element, so a gesture never waits for a render.
export function ZoomView({ item }) {
  const stage = useRef(null);
  const content = useRef(null);
  const view = useRef({ s: 1, tx: 0, ty: 0, layout: 1 });
  const [zoomed, setZoomed] = useState(false);
  const [font, setFont] = useState(fontNow);
  const [reading, setReading] = useState("");
  const [note, setNote] = useState("");

  // Rotating a phone (or resizing a window) across the phone width changes the label size.
  useEffect(() => {
    const query = matchMedia("(max-width: 700px)");
    const change = () => setFont(fontNow());
    query.addEventListener("change", change);
    return () => query.removeEventListener("change", change);
  }, []);

  useEffect(() => {
    if (item.kind !== "canvas" || !content.current) return undefined;
    const mount = item.draw(content.current, { font, onReadout: setReading, onNote: setNote });
    return () => mount.destroy();
  }, [item, font]);

  useEffect(() => {
    const el = stage.current;
    const node = content.current;
    const v = view.current;
    const points = new Map();
    let pinch = null;
    let last = null; // the one finger that pans
    let travelled = 0;
    let downAt = 0;
    let lastTap = null;
    let settle = 0;

    const size = () => {
      const w = node.offsetWidth / v.layout;
      const hh = node.offsetHeight / v.layout;
      return { sw: el.clientWidth, sh: el.clientHeight, w, h: hh };
    };
    const top = () => {
      const { w, h: hh } = size();
      if (item.kind === "canvas") {
        return Math.max(1, Math.min(MAX_ZOOM, BACKING_LIMIT / ((window.devicePixelRatio || 1) * Math.max(w, hh))));
      }
      const natural = node.naturalWidth > 0 ? node.naturalWidth : w;
      return Math.max(1, Math.min(16, (natural * 2) / w));
    };
    const fit = (s, tx, ty) => {
      const { sw, sh, w, h: hh } = size();
      const scale = clamp(s, 1, top());
      const ex = Math.max(0, (w * scale - sw) / 2);
      const ey = Math.max(0, (hh * scale - sh) / 2);
      return { s: scale, tx: clamp(tx, -ex, ex), ty: clamp(ty, -ey, ey) };
    };
    const apply = () => {
      node.style.transform = `translate(${v.tx}px, ${v.ty}px) scale(${v.s / v.layout})`;
      const now = v.s > 1.001;
      el.classList.toggle("is-zoomed", now);
      setZoomed(now);
    };
    const set = (next) => {
      Object.assign(v, next);
      apply();
    };
    // About the stage point (px, py): the content under it stays under it.
    const zoomAbout = (from, s, px, py) => {
      const { sw, sh } = size();
      const cx = px - sw / 2;
      const cy = py - sh / 2;
      const qx = (cx - from.tx) / from.s;
      const qy = (cy - from.ty) / from.s;
      return fit(s, cx - s * qx, cy - s * qy);
    };
    // A plot is redrawn at the zoomed size: its layout size grows to the scale and the transform goes back to 1.
    const commit = () => {
      if (v.s < 1.02) set({ s: 1, tx: 0, ty: 0 });
      if (item.kind === "canvas" && v.layout !== v.s) {
        v.layout = v.s;
        node.style.setProperty("--zoom", String(v.s));
        apply();
      }
    };
    const local = (event) => {
      const box = el.getBoundingClientRect();
      return { x: event.clientX - box.left, y: event.clientY - box.top };
    };
    const startPinch = () => {
      const [a, b] = [...points.values()];
      pinch = { d0: Math.hypot(a.x - b.x, a.y - b.y) || 1, m0: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }, from: { s: v.s, tx: v.tx, ty: v.ty } };
    };

    const down = (event) => {
      if (event.target.closest("button, a")) return;
      el.setPointerCapture?.(event.pointerId);
      points.set(event.pointerId, local(event));
      if (points.size === 1) {
        last = local(event);
        travelled = 0;
        downAt = event.timeStamp;
      } else {
        travelled = 99; // a second finger makes it a pinch, not a tap
        if (points.size === 2) startPinch();
      }
    };
    const move = (event) => {
      if (!points.has(event.pointerId)) return;
      const now = local(event);
      const before = points.get(event.pointerId);
      points.set(event.pointerId, now);
      travelled += Math.hypot(now.x - before.x, now.y - before.y);
      if (points.size >= 2 && pinch) {
        const [a, b] = [...points.values()];
        const s = pinch.from.s * (Math.hypot(a.x - b.x, a.y - b.y) / pinch.d0);
        const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
        // The content point that was under the first midpoint follows the midpoint as it moves.
        const { sw, sh } = size();
        const qx = (pinch.m0.x - sw / 2 - pinch.from.tx) / pinch.from.s;
        const qy = (pinch.m0.y - sh / 2 - pinch.from.ty) / pinch.from.s;
        const scale = clamp(s, 1, top());
        set(fit(scale, mid.x - sw / 2 - scale * qx, mid.y - sh / 2 - scale * qy));
      } else if (points.size === 1 && last && v.s > 1) {
        set(fit(v.s, v.tx + now.x - last.x, v.ty + now.y - last.y));
      }
      if (points.size === 1) last = now;
    };
    const up = (event) => {
      if (!points.has(event.pointerId)) return;
      const at = points.get(event.pointerId);
      points.delete(event.pointerId);
      if (points.size === 1) {
        pinch = null;
        last = [...points.values()][0];
      }
      if (points.size > 0) return;
      pinch = null;
      last = null;
      const tapped = event.type === "pointerup" && travelled < 10 && event.timeStamp - downAt < 350;
      if (tapped && lastTap && event.timeStamp - lastTap.time < 400 && Math.hypot(at.x - lastTap.x, at.y - lastTap.y) < 40) {
        lastTap = null;
        const target = v.s > 1.05 ? fit(1, 0, 0) : zoomAbout(v, DOUBLE_TAP_ZOOM, at.x, at.y);
        set(target);
      } else if (tapped) {
        lastTap = { time: event.timeStamp, x: at.x, y: at.y };
      }
      commit();
    };
    const wheel = (event) => {
      if (!event.ctrlKey) return; // a plain wheel is the page's: it never zooms
      event.preventDefault();
      const at = local(event);
      set(zoomAbout(v, v.s * Math.exp(-event.deltaY * 0.01), at.x, at.y));
      clearTimeout(settle);
      settle = setTimeout(commit, 160);
    };
    const reset = () => {
      set({ s: 1, tx: 0, ty: 0 });
      commit();
    };
    el.addEventListener("pointerdown", down);
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
    el.addEventListener("wheel", wheel, { passive: false });
    el.addEventListener("zoom-reset", reset);
    return () => {
      clearTimeout(settle);
      el.removeEventListener("pointerdown", down);
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", up);
      el.removeEventListener("wheel", wheel);
      el.removeEventListener("zoom-reset", reset);
    };
  }, [item]);

  const shown = item.kind === "canvas"
    ? html`<canvas ref=${content} role="img" class=${"figure-canvas" + (item.tall ? " is-tall" : "")} style=${`--ratio: ${item.ratio ?? 16 / 9}`}></canvas>`
    : html`<img ref=${content} class="figure-image" src=${item.src} alt=${item.alt ?? item.title} draggable="false"
        onLoad=${(event) => {
          // An SVG with no width and height reports 0: use the box it was given, or a plain minimum.
          const img = event.currentTarget;
          img.style.setProperty("--nw", String(img.naturalWidth || img.offsetWidth || 300));
          img.style.setProperty("--nh", String(img.naturalHeight || img.offsetHeight || 150));
        }} />`;
  return html`<div class="figure-stage" ref=${stage}>
    ${shown}
    ${zoomed && html`<button type="button" class="figure-reset" onClick=${() => stage.current.dispatchEvent(new Event("zoom-reset"))}>Reset</button>`}
  </div>
  ${item.readout && html`<div class="figure-readings">
    <output class=${"figure-readout" + (reading ? "" : " is-idle")}>${reading || item.readout}</output>
    ${note && html`<p class="figure-note">${note}</p>`}
  </div>`}`;
}

export function FigureModal() {
  const dialog = useRef(null);
  const state = opened.value;
  const open = Boolean(state);

  useEffect(() => {
    const element = dialog.current;
    if (open && !element.open) element.showModal();
    if (!open && element.open) element.close();
  }, [open]);

  const step = (by) => {
    const next = state.index + by;
    if (state && next >= 0 && next < state.items.length) opened.value = { ...state, index: next };
  };
  // Esc, the close buttons and a click on the backdrop all end here; focus goes back to the figure that opened it.
  const onClose = () => {
    const closing = opened.value;
    opened.value = null;
    restoreFocus(closing);
  };
  const onKeyDown = (event) => {
    if (!state || (event.key !== "ArrowLeft" && event.key !== "ArrowRight")) return;
    event.preventDefault();
    step(event.key === "ArrowRight" ? 1 : -1);
  };
  const item = state?.items[state.index];
  const total = state?.items.length ?? 0;
  return html`<dialog ref=${dialog} class="figure-dialog" aria-labelledby="figure-title" onClose=${onClose} onKeyDown=${onKeyDown}
    onClick=${(event) => { if (event.target === dialog.current) dialog.current.close(); }}>
    ${item && html`<div class="figure-box">
      <header class="figure-head">
        <div class="figure-names">
          <h2 id="figure-title">${item.title}</h2>
          ${state.subtitle && html`<p class="figure-sub">${state.subtitle}</p>`}
        </div>
        <button type="button" class="figure-close figure-x" aria-label="Close" onClick=${() => dialog.current.close()}>×</button>
      </header>
      <${ZoomView} key=${state.index} item=${item} />
      <footer class="figure-foot">
        <button type="button" class="figure-step" aria-label="Previous figure" disabled=${state.index === 0} onClick=${() => step(-1)}>←</button>
        <span class="figure-count" role="status">${total > 1 ? `${state.index + 1} of ${total}` : ""}</span>
        ${item.kind === "image" && html`<a class="button-link figure-original" href=${item.src} target="_blank" rel="noopener">Open original</a>`}
        <button type="button" class="figure-step" aria-label="Next figure" disabled=${state.index >= total - 1} onClick=${() => step(1)}>→</button>
        <button type="button" class="figure-close figure-done" onClick=${() => dialog.current.close()}>Close</button>
      </footer>
    </div>`}
  </dialog>`;
}
