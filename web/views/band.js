import htm from "htm";
import { h } from "preact";
import { analysisJob, onAir, serverState } from "../state.js";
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

// What the recorder strip says about the run: for a guided run of the Bench its timeline and step, otherwise the
// run's label ("Free run" when it has none). Nothing before a run.
function useRunName() {
  const { active, attempt, benchKey, current, recording, state } = useCapture();
  const failed = state === "error";
  const run = active || failed ? current : null;
  const guided = serverState.value.run?.value;
  if (guided && benchKey && `${guided.run.project}/${guided.run.id}` === benchKey && guided.state !== "ended") {
    return `${guided.timeline.name} · step ${Math.min(guided.index + 1, guided.total)} of ${guided.total}`;
  }
  if (!active && !failed) return "";
  return run?.label || (run || recording?.run) && "Free run" || (failed && attempt?.label) || "";
}

// The recorder's state as one object, shared by the three variants of the band.
function useBandFacts() {
  const capture = useCapture();
  const { active, attempt, connected, current, defaults, recorder, recording, state } = capture;
  const failed = state === "error";
  const transmitting = active && connected && onAir.value && state !== "stopping";
  const color = transmitting ? "on-air" : failed ? "error" : active ? "recording" : "idle";
  const title = transmitting ? "ON AIR" : { idle: "IDLE", starting: "STARTING", recording: "LISTENING", stopping: "STOPPING",
    error: "NOT RECORDING" }[state];
  // The band describes a run only while it records or has failed; an idle band names none (the run header does).
  const run = active || failed ? current : null;
  const frequency = run?.frequency_hz ?? (failed ? attempt?.frequency : null) ?? defaults?.frequency_hz;
  const offset = run?.dongle?.offset_hz ?? defaults?.offset_hz;
  const bytes = recording?.bytes;
  const elapsed = failed && !bytes ? null : recording?.elapsed_s;
  return { capture, failed, transmitting, color, title, run, frequency, offset, bytes, elapsed, recorder };
}

function Frequency({ frequency, offset, offsetText = true }) {
  if (frequency == null) return null;
  return html`<div>${typeof frequency === "number" ? mhz(frequency) : frequency}
    ${offsetText && offset != null && " · " + tuningOffset(offset)}</div>`;
}

function Issue() {
  const { error, issue, showError } = useCapture();
  return issue && !(showError && issue === error) && html`<p class="capture-issue" role="alert">${issue}</p>`;
}

// The recorder strip. "strip" heads the Live column on the desktop Bench; "slim" is one line on the other desktop
// views while recording; "phone" is the small sticky banner over the FFT preview.
export function Band({ variant }) {
  const facts = useBandFacts();
  const name = useRunName();
  if (variant === "slim") return html`<${SlimBand} facts=${facts} name=${name} />`;
  const { capture, failed, color, title, transmitting, frequency, offset, bytes, elapsed, recorder } = facts;
  const phone = variant === "phone";
  const { active, analyse, connected, pending, recording, state, stop, stopPending } = capture;
  const job = analysisJob.value;
  const disk = recording?.disk;
  const source = recorder?.source;
  const clip = recorder?.clip_frac_1s;
  const gap = recorder?.gapless;
  const runKey = facts.run && `${facts.run.project}/${facts.run.id}`;
  const analysing = job && job.run === runKey && ["queued", "running"].includes(job.status);
  const analysisFailed = job && job.run === runKey && job.status === "error";
  const warnings = active ? recorder?.warnings.filter((warning) => !warning.startsWith("rtl_sdr does not support")) ?? [] : [];

  const titleRow = html`<div class="band-title"><strong role="status">${title}</strong>
    ${(state === "recording" || transmitting) && html`<span class="band-chip">REC</span>`}
  </div>`;
  const controls = html`<div class="band-controls">
    <time class="capture-clock" aria-label="Capture clock">${clock(elapsed)}</time>
    ${state === "recording" && html`<button type="button" disabled=${!connected || pending || !recording?.bytes}
      onClick=${() => analyse(true)}>Analyse now</button>`}
    ${active && html`<button type="button" disabled=${!connected || stopPending || state === "stopping"}
      onClick=${stop}>${state === "stopping" ? "Stopping…" : "Stop"}</button>`}
  </div>`;
  const problems = html`${clip > .01 && html`<strong class="band-chip">CLIP ${Number((clip * 100).toFixed(1))} %</strong>`}
    ${gap && !gap.ok && html`<strong>${Number(gap.missing_s.toFixed(3))} s of samples missing
      (${gap.count} ${gap.count === 1 ? "gap" : "gaps"}, latest at ${clock(gap.at_s)})</strong>`}`;

  if (phone) {
    // Small on purpose: it stays over the page and must not cover the FFT. The Steps card and the run header carry
    // the name, the source and the analysis; the disk figure is on the desktop strip.
    const warn = clip > .01 || (gap && !gap.ok) || warnings.length > 0;
    return html`<div class=${active ? "band-stack with-waterfall" : "band-stack"}>
      <section class=${"band band-phone band-" + color} aria-label="Recording status">
        <div class="band-mode">${titleRow}</div>
        ${controls}
        <div class="band-details">
          <div class="band-stats">
            <${Frequency} frequency=${frequency} offset=${offset} offsetText=${false} />
            ${(active || failed) && bytes != null && html`<span aria-label="Recorded size">${failed && !bytes ? "No samples captured" : size(bytes)}</span>`}
            ${active && html`<span>${clock(recording.seconds_left)} left</span>`}
            ${analysisFailed && html`<strong>The analysis stopped unexpectedly. Use Re-analyse in the run header above.</strong>`}
            ${warn && html`${problems}${warnings.map((warning) => html`<span key=${warning}>${warning}</span>`)}`}
          </div>
        </div>
      </section>
      ${active && html`<${WaterfallStrip} />`}
    </div>
    <${Issue} />`;
  }

  return html`<section class=${"band band-strip band-" + color} aria-label="Recording status">
    <div class="band-top">
      ${titleRow}
      ${controls}
    </div>
    <div class="band-mode"><${Frequency} frequency=${frequency} offset=${offset} /></div>
    <div class="band-details">
      <div class="band-stats">
        ${bytes != null && html`<span aria-label="Recorded size">${failed && !bytes ? "No samples captured" : size(bytes)}</span>`}
        ${active && html`<span>${clock(recording.seconds_left)} left</span>`}
        ${disk && html`<span>Disk ${size(disk.used)} / ${size(disk.cap)}</span>`}
        ${problems}
        ${gap?.ok && (bytes > 0) && html`<span>Gapless</span>`}
      </div>
      <div class="band-stats">
        ${name && html`<span class="band-name">${name}</span>`}
        ${source && html`<span class="band-chip">${recorderSource(source)}</span>`}
        ${analysing && html`<span class="band-chip" aria-live="polite">${job.status === "queued" ? "Analysis queued"
          : "Analysing" + (job.frac ? " " + Math.round(job.frac * 100) + " %" : "…")}</span>`}
        ${analysisFailed && html`<strong>The analysis stopped unexpectedly. Use Re-analyse in the run header above.</strong>`}
        ${warnings.map((warning) => html`<span key=${warning}>${warning}</span>`)}
      </div>
    </div>
  </section>
  <${Issue} />`;
}

// One line on Project, Runs, Compare and Catalog (and the Bench in review) while a run records or has failed.
function SlimBand({ facts, name }) {
  const { capture, failed, color, title } = facts;
  const { active, connected, error, state, stop, stopPending } = capture;
  if (!active && !failed) return null;
  return html`<section class=${"band band-slim band-" + color} aria-label="Recording status">
    <strong role="status">${title}</strong>
    <time class="capture-clock" aria-label="Capture clock">${clock(facts.elapsed)}</time>
    ${name && html`<span class="band-name">${name}</span>`}
    ${failed && error && html`<span class="band-name">${error}</span>`}
    <a href="#/bench">Back to the Bench</a>
    ${active && html`<button type="button" disabled=${!connected || stopPending || state === "stopping"}
      onClick=${stop}>${state === "stopping" ? "Stopping…" : "Stop"}</button>`}
  </section>
  <${Issue} />`;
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
