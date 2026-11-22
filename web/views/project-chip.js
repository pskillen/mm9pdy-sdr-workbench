import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { conn, serverState } from "../state.js";

const html = htm.bind(h);

// The registered projects, fetched when the page connects, when the current project changes and when a menu opens.
// Picking one posts it as the current project; the server publishes the new `project` state part to every browser.
function useProjects(refresh) {
  const connected = conn.value === "open";
  const current = serverState.value.project?.value;
  const [list, setList] = useState(null);
  const [issue, setIssue] = useState("");
  const [pending, setPending] = useState(false);

  useEffect(() => {
    if (!connected) return;
    const request = new AbortController();
    fetch("/api/projects", { signal: request.signal, cache: "no-store" })
      .then((response) => (response.ok ? response.json() : Promise.reject(new Error())))
      .then((rows) => { setList(rows); setIssue(""); })
      .catch(() => { if (!request.signal.aborted) setIssue("Could not load the projects."); });
    return () => request.abort();
  }, [connected, current?.id, current?.changed_on_disk, refresh]);

  async function choose(id) {
    if (id === current?.id) return true;
    if (pending) return false;
    setPending(true);
    setIssue("");
    try {
      const response = await fetch("/api/projects/current", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id }),
      });
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        setIssue(data.error || "Could not switch project. Try again.");
        return false;
      }
      return true;
    } catch {
      setIssue("Could not switch project. Try again.");
      return false;
    } finally {
      setPending(false);
    }
  }

  const recording = ["starting", "recording", "stopping"].includes(serverState.value.recording?.value.state);
  return { current, list, issue, choose, pending, locked: recording };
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

// Desktop: the project name in the header; a click opens the list of registered projects.
export function ProjectChip() {
  const [open, setOpen] = useState(false);
  const { current, list, issue, choose, locked, pending } = useProjects(open);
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

  if (!current) return html`<div class="project-switch"><span class="project-name">Default project</span></div>`;

  async function pick(id) {
    if (await choose(id)) setOpen(false);
  }

  return html`<details class="project-switch" ref=${box} open=${open}
    onToggle=${(event) => setOpen(event.currentTarget.open)}>
    <summary class="project-name" title="Switch project">
      <span class="project-label">${current.name}</span><${Pins} project=${current} />
    </summary>
    ${open && html`<div class="project-menu">
      ${locked && html`<p class="field-hint">Stop the run to switch project.</p>`}
      <ul>
        ${(list ?? []).map((row) => html`<li key=${row.id}>
          <button type="button" aria-current=${row.current ? "true" : undefined}
            disabled=${locked || pending || !row.selectable} onClick=${() => pick(row.id)}>
            <span class="project-menu-name">${row.name}</span>
            <small>${row.builtin ? "built in" : row.path}</small>
            ${!row.selectable && html`<small class="project-menu-problem">${row.reason ?? "Cannot be opened"}</small>`}
            ${row.selectable && row.read_only && html`<small class="project-menu-problem">read-only: ${row.reason}</small>`}
          </button>
        </li>`)}
      </ul>
      ${issue && html`<p role="alert" class="project-issue">${issue}</p>`}
    </div>`}
  </details>`;
}

// Phone: the same choice as a plain select inside the device menu, under the project's name.
export function ProjectSelect() {
  const { current, list, issue, choose, locked, pending } = useProjects(0);
  if (!current) return null;
  return html`<div class="menu-project-switch">
    <p class="menu-project">${current.name}</p>
    <div class="menu-project-pins"><${Pins} project=${current} /></div>
    ${list && list.length > 1 && html`<label>Switch project
      <select aria-label="Switch project" value=${current.id} disabled=${locked || pending}
        onChange=${(event) => choose(event.currentTarget.value)}>
        ${list.map((row) => html`<option key=${row.id} value=${row.id} disabled=${!row.selectable}>${row.name}</option>`)}
      </select></label>`}
    ${locked && html`<p class="field-hint">Stop the run to switch project.</p>`}
    ${issue && html`<p role="alert" class="project-issue">${issue}</p>`}
  </div>`;
}
