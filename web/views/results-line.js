import htm from "htm";
import { h } from "preact";
import { pendingChoiceRun, resultsNotice, shownResults } from "../state.js";
import { useCapture } from "./freerun.js";

const html = htm.bind(h);

export function ResultsBand({ title, older, draft, onShow, onDismiss }) {
  return html`<div class=${onDismiss ? "results-line" : "results-line viewer-newer"} role="status">
    <div class="results-line-copy">
      <strong>${title}</strong>
      ${older && html`<span>The figures on screen are from the older analysis.</span>`}
      ${draft && !draft.submitting && html`<span>Discard pending choices before showing newer results.</span>`}
    </div>
    <div class="results-line-actions">
      <button type="button" class="primary" disabled=${Boolean(draft)} onClick=${onShow}>Show</button>
      ${onDismiss && html`<button type="button" aria-label="Dismiss" onClick=${onDismiss}>✕</button>`}
    </div>
  </div>`;
}

// Announces a new analysis revision of the run on screen, as a line at the top of the Bench (not floating over it).
// Nothing else on the page changes until Show is pressed.
export function ResultsLine() {
  const { bench, recording } = useCapture();
  const notice = resultsNotice.value;
  const run = recording?.run ?? bench;
  const shown = shownResults.value;
  if (!notice || !run || notice.run !== `${run.project}/${run.id}`) return null;
  if (shown?.run === notice.run && shown.rev === notice.rev) return null;
  const draft = pendingChoiceRun.value?.run === notice.run ? pendingChoiceRun.value : null;
  const title = `Results updated (rev ${notice.rev})${notice.provisional ? " · provisional" : ""}`;
  return html`<${ResultsBand} title=${title} older=${shown?.run === notice.run} draft=${draft}
    onShow=${() => {
      shownResults.value = { run: notice.run, rev: notice.rev };
      resultsNotice.value = null;
    }}
    onDismiss=${() => { resultsNotice.value = null; }} />`;
}
