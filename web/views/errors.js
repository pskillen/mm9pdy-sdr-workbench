import htm from "htm";
import { h } from "preact";

const html = htm.bind(h);

export function RecorderError({ message, retry, edit, retryDisabled, editDisabled }) {
  const busy = message.startsWith("Dongle busy");
  const disk = /disk/i.test(message);
  return html`<div class="recorder-error">
    <h3 role="alert">${message}</h3>
    ${busy ? html`
      <p>Close any SDR program using the dongle, such as SDR# or gqrx. Stop rtl_tcp or rtl_sdr if either is running.</p>
      <p>If nothing else is running, unplug the dongle, wait a moment and plug it back in. Then try again.</p>
    ` : html`<p>${disk
      ? "Check the free disk space and the workbench recording cap before trying again."
      : /dongle/i.test(message)
        ? "Check that the dongle is plugged in, then reconnect it and try again."
        : "Check the dongle and the recording settings, then try again."}</p>`}
    <div class="recorder-error-actions">
      <button class="primary" type="button" onClick=${retry} disabled=${retryDisabled}>Try again</button>
      <button type="button" onClick=${edit} disabled=${editDisabled}>Edit settings</button>
    </div>
  </div>`;
}
