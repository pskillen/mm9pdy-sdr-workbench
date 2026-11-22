// The pure parts of the verdict views: how a vote and the counts read, and the order votes come in. No DOM, so Node
// can test them.
const RANK = { fail: 0, warn: 1, unrated: 2, pass: 3 };

// "fail: seq-increments: seq 14, expected 13", the way a vote reads on the page and in the export. An error is never
// a verdict about the radio, so it reads "error: ..." and is styled apart.
export function voteText(vote) {
  return `${vote.status === "ok" ? vote.verdict : vote.status}: ${vote.source}: ${vote.reason}`;
}

// Worst first; errors last, because they say nothing about the radio.
export function byWorst(a, b) {
  const ra = a.status === "ok" ? (RANK[a.verdict] ?? 4) : 5;
  const rb = b.status === "ok" ? (RANK[b.verdict] ?? 4) : 5;
  return ra - rb;
}

function plural(count, word) {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

// "1 pass · 0 warn · 1 fail · 0 unrated · 2 analyser errors". Errors are counted apart: they are never a verdict.
export function countsText(counts, errors) {
  const parts = ["pass", "warn", "fail", "unrated"].map((name) => `${counts?.[name] ?? 0} ${name}`);
  if (errors?.analysers) parts.push(plural(errors.analysers, "analyser error"));
  if (errors?.tests) parts.push(plural(errors.tests, "test error"));
  return parts.join(" · ");
}

// A key-up clipped when more than 1 % of its I/Q bytes sit at the rails: "clip 5.2 %". `frac` is `values.clip_frac`.
export const CLIP_WARNING = 0.01;

export function isClipped(frac) {
  return typeof frac === "number" && frac > CLIP_WARNING;
}

export function clipText(frac) {
  return `clip ${(frac * 100).toFixed(1)} %`;
}

// The run summary line: "3 key-ups clipped" (null when none did). Superseded key-ups do not count.
export function clippedSummary(keyups) {
  const count = (keyups ?? []).filter((row) => !row.superseded && isClipped(row.values?.clip_frac)).length;
  return count === 0 ? null : `${count} key-up${count === 1 ? "" : "s"} clipped`;
}
