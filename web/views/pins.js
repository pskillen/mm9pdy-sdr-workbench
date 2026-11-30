import htm from "htm";
import { h } from "preact";
import { pinState } from "../project-model.js";
import { firmwareChecked } from "../run-model.js";
import { runSteps, serverState } from "../state.js";

const html = htm.bind(h);

// The pins line: which workbench the project was made for against the one running, and the firmware build it
// expects. The firmware pin is recorded, and checked only by a project's own check step that uses `{firmware}`: once
// one has passed in this run (not overridden) the line says which and when; until then it says "shown only". Two
// banners follow (`part` picks the line, the banners, or both): a project outside its range is read-only with the
// reason, and a project edited on disk says the next run uses the new version.
export function Pins({ phone = false, part = "all" }) {
  const project = serverState.value.project?.value;
  const running = serverState.value.server?.value.version;
  const pin = pinState(project, running);
  if (!pin) return null;
  const run = serverState.value.run?.value;
  const checked = run && runSteps.value.run?.id === run.run.id ? firmwareChecked(runSteps.value.steps) : null;
  const line = part !== "banners";
  const banners = part !== "line";
  if (!line && !pin.changed && pin.ok) return null;
  return html`<section class="pins-block" aria-label=${line ? "Project pins" : "Project notices"}>
    ${line && html`<div class="pins">
      <span class=${"pin " + (pin.ok ? "pin-ok" : "pin-bad")}>
        <span class="pin-key">Workbench</span>
        ${pin.ok
          ? html`made for ${pin.range}, running ${pin.running} <span class="pin-mark" aria-label="in range">✓</span>`
          : html`made for ${pin.range}, running ${pin.running} <span class="pin-mark" aria-label="out of range">✗</span>`}
      </span>
      ${pin.firmware && html`<span class="pin">
        <span class="pin-key">Firmware</span>
        <b>${pin.firmware.text}</b>${pin.firmware.detail && html` (${pin.firmware.detail})`}
        ${checked
          ? html`<span class="pin-note pin-checked">checked by <b>${checked.id}</b> <span aria-label="passed">✓</span> at ${
            new Date(checked.at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>`
          : html`<span class="pin-note">shown only</span>`}
      </span>`}
      ${!pin.firmware && !phone && html`<span class="pin pin-quiet"><span class="pin-key">Firmware</span>not pinned</span>`}
    </div>`}
    ${banners && !pin.ok && html`<p class="banner banner-warn" role="alert">
      <b>Read-only:</b> ${pin.reason}. You can look around, but a run will not start until the project or the
      workbench is changed.</p>`}
    ${banners && pin.changed && html`<p class="banner banner-info" role="status">
      <b>Project changed on disk:</b> the next run uses the new version. A run already recording keeps the
      version it started with.</p>`}
  </section>`;
}
