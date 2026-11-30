import htm from "htm";
import { h } from "preact";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { blockIcon } from "../project-model.js";
import { fillTags, isCurrent, railEntries, railStatus, typedLine } from "../run-model.js";
import { captureTime } from "./keyup-strip.js";

const html = htm.bind(h);

const MARK = {
  done: "✓", skipped: "⤼", active: "●", pending: "○", overridden: "↺", aborted: "✕", failed: "✗", timeout: "⏱", bypassed: "⚠",
};
const WORD = {
  done: "done", skipped: "skipped", active: "now", pending: "to do", overridden: "redone", aborted: "aborted",
  failed: "failed", timeout: "timed out", bypassed: "check overridden",
};

// "Overridden from Phone: the link probe is flaky": what the owner said when they let a failed check pass.
const bypassNote = (inst) => `Overridden${inst.override?.device ? " from " + inst.override.device : ""}: ${inst.override?.note ?? ""}`;

function Row({ row, tags, inputs, compact, ready }) {
  const status = railStatus(row.inst);
  const [icon, name] = blockIcon(row.step.block);
  const answer = row.step.block === "input" && row.inst ? typedLine(inputs.find((item) => item.step_uid === row.inst.uid)?.values) : "";
  return html`<li class=${"rail-row rail-" + status} aria-current=${isCurrent(row.inst) ? "step" : undefined}
    data-active=${isCurrent(row.inst) ? "1" : undefined}>
    <span class="rail-mark" role="img" aria-label=${WORD[status]}
      title=${status === "bypassed" ? bypassNote(row.inst) : undefined}>${MARK[status]}</span>
    <span class="rail-n">${row.number}</span>
    <span class="rail-block" title=${name}>${compact ? icon : name}</span>
    <span class="rail-text">${fillTags(row.step.text, tags)}</span>
    ${row.redone > 0 && html`<span class="rail-redone">redone ${row.redone}</span>`}
    ${answer && html`<span class="rail-answer">${answer}</span>`}
    ${status === "bypassed" && row.inst.override?.note && html`<span class="rail-answer">${row.inst.override.note}</span>`}
    ${!ready && row.inst?.t_start != null && html`<time class="rail-time">${captureTime(row.inst.t_start)}</time>`}
  </li>`;
}

// "All steps": the whole timeline, groups folded, the current step kept in view. It takes the column's remaining
// height and fades at the bottom.
export function Rail({ steps, instances, inputs, tags, phone, ready }) {
  const entries = useMemo(() => railEntries(steps, instances), [steps, instances]);
  const [toggled, setToggled] = useState({});
  const box = useRef(null);
  const currentUid = [...instances].reverse().find(isCurrent)?.uid;

  // Keep the current row in the scroller (not the page) when the step changes.
  useEffect(() => {
    const list = box.current;
    const row = list?.querySelector("[data-active]");
    if (!list || !row) return;
    const top = row.offsetTop - list.offsetTop;
    if (top < list.scrollTop + 8 || top + row.offsetHeight > list.scrollTop + list.clientHeight - 24) {
      list.scrollTop = Math.max(0, top - list.clientHeight / 3);
    }
  }, [currentUid, entries.length]);

  if (!steps.length) return null;
  return html`<section class=${"panel rail-panel" + (ready ? " rail-ready" : "")} aria-label=${ready ? "Steps" : "All steps"}>
    ${ready ? html`<h2>Steps <small>what this run will ask you to do</small></h2>`
      : html`<h2>All steps <small>groups fold · times on the capture clock</small></h2>`}
    <div class="rail-scroll" ref=${box}>
      <ol class="rail-list">${entries.map((entry) => {
        if (!entry.folded) return html`<${Row} key=${entry.key} row=${entry.rows[0]} tags=${tags} inputs=${inputs} compact=${phone} ready=${ready} />`;
        const open = ready || (toggled[entry.key] ?? entry.active);
        const state = entry.active ? "active" : entry.done === entry.rows.length ? "done" : entry.done ? "active" : "pending";
        return html`<li key=${entry.key} class=${"rail-group rail-" + state}>
          <button type="button" class="rail-group-head" aria-expanded=${open}
            onClick=${() => setToggled((old) => ({ ...old, [entry.key]: !open }))}>
            <span class="rail-twist" aria-hidden="true">${open ? "▾" : "▸"}</span>
            <span class="rail-group-name">${entry.group}</span>
            <span class="rail-count">${entry.done} / ${entry.rows.length}</span>
          </button>
          ${open && html`<ol class="rail-list rail-inner">${entry.rows.map((row) =>
            html`<${Row} key=${row.step.id} row=${row} tags=${tags} inputs=${inputs} compact=${phone} ready=${ready} />`)}</ol>`}
        </li>`;
      })}</ol>
    </div>
  </section>`;
}
