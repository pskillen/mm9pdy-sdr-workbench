import htm from "htm";
import { h } from "preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { analyseAsRequest, changeChoice, choiceBatch, choicesPublished } from "../analyse-as-model.js";
import { changeMark, newId, previewKey, reviewBody, reviewItems, withEntry } from "../review-model.js";
import { send } from "../library.js";
import { loadSummary } from "../results-cache.js";
import { pendingChoiceRun } from "../state.js";

const html = htm.bind(h);

function restore(key) {
  try {
    return JSON.parse(sessionStorage.getItem(key)) ?? {};
  } catch {
    return {};
  }
}

function save(key, edits, queued = false) {
  try {
    if (edits) sessionStorage.setItem(key, JSON.stringify({ edits, status: queued ? "queued" : null }));
    else sessionStorage.removeItem(key);
    return true;
  } catch {
    return false;
  }
}

export function useChoices(run, base, job, selected, pinEdit) {
  const rev = base?.rev;
  const key = rev ? `workbench.analyse-as/${run}/${rev}` : null;
  const path = `api/runs/${run}/keyups/analyse-as`;
  const [draft, setDraft] = useState(null);
  const sending = useRef(false);
  useLayoutEffect(() => {
    const saved = key && restore(key);
    // Also accept choices staged by the previous version in this tab.
    setDraft(key ? { key, edits: saved.edits ?? { choices: saved.choices ?? {}, id: newId() }, status: saved.status } : null);
  }, [key]);
  const current = draft?.key === key ? draft : null;
  const edits = current?.edits ?? {};
  const choices = edits.choices ?? {};
  const items = reviewItems(edits, base);
  const count = items.length;
  const mixed = count > Object.keys(choices).length;
  useLayoutEffect(() => {
    if (!count) return;
    pendingChoiceRun.value = { run, submitting: Boolean(current.status) };
    return () => { pendingChoiceRun.value = null; };
  }, [run, count > 0, current?.status]);

  function update(patch) {
    if (!current || current.status) return;
    const next = { ...edits, ...patch, id: newId() };
    setDraft({ key, edits: next, unsaved: !save(key, reviewItems(next, base).length ? next : null) });
  }
  function mark(id, span) {
    update(changeMark(edits, base, id ?? newId(), span));
  }
  function previewMode(row, analyser) {
    if (row.manual) {
      const saved = base.keyups.find((item) => item.manual === row.manual);
      if (saved) update({ choices: changeChoice(choices, saved, analyser) });
      else update({ marks: withEntry(edits.marks, row.manual, { ...edits.marks[row.manual], analyser }) });
      return;
    }
    const { span, t0 } = row;
    update({ detected: withEntry(edits.detected, previewKey(row), { span, t0, analyser }) });
  }

  // A queued draft can outlive the socket or tab reload. A geometry-changing job publishes
  // its receipt with the revision pointer, since row numbers can no longer confirm success.
  const terminal = job && job !== current?.previousJob && job.run === run && ["done", "error"].includes(job.status);
  useEffect(() => {
    if (current?.status !== "queued") return;
    let cancelled = false;
    let timer;
    async function check() {
      const { data } = await analyseAsRequest(fetch, path);
      if (cancelled) return;
      if (data?.busy) {
        timer = setTimeout(check, 2000);
        return;
      }
      let error = "Could not confirm the changes. Check the latest results before trying again.";
      if (data?.rev === rev) error = "Analysis failed. Try again.";
      if (data?.rev > rev) {
        const [project, id] = run.split("/");
        const summary = mixed ? null : await loadSummary(project, id, data.rev).catch(() => null);
        if (cancelled) return;
        if (mixed ? data.draft_id === edits.id : choicesPublished(base, summary, choices)) {
          save(key, null);
          setDraft({ key, edits: {}, status: "done" });
          return;
        }
        error = "Results changed. Show the latest results and try again.";
      }
      setDraft({ key, edits, error, unsaved: !save(key, edits) });
    }
    timer = setTimeout(check, terminal ? 0 : 2000);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [current, terminal, key]);

  async function apply() {
    if (sending.current || current.status || !count) return;
    sending.current = true;
    setDraft({ ...current, status: "sending", error: null });
    save(key, edits, true);
    const result = mixed
      ? await send("PUT", `api/runs/${run}/keyups/edits`, reviewBody(rev, edits))
      : await analyseAsRequest(fetch, path, choiceBatch(rev, choices));
    sending.current = false;
    if (result.error) save(key, edits);
    if (!result.error) {
      const last = Object.values(edits.marks ?? {}).at(-1);
      if (last) pinEdit({ manual: last.id, removed: last.remove }, rev, run);
      else if (selected && !mixed) pinEdit(selected, rev, run);
    }
    setDraft((now) => now?.key !== key ? now : result.error
      ? { ...current, error: result.error }
      : { ...current, status: "queued", previousJob: job, error: null });
  }
  return {
    choices, edits, mixed, mark, previewMode, update, count, items, status: current?.status, error: current?.error, unsaved: current?.unsaved,
    choose: (row, analyser) => update({ choices: changeChoice(choices, row, analyser) }),
    discard: () => update({ choices: {}, marks: {}, detected: {}, detector: null }), apply,
  };
}

export function ChoiceBar({ draft, disabled }) {
  const { count, status, error, unsaved, discard, apply } = draft;
  const [review, setReview] = useState(false);
  if (!count && !status) return null;
  return html`<div class="choice-bar" role="group" aria-label="Pending analyser choices">
    ${status
      ? html`<span role="status">${status === "sending" ? "Submitting changes…" : status === "queued"
        ? "Analysis queued. Press Show when results are ready." : "Analysis finished. Press Show or open the run from Runs."}</span>`
      : html`<strong aria-live="polite">${count} ${count === 1 ? "change" : "changes"}</strong>
        <button type="button" class="primary" disabled=${disabled} onClick=${apply}>Re-analyse</button>
        <button type="button" aria-expanded=${review} onClick=${() => setReview(!review)}>Review</button>
        <button type="button" onClick=${discard}>Discard</button>
        ${review && html`<ul class="edit-list">${draft.items.map(({ label, undo }) => html`<li>${label}
          <button type="button" onClick=${() => draft.update(undo)}>Undo</button></li>`)}</ul>`}
        ${unsaved && html`<span role="alert">Leaving this page will lose your changes.</span>`}
        ${error && html`<span role="alert">${error}</span>`}`}
  </div>`;
}
