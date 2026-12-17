import htm from "htm";
import { h } from "preact";
import { useEffect, useState } from "preact/hooks";
import { loadExternal, loadPlugin } from "../results-cache.js";
import { AnalyserCard, rerunAnalyser } from "./analyser-card.js";

const html = htm.bind(h);

// The "Run" card(s): the project's own analysers of capture scope, whose one result is about the whole run and not a
// key-up, and the results of actions (a tool that wrote a results file), shown the same way with an "action" badge.
// Takes the revision summary (its `plugins` rows say which analysers are of capture scope, its `external` rows which
// actions wrote results) and the run ("project/id"); shows nothing when there are none. An action that did not run
// gets one line, because the tests that read it are not rated.
export function RunCards({ summary, run, pendingChoices }) {
  const names = Object.entries(summary.plugins ?? {}).filter(([, row]) => row.scope === "capture").map(([name]) => name).sort();
  const actions = Object.entries(summary.external ?? {}).sort(([a], [b]) => a.localeCompare(b));
  const wanted = actions.filter(([, row]) => row.status !== "did_not_run").map(([name]) => name);
  const notRun = actions.filter(([, row]) => row.status === "did_not_run").map(([name]) => name);
  const key = `${run}/${summary.rev}/${names.join(",")}/${wanted.join(",")}`;
  const [loaded, setLoaded] = useState(null);
  useEffect(() => {
    let live = true;
    setLoaded(null);
    Promise.all([
      Promise.all(names.map((name) => loadPlugin(run, summary.rev, name).then((body) => body.capture, () => null))),
      wanted.length > 0 ? loadExternal(run, summary.rev).catch(() => ({})) : Promise.resolve({}),
    ]).then(([results, external]) => live && setLoaded({
      key,
      results: results.filter(Boolean),
      actions: wanted.map((name) => external[name]).filter(Boolean),
    }));
    return () => { live = false; };
  }, [key]);
  if (names.length === 0 && actions.length === 0) return null;
  if (loaded?.key !== key || (loaded.results.length === 0 && loaded.actions.length === 0 && notRun.length === 0)) return null;
  return html`<section class="analysers run-cards" aria-label="Run analysers">
    <h3 class="run-cards-title">Run</h3>
    ${loaded.results.map((result) => html`<${AnalyserCard} key=${result.name} result=${result} run=${run} rev=${summary.rev}
      lanes=${summary.plugins[result.name]?.lanes ?? []} onRerun=${pendingChoices ? null : (name) => rerunAnalyser(run, name)} />`)}
    ${loaded.actions.map((result) => html`<${AnalyserCard} key=${"action:" + result.name} result=${result} run=${run} rev=${summary.rev} />`)}
    ${notRun.map((name) => html`<p key=${"idle:" + name} class="acard-idle muted" data-analyser=${name} data-status="did_not_run">
      <b>${name}</b> did not run, so the tests that read it are not rated.</p>`)}
  </section>`;
}
