import htm from "htm";
import { h } from "preact";

const html = htm.bind(h);

// A plain section for the project's own analysers (results with `source: "plugin"`): name, status, values as a
// table, and the last lines of an error. It reads no live signal. The full cards come later.
function shown(value) {
  if (value == null) return "—";
  if (typeof value === "number") return Number.isInteger(value) ? value.toLocaleString("en-GB") : String(Math.round(value * 1000) / 1000);
  return String(value);
}

function badge(status) {
  if (status === "ok") return html`<span class="badge">ok</span>`;
  if (status === "stale") return html`<span class="badge badge-inferred">stale</span>`;
  return html`<span class="badge badge-silent">${status}</span>`;
}

export function PluginValues({ results }) {
  const own = Object.values(results ?? {}).filter((result) => result?.source === "plugin");
  if (own.length === 0) return null;
  return html`<section class="decode-panel plugin-values" aria-label="Custom analysers">
    <h3><span>Custom analysers</span></h3>
    ${own.map((result) => {
      const rows = Object.entries(result.values ?? {});
      const lines = (result.error ?? "").split("\n").filter(Boolean).slice(-6);
      return html`<div class="decode-block" key=${result.name} data-analyser=${result.name}>
        <h4>${result.name} ${result.version} ${badge(result.status)}</h4>
        ${result.stale && html`<p class="live-muted">${result.stale}</p>`}
        ${result.verdict && html`<p class="decode-reason">${result.verdict.status}: ${result.verdict.reason}</p>`}
        ${rows.length > 0 && html`<table class="decode-fields">
          <tbody>${rows.map(([name, value]) => html`<tr key=${name}><th scope="row">${name}</th><td>${shown(value)}${result.units?.[name] ? ` ${result.units[name]}` : ""}</td></tr>`)}</tbody>
        </table>`}
        ${lines.length > 0 && html`<pre role="alert">${lines.join("\n")}</pre>`}
      </div>`;
    })}
  </section>`;
}
