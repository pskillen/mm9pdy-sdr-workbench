import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import {
  doubtRanges,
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
import { CaptureSheet, ReviewSheet } from "./capture-sheet.js";
import { openFigureImage } from "./figure-modal.js";
import { Aligner, shotsJson, stepShotPath, uploadShot } from "./screen-shared.js";

const html = htm.bind(h);
const ACCEPT = "image/jpeg,image/png";
const SAVE_AFTER_MS = 600;
const SETTLE_MS = 1500;
const enc = encodeURIComponent;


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
      const frameSrc = shot.url + (field.crop ? "?part=rows" : "");
      return html`<li key=${shot.id}><button type="button" class="scr-shot" title=${title}
        onClick=${(event) =>
          openFigureImage({
            src: frameSrc,
            title,
            alt: title,
            subtitle: shotRowRange(shot),
            opener: event.currentTarget,
          })}>
        <img src=${frameSrc} alt="" width=${phone ? 84 : 104} height=${phone ? 64 : 80} loading="lazy" />
        <span class="scr-shot-meta">
          <span class="scr-shot-range">${shotRowRange(shot)}</span>
          <span class=${"scr-shot-state scr-shot-" + mark} role="img" aria-label=${shotMarkTitle(mark)}
            title=${shotMarkTitle(mark)}>${shotMarkChar(mark)}</span>
        </span>
      </button></li>`;
    })}
  </ul>`;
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
    (reader?.sends_photos
      ? "Read by the Claude API: photos leave this computer"
      : reader?.label
        ? `Read by ${reader.label}`
        : "");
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
          busy=${sheetCtx.busy} submitError=${sheetCtx.problem} plain=${plain} plainToggle=${plainToggle} renderRows=${renderRows} problem=${problem} />`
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
