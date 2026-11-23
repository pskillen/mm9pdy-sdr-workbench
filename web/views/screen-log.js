import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import {
  alignerOutline,
  fitLongEdge,
  frameToScreenBox,
  newClientId,
  rowsView,
  shotMark,
  shotMarkChar,
  shotRowRange,
  whoLine,
} from "../screen-model.js";
import { deviceLabel } from "../ws.js";
import { openFigureImage } from "./figure-modal.js";

const html = htm.bind(h);
const ACCEPT = "image/jpeg,image/png";

function stepShotPath(uid, tail) {
  return `/api/runs/current/steps/${encodeURIComponent(uid)}/shots${tail}`;
}

async function shotsJson(path, init) {
  const response = await fetch(path, init);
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

function gapLabel(from, to) {
  return from === to ? `missing row ${from}` : `missing rows ${from}–${to}`;
}

function RowInput({ row, field, uid, name, phone, onProblem }) {
  const [text, setText] = useState(row.text ?? "");
  const [problem, setProblem] = useState("");
  const dropped = field.dropped?.includes(row.badge);

  useEffect(() => {
    setText(row.text ?? "");
    setProblem("");
  }, [row.badge, row.text, row.rev]);

  async function save(value) {
    const body = { badge: row.badge, text: value, rev: row.rev };
    const answer = await shotsJson(stepShotPath(uid, `/rows?field=${encodeURIComponent(name)}`), {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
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

  async function pickChoice(choice) {
    await save(choice.text);
  }

  async function toggleDrop() {
    const body = { badge: row.badge, drop: !dropped, rev: row.rev };
    const answer = await shotsJson(stepShotPath(uid, `/rows?field=${encodeURIComponent(name)}`), {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!answer.ok && answer.error) setProblem(answer.error);
  }

  const marks = [];
  if (row.cut) marks.push("may be cut off");
  if (row.choices) marks.push("two readings");
  if (row.seen?.length > 1) marks.push("seen twice");
  if (row.edited) marks.push("edited");

  return html`<div class=${"scr-row" + (dropped ? " scr-row-dropped" : "")} data-badge=${row.badge}>
    <span class="scr-badge" aria-hidden="true">${row.badge}</span>
    <div class="scr-row-main">
    <input type="text" class="scr-row-input" aria-label=${"Row " + row.badge} value=${text} disabled=${dropped}
      onInput=${(event) => setText(event.currentTarget.value)}
      onBlur=${(event) => event.currentTarget.value !== (row.text ?? "") && save(event.currentTarget.value)}
      onKeyDown=${(event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          event.currentTarget.blur();
        }
      }} />
      ${row.choices && html`<div class="scr-choices" role="group" aria-label=${"Readings for row " + row.badge}>
        ${row.choices.map((choice) => html`<button key=${choice.text} type="button" class="scr-choice"
          onClick=${() => pickChoice(choice)}>${choice.text}</button>`)}
      </div>`}
      <div class="scr-row-marks">
        ${row.doubt?.length > 0 && html`<span class="scr-mark scr-doubt">doubtful characters underlined</span>`}
        ${marks.map((mark) => html`<span key=${mark} class="scr-mark">${mark}</span>`)}
      </div>
    </div>
    <button type="button" class="link-button scr-drop" onClick=${toggleDrop}>${dropped ? "Restore" : "Drop"}</button>
    ${problem && html`<span class="scr-row-error" role="alert">${problem}</span>`}
  </div>`;
}

function RowsEditor({ field, uid, name, phone, plain, setPlain, plainRev, onProblem }) {
  if (plain) {
    return html`<textarea class="scr-plain" rows="8" aria-label="Log as plain text" value=${field.text ?? ""}
      onInput=${async (event) => {
        const text = event.currentTarget.value;
        const answer = await shotsJson(stepShotPath(uid, `/rows?field=${encodeURIComponent(name)}`), {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ plain: text, rev: plainRev }),
        });
        if (!answer.ok) onProblem(answer.error);
      }} />`;
  }
  const items = rowsView(field);
  return html`<div class="scr-rows" role="list">
    ${items.map((item, index) => {
      if (item.kind === "unnumbered") {
        return html`<p key=${"u" + index} class="scr-unnumbered" role="listitem">${item.n} rows had no number</p>`;
      }
      if (item.kind === "gap") {
        return html`<p key=${"g" + index} class="scr-gap" role="listitem">${gapLabel(item.from, item.to)}</p>`;
      }
      return html`<${RowInput} key=${item.row.badge} row=${item.row} field=${field} uid=${uid} name=${name} phone=${phone}
        onProblem=${onProblem} />`;
    })}
  </div>`;
}

function ShotStrip({ field, uid, name, phone }) {
  const shots = field.shots ?? [];
  return html`<div class="scr-strip" role="list" aria-label="Screens photographed">
    ${shots.map((shot, index) => {
      const mark = shotMark(shot);
      const title = `Screen ${index + 1} · rows ${shotRowRange(shot)}`;
      return html`<button key=${shot.id} type="button" class="scr-shot" role="listitem" title=${title}
        onClick=${() =>
          openFigureImage({
            src: shot.url,
            title,
            alt: title,
            subtitle: shotRowRange(shot),
          })}>
        <img src=${shot.url} alt="" width=${phone ? 84 : 104} height=${phone ? 64 : 80} loading="lazy" />
        <span class="scr-shot-meta">
          <span class="scr-shot-range">${shotRowRange(shot)}</span>
          <span class=${"scr-shot-state scr-shot-" + mark} aria-hidden="true">${shotMarkChar(mark)}</span>
        </span>
      </button>`;
    })}
  </div>`;
}

function OutlineSvg({ preset, box }) {
  const [pw, ph] = preset.size;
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

function Aligner({ image, preset, onDone, onCancel, phone }) {
  const boxRef = useRef(null);
  const [size, setSize] = useState({ w: 320, h: 240 });
  const [scale, setScale] = useState(1);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const drag = useRef(null);

  useEffect(() => {
    const node = boxRef.current;
    if (!node) return;
    const watch = new ResizeObserver(() => {
      const rect = node.getBoundingClientRect();
      setSize({ w: rect.width, h: rect.height });
    });
    watch.observe(node);
    return () => watch.disconnect();
  }, []);

  const outline = alignerOutline(size.w, size.h, preset.size);

  function onWheel(event) {
    event.preventDefault();
    const delta = event.deltaY > 0 ? 0.92 : 1.08;
    setScale((s) => Math.min(6, Math.max(0.3, s * delta)));
  }

  function onPointerDown(event) {
    drag.current = { x: event.clientX - offset.x, y: event.clientY - offset.y, id: event.pointerId };
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function onPointerMove(event) {
    if (!drag.current || drag.current.id !== event.pointerId) return;
    setOffset({ x: event.clientX - drag.current.x, y: event.clientY - drag.current.y });
  }

  function onPointerUp(event) {
    if (drag.current?.id === event.pointerId) drag.current = null;
  }

  async function add() {
    const [outW, outH] = fitLongEdge(image.width, image.height);
    const canvas = document.createElement("canvas");
    canvas.width = outW;
    canvas.height = outH;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(image, 0, 0, outW, outH);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
    const box = frameToScreenBox({
      containerW: size.w,
      containerH: size.h,
      natW: image.width,
      natH: image.height,
      scale,
      tx: offset.x,
      ty: offset.y,
      presetSize: preset.size,
      outW,
      outH,
    });
    onDone(blob, box, newClientId());
  }

  const base = Math.min(size.w / image.width, size.h / image.height) * scale;

  return html`<dialog open class="scr-aligner-dialog" aria-labelledby="scr-aligner-title">
    <h2 id="scr-aligner-title">Line up the screen</h2>
    <p class="rstep-hint">Drag the photo and scroll or pinch to zoom until the radio screen sits in the box.</p>
    <div ref=${boxRef} class="scr-aligner" onWheel=${onWheel}
      onPointerDown=${onPointerDown} onPointerMove=${onPointerMove} onPointerUp=${onPointerUp}
      onPointerCancel=${onPointerUp}>
      <img class="scr-aligner-photo" src=${image.src} alt="" draggable="false"
        style=${{
          transform:
            "translate(calc(-50% + " + offset.x + "px), calc(-50% + " + offset.y + "px)) scale(" + base + ")",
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
    <div class="rstep-actions">
      <button type="button" class="primary" onClick=${add}>Add</button>
      <button type="button" onClick=${onCancel}>Cancel</button>
    </div>
  </dialog>`;
}

export function hasScreenText(field) {
  return Boolean((field?.text ?? "").trim());
}

export function ScreenLogField({ step, uid, field, draft, phone, onProblem, onBusy }) {
  const fileRef = useRef(null);
  const [align, setAlign] = useState(null);
  const [plain, setPlain] = useState(Boolean(draft?.plain != null));
  const [problem, setProblem] = useState("");
  const [clearing, setClearing] = useState(false);
  const name = field.name;

  useEffect(() => {
    setPlain(Boolean(draft?.plain != null));
  }, [draft?.plain, draft?.plain_rev]);

  if (!draft) {
    return html`<p class="rstep-hint" role="status">Waiting for the screen log…</p>`;
  }

  async function upload(blob, box, clientId) {
    onBusy?.(true);
    setProblem("");
    try {
      const params = new URLSearchParams({
        field: name,
        client_id: clientId,
        sx: String(Math.round(box.sx)),
        sy: String(Math.round(box.sy)),
        sw: String(Math.round(box.sw)),
        sh: String(Math.round(box.sh)),
        fw: String(box.fw),
        fh: String(box.fh),
        zoom: "1.0",
        device: deviceLabel(),
      });
      const response = await fetch(stepShotPath(uid, `?${params}`), {
        method: "POST",
        headers: { "Content-Type": "image/jpeg" },
        body: blob,
      });
      let data = {};
      try {
        data = await response.json();
      } catch {
        // keep plain message
      }
      if (response.status === 409 && data.kept) {
        setProblem(data.error || "This step is finished, but the photo was kept.");
        return;
      }
      if (!response.ok) {
        const words = {
          413: "That photo is too large.",
          400: data.error || "Could not add that photo.",
        };
        setProblem(words[response.status] || data.error || "Could not add that photo.");
        return;
      }
      if (align?.url) URL.revokeObjectURL(align.url);
      setAlign(null);
    } finally {
      onBusy?.(false);
    }
  }

  function onFile(event) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file) return;
    const ok = file.type === "image/jpeg" || file.type === "image/png";
    if (!ok) {
      setProblem("Use a JPEG or PNG photo");
      return;
    }
    const url = URL.createObjectURL(file);
    const image = new Image();
    image.onload = () => setAlign({ image, preset: draft.screen, url });
    image.onerror = () => {
      setProblem("Could not open that photo");
      URL.revokeObjectURL(url);
    };
    image.src = url;
  }

  async function undoLast() {
    onBusy?.(true);
  setProblem("");
    try {
      const answer = await shotsJson(stepShotPath(uid, `/last?field=${encodeURIComponent(name)}`), { method: "DELETE" });
      if (!answer.ok && answer.error) setProblem(answer.error);
    } finally {
      onBusy?.(false);
    }
  }

  async function clearAll() {
    const n = draft.shots?.length ?? 0;
    if (!n) return;
    if (!clearing) {
      setClearing(true);
      return;
    }
    onBusy?.(true);
    setProblem("");
    try {
      const answer = await shotsJson(stepShotPath(uid, `/clear?field=${encodeURIComponent(name)}`), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rev: draft.rev }),
      });
      if (answer.ok) setClearing(false);
      else setProblem(answer.error || "Could not clear the screens");
    } finally {
      onBusy?.(false);
    }
  }

  async function readAgain(shotId) {
    await shotsJson(stepShotPath(uid, `/${encodeURIComponent(shotId)}/read?field=${encodeURIComponent(name)}`), {
      method: "POST",
    });
  }

  const readerLine = draft.reader?.label
    ? `Read by ${draft.reader.label}${draft.reader.sends_photos ? ": photos leave this computer" : ""}`
    : draft.reader?.problem ?? "";

  return html`<div class="scr-panel">
    <p class="scr-who" role="status">${whoLine(draft, phone)}</p>
    <${ShotStrip} field=${draft} uid=${uid} name=${name} phone=${phone} />
    <div class="scr-toolbar">
      <input ref=${fileRef} type="file" accept=${ACCEPT} class="sr-only" onChange=${onFile} />
      <button type="button" onClick=${() => fileRef.current?.click()}>Add photo…</button>
      ${(draft.shots?.length ?? 0) > 0 && html`<button type="button" onClick=${undoLast}>Undo last</button>`}
      ${(draft.shots?.length ?? 0) > 0 &&
      html`<button type="button" onClick=${clearAll}>${clearing ? "Clear " + draft.shots.length + " screens?" : "Clear…"}</button>`}
      ${clearing &&
      html`<button type="button" class="link-button" onClick=${() => setClearing(false)}>Keep them</button>`}
    </div>
    <${RowsEditor} field=${draft} uid=${uid} name=${name} phone=${phone} plain=${plain} plainRev=${draft.plain_rev}
      setPlain=${setPlain} onProblem=${(msg) => {
        setProblem(msg);
        onProblem?.(msg);
      }} />
    <button type="button" class="link-button scr-plain-toggle" onClick=${() => setPlain(!plain)}>
      ${plain ? "Back to rows" : "Edit as plain text"}
    </button>
    <p class="scr-reader" role="status">${readerLine}</p>
    ${draft.shots?.filter((s) => s.state === "failed").map(
      (shot) => html`<p key=${shot.id} class="scr-shot-error" role="alert">
        Screen ${shot.n}: ${shot.error || "Not read"}
        <button type="button" class="link-button" onClick=${() => readAgain(shot.id)}>Read again</button>
      </p>`,
    )}
    ${(problem || "") && html`<p class="rstep-error" role="alert">${problem}</p>`}
    ${align && html`<${Aligner} image=${align.image} preset=${align.preset} phone=${phone}
      onCancel=${() => {
        if (align?.url) URL.revokeObjectURL(align.url);
        setAlign(null);
      }} onDone=${upload} />`}
  </div>`;
}