// Pure helpers for the Run column: no DOM, no signals.

// "Radio {radio} sends" with the tags in force. A name with no value stays as written.
export function fillTags(text, tags) {
  return String(text ?? "").replace(/\{([A-Za-z0-9_-]+)\}/g, (whole, name) => (tags?.[name] === undefined ? whole : tags[name]));
}

// What the owner typed for one step instance, as one short line: "Good · 73". Empty values are left out.
export function typedLine(values) {
  return Object.values(values ?? {}).filter((value) => value !== "" && value !== null && value !== undefined)
    .map(String).join(" · ");
}

// The typed answer to each key-up: for a key-up `{t0, t1}`, the answer whose bound time falls inside it.
export function typedFor(row, inputs) {
  const found = (inputs ?? []).find((item) => item.bind === "keyup" && item.t != null && item.t >= row.t0 && item.t <= row.t1);
  return found ? typedLine(found.values) : "";
}

// The timeline's steps in order, each with its latest attempt (`inst`) and how many attempts were redone, then
// folded into the rail's entries: a run of two or more consecutive steps with the same `group` is one entry.
// Statuses are the engine's: pending, active, done, skipped, overridden (a redone attempt), aborted.
export function railEntries(steps, instances) {
  const rows = (steps ?? []).map((step, index) => {
    const mine = (instances ?? []).filter((item) => item.step_id === step.id);
    const inst = mine.at(-1) ?? null;
    return { step, number: index + 1, inst, redone: mine.filter((item) => item.status === "overridden").length };
  });
  const entries = [];
  for (const row of rows) {
    const group = row.step.group ?? null;
    const last = entries.at(-1);
    if (group !== null && last && last.group === group) last.rows.push(row);
    else entries.push({ group, rows: [row] });
  }
  return entries.map((entry, index) => {
    const folded = entry.group !== null && entry.rows.length > 1;
    return {
      ...entry,
      key: `${entry.group ?? "-"}@${entry.rows[0].number}`,
      index,
      folded,
      done: entry.rows.filter((row) => ["done", "skipped"].includes(row.inst?.status)).length,
      active: entry.rows.some((row) => row.inst?.status === "active"),
    };
  });
}
