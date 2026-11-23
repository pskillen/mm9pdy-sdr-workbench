import htm from "htm";
import { h } from "preact";
import { useEffect, useState } from "preact/hooks";
import { loadTests } from "../results-cache.js";
import { byWorst, voteText } from "../verdict-model.js";

const html = htm.bind(h);
// The words a chip shows: the verdict itself, never a bare colour.
export function VerdictChip({ status, title, className = "" }) {
  const shown = status ?? "none";
  return html`<span class=${`badge verdict verdict-${shown} ${className}`} title=${title}>${status ?? "—"}</span>`;
}

// Scroll the analyser card named `name` into view and open it (the compact cards are folded). The card is found by
// its data-analyser attribute, so a name with no card on this page does nothing.
export function showCard(name) {
  // An action's vote is sourced "rx_chain (action, step rxchain)": its card is named rx_chain.
  const wanted = CSS.escape(String(name).split(" (")[0]);
  const card = document.querySelector(`.inspector [data-analyser="${wanted}"], .run-cards [data-analyser="${wanted}"]`);
  if (!card) return;
  if (card.tagName === "DETAILS") card.open = true;
  card.scrollIntoView({ block: "nearest" });
  card.classList.remove("acard-flash");
  void card.offsetWidth; // restart the highlight if it is pressed twice
  card.classList.add("acard-flash");
}

// One vote as a line: "fail: source: reason (key-up 7)". A key-up number selects that key-up in the list and the
// inspector; the analysers the vote read are links that scroll to their cards ("decided by").
export function Vote({ vote, onSelect }) {
  const failed = vote.status !== "ok";
  const kind = failed ? "error" : vote.verdict;
  const refs = (vote.refs ?? []).filter((ref) => Number.isInteger(ref));
  return html`<li class=${`vote vote-${kind}`} data-vote=${vote.source} title=${voteText(vote)}>
    <${VerdictChip} status=${failed ? "error" : vote.verdict} />
    <span class="vote-line">
      <span class="vote-text">${failed ? vote.status : vote.verdict}: ${vote.kind === "analyser"
        ? html`<button type="button" class="link-button vote-source" onClick=${() => showCard(vote.source)}>${vote.source}</button>`
        : html`<span class="vote-source">${vote.source}</span>`}: ${vote.reason}</span>
      ${refs.length > 0 && html` (key-up${refs.length > 1 ? "s" : ""} ${refs.map((ref, i) => html`${i > 0 && ", "}<button type="button" class="link-button vote-ref" data-ref=${ref}
        onClick=${() => onSelect?.(ref)}>${ref}</button>`)})`}
    </span>
    ${vote.kind === "test" && (vote.reads ?? []).length > 0 && html`<span class="vote-reads">reads ${vote.reads.map((name, i) => html`${i > 0 && ", "}<button type="button" class="link-button" data-reads=${name}
      onClick=${() => showCard(name)}>${name}</button>`)}</span>`}
    ${vote.why && html`<span class="vote-why">${vote.why}</span>`}
  </li>`;
}

// The verdict of one key-up and every vote behind it, for the top of the inspector: the worst vote with its source,
// then each vote. Reads the revision's tests file (immutable, cached) and no live signal. `n` is the key-up number.
export function KeyupVerdict({ run, rev, n, onSelect }) {
  const [state, setState] = useState(null);
  useEffect(() => {
    let live = true;
    setState(null);
    loadTests(run, rev).then((tests) => live && setState({ tests }), () => live && setState({ tests: null }));
    return () => { live = false; };
  }, [run, rev]);
  const entry = state?.tests?.keyups?.[String(n)];
  if (!entry) return null;
  if (entry.superseded) {
    return html`<section class="keyup-verdict" aria-label="Verdict"><p class="verdict-head"><${VerdictChip} status=${null} />
      <span class="muted">Set aside by a redo: no verdict, and it does not count in the run's.</span></p></section>`;
  }
  const roll = entry.verdict;
  const votes = [...entry.votes].sort(byWorst);
  return html`<section class=${`keyup-verdict keyup-verdict-${roll.verdict}`} aria-label="Verdict" data-verdict=${roll.verdict}>
    <p class="verdict-head">
      <${VerdictChip} status=${roll.verdict} />
      <strong class="verdict-word">${roll.verdict === "unrated" ? "Not rated" : roll.verdict}</strong>
      ${roll.sources.length > 0
        ? html`<span class="muted">decided by ${roll.sources.map((name, i) => html`${i > 0 && ", "}<b>${name}</b>`)}</span>`
        : html`<span class="muted">${roll.reason}</span>`}
    </p>
    ${votes.length > 0 && html`<ul class="votes" aria-label="Votes">${votes.map((vote, at) => html`<${Vote} key=${at + vote.source + vote.kind} vote=${vote} onSelect=${onSelect} />`)}</ul>`}
  </section>`;
}

// The votes on the run as a whole (a run-scope test, an action's own checks), worst first, below the run verdict. A
// key-up's votes are in its inspector. Nothing is shown when no vote was cast at run level.
export function RunVotes({ votes, onSelect }) {
  if (!votes || votes.length === 0) return null;
  const sorted = [...votes].sort(byWorst);
  return html`<ul class="votes run-votes" aria-label="Run votes">${sorted.map((vote, at) => html`<${Vote} key=${at + vote.source + vote.kind} vote=${vote} onSelect=${onSelect} />`)}</ul>`;
}
