import htm from "htm";
import { h } from "preact";
import { useRef, useState } from "preact/hooks";
import { useKeys } from "../keyboard.js";
import { liveRun, serverState } from "../state.js";
import { useCapture } from "./freerun.js";
import { captureTime } from "./keyup-strip.js";

const html = htm.bind(h);
const KEYS = "123456789".split("");

const EMPTY = [];

// True while a marker can be added: the run on screen is the one recording, with samples and a connection.
export function useCanMark() {
  const { bench, connected, recording, state } = useCapture();
  const shown = recording?.run ?? bench;
  return Boolean(shown && liveRun.value === `${shown.project}/${shown.id}` && connected && state === "recording"
    && recording.bytes > 0);
}

// The phone's Steps tab: the project's markers as one compact row, only while a run records.
export function StepsMarkers() {
  const { active } = useCapture();
  const run = liveRun.value;
  const enabled = useCanMark();
  if (!active) return null;
  return html`<${Markers} key=${run} run=${run} enabled=${enabled} phone compact
    markers=${serverState.value.project?.value.markers ?? EMPTY} />`;
}

export function Markers({ run, markers, enabled, phone, compact }) {
  const [text, setText] = useState("");
  const [noting, setNoting] = useState(false);
  const [notice, setNotice] = useState(null);
  const latest = useRef(0);
  const labels = Object.fromEntries(markers.map(({ key, label }) => [key, label]));

  async function send(body) {
    const attempt = ++latest.current;
    setNotice(null);
    try {
      const response = await fetch("/api/runs/current/markers", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (response.status >= 500) throw new Error();
      const result = await response.json();
      if (attempt !== latest.current) return;
      setNotice(response.ok
        ? { message: `Marked ${result.label} at ${captureTime(result.t)}.` }
        : { error: true, message: result.error ?? "Could not add the marker." });
    } catch {
      if (attempt === latest.current) {
        setNotice({ error: true, message: "Could not confirm the marker.", retry: body });
      }
    }
  }

  function press(marker) {
    // getRandomValues also works on a phone paired over plain HTTP.
    const nonce = Array.from(crypto.getRandomValues(new Uint32Array(4)), (part) => part.toString(16).padStart(8, "0"))
      .join("");
    send({ ...marker, nonce, run });
  }

  // 1 to 9 press the markers (the page keyboard, `web/keyboard.js`, decides when a key counts).
  useKeys(Object.fromEntries(KEYS.map((key) => [key, () => {
    if (!enabled || phone || !labels[key]) return false;
    press({ key });
  }])));

  const notice_ = notice && html`<p class=${notice.error ? "marker-error" : "live-muted"} role=${notice.error ? "alert" : "status"}>
      ${notice.message}
      ${notice.retry && html` <button type="button" onClick=${() => send(notice.retry)}>Retry marker</button>`}
    </p>`;
  const noteForm = html`<form class="marker-form" onSubmit=${(event) => {
      event.preventDefault();
      if (!enabled || !text.trim()) return;
      press({ text: text.trim() });
      setText("");
    }}>
      <input aria-label="Marker text" placeholder="Marker text" maxlength="80" disabled=${!enabled}
        value=${text} onInput=${(event) => setText(event.currentTarget.value)} />
      <button type="submit" disabled=${!enabled || !text.trim()}>Add marker</button>
    </form>`;

  if (compact) {
    const defined = markers.filter(({ key }) => KEYS.includes(key));
    return html`<section class="live-markers markers-compact" aria-label="Markers">
      <div class="marker-row">
        <span class="marker-row-label">MARK</span>
        ${defined.map(({ key, label }) => html`<button type="button" key=${key} disabled=${!enabled}
          onClick=${() => press({ key })}><kbd>${key}</kbd> <span>${label}</span></button>`)}
        <button type="button" aria-expanded=${noting} onClick=${() => setNoting(!noting)}>+ note</button>
      </div>
      ${noting && noteForm}
      ${notice_}
    </section>`;
  }

  return html`<section class="live-markers" aria-label="Markers">
    <h3>Markers</h3>
    <div class="marker-grid">
      ${KEYS.map((key) => html`<button type="button" key=${key} disabled=${!enabled || !labels[key]}
        aria-keyshortcuts=${!phone && labels[key] ? key : undefined} onClick=${() => press({ key })}>
        <kbd>${key}</kbd> <span>${labels[key] ?? "—"}</span>
      </button>`)}
    </div>
    ${noteForm}
    ${notice_}
  </section>`;
}
