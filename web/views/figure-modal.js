import htm from "htm";
import { h } from "preact";
import { useEffect, useRef } from "preact/hooks";
import { signal } from "@preact/signals";

const html = htm.bind(h);

// Static figures (a picture, or a plot drawn once from a stored result) open larger in one shared modal on a native
// <dialog>. A figure marks itself with `enlargeable(spec)` and an `EnlargeButton`; a click anywhere on it opens the
// modal. The figures of the same card (`.acard`) are collected, in page order, when it opens, and the modal keeps that
// snapshot: a new analysis arriving while it is open changes nothing in it, because each spec was made from the
// revision its card showed.
//
// A spec is either `{title, kind: "canvas", ratio, draw(canvas, extra) -> mount}` (the card's own draw function,
// called again on a bigger canvas with `extra` options: a larger label font) or
// `{title, kind: "image", src, alt}` (an <img> source, never inlined).

const opened = signal(null);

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
  const found = [...card.querySelectorAll("[data-enlarge]")];
  const items = found.map((node) => node._enlarge).filter(Boolean);
  const index = Math.max(0, found.indexOf(element));
  const name = card.dataset?.analyser ?? "";
  const keyup = card.closest("[data-keyup]")?.dataset.keyup;
  const opener = element.querySelector("button.enlarge, button.acard-zoom");
  opened.value = { items, index, opener, subtitle: [name, keyup ? `key-up ${keyup}` : ""].filter(Boolean).join(" · ") };
}

// A small enlarge icon, shown on hover and focus (always on a touch screen). The figure's own click opens the modal.
export function EnlargeButton({ title }) {
  return html`<button type="button" class="enlarge" aria-label=${`Enlarge ${title}`} title="Enlarge">
    <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" focusable="false"><path d="M9.5 2H14v4.5M6.5 14H2V9.5M14 2 9 7M2 14l5-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>
  </button>`;
}

function Stage({ item, font }) {
  const canvas = useRef(null);
  useEffect(() => {
    if (item.kind !== "canvas" || !canvas.current) return undefined;
    const mount = item.draw(canvas.current, { font });
    return () => mount.destroy();
  }, [item]);
  if (item.kind === "canvas") {
    return html`<canvas ref=${canvas} role="img" class="figure-canvas" style=${`--ratio: ${item.ratio ?? 16 / 9}`}></canvas>`;
  }
  return html`<img class="figure-image" src=${item.src} alt=${item.alt ?? item.title}
    onLoad=${(event) => { const { naturalWidth: w, naturalHeight: ht, style } = event.currentTarget; style.setProperty("--nw", w); style.setProperty("--nh", ht); }} />`;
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
    if (closing?.opener?.isConnected) closing.opener.focus();
  };
  const onKeyDown = (event) => {
    if (!state || (event.key !== "ArrowLeft" && event.key !== "ArrowRight")) return;
    event.preventDefault();
    step(event.key === "ArrowRight" ? 1 : -1);
  };
  const item = state?.items[state.index];
  const total = state?.items.length ?? 0;
  const font = matchMedia("(max-width: 700px)").matches ? 12 : 14;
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
      <div class="figure-stage"><${Stage} key=${state.index} item=${item} font=${font} /></div>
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
