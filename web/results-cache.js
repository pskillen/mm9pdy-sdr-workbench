// Fetch-once cache of analysis revisions keyed by path (project, id, rev, and what is asked for). Revisions are
// immutable, so a cached answer never needs a refetch. Returned objects are deeply frozen (series may hold null
// for sample gaps).
const cache = new Map();

function freeze(value) {
  if (value && typeof value === "object" && !Object.isFrozen(value)) {
    Object.values(value).forEach(freeze);
    Object.freeze(value);
  }
  return value;
}

function load(path, failure) {
  if (!cache.has(path)) {
    const request = fetch(path).then((response) => {
      if (!response.ok) throw Object.assign(new Error(failure), { status: response.status });
      return response.json();
    }).then(freeze);
    cache.set(path, request);
    request.catch(() => cache.delete(path));
  }
  return cache.get(path);
}

export function revisionPath(run, rev) {
  return `api/runs/${run}/revs/${rev}`;
}

export function loadSummary(project, id, rev) {
  return load(`${revisionPath(`${project}/${id}`, rev)}/summary`, "Could not load these results");
}

// Every analyser's result for one key-up: `{n, results: {levels, spectra, audio, fsk2}}`. `run` is "project/id".
export function loadKeyup(run, rev, n) {
  return load(`${revisionPath(run, rev)}/keyups/${n}`, "Could not load this key-up");
}

// The detector's whole-run series (power, snr, clip_frac), for the overview strip and the clip lane.
export function loadCapture(run, rev) {
  return load(`${revisionPath(run, rev)}/capture`, "Could not load the capture overview");
}

// One of the project's own analysers over the whole revision: `{keyups: {n: result}}` or `{capture: result}`.
export function loadPlugin(run, rev, name) {
  return load(`${revisionPath(run, rev)}/plugins/${name}`, "Could not load this analyser's results");
}

// Every vote of one revision: `{keyups: {n: {verdict, votes}}, run: {computed, votes, counts, errors}}`. A revision
// made before tests existed has none (a 404).
export function loadTests(run, rev) {
  return load(`${revisionPath(run, rev)}/tests`, "Could not load the verdicts");
}

// The results table of one revision: `{group_by, columns, rows, totals}`. A revision made before tables existed has
// none (a 404).
export function loadTable(run, rev) {
  return load(`${revisionPath(run, rev)}/table`, "Could not load the results table");
}

// The revision's results actions: `{name: record}`, each an analyser-shaped result (source "action") or an error
// record. Empty when no action wrote results.
export function loadExternal(run, rev) {
  return load(`${revisionPath(run, rev)}/external`, "Could not load the results from actions");
}

// A file an action's results named, from inside the run's folder (the server checks it).
export function fileUrl(run, rev, path) {
  return `api/runs/${run}/files?rev=${rev}&path=${encodeURIComponent(path)}`;
}

export function clipUrl(run, rev, n) {
  return `${revisionPath(run, rev)}/clips/${n}.wav`;
}

// New DMR and M17 cards select their own files. Older voice URLs still use the server's default lookup.
export function voiceUrl(run, rev, n, ext = "wav", download = false, analyser, { timeline = false } = {}) {
  const query = new URLSearchParams();
  if (download) query.set("download", "1");
  if (analyser) query.set("analyser", analyser);
  if (timeline) query.set("timeline", "1");
  return `${revisionPath(run, rev)}/voice/${n}.${ext}${query.size ? `?${query}` : ""}`;
}
