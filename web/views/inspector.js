import htm from "htm";
import { h } from "preact";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { compareHash } from "../compare-model.js";
import { analyseAsRequest } from "../analyse-as-model.js";
import { spanFields } from "../manual-keyup-model.js";
import { SpanEditor, SpanFeedback } from "./span-editor.js";
import { keyupBlock } from "../id-model.js";
import { CopyRef, runFields } from "./copy-ref.js";
import { attachGestures, createAxis } from "../plots/axis.js";
import { axisLane, clipLane, spectrogramLane, traceLane, traceScale } from "../plots/lanes.js";
import { REPLACED, voiceBadges } from "../eye-model.js";
import { clipUrl, loadCapture, loadKeyup } from "../results-cache.js";
import { inspectorAudio } from "../inspector-audio.js";
import { DecodePanel } from "./decode-panel.js";
import { EyePanel, EyeSkipped, VoiceRow } from "./eye-panel.js";
import { P25Card } from "./p25-card.js";
import { NxdnCard } from "./nxdn-card.js";
import { AnalyserCard, rerunAnalyser } from "./analyser-card.js";
import { clipText, isClipped } from "../verdict-model.js";
import { captureTime } from "./keyup-strip.js";
import { KeyupVerdict } from "./verdicts.js";

const html = htm.bind(h);
const MARGIN_S = 0.2;
// The server keeps the two newest revisions; an older one on screen can lose its files.
export { REPLACED };
const BUILTIN_CARDS = ["fm", "levels", "spectra", "audio", "lora", "meshtastic", "meshcore"];
const ANALOG_CARDS = ["am", "ssb"];
const LORA_CARDS = ["lora", "meshtastic", "meshcore"];
const EYE_CARDS = ["dmr", "m17", "fsk4"];
const SKIPS_INPUT = new Set(["INPUT", "TEXTAREA", "SELECT", "BUTTON", "SUMMARY", "A"]);

function number(value, digits = 1) {
  return value == null ? "—" : value.toFixed(digits).replace("-", "−");
}

export function range(series, unit = 1000) {
  const lo = series.f0 / unit;
  const hi = series.f1 / unit;
  return `${lo < 0 ? "−" : ""}${Math.abs(lo).toFixed(1)} … ${hi.toFixed(1)} kHz`;
}

function Tile({ label, value, unit, title }) {
  return html`<div class="tile" title=${title}><span class="tile-label">${label}</span><strong>${value}</strong><span class="tile-unit">${unit}</span></div>`;
}

export function Lane({ name, sub, canvasRef, kind }) {
  return html`<div class=${"lane lane-" + kind}>
    <div class="lane-label"><strong>${name}</strong>${sub && html`<span>${sub}</span>`}</div>
    <canvas ref=${canvasRef} aria-label=${`${name} lane`}></canvas>
  </div>`;
}

function AnalogCard({ result, run, rev, n, onRerun }) {
  const { name, status, values } = result;
  const audio = status === "ok" && values?.voice_file && html`
    <${VoiceRow} row=${{ decoded: true, wav: true, seconds: values.voice_seconds }} label="Demodulated audio"
      run=${run} rev=${rev} n=${n} analyser=${name} />`;
  return html`<${AnalyserCard} result=${result} builtin compact run=${run} rev=${rev}
    label=${`${name.toUpperCase()} analyser`} onRerun=${onRerun} beforeValues=${audio} />`;
}

function AnalyseAs({ row, run, rev, disabled, job, onEditQueued, onEditFailed }) {
  const [options, setOptions] = useState(null);
  const [message, setMessage] = useState("");
  const [queued, setQueued] = useState("");
  const jobBefore = useRef(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    analyseAsRequest(fetch, `api/runs/${run}/revs/${rev}/keyups/${row.n}/analysers`).then((result) => {
      if (!alive.current) return;
      if (result.error) setMessage(result.error);
      else setOptions(result.data.analysers);
    });
    return () => { alive.current = false; };
  }, [run, rev, row.n]);
  useEffect(() => {
    if (queued !== "queued" || job === jobBefore.current) return;
    if (job?.run === run && job.status === "error") {
      setQueued("");
      setMessage("Analysis failed. Try again.");
      onEditFailed?.();
    } else if (job?.run === run && job.status === "done") {
      setQueued("");
    }
  }, [job, queued, run]);
  async function change(event) {
    const analyser = event.currentTarget.value || null;
    event.currentTarget.value = row.analyse_as?.analyser ?? "";
    jobBefore.current = job;
    setQueued("submitting");
    setMessage("");
    const result = await analyseAsRequest(fetch, `api/runs/${run}/keyups/${row.n}/analyse-as`, { base_rev: rev, analyser });
    if (!result.error) onEditQueued?.(row, rev, run);
    if (!alive.current) return;
    if (result.error) {
      setQueued("");
      setMessage(result.error);
    } else {
      setQueued("queued");
      setMessage("Analysis queued. Press Show when results are ready.");
    }
  }
  return html`<div class="analyse-as">
    <label>Analyse as <select aria-label="Analyse as" value=${row.analyse_as?.analyser ?? ""} disabled=${disabled || queued || !options} onChange=${change}>
      <option value="">Automatic</option>
      ${row.analyse_as?.analyser && options && !options.includes(row.analyse_as.analyser) && html`<option value=${row.analyse_as.analyser}>${row.analyse_as.analyser}</option>`}
      ${(options ?? []).map((name) => html`<option key=${name} value=${name}>${name}</option>`)}
    </select></label>
    ${message && html`<span class="live-muted" role="status">${message}</span>`}
  </div>`;
}

function ManualSpanControls({ row, revision, disabled, request, onSubmit, onCancel }) {
  const [fields, setFields] = useState(null);
  return html`<div class="manual-span-controls">
    <div class="span-actions">
      <button type="button" disabled=${disabled} onClick=${() => { onCancel(); setFields(spanFields(row)); }}>Edit span</button>
      <button type="button" disabled=${disabled} onClick=${() => onSubmit(row.manual, null)}>Remove key-up</button>
    </div>
    ${fields && html`<${SpanEditor} editing=${true} fields=${fields} onFields=${setFields} revision=${revision}
      disabled=${disabled} onSave=${(span) => onSubmit(row.manual, span)} onCancel=${() => { setFields(null); onCancel(); }} />`}
    ${request?.target === row.manual && html`<${SpanFeedback} request=${request} />`}
  </div>`;
}

// One key-up of one analysis revision: lanes on a single time axis, the audio clip with a playhead across all
// of them, the numbers and the decode. Takes the revision summary, the key-up number and the run ("project/id")
// as props and reads no live signal, so a new revision elsewhere cannot change what is on screen.
export function Inspector({ revision, n, run, onBack, onStep, onSelect, editDisabled, job, onEditQueued, onEditFailed,
  manualDisabled, manualRequest, onManualSubmit, onManualCancel }) {
  const row = revision.keyups.find((keyup) => keyup.n === n);
  const rev = revision.rev;
  const key = `${run}/${rev}/${n}`;
  const [loaded, setLoaded] = useState(null);
  const [capture, setCapture] = useState(null);
  const [zoomed, setZoomed] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [playError, setPlayError] = useState("");
  const audio = useRef(null);
  const plots = useRef(null);
  const canvases = { rf: useRef(null), af: useRef(null), deviation: useRef(null), snr: useRef(null), clip: useRef(null), axis: useRef(null) };
  const extraCanvases = useRef({});
  const playhead = useRef(null);
  const toggleRef = useRef(null);

  useEffect(() => {
    let live = true;
    setLoaded(null);
    setCapture(null);
    setPlaying(false);
    setPlayError("");
    setTime(0);
    loadKeyup(run, rev, n).then(
      (data) => live && setLoaded({ key, data }),
      (failure) => live && setLoaded({ key, error: true, status: failure?.status }),
    );
    loadCapture(run, rev).then((data) => live && setCapture(data), () => live && setCapture({ series: [] }));
    return () => { live = false; };
  }, [key]);

  const axis = useMemo(() => row && createAxis(row.t0 - MARGIN_S, row.t1 + MARGIN_S, [row.t0, row.t1]), [key]);
  const ready = loaded?.key === key && loaded.data && capture;
  const results = ready ? loaded.data.results : null;
  const series = (result, name) => result?.series?.find((s) => s.name === name);
  const rf = series(results?.spectra, "rf");
  const af = series(results?.spectra, "af");
  const deviation = series(results?.levels, "deviation");
  const snr = series(results?.levels, "snr");
  const clip = series(capture, "clip_frac");
  const player = row ? inspectorAudio(results, row, run, rev, n) : {};
  const { mode: voiceMode, genericClip, available: hasClip, start: clipStart, src: playerSrc } = player;
  // The project's own results, alphabetically; the series each names in its LANES (the summary row) get a lane.
  const own = Object.values(results ?? {}).filter((result) => result?.source === "plugin").sort((a, b) => a.name.localeCompare(b.name));
  const laneNames = (result) => revision.plugins?.[result.name]?.lanes ?? result.lanes ?? [];
  const extraLanes = own.flatMap((result) => laneNames(result).map((name) => ({ key: `${result.name}/${name}`, analyser: result.name, series: series(result, name) }))
    .filter((lane) => lane.series && typeof lane.series.t0 === "number" && lane.series.y));
  const rerun = (name) => rerunAnalyser(run, name);

  // Lanes: draw once the data is here, redraw on axis changes only.
  useEffect(() => {
    if (!ready || !axis) return;
    const lanes = [];
    const add = (lane) => lane && lanes.push(lane);
    if (rf) add(spectrogramLane(canvases.rf.current, axis, rf, { ticks: [-10000, 0, 10000] }));
    if (af) add(spectrogramLane(canvases.af.current, axis, af, { ticks: [0, 1000, 2000, 3000] }));
    if (deviation) add(traceLane(canvases.deviation.current, axis, deviation, { scale: traceScale(deviation, { symmetric: true }), unit: deviation.unit }));
    if (snr) add(traceLane(canvases.snr.current, axis, snr, { unit: snr.unit }));
    if (clip) add(clipLane(canvases.clip.current, axis, clip));
    for (const lane of extraLanes) {
      add(traceLane(extraCanvases.current[lane.key], axis, lane.series, { scale: traceScale(lane.series), unit: lane.series.unit }));
    }
    add(axisLane(canvases.axis.current, axis, row.t0));
    const refresh = () => lanes.forEach((lane) => lane.redraw());
    const scheme = matchMedia("(prefers-color-scheme: dark)");
    scheme.addEventListener("change", refresh);
    const unsubscribe = axis.subscribe(() => setZoomed(axis.zoomed()));
    const place = () => {
      const node = playhead.current;
      if (!node) return;
      const t = axis.playhead;
      const x = t == null ? -1 : (t - axis.view.t0) / (axis.view.t1 - axis.view.t0);
      node.hidden = !(x >= 0 && x <= 1);
      node.style.left = `${(x * 100).toFixed(3)}%`;
    };
    place();
    const unsubscribers = [axis.subscribe(place), axis.onPlayhead(place)];
    const seek = (t) => {
      const element = audio.current;
      if (!element || !hasClip) return;
      const at = Math.min(Math.max(t - clipStart, 0), element.duration || Infinity);
      element.currentTime = at;
      axis.setPlayhead(clipStart + at);
      setTime(at);
    };
    const detach = attachGestures(plots.current, axis, seek, canvases.axis.current);
    return () => {
      detach();
      unsubscribe();
      unsubscribers.forEach((fn) => fn());
      scheme.removeEventListener("change", refresh);
      lanes.forEach((lane) => lane.destroy());
    };
  }, [ready, axis]);

  // The playhead follows the clip's clock while it plays.
  useEffect(() => {
    if (!playing || !axis) return;
    let frame = requestAnimationFrame(function step() {
      const element = audio.current;
      if (element) {
        axis.setPlayhead(clipStart + element.currentTime);
        setTime(element.currentTime);
      }
      frame = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(frame);
  }, [playing, axis, clipStart]);

  function toggle() {
    const element = audio.current;
    if (!element || !hasClip) return;
    if (!element.paused) {
      element.pause();
      return;
    }
    // Start at the key-up itself: the clip opens with 200 ms of context that holds the receiver's noise click.
    const startAt = row.t0 - clipStart;
    if (element.ended || element.currentTime < startAt) element.currentTime = startAt;
    setPlayError("");
    element.play().catch(() => setPlayError("The browser would not play this clip."));
  }
  toggleRef.current = toggle;

  useEffect(() => {
    const onKey = (event) => {
      if (event.code !== "Space" || event.ctrlKey || event.metaKey || event.altKey) return;
      if (SKIPS_INPUT.has(event.target?.tagName) || event.target?.isContentEditable) return;
      if (document.querySelector("dialog[open]")) return; // an open modal keeps its keys
      event.preventDefault();
      toggleRef.current?.();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  if (!row) return html`<p class="live-muted">That key-up is not in this revision.</p>`;
  const v = results?.levels?.values ?? row.values;
  return html`<div class="inspector" data-keyup=${n} data-rev=${rev}>
    <header class="inspector-head">
      ${onBack && html`<button type="button" class="back" onClick=${onBack}>← Back</button>`}
      <h3>#${n}</h3>
      ${row.manual && html`<span class="badge">manual</span>`}
      ${row.analyse_as?.analyser && html`<span class="badge">analysed as ${row.analyse_as.analyser}</span>`}
      ${row.values.silent && html`<span class="badge badge-silent" title="Carrier present but no audio: a dead carrier">silent</span>`}
      ${isClipped(row.values.clip_frac) && html`<span class="badge badge-clip" title="More than 1 % of the samples clipped: lower the gain">${clipText(row.values.clip_frac)}</span>`}
      ${voiceBadges(row.eye).map((badge) => html`<span key=${badge.key} class="badge badge-warn" data-badge=${badge.key} title=${badge.title}>${badge.text}</span>`)}
      ${row.after_gap && html`<span class="badge">after gap</span>`}
      ${row.marker && html`<span class="badge">${row.marker}</span>`}
      <span class="inspector-when">${captureTime(row.t0)} · ${row.length_s.toFixed(2)} s</span>
      <a class="button-link" href=${compareHash({ run, rev, n }, null)} title="Put this key-up in A, then pick another to compare it with"><span>Compare<span class="wide-only">${" with"}</span>…</span></a>
      <${CopyRef} watch=${[run]} className="copy-in-header" make=${(runs) => keyupBlock(runFields(runs, run, rev, Boolean(revision.provisional)), row)} />
      ${onStep && html`<span class="inspector-step">
        <button type="button" aria-label="Previous key-up" disabled=${n === revision.keyups[0]?.n} onClick=${() => onStep(-1)}>◀</button>
        <button type="button" aria-label="Next key-up" disabled=${n === revision.keyups.at(-1)?.n} onClick=${() => onStep(1)}>▶</button>
      </span>`}
    </header>
    <${AnalyseAs} key=${key} row=${row} run=${run} rev=${rev} disabled=${editDisabled} job=${job} onEditQueued=${onEditQueued} onEditFailed=${onEditFailed} />
    ${row.manual && onManualSubmit && html`<${ManualSpanControls} key=${key} row=${row} revision=${revision} disabled=${manualDisabled}
      request=${manualRequest} onSubmit=${onManualSubmit} onCancel=${onManualCancel} />`}
    <${KeyupVerdict} run=${run} rev=${rev} n=${n} onSelect=${onSelect} />
    <div class="tiles">
      <${Tile} label="Level" value=${number(v.level_db)} unit="dB" />
      <${Tile} label="SNR" value=${number(v.snr_db)} unit="dB" />
      <${Tile} label="Offset" value=${number(v.offset_hz, 0)} unit="Hz" title=${results?.levels?.values.offset_demod_hz == null ? "Centre offset from the spectrum" : `Centre offset from the spectrum. Mean of the demodulated signal: ${number(results.levels.values.offset_demod_hz, 0)} Hz`} />
      <${Tile} label="Peak" value=${number(v.peak_dev_hz, 0)} unit="Hz dev" />
      <${Tile} label="RMS" value=${number(v.rms_dev_audio_hz)} unit="Hz dev" />
      <${Tile} label="Clip" value=${number(v.clip_frac * 100)} unit="%" />
    </div>
    ${loaded?.key === key && loaded.error && html`<p class="live-muted" role="alert">${loaded.status === 404 ? REPLACED : "Could not load this key-up. Use Re-analyse in the run header above."}</p>`}
    ${!ready && !(loaded?.key === key && loaded.error) && html`<p class="live-muted">Loading key-up…</p>`}
    ${ready && html`
      <div class="player" role="group" aria-label="Audio player">
        <button type="button" class="primary" disabled=${!hasClip} aria-label=${playing ? "Pause" : "Play"} onClick=${toggle}>${playing ? "❚❚ Pause" : "▶ Play"}</button>
        <span class="player-time" aria-label="Playback position">${Math.min(row.length_s, Math.max(0, time - (row.t0 - clipStart))).toFixed(2)} / ${row.length_s.toFixed(2)} s</span>
        <span class="player-hint">${hasClip ? "Space plays and pauses. Click a lane to seek." : "No audio clip for this key-up."}</span>
        ${voiceMode && html`<span>${voiceMode.toUpperCase()} demodulated audio</span>`}
        ${genericClip && voiceMode && html`<a href=${clipUrl(run, rev, n)} target="_blank" rel="noopener">FM-demodulated clip</a>`}
        ${genericClip && !voiceMode && html`<span>FM-demodulated clip</span>`}
        ${zoomed && html`<button type="button" onClick=${() => axis.reset()}>Reset zoom</button>`}
        ${playError && html`<span class="badge badge-silent" role="alert">${playError}</span>`}
        ${hasClip && html`<audio ref=${audio} src=${playerSrc} preload="auto"
          onError=${() => setPlayError(REPLACED)} onPlay=${() => setPlaying(true)} onPause=${() => setPlaying(false)} onEnded=${() => setPlaying(false)}></audio>`}
      </div>
      <div class="lanes" ref=${plots} aria-label="Lanes on one time axis. Scroll to zoom, drag to pan.">
        ${rf && html`<${Lane} kind="rf" name="RF" sub=${range(rf)} canvasRef=${canvases.rf} />`}
        ${af && html`<${Lane} kind="af" name="Audio" sub=${`0 … ${(af.f1 / 1000).toFixed(1)} kHz`} canvasRef=${canvases.af} />`}
        ${deviation && html`<${Lane} kind="deviation" name="Deviation" sub=${`±${traceScale(deviation, { symmetric: true }).hi} Hz · red = dead carrier`} canvasRef=${canvases.deviation} />`}
        ${snr && html`<${Lane} kind="snr" name="SNR" sub=${`0 … ${traceScale(snr).hi} dB`} canvasRef=${canvases.snr} />`}
        ${clip && html`<${Lane} kind="clip" name="Clip" sub="over 1 %" canvasRef=${canvases.clip} />`}
        ${extraLanes.map((lane) => html`<${Lane} key=${lane.key} kind="custom" name=${lane.analyser} sub=${`${lane.series.name}${lane.series.unit ? " · " + lane.series.unit : ""}`}
          canvasRef=${(element) => { extraCanvases.current[lane.key] = element; }} />`)}
        <div class="lane lane-axis"><div class="lane-label"><span>s from start</span></div><canvas ref=${canvases.axis} aria-label="Time axis"></canvas></div>
        <div class="playhead-layer" aria-hidden="true"><div class="playhead" ref=${playhead} hidden></div></div>
      </div>
      <${DecodePanel} result=${results.fsk2} run=${run} rev=${rev} onRerun=${rerun} />
      ${EYE_CARDS.map((name) => results[name]
        ? html`<${EyePanel} key=${`${key}/${name}`} result=${results[name]} run=${run} rev=${rev} n=${n} onRerun=${rerun} />`
        : loaded.data.skipped?.[name] && html`<${EyeSkipped} key=${name} name=${name} reason=${loaded.data.skipped[name]} />`)}
      ${results.p25 && html`<${P25Card} result=${results.p25} run=${run} rev=${rev} n=${n} onRerun=${rerun} />`}
      ${results.nxdn && html`<${NxdnCard} result=${results.nxdn} run=${run} rev=${rev} n=${n} onRerun=${rerun} />`}
      <section class="analysers" aria-label="Analysers">
        ${ANALOG_CARDS.map((name) => {
          const result = results[name];
          if (result && result.source !== "plugin") {
            return html`<${AnalogCard} key=${`${key}/${name}`} result=${result} run=${run} rev=${rev} n=${n} onRerun=${rerun} />`;
          }
          const reason = loaded.data.skipped?.[name];
          return reason && html`<p key=${name} class="eye-skipped" role="status" data-analyser=${name}><strong>${name.toUpperCase()}</strong> · ${reason}</p>`;
        })}
        ${BUILTIN_CARDS.filter((name) => results[name]).map((name) => {
          // The LoRa-family card that decoded this key-up (Decode column) starts open: its packet table is the point.
          const decoded = LORA_CARDS.includes(name) && name === row.decode_mode?.mode;
          return html`<${AnalyserCard} key=${decoded ? `${name}/decoded` : name} result=${results[name]} builtin compact open=${decoded}
            spectrograms=${name !== "spectra"} run=${run} rev=${rev} onRerun=${rerun} />`;
        })}
        ${own.map((result) => html`<${AnalyserCard} key=${result.name} result=${result} run=${run} rev=${rev} lanes=${laneNames(result)} onRerun=${rerun} />`)}
        ${Object.entries(row.external ?? {}).sort(([a], [b]) => a.localeCompare(b)).map(([name, values]) => html`<${AnalyserCard} key=${"action:" + name} compact
          result=${{ name, source: "action", status: "ok", values, units: {}, series: [], notes: [] }} run=${run} rev=${rev}
          label=${`${name} action values for this key-up`} />`)}
      </section>
    `}
  </div>`;
}
