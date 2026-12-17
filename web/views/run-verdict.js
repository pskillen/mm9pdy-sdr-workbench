import htm from "htm";
import { h } from "preact";
import { useEffect, useState } from "preact/hooks";
import { compareHash } from "../compare-model.js";
import { send } from "../library.js";
import { clippedSummary, countsText } from "../verdict-model.js";
import { deviceLabel } from "../ws.js";
import { ExportMenu } from "./results-list.js";
import { RunVotes, VerdictChip } from "./verdicts.js";

const html = htm.bind(h);

function when(iso) {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function Override({ initial, onSave, onCancel }) {
  const [status, setStatus] = useState(initial?.status ?? "pass");
  const [note, setNote] = useState(initial?.note ?? "");
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  const save = async (event) => {
    event.preventDefault();
    setWorking(true);
    const failure = await onSave({ status, note });
    if (failure) {
      setError(failure);
      setWorking(false);
    }
  };
  return html`<form class="rv-form" onSubmit=${save}>
    <label>Your verdict
      <select value=${status} onChange=${(event) => setStatus(event.target.value)}>
        <option value="pass">pass</option><option value="warn">warn</option><option value="fail">fail</option>
      </select>
    </label>
    <label class="rv-note-field">Why
      <textarea rows="2" maxlength="2000" required value=${note} placeholder="For example: antenna was unplugged for this run"
        onInput=${(event) => setNote(event.target.value)}></textarea>
    </label>
    <div class="rv-form-actions">
      <button type="submit" class="primary" disabled=${working || !note.trim()}>Set verdict</button>
      <button type="button" onClick=${onCancel}>Cancel</button>
      ${error && html`<span class="field-error" role="alert">${error}</span>`}
    </div>
  </form>`;
}

// The run's verdict, at the top of the review's left column: the computed one (the worst key-up verdict or run-scope
// vote, with its source), your own override beside it when you set one ("set by you"), the counts behind it, and
// Override, Clear, Compare and Export. Takes the revision summary and the run ("project/id"); the override is kept
// on the server and shown from the response, so nothing here follows a live signal. `onSelect(n)` picks a key-up.
export function RunVerdict({ summary, run, tests, onSelect, pendingChoices }) {
  const rev = summary.rev;
  const [state, setState] = useState(null);
  const [editing, setEditing] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => {
    let live = true;
    setState(null);
    setEditing(false);
    setMessage("");
    fetch(`api/runs/${run}/verdict`, { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).then(
      (stored) => live && setState({ stored }),
      () => live && setState({ stored: null }),
    );
    return () => { live = false; };
  }, [run, rev]);
  if (!tests?.run || !state) return null;
  const { computed, counts, errors } = tests.run;
  const stored = state.stored ?? {};
  const aborted = stored.aborted ?? null;
  const shown = aborted ? { status: "aborted", source: "run", reason: aborted, keyup: null } : computed;
  const override = stored.override ?? null;
  const effective = override?.status ?? shown.status;
  const worst = shown.keyup ?? summary.keyups[0]?.n ?? null;
  const clipped = clippedSummary(summary.keyups.filter((row) => !tests.keyups?.[String(row.n)]?.superseded));

  const apply = async (promise) => {
    const result = await promise;
    if (result.ok) setState({ stored: result.data });
    return result.ok ? null : result.error;
  };
  const save = async (body) => {
    const failure = await apply(send("POST", `api/runs/${run}/verdict`, { ...body, device: deviceLabel() }));
    if (!failure) setEditing(false);
    return failure;
  };
  const clear = () => apply(send("DELETE", `api/runs/${run}/verdict`)).then((failure) => setMessage(failure ?? ""));
  const retest = async () => {
    const result = await send("POST", `api/runs/${run}/retest`);
    setMessage(result.ok ? "Tests queued. A \"Results updated\" notice appears when they are done." : result.error);
  };
  return html`<section class=${`run-verdict run-verdict-${effective}`} aria-label="Run verdict" data-verdict=${effective} data-set-by-you=${Boolean(override)}>
    <div class="rv-main">
      <h3 class="rv-title">Run verdict</h3>
      <${VerdictChip} status=${effective} className="verdict-large" />
      ${override
        ? html`<span class="badge rv-you" title=${`Set ${when(override.at)}${override.device ? " from the " + override.device : ""}`}>set by you</span>
          <span class="rv-computed">computed: <${VerdictChip} status=${shown.status} /></span>`
        : html`<span class="muted rv-computed">computed</span>`}
    </div>
    ${override && html`<p class="rv-override">“${override.note}”
      <span class="muted"> ${when(override.at)}${override.device ? ` · ${override.device}` : ""}</span></p>`}
    <p class="rv-reason" data-computed=${shown.status}>
      ${shown.status === "aborted"
        ? html`aborted: ${shown.reason}`
        : shown.source
          ? html`${shown.status}: <b>${shown.source}</b>: ${shown.reason}${shown.keyup != null && html` (key-up <button type="button" class="link-button vote-ref" data-ref=${shown.keyup}
            onClick=${() => onSelect?.(shown.keyup)}>${shown.keyup}</button>)`}`
          : html`${shown.status}: ${shown.reason}`}
    </p>
    <${RunVotes} votes=${tests.run.votes} onSelect=${onSelect} />
    <p class="rv-counts" aria-label="Counts">${countsText(counts, errors)}</p>
    ${clipped && html`<p class="rv-clipped" aria-label="Clipping"><span class="badge badge-clip" title="More than 1 % of a key-up's samples clipped: lower the gain">${clipped}</span></p>`}
    ${editing && html`<${Override} initial=${override} onSave=${save} onCancel=${() => setEditing(false)} />`}
    <div class="rv-actions">
      ${!editing && html`<button type="button" onClick=${() => setEditing(true)}>${override ? "Change verdict…" : "Override…"}</button>`}
      ${override && !editing && html`<button type="button" onClick=${clear}>Clear override</button>`}
      <button type="button" disabled=${pendingChoices} onClick=${retest} title="Run the tests again on these results (after editing a test)">Test again</button>
      ${worst != null && html`<a class="button-link" href=${compareHash({ run, rev, n: worst }, null)} title="Put a key-up in A, then pick another to compare it with">Compare…</a>`}
      <${ExportMenu} run=${run} provisional=${summary.provisional} />
    </div>
    ${message && html`<p class="rv-message" role="status">${message}</p>`}
  </section>`;
}
