import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { loadSummary } from "../results-cache.js";
import { analysisJob, shownResults } from "../state.js";
import { useCapture } from "./freerun.js";
import { ResultsList } from "./results-list.js";

const html = htm.bind(h);
// Runs this page saw recording: their results arrive by toast. Other runs show their current revision on load.
const recordedHere = new Set();
const autoloaded = new Set();

export function Results() {
  const { current, recording } = useCapture();
  const run = recording?.run ?? current;
  const seen = useRef(null);
  // The run is briefly unknown while the page re-reads it after Stop; keep showing the last one.
  if (run) seen.current = `${run.project}/${run.id}`;
  const key = seen.current;
  const shown = shownResults.value;
  const [loaded, setLoaded] = useState(null);
  const job = analysisJob.value;

  if (recording?.run) recordedHere.add(`${recording.run.project}/${recording.run.id}`);

  useEffect(() => {
    const rev = current?.analysis?.current_rev;
    if (!shownResults.peek() && key && rev && !recordedHere.has(key) && !autoloaded.has(key) && current.id === run.id) {
      autoloaded.add(key);
      shownResults.value = { run: key, rev };
    }
  }, [key, current]);

  const wanted = shown && shown.run === key ? shown : null;
  useEffect(() => {
    if (!wanted) {
      setLoaded(null);
      return;
    }
    let live = true;
    const [project, id] = wanted.run.split("/");
    loadSummary(project, id, wanted.rev).then(
      (summary) => live && setLoaded({ key: wanted.run, summary }),
      () => live && setLoaded({ key: wanted.run, error: true }),
    );
    return () => { live = false; };
  }, [wanted?.run, wanted?.rev]);

  const ready = wanted && loaded && loaded.key === wanted.run && loaded.summary?.rev === wanted.rev;
  const failed = wanted && loaded?.key === wanted.run && loaded.error;
  const busy = job && job.run === key && ["queued", "running"].includes(job.status);
  let idle = "No results to show yet.";
  if (busy) idle = "Analysing…";
  else if (recording?.run) idle = "Results appear when the run stops, or choose Analyse now.";
  return html`<section class="panel results-panel" aria-label="Results">
    <h2>Results</h2>
    <div class="results-body">
      ${ready && html`<${ResultsList} summary=${loaded.summary} run=${wanted.run} />`}
      ${failed && html`<p class="live-muted" role="alert">Could not load these results. Try Re-analyse.</p>`}
      ${!ready && !failed && html`<p class="live-muted">${idle}</p>`}
    </div>
  </section>`;
}
