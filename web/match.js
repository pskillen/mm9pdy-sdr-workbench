// After Show, keep looking at the same transmission: the key-up of the new revision that overlaps the old one most
// in capture time (numbers can shift between revisions). Null when nothing overlaps.
export function matchKeyup(selection, summary) {
  let best = null;
  let bestOverlap = 0;
  for (const row of summary.keyups) {
    const overlap = Math.min(row.t1, selection.t1) - Math.max(row.t0, selection.t0);
    if (overlap > bestOverlap) {
      best = row;
      bestOverlap = overlap;
    }
  }
  return best;
}
