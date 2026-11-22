import htm from "htm";
import { Component, h } from "preact";
import { useLayoutEffect, useMemo, useRef } from "preact/hooks";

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
    return next.row !== this.props.row;
  }

  render({ row: { live_id, t0, t1, marker } }) {
    return html`<tr data-live-id=${live_id}>
      <td>${live_id}</td><td>${captureTime(t0)}</td><td>${(t1 - t0).toFixed(2)} s</td>
      <td>${marker ?? "—"}</td><td class="keyup-state">live</td>
    </tr>`;
  }
}

export function KeyupStrip({ rows }) {
  const list = useRef(null);
  const following = useRef(true);
  const items = useMemo(() => rows.map((row) => html`<${KeyupRow} key=${row.live_id} row=${row} />`), [rows]);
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
          <th scope="col">Marker</th><th scope="col">Status</th></tr></thead>
        <tbody>${items}</tbody>
      </table>
    </div>
  </section>`;
}
