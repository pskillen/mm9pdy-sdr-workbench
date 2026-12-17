import htm from "htm";
import { h } from "preact";
import { rowDecodeText } from "../decode-model.js";
import { TEXT5RM_MODE, TEXTK5_MODE, eyeResult, twoLevelEyeLine } from "../two-level-model.js";
import { AnalyserCard } from "./analyser-card.js";
import { ModeCard } from "./mode-card.js";

const html = htm.bind(h);
const SPECS = { text5rm: TEXT5RM_MODE, textk5: TEXTK5_MODE };

// The text5rm or textk5 analyser's result for one key-up, in the shared mode card: the decoded message line, the eye
// line, the two eyes with their figures and the symbol histogram, then the values and the packet table on demand
// (`open`: the packet analyser the Inspector has selected starts open). A result with no eye is the same card without
// one; a failed, stale or no-sync result is the plain compact analyser card, as it was.
export function TextCard({ mode, result, run, rev, n, onRerun, open }) {
  const spec = SPECS[mode];
  if ((result.status ?? "ok") !== "ok" || result.values?.sync === false) {
    return html`<${AnalyserCard} result=${result} builtin compact open=${open} run=${run} rev=${rev} onRerun=${onRerun} />`;
  }
  const head = rowDecodeText({ decode_mode: { mode, values: result.values ?? {}, sync: result.values?.sync } });
  const eye = twoLevelEyeLine(eyeResult(result, `${mode}_`).values);
  const lines = { lines: [head, eye].filter(Boolean), ber: null, voice: null };
  return html`<${ModeCard} spec=${spec} lines=${lines} result=${result} run=${run} rev=${rev} n=${n} onRerun=${onRerun} open=${open} />`;
}
