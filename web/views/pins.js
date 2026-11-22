import htm from "htm";
import { h } from "preact";
import { pinState } from "../project-model.js";
import { serverState } from "../state.js";

const html = htm.bind(h);

// The pins line: which workbench the project was made for against the one running, and the firmware build it
// expects. The firmware pin is shown and recorded only (a project may check it with its own check step; until one
// has run, the line says "shown only"). Two banners follow: a project outside its range is read-only with the
// reason, and a project edited on disk says the next run uses the new version.
export function Pins({ phone = false }) {
  const project = serverState.value.project?.value;
  const running = serverState.value.server?.value.version;
  const pin = pinState(project, running);
  if (!pin) return null;
  return html`<section class="pins-block" aria-label="Project pins">
    <div class="pins">
      <span class=${"pin " + (pin.ok ? "pin-ok" : "pin-bad")}>
        <span class="pin-key">Workbench</span>
        ${pin.ok
          ? html`made for ${pin.range}, running ${pin.running} <span class="pin-mark" aria-label="in range">✓</span>`
          : html`made for ${pin.range}, running ${pin.running} <span class="pin-mark" aria-label="out of range">✗</span>`}
      </span>
      ${pin.firmware && html`<span class="pin">
        <span class="pin-key">Firmware</span>
        <b>${pin.firmware.text}</b>${pin.firmware.detail && html` (${pin.firmware.detail})`}
        <span class="pin-note">shown only</span>
      </span>`}
      ${!pin.firmware && !phone && html`<span class="pin pin-quiet"><span class="pin-key">Firmware</span>not pinned</span>`}
    </div>
    ${!pin.ok && html`<p class="banner banner-warn" role="alert">
      <b>Read-only:</b> ${pin.reason}. You can look around, but a run will not start until the project or the
      workbench is changed.</p>`}
    ${pin.changed && html`<p class="banner banner-info" role="status">
      <b>Project changed on disk:</b> the next run uses the new version. A run already recording keeps the
      version it started with.</p>`}
  </section>`;
}
