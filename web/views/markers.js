import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { captureTime } from "./keyup-strip.js";

const html = htm.bind(h);
const KEYS = "123456789".split("");

export function Markers({ run, markers, enabled, phone }) {
  const [text, setText] = useState("");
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

  useEffect(() => {
    if (!enabled || phone) return;
    function shortcut(event) {
      const editing = event.target instanceof Element &&
        (event.target.closest("input, textarea, select, [role=textbox]") || event.target.isContentEditable);
      if (editing || document.querySelector("dialog[open]") || event.defaultPrevented ||
          event.repeat || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey ||
          !KEYS.includes(event.key) || !labels[event.key]) return;
      event.preventDefault();
      press({ key: event.key });
    }
    addEventListener("keydown", shortcut);
    return () => removeEventListener("keydown", shortcut);
  }, [enabled, phone, markers, run]);

  return html`<section class="live-markers" aria-label="Markers">
    <h3>Markers</h3>
    <div class="marker-grid">
      ${KEYS.map((key) => html`<button type="button" key=${key} disabled=${!enabled || !labels[key]}
        aria-keyshortcuts=${!phone && labels[key] ? key : undefined} onClick=${() => press({ key })}>
        <kbd>${key}</kbd> <span>${labels[key] ?? "—"}</span>
      </button>`)}
    </div>
    <form class="marker-form" onSubmit=${(event) => {
      event.preventDefault();
      if (!enabled || !text.trim()) return;
      press({ text: text.trim() });
      setText("");
    }}>
      <input aria-label="Marker text" placeholder="Marker text" maxlength="80" disabled=${!enabled}
        value=${text} onInput=${(event) => setText(event.currentTarget.value)} />
      <button type="submit" disabled=${!enabled || !text.trim()}>Add marker</button>
    </form>
    ${notice && html`<p class=${notice.error ? "marker-error" : "live-muted"} role=${notice.error ? "alert" : "status"}>
      ${notice.message}
      ${notice.retry && html` <button type="button" onClick=${() => send(notice.retry)}>Retry marker</button>`}
    </p>`}
  </section>`;
}
