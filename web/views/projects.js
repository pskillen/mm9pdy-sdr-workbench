import htm from "htm";
import { h } from "preact";
import { useState } from "preact/hooks";
import { relativeProjectTime } from "../project-model.js";
import { serverState } from "../state.js";
import { useProjects } from "./project-chip.js";

const html = htm.bind(h);

function status(row, current) {
  const parts = [];
  if (!row.selectable) parts.push(`Does not load: ${row.reason ?? "Cannot be opened"}`);
  else if (row.read_only) parts.push(`Read-only: ${row.reason}`);
  else if (!row.valid) parts.push(`Problem: ${row.errors?.[0]?.message ?? "Check the project"}`);
  else parts.push("OK");
  if (row.current && current?.changed_on_disk) parts.push("Changed on disk");
  return parts.join(" · ");
}

export function Projects() {
  const { list, current, issue, choose, rescan, locked, pending } = useProjects(0);
  const [search, setSearch] = useState("");
  const rows = [...(list ?? [])].filter((row) => `${row.name} ${row.id}`.toLowerCase().includes(search.trim().toLowerCase()))
    .sort((a, b) => (Date.parse(b.last_used) || 0) - (Date.parse(a.last_used) || 0) || a.name.localeCompare(b.name));
  const recording = ["starting", "recording", "stopping"].includes(serverState.value.recording?.value.state);
  return html`<section class="panel projects-page" aria-label="All projects">
    <h2>All projects</h2><div class="pbody">
      <div class="projects-bar"><label>Search projects <input type="search" value=${search} onInput=${(e) => setSearch(e.currentTarget.value)} /></label>
        <button type="button" disabled=${pending} onClick=${rescan}>Refresh projects</button></div>
      ${recording && html`<p class="field-hint">Stop the run to switch project.</p>`}
      ${issue && html`<p role="alert" class="project-issue">${issue}</p>`}
      ${!list && html`<p role="status">Loading projects…</p>`}
      ${list && !rows.length && html`<p>No projects match that search.</p>`}
      <div class="projects-list" role="list">${rows.map((row) => html`<article class="projects-row" role="listitem" key=${row.id}>
        <div class="projects-name"><b>${row.name}</b> ${row.current && html`<span class="badge badge-on">current</span>`}<br /><code>${row.id}</code></div>
        <div><span class="projects-label">Status</span>${status(row, current)}</div>
        <div><span class="projects-label">Last used</span>${relativeProjectTime(row.last_used)}</div>
        <div><span class="projects-label">Runs</span>${row.run_count}</div>
        <div class="projects-actions"><button type="button" disabled=${locked || pending || !row.selectable || row.current} onClick=${() => choose(row.id)}>Open</button>
          <a href=${`#/runs?project=${encodeURIComponent(row.id)}`}>Runs</a>
          <a href=${`#/project?id=${encodeURIComponent(row.id)}`}>Details</a></div>
      </article>`)}</div>
    </div></section>`;
}
