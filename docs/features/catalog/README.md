# Catalog

**Status:** Done

The **Catalog** tab lists everything a project author can use, in one page, read out of the code of the running
build: the names, options, versions, units and shapes cannot drift from the code, though the prose meanings are
written by hand beside it. Open it from the tab bar (desktop and phone) or at
`#/catalog`; `#/catalog?section=values` opens at a section.

| Section | Lists | Read from |
| --- | --- | --- |
| Analysers | The six built-ins: version, scope (capture or key-up), options with type and default, every value with its unit and meaning, and the rendered `.md` description, collapsed | `VERSION`, `SCOPE`, `SUMMARY`, `OPTIONS` and `VALUES` in each `workbench.analysis.builtins` module, and its sidecar |
| Tests | The two kinds (`threshold`, `python`) with their fields, the expression grammar, operators, literals and `abs`, examples, and the Python test contract | `analysis/tests_eval.py` (`KINDS`), `project/expr.py` (`GRAMMAR`, `OPS`, `LITERALS`, `FUNCTIONS`), `project/schema.py` |
| Values a test can read | The namespaces (`tags.*`, `input.*`, an analyser's values, an action's results) and every `<analyser>.<value>`, with a Copy button | `expr.ROOTS`, `tests_eval.NAME_ROOTS` and the same declarations as Analysers |
| Timeline step blocks | `prompt`, `timer`, `input`, `set-tags`, `check`, `action`, `analyse` with each field, required or optional, and its type | The step models in `project/schema.py` (`BLOCKS`) |
| Action kinds | `check`, `action` and a results action, the fields of an action and of its `results`, and the argument placeholders | `schema.Action`, `schema.ACTION_KINDS`, `schema.PLACEHOLDERS` |
| Screen presets | The input field types (`choice`, `text`, `int`, `number`, `screen-log`), the fields of a screen preset, and each built-in preset with a drawing of its layout | `schema.InputField` and `schema.INPUT_FIELD_TYPES`, `schema.ScreenPreset`, `screen_presets.builtin_presets()` |
| SDK helpers | Each name in `workbench.sdk.__all__` with its signature and first sentence, and the members of the classes | `inspect` on `workbench.sdk` |
| Results-file format | Top-level keys (required or optional, type, meaning) with the shape of series, checks and key-up entries, and a download of the full schema | `schemas/results-1.json` and `external.FIELD_MEANING` |

The filter box narrows every section by name or description (every word must match, so `rms dev` and `crc` both
work); the index counts what is left in each section. Analyser cards open on the matching values while a filter is
typed. On a phone the page is one column and the index sits above it as links.

## How it is built

`GET /api/catalog` (token-checked like every route) returns one JSON document built by `server/catalog.py` and
cached for the life of the process; `GET /api/catalog/results-schema.json` serves the results schema as a download.
The page is `web/views/catalog.js` with the filtering in `web/catalog-model.js`. The server renders each sidecar
with the same safe Markdown renderer the Project tab uses.

The Project tab's **Built in** list reads the same declarations (`builtins.declared()`), not the sidecar's title
line.

## Adding to what the catalog lists

- **A new analyser value:** add it to the module's `VALUES` (`value(unit, meaning)`; `when` if it is not in every
  result). Units in the result come from the same dict.
- **A new option:** add it to `OPTIONS` and make `run` take it.
- **A new built-in analyser:** add it to `builtins.NAMES` with a sidecar.
- **A new built-in screen preset:** add `<name>@<N>.json` to `src/workbench/builtin/screen-presets/`.
- **A new step block, test kind or action kind:** add the model or constant where it lives; the catalog picks it up.

`tests/test_catalog_declared.py` is the guard. It runs every built-in on synthetic captures (a voice burst, a dead
carrier, a 2-FSK frame, and the lab M17 burst and preamble, ideal, lossy and with a closed eye) and fails if an
analyser emits a value it does not declare or declares one no scene made it emit. A new value that only appears in a
situation those captures do not reach needs a new capture there, or an entry in the test's `NOT_REACHED` with the
reason (it is empty today).

## Known gaps

- The guard proves the names agree for those synthetic scenes. It cannot check that a declared meaning is true; the
  units in each result do come from the declaration.
- Option names are declared per analyser, but `project/validate.py` still lists the accepted names itself.
- Project analysers, decode profiles and a project's own tests are in the Project tab, not here: the catalog is what
  ships with the workbench.
- The page names the repository's reference docs but does not link them, because they are not served.
