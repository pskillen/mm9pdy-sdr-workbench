import htm from "htm";
import { h } from "preact";
import { rowDecodeText } from "../decode-model.js";
import { AnalyserCard, ResultTable } from "./analyser-card.js";

const html = htm.bind(h);

// Put the packet rows next to the decode summary. Keep scalar readings and plots in the common result body.
export function PacketCard({ result, ...props }) {
  const { name: mode, values = {}, table } = result;
  const decoded = (result.status ?? "ok") === "ok" && values.sync !== false;
  const summary = decoded && rowDecodeText({ decode_mode: { mode, values, sync: values.sync } });
  const packets = html`
    ${summary && html`<p class="eye-m17-head">${summary}</p>`}
    ${table && html`<${ResultTable} table=${table} />`}
  `;
  return html`<${AnalyserCard} ...${props} builtin compact className="packet-card"
    result=${{ ...result, table: null }} beforeValues=${packets} />`;
}
