import htm from "htm";
import { h } from "preact";
import { analysisJob, onAir, shownResults } from "../state.js";
import { recorderSource, sampleRate, tuningOffset, useCapture } from "./freerun.js";
import { WaterfallStrip } from "./live.js";

const html = htm.bind(h);

function clock(seconds) {
  if (seconds == null) return "––:––";
  const total = Math.floor(seconds);
  return [Math.floor(total / 60), total % 60].map((part) => String(part).padStart(2, "0")).join(":");
}

function size(bytes) {
  if (bytes >= 2 ** 30) return `${(bytes / 2 ** 30).toFixed(1)} GiB`;
  if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(2)} MB`;
  if (bytes >= 1e3) return `${(bytes / 1e3).toFixed(0)} kB`;
  return `${bytes} B`;
}

function mhz(hz) {
  return `${(hz / 1e6).toFixed(3)} MHz`;
}

export function Band({ phone }) {
  const { active, analyse, attempt, connected, current, defaults, error, issue, pending, recorder, stopPending, recording,
    showError, state, stop } = useCapture();
  const job = analysisJob.value;
  const failed = state === "error";
  const stopped = state === "idle" && current?.state === "stopped";
  const transmitting = active && connected && onAir.value && state !== "stopping";
  const bandColor = transmitting ? "on-air" : failed ? "error" : active ? "recording" : "idle";
  const title = transmitting ? "ON AIR" : { idle: "IDLE", starting: "STARTING", recording: "LISTENING", stopping: "STOPPING",
    error: "NOT RECORDING" }[state];
  const run = active || failed || stopped ? current : null;
  const frequency = run?.frequency_hz ?? (failed ? attempt?.frequency : null) ?? defaults?.frequency_hz;
  const offset = run?.dongle?.offset_hz ?? defaults?.offset_hz;
  const bytes = stopped ? current.bytes : recording?.bytes;
  const elapsed = stopped ? current.seconds : failed && !bytes ? null : recording?.elapsed_s;
  const disk = recording?.disk;
  const source = stopped ? current.recorder.source : recorder?.source;
  const clip = stopped ? current.rec?.clip_frac_1s : recorder?.clip_frac_1s;
  const gap = stopped && current.gaps.length ? {
    ok: false, missing_s: current.gaps.reduce((sum, item) => sum + item.missing_samples, 0) / current.dongle.sample_rate,
    at_s: current.gaps.at(-1).at_s, count: current.gaps.length,
  } : recorder?.gapless;
  const runKey = run && `${run.project}/${run.id}`;
  const analysing = job && job.run === runKey && ["queued", "running"].includes(job.status);
  const analysisFailed = job && job.run === runKey && job.status === "error";
  const name = run?.label || run?.id || recording?.run?.id || (failed && attempt?.label);

  return html`<div class=${phone && active ? "band-stack with-waterfall" : "band-stack"}>
  <section class=${"band band-" + bandColor} aria-label="Recording status">
    <div class="band-mode">
      <div class="band-title"><strong role="status">${title}</strong>
        ${(state === "recording" || transmitting) && html`<span class="band-chip">REC</span>`}
        ${stopped && html`<span class="band-chip">STOPPED</span>`}
      </div>
      ${frequency != null && html`<div>${typeof frequency === "number" ? mhz(frequency) : frequency}
        ${offset != null && " · " + tuningOffset(offset)}</div>`}
    </div>
    <div class="band-details">
      <div class="band-stats">
        ${bytes != null && html`<span aria-label="Recorded size">${failed && !bytes ? "No samples captured" : size(bytes)}</span>`}
        ${active && html`<span>${clock(recording.seconds_left)} left</span>`}
        ${disk && html`<span>Disk ${size(disk.used)} / ${size(disk.cap)}</span>`}
        ${clip > .01 && html`<strong class="band-chip">CLIP ${Number((clip * 100).toFixed(1))} %</strong>`}
        ${gap && !gap.ok && html`<strong>${Number(gap.missing_s.toFixed(3))} s of samples missing
          (${gap.count} ${gap.count === 1 ? "gap" : "gaps"}, latest at ${clock(gap.at_s)})</strong>`}
        ${gap?.ok && (bytes > 0) && html`<span>Gapless</span>`}
      </div>
      <div class="band-stats">
        ${name && html`<span class="band-name">${name}</span>`}
        ${source && html`<span class="band-chip">${recorderSource(source)}</span>`}
        ${analysing && html`<span class="band-chip" aria-live="polite">${job.status === "queued" ? "Analysis queued"
          : "Analysing" + (job.frac ? " " + Math.round(job.frac * 100) + " %" : "…")}</span>`}
        ${analysisFailed && html`<strong>The analysis stopped unexpectedly. Try Re-analyse.</strong>`}
        ${active && recorder?.warnings.filter((warning) => !warning.startsWith("rtl_sdr does not support"))
          .map((warning) => html`<span key=${warning}>${warning}</span>`)}
      </div>
    </div>
    <div class="band-controls">
      <time class="capture-clock" aria-label="Capture clock">${clock(elapsed)}</time>
      ${state === "recording" && html`<button type="button" disabled=${!connected || pending || !recording?.bytes}
        onClick=${() => analyse(true)}>Analyse now</button>`}
      ${!active && ["stopped", "interrupted", "error"].includes(current?.state) && current.bytes > 0 && html`<button type="button" disabled=${!connected || pending || analysing}
        onClick=${() => analyse(false)}>Re-analyse</button>`}
      ${stopped && !phone && shownResults.value?.run === runKey && html`<button type="button" class="primary"
        onClick=${() => { shownResults.value = null; }}>New run</button>`}
      ${active && html`<button type="button" disabled=${!connected || stopPending || state === "stopping"}
        onClick=${stop}>${state === "stopping" ? "Stopping…" : "Stop"}</button>`}
    </div>
  </section>
  ${phone && active && html`<${WaterfallStrip} />`}
  </div>
  ${issue && !(showError && issue === error) && html`<p class="capture-issue" role="alert">${issue}</p>`}`;
}

export function DonglePanel() {
  const { attempt, current, defaults, error, recorder, state } = useCapture();
  if (state !== "error" || !error) return null;
  const settings = current?.dongle ?? attempt ?? defaults;
  return html`<section class="panel dongle-panel" aria-label="Dongle">
    <h2>Dongle</h2>
    <dl>
      ${recorder?.source && html`<dt>Recorder</dt><dd>${recorderSource(recorder.source)}</dd>`}
      ${settings && html`
        <dt>Gain</dt><dd>${settings.gain === "auto" || settings.gain === 0 ? "Auto" : settings.gain + " dB"}</dd>
        <dt>Digital AGC</dt><dd>${recorder?.source === "rtl_sdr" ? "Unavailable" : settings.digital_agc ? "Requested" : "Off"}</dd>
        <dt>PPM correction</dt><dd>${settings.ppm}</dd>
        <dt>Sample rate</dt><dd>${sampleRate(settings.sample_rate)}</dd>
        ${defaults && html`<dt>Offset</dt><dd>${tuningOffset(current?.dongle.offset_hz ?? defaults.offset_hz)}</dd>`}
      `}
    </dl>
  </section>`;
}
