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
