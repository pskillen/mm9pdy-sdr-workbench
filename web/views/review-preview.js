import htm from "htm";
import { h } from "preact";
import { useEffect, useState } from "preact/hooks";
import { gapPosition, gapStops, previewKey, reviewBody } from "../review-model.js";
import { ModeOptions } from "./inspector.js";
import { SpanEditor } from "./span-editor.js";
import { spanFields } from "../manual-keyup-model.js";

const html = htm.bind(h);
const bounds = (row) => `${row.t0.toFixed(3)}–${row.t1.toFixed(3)} s`;

function DetectionControls({ value, initial, defaults, onChange, disabled }) {
  const set = (next) => onChange(Object.keys(initial).every((key) => next[key] === initial[key]) ? null : next);
  const change = (key, v) => set({ ...value, [key]: v });
  const number = (key, label, min, max, step) => html`<label>${label}
    <input type="number" min=${min} max=${max} step=${step} value=${value[key]}
      onChange=${({ currentTarget: field }) => {
        if (field.value && field.validity.valid) change(key, field.valueAsNumber);
        else field.value = value[key];
      }} /></label>`;
  return html`<fieldset class="detector-fields" disabled=${disabled}>
    <legend>Detection for this run</legend>
    <label>Find key-ups
      <select value=${value.whole_capture ? "whole" : "auto"} onChange=${(e) => change("whole_capture", e.currentTarget.value === "whole")}>
        <option value="auto">Automatic</option><option value="whole">Whole capture</option>
      </select>
    </label>
    ${!value.whole_capture && html`
      ${number("gap_ms", "Minimum gap (ms)", 10, 10000, 10)}
      <input class="gap-slider" type="range" aria-label="Minimum gap slider" min="0" max=${gapStops.length - 1}
        aria-valuetext=${`${value.gap_ms} ms`} value=${gapPosition(value.gap_ms)}
        onInput=${(event) => change("gap_ms", gapStops[event.currentTarget.valueAsNumber])} />
      <p class="minor-text">Join gaps shorter than ${value.gap_ms} ms. Recorder gaps always split key-ups.</p>
      ${value.gap_ms < 60 && html`<p class="gap-warning">Below 60 ms, DMR bursts can split or disappear.</p>`}
      ${number("minimum_ms", "Minimum signal (ms)", 10, 10000, 10)}
      ${number("threshold_db", "Threshold (dB)", 1, 40, "any")}
    `}
    <button type="button" onClick=${() => set(defaults)}>Reset to project settings</button>
  </fieldset>`;
}

// Use the server's exact pre-join evidence, including recorder cuts and swept-signal detection.
// Never make measured rows, audio or Inspector data follow the preview.
export function ReviewPreview({ run, base, draft, expanded, disabled }) {
  const [result, setResult] = useState(null);
  const [selected, setSelected] = useState(null);
  const [editor, setEditor] = useState(null);
  const [retry, setRetry] = useState(0);
  const { edits } = draft;
  const request = JSON.stringify(reviewBody(base.rev, edits));
  useEffect(() => {
    if (!edits.id || draft.status) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const response = await fetch(`api/runs/${run}/keyups/preview`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: request, signal: controller.signal,
        });
        const data = await response.json();
        if (!controller.signal.aborted) setResult(response.ok ? { request, data } :
          (old) => ({ ...old, request, error: data.error ?? "Check the detector settings and marked spans." }));
      } catch {
        if (!controller.signal.aborted) setResult((old) => ({ ...old, request, error: "Could not preview key-ups. Try again." }));
      }
    }, 150);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [request, run, retry, draft.status]);
  const data = result?.data;
  const waiting = request !== result?.request;
  const error = !waiting && result?.error;
  const busy = disabled || waiting || Boolean(error);
  const rows = data?.keyups ?? [];
  const marks = Object.values(edits.marks ?? {});
  const last = marks.at(-1);
  const row = rows.find((k) => previewKey(k) === selected) ??
    rows.find((k) => k.manual && k.manual === last?.id) ?? rows[0];
  const choose = (key) => { setSelected(key); setEditor(null); };
  const style = (k) => `left:${100 * k.t0 / data.seconds}%;width:max(2px, ${100 * (k.t1 - k.t0) / data.seconds}%)`;
  const track = (items, preview) => html`<div class="detection-track">
    ${items.map((k) => preview
      ? html`<button type="button" key=${previewKey(k)} class=${k.manual ? "manual" : ""}
          aria-pressed=${k === row} title=${bounds(k)} aria-label=${`Preview ${bounds(k)}`}
          style=${style(k)} disabled=${busy} onClick=${() => choose(previewKey(k))}></button>`
      : html`<span key=${k.n} style=${style(k)}></span>`)}
  </div>`;
  return html`<section class="detection-preview" aria-label="Key-up preview">
    ${expanded && data && html`<${DetectionControls} initial=${data.current} defaults=${data.defaults}
      value=${edits.detector ?? data.current} disabled=${disabled} onChange=${(detector) => draft.update({ detector })} />`}
    ${waiting && html`<p role="status">Previewing key-ups…</p>`}
    ${error && html`<p class="field-error" role="alert">${error}
      <button type="button" onClick=${() => setRetry(retry + 1)}>Retry</button></p>`}
    ${data && !error && html`
      <div class="preview-heading"><strong>Key-ups · ${base.keyups.length} → ${rows.length}</strong>
        ${draft.mixed && html`<span class="badge badge-pending">Pending</span>`}</div>
      <div class="preview-tracks"><span>Current</span>${track(base.keyups, false)}<span>Preview</span>${track(rows, true)}</div>
      ${row && html`<div class="preview-choice">
        <label>Preview key-up <select aria-label="Preview key-up" disabled=${busy} value=${previewKey(row)}
          onChange=${(event) => choose(event.currentTarget.value)}>
          ${rows.map((k) => html`<option key=${previewKey(k)} value=${previewKey(k)}>${bounds(k)}${k.manual ? " · manual" : ""}</option>`)}
        </select></label>
        <label>Analyse preview as <select disabled=${busy} value=${row.analyser ?? ""} onChange=${(e) => draft.previewMode(row, e.currentTarget.value || null)}>
          <option value="">Automatic</option><${ModeOptions} menu=${data} />
        </select></label>
        ${row.manual && html`<button type="button" disabled=${busy} onClick=${() => setEditor({ id: row.manual, fields: spanFields(row) })}>Adjust span</button>
          <button type="button" disabled=${busy} onClick=${() => { draft.mark(row.manual, null); choose(null); }}>Remove span</button>`}
      </div>`}
      ${editor && editor.id === row?.manual && html`<${SpanEditor} editing=${true} fields=${editor.fields} onFields=${(fields) => setEditor({ ...editor, fields })} revision=${base}
        disabled=${busy} onSave=${(span) => { draft.mark(editor.id, span); setEditor(null); }} onCancel=${() => setEditor(null)} />`}
      ${data.notices.length > 0 && html`<details><summary>${data.notices.length} detection notices</summary>
        ${data.notices.map((note) => html`<p>${note}</p>`)}</details>`}
    `}
  </section>`;
}
