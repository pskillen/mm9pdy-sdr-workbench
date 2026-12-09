// The pure parts of the results-by-tag views (no DOM, so Node can test them).

// "A · data · 450 · 16 · off": a table row's group-by values, in the table's order. A tag a key-up lacked reads "—".
export function rowLabel(table, row) {
  return table.group_by.map((name) => String(row.key[name])).join(" · ");
}

// A stable identity for a row across revisions: the same combination of tag values is the same row.
export function rowId(table, row) {
  return JSON.stringify(table.group_by.map((name) => row.key[name]));
}

// The row of `table` with identity `id`, or null (a new revision can lose a row).
export function findRow(table, id) {
  return id == null ? null : (table.rows.find((row) => rowId(table, row) === id) ?? null);
}

// "attempt 1 (redone)" for a superseded key-up whose step uid is "send#1"; plain "redone" when the uid has no attempt.
export function supersededText(step) {
  const attempt = typeof step === "string" ? step.split("#")[1] : null;
  return attempt ? `attempt ${attempt} (redone)` : "redone";
}

// The chip text for a list filtered by a table row: "Row A · data · 450 · 3 key-ups".
export function filterText(table, row) {
  return `Row ${rowLabel(table, row)} · ${row.keyups.length} ${row.keyups.length === 1 ? "key-up" : "key-ups"}`;
}

// The rows a list shows: all of them, or only a table row's key-ups.
export function visibleKeyups(keyups, only) {
  return only == null ? keyups : keyups.filter((row) => only.includes(row.n));
}

// The key-up `delta` places from `selected` in `keyups` (the rows on screen), or null past either end. With nothing
// selected (or a selection the list hides), forward starts at the first row and back at the last.
export function stepKeyup(keyups, selected, delta) {
  const at = keyups.findIndex(({ n }) => n === selected);
  const next = at < 0 ? (delta > 0 ? keyups[0] : keyups.at(-1)) : keyups[at + delta];
  return next?.n ?? null;
}
