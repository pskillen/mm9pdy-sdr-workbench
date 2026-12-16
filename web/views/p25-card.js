import htm from "htm";
import { h } from "preact";
import { P25_MODE, p25Lines } from "../p25-model.js";
import { ModeCard } from "./mode-card.js";

const html = htm.bind(h);

// The p25 analyser's result for one key-up, in the shared mode card: the call, the frames, the C4FM eye and the BER,
// the Decoded voice row (the owner's decoder, decoders.p25), the two eyes and the symbol histogram.
export function P25Card({ result, run, rev, n, onRerun }) {
  const lines = p25Lines(result.values ?? {});
  return html`<${ModeCard} spec=${P25_MODE} lines=${lines} result=${result} run=${run} rev=${rev} n=${n} onRerun=${onRerun} />`;
}
