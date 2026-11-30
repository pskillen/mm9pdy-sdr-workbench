// How a run is named on screen, in one place: project › guided run or free run › label. Pure, no DOM.

function clock(started) {
  const date = new Date(started);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
}

// The parts of a library summary row's name. `text` joins them for an <option> or a tooltip; `title` is the same
// without the project, for places that already say which project they are in.
export function nameParts(row, now = null) {
  void now;
  const guided = row.kind === "timeline";
  const project = row.project_name || row.project || "";
  const kind = guided ? row.timeline?.name || "Guided run" : "Free run";
  const label = row.label || "";
  const time = clock(row.started);
  const title = label ? `${kind} › ${label}` : time ? `${kind} · ${time}` : kind;
  return { project, kind, label, time, guided, title, text: project ? `${project} › ${title}` : title };
}
