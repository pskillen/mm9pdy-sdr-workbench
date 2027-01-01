import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { formatBytes, formatFrequency, formatLength } from "../format.js";
import { runBlock } from "../id-model.js";
import { send } from "../library.js";
import { CopyRef, runFields } from "./copy-ref.js";

const html = htm.bind(h);
const DOWNLOADS = [
  ["results.json", "results.json", true],
  ["keyups.csv", "keyups.csv", true],
  ["power_snr.csv", "power_snr.csv", true],
  ["table.csv", "table.csv", true],
  ["iq.u8", "IQ capture (iq.u8)", false],
  ["run.json", "run.json", false],
];

export function RunFiles({ row }) {
  const base = `api/runs/${row.project}/${row.id}/export`;
  const links = DOWNLOADS.filter(([name, , needsResults]) => !(needsResults && row.current_rev == null) && !(name === "iq.u8" && row.state === "recording"));
  return html`<div class="run-files">
    <strong>Downloads</strong>
    <ul>${links.map(([name, label]) => html`<li key=${name}><a href=${`${base}/${name}`} download>${label}</a></li>`)}</ul>
    ${row.current_rev == null && html`<p class="minor-text">Analyse this run to get results.json and the CSV files.</p>`}
  </div>`;
}

function Facts({ title, rows }) {
  return html`<h3>${title}</h3><dl>${rows.filter(([, value]) => value != null && value !== "").map(([label, value]) =>
    html`<dt>${label}</dt><dd>${value}</dd>`)}</dl>`;
}

const date = (at) => at && new Date(at).toLocaleString();
const unit = (value, suffix) => value == null ? null : `${value} ${suffix}`;

export function RunDetails({ row, run, onClose }) {
  const dialog = useRef(null);
  const [changes, setChanges] = useState({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [record, setRecord] = useState(null);
  useEffect(() => { dialog.current.showModal(); }, []);
  useEffect(() => {
    const controller = new AbortController();
    fetch(`api/runs/${run}/export/run.json`, { cache: "no-store", signal: controller.signal })
      .then((response) => response.ok ? response.json() : Promise.reject())
      .then((data) => setRecord(data), () => { if (!controller.signal.aborted) setRecord(false); });
    return () => controller.abort();
  }, [run, row.current_rev, row.state]);
  const save = async (event) => {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    const result = await send("PATCH", `api/runs/${run}`, changes);
    setSaving(false);
    if (result.ok) dialog.current?.close();
    else setError(result.error);
  };
  const edit = (field) => (event) => setChanges({ ...changes, [field]: event.currentTarget.value });
  const radio = record?.dongle;
  const analysis = record?.analysis;
  const modes = record?.project_snapshot?.manifest?.analysers ?? {};
  const detector = record?.keyup_edits?.detector;
  const defaults = modes.detector?.options;
  const whole = detector?.whole_capture ?? defaults?.whole_capture;
  const gap = detector?.gap_ms ?? Math.ceil((defaults?.hang_s ?? 0.06) * 100 - 1e-9) * 10;
  return html`<dialog class="run-drawer" ref=${dialog} aria-labelledby="run-details-title" onClose=${onClose}
      onCancel=${(event) => { if (saving) event.preventDefault(); }}>
    <div class="drawer-head"><h2 id="run-details-title">Run details</h2>
      <${CopyRef} make=${() => runBlock(runFields([row], run, row.current_rev, row.provisional))} />
      <button type="button" disabled=${saving} onClick=${() => dialog.current.close()}>Close</button>
    </div>
    <form onSubmit=${save}>
      <label>Run name<input class="label-input" maxlength="200" disabled=${saving} value=${changes.label ?? row.label ?? ""} onInput=${edit("label")} /></label>
      <label>Notes<textarea rows="4" maxlength="4000" disabled=${saving} value=${changes.notes ?? row.notes ?? ""} onInput=${edit("notes")} /></label>
      ${error && html`<p class="field-error" role="alert">${error}</p>`}
      <button class="primary" type="submit" disabled=${saving || !Object.keys(changes).length}>Save details</button>
    </form>
    <${Facts} title="Recording" rows=${[
      ["Project", row.project_name], ["Run ID", row.id], ["Type", row.timeline?.name ?? row.kind], ["Status", row.state],
      ["Started", date(row.started)], ["Stopped", date(row.stopped)], ["Duration", formatLength(row.seconds)],
      ["Frequency", formatFrequency(row.frequency_hz)], ["Source", record?.recorder?.source],
      ["Sample rate", unit(radio?.sample_rate, "S/s")], ["Offset", unit(radio?.offset_hz, "Hz")],
      ["Gain", radio?.gain === "auto" ? "Auto" : unit(radio?.gain, "dB")],
      ["Digital AGC", radio?.digital_agc == null ? null : radio.digital_agc ? "On" : "Off"],
      ["Correction", unit(radio?.ppm, "ppm")], ["Recorder gaps", record?.gaps?.length], ["IQ size", formatBytes(row.bytes)], ["Disk usage", formatBytes(row.disk_bytes)],
    ]} />
    ${record === false && html`<p role="alert">Could not load the recorder settings.</p>`}
    ${analysis && html`<${Facts} title="Latest analysis" rows=${[
      ["Revision", analysis.current_rev], ["Key-ups", row.keyups], ["Detection", whole ? "Whole capture" : `Automatic · ${gap} ms gap`],
      ["Minimum signal", whole ? null : unit(detector?.minimum_ms ?? 50, "ms")],
      ["Threshold", unit(analysis.threshold_db, "dB")], ["Manual spans", record.keyup_edits?.manual?.length ?? 0],
      ["Mode overrides", record.keyup_edits?.choices?.length ?? 0],
      ["Snapshot modes", Object.entries(modes).filter(([, entry]) => entry?.mode).map(([name, entry]) => `${name} (${entry.mode})`).join(", ")],
    ]} />`}
    <${RunFiles} row=${row} />
  </dialog>`;
}
