// The text "Copy unique reference" puts on the clipboard: plain `name: value` lines an agent can resolve to files or
// API calls. Pure, so Node can test it. The ref grammar is `<project>[/<run>[/<revision>[/<key-up>]]]`; its
// four-part form is the one Compare writes in its address.
import { compareHash, refText } from "./compare-model.js";

export { parseRef, refText } from "./compare-model.js";

// A label or a project name is the owner's text: JSON quoting keeps a quote or a newline on one line.
const quoted = (text) => JSON.stringify(String(text));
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
  );
}

// `run` as for runBlock with `rev` set; `row` is the summary row `{n, t0, length_s}`.
export function keyupBlock(run, row) {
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
    ...sides.filter(Boolean).map((side) => keyupBlock(side.run, side.row)),
    `page: ${compareHash(refs[0], refs[1])}`,
  ].join("\n\n");
}
