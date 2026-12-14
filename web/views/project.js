import htm from "htm";
import { h } from "preact";
import { useEffect, useState } from "preact/hooks";
import { formatBytes, formatFrequency } from "../format.js";
import {
  appliesText, argvSegments, blockIcon, formatBandwidth, groupSteps, pickSection, recordingWindow, stepFacts,
} from "../project-model.js";
import { conn, serverState } from "../state.js";
import { rememberTimeline } from "../timeline-choice.js";
import { useCapture } from "./freerun.js";
import { projectBlock } from "../id-model.js";
import { CopyRef } from "./copy-ref.js";
import { Pins } from "./pins.js";
import { RefreshProjects } from "./project-chip.js";

const html = htm.bind(h);

export const SECTIONS = [
  ["overview", "Overview"],
  ["frequencies", "Frequencies"],
  ["tags", "Tags and markers"],
  ["analysers", "Analysers"],
  ["tests", "Tests"],
  ["decode", "Decode profiles"],
  ["timelines", "Timelines"],
  ["actions", "Actions"],
  ["files", "Files"],
];
const IDS = SECTIONS.map(([id]) => id);

// The project the page shows: the detail of the server's current project, read again when it changes (a switch, a
// run start that picked up an edit, or the "changed on disk" flag flipping).
function useDetail(project) {
  const connected = conn.value === "open";
  const [detail, setDetail] = useState(null);
  const [failed, setFailed] = useState(false);
  const id = project?.id;
  const key = `${id}/${project?.changed_on_disk}/${project?.read_only}`;
  useEffect(() => {
    if (!connected || !id) return;
    const request = new AbortController();
    fetch(`api/projects/${encodeURIComponent(id)}`, { cache: "no-store", signal: request.signal })
      .then((response) => (response.ok ? response.json() : Promise.reject(new Error())))
      .then((body) => { setDetail(body); setFailed(false); })
      .catch(() => { if (!request.signal.aborted) setFailed(true); });
    return () => request.abort();
  }, [connected, key]);
  return { detail: detail?.id === id ? detail : null, failed };
}

// A Markdown file the server rendered to a safe HTML fragment (raw HTML off, bad links dropped).
export function Doc({ project, path, builtin, empty }) {
  const [state, setState] = useState({ key: "", html: null, failed: false });
  const key = `${project}|${path ?? ""}|${builtin ?? ""}`;
  useEffect(() => {
    const request = new AbortController();
    const query = builtin ? `builtin=${encodeURIComponent(builtin)}` : `path=${encodeURIComponent(path)}`;
    fetch(`api/projects/${encodeURIComponent(project)}/doc?${query}`, { signal: request.signal })
      .then((response) => (response.ok ? response.text() : Promise.reject(new Error())))
      .then((body) => setState({ key, html: body, failed: false }))
      .catch(() => { if (!request.signal.aborted) setState({ key, html: null, failed: true }); });
    return () => request.abort();
  }, [key]);
  if (state.key !== key) return html`<p class="muted" role="status">Loading…</p>`;
  if (state.failed) return html`<p class="muted">${empty ?? "This text could not be loaded."}</p>`;
  return html`<div class="md" dangerouslySetInnerHTML=${{ __html: state.html }}></div>`;
}

function Problems({ errors, warnings }) {
  if (!errors.length && !warnings.length) return html`<p class="ok-line">✓ Validates with no problems.</p>`;
  const row = (kind) => (item, index) => html`<li key=${kind + index} class=${"problem problem-" + kind}>
    <b>${kind === "error" ? "Problem" : "Warning"}</b> <code>${item.where}</code>
    <span>${item.message}</span>
    <span class="problem-fix">Fix: ${item.fix}</span>
  </li>`;
  return html`<ul class="problems">${errors.map(row("error"))}${warnings.map(row("warning"))}</ul>`;
}

function Facts({ rows }) {
  return html`<dl class="facts">
    ${rows.filter(([, value]) => value != null && value !== "").map(([name, value]) => html`<${Fact} name=${name} value=${value} />`)}
  </dl>`;
}
const Fact = ({ name, value }) => html`<dt>${name}</dt><dd>${value}</dd>`;

function Overview({ detail }) {
  const manifest = detail.manifest;
  return html`
    <h3>${detail.name}</h3>
    ${manifest?.description && html`<p>${manifest.description}</p>`}
    <${Facts} rows=${[
      ["Id", html`<code>${detail.id}</code> <${CopyRef} make=${() => projectBlock({ id: detail.id, name: detail.name, path: detail.path, runsDir: serverState.value.server?.value.runs_dir })} />`],
      ["Folder", html`<code class="path">${detail.path}</code>`],
      ["Schema", manifest?.schema],
      ["Workbench", manifest?.workbench],
    ]} />
    <h4>Validation</h4>
    <${Problems} errors=${detail.errors} warnings=${detail.warnings} />
    ${detail.readme
      ? html`<h4>README</h4><${Doc} project=${detail.id} path="README.md" />`
      : html`<p class="muted">This project has no README.md.</p>`}`;
}

function Frequencies({ detail }) {
  const manifest = detail.manifest;
  const dongle = manifest?.dongle;
  return html`
    <div class="table-scroll"><table class="grid">
      <thead><tr><th>Id</th><th>Label</th><th class="num">Frequency</th><th class="num">Bandwidth</th></tr></thead>
      <tbody>${manifest.frequencies.map((item) => html`<tr key=${item.id}>
        <td><code>${item.id}</code></td><td>${item.label}</td>
        <td class="num">${formatFrequency(item.hz)}</td><td class="num">${formatBandwidth(item.bandwidth_hz)}</td>
      </tr>`)}</tbody>
    </table></div>
    <h4>Dongle</h4>
    ${dongle ? html`<${Facts} rows=${[
      ["Gain", dongle.gain_db === "auto" ? "auto" : `${dongle.gain_db} dB`],
      ["Digital AGC", dongle.digital_agc == null ? null : dongle.digital_agc ? "on" : "off"],
      ["PPM", dongle.ppm],
      ["Sample rate", dongle.sample_rate && `${dongle.sample_rate / 1000} kS/s`],
      ["Tuning offset", dongle.offset_hz != null && `${dongle.offset_hz} Hz`],
    ]} />
    ${(dongle.gain_db === "auto" || dongle.gain_db === 0) && html`<p class="banner banner-warn">
      Automatic gain can clip a strong signal, and the tuner's AGC makes levels hard to compare between runs. Watch
      for CLIP on the state band, then set a manual gain.</p>`}`
      : html`<p class="muted">No dongle settings: runs use the workbench's own defaults.</p>`}`;
}

function TagsAndMarkers({ detail }) {
  const manifest = detail.manifest;
  const tags = Object.entries(manifest.tags ?? {});
  const markers = manifest.markers ?? [];
  return html`
    <h4>Tags</h4>
    ${tags.length ? html`<div class="table-scroll"><table class="grid">
      <thead><tr><th>Tag</th><th>Allowed values</th></tr></thead>
      <tbody>${tags.map(([name, def]) => html`<tr key=${name}>
        <td><code>${name}</code></td>
        <td>${def.values ? def.values.join(", ") : html`matches <code>${def.pattern}</code>`}</td>
      </tr>`)}</tbody></table></div>` : html`<p class="muted">No tags declared.</p>`}
    <h4>Markers</h4>
    ${markers.length ? html`<ul class="marker-list">${markers.map((marker) => html`<li key=${marker.key}>
      <kbd>${marker.key}</kbd> <b>${marker.label}</b>
      ${marker.tags && html`<span class="muted">${Object.entries(marker.tags).map(([k, v]) => `${k}=${v}`).join(" ")}</span>`}
    </li>`)}</ul>` : html`<p class="muted">No markers: the marker keys are not used in this project.</p>`}`;
}

// A details element that renders its body only once opened (so the built-in analysers' text is fetched on demand).
function Fold({ summary, children }) {
  const [open, setOpen] = useState(false);
  return html`<details open=${open} onToggle=${(event) => setOpen(event.currentTarget.open)}>
    <summary>${summary}</summary>${open && children}</details>`;
}

const SELFTEST_WORDS = { pass: "passed", fail: "failed", timeout: "timed out", none: "has no test" };

// The analyser's last `sdr-workbench selftest`: pass or fail, when, and the end of the output on a failure; or how to run it.
function SelfTest({ item, project }) {
  const test = item.selftest;
  if (!test) {
    return html`<p class="muted small selftest selftest-none" data-selftest="none">Self-test not run: <code>sdr-workbench selftest ${project}</code></p>`;
  }
  const ok = test.status === "pass";
  const when = test.ran_at ? new Date(test.ran_at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" }) : "";
  return html`<div class=${"selftest selftest-" + test.status} data-selftest=${test.status}>
    <p class="small"><span class=${"badge " + (ok ? "badge-on" : test.status === "none" ? "badge-inferred" : "badge-silent")}>self-test ${SELFTEST_WORDS[test.status]}</span>
      ${when && html` <span class="muted">${when}${test.version ? ` · v${test.version}` : ""}</span>`}
      ${test.outdated && html` <span class="badge badge-stale" title="The file or its VERSION changed after this test ran">out of date: run it again</span>`}</p>
    ${!ok && test.output_tail && html`<pre class="acard-tail" tabindex="0">${test.output_tail}</pre>`}
  </div>`;
}

function Analysers({ detail }) {
  const settings = detail.manifest.analysers ?? {};
  return html`
    <h4>Built in</h4>
    <ul class="cards">${detail.builtin_analysers.map((item) => html`<li key=${item.name} class="card">
      <${Fold} summary=${html`<b>${item.name}</b> <span class="badge">built-in</span> <span class="muted">v${item.version} · ${item.scope} scope · ${item.name === "dtmf" ? (settings.dtmf?.mode ?? (settings.dtmf ? "detect" : "off")) : "always on"}</span>`}>
        <${Doc} project=${detail.id} builtin=${item.builtin} />
      <//></li>`)}</ul>
    <h4>This project's own</h4>
    ${detail.analysers.length === 0 && html`<p class="muted">None: this project uses only the built-in analysers.</p>`}
    <ul class="cards">${detail.analysers.map((item) => {
      const own = settings[item.name] ?? {};
      const options = Object.entries(own.options ?? {});
      return html`<li key=${item.name} class="card">
        <div class="card-head">
          <b>${item.name}</b> <span class="badge">project</span>
          <span class="muted">${item.version ? "v" + item.version : "no VERSION"}</span>
          <span class=${"badge " + (own.enabled === false ? "badge-silent" : "badge-on")}>${own.enabled === false ? "disabled" : "enabled"}</span>
          ${own.timeout_s && html`<span class="muted">timeout ${own.timeout_s} s</span>`}
        </div>
        ${options.length > 0 && html`<p class="muted">Options: ${options.map(([k, v]) => html`<code key=${k}>${k} = ${JSON.stringify(v)}</code> `)}</p>`}
        <p class="muted small"><code>${item.file}</code>${item.has_test ? "" : " · no _test.py yet"}</p>
        <${SelfTest} item=${item} project=${detail.id} />
        ${item.sidecar
          ? html`<${Doc} project=${detail.id} path=${item.sidecar} />`
          : html`<p class="muted">No <code>${item.name}.md</code> beside it: write one so people know what it measures.</p>`}
      </li>`;
    })}</ul>`;
}

function Tests({ detail }) {
  if (!detail.tests.length) return html`<p class="muted">No tests: results have no verdicts here.</p>`;
  return html`<ul class="cards">${detail.tests.map((test) => html`<li key=${test.id} class="card">
    <div class="card-head"><b><code>${test.id}</code></b> <span class="badge">${test.kind}</span>
      <span class="muted">applies to ${appliesText(test.applies)}</span></div>
    ${test.why && html`<p>${test.why}</p>`}
    ${test.kind === "threshold" && html`<div class="expr"><div><span class="expr-key">pass</span> <code>${test.pass}</code></div>
      ${test.warn && html`<div><span class="expr-key">warn</span> <code>${test.warn}</code></div>`}</div>`}
    ${test.kind === "python" && html`<p class="muted small"><code>${test.file}</code></p>
      ${test.sidecar_text != null
        ? html`<${Doc} project=${detail.id} path=${test.file.replace(/\.py$/, ".md")} />`
        : html`<p class="muted">No <code>.md</code> beside it.</p>`}`}
  </li>`)}</ul>`;
}

const SOURCES = { project: "this project", shared: "the shared folder", "built-in": "built in", missing: "not found" };

function Decode({ detail }) {
  const rows = detail.decode_profile_rows;
  if (!rows.length) return html`<p class="muted">No decode profiles named.</p>`;
  return html`<div class="table-scroll"><table class="grid">
    <thead><tr><th>Profile</th><th>Resolves from</th><th>Status</th></tr></thead>
    <tbody>${rows.map((row) => html`<tr key=${row.ref}>
      <td><code>${row.ref}</code></td>
      <td><span class=${row.source === "missing" ? "bad" : ""}>${SOURCES[row.source] ?? row.source}</span></td>
      <td>${row.problem
        ? html`<span class="bad">${row.problem}</span>`
        : row.status ? html`<span class=${"badge " + (row.status === "inferred" ? "badge-inferred" : "badge-on")}>${row.status}</span>` : "—"}</td>
    </tr>`)}</tbody>
  </table></div>
  <p class="muted small">Looked for in the project's decode-profiles folder, then the shared one, then the built-ins.
    A profile stays inferred until a run marks it verified.</p>`;
}

function Step({ step }) {
  const [icon, name] = blockIcon(step.block);
  const facts = stepFacts(step);
  return html`<li class="step">
    <span class="step-icon" title=${name} aria-label=${name}>${icon}</span>
    <div class="step-body">
      <span class="step-text">${step.text}</span>
      ${step.hint && html`<span class="step-hint">${step.hint}</span>`}
      ${facts.length > 0 && html`<span class="step-facts">${facts.join(" · ")}</span>`}
    </div>
  </li>`;
}

// Open the Bench on this timeline. Nothing starts until Start is pressed there.
function RunOnBench({ project, id }) {
  const { edit, setMode } = useCapture();
  const state = serverState.value.recording?.value.state;
  const busy = ["starting", "recording", "stopping"].includes(state);
  const readOnly = Boolean(project?.read_only);
  const otherProject = project?.id !== serverState.value.project?.value?.id;
  return html`<button type="button" class="timeline-run" disabled=${busy || readOnly || otherProject}
    title=${busy ? "Stop the run first" : otherProject ? "Open this project first" : readOnly ? "This project is read-only" : undefined}
    onClick=${() => { rememberTimeline(project.id, id); edit("timeline", id); setMode("guided"); location.hash = "#/bench"; }}>Run on the Bench</button>`;
}

function Timelines({ detail, project }) {
  const ids = Object.keys(detail.timelines);
  if (!ids.length) return html`<p class="muted">No timelines: this project is for free runs.</p>`;
  return html`${ids.map((id) => {
    const timeline = detail.timelines[id];
    const groups = groupSteps(timeline.steps);
    const frequency = detail.manifest.frequencies.find((item) => item.id === timeline.frequency);
    let opened = false;
    return html`<section key=${id} class="timeline">
      <div class="timeline-head">
        <h3>${timeline.name} <span class="muted small"><code>${id}</code></span></h3>
        <${RunOnBench} project=${project} id=${id} />
      </div>
      <p class="muted">${frequency ? `${frequency.label}, ${formatFrequency(frequency.hz)}` : timeline.frequency} ·
        recording ${recordingWindow(timeline.recording)} · ${timeline.steps.length} steps</p>
      <ol class="steps">${groups.map((entry, index) => {
        if (entry.group === null) return html`<${Step} key=${entry.steps[0].id} step=${entry.steps[0]} />`;
        const open = !opened;
        opened = true;
        return html`<li key=${entry.group + index} class="step-group">
          <details open=${open}>
            <summary>${entry.group} <span class="muted small">${entry.steps.length} step${entry.steps.length === 1 ? "" : "s"}</span></summary>
            <ol class="steps">${entry.steps.map((step) => html`<${Step} key=${step.id} step=${step} />`)}</ol>
          </details></li>`;
      })}</ol>
    </section>`;
  })}`;
}

function Actions({ detail }) {
  const entries = Object.entries(detail.actions ?? {});
  if (!entries.length) return html`<p class="muted">No actions: this project only listens.</p>`;
  return html`<ul class="cards">${entries.map(([id, action]) => html`<li key=${id} class="card">
    <div class="card-head"><b><code>${id}</code></b> <span class="badge">${action.kind}</span>
      ${action.timeout_s && html`<span class="muted">timeout ${action.timeout_s} s</span>`}</div>
    <div class="argv" role="group" aria-label="Command">${action.argv.map((arg, index) => html`<code key=${index} class="chip">${
      argvSegments(arg).map((part, i) => part.ph ? html`<mark key=${i}>${part.text}</mark>` : part.text)}</code>`)}</div>
    <${Facts} rows=${[
      ["Folder", action.cwd && html`<code>${action.cwd}</code>`],
      ["Results", action.results && html`<code>${action.results.name}</code> from <code>${action.results.path}</code>`],
    ]} />
    ${action.env?.length > 0 && html`<p class="env">Environment: ${action.env.map((name) => html`<span key=${name}
      class=${"badge " + (detail.env_set?.[name] ? "badge-on" : "badge-silent")}><code>${name}</code>: ${detail.env_set?.[name] ? "set" : "missing"}</span> `)}</p>`}
  </li>`)}</ul>
  <p class="muted small">This list is the allow-list: the page only ever sends an action's id. Commands are lists of
    arguments, never a shell string. Only the names of environment variables are shown here, never their values.</p>`;
}

function Files({ detail }) {
  const { present, files, truncated } = detail.files;
  if (!present) return html`<p class="muted">No <code>files/</code> folder in this project.</p>`;
  if (!files.length) return html`<p class="muted">The <code>files/</code> folder is empty.</p>`;
  return html`<div class="table-scroll"><table class="grid">
    <thead><tr><th>File</th><th class="num">Size</th></tr></thead>
    <tbody>${files.map((file) => html`<tr key=${file.path}><td><code>${file.path}</code></td><td class="num">${formatBytes(file.bytes)}</td></tr>`)}</tbody>
  </table></div>${truncated && html`<p class="muted">Only the first ${files.length} files are listed.</p>`}`;
}

const BODIES = {
  overview: Overview, frequencies: Frequencies, tags: TagsAndMarkers, analysers: Analysers, tests: Tests,
  decode: Decode, timelines: Timelines, actions: Actions, files: Files,
};

function Body({ id, detail, project }) {
  const Section = BODIES[id];
  if (!detail.manifest) {
    return html`<p class="banner banner-warn">This project does not load, so there is nothing to show.</p>
      <${Problems} errors=${detail.errors} warnings=${detail.warnings} />`;
  }
  return html`<${Section} detail=${detail} project=${project} />`;
}

// The Project view. Desktop: a section list at the left, the section at the right. Phone: an accordion with one
// section open. The open section is in the address (`#/project?section=timelines`) so a reload keeps it.
export function ProjectView({ phone, query }) {
  const current = serverState.value.project?.value;
  const requested = query?.get("id");
  const project = requested && requested !== current?.id ? { id: requested } : current;
  const { detail, failed } = useDetail(project);
  const wanted = query?.get("section");
  const open = phone && wanted === "none" ? null : pickSection(wanted, IDS);
  const link = (id) => `#/project?section=${id}`;

  if (!project) return html`<section class="panel" aria-label="Project"><h2>Project</h2>
    <p class="panel-note" role="status">Waiting for the server…</p></section>`;

  const content = detail
    ? html`<${Body} id=${open} detail=${detail} project=${project} />`
    : html`<p class="muted" role="status">${failed ? "Could not load the project. Reload the page to try again." : "Loading the project…"}</p>`;

  return html`<div class="project-view" role="region" aria-label="Project">
    ${project.id === current?.id && html`<${Pins} phone=${phone} />`}
    <p><a href="#/projects">All projects…</a></p>
    ${phone
      ? html`<${RefreshProjects} /><div class="accordion">${SECTIONS.map(([id, label]) => html`<section key=${id} class="panel acc-item">
          <h2><a href=${id === open ? link("none") : link(id)} aria-expanded=${id === open}>${label}<span class="chev" aria-hidden="true">${id === open ? "▾" : "▸"}</span></a></h2>
          ${id === open && html`<div class="pbody">${content}</div>`}
        </section>`)}</div>`
      : html`<div class="project-grid">
          <nav class="panel project-nav" aria-label="Project sections"><h2>${detail?.name ?? project.name ?? project.id}</h2>
            ${SECTIONS.map(([id, label]) => html`<a key=${id} href=${link(id)}
              aria-current=${id === open ? "page" : undefined}>${label}</a>`)}
            <${RefreshProjects} />
          </nav>
          <section class="panel project-body" aria-label=${SECTIONS.find(([id]) => id === open)[1]}>
            <h2>${SECTIONS.find(([id]) => id === open)[1]}</h2>
            <div class="pbody">${content}</div>
          </section>
        </div>`}
  </div>`;
}
