import htm from "htm";
import { h } from "preact";
import { useState } from "preact/hooks";
import { fileUrl } from "../results-cache.js";
import { VerdictChip } from "./verdicts.js";

const html = htm.bind(h);

// The parts of an analyser card that only a tool run as an action has: where the result came from (the command, its
// exit code and when it ran), the tool's own checks, and the files it wrote. Plain props, no live signal.

function ranAt(seconds) {
  if (typeof seconds !== "number") return "";
  const date = new Date(seconds * 1000);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "medium" });
}

// The resolved command, one chip per argument, then the exit code, the step it belongs to and when it ran.
export function Provenance({ result }) {
  if (!result.action) return null; // the values bound to one key-up carry no command of their own
  const act = result.action;
  const exit = act.exit;
  const code = exit == null ? null : exit === 0 ? "exit 0" : `exit ${exit}`;
  return html`<div class="acard-prov" aria-label="Where this result came from">
    ${Array.isArray(act.argv) && act.argv.length > 0 && html`<p class="acard-argv" role="group" aria-label="Command that ran">
      <span class="act-label">argv</span>
      ${act.argv.map((arg, i) => html`<span key=${i} class="chip">${arg}</span>`)}
    </p>`}
    <p class="acard-ran">
      ${code && html`<span class=${"chip " + (exit === 0 ? "chip-on" : "chip-off")} data-exit=${exit}>${code}</span>`}
      ${act.step && html`<span>step <b>${act.step}</b></span>`}
      ${ranAt(act.ended) && html`<span>ran ${ranAt(act.ended)}</span>`}
    </p>
  </div>`;
}

// The tool's own checks: one row each with a verdict chip, the check's id and the reason it gave.
export function Checks({ checks }) {
  if (!checks || checks.length === 0) return null;
  return html`<ul class="votes acard-checks" aria-label="Checks made by the tool">${checks.map((check) => html`<li key=${check.id} class=${`vote vote-${check.status}`} data-check=${check.id}>
    <${VerdictChip} status=${check.status} />
    <span class="vote-line"><b class="vote-source">${check.id}</b>${check.reason ? html`: ${check.reason}` : ""}</span>
  </li>`)}</ul>`;
}

function size(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  return bytes < 1048576 ? `${(bytes / 1024).toFixed(1)} KB` : `${(bytes / 1048576).toFixed(1)} MB`;
}

// Pictures (PNG, SVG) inline as images that cannot run anything, click to enlarge; any other file as a download link.
// Every address goes through the server, which only serves what this revision named and keeps it inside the run.
export function ActionFiles({ files, run, rev }) {
  const [large, setLarge] = useState(null);
  if (!files || files.length === 0) return null;
  const pictures = files.filter((file) => file.kind === "image");
  const others = files.filter((file) => file.kind !== "image");
  return html`<div class="acard-files" aria-label="Files written by the tool">
    ${pictures.length > 0 && html`<div class="acard-images">${pictures.map((file) => {
      const open = large === file.path;
      const name = file.path.split("/").at(-1);
      return html`<figure key=${file.path} class=${"acard-image" + (open ? " is-large" : "")}>
        <button type="button" class="acard-zoom" aria-expanded=${open} aria-label=${`${open ? "Shrink" : "Enlarge"} ${file.path}`}
          onClick=${() => setLarge(open ? null : file.path)}><img src=${fileUrl(run, rev, file.path)} alt=${file.path} loading="lazy" /></button>
        <figcaption>${name}</figcaption>
      </figure>`;
    })}</div>`}
    ${others.length > 0 && html`<ul class="acard-downloads">${others.map((file) => html`<li key=${file.path}>
      <a class="acard-file" href=${fileUrl(run, rev, file.path)} download=${file.path.split("/").at(-1)}>${file.path}</a>
      <span class="muted"> ${size(file.size)}</span></li>`)}</ul>`}
  </div>`;
}
