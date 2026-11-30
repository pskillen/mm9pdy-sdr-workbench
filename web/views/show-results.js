import { resultsOffer } from "../run-model.js";
import { analysisJob, resultsNotice, shownResults } from "../state.js";
import { useCapture } from "./freerun.js";

// What the Bench's run offers on its card once it has stopped: wait for the analysis, Show the new revision, or
// (when Results already has it) say so. `show` is what the Show button of the "Results updated" line does.
export function useShowResults() {
  const { benchKey } = useCapture();
  const offer = resultsOffer({ job: analysisJob.value, notice: resultsNotice.value, shown: shownResults.value, key: benchKey });
  function show(phone = false) {
    const rev = offer.rev ?? resultsNotice.value?.rev;
    shownResults.value = { run: benchKey, rev };
    resultsNotice.value = null;
    if (phone) location.hash = "#/results";
  }
  return { ...offer, show };
}
