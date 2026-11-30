import htm from "htm";
import { h } from "preact";
import { useEffect, useState } from "preact/hooks";
import { clearBench } from "../bench.js";
import { fetchRuns, send } from "../library.js";
import { analysisJob, conn, libraryNotice, resultsNotice, serverState } from "../state.js";
import { switchProject } from "./project-chip.js";
import { Progress } from "./runs.js";

const html = htm.bind(h);

function clock(started) {
  const date = new Date(started);
  return Number.isNaN(date.getTime()) ? null : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
}

function day(started) {
  const date = new Date(started);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

// `project › kind › label`. Without a label the start time takes the label's place, and for a free run it joins the
// kind: "Scratch bench › Free run · 03:34".
export function RunName({ row }) {
  const time = clock(row.started);
  const guided = row.kind === "timeline" || Boolean(row.timeline);
  const kind = guided ? row.timeline?.name || "Guided run" : "Free run";
  return html`<span class="run-name">
    <span class="run-name-project">${row.project_name || row.project}</span>
    <span class="run-name-sep" aria-hidden="true">›</span>
    ${row.label
      ? html`<span>${kind}</span><span class="run-name-sep" aria-hidden="true">›</span><strong>${row.label}</strong>`
      : guided
        ? html`<span>${kind}</span>${time && html`<span class="run-name-sep" aria-hidden="true">›</span><strong>${time}</strong>`}`
        : html`<strong>${kind}${time && ` · ${time}`}</strong>`}
  </span>`;
}

// The library row of one run, kept fresh while the page is open (the same triggers as the Runs viewer).
export function useRunRow(run) {
  const [row, setRow] = useState(undefined);
  const job = analysisJob.value;
  const refresh = `${libraryNotice.value?.seq}/${resultsNotice.value?.seq}/${conn.value}/${job?.run === run ? job.status : ""}`;
  useEffect(() => {
    if (!run) {
      setRow(undefined);
      return;
    }
    const [project, id] = run.split("/");
    const request = new AbortController();
    fetchRuns({ project, q: id, signal: request.signal }).then(
      (found) => setRow(found.find((item) => item.id === id) ?? null),
      () => { if (!request.signal.aborted) setRow(null); },
    );
    return () => request.abort();
  }, [run, refresh]);
  return row;
}

// Names the run on screen and holds what acts on it. Mode "bench" is the Bench's own run (Re-analyse, New run);
// mode "viewer" is a run opened from Runs, framed in amber when it belongs to another project.
export function RunHeader({ run, mode, row: given, newer, onShowNewer }) {
  const fetched = useRunRow(given ? null : run);
  const row = given ?? fetched;
  const connected = conn.value === "open";
  const job = analysisJob.value;
  const recording = serverState.value.recording?.value;
  const selected = serverState.value.project?.value.id;
  if (!row) return null;
  const recordingNow = ["starting", "recording", "stopping"].includes(recording?.state);
  const thisRecords = row.state === "recording" || (recordingNow && recording?.run && `${recording.run.project}/${recording.run.id}` === run);
  const busy = Boolean(job && job.run === run && ["queued", "running"].includes(job.status));
  const foreign = mode === "viewer" && row.project !== selected;
  const analysed = row.current_rev != null;
  const reanalyse = () => send("POST", `/api/runs/${run}/analyse`, {});
  const label = !analysed ? "Analyse" : foreign ? "Re-analyse this run" : "Re-analyse";
  return html`<section class=${"run-header" + (foreign ? " foreign" : "")} aria-label="This run" role="region">
    <div class="run-header-title">
      ${mode === "viewer" && html`<a class="button-link" href="#/runs">← All runs</a>`}
      ${mode === "viewer" && html`<span class="run-header-lead">${foreign ? "Viewing a run from another project" : "Viewing run"}, not live</span>`}
      <${RunName} row=${row} />
    </div>
    <div class="run-header-meta">
      <span>${day(row.started)}</span>
      <span>${analysed ? `rev ${row.current_rev}` : "not analysed"}</span>
      ${analysed && row.provisional && html`<span class="run-badge">provisional</span>`}
      <${Progress} run=${run} />
    </div>
    <div class="run-header-actions">
      ${newer && html`<span class="viewer-newer">Newer results (rev ${newer}) are ready.
        <button type="button" class="primary" onClick=${onShowNewer}>Show</button></span>`}
      <button type="button" disabled=${!connected || thisRecords || busy || !(row.bytes > 0)}
        onClick=${reanalyse}>${label}</button>
      ${mode === "bench" && html`<button type="button" class="primary" onClick=${clearBench}>New run</button>`}
      ${foreign && html`<button type="button" class="primary" disabled=${recordingNow}
        title=${recordingNow ? "Stop the current run first" : undefined}
        onClick=${() => switchProject(row.project)}>Switch to ${row.project_name || row.project}</button>`}
    </div>
  </section>`;
}
