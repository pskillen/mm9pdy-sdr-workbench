// The Catalog page's pure helpers: narrowing the server's catalog document by what is typed in the filter box.
// The document itself is built by the server from the code (`GET /api/catalog`); nothing here lists a thing by name.

export const normalise = (text) => String(text ?? "").toLowerCase().replace(/\s+/g, " ").trim();

// True when every word of the query is somewhere in the parts (so "rms dev" finds levels.rms_dev_audio_hz).
export function matches(query, ...parts) {
  const words = normalise(query).split(" ").filter(Boolean);
  if (!words.length) return true;
  const text = normalise(parts.flat(Infinity).filter((part) => part != null && part !== false).join(" "));
  return words.every((word) => text.includes(word));
}

const rowText = (row) => [row.name, row.type, row.meaning, row.unit];

// The catalog with only what matches `query`; every section keeps its shape. `counts` is how many items each
// section still has. An empty query returns the document whole.
export function narrow(catalog, query) {
  const keep = (rows, ...extra) => rows.filter((row) => matches(query, rowText(row), extra, row.shape?.map(rowText)));

  const analysers = catalog.analysers
    .map((row) => {
      const own = [row.name, row.summary, row.scope_word, row.version];
      const all = matches(query, own);
      return {
        ...row,
        values: all ? row.values : row.values.filter((item) => matches(query, own, rowText(item), item.when)),
        options: all ? row.options : row.options.filter((item) => matches(query, own, rowText(item), item.choices)),
        all,
      };
    })
    .filter((row) => row.all || row.values.length || row.options.length);

  const t = catalog.tests;
  const tests = {
    ...t,
    kinds: t.kinds.filter((kind) => matches(query, kind.kind, kind.meaning, kind.fields.map(rowText))),
    grammar: t.grammar.filter((item) => matches(query, item.rule, item.text, "grammar")),
    literals: t.literals.filter((item) => matches(query, item.kind, item.text, "literal")),
    functions: t.functions.filter((item) => matches(query, item.name, item.text, "function")),
    operators: t.operators.filter((op) => matches(query, op, "operator comparison")),
    rules: t.rules.filter((rule) => matches(query, rule)),
    examples: t.examples.filter((example) => matches(query, example, "example expression")),
    python: matches(query, "python test check keyup run", t.python_contract.text) ? t.python_contract : null,
  };
  const testCount =
    tests.kinds.length + tests.grammar.length + tests.literals.length + tests.functions.length +
    tests.operators.length + tests.rules.length + tests.examples.length + (tests.python ? 1 : 0);

  const v = catalog.values;
  const values = {
    ...v,
    namespaces: v.namespaces.filter((item) => matches(query, item.name, item.meaning)),
    refs: v.refs.filter((item) => matches(query, item.ref, item.meaning, item.unit, item.when)),
  };

  const blocks = catalog.blocks.filter((block) => matches(query, block.name, block.meaning, block.fields.map(rowText)));

  const a = catalog.actions;
  const actions = {
    ...a,
    kinds: a.kinds.filter((item) => matches(query, item.kind, item.meaning)),
    fields: keep(a.fields, "action"),
    results_fields: keep(a.results_fields, "results"),
    placeholders: a.placeholders.filter((item) => matches(query, item, "placeholder")),
  };
  const actionCount = actions.kinds.length + actions.fields.length + actions.results_fields.length + actions.placeholders.length;

  const sc = catalog.screens;
  const screens = {
    ...sc,
    field_types: sc.field_types.filter((item) => matches(query, item.type, item.meaning, "field type input")),
    preset_fields: keep(sc.preset_fields, "screen preset field"),
    presets: sc.presets.filter((item) =>
      matches(query, item.ref, item.label, item.hint, item.ignore.map((box) => box.name), item.regions.map((box) => box.name))),
  };
  const screenCount = screens.field_types.length + screens.preset_fields.length + screens.presets.length;

  const sdk = catalog.sdk.filter((item) =>
    matches(query, item.name, item.summary, item.signature, item.fields, item.members?.map((m) => [m.name, m.summary])));

  const r = catalog.results;
  const results = { ...r, keys: keep(r.keys, r.title) };

  return {
    ...catalog,
    analysers, tests, values, blocks, actions, screens, sdk, results,
    counts: {
      analysers: analysers.length,
      tests: testCount,
      values: values.namespaces.length + values.refs.length,
      blocks: blocks.length,
      actions: actionCount,
      screens: screenCount,
      sdk: sdk.length,
      results: results.keys.length,
    },
  };
}

export function pickSection(wanted, sections) {
  return sections.includes(wanted) ? wanted : sections[0];
}
