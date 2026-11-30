# Browser interface

**Status:** In progress

The workbench serves an authenticated browser shell with the current project, connection status and controls for
pairing and signing out devices. See the [browser guide](../../guide/browser.md) for setup and everyday use.

## Page and layout

- `web/app.js` registers hash routes. Desktop has Bench, Project, Runs, Compare and Catalog. At widths up to 700 px the
  bottom bar offers Steps, Live, Results, Project, Runs and Catalog (see [catalog](../catalog/README.md)). A route may carry a query: `#/runs?open=<project>/<id>`
  shows a past run and `#/compare?a=...&b=...` a comparison (see [results review](../results-review/README.md)).
  The Project view shows the current project and takes `#/project?section=<name>`
  (see [the Project view](../projects/project-view.md)). The pins line (workbench range and firmware pin, with the
  read-only and changed-on-disk banners) sits under the state band on the Bench.
- The desktop header carries the **project chip** (`web/views/project-chip.js`): the current project's name, a
  read-only or "changed on disk" badge and the firmware pin, and a menu of registered projects with their valid,
  warning or read-only marks and the `projects add` hint. The phone header
  fits on one row: app name, connection status, Demo chip in demo mode and device menu. The project name, its
  pins and a **Switch project** select are at the top of that menu. Pair phone is available in the desktop header.
  See [projects](../projects/README.md).
- The Bench shows the recording state band above two rows. Run and Live share the upper row in a 60/40 split,
  with Results and Inspector below (in review the live columns step aside and the two share the width, about
  60/40). On a phone the state band sticks to the top while scrolling and the selected
  tab fills the content area. The Run panel is the guided Ready card when the project has a timeline,
  otherwise the free-run form; a recorder error card replaces either.
  See [Recording](../recording/README.md) for capture controls and state.
- `web/styles.css` follows the system light or dark preference and defines colours for the idle, recording, on-air
  and error states.
- `web/state.js` exposes connection, state and presence signals. Result components receive immutable analysis
  revision objects as props and append list items by stable ID. Keep their rendering independent of live signals.

## Browser modules

The page uses native ES modules with Preact, htm and Preact Signals. It runs directly from the shipped files in
`web/`. The import map in `web/index.html` points to local module builds. At app startup the server hashes the
import-map text and adds that SHA-256 to the page's Content Security Policy. The policy permits that inline
script and same-origin module files.

To update a library, select a stable release published at least two weeks ago. Extract the browser ESM files and
licence directly from the npm release archive. Record the archive URL, version and SHA-256 of each copied file
in [the vendor manifest](../../../web/vendor/VERSIONS.md). Update the import map when filenames change, restart the
server and run `scripts/check.sh --e2e`.

The server reads the page at app startup and serves scripts and styles with `Cache-Control: no-cache`.
`WORKBENCH_WEB_DIR` overrides the asset directory. Restart the server after changing the HTML or its import map.

## Copying text

`web/clipboard.js` exports `copyText(text)`, called from a click. On a secure page it uses the Clipboard API; on an
insecure one (plain HTTP on the LAN) it tries the browser's copy command on a hidden text box; if that is refused it
opens a **Copy this reference** box with the text selected. The Catalog's Copy buttons and
[Copy unique reference](../copy-reference/README.md) both use it.

## WebSocket

The browser opens one socket at `/api/ws` and reconnects with a delay that grows from 250 ms to 8 s. Each client
has a separate queue of 200 frames. Overflow drops the oldest queued waterfall frames first and schedules one
`hello` snapshot at a time. A queue full of JSON discards incoming waterfall frames. If another JSON event
arrives while the queue is full of JSON, the server can reset the queue and send a fresh baseline.
Producers may call `Hub.publish`, `publish_state` and `publish_binary` from any thread while the hub is running.
Before the event loop drains those publications, the buffer keeps the latest update per state part and up to
200 of the newest waterfall frames.

| Message | Direction | Contents |
| --- | --- | --- |
| `hello` | Server to browser | Build details, sequences by stream, all state parts and this socket's `client_id`. |
| `state` | Server to browser | An incremental sequence and changed parts under `state`. Each part has `rev` and `value`. Updates are coalesced to at most ten messages per second. |
| `hi` | Browser to server | A `device` value of Desktop or Phone, based on viewport width or the browser's device hint. |
| `resume` | Browser to server | Last known sequences in `seq`. The server replies with a fresh `hello` snapshot. |
| `library` | Server to browser | `{change, runs}` after a run was renamed, deleted or cleared; the Runs list refreshes on it (see [library](../results-review/library.md)). It carries no results. |

The `server` part has build details and the demo flag. The `project` part describes the current project (id, name,
read-only flag and reason, firmware pin, frequencies, markers and `changed_on_disk`); see
[projects](../projects/README.md). The `presence` part holds a `devices` list with each
socket's ID, label, connection time (`since`) and heartbeat time (`last_seen`). Presence updates on connect,
identification and disconnect, and refreshes every five seconds. Token rotation closes sockets bearing the
revoked token with code 4401 on the one-second token check. See [LAN access](../lan-access/README.md) for
request authentication.

## Manual verification

Run the workbench in a temporary data directory with a free port.

```bash
D=$(mktemp -d)
.venv/bin/sdr-workbench --config "$D/config.json" --data "$D" serve --port 0
```

Open the printed pairing URL. Check that the header reads **Connected: this browser**, then switch the system
appearance between light and dark.
Resize the browser to 390 px and check that the state band and bottom tabs fit. To capture all three layouts,
run `.venv/bin/python scripts/demo_shot.py shell --out <directory>`.

## Known gaps

Results, the Inspector, Runs and Compare are described in [results review](../results-review/README.md); the Project
view in [projects](../projects/project-view.md).
