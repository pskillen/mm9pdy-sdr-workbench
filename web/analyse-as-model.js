// API errors are deliberately translated to short, actionable messages near the selector.
export function analyseAsError(status, reason = "") {
  if (status === 409) {
    if (reason === "busy") return "An analysis is already running. Wait for it to finish.";
    if (reason === "stale") return "Results changed. Show the latest results and try again.";
    if (reason === "unfinished") return "Wait for the analysis to finish before choosing a mode.";
    return "Results are not ready. Show the latest results and try again.";
  }
  if (status === 422) return "That analyser is not available for this key-up.";
  return "Could not change the analyser. Try again.";
}

// An Analyse-as edit preserves the server's key-up identity, not time overlap.
export function matchEditedKeyup(selection, summary) {
  return selection.manual
    ? summary.keyups.find((row) => row.manual === selection.manual) ?? null
    : summary.keyups.find((row) => !row.manual && row.n === selection.n) ?? null;
}

export async function analyseAsRequest(fetcher, path, body) {
  try {
    const response = await fetcher(path, body === undefined ? { cache: "no-store" } : {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({}));
    return response.ok ? { data } : { error: analyseAsError(response.status, data.reason) };
  } catch {
    return { error: body === undefined ? "Could not load analysers. Try again." : "Could not change the analyser. Try again." };
  }
}

export function editBlocked(recording, job, run) {
  const active = recording?.run;
  const recordingThis = ["starting", "recording", "stopping"].includes(recording?.state)
    && active && `${active.project}/${active.id}` === run;
  return Boolean(recordingThis || (job && ["queued", "running"].includes(job.status)));
}

// Missing means unchanged. A present null explicitly restores Automatic.
export function changeChoice(choices, row, analyser) {
  const next = { ...choices };
  if (analyser === (row.analyse_as?.analyser ?? null)) delete next[row.n];
  else next[row.n] = analyser;
  return next;
}

export function choiceBatch(rev, choices) {
  return { base_rev: rev, changes: Object.entries(choices).map(([n, analyser]) => ({ number: Number(n), analyser })) };
}

// An unrelated revision can reuse a number for a different transmission. A targeted edit
// preserves each number, manual ID and pair of capture bounds, including when clearing a choice.
export function choicesPublished(base, latest, choices) {
  if (!latest) return false;
  const before = new Map(base.keyups.map((row) => [row.n, row]));
  const after = new Map(latest.keyups.map((row) => [row.n, row]));
  return Object.entries(choices).every(([n, mode]) => {
    const original = before.get(Number(n));
    const saved = after.get(Number(n));
    return original && saved && original.manual === saved.manual
      && original.t0 === saved.t0 && original.t1 === saved.t1
      && (saved.analyse_as?.analyser ?? null) === mode;
  });
}
