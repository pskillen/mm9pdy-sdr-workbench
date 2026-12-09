import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { formatFrequency } from "../format.js";
import { useKeys } from "../keyboard.js";
import { factsLine, timelineFacts } from "../run-model.js";
import { conn, serverState } from "../state.js";
import { lastTimeline, rememberTimeline } from "../timeline-choice.js";
import { CaptureFields, sampleRate, useCapture } from "./freerun.js";
import { LastRun } from "./last-run.js";
import { Rail } from "./rail.js";

const html = htm.bind(h);
const NONE = [];

// One timeline of a project as the server holds it: its steps, frequency id and recording window. Read once per
// project and timeline, and again when either changes.
export function useTimelineSteps(project, timelineId) {
  const connected = conn.value === "open";
  const key = `${project}/${timelineId}`;
  const [found, setFound] = useState({ key: "", timeline: null });

  useEffect(() => {
    if (!connected || !project || !timelineId) return;
    const request = new AbortController();
    fetch(`api/projects/${encodeURIComponent(project)}`, { cache: "no-store", signal: request.signal })
      .then((response) => (response.ok ? response.json() : Promise.reject(new Error())))
      .then((detail) => setFound({ key, timeline: detail.timelines?.[timelineId] ?? null }))
      .catch(() => {});
    return () => request.abort();
  }, [connected, key]);

  const timeline = found.key === key ? found.timeline : null;
  return { steps: timeline?.steps ?? NONE, loaded: found.key === key, timeline };
}

function settingsLine(form, timeline, frequencies) {
  const channel = frequencies.find((item) => item.id === timeline?.frequency);
  const gain = form.gain_mode === "auto" ? "auto gain" : `${form.gain} dB`;
  const minutes = Math.ceil((timeline?.recording?.max_s ?? 3600) / 60);
  return [channel && `${channel.label} · ${formatFrequency(channel.hz)}`, gain, sampleRate(form.sample_rate),
    timeline && `up to ${minutes} min`].filter(Boolean).join(" · ");
}

// Before Start, in a project that has a timeline: the timeline by name with every step listed, and the choice to
// follow it (a guided run) or to record freely.
export function Ready({ phone }) {
  const { connected, defaults, edit, form, pending, readOnly, recording, setMode, start, state } = useCapture();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const project = serverState.value.project?.value;
  const timelines = project?.timelines ?? NONE;
  const ids = timelines.map((item) => item.id);
  const remembered = lastTimeline(project?.id);
  const selected = [form.timeline, remembered].find((id) => ids.includes(id)) ?? ids[0];
  const { steps, timeline } = useTimelineSteps(project?.id, selected);
  const name = timelines.find((item) => item.id === selected)?.name ?? "";
  const ready = connected && !pending && !readOnly;

  function begin() {
    if (!ready) return false;
    rememberTimeline(project.id, selected);
    start({ timeline: selected });
  }
  const card = useRef(null);
  // The card carries data-keys-ready once Enter is bound (after paint): a press before that is lost.
  useKeys({ Enter: () => begin() }, { ref: card, generation: "ready" });

  return html`<div class="run-column">
    <section class="panel run-panel ready-panel" aria-label="Guided run" ref=${card}>
      <h2>Guided run</h2>
      <div class="run-content ready-body">
        <p class="ready-state"><span class="ready-now">READY <small>not recording yet</small></span>
          <span class="ready-facts">${factsLine(timelineFacts(steps))}</span></p>
        ${timelines.length > 1
          ? html`<select class="ready-title" aria-label="Timeline" value=${selected}
              onChange=${(event) => { rememberTimeline(project.id, event.currentTarget.value); edit("timeline", event.currentTarget.value); }}>
              ${timelines.map((item) => html`<option key=${item.id} value=${item.id}>${item.name}</option>`)}
            </select>`
          : html`<h3 class="ready-title">${name}</h3>`}
        <p class="ready-hint">The steps below tell you when to key up and what to change on the radio.
          Recording starts when you press Start.</p>
        <p class="ready-settings-line">${settingsLine(form, timeline, project?.frequencies ?? NONE)}
          ${" "}<button type="button" class="link-button" aria-expanded=${settingsOpen}
            onClick=${() => setSettingsOpen(!settingsOpen)}>Change settings…</button></p>
        ${settingsOpen && html`<fieldset class="ready-fields" disabled=${pending}>
          <${CaptureFields} form=${form} edit=${edit} defaults=${defaults} recording=${recording} state=${state} />
        </fieldset>`}
        ${readOnly && html`<p class="field-hint" role="status">This project is read-only: it was ${readOnly}.</p>`}
        <${LastRun} project=${project?.id} />
        <div class=${phone ? "rstep-dock" : "ready-actions"}>
          <button type="button" class="ready-free" onClick=${() => { edit("timeline", ""); setMode("free"); }}>Free run instead</button>
          <button type="button" class="primary" disabled=${!ready} onClick=${begin}>Start guided run
            ${" "}<kbd aria-hidden="true">↵</kbd></button>
        </div>
      </div>
    </section>
    <${Rail} ready steps=${steps} instances=${NONE} inputs=${NONE} tags=${{}} phone=${phone} />
  </div>`;
}
