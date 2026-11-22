import htm from "htm";
import { h } from "preact";
import { blockIcon } from "../project-model.js";

const html = htm.bind(h);

// The next three steps, and how many more follow them.
export function UpNext({ run }) {
  const items = run.up_next;
  if (!items.length) return null;
  const more = run.total - run.index - 1 - items.length;
  return html`<section class="panel up-next" aria-label="Up next">
    <h2>Up next <small>the next ${items.length === 1 ? "step" : items.length + " steps"}</small></h2>
    <ol>${items.map((item, offset) => {
      const [, name] = blockIcon(item.block);
      return html`<li key=${item.step_id}>
        <span class="up-n">${run.index + 2 + offset}</span><span class="up-block">${name}</span>
        <span class="up-text">${item.text}</span>${item.group && html`<span class="up-group">${item.group}</span>`}
      </li>`;
    })}</ol>
    ${more > 0 && html`<p class="up-more">then ${more} more</p>`}
  </section>`;
}
