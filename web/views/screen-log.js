import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import {
  alignerOutline,
  doubtRanges,
  fitLongEdge,
  fitScale,
  frameToScreenBox,
  needsCheck,
  newClientId,
  rowsText,
  rowsView,
  sameText,
  shotMark,
  shotMarkChar,
  shotMarkTitle,
  shotRowRange,
  unresolvedChoices,
  whoLine,
} from "../screen-model.js";
import { screenDraft } from "../state.js";
import { deviceLabel } from "../ws.js";
import { CaptureSheet, ReviewSheet } from "./capture-sheet.js";
import { openFigureImage } from "./figure-modal.js";

const html = htm.bind(h);
const ACCEPT = "image/jpeg,image/png";
const DOES_NOT_FIT = "The screen's outline does not fit in the photo. Move or zoom the photo so the whole box is on it.";
const SAVE_AFTER_MS = 600;
const SETTLE_MS = 1500;

const enc = encodeURIComponent;

export function stepShotPath(uid, tail) {
  return `/api/runs/current/steps/${enc(uid)}/shots${tail}`;
}

/**
 * Send one shot: the JPEG with the outline's box in it (`box` is {sx, sy, sw, sh, fw, fh}) and the zoom used. Answers
 * {ok} or {ok: false, error, kept?, network?}: `kept` means the step is finished and the server kept the photo as an
 * orphan, `network` that the request never got an answer (worth sending again: the server dedupes by `clientId`).
 */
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
  try {
    response = await fetch(stepShotPath(uid, `?${params}`), {
      method: "POST",
      headers: { "Content-Type": "image/jpeg" },
      body: blob,
    });
  } catch {
    return { ok: false, network: true, error: "Could not reach the workbench. Try again." };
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

// -- saves in flight: Submit waits for them, so a click straight after an edit sends the edit --

const pendingSaves = new Set();
const flushers = new Set(); // functions that send text typed but not yet sent
const answered = new Map(); // "uid|field" -> the highest draft rev an answer to one of our saves carried

function saveRows(uid, name, body) {
  const done = shotsJson(stepShotPath(uid, `/rows?field=${enc(name)}`), {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }).then((answer) => {
    const rev = answer.data?.rev;
    if (answer.ok && typeof rev === "number") answered.set(`${uid}|${name}`, Math.max(rev, answered.get(`${uid}|${name}`) ?? 0));
    return answer;
  });
  pendingSaves.add(done);
  done.then(() => pendingSaves.delete(done));
  return done;
}

/**
 * Wait until every edit made on this page has been answered and the draft in `screenDraft` shows it. Submit calls this
 * first, so the revision and the text it sends are the ones after the edit.
 */
export async function settleScreenSaves(uid, names = []) {
  const focused = document.activeElement;
  if (focused instanceof HTMLElement && focused.closest(".scr-panel")) focused.blur(); // a row edit saves on blur
  for (const flush of [...flushers]) flush();
  while (pendingSaves.size) await Promise.all([...pendingSaves]);
  const deadline = performance.now() + SETTLE_MS;
  const behind = () =>
    names.some((name) => {
      const want = answered.get(`${uid}|${name}`);
      const seen = screenDraft.peek()?.uid === uid ? screenDraft.peek().fields?.[name]?.rev : undefined;
      return want !== undefined && (seen === undefined || seen < want);
    });
  while (behind() && performance.now() < deadline) await new Promise((resolve) => setTimeout(resolve, 25));
}

function gapLabel(from, to) {
  return from === to ? `missing row ${from}` : `missing rows ${from}–${to}`;
}

// -- the rows --

function RowInput({ row, uid, name, onProblem }) {
  const [text, setText] = useState(row.text ?? "");
  const [problem, setProblem] = useState("");
  const ghost = useRef(null);

  useEffect(() => {
    setText(row.text ?? "");
    setProblem("");
  }, [row.badge, row.text, row.rev]);

  async function save(value) {
    const answer = await saveRows(uid, name, { badge: row.badge, text: value, rev: row.rev });
    if (answer.ok) return;
    if (answer.data?.row) {
      setText(answer.data.row.text ?? "");
      setProblem("Changed on another device");
      onProblem?.("Changed on another device");
      return;
    }
    setProblem(answer.error);
    onProblem?.(answer.error);
  }

  async function drop() {
    const answer = await saveRows(uid, name, { badge: row.badge, drop: true, rev: row.rev });
    if (!answer.ok && answer.error) setProblem(answer.error);
  }

  const marks = [];
  if (row.cut) marks.push("may be cut off");
  if (row.choices) marks.push("two readings");
  if (row.seen?.length > 1) marks.push("seen twice");
  if (row.edited) marks.push("edited");
  const underlined = row.doubt?.length > 0 && text === row.text;

  return html`<li class="scr-row" data-badge=${row.badge} data-check=${needsCheck(row) ? "1" : undefined}>
    <span class="scr-badge" aria-hidden="true">${row.badge}</span>
    <div class="scr-row-main">
      <div class=${"scr-row-field" + (underlined ? " has-ghost" : "")}>
        ${underlined && html`<div class="scr-row-ghost" aria-hidden="true" ref=${ghost}><span>${doubtRanges(row.text, row.doubt).map(
          (part, index) => html`<span key=${index} class=${part.doubt ? "scr-doubt" : ""}>${part.text}</span>`,
        )}</span></div>`}
        <input type="text" class="scr-row-input" aria-label=${"Row " + row.badge} value=${text}
          onInput=${(event) => setText(event.currentTarget.value)}
          onScroll=${(event) => {
            if (ghost.current) ghost.current.scrollLeft = event.currentTarget.scrollLeft;
          }}
          onBlur=${(event) => event.currentTarget.value !== (row.text ?? "") && save(event.currentTarget.value)}
          onKeyDown=${(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              event.currentTarget.blur();
            }
          }} />
      </div>
      ${row.choices && html`<div class="scr-choices" role="group" aria-label=${"Readings for row " + row.badge}>
        ${row.choices.map((choice) => html`<button key=${choice.text} type="button" class="scr-choice"
          onClick=${() => save(choice.text)}>${choice.text}</button>`)}
      </div>`}
      <div class="scr-row-marks">
        ${row.doubt?.length > 0 && html`<span class="scr-mark scr-doubt-note">unsure characters</span>`}
        ${marks.map((mark) => html`<span key=${mark} class="scr-mark">${mark}</span>`)}
      </div>
    </div>
    <button type="button" class="link-button scr-drop" aria-label=${"Drop row " + row.badge} onClick=${drop}>Drop</button>
    ${problem && html`<span class="scr-row-error" role="alert">${problem}</span>`}
  </li>`;
}

function DroppedRow({ item, uid, name }) {
  const [problem, setProblem] = useState("");
  async function restore() {
    const answer = await saveRows(uid, name, { badge: item.badge, drop: false, rev: item.rev });
    if (!answer.ok && answer.error) setProblem(answer.error);
  }
  return html`<li class="scr-row scr-row-dropped" data-badge=${item.badge}>
    <span class="scr-badge" aria-hidden="true">${item.badge}</span>
    <div class="scr-row-main"><span class="scr-dropped-word">Dropped</span></div>
    <button type="button" class="link-button scr-drop" aria-label=${"Restore row " + item.badge} onClick=${restore}>Restore</button>
    ${problem && html`<span class="scr-row-error" role="alert">${problem}</span>`}
  </li>`;
}

// The log as plain text. The box keeps what is typed: it sends after a pause and on blur, one request at a time, and
// never takes the server's text while it has focus or something is waiting to be sent.
function syncPlainFromServer(s, field, setText) {
  s.rev = field.plain_rev;
  s.text = field.text ?? "";
  setText(s.text);
}

function PlainEditor({ field, uid, name, ctl, onProblem, onPlainUnsent }) {
  const [text, setText] = useState(field.text ?? "");
  const [focused, setFocused] = useState(false);
  const latest = useRef(field);
  latest.current = field;
  const s = useRef({
    text: field.text ?? "",
    rev: field.plain_rev,
    dirty: false,
    busy: null,
    timer: 0,
    retried: false,
    sent: false,
  }).current;

  function reportUnsent() {
    onPlainUnsent?.(s.dirty && Boolean(s.text.trim()));
  }

  function flush() {
    clearTimeout(s.timer);
    s.timer = 0;
    if (s.busy) return s.busy;
    if (!s.dirty) return Promise.resolve();
    s.dirty = false;
    s.busy = saveRows(uid, name, { plain: s.text, rev: s.rev }).then((answer) => {
      s.busy = null;
      if (answer.ok) {
        s.rev = typeof answer.data.plain_rev === "number" ? answer.data.plain_rev : s.rev + 1;
        s.sent = true;
        s.retried = false;
        onProblem("");
        reportUnsent();
      } else if (answer.status === 409 && !s.retried) {
        s.rev = latest.current.plain_rev; // another device typed first: our text goes on top of theirs, once
        s.dirty = true;
        s.retried = true;
        reportUnsent();
      } else {
        s.retried = false;
        onProblem(answer.error || "Could not save the text");
      }
      return s.dirty ? flush() : undefined;
    });
    return s.busy;
  }

  useEffect(() => {
    if (focused || s.busy || s.dirty) return;
    syncPlainFromServer(s, field, setText);
  }, [field.text, field.plain_rev, focused]);

  useEffect(() => {
    flushers.add(flush);
    ctl.current = {
      text: () => s.text,
      rev: () => s.rev,
      sent: () => s.sent,
      cancel: () => {
        clearTimeout(s.timer);
        s.dirty = false;
      },
      settled: () => s.busy ?? Promise.resolve(),
    };
    return () => {
      flushers.delete(flush);
      clearTimeout(s.timer);
      ctl.current = null;
      onPlainUnsent?.(false);
    };
  }, []);

  return html`<textarea class="scr-plain" rows="8" aria-label="Log as plain text" value=${text}
    placeholder="Type the rows as the radio shows them, one to a line"
    onFocus=${() => {
      setFocused(true);
    }}
    onInput=${(event) => {
      s.text = event.currentTarget.value;
      s.dirty = true;
      setText(s.text);
      reportUnsent();
      clearTimeout(s.timer);
      s.timer = setTimeout(flush, SAVE_AFTER_MS);
    }}
    onBlur=${async () => {
      setFocused(false);
      await flush();
      if (!s.dirty && !s.busy) syncPlainFromServer(s, latest.current, setText);
    }} />`;
}

export function RowsEditor({ field, uid, name, plain, ctl, onProblem, onPlainUnsent }) {
  if (plain) {
    return html`<${PlainEditor} field=${field} uid=${uid} name=${name} ctl=${ctl} onProblem=${onProblem}
      onPlainUnsent=${onPlainUnsent} />`;
  }
  const items = rowsView(field);
  return html`<ul class="scr-rows" aria-label="Log rows">
    ${items.length === 0 && html`<li class="scr-gap">No rows yet</li>`}
    ${items.map((item, index) => {
      if (item.kind === "unnumbered") {
        return html`<li key=${"u" + index} class="scr-unnumbered">${item.n} ${item.n === 1 ? "row" : "rows"} had no number</li>`;
      }
      if (item.kind === "gap") return html`<li key=${"g" + index} class="scr-gap">${gapLabel(item.from, item.to)}</li>`;
      if (item.kind === "dropped") {
        return html`<${DroppedRow} key=${"d" + item.badge} item=${item} uid=${uid} name=${name} />`;
      }
      return html`<${RowInput} key=${item.row.badge} row=${item.row} uid=${uid} name=${name} onProblem=${onProblem} />`;
    })}
  </ul>`;
}

function ShotStrip({ field, phone }) {
  const shots = field.shots ?? [];
  return html`<ul class="scr-strip" aria-label="Screens photographed">
    ${shots.map((shot, index) => {
      const mark = shotMark(shot, field.rows);
      const title = `Screen ${index + 1} · rows ${shotRowRange(shot)}`;
      return html`<li key=${shot.id}><button type="button" class="scr-shot" title=${title}
        onClick=${(event) =>
          openFigureImage({
            src: shot.url,
            title,
            alt: title,
            subtitle: shotRowRange(shot),
            opener: event.currentTarget,
          })}>
        <img src=${shot.url} alt="" width=${phone ? 84 : 104} height=${phone ? 64 : 80} loading="lazy" />
        <span class="scr-shot-meta">
          <span class="scr-shot-range">${shotRowRange(shot)}</span>
          <span class=${"scr-shot-state scr-shot-" + mark} role="img" aria-label=${shotMarkTitle(mark)}
            title=${shotMarkTitle(mark)}>${shotMarkChar(mark)}</span>
        </span>
      </button></li>`;
    })}
  </ul>`;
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

// -- the field --

export function hasScreenText(field) {
  return Boolean((field?.text ?? "").trim());
}

export function ScreenLogField({ uid, field, draft, phone, sheet, onSheet, sheetCtx, onProblem, onBusy, onPlainUnsent }) {
  const fileRef = useRef(null);
  const plainCtl = useRef(null);
  const seeded = useRef(false);
  const [align, setAlign] = useState(null);
  const [plain, setPlain] = useState(false);
  const [problem, setProblem] = useState("");
  const [clearing, setClearing] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  const name = field.name;
  const noReader = Boolean(draft?.reader?.problem);

  useEffect(() => {
    if (!draft) return;
    if (!seeded.current) {
      seeded.current = true; // a reader that cannot run means the owner types the log: open the text box
      setPlain(draft.plain != null || noReader);
    } else if (draft.plain != null) {
      setPlain(true); // another device typed the log as text
    }
  }, [Boolean(draft), draft?.plain, draft?.plain_rev]);

  if (!draft) {
    return html`<p class="rstep-hint" role="status">Waiting for the screen log…</p>`;
  }

  function show(message) {
    setProblem(message);
    onProblem?.(message);
  }

  function closeAligner() {
    if (align?.url) URL.revokeObjectURL(align.url);
    setAlign(null);
  }

  async function upload(blob, box, clientId) {
    onBusy?.(true);
    setProblem("");
    try {
      const answer = await uploadShot({ uid, name, blob, box, clientId });
      if (answer.ok) closeAligner();
      return answer;
    } finally {
      onBusy?.(false);
    }
  }

  function onFile(event) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file) return;
    if (file.type !== "image/jpeg" && file.type !== "image/png") {
      show("Use a JPEG or PNG photo");
      return;
    }
    setProblem("");
    const url = URL.createObjectURL(file);
    const image = new Image();
    image.onload = () => setAlign({ image, preset: draft.screen, url, clientId: newClientId() });
    image.onerror = () => {
      show("Could not open that photo");
      URL.revokeObjectURL(url);
    };
    image.src = url;
  }

  async function undoLast() {
    onBusy?.(true);
    setProblem("");
    try {
      const answer = await shotsJson(stepShotPath(uid, `/last?field=${enc(name)}`), { method: "DELETE" });
      if (!answer.ok && answer.error) show(answer.error);
    } finally {
      onBusy?.(false);
    }
  }

  async function clearAll() {
    if (!draft.shots?.length) return;
    if (!clearing) {
      setClearing(true);
      return;
    }
    onBusy?.(true);
    setProblem("");
    try {
      const answer = await shotsJson(stepShotPath(uid, `/clear?field=${enc(name)}`), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rev: draft.rev }),
      });
      if (answer.ok) setClearing(false);
      else show(answer.error || "Could not clear the screens");
    } finally {
      onBusy?.(false);
    }
  }

  async function readAgain(shotId) {
    const answer = await shotsJson(stepShotPath(uid, `/${enc(shotId)}/read?field=${enc(name)}`), { method: "POST" });
    if (!answer.ok && answer.error) show(answer.error);
  }

  async function backToRows() {
    const ctl = plainCtl.current;
    const typed = ctl ? ctl.text() : (draft.text ?? "");
    if (!sameText(typed, rowsText(draft)) && !discarding) {
      setDiscarding(true); // the typed text would be lost: ask once
      return;
    }
    if (ctl) {
      ctl.cancel();
      await ctl.settled();
      if (ctl.sent() || draft.plain != null) {
        const answer = await saveRows(uid, name, { plain: "", rev: ctl.rev() });
        if (!answer.ok) {
          show(answer.error || "Could not go back to the rows");
          return;
        }
      }
    }
    setDiscarding(false);
    setPlain(false);
  }

  const reader = draft.reader;
  const readerLine =
    reader?.problem ??
    (reader?.label ? `Read by ${reader.label}${reader.sends_photos ? ": photos leave this computer" : ""}` : "");
  const waiting = unresolvedChoices(draft);
  const shotCount = draft.shots?.length ?? 0;
  const canPickRows = !noReader || (draft.rows?.length ?? 0) > 0;

  const plainToggle = canPickRows && html`<div class="scr-plain-actions">
    <button type="button" class="link-button scr-plain-toggle"
      onClick=${plain ? backToRows : () => setPlain(true)}>${
      plain ? (discarding ? "Discard typed text?" : "Back to rows") : "Edit as plain text"}</button>
    ${discarding && html`<button type="button" class="link-button" onClick=${() => setDiscarding(false)}>Keep it</button>`}
  </div>`;

  // On a phone the camera and Review fill the screen in place of the panel, and edit the same draft.
  if (phone && sheet) {
    const renderRows = (shown) => html`<${RowsEditor} field=${shown} uid=${uid} name=${name} plain=${plain} ctl=${plainCtl}
      onProblem=${show} onPlainUnsent=${onPlainUnsent} />`;
    return sheet === "review"
      ? html`<${ReviewSheet} draft=${draft} uid=${uid} name=${name} run=${sheetCtx.run} title=${sheetCtx.title} onSheet=${onSheet}
          onStop=${sheetCtx.onStop} bound=${sheetCtx.bound} onSubmit=${sheetCtx.onSubmit} submitReady=${sheetCtx.submitReady}
          busy=${sheetCtx.busy} plain=${plain} plainToggle=${plainToggle} renderRows=${renderRows} problem=${problem} />`
      : html`<${CaptureSheet} draft=${draft} uid=${uid} name=${name} run=${sheetCtx.run} title=${sheetCtx.title} onSheet=${onSheet}
          onStop=${sheetCtx.onStop} onProblem=${onProblem} />`;
  }

  return html`<div class="scr-panel">
    <p class="scr-who" role="status">${whoLine(draft)}</p>
    <${ShotStrip} field=${draft} phone=${phone} />
    <div class="scr-toolbar">
      <input ref=${fileRef} type="file" accept=${ACCEPT} class="sr-only" tabIndex="-1" aria-hidden="true" onChange=${onFile} />
      <button type="button" onClick=${() => fileRef.current?.click()}>Add photo…</button>
      ${shotCount > 0 && html`<button type="button" onClick=${undoLast}>Undo last</button>`}
      ${shotCount > 0 && html`<button type="button" onClick=${clearAll}>${
        clearing ? `Clear ${shotCount} ${shotCount === 1 ? "screen" : "screens"}?` : "Clear…"}</button>`}
      ${clearing && html`<span class="scr-confirm-note">Their photos are deleted.</span>
        <button type="button" class="link-button" onClick=${() => setClearing(false)}>Keep them</button>`}
    </div>
    ${waiting.length > 0 && !plain && html`<p class="scr-choose" role="alert">Row ${waiting[0].badge} was read two ways: pick one before you submit</p>`}
    <${RowsEditor} field=${draft} uid=${uid} name=${name} plain=${plain} ctl=${plainCtl} onProblem=${show}
      onPlainUnsent=${onPlainUnsent} />
    ${plainToggle}
    <p class="scr-reader" role="status">${readerLine}</p>
    ${draft.shots?.filter((shot) => shot.state === "failed").map(
      (shot) => html`<p key=${shot.id} class="scr-shot-error" role="alert">
        Screen ${shot.n}: ${shot.error || "Not read"}
        ${!noReader && html`<button type="button" class="link-button" onClick=${() => readAgain(shot.id)}>Read again</button>`}
      </p>`,
    )}
    ${problem && html`<p class="rstep-error" role="alert">${problem}</p>`}
    ${align && html`<${Aligner} image=${align.image} preset=${align.preset} clientId=${align.clientId}
      onUpload=${upload} onClose=${closeAligner} />`}
  </div>`;
}
