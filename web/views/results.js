import htm from "htm";
import { h } from "preact";
import { useCallback, useEffect, useRef, useState } from "preact/hooks";
import { loadSummary } from "../results-cache.js";
import { analysisJob, selectedKeyup, shownResults } from "../state.js";
import { useCapture } from "./freerun.js";
import { Inspector } from "./inspector.js";
import { ResultsList } from "./results-list.js";

const html = htm.bind(h);
// Runs this page saw recording: their results arrive by toast. Other runs show their current revision on load.
const recordedHere = new Set();
const autoloaded = new Set();

// After Show, keep looking at the same transmission: the key-up of the new revision that overlaps the old one most
// in capture time (numbers can shift between revisions). Null when nothing overlaps.
export function matchKeyup(selection, summary) {
  let best = null;
  let bestOverlap = 0;
  for (const row of summary.keyups) {
    const overlap = Math.min(row.t1, selection.t1) - Math.max(row.t0, selection.t0);
    if (overlap > bestOverlap) {
      best = row;
      bestOverlap = overlap;
    }
  }
  return best;
}

export function Results({ phone }) {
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
  const summary = ready ? loaded.summary : null;
  const summaryRef = useRef(null);
  summaryRef.current = summary;

  // The selection follows a Show to the new revision; it never changes on its own before that.
  const chosen = selectedKeyup.value;
  useEffect(() => {
    const now = selectedKeyup.peek();
    if (!summary || !now) return;
    if (now.run !== wanted.run) {
      selectedKeyup.value = null;
    } else if (now.rev !== summary.rev) {
      const row = matchKeyup(now, summary);
      selectedKeyup.value = row ? { run: now.run, rev: summary.rev, n: row.n, t0: row.t0, t1: row.t1, open: now.open } : null;
    }
  }, [summary]);
  const selected = summary && chosen && chosen.run === wanted.run && chosen.rev === summary.rev ? chosen : null;
  const select = useCallback((n) => {
    const current = summaryRef.current;
    const row = current?.keyups.find((keyup) => keyup.n === n);
    if (!row) return;
    selectedKeyup.value = { run: shownResults.peek().run, rev: current.rev, n, t0: row.t0, t1: row.t1, open: true };
  }, []);
  const step = useCallback((delta) => {
    const keyups = summaryRef.current?.keyups ?? [];
    const at = keyups.findIndex(({ n }) => n === selectedKeyup.peek()?.n);
    const next = keyups[at + delta];
    if (next) select(next.n);
  }, [select]);
  const back = useCallback(() => {
    const now = selectedKeyup.peek();
    if (now) selectedKeyup.value = { ...now, open: false };
  }, []);
  const inspecting = Boolean(phone && selected?.open);
  const failed = wanted && loaded?.key === wanted.run && loaded.error;
  const busy = job && job.run === key && ["queued", "running"].includes(job.status);
  let idle = "No results to show yet.";
  if (busy) idle = "Analysing…";
  else if (recording?.run) idle = "Results appear when the run stops, or choose Analyse now.";
  return html`
    <section class="panel results-panel" aria-label="Results" hidden=${inspecting}>
      <h2>Results</h2>
      <div class="results-body">
        ${ready && html`<${ResultsList} summary=${summary} run=${wanted.run} selected=${selected?.n ?? null} onSelect=${select} />`}
        ${failed && html`<p class="live-muted" role="alert">Could not load these results. Try Re-analyse.</p>`}
        ${!ready && !failed && html`<p class="live-muted">${idle}</p>`}
      </div>
    </section>
    ${(!phone || inspecting) && html`<section class="panel inspector-panel" aria-label="Inspector">
      <h2>Inspector <small>one time axis · dashed = key-up</small></h2>
      <div class="inspector-body">
        ${selected
          ? html`<${Inspector} revision=${summary} run=${wanted.run} n=${selected.n} onBack=${phone ? back : null} onStep=${step} />`
          : html`<p class="live-muted">${ready ? "Choose a key-up in the list to inspect it." : "Results appear here once they are shown."}</p>`}
      </div>
    </section>`}
  `;
}
