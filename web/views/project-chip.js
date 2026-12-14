import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { recentProjects } from "../project-model.js";
import { conn, serverState } from "../state.js";

const html = htm.bind(h);

let switchedHere = null;
// The project this page asked for, so the switch notice can tell "I switched" from "another device switched".
export function markSwitchedHere(id) {
  switchedHere = id;
}
export function wasSwitchedHere(id) {
  const here = switchedHere === id;
  switchedHere = null;
  return here;
}

// Posts the switch; the server then publishes the new `project` state part to every browser.
export async function switchProject(id) {
  markSwitchedHere(id);
  try {
    const response = await fetch("api/projects/current", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id }),
    });
    if (response.ok) return { ok: true };
    const data = await response.json().catch(() => ({}));
    markSwitchedHere(null);
    return { ok: false, error: data.error || "Could not switch project. Try again." };
  } catch {
    markSwitchedHere(null);
    return { ok: false, error: "Could not switch project. Try again." };
  }
}

// The registered projects, fetched when the page connects, when the current project changes and when a menu opens.
// Picking one posts it as the current project; the server publishes the new `project` state part to every browser.
export function useProjects(refresh) {
  const connected = conn.value === "open";
  const current = serverState.value.project?.value;
  const [list, setList] = useState(null);
  const [issue, setIssue] = useState("");
  const [pending, setPending] = useState(false);
  // The list GET in flight: a rescan aborts it, so a list read before the rescan never replaces the rescan's reply.
  const loading = useRef(null);
  // Bumped when a rescan fails, so the list the rescan aborted is fetched again rather than left unloaded.
  const [reload, setReload] = useState(0);
  const keepIssue = useRef(false);

  useEffect(() => {
    if (!connected) return;
    const request = new AbortController();
    loading.current = request;
    fetch("api/projects", { signal: request.signal, cache: "no-store" })
      .then((response) => (response.ok ? response.json() : Promise.reject(new Error())))
      .then((rows) => { if (!request.signal.aborted) { setList(rows); if (!keepIssue.current) setIssue(""); keepIssue.current = false; } })
      .catch(() => { if (!request.signal.aborted) setIssue("Could not load the projects."); });
    return () => request.abort();
  }, [connected, current?.id, current?.changed_on_disk, refresh, reload]);

  // "Refresh projects": the server reads the registered folders again, so a project added or edited since it started
  // shows up. The reply is the new list; the current project stays selected.
  async function rescan() {
    if (pending) return;
    setPending(true);
    setIssue("");
    loading.current?.abort();
    try {
      const response = await fetch("api/projects/rescan", { method: "POST" });
      const data = await response.json().catch(() => null);
      if (!response.ok) { setIssue(data?.error || "Could not refresh the projects. Try again."); keepIssue.current = true; setReload((n) => n + 1); }
      else setList(data);
    } catch {
      setIssue("Could not refresh the projects. Try again.");
      keepIssue.current = true;
      setReload((n) => n + 1);
    } finally {
      setPending(false);
    }
  }

  async function choose(id) {
    if (id === current?.id) return true;
    if (pending) return false;
    setPending(true);
    setIssue("");
    try {
      const result = await switchProject(id);
      if (!result.ok) setIssue(result.error);
      return result.ok;
    } catch {
      setIssue("Could not switch project. Try again.");
      return false;
    } finally {
      setPending(false);
    }
  }

  const recording = ["starting", "recording", "stopping"].includes(serverState.value.recording?.value.state);
  return { current, list, issue, choose, rescan, pending, locked: recording };
}

function Pins({ project }) {
  const firmware = project.firmware;
  return html`
    ${project.read_only && html`<span class="badge badge-silent" title=${project.reason}>read-only</span>`}
    ${project.changed_on_disk && html`<span class="badge badge-provisional"
      title="The next run uses the edited project">changed on disk</span>`}
    ${firmware && html`<span class="project-pin" title=${`Firmware ${firmware.name}, expects ${firmware.expects}`}>fw ${firmware.expects}</span>`}
  `;
}

// The small status line under a project in the list: valid, or what is off about it.
function RowMarks({ row }) {
  const warnings = row.warnings?.length ?? 0;
  const errors = row.errors?.length ?? 0;
  if (errors) return html`<small class="project-menu-warn">${errors} problem${errors === 1 ? "" : "s"}: opens, but validate it</small>`;
  if (warnings) return html`<small class="project-menu-warn">valid, ${warnings} warning${warnings === 1 ? "" : "s"}</small>`;
  return html`<small class="project-menu-ok">valid</small>`;
}

// The project name in the header (desktop beside the brand, phone in its place); a click opens the list of registered
// projects.
export function ProjectChip({ phone = false }) {
  const [open, setOpen] = useState(false);
  const { current, list, issue, choose, rescan, locked, pending } = useProjects(open);
  const box = useRef(null);

  useEffect(() => {
    if (!open) return;
    const away = (event) => { if (!box.current?.contains(event.target)) setOpen(false); };
    const escape = (event) => { if (event.key === "Escape") setOpen(false); };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  if (!current) return html`<div class=${"project-switch" + (phone ? " phone" : "")}><span class="project-name">Default project</span></div>`;

  async function pick(id) {
    if (await choose(id)) setOpen(false);
  }

  return html`<details class=${"project-switch" + (phone ? " phone" : "")} ref=${box} open=${open}
    onToggle=${(event) => setOpen(event.currentTarget.open)}>
    <summary class="project-name" title="Switch project">
      <span class="project-key">Project</span><span class="project-label">${current.name}</span><${Pins} project=${current} />
    </summary>
    ${open && html`<div class="project-menu">
      ${locked && html`<p class="field-hint">Stop the run to switch project.</p>`}
      <ul>
        ${recentProjects(list).map((row) => html`<li key=${row.id}>
          <button type="button" aria-current=${row.current ? "true" : undefined}
            disabled=${locked || pending || !row.selectable} onClick=${() => pick(row.id)}>
            <span class="project-menu-name">${row.name}</span>
            <small>${row.builtin ? "built in" : row.path}</small>
            ${!row.selectable && html`<small class="project-menu-problem">${row.reason ?? "Cannot be opened"}</small>`}
            ${row.selectable && row.read_only && html`<small class="project-menu-problem">read-only: ${row.reason}</small>`}
            ${row.selectable && !row.read_only && html`<${RowMarks} row=${row} />`}
          </button>
        </li>`)}
      </ul>
      <button type="button" class="project-refresh" disabled=${pending} onClick=${rescan}>Refresh projects</button>
      <p class="project-add">Add a project: <code>${"sdr-workbench projects add <path>"}</code>
        <br /><a href="#/projects" onClick=${() => setOpen(false)}>All projects…</a>
        <br /><a href="#/project" onClick=${() => setOpen(false)}>Open the Project view</a></p>
      ${issue && html`<p role="alert" class="project-issue">${issue}</p>`}
    </div>`}
  </details>`;
}

// Phone: the same choice as a plain select inside the device menu, under the project's name.
export function ProjectSelect() {
  const { current, list, issue, choose, rescan, locked, pending } = useProjects(0);
  if (!current) return null;
  const recent = recentProjects(list);
  return html`<div class="menu-project-switch">
    <p class="menu-project">${current.name}</p>
    <div class="menu-project-pins"><${Pins} project=${current} /></div>
    ${recent.length > 1 && html`<label>Switch project
      <select aria-label="Switch project" value=${current.id} disabled=${locked || pending}
        onChange=${(event) => choose(event.currentTarget.value)}>
        ${recent.map((row) => html`<option key=${row.id} value=${row.id} disabled=${!row.selectable}>${row.name}${
          !row.selectable ? ` (cannot be opened: ${row.reason ?? "unknown reason"})` : row.read_only ? " (read-only)" : row.warnings?.length ? " (warnings)" : ""}</option>`)}
      </select></label>`}
    ${locked && html`<p class="field-hint">Stop the run to switch project.</p>`}
    <button type="button" class="project-refresh" disabled=${pending} onClick=${rescan}>Refresh projects</button>
    ${issue && html`<p role="alert" class="project-issue">${issue}</p>`}
    <p><a href="#/projects">All projects…</a></p>
    <p class="field-hint">Add a project: <code>${"sdr-workbench projects add <path>"}</code></p>
  </div>`;
}

// The same button for the Project view: reads the registered folders again, then says what it found.
export function RefreshProjects() {
  const { rescan, pending, issue, list } = useProjects(0);
  const [done, setDone] = useState(false);
  async function press() {
    setDone(false);
    await rescan();
    setDone(true);
  }
  return html`<div class="project-refresh-row">
    <button type="button" class="project-refresh" disabled=${pending} onClick=${press}>Refresh projects</button>
    ${issue ? html`<p role="alert" class="project-issue">${issue}</p>`
      : done && list && html`<p class="field-hint" role="status">${list.length} project${list.length === 1 ? "" : "s"} found.</p>`}
  </div>`;
}
