import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { typedLine } from "../run-model.js";
import { countsText } from "../verdict-model.js";
import { rowId, rowLabel } from "../table-model.js";
import { captureTime } from "./keyup-strip.js";
import { VerdictChip } from "./verdicts.js";
import { KeySwatch } from "./results-list.js";

const html = htm.bind(h);
const TABS = [["tag", "By tag"], ["all", "All key-ups"], ["steps", "Steps"]];

// By tag · All key-ups · Steps. Counts are the revision's, so a new revision changes them only after Show.
export function ResultsTabs({ tab, onTab, keyups, steps }) {
  const counts = { all: keyups, steps };
  return html`<div class="segments results-tabs" role="tablist" aria-label="Results view">
    ${TABS.map(([id, label]) => html`<button type="button" role="tab" key=${id} data-tab=${id} aria-selected=${tab === id}
      class=${tab === id ? "on" : ""} onClick=${() => onTab(id)}>${label}${counts[id] != null ? html` <span class="tab-count">${counts[id]}</span>` : ""}</button>`)}
  </div>`;
}

// The table of one revision: a row per combination of the project's group-by tags, a totals row, and a click on a row
// chooses it. `table` is the revision's `table.json`; `selected` is a row's id (see `rowId`) or null.
export function TagTable({ table, selected, onRow, colours = null }) {
  if (table.error) return html`<p class="live-muted" role="alert">${table.error}</p>`;
  if (!table.rows.length) return html`<p class="live-muted">No rows yet: the table fills in as key-ups are tagged.</p>`;
  const { totals } = table;
  return html`<div class="results-table">
    <p class="results-grouped">Grouped by ${table.group_by.join(" · ")}</p>
    <div class="results-scroll results-grid-scroll">
      <table aria-label="Results by tag">
        <thead><tr>
          <th scope="col" class="row-head" title=${table.group_by.join(" · ")}>Row</th>
          ${table.columns.map((column) => html`<th scope="col" key=${column.id} class=${column.id === "verdict" ? "" : "num"} title=${column.error ?? ""}>${column.label}${column.error ? " !" : ""}</th>`)}
        </tr></thead>
        <tbody>${table.rows.map((row) => {
          const id = rowId(table, row);
          return html`<tr key=${id} data-row=${rowLabel(table, row)} class=${selected === id ? "is-selected" : ""}
            aria-selected=${selected === id} tabindex="0" onClick=${() => onRow(row)}
            onKeyDown=${(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onRow(row); } }}>
            <th scope="row" class="row-head">${colours?.get(id) && html`<${KeySwatch} colour=${colours.get(id)} />`}${rowLabel(table, row)}</th>
            ${table.columns.map((column) => html`<td key=${column.id} class=${column.id === "verdict" ? "verdict-cell" : "num"}>${column.id === "verdict"
              ? html`<${VerdictChip} status=${row.verdict} title=${countsText(row.counts)} />`
              : row.cells[column.id]}</td>`)}
          </tr>`;
        })}</tbody>
        <tfoot><tr class="totals-row">
          <th scope="row" class="row-head">All rows</th>
          ${table.columns.map((column) => html`<td key=${column.id} class=${column.id === "verdict" ? "verdict-cell" : "num"}>${column.id === "verdict"
            ? html`<${VerdictChip} status=${totals.cells.verdict} title=${countsText(totals.counts)} />`
            : totals.cells[column.id]}</td>`)}
        </tr></tfoot>
      </table>
    </div>
  </div>`;
}

// The key-ups of the chosen row as tiles: the number, the verdict and what the owner typed. A tile opens its key-up.
export function RowTiles({ table, choices = {}, row, summary, tests, selected, onSelect, colours = null }) {
  const byN = new Map(summary.keyups.map((keyup) => [keyup.n, keyup]));
  const grid = useRef(null);
  useEffect(() => {
    grid.current?.querySelector(".row-tile.is-selected")?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [selected]);
  return html`<section class="row-tiles" aria-label=${`Key-ups in ${rowLabel(table, row)}`}>
    <h3>Key-ups in ${rowLabel(table, row)} <small>${row.keyups.length} on air · sent ${row.cells.sent}</small></h3>
    ${!row.keyups.length && html`<p class="live-muted">Nothing was heard in this row.</p>`}
    <div class="tile-grid" ref=${grid}>${row.keyups.map((n) => {
      const keyup = byN.get(n);
      const status = tests?.keyups?.[String(n)]?.verdict?.verdict ?? keyup?.verdict?.status ?? null;
      const typed = typedLine(keyup?.input);
      return html`<button type="button" key=${n} data-tile=${n} class=${`row-tile row-tile-${status ?? "none"}${selected === n ? " is-selected" : ""}`}
        aria-pressed=${selected === n} title=${`Key-up ${n}: ${status ?? "no verdict"}${typed ? `, typed ${typed}` : ""}`} onClick=${() => onSelect(n)}>
        <strong>${colours?.get(n) && html`<${KeySwatch} colour=${colours.get(n)} />`}#${n}</strong><span>${typed || "—"}</span>
        ${choices[n] !== undefined && html`<span class="badge badge-pending">Pending</span>`}
      </button>`;
    })}</div>
  </section>`;
}

// The run's step instances with their times on the capture clock and statuses. `loadSteps()` resolves to run.json's
// `steps`; a run with none says so.
export function StepsTable({ loadSteps, rev }) {
  const [state, setState] = useState(null);
  useEffect(() => {
    let live = true;
    setState(null);
    loadSteps().then((steps) => live && setState({ steps }), () => live && setState({ error: true }));
    return () => { live = false; };
  }, [rev]);
  if (!state) return html`<p class="live-muted">Loading the steps…</p>`;
  if (state.error) return html`<p class="live-muted" role="alert">Could not load the steps of this run.</p>`;
  if (!state.steps.length) return html`<p class="live-muted">This run has no steps: it was a free recording.</p>`;
  return html`<div class="results-scroll results-grid-scroll steps-table">
    <table aria-label="Steps">
      <thead><tr><th scope="col" class="row-head">Step</th><th scope="col">Block</th><th scope="col">From</th><th scope="col">To</th><th scope="col">Status</th></tr></thead>
      <tbody>${state.steps.map((step) => html`<tr key=${step.uid} data-step=${step.uid} class=${`step-${step.status}`}>
        <th scope="row" class="row-head">${step.uid}</th><td>${step.block ?? "—"}</td>
        <td>${step.t_start == null ? "—" : captureTime(step.t_start)}</td><td>${step.t_end == null ? "—" : captureTime(step.t_end)}</td>
        <td>${step.status === "overridden" && step.override
          ? html`<span class="step-status step-status-bypassed">check overridden${step.override.device ? ` from ${step.override.device}` : ""} · ${
            step.override.note ?? "no reason recorded"}</span>`
          : html`<span class=${`step-status step-status-${step.status}`}>${step.status}${step.reason ? ` · ${step.reason}` : ""}</span>`}</td>
      </tr>`)}</tbody>
    </table>
  </div>`;
}
