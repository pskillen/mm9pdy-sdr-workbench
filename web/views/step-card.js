import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { clearBench } from "../bench.js";
import { useKeys } from "../keyboard.js";
import { blockIcon } from "../project-model.js";
import { advanceText } from "../run-model.js";
import { unresolvedChoices } from "../screen-model.js";
import { analysisJob, clockOffset, liveKeyups, screenDraft, typingKeyup } from "../state.js";
import { deviceLabel } from "../ws.js";
import { CommandBlock, OverrideDialog, StopDialog, stepPath } from "./action-card.js";
import { Clock, useNow } from "./clock.js";
import { useCapture } from "./freerun.js";
import { captureTime } from "./keyup-strip.js";
import { captureNotice } from "./capture-sheet.js";
import { flushShots } from "./capture-sheet.js";
import { hasScreenText, ScreenLogField, settleScreenSaves } from "./screen-log.js";
import { useShowResults } from "./show-results.js";

const html = htm.bind(h);
const FORM = "rstep-input";

// Send a command for one step. The uid says which step it is for: a 409 marked `stale` means the step already moved on
// (another browser pressed it first), so it is ignored without a word and the next state message shows the new step.
// Every other refusal ("Wait for the timer to finish") is shown with the server's own words.
async function send(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body ?? {}),
  });
  if (response.ok) return { ok: true };
  let data = {};
  try {
    data = await response.json();
  } catch {
    // keep the plain message below
  }
  if (response.status === 409 && data.stale) return { ok: false, stale: true };
  return { ok: false, error: data.error || "Could not do that. Try again.", fields: data.fields ?? {} };
}

export function secondsLeft(timerEnd, now) {
  return timerEnd == null ? null : Math.max(0, Math.ceil(timerEnd - now / 1000));
}

const middle = (row) => (row.t0 + row.t1) / 2;
const keyupName = (row) => `#${row.live_id} · ${captureTime(row.t0)} · ${(row.t1 - row.t0).toFixed(2)} s`;

// One letter per option, when the first letters are all different and none is a key the card already uses.
export function optionKeys(options) {
  const keys = options.map((option) => String(option).trim().charAt(0).toLowerCase());
  const taken = new Set(["s", "r", ...("123456789".split(""))]);
  return new Set(keys).size === keys.length && keys.every((key) => key && !taken.has(key)) ? keys : null;
}

function Kbd({ children }) {
  return html`<kbd aria-hidden="true">${children}</kbd>`;
}

function Segments({ label, options, value, onChange, keys, disabled }) {
  return html`<div class="segments" role="radiogroup" aria-label=${label}>
    ${options.map((option, index) => html`<button key=${option} type="button" role="radio" disabled=${disabled}
      aria-checked=${value === option} aria-keyshortcuts=${keys?.[index]} class=${value === option ? "on" : ""}
      onClick=${() => onChange(option)}>${option}${keys && html` <${Kbd}>${keys[index].toUpperCase()}<//>`}</button>`)}
  </div>`;
}

function Field({ field, value, error, onChange, keys, disabled, uid, phone, onScreenBusy, onPlainUnsent, sheetProps }) {
  const label = field.name.replace(/_/g, " ");
  const required = field.required !== false;
  const number = field.type === "int" || field.type === "number";
  let control;
  if (field.type === "choice" && field.options.length <= 5) {
    control = html`<${Segments} label=${label} options=${field.options} value=${value} onChange=${onChange} keys=${keys}
      disabled=${disabled} />`;
  } else if (field.type === "choice") {
    control = html`<select aria-label=${label} value=${value ?? ""} onChange=${(event) => onChange(event.currentTarget.value)}>
      <option value="">Choose…</option>
      ${field.options.map((option) => html`<option key=${option} value=${option}>${option}</option>`)}
    </select>`;
  } else if (field.type === "screen-log") {
    const draft = screenDraft.value?.uid === uid ? screenDraft.value.fields?.[field.name] : null;
    control = html`<${ScreenLogField} uid=${uid} field=${field} draft=${draft} phone=${phone} onBusy=${onScreenBusy}
      onPlainUnsent=${onPlainUnsent} sheet=${sheetProps?.sheet} onSheet=${sheetProps?.onSheet} sheetCtx=${sheetProps?.ctx} />`;
  } else {
    control = html`<input type=${number ? "number" : "text"} step=${field.type === "int" ? "1" : number ? "any" : undefined}
      inputmode=${field.type === "int" ? "numeric" : number ? "decimal" : undefined} aria-label=${label}
      value=${value ?? ""} maxLength=${number ? undefined : 500} onInput=${(event) => onChange(event.currentTarget.value)} />`;
  }
  return html`<div class=${"rstep-field" + (field.type === "screen-log" ? " rstep-field-screen-log" : "")}>
    ${field.type !== "screen-log" && html`<span class="rstep-label">${label}${required ? html`<b class="rstep-required" aria-hidden="true"> *</b>` : html` <span class="rstep-optional">(optional)</span>`}
      <small>${field.type}</small></span>`}
    ${control}
    ${error && html`<span class="rstep-error" role="alert">${error}</span>`}
  </div>`;
}

// The key-up an answer is for: the latest one heard unless the owner picked another.
function BoundKeyup({ rows, picked, setPicked, whole }) {
  const [opening, setOpening] = useState(false);
  if (whole) return html`<p class="rstep-bound">This answer is for the whole run.</p>`;
  const bound = rows.find((row) => row.live_id === picked) ?? rows.at(-1);
  return html`<div class="rstep-bound">
    <span>${bound ? html`For key-up <strong>${keyupName(bound)}</strong>` : "No key-up heard yet. Key up first."}</span>
    ${rows.length > 1 && html`<button type="button" class="link-button" aria-expanded=${opening}
      onClick=${() => setOpening(!opening)}>Change key-up…</button>`}
    ${opening && html`<select aria-label="Key-up" value=${String(bound.live_id)} onChange=${(event) => {
      setPicked(Number(event.currentTarget.value));
      setOpening(false);
    }}>${[...rows].reverse().map((row) => html`<option key=${row.live_id} value=${row.live_id}>${keyupName(row)}</option>`)}</select>`}
  </div>`;
}

function InputForm({ step, uid, busy, run, phone, onReady, sheet }) {
  const [values, setValues] = useState({});
  const [picked, setPicked] = useState(null);
  const [problem, setProblem] = useState(null);
  const [screenBusy, setScreenBusy] = useState(false);
  const [plainUnsent, setPlainUnsent] = useState(false);
  const [flushing, setFlushing] = useState(false);
  const rows = liveKeyups.value;
  const whole = step.bind === "run";
  const bound = whole ? null : rows.find((row) => row.live_id === picked) ?? rows.at(-1);
  const choices = step.fields.filter((field) => field.type === "choice" && field.options.length <= 5);
  const keys = choices.length === 1 ? optionKeys(choices[0].options) : null;

  useEffect(() => {
    typingKeyup.value = bound?.live_id ?? null;
  }, [bound?.live_id]);
  useEffect(() => () => { typingKeyup.value = null; }, []);

  const screenFields = step.fields.filter((item) => item.type === "screen-log");
  const draftPart = screenDraft.value?.uid === uid ? screenDraft.value.fields : null;
  useEffect(() => {
    if (!onReady) return;
    const others = step.fields.filter((item) => item.type !== "screen-log");
    const valuesOk = others.every((item) => {
      const v = values[item.name];
      return item.required === false || (v !== "" && v !== undefined);
    });
    if (!screenFields.length) {
      onReady(valuesOk);
      return;
    }
    onReady(
      valuesOk &&
        screenFields.every(
          (item) =>
            (hasScreenText(draftPart?.[item.name]) || plainUnsent) &&
            !unresolvedChoices(draftPart?.[item.name]).length,
        ),
    );
  }, [draftPart, values, screenFields, onReady, step.fields, plainUnsent]);

  async function submit(event) {
    event?.preventDefault();
    setProblem(null);
    if (screenFields.length) {
      // Screens still waiting to send go first: a log submitted without them would finish the step and keep them out.
      setFlushing(true);
      let unsent = "";
      try {
        unsent = await flushShots(uid);
      } finally {
        setFlushing(false);
      }
      if (unsent) {
        sheet?.submitFailed?.();
        setProblem({ error: unsent, fields: {} });
        return;
      }
      // An edit still on its way (a row saved on blur, typed text not yet sent) goes first: the revision and the text
      // sent below are the ones after it.
      await settleScreenSaves(uid, screenFields.map((item) => item.name));
    }
    const live = screenDraft.value?.uid === uid ? screenDraft.value.fields : null;
    const waiting = screenFields.map((item) => unresolvedChoices(live?.[item.name])[0]).find(Boolean);
    if (waiting) {
      sheet?.submitFailed?.();
      setProblem({ error: `Row ${waiting.badge} was read two ways: pick one before you submit`, fields: {} });
      return;
    }
    const given = { ...values };
    for (const item of screenFields) {
      const draft = live?.[item.name];
      if (draft?.text) given[item.name] = draft.text;
    }
    const body = {
      values: Object.fromEntries(Object.entries(given).filter(([, value]) => value !== "" && value !== undefined)),
    };
    const shots = {};
    for (const item of screenFields) {
      const draft = live?.[item.name];
      if (draft) shots[item.name] = { rev: draft.rev };
    }
    if (Object.keys(shots).length) {
      body.shots = shots;
      body.device = deviceLabel();
    }
    // "pick" always names its key-up; "latest-keyup" does only when the owner chose another one.
    if (bound && (step.bind === "pick" || picked !== null)) body.keyup_t = middle(bound);
    const result = await run(stepPath(uid, "input"), body);
    if (!result.ok && result.error) setProblem(result);
  }

  useKeys(keys ? Object.fromEntries(choices[0].options.map((option, index) => [keys[index], () => {
    if (busy) return false;
    setValues((old) => ({ ...old, [choices[0].name]: option }));
  }])) : {});

  // The phone's camera and Review sheets take over the screen from the field; Review shows the same bind line.
  const sheetProps = sheet && {
    sheet: sheet.open,
    onSheet: sheet.onSheet,
    ctx: {
      run: sheet.run,
      title: step.text,
      onStop: sheet.onStop,
      onSubmit: sheet.onSubmit,
      submitReady: sheet.submitReady,
      busy: busy || flushing,
      problem: problem && (problem.error || Object.values(problem.fields ?? {}).join(" ")) || sheet.problem,
      bound: html`<${BoundKeyup} rows=${rows} picked=${picked} setPicked=${setPicked} whole=${whole} />`,
    },
  };

  return html`<form id=${FORM} class="rstep-form" onSubmit=${submit}>
    ${!(phone && sheet?.open) && html`<${BoundKeyup} rows=${rows} picked=${picked} setPicked=${setPicked} whole=${whole} />`}
    ${step.fields.map((field) => html`<${Field} key=${field.name} field=${field} value=${values[field.name]}
      error=${problem?.fields?.[field.name]} disabled=${busy || screenBusy} keys=${field === choices[0] ? keys : null}
      uid=${uid} phone=${phone} onScreenBusy=${setScreenBusy} onPlainUnsent=${setPlainUnsent} sheetProps=${sheetProps}
      onChange=${(value) => setValues((old) => ({ ...old, [field.name]: value }))} />`)}
    ${problem && !Object.keys(problem.fields ?? {}).length && html`<p class="rstep-error" role="alert">${problem.error}</p>`}
  </form>`;
}

function Choose({ step, uid, busy, run }) {
  const names = Object.keys(step.choose);
  const [picked, setPicked] = useState({});
  const [problem, setProblem] = useState("");
  const single = names.length === 1;
  const keys = single ? optionKeys(step.choose[names[0]]) : null;

  async function choose(choice) {
    setProblem("");
    const result = await run(stepPath(uid, "choose"), choice);
    if (!result.ok && result.error) setProblem(result.error);
  }

  useKeys(keys ? Object.fromEntries(step.choose[names[0]].map((value, index) => [keys[index], () => {
    if (busy) return false;
    choose({ [names[0]]: value });
  }])) : {});

  // One tag: a large button per value answers at once. Several tags: pick each, then OK.
  return html`<div class="rstep-choose">
    ${names.map((name) => html`<div key=${name} class="rstep-choices" role="group" aria-label=${name}>
      ${!single && html`<span class="rstep-choice-name">${name}</span>`}
      ${step.choose[name].map((value, index) => html`<button key=${value} type="button" disabled=${busy}
        class=${"choice-big" + (single || picked[name] === value ? " primary" : "")}
        aria-pressed=${single ? undefined : picked[name] === value} aria-keyshortcuts=${single ? keys?.[index] : undefined}
        onClick=${() => single ? choose({ [name]: value }) : setPicked((old) => ({ ...old, [name]: value }))}>${value}${
          single && keys && html` <${Kbd}>${keys[index].toUpperCase()}<//>`}</button>`)}
    </div>`)}
    ${!single && html`<button type="button" class="primary" disabled=${busy || names.some((name) => picked[name] === undefined)}
      onClick=${() => choose(picked)}>OK</button>`}
    ${problem && html`<p class="rstep-error" role="alert">${problem}</p>`}
  </div>`;
}

const QUICK = ["Voice failed", "Radio crashed", "Radio fell off the bench"];

function Abort({ busy, run, cancel }) {
  const dialog = useRef(null);
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState("");

  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  async function submit(event) {
    event.preventDefault();
    const result = await run("api/runs/current/abort", { reason });
    if (!result.ok) setProblem(result.fields?.reason ? "Say why you are stopping." : result.error ?? "");
  }

  return html`<dialog ref=${dialog} class="abort-dialog" aria-labelledby="abort-title" onClose=${cancel}>
    <form class="rstep-abort" onSubmit=${submit}>
      <h2 id="abort-title">Abort this run</h2>
      <p class="rstep-hint">The recording stops and the run ends as aborted.</p>
      <div class="quick-picks" role="group" aria-label="Quick reasons">
        ${QUICK.map((text) => html`<button key=${text} type="button" onClick=${() => setReason(text.toLowerCase())}>${text}</button>`)}
      </div>
      <label>Why are you stopping?
        <input type="text" maxLength="200" required value=${reason} onInput=${(event) => setReason(event.currentTarget.value)} /></label>
      ${problem && html`<p class="rstep-error" role="alert">${problem}</p>`}
      <div class="rstep-actions">
        <button class="danger" disabled=${busy || !reason.trim()}>Abort run</button>
        <button type="button" onClick=${() => dialog.current?.close()}>Keep going</button>
      </div>
    </form>
  </dialog>`;
}

function KeyupHeard({ current, uid }) {
  const heard = liveKeyups.value.filter((row) => row.step === uid);
  const wanted = current.expect?.keyups;
  if (!wanted && !heard.length) return null;
  const last = heard.at(-1);
  // More key-ups than expected stopped the step moving on by itself: the owner checks, then Next or Redo.
  if (current.advance_held === "over") {
    return html`<div class="rstep-heard over" role="status">
      <span aria-hidden="true">!</span> ${heard.length} of ${wanted} heard: check, then Next or Redo
    </div>`;
  }
  return html`<div class=${"rstep-heard" + (last ? " yes" : "")} role="status">
    ${last ? html`<span class="tick" aria-hidden="true">✓</span> Key-up <strong>#${last.live_id}</strong> heard · ${
      (last.t1 - last.t0).toFixed(2)} s${wanted ? ` · ${heard.length} of ${wanted}` : ""}`
      : html`${wanted} ${wanted === 1 ? "key-up" : "key-ups"} expected`}
  </div>`;
}

function TimerClock({ current }) {
  const running = current.timer_end != null;
  const now = useNow(running, 100) + clockOffset;
  const total = current.seconds;
  const elapsed = running ? Math.min(total, Math.max(0, total - (current.timer_end - now / 1000))) : 0;
  return html`<${Clock} mode="down" elapsed=${elapsed} total=${total} note=${running ? "" : "press Start"} />`;
}

// A step that moves itself on (`auto_advance`): what it is waiting for, and Hold, which keeps it for this attempt.
function AutoAdvance({ current, off, onHold, phone }) {
  if (!current.auto_advance) return null;
  if (current.advance_held === "owner") {
    return html`<p class="rstep-advance held" role="status">Held: ${
      current.block === "timer" ? "press Next when the clock reaches zero" : "press Next when ready"}.</p>`;
  }
  if (current.advance_held) return null;
  return html`<div class="rstep-advance" role="status">
    <span>${current.block === "timer"
      ? (current.advance_paused ? "Paused while the radio is keyed" : "Moves on by itself at zero")
      : html`<${AdvanceText} current=${current} />`}</span>
    <button type="button" disabled=${off} aria-keyshortcuts="h" onClick=${onHold}>Hold${!phone && html` <${Kbd}>H<//>`}</button>
  </div>`;
}

function AdvanceText({ current }) {
  const now = useNow(current.advance_at != null, 100) + clockOffset;
  return advanceText(current, now);
}

// The buttons the owner presses to move on: what the current step's primary action is, if it has one.
function primaryFor(current, left, camera) {
  if (current.block === "check" || current.block === "action") {
    // Go starts a command that waits for it; while one runs there is nothing to press until it exits.
    if (current.action?.status === "waiting") return { label: "Go", verb: "go" };
    return current.action?.status === "running" ? { label: "Next", verb: "next", off: true, note: "when it exits" } : null;
  }
  if (current.block === "prompt" || (current.block === "set-tags" && current.tags && !current.choose)) {
    return { label: "Next", verb: "next" };
  }
  if (current.block === "timer") {
    return current.timer_end == null ? { label: "Start", verb: "start-timer" } : { label: "Next", verb: "next", off: left > 0 };
  }
  // On a phone a screen-log step opens the camera first, then Review (where Submit log is); the desktop submits here.
  if (current.block === "input" && camera) return { label: camera.hasText ? "Review" : "Open camera", sheet: camera.hasText ? "review" : "camera" };
  if (current.block === "input") return { label: "Submit", form: true };
  return null;
}

// The confirm's words: how many screens this step has, counted from the draft the page already shows. The server's own
// sentence is the fallback when no draft is loaded.
export function discardMessage(verb, uid, fallback) {
  const fields = screenDraft.peek()?.uid === uid ? Object.values(screenDraft.peek().fields ?? {}) : [];
  if (!fields.length) return fallback || "This step has screens. Continue anyway? The photos stay in the run folder.";
  const n = fields.reduce((sum, field) => sum + (field.shots?.length ?? 0), 0);
  return `This step has ${n} screen${n === 1 ? "" : "s"}. ${verb === "redo" ? "Redo" : "Skip"} anyway? The photos stay in the run folder.`;
}

function DiscardDialog({ message, verb, busy, onKeep, onConfirm }) {
  const dialog = useRef(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  const label = verb === "redo" ? "Redo anyway" : "Skip anyway";
  return html`<dialog ref=${dialog} class="abort-dialog" onClose=${onKeep}>
    <div class="rstep-abort">
      <p role="alert">${message}</p>
      <div class="rstep-actions">
        <button type="button" class="primary" disabled=${busy} onClick=${onConfirm}>${label}</button>
        <button type="button" onClick=${onKeep}>Keep it</button>
      </div>
    </div>
  </dialog>`;
}

function Active({ run: state, current, phone, groupPos }) {
  const { connected } = useCapture();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const screenStep = current.fields?.some((field) => field.type === "screen-log");
  const [submitReady, setSubmitReady] = useState(!screenStep);
  const [discard, setDiscard] = useState(null);
  const [aborting, setAborting] = useState(false);
  const [overriding, setOverriding] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [sheet, setSheet] = useState(null); // the phone's "camera" or "review" sheet over a screen-log step
  const submittingFromSheet = useRef(false);
  const shotsSeen = useRef(0);
  const sheetRef = useRef(null);
  const timer = current.block === "timer";
  const command = current.block === "check" || current.block === "action";
  const act = current.action;
  const frozen = act?.status === "running"; // Skip and Redo wait until the command is stopped or has exited
  const canOverride = current.block === "check" && ["failed", "timeout"].includes(current.status);
  const now = useNow(timer && current.timer_end != null) + clockOffset;
  const left = secondsLeft(current.timer_end, now);
  const root = useRef(null);

  async function run(path, body) {
    setBusy(true);
    setProblem("");
    try {
      const result = await send(path, body);
      if (!result.ok && path.endsWith("/input")) submittingFromSheet.current = false;
      if (!result.ok && result.fields?.discard === "confirm") {
        const verb = path.endsWith("/skip") ? "skip" : "redo";
        setDiscard({ verb, message: discardMessage(verb, current.uid, result.error) });
        return result;
      }
      if (!result.ok && result.error && !Object.keys(result.fields ?? {}).length) setProblem(result.error);
      return result;
    } catch {
      setProblem("Could not reach the workbench. Try again.");
      return { ok: false };
    } finally {
      setBusy(false);
      // A button that kept focus would take the next Enter, and the next step is not the one it was pressed for.
      if (root.current?.contains(document.activeElement)) document.activeElement.blur();
    }
  }

  const off = busy || !connected;
  const uid = current.uid;
  const screenField = current.fields?.find((item) => item.type === "screen-log");
  const screenDraftField = screenField && screenDraft.value?.uid === uid ? screenDraft.value.fields?.[screenField.name] : null;
  if (screenDraftField) shotsSeen.current = screenDraftField.shots?.length ?? 0;
  // Text typed in the panel and not sent yet counts: the button has to say Review for a log the owner just typed.
  const primary = primaryFor(current, left,
    phone && screenField ? { hasText: hasScreenText(screenDraftField) || submitReady } : null);
  const press = primary && (primary.form ? () => document.getElementById(FORM)?.requestSubmit()
    : primary.sheet ? () => openSheet(primary.sheet)
    : () => run(stepPath(uid, primary.verb)));

  // The step moved, or the run ended, while the sheet was open. Our own Submit log is no surprise; someone else's Skip is,
  // so the run column says where the screen went.
  sheetRef.current = sheet;
  function sheetLost() {
    const ours = submittingFromSheet.current;
    submittingFromSheet.current = false;
    if (!sheetRef.current || ours) return;
    captureNotice.value = shotsSeen.current
      ? "This step is finished. The last screen was kept in the run folder."
      : "This step is finished.";
  }
  useEffect(() => {
    if (!sheet) return;
    sheetLost();
    setSheet(null);
  }, [uid]);
  useEffect(() => () => sheetLost(), []);
  async function openSheet(next) {
    if (next) captureNotice.value = ""; // a line left by an earlier sheet is old news, and a "kept" one would close this
    // A row edited or text typed a moment ago goes to the draft first: the panel it was typed in is about to be replaced.
    await settleScreenSaves(uid, (current.fields ?? []).filter((item) => item.type === "screen-log").map((item) => item.name));
    setSheet(next);
  }
  const sheetOpen = phone && screenField && current.block === "input" ? sheet : null;
  const [icon, name] = blockIcon(current.block);

  const canHold = current.auto_advance && !current.advance_held;
  const hold = () => run(stepPath(uid, "hold"));
  const keysReady = { ref: root, generation: uid };
  useKeys({
    Enter: () => (!primary || primary.off || off || aborting || overriding || stopping ? false : press()),
    s: () => (off || aborting || overriding || stopping || frozen || discard ? false : run(stepPath(uid, "skip"))),
    h: () => (!canHold || off || aborting || overriding || stopping || discard ? false : hold()),
    r: () => (off || aborting || overriding || stopping || frozen || act?.status === "blocked" || discard ? false
      : run(stepPath(uid, "redo"))),
  }, keysReady);

  const primaryButton = primary && html`<button type=${primary.form ? "submit" : "button"} form=${primary.form ? FORM : undefined}
    class="primary" aria-keyshortcuts="Enter" disabled=${off || primary.off || (primary.form && screenStep && !submitReady)}
    onClick=${primary.form ? undefined : press}>${primary.label}${!phone && html` <${Kbd}>↵<//>`}</button>`;
  const primaryNote = primary?.note && !phone && html`<span class="act-when">${primary.note}</span>`;

  return html`<div class="rstep-body" ref=${root}>
    <div class="rstep-head">
      <span class="rstep-block"><span aria-hidden="true">${icon}</span> ${name}</span>
      ${current.group && html`<span class="rstep-group">${current.group}</span>`}
      ${current.attempt > 1 && html`<span class="badge rstep-attempt" title=${"Attempt " + current.attempt}>Redo ${current.attempt}</span>`}
      <span class="rstep-count">Step ${state.index + 1} of ${state.total}${groupPos ? ` · ${groupPos}` : ""}</span>
    </div>
    <p class="rstep-text" role="status">${current.text}</p>
    ${current.hint && !command && html`<p class="rstep-hint">${current.hint}</p>`}
    ${command && html`<${CommandBlock} current=${current} runKey=${`${state.run.project}/${state.run.id}`} />`}
    ${current.block === "prompt" && html`<${KeyupHeard} current=${current} uid=${uid} />`}
    ${timer && html`<${TimerClock} current=${current} />`}
    <${AutoAdvance} current=${current} off=${off} phone=${phone} onHold=${hold} />
    ${current.block === "set-tags" && current.tags && html`<p class="rstep-hint">Sets ${Object.entries(current.tags)
      .map(([name, value]) => `${name} = ${value}`).join(", ")}.</p>`}
    ${current.block === "input" && html`<${InputForm} key=${uid} step=${current} uid=${uid} busy=${off} run=${run} phone=${phone}
      onReady=${screenStep ? setSubmitReady : null}
      sheet=${phone && screenStep ? {
        open: sheetOpen,
        onSheet: openSheet,
        run: { index: state.index, total: state.total },
        onStop: () => setAborting(true),
        onSubmit: () => {
          submittingFromSheet.current = true;
          document.getElementById(FORM)?.requestSubmit();
        },
        submitReady,
        submitFailed: () => { submittingFromSheet.current = false; },
        problem,
      } : null} />`}
    ${current.block === "set-tags" && current.choose && html`<${Choose} key=${uid} step=${current} uid=${uid} busy=${off} run=${run} />`}
    ${problem && html`<p class="rstep-error" role="alert">${problem}</p>`}
    <div class="rstep-actions">
      ${!phone && primaryButton}${primaryNote}
      ${!(phone && frozen) && html`<button type="button" disabled=${off || frozen} aria-keyshortcuts="s"
        onClick=${() => run(stepPath(uid, "skip"))}>Skip${!phone && html` <${Kbd}>S<//>`}</button>
      <button type="button" disabled=${off || frozen || act?.status === "blocked"} aria-keyshortcuts="r"
        onClick=${() => run(stepPath(uid, "redo"))}>Redo${!phone && html` <${Kbd}>R<//>`}</button>`}
      ${canOverride && html`<button type="button" class="danger" disabled=${off} onClick=${() => setOverriding(true)}>Override…</button>`}
      ${frozen && html`<button type="button" class="danger act-stop" disabled=${off || act.stopping}
        onClick=${() => setStopping(true)}>${act.stopping ? "Stopping…" : "Stop action…"}</button>`}
      ${!phone && html`<button type="button" class="danger rstep-abort-open" disabled=${!connected}
        onClick=${() => setAborting(true)}>Abort…</button>`}
    </div>
    ${phone && html`<div class="rstep-dock">
      <button type="button" class="danger rstep-stop" disabled=${!connected} onClick=${() => setAborting(true)}><span aria-hidden="true">■</span> Stop</button>
      ${primaryButton}
    </div>`}
    ${aborting && html`<${Abort} busy=${off} run=${run} cancel=${() => setAborting(false)} />`}
    ${stopping && html`<${StopDialog} uid=${uid} busy=${off} run=${run} cancel=${() => setStopping(false)} />`}
    ${overriding && html`<${OverrideDialog} uid=${uid} busy=${off} run=${run} cancel=${() => setOverriding(false)} />`}
    ${discard && html`<${DiscardDialog} message=${discard.message} verb=${discard.verb} busy=${off}
      onKeep=${() => setDiscard(null)}
      onConfirm=${() => {
        const verb = discard.verb;
        setDiscard(null);
        run(stepPath(uid, verb), { discard: true });
      }} />`}
  </div>`;
}

export function Analysis({ run }) {
  const job = analysisJob.value;
  const mine = job && job.run === `${run.run.project}/${run.run.id}`;
  if (!mine || !["queued", "running", "error"].includes(job.status)) return null;
  return html`<p class="rstep-hint" role="status">${job.status === "error" ? "The analysis stopped unexpectedly. Try Analyse again."
    : job.status === "queued" ? "Analysis queued…" : "Analysing" + (job.frac ? " " + Math.round(job.frac * 100) + " %" : "…")}</p>`;
}

// The primary button of a stopped run's card: it follows where the analysis stands, so the real next step (Show
// results) is on the card and not in a corner.
export function NextButton({ phone, analysable }) {
  const { analyse, connected, pending } = useCapture();
  const offer = useShowResults();
  if (offer.state === "analysing") return html`<button class="primary" disabled>Analysing</button>`;
  if (offer.state === "ready") return html`<button class="primary" onClick=${() => offer.show(phone)}>Show results</button>`;
  if (offer.state === "shown") {
    return phone
      ? html`<a class="button-link" href="#/results">Results are on the Results tab</a>`
      : html`<span class="rstep-hint">Results are on screen.</span>`;
  }
  return analysable && html`<button class="primary" disabled=${!connected || pending} onClick=${() => analyse(false)}>Analyse</button>`;
}

function Ended({ state, phone }) {
  const { bench } = useCapture();
  const { ended } = state;
  const hasSamples = bench?.bytes > 0 && bench.id === state.run.id;
  const words = {
    completed: "Run complete",
    aborted: "Run aborted",
    interrupted: "Run interrupted",
  }[ended.kind];
  return html`<div class="rstep-body">
    <p class="rstep-count">${state.timeline.name}</p>
    <p class="rstep-text" role="status">${words}</p>
    ${ended.reason && html`<p class="rstep-reason">Reason: ${ended.reason}</p>`}
    <${Analysis} run=${state} />
    <div class="rstep-actions">
      <${NextButton} phone=${phone} analysable=${hasSamples} />
      ${phone && html`<button type="button" onClick=${clearBench}>New run</button>`}
    </div>
  </div>`;
}

// The current step of a timeline run, or how the run ended. `groupPos` is "2 of 5 in group" when known.
function CaptureNotice() {
  const text = captureNotice.value;
  if (!text) return null;
  return html`<p class="rstep-hint cap-notice" role="status">${text}
    <button type="button" class="link-button" onClick=${() => { captureNotice.value = ""; }}>Dismiss</button></p>`;
}

export function StepCard({ state, phone, groupPos }) {
  const finishing = state.state === "finishing";
  return html`<section class="panel run-panel rstep-panel" aria-label="Run steps">
    <h2>${state.timeline.name}</h2>
    <${CaptureNotice} />
    ${state.state === "running" && state.current && html`<${Active} key=${state.run.id} run=${state} current=${state.current}
      phone=${phone} groupPos=${groupPos} />`}
    ${finishing && html`<div class="rstep-body"><p class="rstep-text" role="status">All steps done. Finishing the recording…</p>
      <${Analysis} run=${state} /></div>`}
    ${state.state === "ended" && html`<${Ended} state=${state} phone=${phone} />`}
  </section>`;
}
