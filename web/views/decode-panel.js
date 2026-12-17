import htm from "htm";
import { h } from "preact";
import { hasEyes } from "../mode-card-model.js";
import { FSK2_MODE, twoLevelEyeLine } from "../two-level-model.js";
import { AnalyserCard } from "./analyser-card.js";
import { ModeEyes } from "./mode-card.js";

const html = htm.bind(h);

function hz(value) {
  return value == null ? "—" : `${Math.round(value).toLocaleString("en-GB").replace("-", "−")} Hz`;
}

// Payload bytes as 16 per line, so a long frame wraps into something you can read against a spec.
export function wrapHex(hex) {
  const bytes = hex?.match(/../g) ?? [];
  const lines = [];
  for (let i = 0; i < bytes.length; i += 16) lines.push(bytes.slice(i, i + 16).join(" "));
  return lines.join("\n");
}

function shown(value) {
  if (value == null) return "—";
  return typeof value === "string" ? value.trimEnd() || "(blank)" : String(value);
}

// The fsk2 analyser's result for one key-up (`{values, notes, status}`) as props. Reads no live signal.
export function DecodePanel({ result, run, rev, onRerun }) {
  if (!result) {
    return html`<section class="decode-panel" aria-label="Decode"><h3>Decode</h3><p class="live-muted">No decode for this key-up.</p></section>`;
  }
  const v = result.values;
  const inferred = v.profile_status === "inferred";
  const fields = Object.entries(v.fields ?? {});
  const notes = (result.notes ?? []).filter((note) => note !== "inferred");
  const extra = html`${v.profile && html`<span class="decode-profile">${v.profile}</span>`}
      ${inferred && html`<span class="badge badge-inferred" title="Decoded with a profile nobody has verified against a real capture yet">inferred</span>`}`;
  return html`<${AnalyserCard} result=${result} builtin className="decode-card" label="Decode" run=${run} rev=${rev} onRerun=${onRerun} extra=${extra}>
    ${!v.sync_found && html`<p class="decode-reason">No sync${v.reason ? `: ${v.reason}` : ""}</p>`}
    ${v.sync_found && html`<p class=${"decode-verdict " + (v.crc_ok ? "decode-ok" : "decode-bad")}>
      ${v.crc_ok ? `CRC ok${v.crc ? ` (${v.crc})` : ""}` : "Sync word found, CRC failed"}
    </p>`}
    <div class="decode-body">
    <dl class="decode-grid">
      <dt>Tones</dt><dd>${v.tone_low_hz == null ? "—" : `${hz(v.tone_low_hz)} / ${hz(v.tone_high_hz)}`}</dd>
      <dt>Bit rate</dt><dd>${v.bit_rate == null ? "—" : `${v.bit_rate.toFixed(1)} bit/s`}${v.bit_rate_nominal != null && html` <span class="minor-text">(nominal ${v.bit_rate_nominal})</span>`}</dd>
      ${v.sync_found && html`
        <dt>Order</dt><dd>${shown(v.bit_order)}</dd>
        <dt>Polarity</dt><dd>${shown(v.polarity)}</dd>
        <dt>Length</dt><dd>${v.length == null ? "—" : `${v.length} bytes`}</dd>`}
    </dl>
    ${fields.length > 0 && html`<table class="decode-fields">
      <thead><tr><th scope="col">Field</th><th scope="col">Value</th></tr></thead>
      <tbody>${fields.map(([name, value]) => html`<tr key=${name}><th scope="row">${name}</th><td>${shown(value)}</td></tr>`)}</tbody>
    </table>`}
    </div>
    ${hasEyes(result, FSK2_MODE) && html`<p class="decode-eye">${twoLevelEyeLine(v)}</p>
    <${ModeEyes} result=${result} spec=${FSK2_MODE} />`}
    ${v.payload_hex && html`<div class="decode-block"><h4>Payload</h4><pre>${wrapHex(v.payload_hex)}</pre></div>`}
    ${v.text_stripped && html`<div class="decode-block"><h4>Text</h4><pre>${v.text_stripped}</pre></div>`}
    ${notes.length > 0 && html`<ul class="decode-notes">${notes.map((note) => html`<li key=${note}>${note}</li>`)}</ul>`}
  <//>`;
}
