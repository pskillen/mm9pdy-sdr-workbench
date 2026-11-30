import { batch } from "@preact/signals";
import { benchRun, resultsNotice, runSteps, selectedKeyup, shownResults, typingKeyup } from "./state.js";
import { clearLive } from "./ws.js";

// Empties the Bench: the run it followed, its results, the open key-up and the live plots. The Bench shows a run
// only while it records and until New run or a project switch; both end here.
export function clearBench() {
  batch(() => {
    benchRun.value = null;
    shownResults.value = null;
    selectedKeyup.value = null;
    resultsNotice.value = null;
    runSteps.value = { run: null, steps: [], inputs: [] };
    typingKeyup.value = null;
    clearLive();
  });
}
