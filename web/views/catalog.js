import htm from "htm";
import { h } from "preact";
import { useEffect, useMemo, useState } from "preact/hooks";
import { narrow, pickSection } from "../catalog-model.js";
import { copyText } from "../clipboard.js";
import { conn } from "../state.js";

const html = htm.bind(h);

const SECTION_NOTES = {
  analysers: "Analysers that ship with the workbench. DMR and M17 have their own analysers. The fsk4 analyser measures a generic four-level FSK eye. A project can add its own analysers.",
  tests: "How a project judges a key-up: a one-line threshold, or a Python test.",
  values: "Every name a threshold expression can read. Analyser values are the lists above, read from the same declarations.",
  blocks: "The steps a timeline file can hold, with the fields each takes.",
  actions: "The commands a project allows and what the workbench does with each kind.",
  screens: "Input field types, and the screen presets a screen-log field can name (built in, or declared under screens in project.json).",
  sdk: "What a project's own analyser or Python test may import from workbench.sdk.",
  results: "What a tool run as an action writes for the workbench to show as a card and to test.",
};

// The document is generated from the code of this build, so it is read once per page load.
let pending = null;
function loadCatalog() {
  pending ??= fetch("api/catalog", { cache: "no-store" })
    .then((response) => (response.ok ? response.json() : Promise.reject(new Error())))
    .catch((error) => { pending = null; throw error; });
  return pending;
}

function Copy({ text, label = "Copy" }) {
  const [done, setDone] = useState(false);
  function copy(event) {
    event.preventDefault();
    // Over plain http the helper opens a box with the text selected, rather than failing silently.
    copyText(text, "Copy this text").then((result) => {
      if (result !== "copied") return;
      setDone(true);
      setTimeout(() => setDone(false), 1200);
    });
  }
  return html`<button type="button" class="copy" onClick=${copy} aria-label=${`${label} ${text}`}>${done ? "Copied" : "Copy"}</button>`;
}

const Mono = ({ children }) => html`<code>${children}</code>`;
const Empty = () => html`<p class="muted">Nothing here matches the filter.</p>`;

function Required({ row }) {
  return row.required ? html`<span class="req">required</span>` : html`<span class="opt">optional</span>`;
}

function FieldTable({ rows, caption }) {
  if (!rows.length) return null;
  return html`<div class="table-scroll"><table class="grid cat-fields">
    <caption>${caption}</caption>
    <thead><tr><th>Name</th><th></th><th>Type</th><th>Default</th></tr></thead>
    <tbody>${rows.map((row) => html`<tr key=${row.name}>
      <td><${Mono}>${row.name}<//></td><td><${Required} row=${row} /></td>
      <td>${row.type}</td>
      <td>${row.default === undefined ? "" : html`<code>${JSON.stringify(row.default)}</code>`}</td>
    </tr>`)}</tbody>
  </table></div>`;
}

function ShapeTable({ rows, caption }) {
  return html`<div class="table-scroll"><table class="grid cat-fields">
    <caption>${caption}</caption>
    <tbody>${rows.map((row) => html`<tr key=${row.name}>
      <td><${Mono}>${row.name}<//></td><td><${Required} row=${row} /></td><td>${row.type}</td>
    </tr>`)}</tbody>
  </table></div>`;
}

// -- 1. Analysers ----------------------------------------------------------------------------------------------

function Analyser({ item, filtering }) {
  const [open, setOpen] = useState(false);
  const shown = open || filtering;
  return html`<li class="card cat-item" data-analyser=${item.name}>
    <details open=${shown} onToggle=${(event) => !filtering && setOpen(event.currentTarget.open)}>
      <summary><b>${item.name}</b>
        <span class="badge">v${item.version}</span>
        <span class="badge badge-inferred">${item.scope_word} scope</span>
        <span class="cat-summary">${item.summary}</span></summary>
      <div class="cat-body">
        ${item.options.length > 0 && html`<h4>Options <span class="muted">in project.json under analysers.${item.name}.options</span></h4>
          <ul class="cat-rows">${item.options.map((option) => html`<li key=${option.name}>
            <span class="cat-name"><${Mono}>${option.name}<//> <span class="muted">${option.type}, default <code>${JSON.stringify(option.default)}</code></span></span>
            <span class="cat-text">${option.meaning}${option.choices && html` One of ${option.choices.map((choice) => html`<code key=${choice}>${choice} </code>`)}.`}</span>
          </li>`)}</ul>`}
        ${item.options.length === 0 && !filtering && html`<p class="muted small">No options.</p>`}
        <h4>Values it emits</h4>
        <ul class="cat-rows">${item.values.map((value) => html`<li key=${value.name}>
          <span class="cat-name"><${Mono}>${item.name}.${value.name}<//>${value.unit && html` <span class="unit">${value.unit}</span>`}</span>
          <span class="cat-text">${value.meaning}${value.when && html` <span class="muted">Only in ${value.when}.</span>`}</span>
        </li>`)}</ul>
        ${item.doc_html && html`<${Sidecar} item=${item} />`}
      </div>
    </details>
  </li>`;
}

// The rendered .md sidecar, collapsed until asked for.
function Sidecar({ item }) {
  return html`<details class="cat-sidecar"><summary>Full description (${item.name}.md)</summary>
    <div class="md" dangerouslySetInnerHTML=${{ __html: item.doc_html }}></div></details>`;
}

function Analysers({ data, filtering }) {
  if (!data.analysers.length) return html`<${Empty} />`;
  return html`<ul class="cards">${data.analysers.map((item) => html`<${Analyser} key=${item.name} item=${item} filtering=${filtering} />`)}</ul>`;
}

// -- 2. Tests --------------------------------------------------------------------------------------------------

function Tests({ data }) {
  const t = data.tests;
  const any = t.kinds.length || t.grammar.length || t.literals.length || t.functions.length || t.operators.length ||
    t.rules.length || t.examples.length || t.python;
  if (!any) return html`<${Empty} />`;
  return html`
    ${t.kinds.length > 0 && html`<ul class="cards">${t.kinds.map((kind) => html`<li key=${kind.kind} class="card cat-item" data-test-kind=${kind.kind}>
      <div class="card-head"><b><code>${kind.kind}</code></b> <span class="badge">test kind</span></div>
      <p>${kind.meaning}</p>
      <${FieldTable} rows=${kind.fields} caption="Fields in project.json under tests" />
    </li>`)}</ul>`}
    ${t.python && html`<div class="card cat-item" data-python-contract>
      <div class="card-head"><b>Python test contract</b> <code>${t.python.signature}</code></div>
      <p>${t.python.text}</p>
      <p class="muted small">Full contract: <code>${t.python.doc}</code> in the repository.</p>
    </div>`}
    ${(t.grammar.length > 0 || t.operators.length > 0) && html`<h4>Threshold expression grammar</h4>
      ${t.grammar.length > 0 && html`<pre class="cat-grammar">${t.grammar.map((item) => `${item.rule.padEnd(9)} = ${item.text}`).join("\n")}</pre>`}
      ${t.operators.length > 0 && html`<p>Comparison operators: ${t.operators.map((op) => html`<code key=${op} class="chip">${op}</code> `)}</p>`}`}
    ${t.literals.length > 0 && html`<h4>Literals</h4><ul class="cat-rows">${t.literals.map((item) => html`<li key=${item.kind}>
      <span class="cat-name"><b>${item.kind}</b></span><span class="cat-text">${item.text}</span></li>`)}</ul>`}
    ${t.functions.length > 0 && html`<h4>Functions</h4><ul class="cat-rows">${t.functions.map((item) => html`<li key=${item.name}>
      <span class="cat-name"><${Mono}>${item.name}<//></span><span class="cat-text">${item.text}</span></li>`)}</ul>`}
    ${t.rules.length > 0 && html`<h4>Rules</h4><ul>${t.rules.map((rule) => html`<li key=${rule}>${rule}</li>`)}</ul>`}
    ${t.examples.length > 0 && html`<h4>Examples</h4><ul class="cat-examples">${t.examples.map((example) => html`<li key=${example}>
      <code>${example}</code> <${Copy} text=${example} label="Copy expression" /></li>`)}</ul>`}`;
}

// -- 3. Values a test can read -----------------------------------------------------------------------------------

function Values({ data }) {
  const v = data.values;
  if (!v.namespaces.length && !v.refs.length) return html`<${Empty} />`;
  return html`
    ${v.namespaces.length > 0 && html`<h4>Where a name comes from</h4><ul class="cat-rows">${v.namespaces.map((item) => html`<li key=${item.name}>
      <span class="cat-name"><${Mono}>${item.name}<//></span><span class="cat-text">${item.meaning}</span></li>`)}</ul>`}
    ${v.refs.length > 0 && html`<h4>Analyser values <span class="muted">${v.refs.length} shown</span></h4>
      <ul class="cat-rows" data-values>${v.refs.map((item) => html`<li key=${item.ref} data-ref=${item.ref}>
        <span class="cat-name"><${Mono}>${item.ref}<//> <${Copy} text=${item.ref} label="Copy name" />
          ${item.unit && html`<span class="unit">${item.unit}</span>`}</span>
        <span class="cat-text">${item.meaning}${item.when && html` <span class="muted">Only in ${item.when}.</span>`}</span>
      </li>`)}</ul>`}`;
}

// -- 4. Timeline step blocks -----------------------------------------------------------------------------------------

function Blocks({ data }) {
  if (!data.blocks.length) return html`<${Empty} />`;
  return html`<ul class="cards">${data.blocks.map((block) => html`<li key=${block.name} class="card cat-item" data-block=${block.name}>
    <details>
      <summary><b><code>${block.name}</code></b> <span class="cat-summary">${block.meaning}</span></summary>
      <div class="cat-body"><${FieldTable} rows=${block.fields} caption=${`Fields of a ${block.name} step`} /></div>
    </details></li>`)}</ul>`;
}

// -- 5. Action kinds -------------------------------------------------------------------------------------------------

function Actions({ data }) {
  const a = data.actions;
  if (!a.kinds.length && !a.fields.length && !a.results_fields.length && !a.placeholders.length) return html`<${Empty} />`;
  return html`
    ${a.kinds.length > 0 && html`<ul class="cat-rows">${a.kinds.map((item) => html`<li key=${item.kind} data-action-kind=${item.kind}>
      <span class="cat-name"><b>${item.kind}</b></span><span class="cat-text">${item.meaning}</span></li>`)}</ul>`}
    <${FieldTable} rows=${a.fields} caption="Fields of an action under actions in project.json" />
    <${FieldTable} rows=${a.results_fields} caption="Fields of its results" />
    ${a.placeholders.length > 0 && html`<p>Placeholders an argument or path may use:
      ${a.placeholders.map((name) => html`<code key=${name} class="chip">{${name}}</code> `)}</p>`}`;
}

// -- 5b. Screen presets ---------------------------------------------------------------------------------------------

// The layout drawn from the preset's own boxes, in screen pixels: ignored areas shaded, rows outlined, badges filled, the text start dashed.
function ScreenPicture({ preset }) {
  const [w, h] = preset.size;
  return html`<svg class="cat-screen" viewBox=${`0 0 ${w} ${h}`} role="img" aria-label=${`Layout of ${preset.label}`}>
    <rect width=${w} height=${h} fill="none" stroke="currentColor" opacity="0.5" />
    ${preset.ignore.map((item) => html`<rect key=${"i" + item.name} x=${item.box[0]} y=${item.box[1]} width=${item.box[2]}
      height=${item.box[3]} fill="currentColor" opacity="0.15"><title>${item.name} (ignored)</title></rect>`)}
    ${preset.row_boxes.map((box, index) => html`<rect key=${"r" + index} x=${box[0] + 0.5} y=${box[1] + 0.5} width=${box[2] - 1}
      height=${box[3] - 1} fill="none" stroke="var(--accent, currentColor)" />`)}
    ${preset.badge_boxes.map((box, index) => html`<rect key=${"b" + index} x=${box[0]} y=${box[1]} width=${box[2]}
      height=${box[3]} fill="var(--accent, currentColor)" opacity="0.45"><title>badge</title></rect>`)}
    ${preset.text_x != null && preset.row_boxes.map((box, index) => html`<line key=${"t" + index} x1=${preset.text_x} x2=${preset.text_x}
      y1=${box[1] + 3} y2=${box[1] + box[3] - 3} stroke="currentColor" opacity="0.6" stroke-dasharray="2 2" />`)}
  </svg>`;
}

function Screens({ data }) {
  const s = data.screens;
  if (!s.field_types.length && !s.preset_fields.length && !s.presets.length) return html`<${Empty} />`;
  return html`
    ${s.field_types.length > 0 && html`<h4>Input field types</h4><ul class="cat-rows">${s.field_types.map((item) => html`<li key=${item.type} data-field-type=${item.type}>
      <span class="cat-name"><b>${item.type}</b></span><span class="cat-text">${item.meaning}</span></li>`)}</ul>`}
    ${s.presets.length > 0 && html`<h4>Built-in presets</h4><ul class="cards">${s.presets.map((preset) => html`<li key=${preset.ref} class="card cat-item" data-preset=${preset.ref}>
      <div class="card-head"><b><code>${preset.ref}</code></b> <span class="badge">${preset.size[0]} × ${preset.size[1]} px</span>
        <${Copy} text=${preset.ref} label="Copy preset name" /></div>
      <p>${preset.label}. ${preset.hint}</p>
      ${preset.rows != null && html`<p class="muted small">${preset.rows} rows, about ${preset.max_chars} characters each (advisory).
        Ignored: ${preset.ignore.map((item) => item.name).join(", ") || "nothing"}.</p>`}
      <${ScreenPicture} preset=${preset} />
    </li>`)}</ul>`}
    <${FieldTable} rows=${s.preset_fields} caption="Fields of a preset under screens in project.json" />
    <p class="muted small">Full format: <code>${s.doc}</code> in the repository.</p>`;
}

// -- 6. SDK ----------------------------------------------------------------------------------------------------------

function Sdk({ data }) {
  if (!data.sdk.length) return html`<${Empty} />`;
  return html`<ul class="cards">${data.sdk.map((item) => html`<li key=${item.name} class="card cat-item" data-sdk=${item.name}>
    <div class="card-head"><b><code>workbench.sdk.${item.name}</code></b> <span class="badge">${item.kind}</span></div>
    ${item.signature && html`<pre class="cat-sig">${item.name}${item.signature}</pre>`}
    <p>${item.summary}</p>
    ${item.fields?.length > 0 && html`<p class="muted small">Fields: ${item.fields.map((name) => html`<code key=${name}>${name} </code>`)}</p>`}
    ${item.members?.length > 0 && html`<details><summary>${item.members.length} ${item.kind === "module" ? "functions" : "members"}</summary>
      <ul class="cat-rows">${item.members.map((member) => html`<li key=${member.name}>
        <span class="cat-name"><${Mono}>${member.name}<//> <span class="muted">${member.kind}</span></span>
        <span class="cat-text">${member.signature && html`<code class="cat-sig-inline">${member.name}${member.signature}</code><br />`}${member.summary}</span>
      </li>`)}</ul></details>`}
  </li>`)}</ul>`;
}

// -- 7. Results file -------------------------------------------------------------------------------------------------

function Results({ data }) {
  const r = data.results;
  return html`
    <p>Schema <code>${r.id}</code>. A file is at most ${Math.round(r.limits.file_bytes / 1024 / 1024)} MB and names at most ${r.limits.files} other files.
      <a class="cat-download" href=${r.download} download="results-1.json">Download the full schema</a></p>
    ${r.keys.length === 0 && html`<${Empty} />`}
    <ul class="cards">${r.keys.map((key) => html`<li key=${key.name} class="card cat-item" data-results-key=${key.name}>
      <div class="card-head"><b><code>${key.name}</code></b> <${Required} row=${key} /> <span class="muted">${key.type}</span></div>
      <p>${key.meaning}</p>
      ${key.shape && html`<${ShapeTable} rows=${key.shape} caption=${`Shape of each ${key.name} entry`} />`}
    </li>`)}</ul>
    <p class="muted small">Full format and an example: <code>${r.doc}</code> in the repository.</p>`;
}

const BODIES = { analysers: Analysers, tests: Tests, values: Values, blocks: Blocks, actions: Actions, screens: Screens, sdk: Sdk, results: Results };

// The Catalog view: one page of everything a project author can use, read from the code of this build. Desktop: an
// index at the left; phone: a single column with the index as links above it. The section in the address
// (`#/catalog?section=values`) is scrolled to, so a reload or a shared address lands there.
export function CatalogView({ phone, query }) {
  const connected = conn.value === "open";
  const [catalog, setCatalog] = useState(null);
  const [failed, setFailed] = useState(false);
  const [filter, setFilter] = useState(query?.get("q") ?? "");

  useEffect(() => {
    if (!connected || catalog) return;
    loadCatalog().then((body) => { setCatalog(body); setFailed(false); }).catch(() => setFailed(true));
  }, [connected, catalog]);

  const ids = catalog?.sections.map((section) => section.id) ?? [];
  const wanted = query?.get("section");
  const section = ids.length ? pickSection(wanted, ids) : null;
  const q = filter.trim();
  const data = useMemo(() => (catalog ? narrow(catalog, q) : null), [catalog, q]);

  useEffect(() => {
    if (!data || !wanted || !ids.includes(wanted)) return;
    document.getElementById("catalog-" + wanted)?.scrollIntoView({ block: "start" });
  }, [Boolean(data), wanted]);

  const link = (id) => `#/catalog?section=${id}`;
  const total = data ? Object.values(data.counts).reduce((sum, count) => sum + count, 0) : 0;

  return html`<div class="catalog-view" role="region" aria-label="Catalog">
    <section class="panel catalog-head" aria-label="Filter the catalog">
      <h2>Catalog</h2>
      <div class="catalog-filter">
        <input type="search" class="runs-search" placeholder="Filter: rms_dev, key-up, crc"
          aria-label="Filter the catalog" value=${filter} onInput=${(event) => setFilter(event.target.value)} />
        <span class="muted small" role="status">${q ? `${total} match${total === 1 ? "" : "es"}` : "Names, options and versions are read from the code of this build."}</span>
      </div>
    </section>
    ${!data && html`<p class="muted" role="status">${failed ? "Could not load the catalog. Reload the page to try again." : "Loading the catalog…"}</p>`}
    ${data && html`<div class=${phone ? "catalog-grid catalog-phone" : "catalog-grid"}>
      <nav class="panel catalog-nav" aria-label="Catalog sections">
        ${data.sections.map(({ id, title }) => html`<a key=${id} href=${link(id)}
          aria-current=${id === section ? "page" : undefined} class=${q && data.counts[id] === 0 ? "nothing" : ""}>${title}${q && html`<span class="count">${data.counts[id]}</span>`}</a>`)}
      </nav>
      <div class="catalog-body">
        ${data.sections.map(({ id, title }) => {
          const Body = BODIES[id];
          if (q && data.counts[id] === 0) return null;
          return html`<section key=${id} id=${"catalog-" + id} class="panel catalog-section" aria-label=${title}>
            <h2>${title}</h2>
            <div class="pbody"><p class="muted">${SECTION_NOTES[id]}</p><${Body} data=${data} filtering=${Boolean(q)} /></div>
          </section>`;
        })}
        ${q && total === 0 && html`<p class="muted">Nothing in the catalog matches “${q}”.</p>`}
      </div>
    </div>`}
  </div>`;
}
