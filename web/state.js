import { computed, effect, signal } from "@preact/signals";
import { mergeOutput } from "./run-model.js";

// Results stay put. Result components never read live signals (including state,
// presence, and any future waterfall or on-air signals). Pass immutable
// analysis revision objects as props and append list items by stable id.
export const conn = signal("connecting");
export const serverState = signal({});
export const browserId = signal(null);
// How this page's address signs in, from the socket hello: {auth: "token" | "cloudflare" | "off", public}.
// On the public address in cloudflare or off mode the gateway signs the page in, so it offers no pairing.
export const access = signal({ auth: "token", public: false });
export const presence = computed(() => serverState.value.presence?.value.devices ?? []);
export const liveRun = signal(null);
export const onAir = signal(false);
export const waterfallFrames = signal([]);
export const liveKeyups = signal([]);
// The newest "results" message and the revision the Results region shows. A notice never changes what is shown:
// the toast's Show button copies it to `shownResults`.
export const resultsNotice = signal(null);
export const shownResults = signal(null);
// The newest "library" message (a run was renamed, deleted or cleared, here or in another browser). The Runs list
// reads it to refresh itself; no result component does.
export const libraryNotice = signal(null);
// The one run this Bench shows, `{project, id}`. The Bench shows a run only while it records, and until New run or a
// project switch: it never loads an older run by itself. A reload or a phone that joins later starts with null.
export const benchRun = signal(null);
// Set when the selected project changed under this page (here or on another device): `{to, from, here}` with
// `{id, name}` for each project. The Bench was cleared; the notice says so and offers the way back.
export const switchNotice = signal(null);
export const analysisJob = computed(() => serverState.value.jobs?.value.analysis ?? null);
// What a check's or action's command has printed, by `"project/run|step uid"`: `{from, lines, gap, done, exit}` (see
// `mergeOutput`). The `job` messages with `lane: "action"` fill it; the step card reads the tail from the server when
// it opens late or a batch was missed.
export const actionOutput = signal({});
export function noteActionJob(message) {
  const key = `${message.run}|${message.step}`;
  actionOutput.value = { ...actionOutput.peek(), [key]: mergeOutput(actionOutput.peek()[key], message) };
}
// The key-up open in the inspector: `{run, rev, n, t0, t1, open}`. Not a live signal: only a click, a keypress or a
// Show changes it. `open` is the phone's "inspector is full width" flag.
export const selectedKeyup = signal(null);
// The key-up whose accepted edit should be reselected when its new revision is shown.
export const editSelection = signal(null);
// While the pending bar owns Re-analyse, hide the separate full-run action in the header.
export const pendingChoiceRun = signal(null);
// The current timeline run's step instances and typed answers (`GET /api/runs/current/steps`), kept by the run
// column and read by the key-up list's "typed" column. `inputs` is `[{step_uid, bind, t, values}]`.
export const runSteps = signal({ run: null, steps: [], inputs: [] });
// The live key-up the open input step is bound to (`live_id`), so the key-up list can mark it "typing now".
export const typingKeyup = signal(null);
export const screenDraft = computed(() => serverState.value.screens?.value ?? null);
// The server's wall clock minus this browser's, in ms, learned from the `now` in each run state message. Timers
// count against the server's `timer_end`, so a phone with a skewed clock still agrees with the server.
export let clockOffset = 0;
let lastRun = null;
effect(() => {
  const run = serverState.value.run?.value;
  if (run && run !== lastRun) {
    lastRun = run;
    if (typeof run.now === "number") clockOffset = run.now * 1000 - Date.now();
  }
});
