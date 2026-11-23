import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { adoptTail, clockScale, cueLabel, plainLine } from "../run-model.js";
import { actionOutput, clockOffset } from "../state.js";
import { deviceLabel } from "../ws.js";
import { Clock, useNow } from "./clock.js";

const html = htm.bind(h);

export const stepPath = (uid, verb) => `/api/runs/current/steps/${encodeURIComponent(uid)}/${verb}`;

// What the command has printed, as `{lines, done, exit}`. The `job` messages fill `actionOutput`; a card that opens late
// (a reload, a second browser) or that missed a batch reads the tail from the server once.
function useOutput(runKey, uid, started) {
  const key = `${runKey}|${uid}`;
  const held = actionOutput.value[key];
  const need = started && (!held || held.gap);
  useEffect(() => {
    if (!need) return;
    const request = new AbortController();
    fetch(stepPath(uid, "output"), { cache: "no-store", signal: request.signal })
      .then((response) => (response.ok ? response.json() : Promise.reject(new Error())))
      .then((body) => {
        const all = actionOutput.peek();
        actionOutput.value = { ...all, [key]: adoptTail(all[key], body) };
      })
      .catch(() => {});
    return () => request.abort();
  }, [key, need]);
  return held ?? { from: 0, lines: [], gap: false, done: false, exit: null };
}

// The command's output, mono, following the newest line unless the owner scrolled up to read.
function Console({ lines, label }) {
  const box = useRef(null);
  const follow = useRef(true);
  useEffect(() => {
    if (follow.current && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [lines.length]);
  function scrolled() {
    const element = box.current;
    follow.current = element.scrollHeight - element.scrollTop - element.clientHeight < 12;
  }
  return html`<pre class="act-console" ref=${box} tabindex="0" role="log" aria-label=${label} onScroll=${scrolled}>${
    lines.length ? lines.map(plainLine).join("\n") : html`<span class="act-quiet">no output yet</span>`}</pre>`;
}

// The resolved command, each argument as it will run, with the parts a placeholder filled lit.
function Argv({ act }) {
  if (!act.parts) return null;
  return html`<p class="act-argv" role="group" aria-label="Command that will run">
    <span class="act-label">argv</span>
    ${act.shell && html`<span class="chip act-shell" title="This command is a shell given a command string, so it runs whatever that string says">runs a shell</span>`}
    ${act.parts.map((arg, index) => html`<span key=${index} class="act-arg">${arg.map(([text, lit], at) =>
      lit ? html`<mark key=${at} class="act-lit">${text}</mark>` : text)}${" "}</span>`)}
  </p>`;
}

// Where it runs, which secrets it was given by name (never a value), and how long it may take.
function Meta({ act }) {
  return html`<p class="act-meta">
    <span>cwd <code>${act.cwd}</code></span>
    ${act.env.length > 0 && html`<span>env ${act.env.map((item) => html`<span key=${item.name}
      class=${"act-env" + (item.set ? "" : " missing")}>${item.name} <b aria-label=${item.set ? "set" : "missing"}>${
      item.set ? "✓" : "✗"}</b></span>`)}</span>`}
    <span>timeout ${act.timeout_s} s</span>
  </p>`;
}

const CLOCK_WORDS = { waiting: "ready", running: "running", ok: "finished" };

function elapsedOf(act, now) {
  if (act.started == null) return 0;
  const end = act.status === "running" ? now / 1000 : (act.ended ?? now / 1000);
  return Math.max(0, end - act.started);
}

function ExitChip({ act }) {
  if (act.status === "running" || act.exit == null) return null;
  return html`<span class=${"chip act-exit " + (act.exit === 0 ? "ok" : "bad")}>exit ${act.exit}</span>`;
}

// One line saying where the command stands.
function StatusLine({ act, kind }) {
  const words = {
    waiting: act.message || "ready · press Go to start · one command at a time",
    blocked: act.message,
    running: act.stopping ? "stopping…" : "running · exit code when it ends · one command at a time",
    ok: kind === "check" ? "passed" : "finished",
    failed: !act.message || act.message.startsWith("Exited with code") ? "failed" : act.message,
    timeout: act.message || "timed out",
    stopped: act.message || "stopped by you",
    error: act.message,
  }[act.status] ?? act.status;
  const bad = ["blocked", "failed", "timeout", "stopped", "error"].includes(act.status);
  return html`<p class=${"act-status" + (bad ? " bad" : act.status === "ok" ? " ok" : "")} role="status">
    ${act.status === "running" ? html`<span class="act-dot" aria-hidden="true"></span>` : null}
    <span>${words}</span><${ExitChip} act=${act} />
  </p>`;
}

// The action: its clock counting up with the cue tick, the hint as a callout lit at the cue, the output, the exit code.
function ActionBody({ current, runKey, act }) {
  const running = act.status === "running";
  const now = useNow(running, 100) + clockOffset;
  const elapsed = elapsedOf(act, now);
  const cue = current.cue_s ?? null;
  const { total, note } = clockScale({ trackS: act.track_s, cue, elapsed });
  const out = useOutput(runKey, current.uid, Boolean(act.log));
  const showClock = act.argv && act.status !== "blocked";
  const lit = running && cue != null && elapsed >= cue - 1 && elapsed < cue + 5;
  return html`<div class="act-body">
    ${showClock && html`<${Clock} mode="up" elapsed=${elapsed} total=${total} cue=${cue ?? undefined}
      cueText=${cue == null ? undefined : cueLabel(current.cue_text, cue)}
      label=${CLOCK_WORDS[act.status] ?? "stopped"} note=${note} />`}
    ${act.status === "waiting" && current.confirm && html`<p class="act-confirm" role="note">${current.confirm}</p>`}
    ${current.hint && html`<p class=${"act-callout" + (lit ? " cue-now" : "")} role="note">${current.hint}</p>`}
    <${Argv} act=${act} />
    ${act.argv && html`<${Meta} act=${act} />`}
    ${act.log && html`<${Console} lines=${out.lines} label="Command output" />`}
    <${StatusLine} act=${act} kind="action" />
  </div>`;
}

// The check: a spinner while it runs, then a green tick, or red with what it printed.
function CheckBody({ current, runKey, act }) {
  const out = useOutput(runKey, current.uid, Boolean(act.log));
  const failed = ["failed", "timeout", "stopped", "error"].includes(act.status);
  return html`<div class=${"act-body act-check" + (failed ? " red" : "")}>
    ${current.hint && html`<p class="act-callout">${current.hint}</p>`}
    <${Argv} act=${act} />
    ${act.argv && html`<${Meta} act=${act} />`}
    ${act.status === "running" && html`<p class="act-status" role="status"><span class="act-spin" aria-hidden="true"></span>
      <span>checking…</span></p>`}
    ${act.log && (failed || out.lines.length > 0) && html`<${Console} lines=${out.lines} label="Check output" />`}
    ${act.status !== "running" && html`<${StatusLine} act=${act} kind="check" />`}
  </div>`;
}

export function CommandBlock({ current, runKey }) {
  const act = current.action;
  if (!act) return null;
  return current.block === "action"
    ? html`<${ActionBody} current=${current} runKey=${runKey} act=${act} />`
    : html`<${CheckBody} current=${current} runKey=${runKey} act=${act} />`;
}

// Letting a failed check pass is the owner's call, and the record keeps who made it.
export function OverrideDialog({ uid, busy, run, cancel }) {
  const dialog = useRef(null);
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState("");
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  async function submit(event) {
    event.preventDefault();
    const result = await run(stepPath(uid, "override"), { device: deviceLabel(), note });
    if (result.ok || result.stale) cancel();
    else setProblem(result.fields?.note ? "Say why you are letting it pass." : (result.error ?? ""));
  }
  return html`<dialog ref=${dialog} class="abort-dialog" aria-labelledby="override-title" onClose=${cancel}>
    <form class="rstep-abort" onSubmit=${submit}>
      <h2 id="override-title">Override this check</h2>
      <p class="rstep-hint">The run carries on. The run record keeps that this check failed, that you let it pass, and why.</p>
      <label>Why are you letting it pass?
        <input type="text" maxLength="200" required value=${note} onInput=${(event) => setNote(event.currentTarget.value)} /></label>
      ${problem && html`<p class="rstep-error" role="alert">${problem}</p>`}
      <div class="rstep-actions">
        <button class="danger" disabled=${busy || !note.trim()}>Override</button>
        <button type="button" onClick=${() => dialog.current?.close()}>Cancel</button>
      </div>
    </form>
  </dialog>`;
}

// Stopping a running command ends it mid-way, and a send that is cut short wastes the capture, so it asks first.
export function StopDialog({ uid, busy, run, cancel }) {
  const dialog = useRef(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  async function submit(event) {
    event.preventDefault();
    await run(stepPath(uid, "stop"));
    cancel();
  }
  return html`<dialog ref=${dialog} class="abort-dialog" aria-labelledby="stop-title" onClose=${cancel}>
    <form class="rstep-abort" onSubmit=${submit}>
      <h2 id="stop-title">Stop this command</h2>
      <p class="rstep-hint">The command is stopped now, and the step is marked failed (stopped by you). The recording goes on.</p>
      <div class="rstep-actions">
        <button class="danger" disabled=${busy}>Stop action</button>
        <button type="button" onClick=${() => dialog.current?.close()}>Keep running</button>
      </div>
    </form>
  </dialog>`;
}
