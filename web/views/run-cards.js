import htm from "htm";
import { h } from "preact";
import { useEffect, useState } from "preact/hooks";
import { loadPlugin } from "../results-cache.js";
import { AnalyserCard, rerunAnalyser } from "./analyser-card.js";

const html = htm.bind(h);

// The "Run" card(s): the project's own analysers of capture scope, whose one result is about the whole run and not a
// key-up. Takes the revision summary (its `plugins` rows say which analysers are of capture scope) and the run
// ("project/id"); shows nothing when there are none.
export function RunCards({ summary, run }) {
  const names = Object.entries(summary.plugins ?? {}).filter(([, row]) => row.scope === "capture").map(([name]) => name).sort();
  const key = `${run}/${summary.rev}/${names.join(",")}`;
  const [loaded, setLoaded] = useState(null);
  useEffect(() => {
    let live = true;
    setLoaded(null);
    Promise.all(names.map((name) => loadPlugin(run, summary.rev, name).then((body) => body.capture, () => null))).then(
      (results) => live && setLoaded({ key, results: results.filter(Boolean) }),
    );
    return () => { live = false; };
  }, [key]);
  if (names.length === 0 || loaded?.key !== key || loaded.results.length === 0) return null;
  return html`<section class="analysers run-cards" aria-label="Run analysers">
    <h3 class="run-cards-title">Run</h3>
    ${loaded.results.map((result) => html`<${AnalyserCard} key=${result.name} result=${result} run=${run} rev=${summary.rev}
      lanes=${summary.plugins[result.name]?.lanes ?? []} onRerun=${(name) => rerunAnalyser(run, name)} />`)}
  </section>`;
}
