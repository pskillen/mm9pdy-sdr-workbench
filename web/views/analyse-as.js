import htm from "htm";
import { h } from "preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { analyseAsRequest, changeChoice, choiceBatch } from "../analyse-as-model.js";
import { pendingChoiceRun } from "../state.js";

const html = htm.bind(h);

function restore(key) {
  try {
    return JSON.parse(sessionStorage.getItem(key)) ?? {};
  } catch {
    return {};
  }
}

function save(key, choices) {
  try {
    if (Object.keys(choices).length) sessionStorage.setItem(key, JSON.stringify(choices));
    else sessionStorage.removeItem(key);
    return true;
  } catch {
    return false;
  }
}

// The draft belongs to a shown revision, independently of the open key-up and phone navigation.
export function useChoices(run, rev, job, selected, pinEdit) {
  const key = rev ? `workbench.analyse-as/${run}/${rev}` : null;
  const [draft, setDraft] = useState(null);
  const sending = useRef(false);
  useLayoutEffect(() => {
    setDraft(key ? { key, choices: restore(key) } : null);
  }, [key]);
  const current = draft?.key === key ? draft : null;
  const choices = current?.choices ?? {};
  const count = Object.keys(choices).length;
  useLayoutEffect(() => {
    if (!count) return;
    pendingChoiceRun.value = run;
    return () => { pendingChoiceRun.value = null; };
  }, [run, count > 0]);

  function update(next) {
    setDraft({ key, choices: next, unsaved: !save(key, next) });
  }
  useEffect(() => {
    if (current?.status !== "queued" || job === current.previousJob || job?.run !== run) return;
    if (job.status === "error") setDraft({ ...current, status: null, error: "Analysis failed. Try again." });
    if (job.status === "done") {
      save(key, {});
      setDraft({ key, choices: {}, status: "done" });
    }
  }, [current, job, run, key]);

  async function apply() {
    if (sending.current || current.status || !count) return;
    sending.current = true;
    setDraft({ ...current, status: "sending", error: null });
    const result = await analyseAsRequest(fetch, `api/runs/${run}/keyups/analyse-as`, choiceBatch(rev, choices));
    sending.current = false;
    if (!result.error && selected) pinEdit(selected, rev, run);
    setDraft((now) => now?.key !== key ? now : result.error
      ? { ...current, error: result.error }
      : { ...current, status: "queued", previousJob: job, error: null });
  }
  return {
    choices, count, status: current?.status, error: current?.error, unsaved: current?.unsaved,
    choose: (row, analyser) => update(changeChoice(choices, row, analyser)),
    discard: () => update({}), apply,
  };
}

export function ChoiceBar({ draft, disabled }) {
  const { count, status, error, unsaved, discard, apply } = draft;
  if (!count && !status) return null;
  return html`<div class="choice-bar" role="group" aria-label="Pending analyser choices">
    ${status
      ? html`<span role="status">${status === "sending" ? "Submitting changes…" : status === "queued"
        ? "Analysis queued. Press Show when results are ready." : "Analysis finished. Press Show to see your changes."}</span>`
      : html`<strong aria-live="polite">${count} ${count === 1 ? "change" : "changes"}</strong>
        <button type="button" class="primary" disabled=${disabled} onClick=${apply}>Re-analyse</button>
        <button type="button" onClick=${discard}>Discard</button>
        ${unsaved && html`<span role="alert">Leaving this page will lose your changes.</span>`}
        ${error && html`<span role="alert">${error}</span>`}`}
  </div>`;
}
