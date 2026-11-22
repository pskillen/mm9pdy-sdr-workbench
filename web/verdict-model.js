// The pure parts of the verdict views: how a vote and the counts read, and the order votes come in. No DOM, so Node
// can test them.
const RANK = { fail: 0, warn: 1, pass: 2, unrated: 3 };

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
