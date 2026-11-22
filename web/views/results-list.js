import htm from "htm";
import { Component, h } from "preact";
import { captureTime } from "./keyup-strip.js";

const html = htm.bind(h);
const CLIP_WARNING = 0.01;

function number(value, digits = 1, unit = "") {
  return value == null ? "—" : `${value.toFixed(digits)}${unit}`;
}

// A revision is immutable, so a row renders again only for a different row object.
class ResultRow extends Component {
  shouldComponentUpdate(next) {
    return next.row !== this.props.row;
  }

  render({ row: { n, t0, length_s, after_gap, near_gap, values } }) {
    return html`<tr data-keyup=${n} class=${values.silent ? "is-silent" : ""}>
      <td>${n}</td><td>${captureTime(t0)}</td><td>${length_s.toFixed(2)}</td>
      <td class="minor">${number(values.level_db)}</td><td class="minor">${number(values.snr_db)}</td>
      <td class="minor">${number(values.offset_hz, 0)}</td><td>${number(values.peak_dev_hz, 0)}</td>
      <td>${number(values.rms_dev_audio_hz)}</td>
      <td class="result-flags">
        ${values.silent && html`<span class="badge badge-silent">silent</span>`}
        ${values.clip_frac > CLIP_WARNING && html`<span class="badge badge-clip">clipped ${(values.clip_frac * 100).toFixed(0)} %</span>`}
        ${after_gap && html`<span class="badge">after gap</span>`}
        ${near_gap && html`<span class="badge" title="Samples went missing within a second after this key-up">near gap</span>`}
      </td>
    </tr>`;
  }
}

// Takes one analysis revision summary as a prop and reads no live signal.
export function ResultsList({ summary }) {
  const { keyups, rev, provisional } = summary;
  return html`<div class="results-list">
    <p class="results-head">Rev ${rev}${provisional && html` <span class="badge badge-provisional">provisional</span>`}
${" "}· ${keyups.length} ${keyups.length === 1 ? "key-up" : "key-ups"}</p>
    ${!keyups.length && html`<p class="live-muted">No key-ups found in this recording.</p>`}
    <div class="results-scroll">
      <table hidden=${!keyups.length}>
        <thead><tr><th scope="col">#</th><th scope="col">Time</th><th scope="col">Length s</th>
          <th scope="col" class="minor">Level dB</th><th scope="col" class="minor">SNR dB</th>
          <th scope="col" class="minor">Offset Hz</th><th scope="col">Peak Hz</th>
          <th scope="col">RMS Hz</th><th scope="col">Flags</th></tr></thead>
        <tbody>${keyups.map((row) => html`<${ResultRow} key=${row.n} row=${row} />`)}</tbody>
      </table>
    </div>
  </div>`;
}
