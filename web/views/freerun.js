import htm from "htm";
import { createContext, h } from "preact";
import { useContext, useEffect, useRef, useState } from "preact/hooks";
import { formatFrequency } from "../format.js";
import { conn, serverState } from "../state.js";
import { RecorderError } from "./errors.js";

const html = htm.bind(h);
const Capture = createContext(null);
export const useCapture = () => useContext(Capture);

export function sampleRate(rate) {
  return rate >= 1e6 ? `${rate / 1e6} MS/s` : `${rate / 1e3} kS/s`;
}

export function tuningOffset(offset) {
  if (!offset) return "no tuning offset";
  return `tuned ${offset > 0 ? "−" : "+"}${Math.abs(offset) / 1000} kHz`;
}

export function recorderSource(source) {
  return source === "rtl_sdr" ? "rtl_sdr: no digital AGC" : source;
}

async function read(path, signal) {
  const response = await fetch(path, { cache: "no-store", signal });
  if (!response.ok) throw new Error();
  return response.json();
}

export function CaptureControls({ children }) {
  const connected = conn.value === "open";
  const parts = serverState.value;
  const recording = parts.recording?.value;
  const recorder = parts.recorder?.value;
  const error = parts.error?.value?.message;
  const state = recording?.state ?? "idle";
  const { project, id } = recording?.run ?? {};
  const currentKey = id ? `${state}/${project}/${id}` : state === "idle" ? "last" : null;
  const active = ["starting", "recording", "stopping"].includes(state);
  const [defaults, setDefaults] = useState(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [reload, setReload] = useState(0);
  const [latest, setLatest] = useState(null);
  const [edits, setEdits] = useState({});
  const [attempt, setAttempt] = useState(null);
  const [pending, setPending] = useState(false);
  const [stopPending, setStopPending] = useState(false);
  const [issue, setIssue] = useState("");
  const [editingError, setEditingError] = useState(null);

  // A run starts with the current project's frequency and dongle settings, so a new project means new defaults
  // and drops what was typed for the old one.
  const projectId = parts.project?.value.id;
  const readOnly = parts.project?.value.read_only ? parts.project.value.reason : null;
  useEffect(() => {
    setEdits({});
  }, [projectId]);

  useEffect(() => {
    if (!connected) return;
    const request = new AbortController();
    read("/api/dongle/defaults", request.signal).then((data) => {
      if (request.signal.aborted) return;
      setDefaults(data);
      setLoadFailed(false);
    }).catch(() => {
      if (!request.signal.aborted) setLoadFailed(true);
    });
    return () => request.abort();
  }, [connected, reload, projectId]);

  useEffect(() => {
    if (!connected || !currentKey) return;
    const request = new AbortController();
    setLatest(null);
    read("/api/runs/current", request.signal).then((run) => {
      if (!request.signal.aborted && (!id || (run?.id === id && run.project === project))) {
        setLatest({ key: currentKey, run });
      }
    }).catch(() => {
      // The state band can still show the live counters without the run metadata.
    });
    return () => request.abort();
  }, [connected, currentKey]);

  useEffect(() => {
    if (state === "idle") setAttempt(null);
  }, [state]);

  const current = latest?.key === currentKey ? latest.run : null;
  const form = defaults && {
    frequency: `${defaults.frequency_hz / 1e6}M`,
    gain_mode: defaults.gain === "auto" ? "auto" : "manual",
    gain: defaults.gain === "auto" ? 28 : defaults.gain,
    digital_agc: defaults.digital_agc,
    ppm: defaults.ppm,
    sample_rate: defaults.sample_rate,
    max_s: 3600,
    label: "",
    timeline: "", // "" is a free run
    ...edits,
  };

  async function post(path, fallback, body) {
    // Stop has its own flag: it must work while a Start still waits for the recorder's first buffer.
    const isStop = path.endsWith("/stop");
    if (!connected || (isStop ? stopPending : pending)) return;
    setIssue("");
    (isStop ? setStopPending : setPending)(true);
    try {
      const response = await fetch(path, {
        method: "POST",
        ...(body && { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
      });
      if (response.ok) return;
      const data = await response.json();
      const validation = {
        frequency: "Enter a frequency between 24 MHz and 1.7 GHz, such as 433.4M.",
        gain: "Enter a gain between 0 and 50 dB.",
        ppm: "Enter a PPM correction between −200 and 200.",
        sample_rate: "Choose a supported sample rate.",
        max_s: "Enter a maximum length between 1 and 3600 seconds.",
        label: "Keep the run label to 80 characters.",
      };
      const field = Array.isArray(data.detail) ? data.detail[0]?.loc?.[1] : null;
      setIssue(data.error || validation[field] || fallback);
    } catch {
      setIssue(fallback);
    } finally {
      (isStop ? setStopPending : setPending)(false);
    }
  }

  function start() {
    if (!form || !connected || pending || active) return;
    const { gain_mode, timeline, ...settings } = form;
    const body = {
      ...settings,
      frequency: settings.frequency.trim(),
      gain: gain_mode === "auto" ? "auto" : Number(settings.gain),
      ppm: Number(settings.ppm),
      max_s: Number(settings.max_s),
    };
    // A timeline run tunes to the timeline's own frequency and keeps to its recording window.
    if (timeline) {
      delete body.frequency;
      body.timeline = timeline;
    }
    setAttempt(body);
    post("/api/runs", "Could not start the recording. Try again.", body);
  }

  const capture = {
    connected, recording, recorder, error, state, active, current, defaults, attempt, form, issue, pending, stopPending, readOnly,
    loadFailed, retryLoad: () => { setLoadFailed(false); setReload(reload + 1); },
    edit: (name, value) => setEdits((previous) => ({ ...previous, [name]: value })),
    start,
    stop: () => post("/api/runs/current/stop", "Could not stop the recording. Try again."),
    analyse: (now) => post("/api/runs/current/analyse", "Could not start the analysis. Try again.", { now }),
    showError: state === "error" && error && editingError !== parts.error.rev,
    editSettings: () => { setEditingError(parts.error.rev); setIssue(""); },
  };

  return html`<${Capture.Provider} value=${capture}>${children}<//>`;
}

// "433.4M": how the Frequency field spells a project frequency.
const spell = (hz) => `${hz / 1e6}M`;

// The project's frequencies as a select, with "Other…" for anything else. The Frequency field stays the value that
// is sent, so typing still works and a choice here only fills it.
function Channel({ frequencies, form, edit, input }) {
  const [other, setOther] = useState(false);
  const project = serverState.value.project?.value.id;
  useEffect(() => setOther(false), [project]);
  const match = frequencies.find((item) => spell(item.hz) === form.frequency.trim());
  const value = !other && match ? match.id : "other";
  function choose(event) {
    const item = frequencies.find((entry) => entry.id === event.currentTarget.value);
    setOther(!item);
    if (item) edit("frequency", spell(item.hz));
    else input.current?.focus();
  }
  return html`<label>Channel <select aria-label="Channel" value=${value} onChange=${choose}>
    ${frequencies.map((item) => html`<option key=${item.id} value=${item.id}>${item.label} · ${formatFrequency(item.hz)}</option>`)}
    <option value="other">Other…</option>
  </select></label>`;
}

// Free run, or one of the current project's timelines. A timeline that uses checks or actions cannot start yet.
function TimelineChoice({ timelines, form, edit }) {
  return html`<label class="run-timeline">Run <select aria-label="Timeline" value=${form.timeline}
    onChange=${(event) => edit("timeline", event.currentTarget.value)}>
    <option value="">Free run</option>
    ${timelines.map((item) => html`<option key=${item.id} value=${item.id} disabled=${!item.runnable}>${item.name}${
      item.runnable ? "" : " (needs checks or actions: a later version)"}</option>`)}
  </select></label>`;
}

export function FreeRun() {
  const { active, connected, defaults, edit, editSettings, error, form, loadFailed, pending,
    readOnly, recording, retryLoad, showError, start, state } = useCapture();
  const frequencyInput = useRef(null);
  const frequencies = serverState.value.project?.value.frequencies ?? [];
  const timelines = serverState.value.project?.value.timelines ?? [];
  const run = serverState.value.run?.value;
  // While a timeline run is going, the step card has the Run column.
  if (run && run.state !== "ended" && !showError) return null;
  const chosen = timelines.find((item) => item.id === form?.timeline);

  return html`<section class="panel run-panel" aria-label="Run">
    <h2>Run</h2>
    ${showError && html`<${RecorderError} message=${error} retry=${start} edit=${editSettings}
      retryDisabled=${!connected || !form || pending} editDisabled=${pending} />`}
    ${!showError && !form && html`<div class="run-content">
      <p role="status">${loadFailed ? "Could not load the dongle settings." : "Loading dongle settings…"}</p>
      ${loadFailed && html`<button type="button" disabled=${!connected} onClick=${retryLoad}>Reload settings</button>`}
    </div>`}
    ${!showError && form && html`<div class="run-content">
      <h3>${chosen ? chosen.name : "Free run"}</h3>
      <form onSubmit=${(event) => { event.preventDefault(); start(); }}>
        <fieldset disabled=${active || pending}>
          ${timelines.length > 0 && html`<${TimelineChoice} timelines=${timelines} form=${form} edit=${edit} />`}
          ${!chosen && frequencies.length > 0 && html`<${Channel} frequencies=${frequencies} form=${form} edit=${edit} input=${frequencyInput} />`}
          ${!chosen && html`<label>Frequency <input ref=${frequencyInput} type="text" spellcheck="false" required value=${form.frequency}
            onInput=${(event) => edit("frequency", event.currentTarget.value)} /></label>`}
          ${chosen && html`<p class="field-hint">The timeline sets the frequency and how long it records.</p>`}
          <label>Gain <select aria-label="Gain" value=${form.gain_mode}
            onChange=${(event) => edit("gain_mode", event.currentTarget.value)}>
            <option value="auto">Auto</option><option value="manual">Manual</option>
          </select></label>
          ${form.gain_mode === "manual" && html`<label>Gain (dB)
            <input type="number" min="0" max="50" step="any" required value=${form.gain}
              onInput=${(event) => edit("gain", event.currentTarget.value)} /></label>`}
          <label class="check-control"><input type="checkbox" checked=${form.digital_agc}
            onChange=${(event) => edit("digital_agc", event.currentTarget.checked)} />Digital AGC</label>
          ${(form.gain_mode === "auto" || form.gain === "0") && html`<p class="field-hint">
            Auto gain can clip strong signals. Gain 0 also selects Auto. Bench captures on Auto clipped 21–27% of I/Q bytes.
          </p>`}
          <label>PPM correction <input type="number" min="-200" max="200" required value=${form.ppm}
            onInput=${(event) => edit("ppm", event.currentTarget.value)} /></label>
          <label>Sample rate <select aria-label="Sample rate" value=${form.sample_rate}
            onChange=${(event) => edit("sample_rate", Number(event.currentTarget.value))}>
            ${[...new Set([240000, 1024000, defaults.sample_rate])].map((rate) =>
              html`<option key=${rate} value=${rate}>${sampleRate(rate)}</option>`)}
          </select></label>
          ${state === "idle" && recording && html`<p class="field-hint">
            ≈ ${Math.round(recording.seconds_left * defaults.sample_rate / form.sample_rate / 60)} minutes fit under the cap
          </p>`}
          <label>Max length (seconds) <input type="number" min="1" max="3600" required value=${form.max_s}
            onInput=${(event) => edit("max_s", event.currentTarget.value)} /></label>
          <label>Label (optional) <input type="text" maxLength="80" value=${form.label}
            onInput=${(event) => edit("label", event.currentTarget.value)} /></label>
        </fieldset>
        ${readOnly && html`<p class="field-hint" role="status">This project is read-only: it was ${readOnly}.</p>`}
        <button class="primary" disabled=${!connected || pending || active || Boolean(readOnly)}>Start</button>
      </form>
    </div>`}
  </section>`;
}
