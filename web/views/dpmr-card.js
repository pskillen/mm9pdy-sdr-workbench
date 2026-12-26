import htm from "htm";
import { h } from "preact";
import { DPMR_MODE, dpmrLines } from "../dpmr-model.js";
import { ModeCard } from "./mode-card.js";

const html = htm.bind(h);

// The dpmr analyser's result for one key-up, in the shared mode card: the colour code and IDs, the frames, the eye, the
// standard filter's errors beside plain RRC's and the BER, the Decoded voice row (the owner's decoder, decoders.dpmr), the two eyes and
// the symbol histogram.
export function DpmrCard({ result, run, rev, n, onRerun }) {
  const lines = dpmrLines(result.values ?? {});
  return html`<${ModeCard} spec=${DPMR_MODE} lines=${lines} result=${result} run=${run} rev=${rev} n=${n} onRerun=${onRerun} />`;
}
