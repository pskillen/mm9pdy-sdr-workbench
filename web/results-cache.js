// Fetch-once cache of analysis revisions keyed by (project, id, rev). Revisions are immutable, so a cached
// revision never needs a refetch. Returned objects are deeply frozen (series may hold null for sample gaps).
const cache = new Map();

function freeze(value) {
  if (value && typeof value === "object" && !Object.isFrozen(value)) {
    Object.values(value).forEach(freeze);
    Object.freeze(value);
  }
  return value;
}

export function loadSummary(project, id, rev) {
  const key = `${project}/${id}/${rev}`;
  if (!cache.has(key)) {
    const request = fetch(`/api/runs/${project}/${id}/revs/${rev}/summary`).then((response) => {
      if (!response.ok) throw new Error("Could not load these results");
      return response.json();
    }).then(freeze);
    cache.set(key, request);
    request.catch(() => cache.delete(key));
  }
  return cache.get(key);
}
