// Colour by: which key-ups belong together, shown by one colour in the overview strip and the key-up tables. Pure (no
// DOM), so Node can test it. A colour is a CSS custom property name (`--key-1` … `--key-8`, `--key-other`, or a
// verdict colour); styles.css sets each for the light and the dark theme.
import { rowId, rowLabel } from "./table-model.js";

export const SLOTS = 8;
export const OTHER = "--key-other";
const VERDICT = { pass: "--connected", warn: "--warn-line", fail: "--danger" };
// The decoded source of each mode that names one.
const SOURCE = { text5rm: "text5rm_sender", m17: "m17_src", dmr: "dmr_src", nxdn: "nxdn_src", dpmr: "dpmr_own", p25: "p25_src", ysf: "ysf_src", meshtastic: "meshtastic_from", meshcore: "meshcore_advert_name" };

// The choices for a revision: Off, Table row (when it has a table), Step (when key-ups carry one), one per tag name,
// Verdict, Mode and Source ID. `{ id, label }` each.
export function colourOptions(keyups, table) {
  const options = [{ id: "off", label: "Off" }];
  if (table?.group_by?.length) options.push({ id: "row", label: "Table row" });
  if (keyups.some((row) => row.step)) options.push({ id: "step", label: "Step" });
  const tags = [];
  for (const row of keyups) for (const name of Object.keys(row.tags ?? {})) if (!tags.includes(name)) tags.push(name);
  for (const name of tags) options.push({ id: `tag:${name}`, label: `Tag: ${name}` });
  options.push({ id: "verdict", label: "Verdict" }, { id: "mode", label: "Mode" }, { id: "source", label: "Source ID" });
  return options;
}

// Table row for a run with a timeline (it has a table), Off for a free run.
export function defaultColourBy(table) {
  return table?.timeline && table.group_by?.length ? "row" : "off";
}

// The choice to use: the remembered one when this revision offers it, else the default.
export function chooseColourBy(remembered, options, table) {
  return options.some((option) => option.id === remembered) ? remembered : defaultColourBy(table);
}

// What key-up `row` is grouped by under `by`, as text, or null when it has none. `rows` maps a key-up number to its
// table row's label (see `keyupColours`).
export function colourKey(row, by, rows = new Map()) {
  if (by === "row") return rows.get(row.n) ?? null;
  if (by === "step") return typeof row.step === "string" ? row.step.split("#")[0] : null;
  if (by.startsWith("tag:")) {
    const value = row.tags?.[by.slice(4)];
    return value == null ? null : String(value);
  }
  if (by === "verdict") return row.verdict?.status ?? null;
  if (by === "mode") return row.decode_mode?.mode ?? null;
  if (by === "source") {
    const mode = row.decode_mode?.mode;
    const value = row.decode_mode?.values?.[SOURCE[mode]];
    return value == null || value === "" ? null : `${mode} ${value}`;
  }
  return null;
}

// Each key-up's colour under `by`: a Map from key-up number to `{ token, key }`, or null for Off. Keys take slots 1–8
// in the order they first appear (table rows in the table's order), so the same value has the same colour in the strip
// and the tables; a ninth key on, and a key-up with no key, get the "other" grey. Verdicts use the verdict colours.
export function keyupColours(keyups, by, table = null) {
  if (!by || by === "off") return null;
  const rows = new Map();
  const slots = new Map();
  if (by === "row" && table?.group_by?.length) {
    for (const row of table.rows) {
      const label = rowLabel(table, row);
      if (!slots.has(label) && slots.size < SLOTS) slots.set(label, `--key-${slots.size + 1}`);
      for (const n of row.keyups) rows.set(n, label);
    }
  }
  const colours = new Map();
  for (const row of keyups) {
    const key = colourKey(row, by, rows);
    let token = OTHER;
    if (key != null && by === "verdict") token = VERDICT[key] ?? OTHER;
    else if (key != null) {
      if (!slots.has(key) && slots.size < SLOTS) slots.set(key, `--key-${slots.size + 1}`);
      token = slots.get(key) ?? OTHER;
    }
    colours.set(row.n, { token, key });
  }
  return colours;
}

// The colour of each table row under Table row, keyed by its row id (see `rowId`), or null for any other choice. It is
// the slot `keyupColours` gives the row's key-ups, so the By tag table reads as the key to the strip.
export function rowColours(table, by) {
  if (by !== "row" || !table?.group_by?.length) return null;
  return new Map(table.rows.map((row, at) => [rowId(table, row), { token: at < SLOTS ? `--key-${at + 1}` : OTHER, key: rowLabel(table, row) }]));
}

// Remembered per browser, per project and kind of run (timeline or free): a private window may refuse storage.
const storageKey = (project, timeline) => `sdr-workbench.colour-by.${project}.${timeline ? "timeline" : "free"}`;

export function rememberedColourBy(project, timeline) {
  try {
    return globalThis.localStorage?.getItem(storageKey(project, timeline)) || "";
  } catch {
    return "";
  }
}

export function rememberColourBy(project, timeline, by) {
  try {
    globalThis.localStorage?.setItem(storageKey(project, timeline), by);
  } catch {
    // Not remembered; the default applies next time.
  }
}
