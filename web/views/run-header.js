import { RunDetails } from "./run-details.js";
import { formatFrequency, formatLength } from "../format.js";
import htm from "htm";
import { h } from "preact";
import { useEffect, useState } from "preact/hooks";
import { clearBench } from "../bench.js";
import { fetchRuns, send } from "../library.js";
import { nameParts } from "../run-name.js";
import { analysisJob, conn, libraryNotice, pendingChoiceRun, resultsNotice, serverState } from "../state.js";
import { switchProject } from "./project-chip.js";
import { useCapture } from "./freerun.js";
import { ResultsBand } from "./results-line.js";
import { Progress } from "./runs.js";

const html = htm.bind(h);

function day(started) {
  const date = new Date(started);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

// `project › kind › label`. Without a label the start time takes the label's place, and for a free run it joins the
// kind: "Scratch bench › Free run · 03:34".
export function RunName({ row }) {
  const { project, kind, label, time, guided } = nameParts(row);
  return html`<span class="run-name">
    <span class="run-name-project">${project}</span>
    <span class="run-name-sep" aria-hidden="true">›</span>
    ${label
      ? html`<span>${kind}</span><span class="run-name-sep" aria-hidden="true">›</span><strong>${label}</strong>`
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
  const [details, setDetails] = useState(null);
  const fetched = useRunRow(given ? null : run);
  const { bench } = useCapture();
  const project = serverState.value.project?.value;
  // Until the library row of this run arrives (just after Stop) the header names the run from what the recorder
  // told the page, so it does not blink in and shift the Bench. A row of another run is never shown.
  const own = fetched && `${fetched.project}/${fetched.id}` === run ? fetched : null;
  const provisional = mode === "bench" && bench && `${bench.project}/${bench.id}` === run
    ? { project: bench.project, project_name: project?.id === bench.project ? project.name : "", kind: bench.kind,
      timeline: bench.timeline, label: bench.label, started: bench.started, current_rev: null, bytes: 0 }
    : null;
  const row = given ?? own ?? provisional;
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
  const draft = pendingChoiceRun.value?.run === run ? pendingChoiceRun.value : null;
  const reanalyse = () => send("POST", `api/runs/${run}/analyse`, {});
  const label = !analysed ? "Analyse" : foreign ? "Re-analyse this run" : "Re-analyse";
  return html`<section class=${"run-header" + (foreign ? " foreign" : "")} aria-label="This run" role="region">
    <div class="run-header-title">
      ${mode === "viewer" && html`<a class="button-link" href=${foreign ? "#/runs?scope=all" : "#/runs"}>← All runs</a>`}
      ${mode === "viewer" && html`<span class="run-header-lead">${foreign ? "Viewing a run from another project" : "Viewing run"}, not live</span>`}
      <${RunName} row=${row} />
    </div>
    <div class="run-header-meta">
      <span>${day(row.started)}</span>
      ${row.frequency_hz && html`<span>${formatFrequency(row.frequency_hz)}</span>`}
      ${row.seconds != null && html`<span>${formatLength(row.seconds)}</span>`}
      ${row.keyups != null && html`<span>${row.keyups} ${row.keyups === 1 ? "key-up" : "key-ups"}</span>`}
      <span>${analysed ? `rev ${row.current_rev}` : "not analysed"}</span>
      ${analysed && row.provisional && html`<span class="run-badge">provisional</span>`}
      <${Progress} run=${run} />
    </div>
    <div class="run-header-actions">
      <button type="button" disabled=${!given && !own} onClick=${() => setDetails(run)}>Run details</button>
      ${details === run && html`<${RunDetails} key=${run} row=${row} run=${run} onClose=${() => setDetails(null)} />`}
      ${!draft && html`<button type="button" disabled=${!connected || thisRecords || busy || !(row.bytes > 0)}
        onClick=${reanalyse}>${label}</button>`}
      ${row.bytes > 0 && html`<a class="button-link" href=${`#/waterfall?run=${run}${analysed ? `&rev=${row.current_rev}` : ""}`}
        title="The whole capture as a waterfall">Waterfall</a>`}
      ${mode === "bench" && html`<button type="button" class="primary" onClick=${clearBench}>New run</button>`}
      ${foreign && html`<button type="button" class="primary" disabled=${recordingNow}
        title=${recordingNow ? "Stop the current run first" : undefined}
        onClick=${() => switchProject(row.project)}>Switch to ${row.project_name || row.project}</button>`}
    </div>
    ${newer && html`<${ResultsBand} title=${`Newer results (rev ${newer}) are ready.`} older=${true}
      draft=${draft} onShow=${onShowNewer} />`}
  </section>`;
}
