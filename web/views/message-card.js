import htm from "htm";
import { h } from "preact";
import { rowDecodeText } from "../decode-model.js";
import { TEXT5RM_MODE, TEXTK5_MODE, eyeResult, twoLevelEyeLine } from "../two-level-model.js";
import { AnalyserCard, ResultTable } from "./analyser-card.js";
import { ModeCard } from "./mode-card.js";

const html = htm.bind(h);
const SPECS = {
  text5rm: TEXT5RM_MODE, textk5: TEXTK5_MODE,
  dtmf: { id: "dtmf", name: "DTMF analyser" },
};
const number = (value, places) => Number.isFinite(value) ? value.toFixed(places) : "—";

function DigitDetails({ result }) {
  const rows = result.table?.rows ?? [];
  const table = {
    columns: ["Digit", "Start (s)", "End (s)", "Duration (s)", "Low (Hz deviation)", "High (Hz deviation)", "Twist (dB)", "Flags"],
    rows: rows.map(([digit, start, end, duration, low, high, twist, cut, uncertain]) => [
      digit, number(start, 3), number(end, 3), number(duration, 3), number(low, 0), number(high, 0), number(twist, 1),
      [cut && "cut off", uncertain && "uncertain"].filter(Boolean).join(", ") || "—",
    ]),
  };
  return html`
    <p><a href="#inspector-fm-player" onClick=${(event) => { event.preventDefault(); document.getElementById("inspector-fm-player")?.scrollIntoView({ behavior: "smooth" }); }}>Listen to FM audio above</a></p>
    ${rows.length > 0 && html`<details><summary>Digit measurements (${rows.length})</summary>
      <${ResultTable} table=${table} limit=${rows.length} />
    </details>`}
    ${result.notes?.length > 0 && html`<ul class="decode-notes">${result.notes.map((note) => html`<li>${note}</li>`)}</ul>`}
  `;
}

export function MessageCard({ mode, result, ...props }) {
  const spec = SPECS[mode];
  const digits = mode === "dtmf";
  if ((result.status ?? "ok") !== "ok" || (!digits && result.values?.sync === false)) {
    return html`<${AnalyserCard} ...${props} result=${result} builtin compact=${!digits} />`;
  }
  const v = result.values ?? {};
  const head = digits ? (v.dtmf_digits ? `DTMF ${v.dtmf_digits}` : "No DTMF found")
    : rowDecodeText({ decode_mode: { mode, values: v, sync: v.sync } });
  const eye = digits ? null : twoLevelEyeLine(eyeResult(result, `${mode}_`).values);
  const lines = { lines: [head, eye].filter(Boolean) };
  return html`<${ModeCard} ...${props} spec=${spec} lines=${lines} result=${result}
    details=${digits ? html`<${DigitDetails} result=${result} />` : null} />`;
}
