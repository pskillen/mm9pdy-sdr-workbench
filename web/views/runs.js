import htm from "htm";
import { h } from "preact";
import { useCallback, useEffect, useRef, useState } from "preact/hooks";
import { formatBytes, formatFrequency, formatLength, gaugeShares } from "../format.js";
import { fetchDisk, fetchRuns, send } from "../library.js";
import { analysisJob, conn, libraryNotice, resultsNotice, serverState } from "../state.js";
import { runBlock } from "../id-model.js";
import { nameParts } from "../run-name.js";
import { CopyRef } from "./copy-ref.js";
import { ReviewPanels } from "./results.js";
import { RunHeader } from "./run-header.js";
import { VerdictChip } from "./verdicts.js";

const html = htm.bind(h);
const CLEAR_PHRASE = "delete all";
const PROJECT_COLOURS = ["var(--accent)", "var(--wf-signal)", "var(--band-on-air)", "var(--muted)"];
const DOWNLOADS = [
  ["results.json", "results.json", true],
  ["keyups.csv", "keyups.csv", true],
  ["power_snr.csv", "power_snr.csv", true],
  ["table.csv", "table.csv", true],
  ["iq.u8", "IQ capture (iq.u8)", false],
  ["run.json", "run.json", false],
];

function when(started) {
  const date = new Date(started);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

// What the row is called, without its project: the label, else what it was and when ("Free run · 03:25").
function title(row) {
  const { kind, label, time } = nameParts(row);
  return label || (time ? `${kind} · ${time}` : `Run ${row.id}`);
}

export function runKey(row) {
  return `${row.project}/${row.id}`;
}

// Where a run stands, in words: recording, interrupted, failed, or which analysis revision its results are from.
function State({ row }) {
  if (row.state === "recording") return html`<span class="badge badge-rec">recording</span>`;
  return html`<span class="run-state">
    ${row.state === "interrupted" && html`<span class="badge badge-silent" title=${row.error ?? ""}>interrupted</span>`}
    ${row.state === "error" && html`<span class="badge badge-silent" title=${row.error ?? ""}>stopped with an error</span>`}
    ${row.current_rev == null
      ? html`<span class="minor-text">not analysed</span>`
      : html`<span>rev ${row.current_rev}</span>${row.provisional && html` <span class="badge badge-provisional">provisional</span>`}`}
  </span>`;
}

// The run's verdict as a chip: the owner's own when they set one ("set by you"), else the tests' computed one.
function Verdict({ row }) {
  const verdict = row.verdict;
  if (!verdict) return html`<span class="minor-text">${row.current_rev == null ? "" : "—"}</span>`;
  const title = verdict.set_by_you ? `Set by you${verdict.reason ? `: ${verdict.reason}` : ""}` : `${verdict.source ?? "no test"}: ${verdict.reason ?? ""}`;
  return html`<span class="run-verdict-cell"><${VerdictChip} status=${verdict.status} title=${title} />${verdict.set_by_you && html` <span class="badge rv-you">you</span>`}</span>`;
}

// Progress of the analysis the server is running, when it is this run's. Read from the `jobs` state part, which
// only the library reads: no result component does.
export function Progress({ run }) {
  const job = analysisJob.value;
  if (!job || job.run !== run) return null;
  if (job.status === "queued") return html`<span class="run-progress" role="status">Waiting to analyse…</span>`;
  if (job.status === "running") {
    const percent = Math.round((job.frac ?? 0) * 100);
    return html`<span class="run-progress" role="status">
      <span class="mini-progress" aria-hidden="true"><i style=${`width:${percent}%`}></i></span>
      Analysing: ${job.phase ?? "working"} ${percent} %
    </span>`;
  }
  if (job.status === "error") return html`<span class="run-progress run-progress-error" role="alert">${job.error}</span>`;
  return null;
}

function analysing(run) {
  const job = analysisJob.value;
  return Boolean(job && job.run === run && ["queued", "running"].includes(job.status));
}

// The title as a field, opened from the row's menu: Enter or leaving it saves, Escape backs out.
function TitleEdit({ row, onSave, onDone }) {
  const [error, setError] = useState("");
  const field = useRef(null);
  const done = useRef(false);
  useEffect(() => {
    field.current?.focus();
    field.current?.select();
  }, []);
  const finish = async (save) => {
    if (done.current) return;
    done.current = true;
    const text = field.current?.value ?? row.label;
    if (!save || text.trim() === row.label) return onDone();
    const failure = await onSave({ label: text });
    if (failure) {
      done.current = false;
      setError(failure);
    } else onDone();
  };
  return html`<span class="label-edit"><input ref=${field} class="label-input" type="text" maxlength="200" value=${row.label}
      aria-label=${`Label for ${title(row)}`}
      onKeyDown=${(event) => {
        if (event.key === "Enter") finish(true);
        else if (event.key === "Escape") { event.stopPropagation(); finish(false); }
      }}
      onBlur=${() => finish(true)} />
    ${error && html`<span class="field-error" role="alert">${error}</span>`}</span>`;
}

// A ⋯ menu: a <details> whose list is placed against the window (so a table's scrolling never clips it), and which
// closes on a choice, on Escape and on a click or scroll elsewhere. `children(close)` draws the items.
function Menu({ label, className = "", children }) {
  const node = useRef(null);
  const list = useRef(null);
  const close = useCallback(() => { if (node.current) node.current.open = false; }, []);
  const place = () => {
    const summary = node.current?.querySelector("summary");
    const menu = list.current;
    if (!summary || !menu) return;
    const box = summary.getBoundingClientRect();
    const room = window.innerHeight - box.bottom;
    menu.style.right = `${Math.max(4, window.innerWidth - box.right)}px`;
    menu.style.top = room < menu.offsetHeight + 8 && box.top > room ? `${Math.max(4, box.top - menu.offsetHeight - 4)}px` : `${box.bottom + 4}px`;
  };
  useEffect(() => {
    const away = (event) => { if (node.current?.open && !node.current.contains(event.target)) close(); };
    const key = (event) => {
      if (event.key === "Escape" && node.current?.open) {
        close();
        node.current.querySelector("summary")?.focus();
      }
    };
    const leave = (event) => { if (node.current?.open && !list.current?.contains(event.target)) close(); };
    document.addEventListener("pointerdown", away, true);
    document.addEventListener("keydown", key);
    window.addEventListener("scroll", leave, true);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("pointerdown", away, true);
      document.removeEventListener("keydown", key);
      window.removeEventListener("scroll", leave, true);
      window.removeEventListener("resize", close);
    };
  }, [close]);
  return html`<details ref=${node} class=${`row-menu ${className}`} onToggle=${() => node.current?.open && place()}>
    <summary aria-label=${label} title=${label}>⋯</summary>
    <div class="row-menu-list" ref=${list}>${children(close)}</div>
  </details>`;
}

// Notes and the files of a run, in a row that opens under it.
function Details({ row, onSave }) {
  const [notes, setNotes] = useState(row.notes);
  const saved0 = useRef(row.notes);
  // A remote edit replaces the field only while it is clean, so Save never overwrites it unseen.
  if (saved0.current !== row.notes) {
    if (notes === saved0.current) setNotes(row.notes);
    saved0.current = row.notes;
  }
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const base = `api/runs/${runKey(row)}/export`;
  const links = DOWNLOADS.filter(([name, , needsResults]) => !(needsResults && row.current_rev == null) && !(name === "iq.u8" && row.state === "recording"));
  const save = async () => {
    setError("");
    const failure = await onSave({ notes });
    setSaved(!failure);
    setError(failure ?? "");
  };
  return html`<div class="run-details">
    <label>Notes
      <textarea rows="3" maxlength="4000" value=${notes} onInput=${(event) => { setNotes(event.target.value); setSaved(false); }}></textarea>
    </label>
    <div class="run-details-actions">
      <button type="button" disabled=${notes === row.notes} onClick=${save}>Save notes</button>
      ${saved && notes === row.notes && html`<span class="minor-text" role="status">Saved</span>`}
      ${error && html`<span class="field-error" role="alert">${error}</span>`}
    </div>
    <div class="run-files">
      <strong>Downloads</strong>
      <ul>${links.map(([name, label]) => html`<li key=${name}><a href=${`${base}/${name}`} download>${label}</a></li>`)}</ul>
      ${row.current_rev == null && html`<p class="minor-text">Analyse this run to get results.json and the CSV files.</p>`}
    </div>
  </div>`;
}

function RowMenu({ row, phone, expanded, onRename, onToggle, onDelete }) {
  const recording = row.state === "recording";
  const label = `More for ${title(row)}`;
  return html`<${Menu} label=${label}>${(close) => html`
    <button type="button" onClick=${() => { close(); onRename(); }}>Rename…</button>
    ${!phone && html`<button type="button" aria-expanded=${expanded} onClick=${() => { close(); onToggle(); }}>Notes and files</button>`}
    <div class="row-menu-copy" onClick=${() => setTimeout(close, 900)}>
      <${CopyRef} make=${() => runBlock({ project: row.project, id: row.id, label: row.label, rev: row.current_rev, provisional: row.provisional, runsDir: serverState.value.server?.value.runs_dir })} />
    </div>
    <button type="button" class="danger" disabled=${recording} onClick=${() => { close(); onDelete(); }}
      title=${recording ? "Stop the recording before deleting it" : ""}>Delete…</button>`}<//>`;
}

function Gauge({ disk }) {
  if (!disk) return html`<div class="gauge"><span class="minor-text">Reading the disk…</span></div>`;
  const shares = gaugeShares(disk.by_project, disk.cap);
  const names = Object.keys(disk.by_project);
  return html`<div class="gauge">
    <div class="gauge-bar" role="img" aria-label=${`${formatBytes(disk.used)} used of the ${formatBytes(disk.cap)} cap`}>
      ${shares.map((share) => html`<i key=${share.project} style=${`width:${share.percent}%;background:${PROJECT_COLOURS[names.indexOf(share.project) % PROJECT_COLOURS.length]}`}></i>`)}
    </div>
    <span class="gauge-text">${formatBytes(disk.used)} used of the ${formatBytes(disk.cap)} cap · ${formatBytes(disk.volume_free)} free on the disk${names.length > 1 ? " · " + names.map((name) => `${name} ${formatBytes(disk.by_project[name])}`).join(", ") : ""}</span>
  </div>`;
}

// A native dialog the page opens when `open` is set. Closing it (Escape included) calls `onClose`.
function Confirm({ open, onClose, titleText, children, actions }) {
  const dialog = useRef(null);
  useEffect(() => {
    const node = dialog.current;
    if (open && !node.open) node.showModal();
    if (!open && node.open) node.close();
  }, [open]);
  return html`<dialog ref=${dialog} aria-labelledby="confirm-title" onClose=${onClose}>
    <h2 id="confirm-title">${titleText}</h2>
    ${open && children}
    <div class="dialog-actions">${open && actions}</div>
  </dialog>`;
}

function DeleteDialog({ row, onClose, onDone }) {
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  useEffect(() => { setError(""); setWorking(false); }, [row]);
  const go = async () => {
    setWorking(true);
    const result = await send("DELETE", `api/runs/${runKey(row)}`, { confirm: true });
    if (result.ok) {
      onDone(row);
      onClose();
    } else {
      setError(result.error);
      setWorking(false);
    }
  };
  return html`<${Confirm} open=${Boolean(row)} onClose=${onClose} titleText="Delete this run?"
    actions=${html`<button type="button" onClick=${onClose}>Cancel</button>
      <button type="button" class="danger" disabled=${working} onClick=${go}>Delete run</button>`}>
    ${row && html`<p><strong>${title(row)}</strong>, ${when(row.started)}: ${formatBytes(row.disk_bytes)} (the IQ capture${row.keyups ? `, ${row.keyups} ${row.keyups === 1 ? "key-up" : "key-ups"}` : ""}, analysis and exports). This cannot be undone.</p>`}
    ${error && html`<p role="alert" class="field-error">${error}</p>`}
  <//>`;
}

function ClearDialog({ open, scope, name, count, onClose, onDone }) {
  const [phrase, setPhrase] = useState("");
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  useEffect(() => { setPhrase(""); setError(""); setWorking(false); }, [open]);
  const go = async () => {
    setWorking(true);
    const result = await send("POST", "api/runs/clear", { confirm: CLEAR_PHRASE, ...(scope ? { project: scope } : {}) });
    if (result.ok) {
      onDone();
      onClose();
    } else {
      setError(result.error);
      setWorking(false);
    }
  };
  return html`<${Confirm} open=${open} onClose=${onClose} titleText=${scope ? `Clear all runs of ${name}?` : "Clear all runs?"}
    actions=${html`<button type="button" onClick=${onClose}>Cancel</button>
      <button type="button" class="danger" disabled=${working || phrase.trim() !== CLEAR_PHRASE} onClick=${go}>Delete everything</button>`}>
    <p>This deletes ${scope ? `every run of the ${name} project` : "every run"} (${count} in all, whatever the search shows): captures, analyses and exports. It cannot be undone.</p>
    <label class="clear-phrase">Type <strong>${CLEAR_PHRASE}</strong> to confirm
      <input type="text" value=${phrase} autocomplete="off" onInput=${(event) => setPhrase(event.target.value)} />
    </label>
    ${error && html`<p role="alert" class="field-error">${error}</p>`}
  <//>`;
}

function Chips({ row, showProject, selected }) {
  const { project, kind, guided } = nameParts(row);
  return html`<span class="run-chips">
    ${showProject && html`<span class=${`rchip rchip-project ${row.project === selected ? "is-selected" : "is-other"}`}>${project}</span>`}
    <span class="rchip rchip-kind">${guided ? "▤ " : ""}${kind}</span>
    <span class="run-id">${row.id}</span>
  </span>`;
}

function RunRow({ row, phone, showProject, selected, expanded, onToggle, onOpen, onSave, onReanalyse, onDelete }) {
  const run = runKey(row);
  const [renaming, setRenaming] = useState(false);
  const recording = row.state === "recording";
  const busy = analysing(run);
  const name = renaming
    ? html`<${TitleEdit} row=${row} onSave=${onSave} onDone=${() => setRenaming(false)} />`
    : html`<a class="run-title" href=${`#/runs?open=${run}`}>${title(row)}</a>`;
  const reanalyse = html`<button type="button" class="reanalyse" disabled=${recording || busy} onClick=${onReanalyse}>${row.current_rev == null ? "Analyse" : "Re-analyse"}</button>`;
  const menu = html`<${RowMenu} row=${row} phone=${phone} expanded=${expanded} onRename=${() => setRenaming(true)} onToggle=${onToggle} onDelete=${onDelete} />`;
  const details = expanded && html`<${Details} row=${row} onSave=${onSave} />`;
  const frequency = formatFrequency(row.frequency_hz);
  if (phone) {
    return html`<article class="run-card" data-run=${run}>
      <div class="run-card-head">${name}<${State} row=${row} /><${Verdict} row=${row} /></div>
      <${Chips} row=${row} showProject=${showProject} selected=${selected} />
      <p class="run-card-meta">${when(row.started)} · ${formatLength(row.seconds)} · ${row.keyups ?? "—"} ${row.keyups === 1 ? "key-up" : "key-ups"} · ${formatBytes(row.disk_bytes)}${frequency && ` · ${frequency}`}</p>
      ${row.notes && !expanded && html`<p class="run-notes">${row.notes}</p>`}
      <${Progress} run=${run} />
      <div class="run-actions">
        <button type="button" class="primary" onClick=${onOpen}>Open</button>
        ${reanalyse}
        <button type="button" aria-expanded=${expanded} onClick=${onToggle}>Notes and files</button>
        ${menu}
      </div>
      ${details}
    </article>`;
  }
  const openRow = (event) => {
    if (event.target.closest("a, button, input, textarea, select, label, details, summary")) return;
    if (String(getSelection() ?? "")) return;
    onOpen();
  };
  return html`<tr data-run=${run} class=${expanded ? "is-open" : ""} tabindex="0" onClick=${openRow}
      onKeyDown=${(event) => { if (event.key === "Enter" && event.target === event.currentTarget) onOpen(); }}>
      <td class="run-cell">${name}
        <${Chips} row=${row} showProject=${showProject} selected=${selected} />
        ${row.notes && !expanded && html`<span class="run-notes" title=${row.notes}>${row.notes}</span>`}
        <${Progress} run=${run} /></td>
      <td class="when">${when(row.started)}</td>
      <td class="num">${formatLength(row.seconds)}</td>
      <td class="num">${row.keyups ?? "—"}</td>
      <td class="num">${formatBytes(row.disk_bytes)}</td>
      <td><${State} row=${row} /></td>
      <td><${Verdict} row=${row} /></td>
      <td class="run-actions">${reanalyse}</td>
      <td class="run-menu-cell">${menu}</td>
    </tr>
    ${expanded && html`<tr class="run-details-row"><td colspan="9">${details}</td></tr>`}`;
}

function Library({ phone, scope, projectFilter }) {
  const project = serverState.value.project?.value;
  const projectId = projectFilter || project?.id || "default";
  const projectName = projectFilter && projectFilter !== project?.id ? projectFilter : project?.name || projectId;
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [rows, setRows] = useState(null);
  const [counts, setCounts] = useState({ this: 0, all: 0 });
  const [disk, setDisk] = useState(null);
  const [failed, setFailed] = useState(false);
  const [expanded, setExpanded] = useState(null);
  const [deleting, setDeleting] = useState(null);
  const [clearing, setClearing] = useState(false);
  const [problem, setProblem] = useState("");
  const recording = serverState.value.recording?.value;
  // The list refreshes when a run starts or stops, when another browser changes the library, and when an analysis ends.
  const refresh = `${recording?.state}/${recording?.run?.id}/${libraryNotice.value?.seq}/${resultsNotice.value?.seq}/${conn.value}`;

  useEffect(() => {
    const timer = setTimeout(() => setQ(search.trim()), 250);
    return () => clearTimeout(timer);
  }, [search]);

  useEffect(() => {
    const request = new AbortController();
    fetchRuns({ project: scope === "this" ? projectId : null, q, signal: request.signal }).then(
      (found) => { setRows(found); setFailed(false); },
      () => { if (!request.signal.aborted) setFailed(true); },
    );
    fetchRuns({ signal: request.signal }).then(
      (all) => setCounts({ this: all.filter((row) => row.project === projectId).length, all: all.length }),
      () => {},
    );
    fetchDisk(request.signal).then(setDisk, () => {});
    return () => request.abort();
  }, [scope, q, refresh, projectId]);

  const replace = useCallback((updated) => setRows((now) => now?.map((row) => (runKey(row) === runKey(updated) ? updated : row))), []);
  const save = useCallback((row) => async (changes) => {
    const result = await send("PATCH", `api/runs/${runKey(row)}`, changes);
    if (result.ok) replace(result.data);
    return result.ok ? null : result.error;
  }, [replace]);
  const reanalyse = useCallback(async (row) => {
    setProblem("");
    const result = await send("POST", `api/runs/${runKey(row)}/analyse`, {});
    if (!result.ok) setProblem(result.error);
  }, []);
  const open = (row) => { location.hash = `#/runs?open=${runKey(row)}`; };
  const removed = useCallback((row) => setRows((now) => now?.filter((item) => runKey(item) !== runKey(row))), []);

  const common = (row) => ({
    row, phone, showProject: scope === "all", selected: projectId, expanded: expanded === runKey(row),
    onToggle: () => setExpanded((now) => (now === runKey(row) ? null : runKey(row))),
    onOpen: () => open(row), onSave: save(row), onReanalyse: () => reanalyse(row), onDelete: () => setDeleting(row),
  });
  const empty = rows && !rows.length;
  const scoped = scope === "this";
  const clearCount = scoped ? counts.this : counts.all;
  return html`<section class="panel runs-panel" aria-label="Runs">
    <h2>Runs</h2>
    <div class="runs-body">
      <div class="runs-bar">
        <input type="search" class="runs-search" placeholder="Search label, notes, frequency" aria-label="Search runs"
          value=${search} onInput=${(event) => setSearch(event.target.value)} />
        <nav class="scope-links" aria-label="Which runs">
          <a href=${projectFilter ? `#/runs?project=${encodeURIComponent(projectFilter)}` : "#/runs"} aria-current=${scoped ? "page" : undefined}>${projectName} <span class="scope-count">${counts.this}</span></a>
          <a href="#/runs?scope=all" aria-current=${scoped ? undefined : "page"}>All projects <span class="scope-count">${counts.all}</span></a>
        </nav>
        <${Menu} label="More for the list" className="bar-menu">${(close) => html`
          <button type="button" class="danger" disabled=${!clearCount}
            onClick=${() => { close(); setClearing(true); }}>${scoped ? "Clear this project's runs…" : "Clear all…"}</button>`}<//>
      </div>
      <${Gauge} disk=${disk} />
      ${problem && html`<p class="field-error" role="alert">${problem}</p>`}
      ${failed && html`<p class="live-muted" role="alert">Could not load the runs. Check the connection.</p>`}
      ${rows === null && !failed && html`<p class="live-muted">Loading runs…</p>`}
      ${empty && q && html`<p class="live-muted">No run matches that search.</p>`}
      ${empty && !q && scoped && html`<p class="live-muted runs-empty">No runs in <b>${projectName}</b> yet.${counts.all > 0 && ` All projects has ${counts.all}.`}
        ${counts.all > 0 && html` <a class="button-link" href="#/runs?scope=all">Show all projects</a>`}</p>`}
      ${empty && !q && !scoped && html`<p class="live-muted">No runs yet. Record one from the Bench.</p>`}
      ${rows?.length > 0 && !phone && html`<div class="runs-scroll"><table class="runs-table">
        <thead><tr><th scope="col">Run</th><th scope="col">Started</th><th scope="col" class="num">Length</th>
          <th scope="col" class="num">Key-ups</th><th scope="col" class="num">Size</th><th scope="col">Results</th><th scope="col">Verdict</th>
          <th scope="col"><span class="sr-only">Re-analyse</span></th><th scope="col"><span class="sr-only">More</span></th></tr></thead>
        <tbody>${rows.map((row) => html`<${RunRow} key=${runKey(row)} ...${common(row)} />`)}</tbody>
      </table></div>`}
      ${rows?.length > 0 && phone && html`<div class="run-cards">${rows.map((row) => html`<${RunRow} key=${runKey(row)} ...${common(row)} />`)}</div>`}
    </div>
    <${DeleteDialog} row=${deleting} onClose=${() => setDeleting(null)} onDone=${removed} />
    <${ClearDialog} open=${clearing} scope=${scoped ? projectId : null} name=${projectName} count=${clearCount}
      onClose=${() => setClearing(false)} onDone=${() => setRows([])} />
  </section>`;
}

// A past run in the Results and Inspector panels. Not live: nothing here follows the recorder.
function Viewer({ run, phone }) {
  const [project, id] = run.split("/");
  const [row, setRow] = useState(undefined);
  const [wanted, setWanted] = useState(null);
  const refresh = `${libraryNotice.value?.seq}/${resultsNotice.value?.seq}/${conn.value}`;

  useEffect(() => {
    const request = new AbortController();
    fetchRuns({ project, q: id, signal: request.signal }).then(
      (found) => setRow(found.find((item) => item.id === id) ?? null),
      () => { if (!request.signal.aborted) setRow(null); },
    );
    return () => request.abort();
  }, [run, refresh]);

  useEffect(() => {
    setWanted((now) => (now?.run === run ? now : row?.current_rev ? { run, rev: row.current_rev } : null));
  }, [run, row?.current_rev]);
  const newer = row?.current_rev && wanted && row.current_rev > wanted.rev ? row.current_rev : null;
  const back = html`<a class="button-link" href="#/runs">← All runs</a>`;
  if (row === undefined) return html`<section class="panel" aria-label="Run"><h2>Run</h2><p class="live-muted runs-body">Loading the run…</p></section>`;
  if (row === null) {
    return html`<section class="panel" aria-label="Run"><h2>Run</h2>
      <div class="runs-body"><p class="live-muted" role="alert">That run is not in the library any more.</p>${back}</div></section>`;
  }
  return html`<div class="viewer">
    <${RunHeader} run=${run} mode="viewer" row=${row} newer=${newer} onShowNewer=${() => setWanted({ run, rev: newer })} />
    <div class="bench-grid review">
      <${ReviewPanels} wanted=${wanted} phone=${phone} idle=${row.current_rev == null ? "This run has not been analysed yet." : "Loading the results…"} />
    </div>
  </div>`;
}

export function Runs({ phone, query }) {
  const scope = query.get("scope") === "all" ? "all" : "this";
  const open = query.get("open");
  const projectFilter = query.get("project");
  return open && /^[a-z0-9][a-z0-9_-]*\/[a-z0-9][a-z0-9_-]*$/.test(open)
    ? html`<${Viewer} key=${open} run=${open} phone=${phone} />`
    : html`<${Library} phone=${phone} scope=${scope} projectFilter=${projectFilter && /^[a-z0-9][a-z0-9_-]*$/.test(projectFilter) ? projectFilter : null} />`;
}
