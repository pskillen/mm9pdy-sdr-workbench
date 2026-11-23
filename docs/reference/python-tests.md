# Python tests

A **python test** is `tests/<name>.py` and a sidecar `tests/<name>.md` in the project folder, named by a `tests` entry
of `project.json` (`{"id": "seq-increments", "kind": "python", "file": "tests/seq_increments.py", "applies": {...}}`).
Use one when a one-line [expression](expressions.md) cannot say it: when the verdict depends on another key-up.

```python
from workbench.sdk import verdict

VERSION = "1.0.0"
NEEDS = ["fsk2"]
SCOPE = "keyup"


def check(keyup, run):
    prev = run.previous(keyup, tags={"radio": keyup.tags["radio"], "kind": "data"}, decoded="fsk2")
    if prev is None:
        return verdict("unrated", "first decoded send from this radio")
    want = prev.values["fsk2"]["fields"]["seq"] + 1
    got = keyup.values["fsk2"]["fields"]["seq"]
    if got == want:
        return verdict("pass", f"seq {got} = {want - 1} + 1", refs=[prev.n])
    if got < want - 1:
        if run.between(prev, keyup, marker="Power cycled") or run.between(prev, keyup, step="pc*"):
            return verdict("pass", f"seq restarted at {got} after a power cycle", refs=[prev.n])
        return verdict("warn", f"seq went back to {got} from {want - 1}: power cycle not marked?", refs=[prev.n])
    return verdict("fail", f"seq {got}, expected {want}", refs=[prev.n])
```

## The file

| Name | Meaning |
| --- | --- |
| `VERSION` | A short string. Required. |
| `NEEDS` | The analysers it reads, by name (a list). A key-up where one of them has no ok result is `unrated` ("needs fsk2; fsk2 errored") without the test being called. Default `[]`. |
| `SCOPE` | `"keyup"` (default): called once per key-up the test applies to. `"run"`: called once, with `keyup=None`, and votes on the run. |
| `check(keyup, run)` | Returns `verdict(status, reason, refs=[...])` from `workbench.sdk`. `status` is `pass`, `warn`, `fail` or `unrated`; `reason` is one plain sentence; `refs` are the numbers of the other key-ups it compared with (the page links them). |

`keyup` is the key-up as an analyser sees it, without samples (`keyup.iq` and `keyup.audio` are not available to a
test): `n`, `t0`, `t1`, `tags`, `step`, `marker`, `input`, and `values`, which holds every analyser's output as
`{name: {value: ...}}` (for example `keyup.values["fsk2"]["fields"]["seq"]`).

## The `run` helper

Superseded key-ups (set aside by a redo) are invisible to every helper.

| Helper | Returns |
| --- | --- |
| `run.previous(keyup, tags={...}, decoded="fsk2")` | The latest earlier key-up whose tags include `tags`; with `decoded=<analyser>` also one where that analyser's `crc_ok` is true or, lacking that field, which has an ok result. `None` when there is none. |
| `run.keyups(tags={...})` | Every key-up in time order, or those whose tags include `tags`. |
| `run.between(a, b, marker="Power cycled", step="pc*")` | Whether a marker with that label (or a step whose id matches the glob) falls after the earlier key-up ended and before the later began. Either order of `a` and `b`; `False` when neither is given. |
| `run.input` | The inputs bound to the whole run, merged (`{}` when there are none). |
| `run.tags_at(t)` | The tags in force at capture time `t` (`None` for the latest set). |

## How it runs

Through the same process harness and limits as a project's analysers (see
[isolation](../features/plugins/isolation.md)), with a 30 s timeout. A crash, a timeout or a result the checks refuse
(a status that is not one of the four, a reason over 200 characters) is that vote's `error`: it is counted, it never
becomes a verdict, and the project's other tests carry on. `sdr-workbench validate` checks the file has a `check`
function, a `VERSION`, a known `SCOPE` and `NEEDS` that name analysers of the project. A mid-run (provisional) analysis
does not run Python tests; they run when the recording has stopped, and again on a tests-only pass.
