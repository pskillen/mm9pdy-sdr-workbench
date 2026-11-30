import htm from "htm";
import { h } from "preact";
import { useEffect, useState } from "preact/hooks";
import { friendlyWhen } from "../format.js";
import { fetchRuns } from "../library.js";
import { conn, libraryNotice, serverState } from "../state.js";
import { useCapture } from "./freerun.js";
import { VerdictChip } from "./verdicts.js";

const html = htm.bind(h);

// Where the project's newest run is, for an idle Bench that shows no run: the Bench never opens it by itself.
export function LastRun({ project }) {
  const { active, benchKey } = useCapture();
  const [row, setRow] = useState(null);
  const connected = conn.value === "open";
  const state = serverState.value.recording?.value.state ?? "idle";
  const refresh = `${libraryNotice.value?.seq}/${state}`;
  useEffect(() => {
    if (!connected || !project) return;
    const request = new AbortController();
    fetchRuns({ project, signal: request.signal }).then(
      (rows) => setRow(rows[0] ?? null),
      () => {},
    );
    return () => request.abort();
  }, [connected, project, refresh]);
  if (active || !row || row.project !== project || `${row.project}/${row.id}` === benchKey) return null;
  return html`<p class="last-run">Last run here: <b>${friendlyWhen(row.started)}</b>
    ${row.keyups != null && html` · ${row.keyups} ${row.keyups === 1 ? "key-up" : "key-ups"}`}
    ${row.verdict && html` · <${VerdictChip} status=${row.verdict.status} />`}
    ${" · "}${row.current_rev == null
      ? html`<span class="live-muted">not analysed</span>`
      : html`<a href=${`#/runs?open=${row.project}/${row.id}`}>Open results</a>`}</p>`;
}
