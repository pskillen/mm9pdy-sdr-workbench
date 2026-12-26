import htm from "htm";
import { Component, h } from "preact";
import { useCallback, useEffect, useRef, useState } from "preact/hooks";
import { dmrText, eyeClosedNote, eyeFiguresText, eyePlainNote, eyePulseNote, m17Text, preambleTitle, voiceBadges } from "../eye-model.js";
import { supersededText, visibleKeyups } from "../table-model.js";
import { clipText, isClipped } from "../verdict-model.js";
import { captureTime } from "./keyup-strip.js";
import { VerdictChip } from "./verdicts.js";
import { decodeModeName, decodeText, decodeOrEyeText, rowDecodeText } from "../decode-model.js";
export { decodeText, decodeOrEyeText, rowDecodeText } from "../decode-model.js";

const html = htm.bind(h);

function number(value, digits = 1, unit = "") {
  return value == null ? "—" : `${value.toFixed(digits)}${unit}`;
}

function Decode({ decode, eye, decode_mode }) {
  if (decode_mode) {
    const label = rowDecodeText({ decode, eye, decode_mode });
    if (decode_mode.sync === false) return html`<td class="decode">${decodeModeName(decode_mode.mode)} · <span class="badge badge-warn">no frame sync</span></td>`;
    const v = decode_mode.values ?? {};
    const ok = decode_mode.mode === "fsk2" ? v.crc_ok : decode_mode.mode === "m17" ? v.m17_lsf_crc_ok : decode_mode.mode === "dmr" ? v.dmr_lc_ok : decode_mode.mode === "lora" ? v.lora_crc_ok : decode_mode.mode === "text5rm" ? v.text5rm_ok && !v.text5rm_weak : decode_mode.mode === "textk5" ? v.textk5_ok : false;
    return html`<td class=${"decode" + (ok ? " decode-ok" : "")}>${label}${decode_mode.mode === "text5rm" && v.text5rm_weak && html` <span class="badge badge-warn">weak</span>`}${decode_mode.mode === "fsk2" && v.inferred && html` <span class="badge badge-inferred">inferred</span>`}</td>`;
  }
  // An M17 key-up the FSK decoder found nothing in reads as its M17 decode (green when the LSF CRC is ok).
  const m17 = !decode?.sync_found ? m17Text(eye) : null;
  if (m17) return html`<td class=${"decode" + (eye.m17_lsf_crc_ok ? " decode-ok" : "")}>${m17}</td>`;
  // A DMR key-up reads as its DMR decode (green when a header or terminator passed its Reed-Solomon check).
  const dmr = !decode?.sync_found ? dmrText(eye) : null;
  if (dmr) return html`<td class=${"decode" + (eye.dmr_lc_ok ? " decode-ok" : "")}>${dmr}</td>`;
  if (!decode) return html`<td class="decode">—</td>`;
  const found = decode.sync_found;
  return html`<td class=${"decode" + (found && decode.crc_ok ? " decode-ok" : "")}>
    ${decodeText(decode)}${decode.inferred && html` <span class="badge badge-inferred" title="Decoded with a profile nobody has verified against a real capture yet">inferred</span>`}
  </td>`;
}

// The small colour mark of a key-up under Colour by: `colour` is `{ token, key }` from keyup-colour.js.
export function KeySwatch({ colour }) {
  const label = colour.key ?? "none";
  return html`<span class="key-swatch" style=${`background:var(${colour.token})`} data-colour=${colour.token} data-colour-key=${label}
    title=${label} aria-label=${`Colour: ${label}`}></span>`;
}

// Pending choices are separate from the immutable measurements in the shown revision.
class ResultRow extends Component {
  shouldComponentUpdate(next) {
    return next.row !== this.props.row || next.selected !== this.props.selected || next.onRestore !== this.props.onRestore ||
      next.colour !== this.props.colour || next.pending !== this.props.pending;
  }

  render({ row: { n, t0, length_s, after_gap, near_gap, values, decode, eye, decode_mode, verdict, superseded, step, manual, analyse_as }, pending, selected, colour, onSelect, onRestore }) {
    return html`<tr data-keyup=${n} class=${(values.silent ? "is-silent" : "") + (selected ? " is-selected" : "") + (superseded ? " is-superseded" : "")}
      data-selected=${selected} data-superseded=${superseded ? "true" : undefined} onClick=${() => onSelect(n)}>
      <td class="n-cell">${colour && html`<${KeySwatch} colour=${colour} />`}${n}
        ${pending !== undefined && html`<div class="n-badges"><span class="badge badge-pending">Pending · ${pending ?? "Automatic"}</span></div>`}
        ${voiceBadges(eye).length > 0 && html`<div class="n-badges">${voiceBadges(eye).map((badge) => html`<span key=${badge.key} class="badge badge-warn" data-badge=${badge.key} title=${badge.title}>${badge.text}</span>`)}</div>`}</td><td class="minor">${captureTime(t0)}</td><td>${length_s.toFixed(2)}</td>
      <td class="verdict-cell">${superseded
        ? html`<div class="superseded-cell">
          <span class="badge badge-superseded" title="A redo set this key-up aside: it is left out of the tests and the table">${supersededText(step)}</span>
          ${onRestore && html`<button type="button" class="restore-button" data-restore=${n} onClick=${(event) => { event.stopPropagation(); onRestore(t0); }}>Restore</button>`}
        </div>`
        : html`<${VerdictChip} status=${verdict?.status ?? null} title=${verdict ? `${verdict.source ?? "no test"}: ${verdict.reason}` : "No verdict"} />`}</td>
      <${Decode} decode=${decode} eye=${eye} decode_mode=${decode_mode} />
      <td class="minor">${number(values.level_db)}</td><td class="minor">${number(values.snr_db)}</td>
      <td class="minor">${number(values.offset_hz, 0)}</td><td class="minor">${number(values.peak_dev_hz, 0)}</td>
      <td class="minor">${number(values.rms_dev_audio_hz)}</td>
      <td class="minor eye-cell" title=${preambleTitle(eye)}><span class="eye-figures">${eyeFiguresText(eye)}</span>${eyeClosedNote(eye) && html` <span class="badge badge-warn eye-closed">${eyeClosedNote(eye)}</span>`}${eyePulseNote(eye) && html` <span class="badge badge-warn eye-closed" data-badge="off_standard" title=${eyePulseNote(eye).title}>${eyePulseNote(eye).text}</span>`}${eyePlainNote(eye) && html` <span class="badge eye-closed" data-badge="plain_rrc" title=${eyePlainNote(eye).title}>${eyePlainNote(eye).text}</span>`}</td>
      <td><div class="result-flags">
        ${manual && html`<span class="badge">manual</span>`}
        ${analyse_as?.analyser && html`<span class="badge">analysed as ${analyse_as.analyser}</span>`}
        ${values.silent && html`<span class="badge badge-silent">silent</span>`}
        ${isClipped(values.clip_frac) && html`<span class="badge badge-clip" title="More than 1 % of the samples clipped: lower the gain">${clipText(values.clip_frac)}</span>`}
        ${after_gap && html`<span class="badge">after gap</span>`}
        ${near_gap && html`<span class="badge" title="Samples went missing within a second after this key-up">near gap</span>`}
      </div></td>
    </tr>`;
  }
}

const EXPORTS = [
  ["results.json", "results.json"],
  ["keyups.csv", "keyups.csv"],
  ["power_snr.csv", "power_snr.csv"],
  ["table.csv", "table.csv"],
  ["iq.u8", "IQ capture (iq.u8)"],
];

// Download links for the run's export folder and capture. The run is "project/id".
export function ExportMenu({ run, provisional }) {
  return html`<details class="export-menu">
    <summary>Export</summary>
    <ul>${EXPORTS.filter(([name]) => !(provisional && name === "iq.u8")).map(([name, label]) => html`<li key=${name}><a href=${`api/runs/${run}/export/${name}`} download>${label}</a></li>`)}</ul>
  </details>`;
}

// Up and down arrows move the selection by one row. `selected` is a key-up number or null.
function step(keyups, selected, delta) {
  const at = keyups.findIndex(({ n }) => n === selected);
  const next = at < 0 ? (delta > 0 ? 0 : keyups.length - 1) : Math.min(Math.max(at + delta, 0), keyups.length - 1);
  return keyups[next]?.n ?? null;
}

// Takes one analysis revision summary (and the run it belongs to) as props and reads no live signal. The selected
// key-up (a number, or null) and `onSelect(n)` belong to the caller, which decides what a selection opens.
//
// `only` (a list of key-up numbers) and `filter` (the chip's text) show one results-table row's key-ups; `onClear`
// shows them all again. A superseded key-up has a Restore button: the run's tests and table are then made again, and
// the new revision is offered with Show, as ever.
export function ResultsList({ summary, run, pendingChoices, choices = {}, selected = null, onSelect = () => {}, colours = null, showExport = true, only = null, filter = null, onClear = null }) {
  const { rev, provisional } = summary;
  const keyups = visibleKeyups(summary.keyups, only);
  const scroller = useRef(null);
  const [restoring, setRestoring] = useState(null);
  const restore = useCallback(async (t0) => {
    const [project, id] = run.split("/");
    setRestoring("Restoring…");
    try {
      const response = await fetch(`api/runs/${project}/${id}/keyups/restore`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ t0 }),
      });
      const data = await response.json().catch(() => ({}));
      setRestoring(response.ok ? "Restored. New results follow in a moment; press Show when they are ready." : (data.error || "Could not restore that key-up."));
    } catch {
      setRestoring("Could not restore that key-up. Try again.");
    }
  }, [run]);
  useEffect(() => {
    scroller.current?.querySelector("tr.is-selected")?.scrollIntoView({ block: "nearest", inline: "start" });
  }, [selected]);
  const onKeyDown = (event) => {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const next = step(keyups, selected, event.key === "ArrowDown" ? 1 : -1);
    if (next != null) onSelect(next);
  };
  return html`<div class="results-list">
    <div class="results-top">
      <p class="results-head">Rev ${rev}${provisional && html` <span class="badge badge-provisional">provisional</span>`}
${" "}· ${keyups.length} ${keyups.length === 1 ? "key-up" : "key-ups"}</p>
      ${run && showExport && html`<${ExportMenu} run=${run} provisional=${provisional} />`}
    </div>
    ${filter && html`<p class="filter-chip" role="status"><span class="badge">${filter}</span> <button type="button" class="link-button" onClick=${onClear}>Show all key-ups</button></p>`}
    ${restoring && html`<p class="live-muted" role="status">${restoring}</p>`}
    ${!keyups.length && html`<p class="live-muted">No key-ups found in this recording.</p>`}
    <div class="results-scroll" ref=${scroller} tabindex="0" role="group" aria-label="Key-ups. Up and down arrows choose one." onKeyDown=${onKeyDown}>
      <table hidden=${!keyups.length}>
        <thead><tr><th scope="col">#</th><th scope="col" class="minor">Time</th><th scope="col">Length s</th><th scope="col">Verdict</th>
          <th scope="col">Decode</th><th scope="col" class="minor">Level dB</th><th scope="col" class="minor">SNR dB</th>
          <th scope="col" class="minor">Offset Hz</th><th scope="col" class="minor">Peak Hz</th>
          <th scope="col" class="minor">RMS Hz</th><th scope="col" class="minor">Eye</th><th scope="col">Flags</th></tr></thead>
        <tbody>${keyups.map((row) => html`<${ResultRow} key=${row.n} row=${row} pending=${choices[row.n]} selected=${row.n === selected} colour=${colours?.get(row.n) ?? null} onSelect=${onSelect} onRestore=${run && !pendingChoices ? restore : null} />`)}</tbody>
      </table>
    </div>
  </div>`;
}
