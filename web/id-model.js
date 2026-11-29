// The text "Copy unique reference" puts on the clipboard: plain `name: value` lines an agent can resolve to files or
// API calls. Pure, so Node can test it. The ref grammar is `<project>[/<run>[/<revision>[/<key-up>]]]`; its
// four-part form is the one Compare writes in its address.
import { compareHash, refText } from "./compare-model.js";

export { parseRef, refText } from "./compare-model.js";

// A label or a project name is the owner's text: JSON quoting keeps a quote or a newline on one line.
// JSON leaves U+2028, U+2029 and U+0085 raw, and some viewers break a line there, so they are escaped too.
const quoted = (text) => JSON.stringify(String(text)).replace(/[\u0085\u2028\u2029]/g, (ch) => `\\u${ch.charCodeAt(0).toString(16).padStart(4, "0")}`);
// The last line of every block: a cold agent that is given only the block still finds how to read it.
export const HOW_TO_READ = "how to read: docs/guide/agents-reading-results.md in the sdr-workbench repo";
const join = (...parts) => parts.map((part, at) => (at ? part : part.replace(/\/+$/, ""))).join("/");
const seconds = (value) => `${Number(value).toFixed(2)} s`;

function lines(...rows) {
  return rows.flat().filter(Boolean).join("\n");
}

// `rev` null leaves the revision lines out (a run that has not been analysed).
function runParts({ project, id, label, rev, provisional, runsDir }) {
  const runFolder = runsDir ? join(runsDir, project, id) : null;
  return {
    head: [
      `project: ${project}`,
      `run: ${id}${label ? ` ${quoted(label)}` : ""}`,
      rev != null && `revision: ${rev}${provisional ? " (provisional: covers the capture so far)" : ""}`,
    ],
    folders: [
      runFolder && `run folder: ${runFolder}`,
      runFolder && rev != null && `revision folder: ${join(runFolder, "analysis", `rev-${rev}`)}`,
    ],
  };
}

export function projectBlock({ id, name, path, runsDir }) {
  return lines(
    `SDR Workbench project ${id}`,
    `project: ${id}${name ? ` ${quoted(name)}` : ""}`,
    path && `project folder: ${path}`,
    runsDir && `runs folder: ${join(runsDir, id)}`,
    `api: /api/projects/${id}`,
    HOW_TO_READ,
  );
}

// `run` is `{project, id, label, rev, provisional, runsDir}`.
export function runBlock(run) {
  const { project, id, rev } = run;
  const { head, folders } = runParts(run);
  return lines(
    `SDR Workbench run ${project}/${id}${rev != null ? `/${rev}` : ""}`,
    head,
    folders,
    rev != null && `api: /api/runs/${project}/${id}/revs/${rev}/summary`,
    HOW_TO_READ,
  );
}

// `run` as for runBlock with `rev` set; `row` is the summary row `{n, t0, length_s}`.
export function keyupBlock(run, row) {
  return `${keyupText(run, row)}\n${HOW_TO_READ}`;
}

function keyupText(run, row) {
  const { project, id, rev } = run;
  const { head, folders } = runParts(run);
  const lengthText = row.length_s == null ? "" : `, ${seconds(row.length_s)} long`;
  return lines(
    `SDR Workbench key-up ${refText({ run: `${project}/${id}`, rev, n: row.n })}`,
    head,
    `key-up: ${row.n}, at ${seconds(row.t0)}${lengthText}`,
    folders,
    `api: /api/runs/${project}/${id}/revs/${rev}/keyups/${row.n}`,
  );
}

// `sides` are `{run, row}` for each side in order A, B; a side not chosen is null. The blocks of the chosen sides,
// then the address that reopens the comparison.
export function compareBlock(sides) {
  const refs = sides.map((side) => side && { run: `${side.run.project}/${side.run.id}`, rev: side.run.rev, n: side.row.n });
  return [
    ...sides.filter(Boolean).map((side) => keyupText(side.run, side.row)),
    `page: ${compareHash(refs[0], refs[1])}\n${HOW_TO_READ}`,
  ].join("\n\n");
}
