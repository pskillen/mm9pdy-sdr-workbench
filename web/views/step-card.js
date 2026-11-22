import htm from "htm";
import { h } from "preact";
import { useEffect, useState } from "preact/hooks";
import { liveKeyups, serverState } from "../state.js";
import { useCapture } from "./freerun.js";

const html = htm.bind(h);

// Send a command for one step. The uid says which step it is for: a 409 means the step already moved on (another
// browser pressed it first), so it is ignored without a word and the next state message shows the new step.
async function send(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body ?? {}),
  });
  if (response.ok || response.status === 409) return { ok: response.ok };
  let data = {};
  try {
    data = await response.json();
  } catch {
    // keep the plain message below
  }
  return { ok: false, error: data.error || "Could not do that. Try again.", fields: data.fields ?? {} };
}

const stepPath = (uid, verb) => `/api/runs/current/steps/${encodeURIComponent(uid)}/${verb}`;

export function secondsLeft(timerEnd, now) {
  return timerEnd == null ? null : Math.max(0, Math.ceil(timerEnd - now / 1000));
}

function useNow(active) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(timer);
  }, [active]);
  return now;
}

function Field({ field, value, error, onChange }) {
  const label = field.name.replace(/_/g, " ");
  const required = field.required !== false;
  let control;
  if (field.type === "choice") {
    control = html`<select value=${value ?? ""} onChange=${(event) => onChange(event.currentTarget.value)}>
      <option value="">Choose…</option>
      ${field.options.map((option) => html`<option key=${option} value=${option}>${option}</option>`)}
    </select>`;
  } else {
    const number = field.type === "int" || field.type === "number";
    control = html`<input type=${number ? "number" : "text"} step=${field.type === "int" ? "1" : number ? "any" : undefined}
      inputmode=${number ? "decimal" : undefined} value=${value ?? ""} maxLength=${number ? undefined : 500}
      onInput=${(event) => onChange(event.currentTarget.value)} />`;
  }
  return html`<label>${label}${required ? "" : " (optional)"}${control}
    ${error && html`<span class="rstep-error" role="alert">${error}</span>`}</label>`;
}

function InputForm({ step, uid, busy, run }) {
  const [values, setValues] = useState({});
  const [picked, setPicked] = useState("");
  const [problem, setProblem] = useState(null);
  const keyups = liveKeyups.value;
  const pick = step.bind === "pick";

  async function submit(event) {
    event.preventDefault();
    const given = Object.fromEntries(Object.entries(values).filter(([, value]) => value !== ""));
    const chosen = keyups.find((item) => String(item.live_id ?? item.t0) === (picked || String(keyups.at(-1)?.live_id ?? keyups.at(-1)?.t0)));
    const body = { values: given };
    if (pick && chosen) body.keyup_t = (chosen.t0 + chosen.t1) / 2;
    setProblem(null);
    const result = await run(stepPath(uid, "input"), body);
    if (!result.ok && result.error) setProblem(result);
  }

  return html`<form class="rstep-form" onSubmit=${submit}>
    ${step.fields.map((field) => html`<${Field} key=${field.name} field=${field} value=${values[field.name]}
      error=${problem?.fields?.[field.name]} onChange=${(value) => setValues((old) => ({ ...old, [field.name]: value }))} />`)}
    ${pick && html`<label>Which key-up
      <select value=${picked} onChange=${(event) => setPicked(event.currentTarget.value)}>
        ${keyups.length === 0 && html`<option value="">None heard yet</option>`}
        ${keyups.map((item, index) => html`<option key=${item.live_id ?? item.t0} value=${String(item.live_id ?? item.t0)}>
          Key-up ${index + 1} at ${item.t0.toFixed(1)} s</option>`)}
      </select></label>`}
    ${step.bind === "latest-keyup" && html`<p class="field-hint">This goes with the latest key-up heard.</p>`}
    ${problem && !Object.keys(problem.fields ?? {}).length && html`<p class="rstep-error" role="alert">${problem.error}</p>`}
    <button class="primary" disabled=${busy}>Submit</button>
  </form>`;
}

function Choose({ step, uid, busy, run }) {
  const names = Object.keys(step.choose);
  const [picked, setPicked] = useState({});
  const [problem, setProblem] = useState("");

  async function choose(choice) {
    setProblem("");
    const result = await run(stepPath(uid, "choose"), choice);
    if (!result.ok && result.error) setProblem(result.error);
  }

  // One tag: a button per value answers at once. Several tags: pick each, then OK.
  return html`<div class="rstep-choose">
    ${names.map((name) => html`<div key=${name} class="rstep-choices" role="group" aria-label=${name}>
      ${names.length > 1 && html`<span class="rstep-choice-name">${name}</span>`}
      ${step.choose[name].map((value) => html`<button key=${value} type="button" disabled=${busy}
        class=${names.length === 1 ? "primary" : picked[name] === value ? "primary" : ""}
        aria-pressed=${names.length > 1 ? picked[name] === value : undefined}
        onClick=${() => names.length === 1 ? choose({ [name]: value }) : setPicked((old) => ({ ...old, [name]: value }))}>${value}</button>`)}
    </div>`)}
    ${names.length > 1 && html`<button type="button" class="primary" disabled=${busy || names.some((name) => picked[name] === undefined)}
      onClick=${() => choose(picked)}>OK</button>`}
    ${problem && html`<p class="rstep-error" role="alert">${problem}</p>`}
  </div>`;
}

function Abort({ busy, run, cancel }) {
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState("");

  async function submit(event) {
    event.preventDefault();
    const result = await run("/api/runs/current/abort", { reason });
    if (!result.ok) setProblem(result.fields?.reason ? "Say why you are stopping." : result.error ?? "");
  }

  return html`<form class="rstep-abort" onSubmit=${submit}>
    <label>Why are you stopping?
      <input type="text" maxLength="200" required autofocus value=${reason}
        onInput=${(event) => setReason(event.currentTarget.value)} /></label>
    ${problem && html`<p class="rstep-error" role="alert">${problem}</p>`}
    <div class="rstep-actions">
      <button class="danger" disabled=${busy || !reason.trim()}>Abort run</button>
      <button type="button" onClick=${cancel}>Keep going</button>
    </div>
  </form>`;
}

function Active({ run: state, current }) {
  const { connected } = useCapture();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [aborting, setAborting] = useState(false);
  const timer = current.block === "timer";
  const now = useNow(timer && current.timer_end != null);
  const left = secondsLeft(current.timer_end, now);

  async function run(path, body) {
    setBusy(true);
    setProblem("");
    try {
      const result = await send(path, body);
      if (!result.ok && result.error && !Object.keys(result.fields ?? {}).length) setProblem(result.error);
      return result;
    } catch {
      setProblem("Could not reach the workbench. Try again.");
      return { ok: false };
    } finally {
      setBusy(false);
    }
  }

  const off = busy || !connected;
  const uid = current.uid;
  const group = current.group ? `${current.group} · ` : "";
  return html`<div class="rstep-body">
    <p class="rstep-count">${group}Step ${state.index + 1} of ${state.total}${current.attempt > 1 ? ` · attempt ${current.attempt}` : ""}</p>
    <p class="rstep-text" role="status">${current.text}</p>
    ${current.hint && html`<p class="rstep-hint">${current.hint}</p>`}
    ${current.block === "prompt" && current.expect && html`<p class="rstep-hint">${
      `Expect ${current.expect.keyups} ${current.expect.keyups === 1 ? "key-up" : "key-ups"}.`}</p>`}
    ${current.block === "timer" && html`<p class="rstep-timer" aria-label="Seconds left">${
      current.timer_end == null ? current.seconds : left} <small>s</small></p>`}
    ${current.block === "set-tags" && current.tags && html`<p class="rstep-hint">Sets ${Object.entries(current.tags)
      .map(([name, value]) => `${name} = ${value}`).join(", ")}.</p>`}
    ${current.block === "input" && html`<${InputForm} key=${uid} step=${current} uid=${uid} busy=${off} run=${run} />`}
    ${current.block === "set-tags" && current.choose && html`<${Choose} key=${uid} step=${current} uid=${uid} busy=${off} run=${run} />`}
    ${!aborting && html`<div class="rstep-actions">
      ${current.block === "prompt" && html`<button class="primary" disabled=${off} onClick=${() => run(stepPath(uid, "next"))}>Next</button>`}
      ${current.block === "set-tags" && current.tags && html`<button class="primary" disabled=${off}
        onClick=${() => run(stepPath(uid, "next"))}>Next</button>`}
      ${timer && current.timer_end == null && html`<button class="primary" disabled=${off}
        onClick=${() => run(stepPath(uid, "start-timer"))}>Start</button>`}
      ${timer && current.timer_end != null && html`<button class="primary" disabled=${off || left > 0}
        onClick=${() => run(stepPath(uid, "next"))}>Next</button>`}
      <button type="button" disabled=${off} onClick=${() => run(stepPath(uid, "skip"))}>Skip</button>
      <button type="button" disabled=${off} onClick=${() => run(stepPath(uid, "redo"))}>Redo</button>
      <button type="button" class="danger" disabled=${!connected} onClick=${() => setAborting(true)}>Abort</button>
    </div>`}
    ${aborting && html`<${Abort} busy=${off} run=${run} cancel=${() => setAborting(false)} />`}
    ${problem && html`<p class="rstep-error" role="alert">${problem}</p>`}
  </div>`;
}

function Ended({ state }) {
  const { analyse, connected, current, pending } = useCapture();
  const { ended } = state;
  const hasSamples = current?.bytes > 0 && current.id === state.run.id;
  const words = {
    completed: "Run complete",
    aborted: "Run aborted",
    interrupted: "Run interrupted",
  }[ended.kind];
  return html`<div class="rstep-body">
    <p class="rstep-count">${state.timeline.name}</p>
    <p class="rstep-text" role="status">${words}</p>
    ${ended.reason && html`<p class="rstep-reason">Reason: ${ended.reason}</p>`}
    <div class="rstep-actions">
      ${hasSamples && html`<button class="primary" disabled=${!connected || pending} onClick=${() => analyse(false)}>Analyse</button>`}
    </div>
  </div>`;
}

export function StepCard() {
  const state = serverState.value.run?.value;
  if (!state) return null;
  const finishing = state.state === "finishing";
  return html`<section class="panel run-panel rstep-panel" aria-label="Run steps">
    <h2>${state.timeline.name}</h2>
    ${state.state === "running" && state.current && html`<${Active} key=${state.run.id} run=${state} current=${state.current} />`}
    ${finishing && html`<div class="rstep-body"><p class="rstep-text" role="status">All steps done. Finishing the recording…</p></div>`}
    ${state.state === "ended" && html`<${Ended} state=${state} />`}
    ${state.state === "running" && state.up_next.length > 0 && html`<p class="rstep-next">Up next: ${state.up_next[0].text}</p>`}
    ${Object.keys(state.tags).length > 0 && html`<p class="rstep-tags" aria-label="Tags in force">${
      Object.entries(state.tags).map(([name, value]) => html`<span key=${name} class="badge">${name}: ${value}</span>`)}</p>`}
  </section>`;
}
