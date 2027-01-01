import htm from "htm";
import { h } from "preact";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "preact/hooks";
import { captureToMedia, playbackPosition, seekPosition, spectrumModel } from "../listen-model.js";
import { drawXY } from "../plots/xy.js";
import { REPLACED } from "../eye-model.js";

const html = htm.bind(h);
const NO_WINDOWS = [];

function Scrub({ row, runs, position, seek }) {
  const length = row.t1 - row.t0;
  const offset = Math.min(length, Math.max(0, position - row.t0));
  const bands = useMemo(() => {
    const percent = (t) => 100 * Math.min(1, Math.max(0, (t - row.t0) / length));
    return runs.filter((run) => run.state !== "non_voice").map((run) => html`
      <span class=${`voice-run voice-${run.state}`} style=${{
        left: `${percent(run.t0_s)}%`, right: `${100 - percent(run.t1_s)}%`,
      }}></span>`);
  }, [row, length, runs]);

  function keydown(event) {
    const keys = {
      ArrowLeft: -length / 100, ArrowDown: -length / 100,
      ArrowRight: length / 100, ArrowUp: length / 100,
      PageDown: -length / 10, PageUp: length / 10,
      Home: -offset, End: length - offset,
    };
    const delta = keys[event.key];
    if (delta == null) return;
    event.preventDefault();
    seek(row.t0 + Math.min(length, Math.max(0, offset + delta)), delta < 0);
  }
  return html`<div class="listen-scrub">
    <div class="listen-scrub-track" aria-hidden="true">
      ${bands}
      <span class="listen-scrub-cursor" style=${{ left: `${100 * offset / length}%` }}></span>
    </div>
    <input type="range" min="0" max=${length} step="any" value=${offset}
      aria-label="Seek in key-up" aria-valuetext=${`${offset.toFixed(2)} seconds from start`}
      onInput=${(event) => {
        const at = seek(row.t0 + event.currentTarget.valueAsNumber);
        event.currentTarget.value = Math.min(length, Math.max(0, at - row.t0));
      }} onKeyDown=${keydown} />
  </div>`;
}

// The Inspector's main player, lane pointer, and phone strip all move this audio element on the same axis.
export function ListenPlayer({ player, activeAudio, row, axis, runs, windows, skip, seekRef, playOverRef,
  onRaw, zoomed }) {
  const audio = useRef(null);
  const selected = useRef(null);
  const switching = useRef(null);
  const toggleRef = useRef(null);
  const [playing, setPlaying] = useState(false);
  const [position, setPosition] = useState(null);
  const [error, setError] = useState("");
  const media = activeAudio ?? player.raw;
  const skipWindows = skip && activeAudio === player ? windows : NO_WINDOWS;

  function show(at) {
    axis.setPlayhead(at);
    setPosition(at);
  }

  function move(element, at) {
    const duration = Number.isFinite(element.duration) ? element.duration : media.duration ?? Infinity;
    element.currentTime = captureToMedia(at, media.start, duration);
    const position = media.start + element.currentTime;
    show(position);
    return position;
  }

  function seek(at, backwards = false) {
    const element = audio.current;
    if (!element || !activeAudio) return;
    selected.current = null;
    const target = seekPosition(at, skipWindows, backwards);
    if (target.stop) element.pause();
    return move(element, target.at);
  }
  seekRef.current = seek;

  function play(element) {
    setError("");
    element.play().catch((failure) => {
      if (element !== audio.current || failure.name === "AbortError") return;
      setError(element.error ? REPLACED : "The browser would not play this clip.");
    });
  }

  // Both FM clips have the same clock. Restore the position on the new element
  // before playback, including when the listener has paused or scrubbed.
  function switchFm(original) {
    const element = audio.current;
    switching.current = { time: element.currentTime, resume: !element.paused };
    element.pause();
    onRaw(original);
  }

  useLayoutEffect(() => {
    const pending = switching.current;
    if (!pending) return;
    switching.current = null;
    setError("");
    audio.current.currentTime = pending.time;
    if (pending.resume) play(audio.current);
  }, [media?.src]);

  function toggle(raw = false) {
    const element = audio.current;
    if (!element || (!activeAudio && !raw)) return;
    if (!element.paused) {
      element.pause();
      return;
    }
    if (raw) onRaw(true);
    selected.current = null;
    // Ordinary FM starts at the key-up, after the receiver's noise click in the leading context.
    const start = Math.max(row.t0, media.start);
    const current = Math.max(start, media.start + element.currentTime);
    const target = playbackPosition(current, skipWindows);
    if (element.ended || target.stop) move(element, skipWindows[0]?.start ?? start);
    else if (axis.playhead == null || target.at !== media.start + element.currentTime) move(element, target.at);
    play(element);
  }
  toggleRef.current = activeAudio ? toggle : null;

  playOverRef.current = (window) => {
    const element = audio.current;
    if (!element || !window) return;
    selected.current = window;
    move(element, window.start);
    play(element);
  };

  function tick(element) {
    if (element.paused || element.seeking) return;
    const at = media.start + element.currentTime;
    const target = playbackPosition(at, skipWindows, selected.current);
    if (target.stop) {
      element.pause();
      selected.current = null;
    }
    if (target.at !== at) move(element, target.at);
    else show(at);
  }

  useEffect(() => {
    if (!playing) return;
    let frame = requestAnimationFrame(function step() {
      if (audio.current) tick(audio.current);
      frame = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(frame);
  }, [playing, media, skipWindows]);

  useEffect(() => {
    const onKey = (event) => {
      if (event.code !== "Space" || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.target?.closest?.("input,textarea,select,button,summary,a") || event.target?.isContentEditable) return;
      if (!toggleRef.current || document.querySelector("dialog[open]")) return;
      event.preventDefault();
      toggleRef.current();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const elapsed = Math.min(row.length_s, Math.max(0, (position ?? row.t0) - row.t0));
  return html`<div class=${player.packet ? "player player-packets" : "player"} role="group"
    aria-label=${player.packet ? "Packet mode" : "Audio player"}>
    ${!player.packet && html`<button type="button" class="primary" disabled=${!activeAudio} aria-label=${playing ? "Pause" : "Play"}
      onClick=${() => toggle()}>${playing ? "❚❚ Pause" : "▶ Play"}</button>`}
    ${activeAudio && html`<span class="player-time" aria-label="Playback position">${elapsed.toFixed(2)} / ${row.length_s.toFixed(2)} s</span>
      ${player.original ? html`
        <select aria-label="FM audio" value=${activeAudio === player ? "filtered" : "original"}
          onChange=${(event) => switchFm(event.currentTarget.value === "original")}>
          <option value="filtered">Filtered</option>
          <option value="original">Original</option>
        </select>` : html`<span class="player-source">${activeAudio.label}</span>`}
      ${player.mode === "fm" && html`<a class="fm-download" href=${activeAudio.src}
        download=${`k${String(row.n).padStart(2, "0")}-${activeAudio.detail ? "filtered" : "original"}.wav`}
        aria-label=${`Download ${activeAudio.detail ? "filtered" : "original"} FM WAV`}>WAV</a>`}
      <span class="player-hint">Space plays and pauses. Click a lane to seek.</span>
      <${Scrub} row=${row} runs=${runs} position=${position ?? row.t0} seek=${seek} />`}
    ${!activeAudio && html`<span class="player-reason">${player.reason}</span>`}
    ${!activeAudio && player.raw && html`<button type="button" onClick=${() => toggle(true)}>Play raw FM</button>`}
    ${zoomed && html`<button type="button" onClick=${() => axis.reset()}>Reset zoom</button>`}
    ${error && html`<span class="badge badge-silent" role="alert">${error}</span>`}
    ${media && html`<audio key=${media.src} ref=${audio} src=${media.src} preload=${activeAudio ? "auto" : "none"}
      onError=${() => setError(REPLACED)} onPlay=${() => setPlaying(true)}
      onPause=${(event) => {
        show(media.start + event.currentTarget.currentTime);
        setPlaying(false);
      }}
      onTimeUpdate=${(event) => tick(event.currentTarget)} onEnded=${(event) => {
        const at = media.start + event.currentTarget.currentTime;
        const target = playbackPosition(at, skipWindows, selected.current);
        if (target.at !== at) move(event.currentTarget, target.at);
        else show(at);
        selected.current = null;
        setPlaying(false);
      }}></audio>`}
  </div>`;
}

function AudioSpectrum({ axis, series, coverage, voice }) {
  const cursor = useRef(null);
  const average = useRef(null);
  const [showCursor, setShowCursor] = useState(false);
  const model = useMemo(() => spectrumModel(series, coverage), [series, coverage]);
  const averageLabel = voice ? "Whole-voice average" : "Average audio spectrum";
  useEffect(() => {
    if (model.x.length < 2) return;
    const [lo, hi] = series.db;
    const options = { xLabel: "Frequency (Hz)", yLabel: "FFT power (dB)", yMin: lo, yMax: Math.max(lo + 1, hi) };
    const y = Array(model.x.length).fill(null);
    const cursorPlot = drawXY(cursor.current, { x: model.x, y }, { ...options, label: "Cursor spectrum" });
    const averagePlot = model.average && drawXY(average.current, { x: model.x, y: model.average },
      { ...options, label: averageLabel });
    let last;
    const update = (at) => {
      const i = model.rowAt(at);
      if (i === last) return;
      last = i;
      setShowCursor(i >= 0);
      if (i >= 0) y.splice(0, y.length, ...model.row(i));
      else y.fill(null);
      cursorPlot.redraw();
    };
    update(axis.playhead);
    const unsubscribe = axis.onPlayhead(update);
    return () => { unsubscribe(); cursorPlot.destroy(); averagePlot?.destroy(); };
  }, [axis, model, series, averageLabel]);

  return html`<div class="listen-spectrum">
    <h4>Audio spectrum</h4>
    <p>Estimated from the saved spectrogram.</p>
    <div class="listen-spectrum-plots">
      <figure><figcaption>At cursor</figcaption>
        <canvas ref=${cursor} hidden=${!showCursor}></canvas>
        ${!showCursor && html`<p>No spectrum at the cursor.</p>`}
      </figure>
      <figure><figcaption>${averageLabel}</figcaption>
        ${model.average ? html`<canvas ref=${average}></canvas>` : html`<p>No covered spectrum rows.</p>`}
      </figure>
    </div>
  </div>`;
}

export function Listen({ row, axis, overs, windows, skip, onSkip, onPlayOver, series, coverage }) {
  if (!overs.length && !series) return null;
  return html`<section class="listen" aria-label="Listen">
    ${overs.length > 0 && html`<div class="listen-heading">
      <h3>Transmissions</h3>
      ${windows.some(Boolean) && html`<div class="segments listen-mode" role="group" aria-label="Gap playback">
        <button type="button" aria-pressed=${!skip} onClick=${() => onSkip(false)}>Real time</button>
        <button type="button" aria-pressed=${skip} onClick=${() => onSkip(true)}>Skip gaps</button>
      </div>`}
    </div>
    <div class="listen-legend" aria-label="Voice strip key">
      <span><i class="voice-run voice-decoded"></i>Decoded</span>
      <span><i class="voice-run voice-lost"></i>Lost</span>
      <span><i class="voice-run voice-unavailable"></i>Unavailable</span>
    </div>
    <ol class="listen-overs">
      ${overs.map((over, i) => html`<li key=${over.id} data-transmission=${over.id}>
        <button type="button" disabled=${!windows[i]} aria-label=${`Play over ${i + 1}`} onClick=${() => onPlayOver(windows[i])}>▶</button>
        <div>
          <strong>Over ${i + 1}</strong>
          <span class="listen-over-time">+${Math.max(0, over.t0_s - row.t0).toFixed(2)} s · ${(over.t1_s - over.t0_s).toFixed(2)} s long</span>
          ${!windows[i] && html`<p>${over.reason || "No saved voice for this transmission."}</p>`}
        </div>
      </li>`)}
    </ol>`}
    ${series ? html`<${AudioSpectrum} axis=${axis} series=${series} coverage=${coverage} voice=${!!overs.length && windows.some(Boolean)} />`
      : overs.length > 0 && html`<p>No saved audio spectrum.</p>`}
  </section>`;
}
