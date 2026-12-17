import htm from "htm";
import { h } from "preact";
import { NXDN_MODE, nxdnLines } from "../nxdn-model.js";
import { ModeCard } from "./mode-card.js";

const html = htm.bind(h);

// The nxdn analyser's result for one key-up, in the shared mode card: the call, the frames, the eye and the BER, the
// Decoded voice row (the owner's decoder, decoders.nxdn), the two eyes and the symbol histogram.
export function NxdnCard({ result, run, rev, n, onRerun }) {
  const lines = nxdnLines(result.values ?? {}, result.notes);
  return html`<${ModeCard} spec=${NXDN_MODE} lines=${lines} result=${result} run=${run} rev=${rev} n=${n} onRerun=${onRerun} />`;
}
