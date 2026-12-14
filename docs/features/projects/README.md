# Projects

**Status:** In progress

A project is one folder for one line of work, with a versioned `project.json` that an agent can hand over. It holds the
working frequency and dongle settings, tags and markers, decode profiles, tests, timelines and allow-listed actions.
The workbench ships a built-in **Default project** (free runs on one frequency); every other project is a folder you
register. A project replaces the old idea of a "setup".

- [Project format](../../reference/project-format.md) is the whole schema, timeline files, step blocks and the
  `validate` checks.
- [Writing a project](../../guide/writing-a-project.md) is the short guide for whoever hands one over.
- [The Project view](project-view.md) is what the page shows of a project: the switcher, the pins line, every
  section, and how Markdown from a project is rendered safely.

## Registering and choosing

Projects live anywhere on disk and are registered by path in `config.json` (`projects`, a list of folders):

```bash
sdr-workbench projects add ~/work/uv5r-mini-messaging   # must load; its id must be new
sdr-workbench projects list
sdr-workbench projects remove uv5r-mini-messaging       # unregisters; folder and runs are untouched
sdr-workbench validate ~/work/uv5r-mini-messaging       # every problem, each with a fix
```

The header shows the current project (the **PROJECT** chip, on a phone too; the phone's device menu also has a select) with its firmware pin and a list
to switch; the Project tab shows everything in it ([Project view](project-view.md)). The choice belongs to the server, so every browser sees it, and it is kept across restarts in
`<data>/current-project.json`. A project that does not load cannot be picked; its row says why. Switching is refused
while a run is recording.

The picker shows the current project first, then projects used within the last seven days, newest first. Default
follows the same rule. A recent project that no longer loads remains visible but disabled with its reason. **All
projects…** opens the searchable projects page: it includes every registered project and Default, their load and
compatibility status, last use and run count. Open makes a project current; Runs filters the library to that project;
Details shows its Project view without switching. The page uses cards on a phone.

The server updates last use on a switch and when a run starts, storing it atomically in `<data>/project-usage.json`.
On first read of each project it backfills from the newest existing run's start time; projects with no runs show
“never”. Run counts reflect the run records currently on disk. The usage file also remembers registered folder
identities so recently used projects can still be identified if their files stop loading.

**Refresh projects** (in the header's project menu, the phone's device menu and the Project view) makes the server read
`config.json` and every project folder again, so a project registered with `projects add` (or edited, or removed)
shows up without a restart (`POST /api/projects/rescan` returns the new list). The current project stays current; a
project whose folder no longer loads stays in the list with its errors instead of vanishing. While a run is
recording, a refresh that would drop the running project from the registry is refused ("Stop the current run
first"); adding projects is always allowed. When idle and the current project was removed from the registry, the default project becomes current. `projects add` and `projects remove` say so when a server is running.

## What a project changes

- **Where runs go.** Runs start under the current project and live in `<data>/runs/<project id>/<run id>/`, always in
  the workbench's data dir, never inside the project folder.
- **Defaults.** The Run form starts on the project's first frequency and takes its `dongle` block over the config's
  dongle defaults. The built-in Default project keeps the config's `default_frequency_hz`. A request from the page
  still overrides both. Markers come from the project's own list. The Run card's **Channel** select lists the
  project's frequencies (and **Other...**); choosing one fills the Frequency field, which stays the value that is sent.
  The Runs view's "This project" filter follows the current project.
- **Snapshot.** A run copies its project when it starts: `run.json` gets `project_snapshot` (the manifest, the
  timelines, and the SHA-256 of every block file), `firmware` and `project_hash`. Editing the folder afterwards
  changes nothing for that run. The page says **changed on disk** (checked on every projects request and every
  10 s) and the next run picks the edit up; Start reads the folder again.
- **Decode profiles.** The analysis worker reads the run's snapshot: it resolves `decode_profiles` from the project's
  folder first, then the shared `<data>/decode-profiles/`, then the built-ins, and passes the options under
  `analysers.levels.options` (`silent_rms_hz`, `bandwidth_hz`) to the built-in `levels` analyser.
- **Read-only.** A project whose `workbench` range excludes the running version opens read-only: Start is disabled
  with "made for workbench <range>, this is <version>", and the server refuses to start a run.

Built-in blocks (the five analysers, `bk4819-2fsk@1`, the step catalogue) ship with the workbench and cannot be
changed by a project. Custom blocks (a project's own analysers, python tests, decode profiles and actions) live in the
project folder, each with a sidecar `.md` where it is code. Nothing a project holds is run when it loads.

## Server

| Route | Purpose |
| --- | --- |
| `GET /api/projects` | The built-in project and every registered one: `{id, name, path, builtin, current, selectable, valid, read_only, reason, errors, warnings, last_used, run_count}`. |
| `GET /api/projects/{id}` | The parsed manifest, timelines, analysers with their sidecar text, tests (python ones with sidecar text), actions, decode profile files, the validation report and the raw `README.md`. |
| `POST /api/projects/current` | `{id}`: make a project current. 404 for an unknown id, 409 when it does not load or a run is recording. |

`GET /api/projects/{id}/doc` renders a project's `.md` files and the built-in analysers' to safe HTML (see the
[Project view](project-view.md)); the detail also carries `builtin_analysers`, `decode_profile_rows`, `env_set`
(names only, never values) and `files`.

The `project` state part is `{id, name, read_only, reason, workbench, firmware, frequencies, markers, changed_on_disk}`.

## Known gaps

- Self-test results are not there yet (the view has the slot). The firmware pin says "checked by" only while a run is current.
- An action's `results` file is stored and validated but not read yet. Custom analysers run (see
  [plugins](../plugins/README.md)); checks and actions run (see [actions](../actions/README.md)).
- The snapshot keeps hashes of the block files, not their contents; a project-local decode profile edited after a run
  is read in its new form when that run is re-analysed.
- Expressions (`pass`, `warn`, `count`, `applies`) are stored as text and not checked for syntax yet.
- A project registered by path that moves or is deleted stops loading; its row stays in the list, marked, until it is
  removed.
