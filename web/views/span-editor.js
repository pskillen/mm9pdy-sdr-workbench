import htm from "htm";
import { h } from "preact";
import { readSpan, replacedDetections } from "../manual-keyup-model.js";

const html = htm.bind(h);

export function SpanEditor({ fields, onFields, onSave, onCancel, revision, disabled, editing = false, preview }) {
  const span = readSpan(fields);
  const bounds = preview ?? span;
  const count = replacedDetections(revision, bounds);
  return html`<form class="span-editor" aria-label=${editing ? "Edit key-up span" : "Mark key-up span"}
    onSubmit=${(event) => {
      event.preventDefault();
      if (!disabled && span && !preview) onSave(span);
    }}>
    <div class="span-fields">
      <label>Start (s) <input type="number" step="any" aria-label="Start (s)" disabled=${disabled}
        value=${fields.start} onInput=${(event) => onFields({ ...fields, start: event.currentTarget.value })} /></label>
      <label>End (s) <input type="number" step="any" aria-label="End (s)" disabled=${disabled}
        value=${fields.end} onInput=${(event) => onFields({ ...fields, end: event.currentTarget.value })} /></label>
    </div>
    ${bounds && html`<p class="live-muted">${bounds.t0.toFixed(3)}–${bounds.t1.toFixed(3)} s · Length ${(bounds.t1 - bounds.t0).toFixed(3)} s</p>`}
    ${count > 0 && html`<p class="live-muted">Replaces ${count} detected ${count === 1 ? "key-up" : "key-ups"}</p>`}
    <div class="span-actions">
      <button type="submit" class="primary" disabled=${disabled || !span || Boolean(preview)}>${editing ? "Save span" : "Add key-up"}</button>
      <button type="button" onClick=${onCancel}>Cancel</button>
    </div>
  </form>`;
}

export function SpanFeedback({ request }) {
  if (request?.error) return html`<p class="field-error" role="alert">${request.error}</p>`;
  if (request?.pending) return html`<p class="live-muted" role="status">${request.pending === "sending" ? "Submitting key-up change…" : "Analysis queued. Press Show when results are ready."}</p>`;
  return null;
}
