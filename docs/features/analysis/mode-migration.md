# DMR and M17 project migration and stored revisions

Current analyses produce separate `dmr` and `m17` results. `fsk4` still measures the generic 4800 Bd eye,
preamble and H(f). The [Catalog](../../guide/writing-a-project.md) shows the values each analyser declares.

## Update a project

Back up `project.yaml` before editing an existing project. Under `analysers`, set each mode to `mode: off`,
`mode: detect` or `mode: expect`. Detect is the default and requires the digital mode’s own frame sync; Expect
requests a diagnostic without sync, and Off excludes the mode. More than one mode can use Expect. Legacy
`enabled: false` is ignored and now means Detect, so use `mode: off` to turn a mode off.

Remove `analysers.fsk4.options.protocol` from the project. Choose Expect explicitly if you want measurements
without sync; a bare mode entry uses Detect.

| Old protocol setting | Current setting |
| --- | --- |
| `auto` | Remove the option. Each mode checks for its own sync. |
| `dmr` | `"dmr": {"mode": "expect"}` |
| `m17` | `"m17": {"mode": "expect"}` |
| `nxdn96` | `"nxdn": {"mode": "expect"}` |

Validation warns about the obsolete option. Recognised legacy hints do not force measurements without sync when a run uses an older
project snapshot.

Update the analyser root in threshold tests, table expressions and plug-in lookups. For example,
`fsk4.dmr_colour_code` becomes `dmr.dmr_colour_code` and `fsk4.m17_src` becomes `m17.m17_src`.
Point mode-specific eye, BER and voice expressions at the same mode root, such as `dmr.eye_open` and
`m17.voice_decoded`. Keep generic measurements such as `fsk4.preamble_matched_hz` when you want the generic
reading. The built-in table's **Decoded** count tracks the 2-FSK CRC. Use a result expression to count DMR or M17.

## Review a stored run

A stored revision keeps the combined `fsk4` result, Eye card, summary, CSV columns and decoded voice URLs it was
written with. **Re-analyse** reads the captured IQ and makes a new revision with the dedicated mode cards.
**Re-run** on a failed legacy Eye card also requests a full analysis. A named re-run of a current DMR or M17
analyser updates that mode and carries forward the other applicable results. A tests-only revision carries forward
the analyser results it grades.

The results list and Compare read the selected revision's `summary.eye`. A new summary uses a sync-confirmed
mode result when available, with the generic eye as fallback. Playback and downloads in new mode cards select
their analyser's folder explicitly. Historical playback continues to use the original revision URL.
In an early revision without a `decisions_reliable` value, reliability is unknown.

See the [export format](../../reference/export.md) for current CSV prefixes and the
[project format](../../reference/project-format.md) for analyser settings.
