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
import { axisLane, clipLane, packetLane, spectrogramLane, traceLane, traceScale } from "../plots/lanes.js";
import { REPLACED, voiceBadges } from "../eye-model.js";
import { loadCapture, loadKeyup } from "../results-cache.js";
import { builtinResult, inspectorAudio, playbackPlot } from "../inspector-audio.js";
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

function MeasurementTiles({ player, levels, results }) {
  const { mode, digital, packet } = player;
  const v = builtinResult(results, mode)?.values ?? {};
  const resultOffset = results?.levels?.values?.offset_demod_hz;
  const lora = builtinResult(results, "lora")?.values ?? {};
  let modeTiles;
  if (packet) {
    const frames = lora.lora_frames;
    const crcOk = lora.lora_frames_crc_ok;
    const packets = mode === "lora" ? (frames == null || crcOk == null ? number(frames, 0) : `${crcOk}/${frames}`) : number(v[`${mode}_packets`], 0);
    const packetUnit = mode === "lora" && crcOk != null ? "CRC ok" : "";
    const channel = [lora.lora_bw_hz == null ? null : `${number(lora.lora_bw_hz / 1000)} kHz`, lora.lora_cr].filter(Boolean).join(" · ");
    modeTiles = [
      ["LoRa SNR", number(lora.lora_snr_db), "dB"],
      ["CFO", number(lora.lora_cfo_hz, 0), "Hz"],
      ["SF", number(lora.lora_sf, 0), channel],
      ["Packets", packets, packetUnit],
    ];
  } else {
    const offsetTitle = resultOffset == null ? "Centre offset from the spectrum" : `Centre offset from the spectrum. Mean of the demodulated signal: ${number(resultOffset, 0)} Hz`;
    const signal = [["SNR", number(levels.snr_db), "dB"], ["Offset", number(levels.offset_hz, 0), "Hz", offsetTitle]];
    const readings = {
      am: [["+ Depth", number(v.positive_depth_pct), "%"], ["− Depth", number(v.negative_depth_pct), "%"]],
      ssb: [["PEP", number(v.peak_envelope_dbfs), "dBFS"], ["Crest", number(v.crest_factor_db), "dB"]],
    };
    const digitalReadings = [["Outer", number(v.outer_hz, 0), "Hz dev"], ["Voice", number(v.voice_s ?? v.voice_seconds), "s"]];
    const fmReadings = [["Peak", number(levels.peak_dev_hz, 0), "Hz dev"], ["RMS", number(levels.rms_dev_audio_hz), "Hz dev"]];
    modeTiles = [...signal, ...(digital ? digitalReadings : readings[mode] ?? fmReadings)];
  }
  const tiles = [["Level", number(levels.level_db), "dB"], ...modeTiles, ["Clip", number(levels.clip_frac * 100), "%"]];
  return html`<div class="tiles">${tiles.map(([label, value, unit, title]) => html`<${Tile} key=${label} ...${{ label, value, unit, title }} />`)}</div>`;
}

function VoiceCoverage({ axis, start, duration, row, voiceMap }) {
  const bars = useRef(null);
  const ranges = useMemo(() => voiceMap
    ? voiceMap.transmissions.flatMap((over) => over.runs.filter((run) => run.state === "decoded"))
    : [{ t0_s: start, t1_s: start + duration }], [voiceMap, start, duration]);
  const reason = voiceMap?.transmissions.map((over, i) => over.reason && `Over ${i + 1}. ${over.reason}`)
    .filter(Boolean).join(" ");
  useEffect(() => {
    const place = () => {
      ranges.forEach((range, i) => {
        const lo = Math.max(axis.view.t0, row.t0, range.t0_s);
        const hi = Math.min(axis.view.t1, row.t1, range.t1_s);
        const bar = bars.current.children[i];
        bar.hidden = hi <= lo;
        if (hi <= lo) return;
        bar.style.left = `${axis.toX(lo, 100)}%`;
        bar.style.right = `${100 - axis.toX(hi, 100)}%`;
      });
    };
    place();
    return axis.subscribe(place);
  }, [axis, ranges, row]);
  const label = voiceMap ? "Decoded voice coverage" : "Approximate decoded voice coverage";
  return html`<div class="lane">
    <div class="lane-label"><strong>${voiceMap ? "Voice" : "Voice (approx.)"}</strong></div>
    <div ref=${bars} class="voice-coverage" role="img" aria-label=${reason ? `${label}. ${reason}` : label}
      title=${reason || label}>
      ${ranges.map(() => html`<span></span>`)}
    </div>
  </div>`;
}

export function Lane({ name, sub, canvasRef, kind, missing, source }) {
  return html`<div class=${"lane lane-" + kind} data-source=${source}>
    <div class="lane-label"><strong>${name}</strong>${sub && html`<span>${sub}</span>`}</div>
    ${missing ? html`<div class="lane-missing">${missing}</div>`
      : html`<canvas ref=${canvasRef} aria-label=${`${name} lane`}></canvas>`}
  </div>`;
}

function packetSpans(table) {
  const startColumn = table?.columns.indexOf("t_s") ?? -1;
  if (startColumn < 0) return [];
  const airtimeColumn = table.columns.indexOf("airtime_ms");
  return table.rows.flatMap((row) => {
    const start = row[startColumn];
    const airtime = row[airtimeColumn];
    return Number.isFinite(start) ? [{ start, end: airtime > 0 ? start + airtime / 1000 : null }] : [];
  });
}

function fittedScale(values, reference = null) {
  let lo = reference ?? Infinity;
  let hi = reference ?? -Infinity;
  for (const value of values) {
    if (!Number.isFinite(value)) continue;
    lo = Math.min(lo, value);
    hi = Math.max(hi, value);
  }
  if (!Number.isFinite(lo)) return { lo: -1, hi: 1 };
  const pad = Math.max(1, (hi - lo) * 0.1);
  return { lo: lo - pad, hi: hi + pad };
}

function signalOptions(series, player, values) {
  if (player.mode === "am") {
    return {
      scale: fittedScale(series.y, 0),
      markNegative: true,
      guides: [{ value: 0, label: values.over_modulation ? "0 % · over-modulation" : "0 %", danger: values.over_modulation }],
    };
  }
  if (player.mode === "ssb") {
    const pep = values.peak_envelope_dbfs;
    return {
      scale: fittedScale(series.y, pep),
      guides: Number.isFinite(pep) ? [{ value: pep, label: `PEP ${pep} dBFS` }] : [],
    };
  }
  const nominal = player.digital
    ? [values.nominal_outer_hz, values.nominal_inner_hz].filter((hz) => Number.isFinite(hz) && hz > 0)
    : [];
  const label = nominal.map((hz) => `±${hz}`).join(" / ");
  const guides = nominal.flatMap((hz, i) => [{ value: -hz }, { value: hz, label: i === 0 ? `${label} Hz` : null }]);
  return { scale: traceScale(series, { symmetric: true, guides }), unit: series.unit, guides };
}

function AnalogCard({ result, run, rev, n, onRerun }) {
  const { name, status, values } = result;
  const audio = status === "ok" && values?.voice_file && html`
    <${VoiceRow} row=${{ decoded: true, wav: true, seconds: values.voice_seconds }} label="Demodulated audio"
      run=${run} rev=${rev} n=${n} analyser=${name} />`;
  return html`<${AnalyserCard} result=${result} builtin compact run=${run} rev=${rev}
    spectrograms=${false} label=${`${name.toUpperCase()} analyser`} onRerun=${onRerun} beforeValues=${audio} />`;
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
  const [rawKey, setRawKey] = useState(null);
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [playError, setPlayError] = useState("");
  const audio = useRef(null);
  const plots = useRef(null);
  const canvases = { rf: useRef(null), af: useRef(null), deviation: useRef(null), snr: useRef(null), packets: useRef(null), clip: useRef(null), axis: useRef(null) };
  const extraCanvases = useRef({});
  const playhead = useRef(null);
  const toggleRef = useRef(null);

  useEffect(() => {
    let live = true;
    setLoaded(null);
    setCapture(null);
    setPlaying(false);
    setRawKey(null);
    setZoomed(false);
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
  const ready = Boolean(loaded?.key === key && loaded.data && capture);
  const results = ready ? loaded.data.results : null;
  const series = (result, name) => result?.series?.find((s) => s.name === name);
  const rf = series(results?.spectra, "rf");
  const deviation = series(results?.levels, "deviation");
  const clip = series(capture, "clip_frac");
  const player = row ? inspectorAudio(results, row, run, rev, n, ready && loaded.data.skipped) : {};
  const activeAudio = player.available ? player : (rawKey === key ? player.raw : null);
  const af = playbackPlot(results, player, activeAudio);
  const measured = builtinResult(results, player.mode);
  const analogue = player.mode === "am" || player.mode === "ssb";
  const envelope = series(measured, player.mode === "am" ? "signed envelope" : "envelope power");
  const signal = analogue ? envelope : deviation;
  const signalName = player.mode === "am" ? "Signed envelope" : player.mode === "ssb" ? "Envelope power"
    : player.digital ? "Symbols" : "FM deviation";
  const power = player.packet ? series(capture, "channel_power") : null;
  const snr = player.packet ? null : series(results?.levels, "snr");
  const spans = useMemo(() => packetSpans(measured?.table), [measured]);
  const media = activeAudio ?? player.raw;
  const hasClip = Boolean(activeAudio);
  const clipStart = media?.start;
  const voiceDuration = player.duration;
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
    if (af) {
      const { start, duration } = activeAudio;
      add(spectrogramLane(canvases.af.current, axis, af, {
        ticks: [0, 1000, 2000, 3000, 4000].filter((f) => f >= af.f0 && f <= af.f1),
        timeRange: duration > 0 ? { t0: start, t1: start + duration } : null,
      }));
    }
    if (player.packet) {
      if (spans.length) add(packetLane(canvases.packets.current, axis, spans));
    } else if (signal) {
      const trace = player.digital ? { ...signal, zones: [] } : signal;
      const options = signalOptions(trace, player, measured?.values ?? {});
      add(traceLane(canvases.deviation.current, axis, trace, options));
    }
    if (power) {
      const start = Math.max(0, Math.ceil((axis.domain.t0 - power.t0) / power.dt));
      const stop = Math.floor((axis.domain.t1 - power.t0) / power.dt) + 1;
      const scale = fittedScale(power.y.slice(start, Math.max(start, stop)));
      const guides = [0.25, 0.75].map((part) => {
        const value = Math.round(scale.lo + part * (scale.hi - scale.lo));
        return { value, label: `${value} dB` };
      });
      add(traceLane(canvases.snr.current, axis, power, { scale, guides }));
    }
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
    return () => {
      unsubscribe();
      unsubscribers.forEach((fn) => fn());
      scheme.removeEventListener("change", refresh);
      lanes.forEach((lane) => lane.destroy());
    };
  }, [ready, axis, results, capture, af, player.mode]);

  useEffect(() => {
    if (!ready || !axis) return;
    const seek = (t) => {
      const element = audio.current;
      if (!element || !hasClip) return;
      const at = Math.min(Math.max(t - clipStart, 0), element.duration || Infinity);
      element.currentTime = at;
      axis.setPlayhead(clipStart + at);
      setTime(at);
    };
    return attachGestures(plots.current, axis, seek, canvases.axis.current);
  }, [ready, axis, hasClip, clipStart]);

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

  function toggle(raw = false) {
    const element = audio.current;
    if (!element || (!hasClip && !raw)) return;
    if (raw) setRawKey(key);
    if (!element.paused) {
      element.pause();
      return;
    }
    // Start at the key-up itself: the clip opens with 200 ms of context that holds the receiver's noise click.
    const startAt = Math.max(0, row.t0 - clipStart);
    if (element.ended || element.currentTime < startAt) element.currentTime = startAt;
    setPlayError("");
    element.play().catch(() => {
      if (element === audio.current) setPlayError(element.error ? REPLACED : "The browser would not play this clip.");
    });
  }
  toggleRef.current = hasClip ? toggle : null;

  useEffect(() => {
    const onKey = (event) => {
      if (event.code !== "Space" || event.ctrlKey || event.metaKey || event.altKey) return;
      if (SKIPS_INPUT.has(event.target?.tagName) || event.target?.isContentEditable) return;
      if (!toggleRef.current || document.querySelector("dialog[open]")) return;
      event.preventDefault();
      toggleRef.current();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  if (!row) return html`<p class="live-muted">That key-up is not in this revision.</p>`;
  const levels = results?.levels?.values ?? row.values;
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
    <${MeasurementTiles} player=${player} levels=${levels} results=${results} />
    ${loaded?.key === key && loaded.error && html`<p class="live-muted" role="alert">${loaded.status === 404 ? REPLACED : "Could not load this key-up. Use Re-analyse in the run header above."}</p>`}
    ${!ready && !(loaded?.key === key && loaded.error) && html`<p class="live-muted">Loading key-up…</p>`}
    ${ready && html`
      <div class=${player.packet ? "player player-packets" : "player"} role="group" aria-label=${player.packet ? "Packet mode" : "Audio player"}>
        ${!player.packet && html`<button type="button" class="primary" disabled=${!hasClip} aria-label=${playing ? "Pause" : "Play"} onClick=${() => toggle()}>${playing ? "❚❚ Pause" : "▶ Play"}</button>`}
        ${hasClip && html`<span class="player-time" aria-label="Playback position">${Math.min(row.length_s, Math.max(0, clipStart + time - row.t0)).toFixed(2)} / ${row.length_s.toFixed(2)} s</span>
          <span>${activeAudio.label}</span>
          <span class="player-hint">Space plays and pauses. Click a lane to seek.</span>`}
        ${!hasClip && html`<span class="player-reason">${player.reason}</span>`}
        ${!hasClip && player.raw && html`<button type="button" onClick=${() => toggle(true)}>Play raw FM</button>`}
        ${zoomed && html`<button type="button" onClick=${() => axis.reset()}>Reset zoom</button>`}
        ${playError && html`<span class="badge badge-silent" role="alert">${playError}</span>`}
        ${media && html`<audio key=${media.src} ref=${audio} src=${media.src} preload=${hasClip ? "auto" : "none"}
          onError=${() => setPlayError(REPLACED)} onPlay=${() => setPlaying(true)} onPause=${() => setPlaying(false)} onEnded=${() => setPlaying(false)}></audio>`}
      </div>
      <div class="lanes" ref=${plots} aria-label="Lanes on one time axis. Scroll to zoom, drag to pan.">
        <${Lane} kind="rf" name="RF" sub=${rf && range(rf)} canvasRef=${canvases.rf} missing=${!rf && "No RF plot saved."} />
        ${player.digital && voiceDuration > 0 && html`<${VoiceCoverage} axis=${axis} row=${row} start=${player.start} duration=${voiceDuration} voiceMap=${player.voiceMap} />`}
        ${!player.packet && html`<${Lane} kind="af" name=${af && (player.mode === "fm" || player.mode === "fsk2" || activeAudio === player.raw) ? "FM audio" : "Audio"}
          source=${activeAudio?.label} sub=${af && range(af)} canvasRef=${canvases.af}
          missing=${af ? null : hasClip ? "No plot saved for this audio." : "No audio selected."} />`}
        ${player.packet
          ? html`<${Lane} kind="packets" name="Packets" sub=${spans.some(({ end }) => end == null) ? "Start markers where airtime is unknown" : "Time on air"} canvasRef=${canvases.packets} missing=${!spans.length && "No packet timings saved."} />`
          : html`<${Lane} kind="deviation" name=${signalName}
              sub=${signal && (analogue ? signal.unit : player.digital ? "Hz" : `±${traceScale(signal, { symmetric: true }).hi} Hz · red = dead carrier`)}
              canvasRef=${canvases.deviation} missing=${!signal && "No measurement plot saved."} />`}
        ${player.packet
          ? html`<${Lane} kind="power" name="Power" sub="In-channel dB" canvasRef=${canvases.snr} missing=${!power && "No channel power plot saved."} />`
          : snr && html`<${Lane} kind="snr" name="SNR" sub=${`0 … ${traceScale(snr).hi} dB`} canvasRef=${canvases.snr} />`}
        <${Lane} kind="clip" name="Clip" sub="over 1 %" canvasRef=${canvases.clip} missing=${!clip && "No clipping plot saved."} />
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
          // Open the selected packet analyser so its table or diagnostic is visible.
          const selectedPacket = LORA_CARDS.includes(name) && name === player.mode;
          return html`<${AnalyserCard} key=${selectedPacket ? `${name}/selected` : name} result=${results[name]} builtin compact open=${selectedPacket}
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
