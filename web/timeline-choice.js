// Which timeline the Bench offers first in a project, remembered per browser (a private window may refuse storage).
const key = (projectId) => `sdr-workbench.timeline.${projectId}`;

export function lastTimeline(projectId) {
  try {
    return localStorage.getItem(key(projectId)) || "";
  } catch {
    return "";
  }
}

export function rememberTimeline(projectId, id) {
  try {
    localStorage.setItem(key(projectId), id);
  } catch {
    // Not remembered; the first timeline opens next time.
  }
}
