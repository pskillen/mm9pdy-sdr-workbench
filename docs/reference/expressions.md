# Threshold expressions

A **threshold test** in `project.json` is one or two lines in a tiny language: `pass`, and optionally `warn`. The
workbench parses it with a hand-written recursive-descent parser (`workbench.project.expr`) and never calls `eval`.
`sdr-workbench validate` parses every expression and reports a syntax error with the expression and a caret under the
offending character.

```json
{"id": "voice-has-audio", "kind": "threshold", "applies": {"tags": {"kind": "voice"}},
 "pass": "levels.rms_dev_audio_hz >= 20 and levels.peak_dev_hz >= 100",
 "warn": "levels.rms_dev_audio_hz >= 10",
 "why": "Under 10 Hz RMS in 300 Hz–3 kHz is a dead carrier (fail); under 20 Hz is a quiet voice (warn)"}
```

The result: if `pass` holds, **pass**; else if `warn` holds, **warn**; else **fail**. If a value the deciding part
needs is missing, the test is **unrated** with the reason ("needs fsk2.crc_ok; fsk2 errored"), never a fail.

## Grammar

```
expr     = and_expr ("or" and_expr)*
and_expr = atom ("and" atom)*              and binds tighter than or
atom     = "(" expr ")" | operand OP operand
operand  = NUMBER | STRING | "true" | "false" | REF | "abs" "(" operand ")"
OP       = "==" | "!=" | "<" | "<=" | ">" | ">="
NUMBER   = digits ["." digits] [e[+-]digits], with an optional leading "-"
STRING   = "text" (double quotes; \" and \\ are the only escapes)
REF      = name ("." name)*
```

There is no arithmetic, no `not` and no other function than `abs`. Write `x > 1 or x < -1` instead of `not`.

## What a name can read

The **Catalog** tab in the workbench is the live list of these names: every analyser value with its unit and
meaning, read from the code of the build you are running. This page describes the rules; the catalog is the list.

The first name of a REF picks where the value comes from:

| Starts with | Reads | Example |
| --- | --- | --- |
| an analyser name | that analyser's `values` for this key-up: a built-in (`levels`, `spectra`, `audio`, `fsk2`, `fsk4`, `dmr`, `m17`, `fm`, `am`, `ssb`, `p25`, `nxdn`, `dpmr`), one of the project's own, or the `results.name` of an action | `levels.rms_dev_audio_hz`, `fsk2.fields.seq`, `dmr.dmr_colour_code`, `m17.m17_src` |
| `tags` | the tags in force when the key-up started | `tags.rate` |
| `input` | the typed values bound to the key-up | `input.rx` |

Later names step into nested objects (`fsk2.fields.seq`); a whole number steps into a list (`fsk2.fields.0`). A name
cannot start with an underscore, so `__class__` and the like are syntax errors, and a REF is only ever looked up as a
dictionary key.

`validate` checks that an analyser name is known, that a tag is declared under `tags` and that an `input` field is
asked for by an `input` step of some timeline.

## Missing values

A comparison is true, false, or *missing* (the value is not there: the analyser errored or did not run, the tag is not
set, nothing was typed, or the two sides cannot be compared, such as `input.rx < 3` with text). `and` is false if any
part is false, else missing if any part is missing; `or` is true if any part is true, else missing if any part is
missing. Missing makes the test `unrated`. A value of `null` equals nothing but itself, and an ordered comparison with
`null` is missing. `==` never coerces: `fsk2.crc_ok == 1` is false for `true`, and `1 == 1.0` is true.

For AM and SSB, a skipped or failed measurement supplies no values. Some successful measurements also omit
individual fields, such as `am.over_modulation` for an idle carrier or
`ssb.opposite_sideband_suppression_db` when the mirror is below the measurement floor. A **By tag** count
adds a key-up only when the expression is true. See the
[project guide](../guide/writing-a-project.md#grading-am-and-ssb) for threshold examples.

## Limits

An expression is at most 500 characters and 200 tokens, nested at most 16 levels (parentheses and `abs(`), a number at
most 24 characters and finite (`1e999` is refused), a string at most 200 characters, a name at most 8 parts. Anything
over is a syntax error with a position; nothing can make the parser recurse without bound.

## Examples

```
abs(levels.offset_hz) < 500
am.over_modulation == false
ssb.sideband == "usb"
fsk2.crc_ok == true
fsk2.crc_ok == true and fsk2.fields.seq >= 0
(tags.rate == 1200 or tags.rate == 700) and fsk2.crc_ok == true
input.rx == "Good"
```

TEXT results can be checked with expressions such as `text5rm_ok == true and not text5rm_weak`. See [TEXT analysis](../features/analysis/text.md).
