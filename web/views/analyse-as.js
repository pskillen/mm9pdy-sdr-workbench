import htm from "htm";
import { h } from "preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { analyseAsRequest, changeChoice, choiceBatch } from "../analyse-as-model.js";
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

function save(key, choices, queued = false) {
  try {
    if (Object.keys(choices).length) sessionStorage.setItem(key, JSON.stringify({ choices, status: queued ? "queued" : null }));
    else sessionStorage.removeItem(key);
    return true;
  } catch {
    return false;
  }
}

// The draft belongs to a shown revision, independently of the open key-up and phone navigation.
export function useChoices(run, rev, job, selected, pinEdit) {
  const key = rev ? `workbench.analyse-as/${run}/${rev}` : null;
  const path = `api/runs/${run}/keyups/analyse-as`;
  const [draft, setDraft] = useState(null);
  const sending = useRef(false);
  useLayoutEffect(() => {
    setDraft(key ? { key, ...restore(key) } : null);
  }, [key]);
  const current = draft?.key === key ? draft : null;
  const choices = current?.choices ?? {};
  const count = Object.keys(choices).length;
  useLayoutEffect(() => {
    if (!count) return;
    pendingChoiceRun.value = { run, submitting: Boolean(current.status) };
    return () => { pendingChoiceRun.value = null; };
  }, [run, count > 0, current?.status]);

  function update(next) {
    setDraft({ key, choices: next, unsaved: !save(key, next) });
  }
  // The socket only knows the lane's latest job. Confirm publication for this run, even if a
  // different job displaced its completion message or the tab reloaded while it was queued.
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
        const summary = await loadSummary(project, id, data.rev).catch(() => null);
        if (cancelled) return;
        const saved = new Map(summary?.keyups.map((row) => [row.n, row.analyse_as?.analyser ?? null]));
        if (Object.entries(choices).every(([n, mode]) => saved.get(Number(n)) === mode)) {
          save(key, {});
          setDraft({ key, choices: {}, status: "done" });
          return;
        }
        error = "Results changed. Show the latest results and try again.";
      }
      setDraft({ key, choices, error, unsaved: !save(key, choices) });
    }
    timer = setTimeout(check, terminal ? 0 : 2000);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [current, terminal, key]);

  async function apply() {
    if (sending.current || current.status || !count) return;
    sending.current = true;
    setDraft({ ...current, status: "sending", error: null });
    save(key, choices, true);
    const result = await analyseAsRequest(fetch, path, choiceBatch(rev, choices));
    sending.current = false;
    if (result.error) save(key, choices);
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
        ? "Analysis queued. Press Show when results are ready." : "Analysis finished. Press Show or open the run from Runs."}</span>`
      : html`<strong aria-live="polite">${count} ${count === 1 ? "change" : "changes"}</strong>
        <button type="button" class="primary" disabled=${disabled} onClick=${apply}>Re-analyse</button>
        <button type="button" onClick=${discard}>Discard</button>
        ${unsaved && html`<span role="alert">Leaving this page will lose your changes.</span>`}
        ${error && html`<span role="alert">${error}</span>`}`}
  </div>`;
}
