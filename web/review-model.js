// Draft keys are stable within a revision. Automatic preview rows use exact sample bounds,
// never the numbers the detector will assign after a split or merge.
import { changeChoice, choiceBatch } from "./analyse-as-model.js";

// Give every 10 ms step up to 200 ms room on a phone. The number input still
// accepts exact 10 ms multiples between the coarser stops on the rest of the track.
export const gapStops = [
  ...Array.from({ length: 20 }, (_, i) => (i + 1) * 10),
  ...Array.from({ length: 16 }, (_, i) => 250 + i * 50),
  ...Array.from({ length: 18 }, (_, i) => 1500 + i * 500),
];

export function gapPosition(ms) {
  return gapStops.reduce((best, stop, i) => Math.abs(stop - ms) < Math.abs(gapStops[best] - ms) ? i : best, 0);
}

export function newId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
}

export function previewKey(row) {
  return row.manual ?? [row.span.segment, row.span.start, row.span.stop].join("/");
}

export function withEntry(entries, id, value) {
  const next = { ...entries };
  if (value === undefined) delete next[id];
  else next[id] = value;
  return next;
}

export function reviewBody(rev, edits) {
  const marks = Object.values(edits.marks ?? {});
  return {
    ...choiceBatch(rev, edits.choices ?? {}), draft_id: edits.id,
    detector: edits.detector ?? null, detected: Object.values(edits.detected ?? {}).map(({ span, analyser }) => ({ span, analyser })),
    marks: marks.filter((m) => !m.remove), remove: marks.filter((m) => m.remove).map((m) => m.id),
  };
}

export function changeMark(edits, base, id, span) {
  const saved = base.keyups.find((row) => row.manual === id);
  const mark = edits.marks?.[id];
  const next = span ? { ...mark, id, new: !saved, ...span } : saved ? { id, remove: true } : undefined;
  const original = saved && span && saved.t0 === span.t0 && saved.t1 === span.t1;
  const choices = saved && !span ? withEntry(edits.choices, saved.n, undefined) : edits.choices;
  return { ...edits, choices, marks: withEntry(edits.marks, id, original ? undefined : next) };
}

export function changePreviewMode(edits, base, row, analyser) {
  const saved = base.keyups.find((item) => row.manual ? item.manual === row.manual : item.n === row.base_number);
  if (saved) return { choices: changeChoice(edits.choices ?? {}, saved, analyser) };
  if (row.manual) {
    return { marks: withEntry(edits.marks, row.manual, { ...edits.marks[row.manual], analyser }) };
  }
  const key = previewKey(row);
  const original = edits.detected?.[key]?.original ?? null;
  const before = edits.detected?.[key] ? original : row.analyser;
  const change = analyser === before ? undefined : { span: row.span, t0: row.t0, analyser, original: before };
  return { detected: withEntry(edits.detected, key, change) };
}

export function reviewItems(edits, base) {
  const items = [];
  function add(group, id, label) {
    items.push({ label, undo: { [group]: withEntry(edits[group], id, undefined) } });
  }
  if (edits.detector) items.push({ label: "Detection settings", undo: { detector: null } });
  for (const mark of Object.values(edits.marks ?? {})) {
    const n = base.keyups.find((row) => row.manual === mark.id)?.n;
    const span = mark.remove ? "" : `${mark.t0.toFixed(3)}–${mark.t1.toFixed(3)} s`;
    const label = mark.remove ? `Remove #${n}` : mark.new ? `Add ${span}` : `Move #${n} to ${span}`;
    add("marks", mark.id, mark.analyser ? `${label} · ${mark.analyser}` : label);
  }
  for (const [n, mode] of Object.entries(edits.choices ?? {})) add("choices", n, `#${n} · ${mode ?? "Automatic"}`);
  for (const [key, item] of Object.entries(edits.detected ?? {})) add("detected", key, `At ${item.t0.toFixed(3)} s · ${item.analyser ?? "Automatic"}`);
  return items;
}
