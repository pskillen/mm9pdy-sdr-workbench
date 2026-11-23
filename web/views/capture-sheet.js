import { effect, signal } from "@preact/signals";
import htm from "htm";
import { h } from "preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { CameraError, CameraStream, zoomLabel } from "../camera.js";
import {
  bandCrop,
  captureOutline,
  needsCheck,
  newClientId,
  rowsOfShot,
  rowsView,
  shotMark,
  shotMarkChar,
  shotMarkTitle,
  shotRowRange,
  unresolvedChoices,
} from "../screen-model.js";
import { conn, screenDraft } from "../state.js";
import { mmss } from "./clock.js";
import { openFigureImage } from "./figure-modal.js";
import { useCapture } from "./freerun.js";
import { Aligner, readerLine, shotsJson, stepShotPath, uploadShot } from "./screen-shared.js";

const html = htm.bind(h);
const enc = encodeURIComponent;
const CHIPS = [1, 1.5, 2, 3];
const MAX_PENDING = 10;
const RETRY_MS = 3000;
const FLASH_MS = 120;
const KEPT = "This step is finished. The last screen was kept in the run folder.";

// -- the upload queue: one shot at a time, in the order taken, kept in memory --
// A shot is queued the moment Capture is pressed and sent at once. A request that gets no answer (offline, the server
// restarting) stays queued and is sent again when the socket reconnects and every few seconds; the server answers a
// repeated `client_id` with the shot it already has, so a retry never makes a second one.

export const sendQueue = signal([]); // {clientId, uid, name, blob, box, zoom, url, state: "queued" | "sending"}
export const captureNotice = signal(""); // a line the run column shows after the sheet closed on its own
let pumping = false;
let retryTimer = 0;
const landed = new Set(); // client ids the server answered ok to: Submit waits until the draft shows them

const patchItem = (clientId, change) => {
  sendQueue.value = sendQueue.peek().map((item) => (item.clientId === clientId ? { ...item, ...change } : item));
};

function release(items) {
  for (const item of items) URL.revokeObjectURL(item.url);
}

function dropItems(keep) {
  const gone = sendQueue.peek().filter((item) => !keep(item));
  release(gone);
  sendQueue.value = sendQueue.peek().filter(keep);
}

function scheduleRetry() {
  clearTimeout(retryTimer);
  retryTimer = setTimeout(() => {
    retryTimer = 0;
    void pump();
  }, RETRY_MS);
}

async function pump() {
  if (pumping) return;
  pumping = true;
  try {
    for (;;) {
      const next = sendQueue.peek().find((item) => item.state === "queued");
      if (!next) break;
      patchItem(next.clientId, { state: "sending" });
      const answer = await uploadShot({
        uid: next.uid,
        name: next.name,
        blob: next.blob,
        box: next.box,
        clientId: next.clientId,
        zoom: next.zoom,
      });
      if (answer.ok) {
        landed.add(next.clientId);
        dropItems((item) => item.clientId !== next.clientId);
      } else if (answer.network || answer.status >= 500) {
        patchItem(next.clientId, { state: "queued" });
        scheduleRetry();
        break;
      } else if (answer.kept) {
        // The step is finished: this screen is kept in the run folder. The step's other waiting screens go the same
        // way, one by one, so none is lost without the server having it.
        dropItems((item) => item.clientId !== next.clientId);
        captureNotice.value = KEPT;
      } else {
        dropItems((item) => item.clientId !== next.clientId);
        captureNotice.value = answer.error;
      }
    }
  } finally {
    pumping = false;
  }
}

/**
 * Before Submit log: send what still waits for this step and wait until the draft shows it. Answers "" when nothing is
 * left, or the words for the owner when a screen could not be sent (the log is then not submitted).
 */
export async function flushShots(uid) {
  const mine = () => sendQueue.peek().filter((item) => item.uid === uid);
  const ids = mine().map((item) => item.clientId);
  if (!ids.length) return "";
  captureNotice.value = "";
  void pump();
  while (mine().length) {
    if (!pumping) {
      const left = mine().length; // nothing is sending and some wait: the connection is down
      return `${left} ${left === 1 ? "screen has" : "screens have"} not been sent yet. Check the connection, then press Submit log again.`;
    }
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  const lost = ids.filter((id) => !landed.has(id));
  if (lost.length) return captureNotice.peek() || "A screen could not be added, so the log was not submitted.";
  const shown = (id) =>
    screenDraft.peek()?.uid === uid &&
    Object.values(screenDraft.peek().fields ?? {}).some((field) => field.shots?.some((shot) => shot.client_id === id));
  const deadline = performance.now() + 3000;
  while (!ids.every(shown) && performance.now() < deadline) await new Promise((resolve) => setTimeout(resolve, 25));
  for (const id of ids) landed.delete(id);
  return "";
}

export function enqueueShot(item) {
  sendQueue.value = [...sendQueue.peek(), { ...item, state: "queued", url: URL.createObjectURL(item.blob) }];
  void pump();
}

effect(() => {
  if (conn.value === "open" && sendQueue.peek().length) void pump(); // the socket is back: send what waits
});
window.addEventListener("online", () => void pump());
window.addEventListener("beforeunload", (event) => {
  if (!sendQueue.peek().length) return;
  event.preventDefault();
  event.returnValue = "";
});

// -- small pieces --

// A sheet is a modal dialog: nothing behind it can be reached or focused, Escape goes back a step, and the stop and
// aligner dialogs open over it.
function SheetDialog({ label, onEscape, className = "", children }) {
  const dialog = useRef(null);
  useLayoutEffect(() => {
    const node = dialog.current;
    document.documentElement.classList.add("has-sheet");
    node.showModal();
    return () => {
      document.documentElement.classList.remove("has-sheet");
      try {
        node.close();
      } catch {
        // already gone
      }
    };
  }, []);
  return html`<dialog ref=${dialog} class=${"cap-sheet " + className} aria-label=${label}
    onCancel=${(event) => {
      event.preventDefault();
      onEscape();
    }}>${children}</dialog>`;
}

function Header({ back, onBack, kicker, title, onStop }) {
  return html`<header class="cap-head">
    <button type="button" class="cap-back" onClick=${onBack}><span aria-hidden="true">‹</span> ${back}</button>
    <div class="cap-title"><span class="cap-kicker">${kicker}</span><strong>${title}</strong></div>
    <button type="button" class="danger cap-stop" disabled=${conn.value !== "open"} onClick=${onStop}><span aria-hidden="true">■</span> Stop…</button>
  </header>`;
}

function RunLine({ run }) {
  const { current, recording } = useCapture();
  const active = ["starting", "recording"].includes(recording?.state);
  const hz = current?.frequency_hz;
  return html`<p class="cap-run" role="status">
    ${active && html`<span class="cap-rec"><span aria-hidden="true">●</span> REC ${mmss(recording.elapsed_s ?? 0)}</span>`}
    ${hz ? html`<span>${(hz / 1e6).toFixed(3)} MHz</span>` : null}
    <span class="cap-run-step">step ${run.index + 1} of ${run.total}</span>
  </p>`;
}

function Notice({ text, onClear }) {
  if (!text) return null;
  return html`<div class="cap-toast" role="alert"><span>${text}</span>
    <button type="button" aria-label="Dismiss" onClick=${onClear}>✕</button></div>`;
}

// -- the outline over the camera --

function Overlay({ preset, size, outline }) {
  if (!size.w || !size.h) return null;
  const [pw] = preset.size;
  const ox = outline.x * size.w;
  const oy = outline.y * size.h;
  const ow = outline.w * size.w;
  const oh = outline.h * size.h;
  const k = ow / pw;
  const rows = preset.rows;
  const region = (preset.regions ?? []).find((item) => item.name === "rows") ?? (preset.regions ?? [])[0];
  const tick = Math.max(10, Math.min(18, ow / 12));
  const corner = (cx, cy, dx, dy) => `M${cx} ${cy + dy * tick}V${cy}H${cx + dx * tick}`;
  return html`<svg class="cap-overlay" viewBox=${`0 0 ${size.w} ${size.h}`} aria-hidden="true" data-outline=${`${ox},${oy},${ow},${oh}`}>
    <defs>
      <pattern id="cap-hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <line x1="0" y1="0" x2="0" y2="7" stroke="#fff" stroke-width="2.5" />
      </pattern>
    </defs>
    <path fill-rule="evenodd" fill="rgba(0,0,0,.4)"
      d=${`M0 0H${size.w}V${size.h}H0Z M${ox} ${oy}H${ox + ow}V${oy + oh}H${ox}Z`} />
    ${(preset.ignore ?? []).map((item) => {
      const [bx, by, bw, bh] = item.box;
      return html`<g key=${item.name}>
        <rect x=${ox + bx * k} y=${oy + by * k} width=${bw * k} height=${bh * k} fill="url(#cap-hatch)" opacity="0.35" />
        <text x=${ox + (bx + bw) * k - 4} y=${oy + (by + bh) * k - 4} text-anchor="end" class="cap-label">${item.name} · ignored</text>
      </g>`;
    })}
    ${region && html`<rect x=${ox + region.box[0] * k} y=${oy + region.box[1] * k} width=${region.box[2] * k}
      height=${region.box[3] * k} fill="none" stroke="#4de0e3" stroke-width="2" />`}
    ${rows && Array.from({ length: rows.count }, (_, index) => {
      const y = oy + (rows.first_y + index * rows.pitch) * k;
      const badge = rows.badge?.box;
      return html`<g key=${index}>
        ${index > 0 && html`<line x1=${ox} x2=${ox + ow} y1=${y} y2=${y} stroke="#4de0e3" stroke-dasharray="3 4" opacity="0.8" />`}
        ${badge && html`<rect x=${ox + badge[0] * k} y=${y + badge[1] * k} width=${badge[2] * k} height=${badge[3] * k}
          fill="none" stroke="#4de0e3" stroke-dasharray="2 2" />`}
        <text x=${ox + (badge ? badge[0] + badge[2] / 2 : 8) * k} y=${y + ((badge ? badge[1] + badge[3] : 16) - 3) * k}
          text-anchor="middle" class="cap-label cap-rownum">${index + 1}</text>
      </g>`;
    })}
    <path d=${[corner(ox, oy, 1, 1), corner(ox + ow, oy, -1, 1), corner(ox, oy + oh, 1, -1), corner(ox + ow, oy + oh, -1, -1)].join("")}
      fill="none" stroke="#fff" stroke-width="3" stroke-linecap="square" />
  </svg>`;
}

// -- what the frame says when there is no picture --

const SECURE_HTTP = "Open the https link from Pair phone on the computer (install the workbench certificate once), or use Take a photo below.";
const SECURE_TLS = "This browser does not trust the workbench certificate yet. Install it from the banner on the Run page, or use Take a photo below.";

function FrameState({ state, onRetry, onPhoto }) {
  if (state.status === "ready" || state.status === "idle") return null;
  const { status, kind } = state;
  if (status === "starting" || status === "slow") {
    return status === "slow"
      ? html`<div class="cap-state cap-state-wait" role="status"><span class="act-spin" aria-hidden="true"></span>Getting the camera ready…</div>`
      : null;
  }
  const words = {
    insecure: ["The camera needs the secure link", location.protocol === "https:" ? SECURE_TLS : SECURE_HTTP],
    none: ["This browser has no camera here", "Take a photo with the camera app and line it up."],
    denied: ["Camera blocked", "Allow it in the site settings (padlock → Permissions → Camera), then try again."],
    busy: ["Another app is using the camera", "Close it, then try again."],
    failed: ["The camera did not start", "Try again, or take a photo with the camera app."],
  }[kind] ?? ["The camera did not start", ""];
  return html`<div class="cap-state" role="alert">
    <strong>${words[0]}</strong>
    <p>${words[1]}</p>
    ${["denied", "busy", "failed"].includes(kind) && html`<button type="button" onClick=${onRetry}>Try again</button>`}
    ${kind !== "none" && kind !== "insecure" && html`<button type="button" class="link-button" onClick=${onPhoto}>Take a photo instead</button>`}
  </div>`;
}

// -- the shot strip --

function Strip({ draft, pending, count }) {
  const rail = useRef(null);
  const shots = draft.shots ?? [];
  const known = new Set(shots.map((shot) => shot.client_id));
  const waiting = pending.filter((item) => !known.has(item.clientId));
  const next = shotRowRange({ n: shots.length + waiting.length + 1 }, count);
  useEffect(() => {
    if (rail.current) rail.current.scrollLeft = rail.current.scrollWidth;
  }, [shots.length, waiting.length]);
  return html`<ul class="cap-strip" ref=${rail} aria-label="Screens photographed">
    ${shots.map((shot, index) => {
      const mark = shotMark(shot, draft.rows);
      const title = `Screen ${index + 1} · rows ${shotRowRange(shot, count)}`;
      return html`<li key=${shot.id}><button type="button" class="cap-shot" title=${title}
        onClick=${(event) => openFigureImage({ src: shot.url, title, alt: title, subtitle: shotRowRange(shot, count), opener: event.currentTarget })}>
        <img src=${shot.url} alt="" />
        <span class="cap-shot-range">${shotRowRange(shot, count)}</span>
        <span class=${"cap-shot-mark scr-shot-" + mark} role="img" aria-label=${shotMarkTitle(mark)}>${shotMarkChar(mark)}</span>
      </button></li>`;
    })}
    ${waiting.map(
      (item) => html`<li key=${item.clientId}><span class="cap-shot cap-shot-sending" title="Sending">
        <img src=${item.url} alt="" />
        <span class="cap-shot-mark" role="img" aria-label="Sending">↑</span>
      </span></li>`,
    )}
    <li class="cap-next" aria-hidden="true"><span>next<br />${next}</span></li>
  </ul>`;
}

// -- the capture sheet --

export function CaptureSheet({ uid, name, draft, run, title, onSheet, onStop, onProblem }) {
  const preset = draft.screen;
  const camRef = useRef(null);
  const beginRef = useRef(null);
  const videoRef = useRef(null);
  const frameRef = useRef(null);
  const fileRef = useRef(null);
  const logRef = useRef(null);
  const pointers = useRef(new Map());
  const gesture = useRef(null);
  const zooming = useRef({ busy: false, latest: null });
  const [cam, setCam] = useState({ status: "idle", kind: "" });
  const [zoom, setZoomState] = useState({ zoom: 1, digital: false });
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [flash, setFlash] = useState(false);
  const [ring, setRing] = useState(null);
  const [focused, setFocused] = useState(null);
  const [lowRes, setLowRes] = useState(false);
  const [align, setAlign] = useState(null);
  const [clearing, setClearing] = useState(false);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const queued = sendQueue.value.filter((item) => item.uid === uid);
  const notice = captureNotice.value;
  const count = preset.rows?.count ?? 4;
  const outline = captureOutline(size.w || 1, size.h || 1, preset.size);
  const live = cam.status === "ready";
  const noCamera = cam.status === "error" && ["insecure", "none"].includes(cam.kind);

  // The camera: started on mount (the owner tapped Open camera), stopped when the sheet closes or the page hides.
  useEffect(() => {
    const stream = new CameraStream();
    camRef.current = stream;
    let slow = 0;
    let alive = true;
    async function begin() {
      if (!alive || stream.running) return;
      setCam({ status: "starting", kind: "" });
      clearTimeout(slow);
      slow = setTimeout(() => setCam((old) => (old.status === "starting" ? { status: "slow", kind: "" } : old)), 600);
      try {
        await stream.start(videoRef.current);
      } catch (error) {
        clearTimeout(slow);
        if (alive) setCam({ status: "error", kind: error instanceof CameraError ? error.kind : "failed", name: error?.errorName ?? "" });
        return;
      }
      clearTimeout(slow);
      if (!alive || !stream.running) return; // stopped while the browser was asking
      setZoomState({ zoom: stream.zoom, digital: stream.digital });
      setLowRes(stream.lowRes);
      setCam({ status: "ready", kind: "" });
    }
    beginRef.current = begin;
    const onVisibility = () => {
      if (document.hidden) {
        stream.stop();
        setCam({ status: "idle", kind: "" });
      } else {
        void begin();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    void begin();
    return () => {
      alive = false;
      clearTimeout(slow);
      document.removeEventListener("visibilitychange", onVisibility);
      stream.stop();
    };
  }, []);

  useEffect(() => {
    const node = frameRef.current;
    if (!node) return;
    const watch = new ResizeObserver(() => {
      const rect = node.getBoundingClientRect();
      setSize({ w: rect.width, h: rect.height });
    });
    watch.observe(node);
    return () => watch.disconnect();
  }, []);

  // The newest row stays in view.
  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [draft.rows?.length, draft.reading]);

  // A confirm that was never answered goes away by itself.
  useEffect(() => {
    if (!clearing) return;
    const timer = setTimeout(() => setClearing(false), 4000);
    return () => clearTimeout(timer);
  }, [clearing]);

  // The step was finished (the server kept the last screen): the sheet closes and the run column says so.
  useEffect(() => {
    if (notice === KEPT) onSheet(null);
  }, [notice]);

  function say(message) {
    setProblem(message);
    onProblem?.(message);
  }

  // -- zoom, focus --

  async function applyZoom(value, remember = true) {
    const stream = camRef.current;
    if (!stream?.running) return;
    const state = zooming.current;
    state.latest = { value, remember };
    if (state.busy) return;
    state.busy = true;
    try {
      while (state.latest) {
        const { value: want, remember: keep } = state.latest;
        state.latest = null;
        const result = await stream.setZoom(want, keep);
        setZoomState({ zoom: result.zoom, digital: result.digital });
      }
    } finally {
      state.busy = false;
    }
    setFocused(null);
  }

  async function focusAt(event) {
    const stream = camRef.current;
    const rect = frameRef.current.getBoundingClientRect();
    const fx = (event.clientX - rect.left) / rect.width;
    const fy = (event.clientY - rect.top) / rect.height;
    setRing({ x: event.clientX - rect.left, y: event.clientY - rect.top, at: Date.now() });
    setTimeout(() => setRing((old) => (old && Date.now() - old.at >= 700 ? null : old)), 800);
    const ok = await stream?.focusAt(fx, fy);
    if (ok) setFocused(true);
  }

  function onPointerDown(event) {
    if (event.target.closest("button") || !live) return;
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      // a pointer the browser no longer has
    }
    const points = [...pointers.current.values()];
    if (points.length === 1) {
      gesture.current = { kind: "tap", x: event.clientX, y: event.clientY };
    } else if (points.length === 2) {
      const [a, b] = points;
      gesture.current = { kind: "pinch", d: Math.hypot(a.x - b.x, a.y - b.y) || 1, z: camRef.current?.zoom ?? 1 };
    }
  }

  function onPointerMove(event) {
    if (!pointers.current.has(event.pointerId)) return;
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    const move = gesture.current;
    if (!move) return;
    if (move.kind === "tap" && Math.hypot(event.clientX - move.x, event.clientY - move.y) > 10) gesture.current = null;
    if (move.kind === "pinch" && pointers.current.size >= 2) {
      const [a, b] = [...pointers.current.values()];
      const value = Math.min(7, Math.max(1, (move.z * (Math.hypot(a.x - b.x, a.y - b.y) || 1)) / move.d));
      move.last = value;
      void applyZoom(value, false);
    }
  }

  function onPointerUp(event) {
    const move = gesture.current;
    pointers.current.delete(event.pointerId);
    if (move?.kind === "tap" && pointers.current.size === 0) void focusAt(event);
    if (move?.kind === "pinch") {
      if (move.last) void applyZoom(move.last, true); // remember where the pinch ended
      gesture.current = pointers.current.size ? { kind: "none" } : null;
    } else if (!pointers.current.size) {
      gesture.current = null;
    }
  }

  // -- shots --

  async function capture() {
    const stream = camRef.current;
    if (!live || !stream?.running) return;
    setFlash(true);
    setTimeout(() => setFlash(false), FLASH_MS);
    try {
      navigator.vibrate?.(30);
    } catch {
      // no vibration here
    }
    try {
      // grab() reads the frame the moment it is called, so two quick presses are two pictures.
      const shot = await stream.grab(outline);
      enqueueShot({
        clientId: newClientId(),
        uid,
        name,
        blob: shot.blob,
        zoom: shot.zoom,
        box: { ...shot.screenBox, fw: shot.frame.w, fh: shot.frame.h },
      });
      setProblem("");
    } catch (error) {
      say(error?.message || "Could not take that picture. Try again.");
    }
  }

  function onFile(event) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file) return;
    const url = URL.createObjectURL(file);
    const image = new Image();
    image.onload = () => setAlign({ image, preset, url, clientId: newClientId() });
    image.onerror = () => {
      say("Could not open that photo");
      URL.revokeObjectURL(url);
    };
    image.src = url;
  }

  async function sendPhoto(blob, box, clientId) {
    setBusy(true);
    try {
      const answer = await uploadShot({ uid, name, blob, box, clientId });
      if (answer.ok) closeAligner();
      else if (answer.kept) {
        closeAligner();
        captureNotice.value = KEPT;
      }
      return answer;
    } finally {
      setBusy(false);
    }
  }

  function closeAligner() {
    if (align?.url) URL.revokeObjectURL(align.url);
    setAlign(null);
  }

  async function undoLast() {
    const have = new Set((screenDraft.peek()?.fields?.[name]?.shots ?? []).map((shot) => shot.client_id));
    const waiting = sendQueue.peek().filter((item) => item.uid === uid && !have.has(item.clientId));
    if (waiting.length) {
      const last = waiting.at(-1);
      if (last.state === "queued") dropItems((item) => item.clientId !== last.clientId);
      return;
    }
    setBusy(true);
    try {
      const newest = (screenDraft.peek()?.fields?.[name]?.shots ?? []).at(-1);
      const answer = await shotsJson(stepShotPath(uid, `/last?field=${enc(name)}`), { method: "DELETE" });
      if (!answer.ok && answer.error) say(answer.error);
      // A shot the server had stored but whose answer was lost is still queued: sending it again would add it back.
      if (answer.ok && newest) dropItems((item) => item.clientId !== newest.client_id);
    } finally {
      setBusy(false);
    }
  }

  async function clearAll() {
    if (!clearing) {
      setClearing(true);
      return;
    }
    setBusy(true);
    try {
      // The waiting screens go first, then the one on its way is waited for: it would land after the Clear.
      dropItems((item) => item.uid !== uid || item.state === "sending");
      while (sendQueue.peek().some((item) => item.uid === uid && item.state === "sending")) {
        await new Promise((resolve) => setTimeout(resolve, 50));
      }
      dropItems((item) => item.uid !== uid);
      const clear = () =>
        shotsJson(stepShotPath(uid, `/clear?field=${enc(name)}`), {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ rev: screenDraft.peek()?.fields?.[name]?.rev ?? draft.rev }),
        });
      let answer = await clear();
      for (let again = 0; answer.status === 409 && again < 3; again += 1) {
        await new Promise((resolve) => setTimeout(resolve, 300)); // the draft is catching up with the shot just stored
        answer = await clear();
      }
      if (answer.ok) {
        setClearing(false);
      } else {
        say(answer.error || "Could not clear the screens");
        setClearing(false);
      }
    } finally {
      setBusy(false);
    }
  }

  const shots = draft.shots ?? [];
  const known = new Set(shots.map((shot) => shot.client_id));
  const waiting = queued.filter((item) => !known.has(item.clientId));
  const total = shots.length + waiting.length;
  const rows = draft.rows ?? [];
  const checks = rows.filter(needsCheck).length;
  const noReader = Boolean(draft.reader?.problem);
  const readerStatus = readerLine(draft.reader);
  const lastWaiting = waiting.at(-1);
  const full = waiting.length >= MAX_PENDING;

  return html`<${SheetDialog} label="Capture sheet" onEscape=${() => onSheet(null)}>
    <${Header} back="Step" onBack=${() => onSheet(null)} kicker="Input · screen log" title=${title} onStop=${onStop} />
    <${RunLine} run=${run} />
    <div class="cap-frame" ref=${frameRef} data-camera=${cam.status} data-zoom=${zoom.zoom.toFixed(2)} data-digital=${String(zoom.digital)}
      onPointerDown=${onPointerDown} onPointerMove=${onPointerMove} onPointerUp=${onPointerUp} onPointerCancel=${onPointerUp}>
      <video ref=${videoRef} class="cap-video" playsinline muted autoplay aria-label="Camera"
        style=${zoom.digital && zoom.zoom > 1 ? { transform: `scale(${zoom.zoom})` } : undefined}></video>
      ${cam.status !== "error" && html`<${Overlay} preset=${preset} size=${size} outline=${outline} />`}
      ${flash && html`<div class="cap-flash"></div>`}
      ${ring && html`<span class="cap-ring" style=${{ left: ring.x + "px", top: ring.y + "px" }}></span>`}
      ${live && html`<div class="cap-zoom" role="group" aria-label="Zoom">
        ${CHIPS.map((value) => html`<button key=${value} type="button" aria-pressed=${Math.abs(zoom.zoom - value) < 0.05}
          class=${Math.abs(zoom.zoom - value) < 0.05 ? "on" : ""} onClick=${() => applyZoom(value, true)}>${value}×</button>`)}
      </div>`}
      ${live && html`<span class="cap-hint">Line the screen up with the box</span>`}
      ${live && html`<span class="cap-readout" aria-label="Zoom now">${zoomLabel(zoom.zoom, zoom.digital)}${focused ? " · focus ✓" : ""}</span>`}
      ${live && lowRes && html`<span class="cap-lowres" role="status">Low resolution camera</span>`}
      ${conn.value !== "open" && html`<div class="cap-offline" role="status">Not connected to the workbench · retrying</div>`}
      <${FrameState} state=${cam} onRetry=${() => beginRef.current?.()} onPhoto=${() => fileRef.current?.click()} />
    </div>
    <${Strip} draft=${draft} pending=${queued} count=${count} />
    <section class="cap-log" aria-label="Log so far">
      <p class="cap-log-head"><strong>Log so far</strong> · ${rows.length} ${rows.length === 1 ? "row" : "rows"}${
        draft.reading ? ` · ${draft.reading} ${draft.reading === 1 ? "reading" : "readings"}` : ""}${
        waiting.length ? ` · ${waiting.length} waiting to send` : ""}${checks ? ` · ${checks} to check` : ""}</p>
      ${readerStatus && html`<p class="scr-reader" role="status">${readerStatus}</p>`}
      <div class="cap-log-body" ref=${logRef} tabIndex="0">
        ${rows.length === 0 && html`<p class="cap-log-empty">${noReader ? "No reader is set up: type the rows in Review"
          : waiting.length ? "Waiting to send…"
          : total ? "Reading…"
          : cam.status === "error" ? "No picture yet. Take a photo instead, or type the rows in Review."
          : "Nothing yet. Line the radio's screen up with the box, then press Capture screen."}</p>`}
        ${rows.map((row) => html`<div key=${row.badge ?? row.text} class="cap-row"><span class="cap-badge">${row.badge ?? "?"}</span>
          <span class="cap-text">${row.text}</span></div>`)}
        ${draft.reading > 0 && html`<div class="cap-row cap-row-wait"><span class="cap-badge">…</span><span class="cap-text">reading</span></div>`}
        ${shots.filter((shot) => shot.state === "failed").map((shot) => html`<p key=${shot.id} class="cap-log-error">
          Screen ${shot.n}: ${shot.error || "Not read"}. Open Review to read it again or type it.</p>`)}
      </div>
    </section>
    <div class="cap-second">
      <button type="button" disabled=${busy || (!waiting.length && !shots.length) || (waiting.length > 0 && lastWaiting?.state !== "queued")}
        onClick=${undoLast}><span aria-hidden="true">↶</span> Undo last</button>
      <button type="button" class="quiet" disabled=${busy || !total} onClick=${clearAll}>${
        clearing ? `Clear ${total}?` : "Clear…"}</button>
      <button type="button" class="cap-review" onClick=${() => onSheet("review")}>Review <span aria-hidden="true">▸</span> ${rows.length}</button>
    </div>
    <input ref=${fileRef} type="file" accept="image/*" capture="environment" class="sr-only" tabIndex="-1" aria-hidden="true" onChange=${onFile} />
    ${noCamera
      ? html`<button type="button" class="primary cap-capture" onClick=${() => fileRef.current?.click()}><span aria-hidden="true">📷</span> Take a photo</button>`
      : html`<button type="button" class="primary cap-capture" disabled=${!live || full} onClick=${capture}>
        <span class="cap-dot" aria-hidden="true"></span> ${full ? "Waiting to send" : "Capture screen"}</button>`}
    ${clearing && html`<p class="cap-confirm" role="alert">Press Clear again to delete all ${total} screens and their photos.</p>`}
    ${problem && html`<p class="cap-error" role="alert">${problem}</p>`}
    <${Notice} text=${notice && notice !== KEPT ? notice : ""} onClear=${() => (captureNotice.value = "")} />
    ${align && html`<${Aligner} image=${align.image} preset=${align.preset} clientId=${align.clientId} onUpload=${sendPhoto}
      onClose=${closeAligner} />`}
  <//>`;
}

// -- the review sheet --

function Pills({ draft }) {
  const rows = draft.rows ?? [];
  const checks = rows.filter(needsCheck).length;
  const missing = (draft.gaps ?? []).reduce((sum, [from, to]) => sum + (to - from + 1), 0);
  const twice = rows.filter((row) => (row.seen?.length ?? 0) > 1);
  function next() {
    const nodes = [...document.querySelectorAll(".rev-sheet [data-check]")];
    const target = nodes.find((node) => node.getBoundingClientRect().top > 150) ?? nodes[0];
    target?.scrollIntoView({ block: "center", behavior: "smooth" });
  }
  return html`<div class="rev-pills">
    ${checks > 0
      ? html`<button type="button" class="rev-pill warn" onClick=${next}><span aria-hidden="true">⚠</span> ${checks} to check · next ▾</button>`
      : html`<span class="rev-pill ok">nothing to check ✓</span>`}
    ${twice.length > 0 && html`<span class="rev-pill">${twice.length === 1 ? `row ${twice[0].badge} twice ✓` : `${twice.length} rows twice ✓`}</span>`}
    <span class=${"rev-pill" + (missing ? " warn" : "")}>${missing ? `${missing} missing` : "none missing"}</span>
  </div>`;
}

function ShotGroup({ draft, shot, index, count, preset, renderRows }) {
  const own = rowsOfShot(draft, shot);
  const band = bandCrop(shot, preset);
  const title = `Screen ${index + 1} · rows ${shotRowRange(shot, count)}`;
  const checks = own.filter(needsCheck).length;
  const state = { read: "read", reading: "reading…", failed: "not read", none: "not read" }[shot.state] ?? shot.state;
  return html`<section class="rev-group" aria-label=${title}>
    <p class="rev-group-head"><span>${title} · ${state}${draft.reader?.label && shot.state === "read" ? ` · ${draft.reader.label}` : ""}</span>
      ${checks > 0 && html`<b class="rev-checks">${checks} to check</b>`}</p>
    <button type="button" class="rev-band" aria-label=${"Enlarge screen " + (index + 1)} style=${{ aspectRatio: String(band.aspect), maxWidth: `calc(170px * ${band.aspect})` }}
      onClick=${(event) => openFigureImage({ src: shot.url, title, alt: title, subtitle: shotRowRange(shot, count), opener: event.currentTarget })}>
      <img src=${shot.url} alt="" style=${{ width: band.widthPct + "%", left: band.leftPct + "%", top: band.topPct + "%" }} />
      <span class="rev-enlarge"><span aria-hidden="true">⤢</span> tap to enlarge</span>
    </button>
    ${shot.state === "failed" && html`<p class="scr-shot-error" role="alert">${shot.error || "Not read"}</p>`}
    ${own.length > 0 && renderRows({ ...draft, rows: own, gaps: [], dropped_rows: [], unnumbered: 0 })}
  </section>`;
}

export function ReviewSheet({ draft, uid, name, run, title, onSheet, onStop, bound, onSubmit, submitReady, busy, plain, plainToggle,
  renderRows, problem, submitError }) {
  const preset = draft.screen;
  const count = preset.rows?.count ?? 4;
  const rows = draft.rows ?? [];
  const waiting = unresolvedChoices(draft);
  const extras = rowsView({ ...draft, rows: [] }).filter((item) => item.kind !== "row");
  const known = new Set((draft.shots ?? []).map((shot) => shot.id));
  const strays = rows.filter((row) => !(row.seen ?? []).some((id) => known.has(id)));
  const have = new Set((draft.shots ?? []).map((shot) => shot.client_id));
  const unsent = sendQueue.value.filter((item) => item.uid === uid && !have.has(item.clientId)).length;
  const readerStatus = readerLine(draft.reader);
  return html`<${SheetDialog} label="Review sheet" className="rev-sheet" onEscape=${() => onSheet("camera")}>
    <${Header} back="Camera" onBack=${() => onSheet("camera")} kicker=${`Review · ${rows.length} ${rows.length === 1 ? "row" : "rows"}`}
      title=${"Review the log"} onStop=${onStop} />
    <${RunLine} run=${run} />
    ${!plain && html`<${Pills} draft=${draft} />`}
    <div class="rev-scroll">
      ${bound}
      <p class="rev-step">${title}</p>
      ${readerStatus && html`<p class="scr-reader" role="status">${readerStatus}</p>`}
      ${waiting.length > 0 && !plain && html`<p class="scr-choose" role="alert">Row ${waiting[0].badge} was read two ways: pick one before you submit</p>`}
      ${plain
        ? renderRows(draft)
        : html`${(draft.shots ?? []).length === 0 && rows.length === 0 && html`<p class="rev-empty">No screens yet. Go back to the camera, or type the rows as plain text.</p>`}
          ${(draft.shots ?? []).map((shot, index) => html`<${ShotGroup} key=${shot.id} draft=${draft} shot=${shot} index=${index}
            count=${count} preset=${preset} renderRows=${renderRows} />`)}
          ${strays.length > 0 && renderRows({ ...draft, rows: strays, gaps: [], dropped_rows: [], unnumbered: 0 })}
          ${extras.length > 0 && html`<section class="rev-group rev-extras" aria-label="Rows to check">
            ${renderRows({ ...draft, rows: [], shots: [] })}</section>`}`}
      ${plainToggle}
      ${problem && html`<p class="rstep-error" role="alert">${problem}</p>`}
    </div>
    ${unsent > 0 && html`<p class="rev-unsent" role="status">${unsent} ${unsent === 1 ? "screen is" : "screens are"} waiting to send. Submit log sends ${unsent === 1 ? "it" : "them"} first.</p>`}
    ${submitError && html`<p class="rstep-error rev-submit-error" role="alert">${submitError}</p>`}
    <div class="cap-dock rev-dock">
      <button type="button" onClick=${() => onSheet("camera")}><span aria-hidden="true">‹</span> Camera</button>
      <button type="button" class="primary" disabled=${busy || !submitReady} onClick=${onSubmit}>Submit log <span aria-hidden="true">↵</span></button>
    </div>
  <//>`;
}
