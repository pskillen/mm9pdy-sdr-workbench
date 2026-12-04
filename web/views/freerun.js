import htm from "htm";
import { Fragment, createContext, h } from "preact";
import { useContext, useEffect, useRef, useState } from "preact/hooks";
import { formatFrequency } from "../format.js";
import { benchRun, conn, serverState } from "../state.js";
import { RecorderError } from "./errors.js";
import { FreeRunCard } from "./free-card.js";
import { LastRun } from "./last-run.js";
import { Ready } from "./ready.js";

const html = htm.bind(h);
const Capture = createContext(null);
export const useCapture = () => useContext(Capture);

// The engine keeps an ended timeline run until the next one starts, so after a project switch it still publishes the
// other project's card. The Bench only shows the run it follows.
export function benchState(state, benchKey) {
  return state && benchKey && `${state.run.project}/${state.run.id}` === benchKey ? state : null;
}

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
  // "guided" offers the project's timeline (when it has one); "free" shows the free-run form.
  const [mode, setMode] = useState("guided");

  // A run starts with the current project's frequency and dongle settings, so a new project means new defaults
  // and drops what was typed for the old one.
  const projectId = parts.project?.value.id;
  const readOnly = parts.project?.value.read_only ? parts.project.value.reason : null;
  useEffect(() => {
    setEdits({});
    setMode("guided");
  }, [projectId]);

  useEffect(() => {
    if (active) setMode("guided");
  }, [active]);

  useEffect(() => {
    if (!connected) return;
    const request = new AbortController();
    read("api/dongle/defaults", request.signal).then((data) => {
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
    read("api/runs/current", request.signal).then((run) => {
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

  // The Bench follows the run it saw recorded (see `benchRun`). `current` is the newest run of any project, so only
  // `bench` (that run's metadata, when `current` is it) may drive the Bench.
  useEffect(() => {
    if (active && id) benchRun.value = { project, id };
  }, [active, project, id]);
  const followed = benchRun.value;
  const benchKey = followed ? `${followed.project}/${followed.id}` : active && id ? `${project}/${id}` : null;
  const bench = current && benchKey && `${current.project}/${current.id}` === benchKey ? current : null;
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
        frequency: "Enter a frequency between 500 kHz and 1.7 GHz, such as 433.4M.",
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

  // `start({timeline})` begins that timeline as a guided run. Anything else (a click event from Try again) starts
  // what the form says, which keeps a guided run guided.
  function start(choice) {
    if (!form || !connected || pending || active) return;
    const chosen = choice && choice.constructor === Object && typeof choice.timeline === "string";
    if (chosen) setEdits((old) => ({ ...old, timeline: choice.timeline }));
    const { gain_mode, timeline, ...settings } = chosen ? { ...form, timeline: choice.timeline } : form;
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
    post("api/runs", "Could not start the recording. Try again.", body);
  }

  const capture = {
    connected, recording, recorder, error, state, active, current, bench, benchKey, defaults, attempt, form, issue, pending, stopPending, readOnly,
    loadFailed, retryLoad: () => { setLoadFailed(false); setReload(reload + 1); },
    edit: (name, value) => setEdits((previous) => ({ ...previous, [name]: value })),
    start, mode, setMode,
    stop: () => post("api/runs/current/stop", "Could not stop the recording. Try again."),
    analyse: (now, ref = recording?.run ?? bench) => ref &&
      post(`api/runs/${ref.project}/${ref.id}/analyse`, "Could not start the analysis. Try again.", { now }),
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

// The dongle settings both the free-run form and the guided run's "Change settings…" offer. `children` land
// between the sample rate and the label.
export function CaptureFields({ form, edit, defaults, recording, state, children }) {
  return html`<${Fragment}>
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
    ${children}
    <label>Label (optional) <input type="text" maxLength="80" value=${form.label}
      onInput=${(event) => edit("label", event.currentTarget.value)} /></label>
  <//>`;
}

export function FreeRun({ phone }) {
  const { active, bench, showError, benchKey } = useCapture();
  const run = benchState(serverState.value.run?.value, benchKey);
  // A timeline run owns the column, going or ended: the step card (or the ended card with its actions) is the one
  // card, and New run brings the Ready card back.
  if (run && !showError) return null;
  // A free run has a card instead of the form while it records; once it has stopped the card stays above the form.
  const free = benchKey && !showError && (bench ? bench.kind === "free" : active && !run);
  if (free && active) return html`<${FreeRunCard} phone=${phone} recording />`;
  return html`${free && html`<${FreeRunCard} phone=${phone} />`}<${RunForm} phone=${phone} />`;
}

function RunForm({ phone }) {
  const { active, connected, defaults, edit, editSettings, error, form, loadFailed, mode, pending,
    readOnly, recording, retryLoad, setMode, showError, start, state } = useCapture();
  const frequencyInput = useRef(null);
  const frequencies = serverState.value.project?.value.frequencies ?? [];
  const timelines = serverState.value.project?.value.timelines ?? [];
  // A project with a timeline offers it first; the form below is for a free run.
  const guided = timelines.length > 0 && mode === "guided" && !showError && !active && Boolean(form);
  if (guided) return html`<${Ready} phone=${phone} />`;

  return html`<section class="panel run-panel" aria-label="Run">
    <h2>Run</h2>
    ${showError && html`<${RecorderError} message=${error} retry=${start} edit=${editSettings}
      retryDisabled=${!connected || !form || pending} editDisabled=${pending} />`}
    ${!showError && !form && html`<div class="run-content">
      <p role="status">${loadFailed ? "Could not load the dongle settings." : "Loading dongle settings…"}</p>
      ${loadFailed && html`<button type="button" disabled=${!connected} onClick=${retryLoad}>Reload settings</button>`}
    </div>`}
    ${!showError && form && html`<div class="run-content">
      <h3>Free run</h3>
      <${LastRun} project=${serverState.value.project?.value.id} />
      ${timelines.length > 0 && html`<button type="button" class="link-button run-back" onClick=${() => setMode("guided")}>Back to the guided run</button>`}
      <form onSubmit=${(event) => { event.preventDefault(); start({ timeline: "" }); }}>
        <fieldset disabled=${active || pending}>
          ${frequencies.length > 0 && html`<${Channel} frequencies=${frequencies} form=${form} edit=${edit} input=${frequencyInput} />`}
          <label>Frequency <input ref=${frequencyInput} type="text" spellcheck="false" required value=${form.frequency}
            onInput=${(event) => edit("frequency", event.currentTarget.value)} /></label>
          <${CaptureFields} form=${form} edit=${edit} defaults=${defaults} recording=${recording} state=${state}>
            <label>Max length (seconds) <input type="number" min="1" max="3600" required value=${form.max_s}
              onInput=${(event) => edit("max_s", event.currentTarget.value)} /></label>
          <//>
        </fieldset>
        ${readOnly && html`<p class="field-hint" role="status">This project is read-only: it was ${readOnly}.</p>`}
        <button class="primary" disabled=${!connected || pending || active || Boolean(readOnly)}>Start</button>
      </form>
    </div>`}
  </section>`;
}
