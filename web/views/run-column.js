import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { conn, runSteps, serverState } from "../state.js";
import { Rail } from "./rail.js";
import { StepCard } from "./step-card.js";
import { UpNext } from "./up-next.js";

const html = htm.bind(h);
const NONE = [];

// The tags in force, with a tag that just changed lit for two seconds.
function TagsBar({ tags }) {
  const before = useRef(tags);
  const [lit, setLit] = useState([]);
  useEffect(() => {
    const changed = Object.keys(tags).filter((name) => before.current[name] !== tags[name]);
    before.current = tags;
    if (!changed.length) return;
    setLit(changed);
    const timer = setTimeout(() => setLit([]), 2000);
    return () => clearTimeout(timer);
  }, [tags]);
  const entries = Object.entries(tags);
  return html`<div class="tags-bar">
    <span class="tags-title">Tags now</span>
    <p class="rstep-tags" aria-label="Tags in force">${entries.length === 0 ? html`<span class="live-muted">none yet</span>`
      : entries.map(([name, value]) => html`<span key=${name} class=${"chip tag-chip" + (lit.includes(name) ? " lit" : "")}>
        ${name} = <b>${value}</b></span>`)}</p>
  </div>`;
}

// The run's timeline (steps with their text and group) and its step instances, read again whenever the step moves.
function useRunData(state) {
  const connected = conn.value === "open";
  const [timeline, setTimeline] = useState({ key: "", steps: NONE });
  const project = state.run.project;
  const key = `${project}/${state.timeline.id}`;

  useEffect(() => {
    if (!connected) return;
    const request = new AbortController();
    fetch(`/api/projects/${encodeURIComponent(project)}`, { cache: "no-store", signal: request.signal })
      .then((response) => (response.ok ? response.json() : Promise.reject(new Error())))
      .then((detail) => setTimeline({ key, steps: detail.timelines?.[state.timeline.id]?.steps ?? NONE }))
      .catch(() => {});
    return () => request.abort();
  }, [connected, key]);

  // Read again when the step moves, and when its command fails or times out (the rail shows that).
  const moved = `${state.run.id}/${state.state}/${state.current?.uid}/${state.index}/${state.current?.status}`;
  useEffect(() => {
    if (!connected) return;
    const request = new AbortController();
    fetch("/api/runs/current/steps", { cache: "no-store", signal: request.signal })
      .then((response) => (response.ok ? response.json() : Promise.reject(new Error())))
      .then((body) => {
        if (body.run?.id === state.run.id) runSteps.value = { run: body.run, steps: body.steps, inputs: body.inputs ?? [] };
      })
      .catch(() => {});
    return () => request.abort();
  }, [connected, moved]);

  return timeline.key === key ? timeline.steps : NONE;
}

function groupPosition(steps, current) {
  if (!current?.group) return "";
  const mine = steps.filter((step) => step.group === current.group);
  const at = mine.findIndex((step) => step.id === current.step_id);
  return at < 0 || mine.length < 2 ? "" : `${at + 1} of ${mine.length} in group`;
}

// The Run column for a timeline run, top to bottom: tags bar, the current step, up next, all steps.
export function RunColumn({ phone }) {
  const state = serverState.value.run?.value;
  if (!state) return null;
  return html`<${Column} state=${state} phone=${phone} />`;
}

function Column({ state, phone }) {
  const steps = useRunData(state);
  const mine = runSteps.value.run?.id === state.run.id ? runSteps.value : { steps: NONE, inputs: NONE };
  const live = state.state !== "ended";
  return html`<div class="run-column">
    ${live && html`<${TagsBar} tags=${state.tags} />`}
    <${StepCard} state=${state} phone=${phone} groupPos=${groupPosition(steps, state.current)} />
    ${state.state === "running" && html`<${UpNext} run=${state} />`}
    ${live && html`<${Rail} steps=${steps} instances=${mine.steps} inputs=${mine.inputs} tags=${state.tags} phone=${phone} />`}
  </div>`;
}
