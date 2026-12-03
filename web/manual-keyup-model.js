// The bounds are capture seconds. The server validates the recorder segment and snaps to its window grid.
export function spanFields(span) {
  return span ? { start: String(span.t0), end: String(span.t1) } : { start: "", end: "" };
}

export function readSpan({ start, end }) {
  if (!start.trim() || !end.trim()) return null;
  const t0 = Number(start), t1 = Number(end);
  return Number.isFinite(t0) && Number.isFinite(t1) && t1 > t0 ? { t0, t1 } : null;
}

export function replacedDetections(revision, span) {
  if (!span) return 0;
  const overlaps = ({ t0, t1 }) => span.t0 < t1 && t0 < span.t1;
  return revision.keyups.filter((row) => !row.manual && overlaps(row)).length
    + (revision.suppressed_keyups ?? []).filter(overlaps).length;
}

function manualError(status, data) {
  if (status === 409) {
    if (data.reason === "busy") return "An analysis is already running. Wait for it to finish.";
    if (data.reason === "stale") return "Results changed. Show the latest results and try again.";
    if (data.reason === "unfinished") return "Wait for the recording and analysis to finish before editing key-ups.";
    return "Results are not ready. Show the latest results and try again.";
  }
  if (status === 422 && typeof data.error === "string") return data.error;
  return "Could not save the key-up change. Try again.";
}

export async function manualRequest(fetcher, run, rev, manual, span) {
  const path = `api/runs/${run}/manual-keyups${manual ? "/" + encodeURIComponent(manual) : ""}`;
  const method = !manual ? "POST" : span ? "PUT" : "DELETE";
  try {
    const response = await fetcher(path, {
      method, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ base_rev: rev, ...span }),
    });
    const data = await response.json().catch(() => ({}));
    return response.status === 202 ? { manual: data.manual ?? null } : { error: manualError(response.status, data) };
  } catch {
    return { error: manualError(0, {}) };
  }
}
