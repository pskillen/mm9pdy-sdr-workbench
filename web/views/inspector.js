import { PlotZoom } from "./plot-zoom.js";
import htm from "htm";
import { h } from "preact";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { fmSquelch } from "../decode-model.js";
import { compareHash } from "../compare-model.js";
import { analyseAsRequest } from "../analyse-as-model.js";
import { spanFields } from "../manual-keyup-model.js";
import { SpanEditor } from "./span-editor.js";
import { keyupBlock } from "../id-model.js";
import { CopyRef, runFields } from "./copy-ref.js";
import { attachGestures, createAxis } from "../plots/axis.js";
import { axisLane, clipLane, packetLane, spectrogramLane, traceLane, traceScale, voiceLane } from "../plots/lanes.js";
import { REPLACED, voiceBadges } from "../eye-model.js";
import { loadCapture, loadKeyup } from "../results-cache.js";
import { builtinResult, decodedVoiceSeconds, detailSource, inspectorAudio, playbackPlot } from "../inspector-audio.js";
import { playbackWindow } from "../listen-model.js";
import { Listen, ListenPlayer } from "./listen.js";
import { DecodePanel } from "./decode-panel.js";
import { MessageCard } from "./message-card.js";
import { EyePanel, EyeSkipped, VoiceRow } from "./eye-panel.js";
import { P25Card } from "./p25-card.js";
import { YsfCard } from "./ysf-card.js";
import { DpmrCard } from "./dpmr-card.js";
import { NxdnCard } from "./nxdn-card.js";
import { AnalyserCard, rerunAnalyser } from "./analyser-card.js";
import { PacketCard } from "./packet-card.js";
import { clipText, isClipped } from "../verdict-model.js";
import { captureTime } from "./keyup-strip.js";
import { KeyupVerdict } from "./verdicts.js";
import { openDetail } from "./detail-spectrogram.js";

const html = htm.bind(h);
const MARGIN_S = 0.2;
// The server keeps the two newest revisions; an older one on screen can lose its files.
export { REPLACED };
const BUILTIN_CARDS = ["fm", "levels", "spectra", "audio", "lora", "meshtastic", "meshcore", "text5rm", "textk5"];
const ANALOG_CARDS = ["am", "ssb"];
const LORA_CARDS = ["lora", "meshtastic", "meshcore"];
const EYE_CARDS = ["dmr", "m17", "fsk4"];
const NO_RUNS = [];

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
    const digitalReadings = mode === "ysf"
      ? [["Outer", number(v.outer_hz, 0), "Hz dev"], ["Frames", number(v.ysf_frames, 0), ""]]
      : [["Outer", number(v.outer_hz, 0), "Hz dev"], ["Voice", number(decodedVoiceSeconds(player, v)), "s"]];
    const fmReadings = [["Peak", number(levels.peak_dev_hz, 0), "Hz dev"], ["RMS", number(levels.rms_dev_audio_hz), "Hz dev"]];
    modeTiles = [...signal, ...(digital ? digitalReadings : readings[mode] ?? fmReadings)];
  }
  const tiles = [["Level", number(levels.level_db), "dB"], ...modeTiles, ["Clip", number(levels.clip_frac * 100), "%"]];
  return html`<div class="tiles">${tiles.map(([label, value, unit, title]) => html`<${Tile} key=${label} ...${{ label, value, unit, title }} />`)}</div>`;
}

function VoiceCoverage({ axis, runs, voiceMap }) {
  const bars = useRef(null);
  const visible = useMemo(() => runs.filter((run) => run.state !== "non_voice"), [runs]);
  const reason = voiceMap?.transmissions.map((over, i) => over.reason && `Over ${i + 1}. ${over.reason}`)
    .filter(Boolean).join(" ");
  const label = voiceMap ? "Decoded voice coverage" : "Approximate decoded voice coverage";
  useEffect(() => voiceLane(bars.current, axis, visible), [axis, visible]);
  return html`<div class="lane">
    <div class="lane-label"><strong>${voiceMap ? "Voice" : "Voice (approx.)"}</strong></div>
    <div ref=${bars} class="voice-coverage" role="img" aria-label=${reason ? `${label}. ${reason}` : label}
      title=${reason || label}>
      ${visible.map((run) => html`<span class=${`voice-run voice-${run.state}`}></span>`)}
    </div>
  </div>`;
}

// `onExpand(button)`, when given, adds an Expand button to the label (the detailed spectrogram). It stops the
// pointer reaching the lanes' gestures, which would capture it and seek instead of clicking. `extra`, when given, is
// more controls after Expand (the RF lane's Waterfall link).
export function Lane({ name, sub, canvasRef, kind, missing, source, onExpand, extra }) {
  return html`<div class=${"lane lane-" + kind} data-source=${source}>
    <div class="lane-label"><strong>${name}</strong>${sub && html`<span>${sub}</span>`}
      ${onExpand && html`<button type="button" class="lane-expand" aria-label=${`Expand the ${name} spectrogram`}
        title="A detailed spectrogram of this key-up" onPointerDown=${(event) => event.stopPropagation()}
        onClick=${(event) => onExpand(event.currentTarget)}><span aria-hidden="true">⤢</span><span class="wide-only"> Expand</span></button>`}
      ${extra}
    </div>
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

export function ModeOptions({ menu }) {
  return Object.entries(menu?.groups ?? {}).map(([group, names]) => names.length > 0 && html`<optgroup key=${group} label=${group}>
    ${names.map((name) => html`<option key=${name} value=${name}>${name.toUpperCase()}</option>`)}
  </optgroup>`);
}

function AnalyseAs({ row, run, rev, disabled, pending, onChoose, squelch }) {
  const [menu, setMenu] = useState(null);
  const options = menu?.analysers;
  const [message, setMessage] = useState("");
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    analyseAsRequest(fetch, `api/runs/${run}/revs/${rev}/keyups/${row.n}/analysers`).then((result) => {
      if (!alive.current) return;
      if (result.error) setMessage(result.error);
      else setMenu(result.data);
    });
    return () => { alive.current = false; };
  }, [run, rev, row.n]);
  const saved = row.analyse_as?.analyser;
  const value = pending === undefined ? saved : pending;
  return html`<div class="analyse-as">
    <label>Analyse as <select aria-label="Analyse as" value=${value ?? ""} disabled=${disabled || !options}
      onChange=${(event) => onChoose(row, event.currentTarget.value || null)}>
      <option value="">Automatic</option>
      ${saved && !options?.includes(saved) && html`<option value=${saved}>${saved}</option>`}
      ${pending && pending !== saved && !options?.includes(pending) && html`<option value=${pending}>${pending}</option>`}
      <${ModeOptions} menu=${menu} />
    </select></label>
    ${pending !== undefined && html`<span class="badge badge-pending">Pending</span>`}
    ${squelch && html`<span class="badge">${squelch}</span>`}
    ${message && html`<span class="live-muted" role="status">${message}</span>`}
  </div>`;
}

function ManualSpanControls({ row, revision, disabled, change, onSubmit }) {
  const [fields, setFields] = useState(null);
  return html`<div class="manual-span-controls">
    <div class="span-actions">
      <button type="button" disabled=${disabled} onClick=${() => { setFields(spanFields(change ?? row)); }}>Edit span</button>
      <button type="button" disabled=${disabled} onClick=${() => onSubmit(row.manual, null)}>Remove key-up</button>
    </div>
    ${fields && html`<${SpanEditor} editing=${true} fields=${fields} onFields=${setFields} revision=${revision}
      disabled=${disabled} onSave=${(span) => { onSubmit(row.manual, span); setFields(null); }} onCancel=${() => setFields(null)} />`}
    ${change && html`<span class="badge badge-pending">${change.remove ? "Pending removal" : "Pending span"}</span>`}
  </div>`;
}

// One key-up of one analysis revision: lanes on a single time axis, the audio clip with a playhead across all
// of them, the numbers and the decode. Takes the revision summary, the key-up number and the run ("project/id")
// as props and reads no live signal, so a new revision elsewhere cannot change what is on screen.
export function Inspector({ revision, n, run, onBack, onStep, canStep, onSelect, editDisabled, pendingChoices, pending, onChoose,
  manualDisabled, manualChange, onManualSubmit }) {
  const row = revision.keyups.find((keyup) => keyup.n === n);
  const rev = revision.rev;
  const key = `${run}/${rev}/${n}`;
  const [loaded, setLoaded] = useState(null);
  const [capture, setCapture] = useState(null);
  const [zoomed, setZoomed] = useState(false);
  const [rawKey, setRawKey] = useState(null);
  const [skipKey, setSkipKey] = useState(null);
  const seekRef = useRef(null);
  const playOverRef = useRef(null);
  const plots = useRef(null);
  const canvases = { rf: useRef(null), af: useRef(null), deviation: useRef(null), snr: useRef(null), packets: useRef(null), clip: useRef(null), axis: useRef(null) };
  const extraCanvases = useRef({});
  const playhead = useRef(null);

  useEffect(() => {
    let live = true;
    setLoaded(null);
    setCapture(null);
    setRawKey(null);
    setSkipKey(null);
    setZoomed(false);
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
  const skipped = ready ? loaded.data.skipped : null;
  const player = useMemo(() => row ? inspectorAudio(results, row, run, rev, n, skipped) : {}, [results, row, key, skipped]);
  const activeAudio = rawKey === key ? player.original ?? player.raw : player.available ? player : null;
  const af = playbackPlot(results, player, activeAudio);
  // Expand follows the original FM discriminator or the selected playback WAV.
  const detail = detailSource(player, activeAudio);
  const fmAudio = Boolean(af && (detail?.fm || detail?.analyser === "fm"));
  const measured = builtinResult(results, player.mode);
  const analogue = player.mode === "am" || player.mode === "ssb";
  const envelope = series(measured, player.mode === "am" ? "signed envelope" : "envelope power");
  const signal = analogue ? envelope : deviation;
  const signalName = player.mode === "am" ? "Signed envelope" : player.mode === "ssb" ? "Envelope power"
    : player.digital ? "Symbols" : "FM deviation";
  const power = player.packet ? series(capture, "channel_power") : null;
  const snr = player.packet ? null : series(results?.levels, "snr");
  const spans = useMemo(() => packetSpans(measured?.table), [measured]);
  const hasClip = Boolean(activeAudio);
  const overs = player.voiceMap?.transmissions ?? NO_RUNS;
  const windows = useMemo(() => overs.map((over) => playbackWindow(over, player.available ? player : null)), [overs, player]);
  const playable = useMemo(() => windows.filter(Boolean), [windows]);
  const runs = useMemo(() => {
    if (player.voiceMap) return overs.flatMap((over) => over.runs);
    if (player.digital && player.duration > 0) {
      const t0_s = Math.max(row.t0, player.start);
      const t1_s = Math.min(row.t1, player.start + player.duration);
      return [{ t0_s, t1_s, state: "decoded" }];
    }
    return NO_RUNS;
  }, [player, overs, row]);
  const coverage = useMemo(() => {
    if (!activeAudio) return NO_RUNS;
    if (player.voiceMap && activeAudio === player) return runs.filter((run) => run.state === "decoded");
    return [{ t0_s: activeAudio.start, t1_s: activeAudio.start + (activeAudio.duration ?? Infinity) }];
  }, [activeAudio, player, runs]);
  const skip = skipKey === key;
  // The project's own results, alphabetically; the series each names in its LANES (the summary row) get a lane.
  const own = Object.values(results ?? {}).filter((result) => result?.source === "plugin").sort((a, b) => a.name.localeCompare(b.name));
  const laneNames = (result) => revision.plugins?.[result.name]?.lanes ?? result.lanes ?? [];
  const extraLanes = own.flatMap((result) => laneNames(result).map((name) => ({ key: `${result.name}/${name}`, analyser: result.name, series: series(result, name) }))
    .filter((lane) => lane.series && typeof lane.series.t0 === "number" && lane.series.y));
  const rerun = pendingChoices ? null : (name) => rerunAnalyser(run, name);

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
    return attachGestures(plots.current, axis, (t) => seekRef.current?.(t), canvases.axis.current);
  }, [ready, axis]);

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
        <button type="button" aria-label="Previous key-up" disabled=${!canStep(-1)} onClick=${() => onStep(-1)}>◀</button>
        <button type="button" aria-label="Next key-up" disabled=${!canStep(1)} onClick=${() => onStep(1)}>▶</button>
      </span>`}
    </header>
    <${AnalyseAs} key=${key} row=${row} run=${run} rev=${rev} disabled=${editDisabled || manualChange?.remove} pending=${pending} onChoose=${onChoose}
      squelch=${player.mode === "fm" && fmSquelch(measured?.values)} />
    ${row.manual && onManualSubmit && html`<${ManualSpanControls} key=${key} row=${row} revision=${revision} disabled=${manualDisabled || manualChange?.remove}
      change=${manualChange} onSubmit=${onManualSubmit} />`}
    <${KeyupVerdict} run=${run} rev=${rev} n=${n} onSelect=${onSelect} />
    <${MeasurementTiles} player=${player} levels=${levels} results=${results} />
    ${loaded?.key === key && loaded.error && html`<p class="live-muted" role="alert">${loaded.status === 404 ? REPLACED : "Could not load this key-up. Use Re-analyse in the run header above."}</p>`}
    ${!ready && !(loaded?.key === key && loaded.error) && html`<p class="live-muted">Loading key-up…</p>`}
    ${ready && html`
      <${ListenPlayer} key=${key} player=${player} activeAudio=${activeAudio} axis=${axis} row=${row} runs=${runs}
        windows=${playable} skip=${skip} seekRef=${seekRef} playOverRef=${playOverRef}
        onRaw=${(enabled) => setRawKey(enabled ? key : null)} zoomed=${zoomed} />
      <div class="lanes" ref=${plots} aria-label="Lanes on one time axis. Ctrl+wheel to zoom, drag to pan.">
        <${Lane} kind="rf" name="RF" sub=${rf && range(rf)} canvasRef=${canvases.rf} missing=${!rf && "No RF plot saved."}
          onExpand=${rf && ((opener) => openDetail({ run, rev, n, src: "rf", row, opener }))}
          extra=${rf && html`<a class="lane-expand lane-waterfall" href=${`#/waterfall?run=${run}&rev=${rev}&k=${n}`}
            title="The whole capture as a waterfall, opened on this key-up" onPointerDown=${(event) => event.stopPropagation()}>Waterfall</a>`} />
        ${(player.voiceMap || runs.length > 0) && html`<${VoiceCoverage} axis=${axis} runs=${runs} voiceMap=${player.voiceMap} />`}
        ${!player.packet && html`<${Lane} kind="af" name=${fmAudio ? "FM audio" : "Audio"}
          source=${activeAudio?.label} sub=${af && range(af)} canvasRef=${canvases.af}
          missing=${af ? null : hasClip ? "No plot saved for this audio." : "No audio selected."}
          onExpand=${af && detail && ((opener) => openDetail({ run, rev, n, src: "af", row, opener, audio: detail.fm ? null : detail }))} />`}
        ${!player.packet && ["text5rm", "textk5"].includes(player.mode) && spans.length > 0 && html`<${Lane} kind="packets" name="Packets" sub="Time on air" canvasRef=${canvases.packets} />`}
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
      <${PlotZoom} axis=${axis} />
      <div id="inspector-fm-player"><${Listen} row=${row} axis=${axis} overs=${overs} windows=${windows} skip=${skip}
        onSkip=${(enabled) => setSkipKey(enabled ? key : null)} onPlayOver=${(window) => playOverRef.current?.(window)}
        series=${af} coverage=${coverage} /></div>
      <${DecodePanel} result=${results.fsk2} run=${run} rev=${rev} onRerun=${rerun} />
      ${EYE_CARDS.map((name) => results[name]
        ? html`<${EyePanel} key=${`${key}/${name}`} result=${results[name]} run=${run} rev=${rev} n=${n} onRerun=${rerun} />`
        : loaded.data.skipped?.[name] && html`<${EyeSkipped} key=${name} name=${name} reason=${loaded.data.skipped[name]} />`)}
      ${results.p25 && html`<${P25Card} result=${results.p25} run=${run} rev=${rev} n=${n} onRerun=${rerun} />`}
      ${results.nxdn && html`<${NxdnCard} result=${results.nxdn} run=${run} rev=${rev} n=${n} onRerun=${rerun} />`}
      ${results.dpmr && html`<${DpmrCard} result=${results.dpmr} run=${run} rev=${rev} n=${n} onRerun=${rerun} />`}
      ${results.ysf && results.ysf.source !== "plugin" && html`<${YsfCard} key=${key} result=${results.ysf} run=${run} rev=${rev} n=${n} onRerun=${rerun} />`}
      <section class="analysers" aria-label="Analysers">
        ${results.dtmf && html`<${MessageCard} mode="dtmf" result=${results.dtmf} run=${run} rev=${rev} onRerun=${rerun} />`}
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
          const selectedPacket = (LORA_CARDS.includes(name) || ["text5rm", "textk5"].includes(name)) && name === player.mode;
          if (name === "text5rm" || name === "textk5") {
            return html`<${MessageCard} key=${`${key}/${name}${selectedPacket ? "/selected" : ""}`} mode=${name} result=${results[name]} open=${selectedPacket} run=${run} rev=${rev} n=${n} onRerun=${rerun} />`;
          }
          if (LORA_CARDS.includes(name)) {
            return html`<${PacketCard} key=${`${key}/${name}${selectedPacket ? "/selected" : ""}`} result=${results[name]} open=${selectedPacket} run=${run} rev=${rev} onRerun=${rerun} />`;
          }
          return html`<${AnalyserCard} key=${name} result=${results[name]} builtin compact
            spectrograms=${name !== "spectra" && name !== "fm"} run=${run} rev=${rev} onRerun=${rerun} />`;
        })}
        ${own.map((result) => html`<${AnalyserCard} key=${result.name} result=${result} run=${run} rev=${rev} lanes=${laneNames(result)} onRerun=${rerun} />`)}
        ${Object.entries(row.external ?? {}).sort(([a], [b]) => a.localeCompare(b)).map(([name, values]) => html`<${AnalyserCard} key=${"action:" + name} compact
          result=${{ name, source: "action", status: "ok", values, units: {}, series: [], notes: [] }} run=${run} rev=${rev}
          label=${`${name} action values for this key-up`} />`)}
      </section>
    `}
  </div>`;
}
