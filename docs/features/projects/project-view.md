# The Project view

The **Project** tab shows everything in the current project (or a project chosen with Details on All projects), read from the project's own folder. It is read-only:
projects arrive as files (an agent writes them, `sdr-workbench projects add <folder>` registers them) and are never
edited from the browser. The view follows the server's current project, so it changes when any browser switches
project, when the folder changes on disk, and when a run start picks an edit up.

Source: `web/views/project.js` (the sections), `web/views/pins.js` (the pins line and banners),
`web/views/project-chip.js` (the switcher), `web/project-model.js` (pure helpers, tested under Node) and, on the
server, `src/workbench/server/project_view.py` and `src/workbench/markdown.py`.

## The switcher

The header chip (desktop) and the device menu's select (phone) list the current project and projects used in the last seven days. The All projects link opens the complete searchable list. Each row says **valid**, **valid, N warnings**, **read-only: <reason>**, or why it cannot be opened (its first
load problem in red). The list ends with the hint **Add a project: `sdr-workbench projects add <path>`** (there is no
path entry in the browser) and a link to the Project view. Picking a project makes it current for every browser;
the list is disabled with "Stop the run to switch project." while a run records.

## The pins line and its banners

The pins line sits at the top of the Bench page on a desktop, at the end of the **Steps** tab on a phone, and at
the top of the Project view:

- **Workbench:** the range the project was made for against the running version, with a green tick inside the range
  ("made for >=0.1,<0.2, running 0.1.3"), amber with a cross outside it. The server decides "inside"
  (`read_only` and `reason` in the `project` state part), so the page never re-implements the range test.
- **Firmware:** the pinned build (`name expects`, then `commit` and `note`) and **shown only**. The firmware pin is
  shown and recorded; a project may check it with its own check step, and until one has run the line says it is
  shown only. A project with no `firmware` block says "not pinned".
- A project outside its range opens read-only. A banner says **Read-only:** and the reason, and Start is disabled.
- **Project changed on disk:** the next run uses the new version. A run already recording keeps the version it
  started with. The banner clears when a run starts (which re-reads the folder) or the project is switched.

The Overview has a **Copy unique reference** button beside the project's id: it copies the project's id, name,
folder, runs folder and API path for an AI agent ([copy-reference](../copy-reference/README.md)).

## Sections

Desktop shows a section list at the left and one section at the right; a phone shows an accordion with one section
open. The open section is in the address (`#/project?section=timelines`), so a reload keeps it. The sections:

| Section | Shows |
| --- | --- |
| Overview | Name, description, id, folder, schema, workbench range, the validation report (every error and warning with its fix), and the rendered `README.md`. |
| Frequencies | Id, label, frequency and bandwidth of each; the `dongle` block, with a warning when gain is automatic (the tuner's AGC can clip). |
| Tags and markers | Each declared tag and its allowed values or pattern; markers 1 to 9 with their labels and tags. |
| Analysers | The five built-ins (badge **built-in**, always on, version and scope; the text loads when one is opened), then the project's own: version, enabled, options, timeout, its rendered `.md` and its last `sdr-workbench selftest` (passed, failed or timed out with the end of the output, when it ran, out of date, or "Self-test not run" with the command; `GET /api/projects/{id}` carries it as `selftest`). |
| Tests | Each test's id, kind, what it applies to, the `pass` and `warn` expressions or the python file, its `why`, and a python test's rendered `.md`. |
| Decode profiles | Each `name@version` the project names, where it resolves from (this project, the shared folder, built in, or not found) and its status (inferred or verified). |
| Timelines | Each timeline as a step list: its frequency and recording window, a **Run on the Bench** button (it opens the Bench on that timeline's Ready card and starts nothing; it is grey while a run records and in a read-only project), display groups collapsed (the first open), a block icon, the text, the hint and the block's own facts (timer seconds, expected key-ups, `cue_s` and `cue_text`, the action it runs, tags set, input fields). |
| Actions | Id, kind (action or check), the argv as one chip per argument with `{placeholders}` highlighted, the working folder, results file, timeout, and each environment **name** with **set** or **missing**. |
| Files | The project's `files/` folder (at most 500 files; symbolic links are left out). |

Environment values are never read into any response. The server only answers whether `os.environ` has a non-empty
value for each name an action lists; the page prints "LAB_SRC: set" or "LAB_SRC: missing".

## Markdown from projects

README and sidecar `.md` files are written by agents, so they are never trusted. The server renders them to an HTML
fragment (`src/workbench/markdown.py`, `markdown-it-py`, CommonMark plus tables) and the page inserts it:

- raw HTML is off, so `<script>` and `<img onerror=...>` show as text;
- only `http`, `https`, `mailto` and `#` links stay links (with `target=_blank` and `rel="noopener noreferrer
  nofollow"`); `javascript:`, `data:` and every other scheme, and relative paths, keep their text and lose the link;
- images are replaced by their alt text, so a document never makes the browser request an address;
- text over 300,000 characters is cut, and reads stop at 256 KiB (README) or 200,000 bytes (`.md` files).

The page's content security policy forbids inline script anyway; this is the second wall.

## Server

| Route | Purpose |
| --- | --- |
| `GET /api/projects/{id}/doc?path=<relative .md>` | The rendered HTML of a `.md` file inside the project folder (checked with `inside()`, must end in `.md`, symbolic links refused). 404 when it is missing or not allowed. |
| `GET /api/projects/{id}/doc?builtin=<name>` | The rendered sidecar of a built-in analyser (`levels`, `detector`, ...). Exactly one of `path` and `builtin` (else 400). |
| `GET /api/projects/{id}` | Also carries `builtin_analysers`, `decode_profile_rows`, `env_set` (name to true or false) and `files`. |

The `project` state part also carries `workbench` (the range) for the pins line.

## Known gaps

- Self-test results are not shown (the slot says "not run"; the API has the last result).
- The pins line says "shown only" for the firmware pin; a passing check step will add "checked by ... at ..." later.
- Timelines are read, not run: there is no run rail yet, so the step list is the only place they show.
- The step list's collapsed groups are static; there is no "current step" until timelines run.
- Relative links in a project's Markdown (for example to another `.md` in the folder) are not followed.
