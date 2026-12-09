// Pure helpers for the Run column: no DOM, no signals.

// "Radio {radio} sends" with the tags in force. A name with no value stays as written.
export function fillTags(text, tags) {
  return String(text ?? "").replace(/\{([A-Za-z0-9_-]+)\}/g, (whole, name) => (tags?.[name] === undefined ? whole : tags[name]));
}

// What the owner typed for one step instance, as one short line: "Good · 73". Empty values are left out.
export function typedLine(values) {
  return Object.values(values ?? {}).filter((value) => value !== "" && value !== null && value !== undefined)
    .map(String).join(" · ");
}

// The typed answer to each key-up: for a key-up `{t0, t1}`, the answer whose bound time falls inside it.
export function typedFor(row, inputs) {
  const found = (inputs ?? []).find((item) => item.bind === "keyup" && item.t != null && item.t >= row.t0 && item.t <= row.t1);
  return found ? typedLine(found.values) : "";
}

// A key-up prompt's pending move: waiting for its key-ups, counting down, or paused while the radio is keyed.
export function advanceText(current, nowMs) {
  if (current.advance_at != null) return `Moving on in ${Math.max(0, current.advance_at - nowMs / 1000).toFixed(1)} s`;
  if (current.advance_left != null) return `Paused while the radio is keyed · ${current.advance_left.toFixed(1)} s left`;
  const n = current.expect?.keyups ?? 0;
  return `Moves on ${current.advance_after_s} s after ${n === 1 ? "the key-up" : `key-up ${n} of ${n}`}`;
}

// --- check and action steps ---

const ANSI = /\u001b\[[0-9;?]*[A-Za-z]/g;
export const OUTPUT_LINES = 200;

// A line of command output as the console shows it: colour codes and carriage returns out.
export function plainLine(line) {
  return String(line ?? "").replace(ANSI, "").replace(/\r/g, "");
}

// The console's lines for one step: `{from, lines, gap, done, exit}` where `from` is the number of the first line held.
// A `job` message `{from_line, lines, exit?}` extends them. A message that starts after the lines held means some were
// missed (the socket dropped): `gap` says to read the tail again. Lines already held are dropped, so a tail read and the
// live batches can overlap without doubling anything.
export function mergeOutput(held, message, limit = OUTPUT_LINES) {
  const old = held ?? { from: 0, lines: [], gap: false, done: false, exit: null };
  const end = old.from + old.lines.length;
  if (message.from_line > end) return { ...old, gap: true };
  const fresh = message.lines.slice(Math.max(0, end - message.from_line));
  const all = [...old.lines, ...fresh];
  const cut = Math.max(0, all.length - limit);
  const done = old.done || "exit" in message;
  return { from: old.from + cut, lines: all.slice(cut), gap: false, done, exit: "exit" in message ? message.exit : old.exit };
}

// The result of reading the tail (`GET …/output`) against what the socket already delivered: keep whichever runs later.
export function adoptTail(held, body) {
  const tail = { from: body.from_line, lines: body.lines, gap: false, done: body.status !== "running", exit: body.exit ?? null };
  if (held && held.from + held.lines.length > tail.from + tail.lines.length) return { ...held, gap: false };
  return tail;
}

// The scale of the action clock's bar (Q18): how long this step took the last time (`trackS`), else 60 s, stretched when
// the action runs longer and kept wide enough to show the cue. No new project field.
export function clockScale({ trackS, cue, elapsed }) {
  const base = trackS > 0 ? trackS : 60;
  let total = Math.max(base, cue != null ? cue * 1.5 : 0);
  if (elapsed > total * 0.95) total = Math.ceil((elapsed * 1.1) / 10) * 10;
  const stretched = total > Math.max(base, cue != null ? cue * 1.5 : 0);
  return { total, note: trackS > 0 && !stretched ? `scale: last time ${trackS} s` : `scale: ${total} s` };
}

// The label of the cue tick (Q19): the step's `cue_text` with the time, else "cue · 5 s".
export function cueLabel(cueText, cue) {
  const seconds = Number.isInteger(cue) ? String(cue) : cue.toFixed(1);
  return `${cueText || "cue"} · ${seconds} s`;
}

// The newest check of this run that passed (not overridden) and had `{firmware}` in its command: `{id, at}`, or null.
// `at` is the server's wall clock in seconds when it finished.
export function firmwareChecked(steps) {
  const found = [...(steps ?? [])].reverse().find((item) => item.block === "check" && item.status === "done"
    && item.action?.firmware && item.action?.status === "ok");
  return found ? { id: found.step_id, at: found.wall_end } : null;
}

// The latest attempt of the step the run is on: active, or failed or timed out and waiting for Redo, Skip or Override.
export function isCurrent(inst) {
  return ["active", "failed", "timeout"].includes(inst?.status);
}

// The status the rail shows for a step instance. The engine's statuses are pending, active, done, skipped, failed,
// timeout, aborted and overridden, which is two things: a redone attempt, and (with an `override` record) a check
// the owner let pass. The second is "bypassed" here.
export function railStatus(inst) {
  const status = inst?.status ?? "pending";
  return status === "overridden" && inst.override ? "bypassed" : status;
}

// The timeline's steps in order, each with its latest attempt (`inst`) and how many attempts were redone, then
// folded into the rail's entries: a run of two or more consecutive steps with the same `group` is one entry.
export function railEntries(steps, instances) {
  const rows = (steps ?? []).map((step, index) => {
    const mine = (instances ?? []).filter((item) => item.step_id === step.id);
    const inst = mine.at(-1) ?? null;
    return { step, number: index + 1, inst, redone: Math.max(0, mine.length - 1) };
  });
  const entries = [];
  for (const row of rows) {
    const group = row.step.group ?? null;
    const last = entries.at(-1);
    if (group !== null && last && last.group === group) last.rows.push(row);
    else entries.push({ group, rows: [row] });
  }
  return entries.map((entry, index) => {
    const folded = entry.group !== null && entry.rows.length > 1;
    return {
      ...entry,
      key: `${entry.group ?? "-"}@${entry.rows[0].number}`,
      index,
      folded,
      done: entry.rows.filter((row) => ["done", "skipped", "bypassed"].includes(railStatus(row.inst))).length,
      active: entry.rows.some((row) => isCurrent(row.inst)),
    };
  });
}

// --- the Ready card ---

// What a timeline holds, for the line above its steps: the step count, the key-ups its prompts expect, its questions.
export function timelineFacts(steps) {
  const list = steps ?? [];
  let keyups = 0;
  let questions = 0;
  for (const step of list) {
    if (step.block === "prompt" && step.expect) keyups += Number(step.expect.keyups) || 0;
    if (step.block === "input") questions += 1;
  }
  return { steps: list.length, keyups, questions };
}

// "7 steps · 2 key-ups · 1 question": a part is left out at 0, the steps are always said.
export function factsLine(facts) {
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
  const parts = [plural(facts.steps, "step", "steps")];
  if (facts.keyups) parts.push(plural(facts.keyups, "key-up", "key-ups"));
  if (facts.questions) parts.push(plural(facts.questions, "question", "questions"));
  return parts.join(" · ");
}

// Where the Bench's run stands on its results, for the "what next" cards: `analysing` while its analysis is queued or
// running; `ready` when a revision newer than the one on screen was announced; `shown` when the newest known revision
// is on screen; else `none`. `job` is the analysis job, `notice` the last "results updated", `shown` what Results
// shows, `key` the run as "project/id".
export function resultsOffer({ job, notice, shown, key }) {
  if (!key) return { state: "none", rev: null };
  if (job && job.run === key && ["queued", "running"].includes(job.status)) return { state: "analysing", rev: null };
  if (notice && notice.run === key && !(shown && shown.run === key && shown.rev === notice.rev)) {
    return { state: "ready", rev: notice.rev };
  }
  if (shown && shown.run === key) return { state: "shown", rev: shown.rev };
  return { state: "none", rev: null };
}
