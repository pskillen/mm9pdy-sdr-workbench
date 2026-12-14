import htm from "htm";
import { h } from "preact";
import { AnalyserCard } from "./analyser-card.js";

const html = htm.bind(h);
const number = (value, places) => Number.isFinite(value) ? value.toFixed(places) : "—";

export function DtmfCard({ result, run, rev, onRerun }) {
  const digits = result.values?.dtmf_digits ?? "";
  const rows = result.table?.rows ?? [];
  return html`<${AnalyserCard} result=${result} builtin run=${run} rev=${rev} onRerun=${onRerun} label="DTMF analyser">
    <p><strong>${digits ? `DTMF ${digits}` : "No DTMF found"}</strong></p>
    <p><a href="#inspector-fm-player" onClick=${(event) => { event.preventDefault(); document.getElementById("inspector-fm-player")?.scrollIntoView({ behavior: "smooth" }); }}>Listen to FM audio above</a></p>
    ${rows.length > 0 && html`<details><summary>Digit measurements (${rows.length})</summary>
      <div class="acard-table"><table class="decode-fields"><thead><tr>
        ${["Digit", "Start (s)", "End (s)", "Duration (s)", "Low (Hz deviation)", "High (Hz deviation)", "Twist (dB)", "Flags"].map((label) => html`<th scope="col">${label}</th>`)}
      </tr></thead><tbody>${rows.map((row) => html`<tr><td>${row[0]}</td><td>${number(row[1], 3)}</td><td>${number(row[2], 3)}</td><td>${number(row[3], 3)}</td><td>${number(row[4], 0)}</td><td>${number(row[5], 0)}</td><td>${number(row[6], 1)}</td><td>${[row[7] && "cut off", row[8] && "uncertain"].filter(Boolean).join(", ") || "—"}</td></tr>`)}</tbody></table></div>
    </details>`}
    ${(result.notes ?? []).length > 0 && html`<ul class="decode-notes">${result.notes.map((note) => html`<li>${note}</li>`)}</ul>`}
  </${AnalyserCard}>`;
}
