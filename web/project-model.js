// Pure helpers for the Project view: no DOM, no signals, so they can be tested under Node.

// The block icons and names a timeline step shows. The run rail (a later phase) reuses these.
export const BLOCKS = {
  prompt: ["▸", "Prompt"],
  timer: ["◷", "Timer"],
  input: ["✎", "Input"],
  "set-tags": ["#", "Set tags"],
  check: ["✓", "Check"],
  action: ["⚙", "Action"],
  analyse: ["∑", "Analyse"],
};

export function blockIcon(block) {
  return BLOCKS[block] ?? ["•", block ?? "Step"];
}

// Steps in order, grouped by their display-only `group`: a run of steps with the same group is one entry; steps with
// no group stay single entries. Returns [{group: string|null, steps: [...]}].
export function groupSteps(steps) {
  const out = [];
  for (const step of steps ?? []) {
    const group = step.group ?? null;
    const last = out[out.length - 1];
    if (group !== null && last && last.group === group) last.steps.push(step);
    else out.push({ group, steps: [step] });
  }
  return out;
}

// What a step adds beside its text, as short plain strings.
export function stepFacts(step) {
  const facts = [];
  if (step.block === "timer") facts.push(`${step.seconds} s`);
  if (step.block === "timer" && step.auto_start) facts.push("starts by itself");
  if (step.block === "timer" && step.auto_advance) facts.push("moves on at zero");
  if (step.block === "prompt" && step.expect) facts.push(`expects ${step.expect.keyups} key-up${step.expect.keyups === 1 ? "" : "s"}`);
  if (step.block === "prompt" && step.auto_advance) facts.push(`moves on ${step.advance_after_s ?? 2} s after the key-up${step.expect?.keyups === 1 ? "" : "s"}`);
  if (step.block === "action" || step.block === "check") facts.push(`runs ${step.action}`);
  if (step.block === "action" && step.cue_s != null) {
    facts.push(`cue at ${step.cue_s} s${step.cue_text ? ` “${step.cue_text}”` : ""}`);
  }
  if (step.block === "action" && step.confirm) facts.push("asks first");
  if (step.block === "input") {
    facts.push(`${step.fields.map((field) => field.name).join(", ")} · bound to ${step.bind}`);
  }
  if (step.block === "set-tags") {
    if (step.tags) facts.push(Object.entries(step.tags).map(([key, value]) => `${key}=${value}`).join(" "));
    if (step.choose) facts.push("choose " + Object.keys(step.choose).join(", "));
    if (step.silent) facts.push("silent");
  }
  if (step.block === "analyse") {
    const named = [...(step.analysers ?? []), ...(step.tests ?? [])];
    facts.push(named.length ? named.join(", ") : "everything");
  }
  return facts;
}

export function recordingWindow(recording) {
  if (!recording) return "";
  const parts = [`from ${recording.from ?? "start"}`, `to ${recording.to ?? "end"}`];
  parts.push(recording.stop_after_s ? `stop after ${recording.stop_after_s} s` : "stop at once");
  parts.push(`max ${recording.max_s ?? 3600} s`);
  return parts.join(" · ");
}

// An argv element as segments, so `{run_dir}`-style placeholders can be highlighted:
// "{run_dir}/pull" -> [{text: "{run_dir}", ph: true}, {text: "/pull", ph: false}].
export function argvSegments(arg) {
  const out = [];
  let last = 0;
  for (const match of String(arg).matchAll(/\{[A-Za-z0-9_.-]+\}/g)) {
    if (match.index > last) out.push({ text: arg.slice(last, match.index), ph: false });
    out.push({ text: match[0], ph: true });
    last = match.index + match[0].length;
  }
  if (last < arg.length || out.length === 0) out.push({ text: arg.slice(last), ph: false });
  return out;
}

export function appliesText(applies) {
  if (!applies) return "every key-up";
  const parts = [];
  if (applies.scope === "run") parts.push("the whole run");
  if (applies.scope === "keyup") parts.push("each key-up");
  if (applies.tags) parts.push("tags " + Object.entries(applies.tags).map(([key, value]) => `${key}=${value}`).join(" "));
  if (applies.steps) parts.push("steps " + applies.steps.join(", "));
  if (applies.markers) parts.push("markers " + applies.markers.join(", "));
  return parts.length ? parts.join(" · ") : "every key-up";
}

export function formatBandwidth(hz) {
  if (hz == null) return "";
  return hz >= 1000 ? `${Number((hz / 1000).toFixed(3))} kHz` : `${hz} Hz`;
}

// The pins line: whether the running workbench is inside the project's range, from the state part the server
// publishes (`read_only` and `reason` come from the same check, so the page never re-implements the range test).
export function pinState(project, running) {
  if (!project) return null;
  const range = project.workbench ?? null;
  const firmware = project.firmware ?? null;
  return {
    range,
    running: running ?? null,
    ok: !project.read_only,
    reason: project.read_only ? (project.reason ?? "the workbench version is outside its range") : null,
    firmware: firmware && {
      text: `${firmware.name} ${firmware.expects}`,
      detail: [firmware.commit, firmware.note].filter(Boolean).join(", "),
    },
    changed: Boolean(project.changed_on_disk),
  };
}

// A section is valid in the address only if it is one we show; anything else opens the first.
export function pickSection(wanted, sections) {
  return sections.includes(wanted) ? wanted : sections[0];
}

// Current project first, followed by projects used within the past seven days.
export const RECENT_PROJECT_DAYS = 7;
export function recentProjects(rows, now = Date.now()) {
  return [...(rows ?? [])].filter((row) => row.current || (row.last_used &&
    Number.isFinite(Date.parse(row.last_used)) && now - Date.parse(row.last_used) < RECENT_PROJECT_DAYS * 86400000))
    .sort((a, b) => Number(Boolean(b.current)) - Number(Boolean(a.current)) || (Date.parse(b.last_used) || 0) - (Date.parse(a.last_used) || 0));
}
export function relativeProjectTime(value, now = Date.now()) {
  if (!value || !Number.isFinite(Date.parse(value))) return "never";
  const seconds = Math.max(0, Math.floor((now - Date.parse(value)) / 1000));
  if (seconds < 60) return "just now";
  for (const [unit, size] of [["year", 31536000], ["month", 2592000], ["day", 86400], ["hour", 3600], ["minute", 60]]) {
    const n = Math.floor(seconds / size);
    if (n) return `${n} ${unit}${n === 1 ? "" : "s"} ago`;
  }
  return "just now";
}
