# Copy unique reference

**Status:** Done

A **Copy unique reference** button (**Copy reference** on a phone, under 700 px) puts a short block of plain text on
the clipboard that says exactly what is on screen and where to read it, so it can be pasted into an AI agent. The
button reads **Copied** for 1.2 s afterwards. The block never holds the token or a pairing URL.

## Where the button is

| Page | Place | Copies |
| --- | --- | --- |
| Project view | the Overview, beside **Id** | the project |
| Results panel (Bench and an opened past run) | the panel heading, right | the run and the revision it shows |
| Runs list | the opened details row, beside Save notes | the run and its current revision, or the run alone when it is not analysed |
| Inspector | the header, after **Compare with…**; on a phone the panel heading instead (its "one time axis" hint is hidden there and the lanes are a few pixels shorter), so the time axis still fits above the player | the key-up |
| Compare | the page heading | the key-up of each chosen side, then the Compare address |

The Results panel copies the revision it **shows**, which may be older than the newest while a "Newer results" notice
waits; the agents guide says how an agent checks that.

## The text

One `name: value` per line, no Markdown. The first line names the kind and carries the reference, which is
`<project>[/<run>[/<revision>[/<key-up>]]]`. Its four-part form is what Compare already writes in its address
(`#/compare?a=<ref>`), so a pasted reference also opens Compare. Lines that do not apply are left out.

```
SDR Workbench key-up d890-take3/20261122-131500-take3/2/3
project: d890-take3
run: 20261122-131500-take3 "B4 voice"
revision: 2
key-up: 3, at 1.70 s, 0.44 s long
run folder: /home/paddy/.local/share/sdr-workbench/runs/d890-take3/20261122-131500-take3
revision folder: /home/paddy/.local/share/sdr-workbench/runs/d890-take3/20261122-131500-take3/analysis/rev-2
api: /api/runs/d890-take3/20261122-131500-take3/revs/2/keyups/3
how to read: docs/guide/agents-reading-results.md in the sdr-workbench repo
```

- A project block has `project:` (id and name), `project folder:`, `runs folder:` and `api: /api/projects/<id>`.
- A run block has `project:`, `run:`, `revision:` (with `(provisional: covers the capture so far)` while recording),
  `run folder:`, `revision folder:` and `api: …/revs/<N>/summary`.
- A Compare copy is one key-up block for A, a blank line, one for B, a blank line, and `page: #/compare?a=…&b=…`.
- The last line, `how to read:`, points a cold agent at the guide. A Compare copy has it once, at the end.
- A label and a project name are written as JSON strings (with U+2028, U+2029 and U+0085 escaped too), so a quote or a line break cannot break the block.
- The `api` line is a path only, with no host: an agent on the workbench computer gets the address and token from
  `sdr-workbench pair --json`. See [reading results](../../guide/agents-reading-results.md).

## How it works

The block is composed in the page from what is on screen, inside the click, with no fetch between the click and the
clipboard write (Safari drops the permission across a network `await`). The run folder is `runs_dir` joined with the
project and run ids; `runs_dir` is a field of the socket's `server` state (the run store's own root, so `--data` is
honoured). The run's label is read from the runs list when a button that needs it is drawn (Results, Inspector, Compare), and
again when the run, a new analysis or the library changes; a failed read is retried. The Project view and the Runs
list have what they need on screen and read nothing.

## Clipboard behaviour

`web/clipboard.js` (`copyText`) is shared with the Catalog's Copy buttons.

| Where the page is open | What happens |
| --- | --- |
| Loopback over HTTP, or HTTPS with the workbench CA trusted (a secure context) | `navigator.clipboard.writeText` |
| HTTPS before the CA is trusted, or plain HTTP on the LAN (`--no-tls`) | the browser's copy command on a hidden text box |
| The copy command refused too | a **Copy this reference** box with the text already selected, to copy by hand; closing it returns focus to the button |

## Code

`web/id-model.js` (the text: pure, tested under Node), `web/clipboard.js`, `web/views/copy-ref.js` (the button),
placed from `project.js`, `results.js`, `runs.js`, `inspector.js` and `compare.js`. `server/runtime.py` adds
`runs_dir`. Checks: `tests/test_web_ids.py`, `tests/test_ws.py`, `tests/e2e/test_copy_ref.py` and
`tests/e2e/test_catalog.py`. Screenshots: `scripts/demo_shot.py copy-ref`.

## Known gaps

- No command that resolves a reference (`sdr-workbench where <ref>`); the agents guide describes the manual steps.
- A timeline step, a test vote and a single figure have no reference, and a live key-up that has no revision yet
  cannot be copied.
