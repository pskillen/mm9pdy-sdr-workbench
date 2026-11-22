// Calls to the runs library. The list is allowed to refresh when something changes (it holds no open result), so
// nothing here is cached.
export async function fetchRuns({ project, q, signal } = {}) {
  const query = new URLSearchParams();
  if (project) query.set("project", project);
  if (q) query.set("q", q);
  const response = await fetch(`/api/runs${query.size ? `?${query}` : ""}`, { cache: "no-store", signal });
  if (!response.ok) throw new Error("Could not load the runs");
  return response.json();
}

export async function fetchDisk(signal) {
  const response = await fetch("/api/disk", { cache: "no-store", signal });
  if (!response.ok) throw new Error("Could not read the disk figures");
  return response.json();
}

// A write (PATCH, DELETE, POST). Resolves to `{ok, data, error}` and never throws: `error` is the server's own plain
// sentence, or a fallback when it could not be reached.
export async function send(method, path, body) {
  try {
    const response = await fetch(path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let data = null;
    try {
      data = response.status === 204 ? null : await response.json();
    } catch {
      // No body.
    }
    if (response.ok) return { ok: true, data };
    const detail = Array.isArray(data?.detail) ? "That value is not allowed." : null;
    return { ok: false, status: response.status, error: data?.error ?? detail ?? "The workbench could not do that. Try again." };
  } catch {
    return { ok: false, status: 0, error: "Could not reach the workbench. Check the connection and try again." };
  }
}
