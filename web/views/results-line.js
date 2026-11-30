import htm from "htm";
import { h } from "preact";
import { resultsNotice, shownResults } from "../state.js";
import { useCapture } from "./freerun.js";

const html = htm.bind(h);

// Announces a new analysis revision of the run on screen, as a line at the top of the Bench (not floating over it).
// Nothing else on the page changes until Show is pressed.
export function ResultsLine() {
  const { bench, recording } = useCapture();
  const notice = resultsNotice.value;
  const run = recording?.run ?? bench;
  const shown = shownResults.value;
  if (!notice || !run || notice.run !== `${run.project}/${run.id}`) return null;
  if (shown?.run === notice.run && shown.rev === notice.rev) return null;
  return html`<div class="results-line" role="status">
    <span>Results updated (rev ${notice.rev})${notice.provisional ? " · provisional" : ""}:</span>
    <button type="button" class="primary" onClick=${() => {
      shownResults.value = { run: notice.run, rev: notice.rev };
      resultsNotice.value = null;
    }}>Show</button>
    <button type="button" aria-label="Dismiss" onClick=${() => { resultsNotice.value = null; }}>✕</button>
  </div>`;
}
