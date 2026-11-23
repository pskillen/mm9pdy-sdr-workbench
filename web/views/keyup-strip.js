import htm from "htm";
import { Component, h } from "preact";
import { useLayoutEffect, useMemo, useRef } from "preact/hooks";
import { typedFor } from "../run-model.js";
import { liveRun, runSteps, typingKeyup } from "../state.js";

const html = htm.bind(h);

export function captureTime(seconds) {
  const centiseconds = Math.round(seconds * 100);
  const minutes = Math.floor(centiseconds / 6000);
  const remainder = (centiseconds % 6000 / 100).toFixed(2);
  return `${String(minutes).padStart(2, "0")}:${remainder.padStart(5, "0")}`;
}

// Rows are immutable once appended, so an existing row never renders again.
class KeyupRow extends Component {
  shouldComponentUpdate(next) {
    return next.row !== this.props.row || next.typed !== this.props.typed || next.typing !== this.props.typing;
  }

  render({ row: { live_id, t0, t1, marker }, typed, typing }) {
    return html`<tr data-live-id=${live_id} class=${typing ? "typing" : undefined}>
      <td>${live_id}</td><td>${captureTime(t0)}</td><td>${(t1 - t0).toFixed(2)} s</td>
      <td>${marker ?? "—"}</td><td class="keyup-state">live</td>
      <td class="keyup-typed">${typing ? html`<span class="typing-now">← typing now</span>` : typed || "—"}</td>
    </tr>`;
  }
}

export function KeyupStrip({ rows }) {
  const list = useRef(null);
  const following = useRef(true);
  const { run: answered, inputs: given } = runSteps.value;
  const inputs = answered && liveRun.value === `${answered.project}/${answered.id}` ? given : [];
  const typing = typingKeyup.value;
  const items = useMemo(() => rows.map((row) => html`<${KeyupRow} key=${row.live_id} row=${row}
    typed=${typedFor(row, inputs)} typing=${row.live_id === typing} />`), [rows, inputs, typing]);
  useLayoutEffect(() => {
    if (following.current && list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [rows.length]);

  return html`<section class="keyup-strip" aria-label="Key-ups this run">
    <h3>Key-ups this run</h3>
    ${!rows.length && html`<p class="live-muted">No completed key-ups yet.</p>`}
    <div class="keyup-scroll" ref=${list} onScroll=${({ currentTarget: node }) => {
      following.current = node.scrollHeight - node.clientHeight - node.scrollTop < 2;
    }}>
      <table hidden=${!rows.length}>
        <thead><tr><th scope="col">#</th><th scope="col">Time</th><th scope="col">Length</th>
          <th scope="col">Marker</th><th scope="col">Status</th><th scope="col">Typed</th></tr></thead>
        <tbody>${items}</tbody>
      </table>
    </div>
  </section>`;
}
