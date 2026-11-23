import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { alignerOutline, fitLongEdge, fitScale, frameToScreenBox } from "../screen-model.js";
import { deviceLabel } from "../ws.js";

// What the screen log's panel and the phone's sheets share: the shot requests and the aligner (the photo under the
// screen outline). Neither imports the other, so the two views can import this without a cycle.

const html = htm.bind(h);
const DOES_NOT_FIT = "The screen's outline does not fit in the photo. Move or zoom the photo so the whole box is on it.";
const enc = encodeURIComponent;

/** The reader status line the desktop panel and the phone's capture and review sheets share. */
export function readerLine(reader) {
  return (
    reader?.problem ??
    (reader?.engine?.startsWith("anthropic:")
      ? "Read by the Claude API: photos leave this computer"
      : reader?.label
        ? `Read by ${reader.label}`
        : "")
  );
}

export function stepShotPath(uid, tail) {
  return `/api/runs/current/steps/${enc(uid)}/shots${tail}`;
}

/**
 * Send one shot: the JPEG with the outline's box in it (`box` is {sx, sy, sw, sh, fw, fh}) and the zoom used. Answers
 * {ok} or {ok: false, error, kept?, network?}: `kept` means the step is finished and the server kept the photo as an
 * orphan, `network` that the request never got an answer (worth sending again: the server dedupes by `clientId`).
 */
export const limits = { uploadMs: 30000 }; // a request with no answer by then is given up and sent again later

export async function uploadShot({ uid, name, blob, box, clientId, zoom = 1 }) {
  const params = new URLSearchParams({
    field: name,
    client_id: clientId,
    sx: String(Math.round(box.sx)),
    sy: String(Math.round(box.sy)),
    sw: String(Math.round(box.sw)),
    sh: String(Math.round(box.sh)),
    fw: String(box.fw),
    fh: String(box.fh),
    zoom: Number(zoom).toFixed(1),
    device: deviceLabel(),
  });
  let response;
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), limits.uploadMs);
  try {
    response = await fetch(stepShotPath(uid, `?${params}`), {
      method: "POST",
      headers: { "Content-Type": "image/jpeg" },
      body: blob,
      signal: stop.signal,
    });
  } catch {
    return { ok: false, network: true, error: "Could not reach the workbench. Try again." };
  } finally {
    clearTimeout(timer);
  }
  let data = {};
  try {
    data = await response.json();
  } catch {
    // keep plain message
  }
  if (response.status === 409 && data.kept) {
    return { ok: false, kept: true, status: 409, error: data.error || "This step is finished, but the photo was kept." };
  }
  if (!response.ok) {
    const words = { 413: "That photo is too large.", 422: "Could not add that photo." };
    return { ok: false, status: response.status, error: data.error || words[response.status] || "Could not add that photo." };
  }
  return { ok: true, data };
}

export async function shotsJson(path, init) {
  let response;
  try {
    response = await fetch(path, init);
  } catch {
    return { ok: false, error: "Could not reach the workbench. Try again.", data: {} };
  }
  let data = {};
  try {
    data = await response.json();
  } catch {
    // plain message below
  }
  if (response.ok) return { ok: true, data };
  if (response.status === 409 && data.stale) return { ok: false, stale: true, data };
  return { ok: false, error: data.error || "Could not do that. Try again.", data, status: response.status };
}

// -- the aligner --

function OutlineSvg({ preset, box }) {
  const [pw] = preset.size;
  const scale = box.w / pw;
  const ignore = preset.ignore ?? [];
  const regions = preset.regions ?? [];
  const rows = preset.rows;
  return html`<svg class="scr-outline" viewBox=${"0 0 " + box.w + " " + box.h} aria-hidden="true">
    <rect x="0" y="0" width=${box.w} height=${box.h} fill="none" stroke="var(--accent)" stroke-width="2" />
    ${ignore.map(
      (item) => html`<rect key=${item.name} x=${item.box[0] * scale} y=${item.box[1] * scale}
        width=${item.box[2] * scale} height=${item.box[3] * scale} class="scr-ignore" />`,
    )}
    ${regions.map(
      (item) => html`<rect key=${item.name} x=${item.box[0] * scale} y=${item.box[1] * scale}
        width=${item.box[2] * scale} height=${item.box[3] * scale} fill="none" stroke="var(--accent)" opacity="0.6" />`,
    )}
    ${rows &&
    Array.from({ length: rows.count }, (_, i) => {
      const y = (rows.first_y + i * rows.pitch) * scale;
      return html`<line key=${i} x1="0" x2=${box.w} y1=${y} y2=${y} class="scr-rule" />`;
    })}
  </svg>`;
}

const clampScale = (value) => Math.min(6, Math.max(0.3, value));

// The photo under the screen outline. Drag to move, wheel / pinch / the buttons / + and - to zoom, arrows to nudge.
// A modal dialog: Escape cancels, and Add and Cancel stay in reach on a short window.
export function Aligner({ image, preset, clientId, onUpload, onClose }) {
  const dialog = useRef(null);
  const boxRef = useRef(null);
  const [size, setSize] = useState({ w: 320, h: 240 });
  const [view, setViewState] = useState({ scale: 1, x: 0, y: 0 });
  const viewRef = useRef(view);
  const measured = useRef(false);
  const pointers = useRef(new Map());
  const gesture = useRef(null);
  const [sending, setSending] = useState(false);
  const busy = useRef(false); // set at once, before any await, so a second tap on Add does nothing
  const [problem, setProblem] = useState("");

  function setView(next) {
    viewRef.current = next;
    setViewState(next);
  }

  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  useEffect(() => {
    const node = boxRef.current;
    if (!node) return;
    const watch = new ResizeObserver(() => {
      const rect = node.getBoundingClientRect();
      if (!rect.width) return;
      setSize({ w: rect.width, h: rect.height });
      if (!measured.current) {
        measured.current = true;
        setView({ scale: fitScale(rect.width, rect.height, image.width, image.height, preset.size), x: 0, y: 0 });
      }
    });
    watch.observe(node);
    return () => watch.disconnect();
  }, []);

  const outline = alignerOutline(size.w, size.h, preset.size);
  const base = Math.min(size.w / image.width, size.h / image.height) * view.scale;

  function zoomBy(factor) {
    const now = viewRef.current;
    setView({ ...now, scale: clampScale(now.scale * factor) });
  }

  function rebase() {
    const points = [...pointers.current.values()];
    const now = viewRef.current;
    if (points.length === 1) {
      gesture.current = { kind: "drag", px: points[0].x, py: points[0].y, x: now.x, y: now.y };
    } else if (points.length >= 2) {
      const [a, b] = points;
      gesture.current = {
        kind: "pinch",
        d: Math.hypot(a.x - b.x, a.y - b.y) || 1,
        scale: now.scale,
        mx: (a.x + b.x) / 2,
        my: (a.y + b.y) / 2,
        x: now.x,
        y: now.y,
      };
    } else {
      gesture.current = null;
    }
  }

  function onPointerDown(event) {
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      // a pointer the browser no longer has: the gesture still works from the move events
    }
    rebase();
  }

  function onPointerMove(event) {
    if (!pointers.current.has(event.pointerId)) return;
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    const move = gesture.current;
    if (!move) return;
    const points = [...pointers.current.values()];
    if (move.kind === "drag") {
      setView({ ...viewRef.current, x: move.x + points[0].x - move.px, y: move.y + points[0].y - move.py });
    } else {
      const [a, b] = points;
      setView({
        scale: clampScale((move.scale * (Math.hypot(a.x - b.x, a.y - b.y) || 1)) / move.d),
        x: move.x + (a.x + b.x) / 2 - move.mx,
        y: move.y + (a.y + b.y) / 2 - move.my,
      });
    }
  }

  function onPointerUp(event) {
    pointers.current.delete(event.pointerId);
    rebase();
  }

  function onKeyDown(event) {
    const step = event.shiftKey ? 32 : 8;
    const now = viewRef.current;
    const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (moves[event.key]) {
      setView({ ...now, x: now.x + moves[event.key][0], y: now.y + moves[event.key][1] });
    } else if (event.key === "+" || event.key === "=") {
      zoomBy(1.1);
    } else if (event.key === "-" || event.key === "_") {
      zoomBy(0.9);
    } else {
      return;
    }
    event.preventDefault();
  }

  async function add() {
    if (busy.current) return;
    busy.current = true;
    setProblem("");
    const now = viewRef.current;
    const [outW, outH] = fitLongEdge(image.width, image.height);
    const canvas = document.createElement("canvas");
    canvas.width = outW;
    canvas.height = outH;
    canvas.getContext("2d").drawImage(image, 0, 0, outW, outH);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
    if (!blob) {
      busy.current = false;
      setProblem("Could not prepare that photo");
      return;
    }
    const box = frameToScreenBox({
      containerW: size.w,
      containerH: size.h,
      natW: image.width,
      natH: image.height,
      scale: now.scale,
      tx: now.x,
      ty: now.y,
      presetSize: preset.size,
      outW,
      outH,
    });
    if (box.sx < -1 || box.sy < -1 || box.sx + box.sw > box.fw + 1 || box.sy + box.sh > box.fh + 1) {
      busy.current = false;
      setProblem(DOES_NOT_FIT);
      return;
    }
    setSending(true);
    const answer = await onUpload(blob, { ...box, sx: Math.max(0, box.sx), sy: Math.max(0, box.sy) }, clientId);
    if (!answer.ok) {
      busy.current = false;
      setSending(false);
      setProblem(answer.error);
    }
  }

  return html`<dialog ref=${dialog} class="scr-aligner-dialog" aria-labelledby="scr-aligner-title"
    onClose=${onClose} onCancel=${(event) => sending && event.preventDefault()}>
    <h2 id="scr-aligner-title">Line up the screen</h2>
    <p class="rstep-hint">Drag the photo and scroll, pinch or use + and − to zoom until the radio screen sits in the box.</p>
    <div ref=${boxRef} class="scr-aligner" tabIndex="0" role="application" aria-label="Photo and screen outline"
      onWheel=${(event) => {
        event.preventDefault();
        zoomBy(event.deltaY > 0 ? 0.92 : 1.08);
      }}
      onKeyDown=${onKeyDown}
      onPointerDown=${onPointerDown} onPointerMove=${onPointerMove} onPointerUp=${onPointerUp}
      onPointerCancel=${onPointerUp}>
      <img class="scr-aligner-photo" src=${image.src} alt="" draggable="false"
        style=${{
          transform: "translate(calc(-50% + " + view.x + "px), calc(-50% + " + view.y + "px)) scale(" + base + ")",
          width: image.width + "px",
          height: image.height + "px",
        }} />
      <div class="scr-aligner-frame" style=${{
        left: outline.x + "px",
        top: outline.y + "px",
        width: outline.w + "px",
        height: outline.h + "px",
      }}>
        <${OutlineSvg} preset=${preset} box=${{ w: outline.w, h: outline.h }} />
      </div>
    </div>
    ${problem && html`<p class="rstep-error" role="alert">${problem}</p>`}
    <div class="rstep-actions scr-aligner-actions">
      <button type="button" class="scr-zoom" aria-label="Zoom out" disabled=${sending} onClick=${() => zoomBy(0.9)}>−</button>
      <button type="button" class="scr-zoom" aria-label="Zoom in" disabled=${sending} onClick=${() => zoomBy(1.1)}>+</button>
      <button type="button" class="primary" disabled=${sending} onClick=${add}>${sending ? "Sending…" : "Add"}</button>
      <button type="button" disabled=${sending} onClick=${() => dialog.current?.close()}>Cancel</button>
    </div>
  </dialog>`;
}

