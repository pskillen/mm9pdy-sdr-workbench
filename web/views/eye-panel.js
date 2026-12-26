import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import {
  BER_TITLE, DMR_BER_TITLE, DMR_UNITS_HELP, NXDN48_PLAIN_HELP, NXDN48_UNITS_HELP, OFF_STANDARD, RAW_WIDER, STANDARD_NOT_DRAWN, UNITS_HELP, dmrEyesLine, dmrLines, eyeDecodeMode, eyeViews, fittedLevels, headlineUnreliable, isDmr, legacyEye, matchedView, noNominalText, pulseFit, pulseText, standardJudged, viewDoubtful, viewTitle, protocolText, carrierText, caveat, eyeCaption, eyeLabel, figureRows,
  REPLACED, fixed, headline, m17Lines, modeText, skipText, otherNotes, responseText, t5Text, unreliable, unreliableReason, voiceBadges, voiceRow, vsNominalText,
} from "../eye-model.js";
import { drawXY } from "../plots/xy.js";
import { voiceUrl } from "../results-cache.js";
import { AnalyserCard, ValuesTable } from "./analyser-card.js";
import { densityDraws, histogramDraw, named } from "./eye-draws.js";
import { EnlargeButton, enlargeable } from "./figure-modal.js";

const html = htm.bind(h);

// A note with `code` spans: the backtick-quoted parts are set in the mono face.
function Note({ text }) {
  return html`<li>${text.split("`").map((part, i) => (i % 2 ? html`<code key=${i}>${part}</code>` : part))}</li>`;
}

const clock = (seconds) => (Number.isFinite(seconds) ? seconds.toFixed(2) : "0.00");

// Play the stored WAV and pause any other player. The caller supplies the readings and available downloads.
export function VoiceRow({ row, run, rev, n, analyser, label = "Decoded voice" }) {
  const audio = useRef(null);
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    // Another audio element starting (the key-up's clip) pauses this one.
    const onOtherPlay = (event) => { if (event.target !== audio.current) audio.current?.pause(); };
    document.addEventListener("play", onOtherPlay, true);
    return () => document.removeEventListener("play", onOtherPlay, true);
  }, []);
  if (!row.decoded) return html`<div class="eye-voice" data-voice="none"><strong>${label}</strong><span class="eye-voice-reason">${row.reason}</span></div>`;
  const subject = label.toLowerCase();
  const playable = row.wav && n != null;
  const toggle = () => {
    const element = audio.current;
    if (!element) return;
    if (!element.paused) { element.pause(); return; }
    document.querySelectorAll("audio").forEach((other) => { if (other !== element) other.pause(); });
    if (element.ended) element.currentTime = 0;
    element.play().catch(() => {}); // an interrupted or refused play() is not a lost file: only the element's error event says that
  };
  const link = (ext, format) => failed
    ? html`<button type="button" class="button-link" disabled data-download=${ext} title=${REPLACED}>${format}</button>`
    : html`<a class="button-link" href=${voiceUrl(run, rev, n, ext, true, analyser)} download="" data-download=${ext} title=${`Save the ${subject} as ${format}`}>${format}</a>`;
  return html`<div class="eye-voice" data-voice="decoded" role="group" aria-label=${label}>
    <strong class="eye-voice-name">${label}</strong>
    ${playable && html`<button type="button" class="primary eye-voice-play" disabled=${failed} aria-label=${`${playing ? "Pause" : "Play"} the ${subject}`} onClick=${toggle}>${playing ? "❚❚ Pause" : "▶ Play"}</button>
      <audio ref=${audio} src=${voiceUrl(run, rev, n, "wav", false, analyser)} preload="none"
        onError=${() => { setFailed(true); setPlaying(false); }} onPlay=${() => setPlaying(true)} onPause=${() => setPlaying(false)}
        onEnded=${() => { setPlaying(false); setTime(0); }} onTimeUpdate=${(event) => setTime(event.currentTarget.currentTime)}></audio>`}
    ${playable && html`<span class="eye-voice-time" aria-label=${`${label} position`}>${clock(Math.min(time, row.seconds ?? time))} / ${clock(row.seconds)} s</span>`}
    ${row.line != null && html`<span class="eye-voice-line">${row.line}</span>`}
    ${row.badges?.map((badge) => html`<span key=${badge.key} class="badge badge-warn" data-badge=${badge.key} title=${badge.title}>${badge.text}</span>`)}
    ${playable && html`<span class="eye-voice-files">
      ${link("wav", "WAV")}
      ${row.mp3Shown && (row.mp3 ? link("mp3", "MP3") : html`<button type="button" class="button-link" disabled title=${row.mp3Why} data-download="mp3">MP3</button>`)}
    </span>`}
    <div class="eye-voice-notes">
      ${failed && html`<p role="alert">${REPLACED}</p>`}
      ${row.missing && html`<p>${row.missing}</p>`}
      ${row.hint && html`<p>${row.hint}</p>`}
      ${row.mp3Shown && !row.mp3 && html`<p>${row.mp3Why}</p>`}
    </div>
  </div>`;
}

function M17Block({ values }) {
  const { found, lines, ber, old } = m17Lines(values);
  return html`<div class="eye-m17" data-block="m17">
    ${lines.map((line, i) => html`<p key=${i} class=${i === 0 ? "eye-m17-head" : ""}>${line}</p>`)}
    ${ber && html`<p class="eye-ber" title=${BER_TITLE}>${ber}</p>`}
    ${old && html`<p class="eye-ber" data-note="m17-ber-old">${old}</p>`}
    ${found && !ber && html`<p class="eye-ber">No bit error estimate: no frame was decoded.</p>`}
  </div>`;
}

// The DMR block, in the M17 block's styling: the call, the bursts, the embedded LC, the FEC BER and the voice line.
function DmrBlock({ values }) {
  const { found, lines, ber, voice } = dmrLines(values);
  return html`<div class="eye-m17 eye-dmr" data-block="dmr">
    ${lines.map((line, i) => html`<p key=${i} class=${i === 0 ? "eye-m17-head" : ""}>${line}</p>`)}
    ${ber && html`<p class="eye-ber" title=${DMR_BER_TITLE}>${ber}</p>`}
    ${found && !ber && html`<p class="eye-ber">No bit error estimate: no burst was decoded.</p>`}
    ${voice && html`<p class="eye-ber">${voice}</p>`}
  </div>`;
}

const EYE_LABELS = { fsk4: "Eye diagram", dmr: "DMR", m17: "M17" };

// The API only includes skip reasons for analysers relevant to this revision.
export function EyeSkipped({ name, reason }) {
  const label = name === "fsk4" ? "Eye" : EYE_LABELS[name];
  return html`<p class="eye-skipped" role="status" data-analyser=${name}><strong>${label}:</strong> none. ${skipText(reason)}.</p>`;
}

// Which symbol histogram the card draws and what it is called. At 2400 Bd it is the standard view's when the result
// holds one, else the plain RRC view's; no view is "matched" there.
function histogramOf(result) {
  const v = result.values ?? {};
  if (v.baud !== 2400) return { name: "histogram", title: "Symbol histogram (matched)", words: "matched view" };
  if (standardJudged(v) && named(result.series, "histogram_standard")) return { name: "histogram_standard", title: "Symbol histogram (standard view)", words: "standard view" };
  return { name: "histogram", title: "Symbol histogram (plain RRC α 0.2)", words: "plain RRC view" };
}

// The eye card's canvas figures as `{name: draw(canvas, extra) -> mount}`: the eyes, the symbol histogram and
// H(f), each only where the result holds its data. `closed` is the plain decisions' state, which H(f) depends on.
function figureDraws(result, closed, preamble) {
  const v = result.values ?? {};
  // Each view draws its own fitted ticks unless its own levels are doubtful.
  const draws = densityDraws(result, eyeViews(result), false, (name) => eyeLabel(result, name), (r, name) => (viewDoubtful(r, name) ? [] : fittedLevels(r, name)));
  const histogram = histogramDraw(result, {
    name: histogramOf(result).name,
    xTicks: (h) => (v.baud === 2400 ? [-1500, -1000, -500, 0, 500, 1000, 1500] : [-3000, -2000, -1000, 0, 1000, 2000, 3000]).filter((t) => t >= h.x[0] && t <= h.x.at(-1)),
    label: `Symbol histogram, ${histogramOf(result).words}, ${preamble ? "two clusters" : "four clusters"}`,
  });
  if (histogram) draws.histogram = histogram;
  const response = named(result.series, "response");
  const coherence = named(result.series, "coherence");
  if (response) {
    draws.response = (canvas, extra = {}) => drawXY(canvas, response, {
      kind: "line", logX: true, xMin: 10, xMax: Math.min(3600, response.x.at(-1)), yMin: -20, yMax: 6, yTicks: [-20, -15, -10, -5, 0, 5],
      refLines: [{ axis: "y", value: 0 }], dimWhere: coherence ? (i) => coherence.y[i] < 0.5 : null,
      xFormat: (x) => (x >= 1000 ? `${x / 1000}k` : String(x)), xLabel: "Hz", yLabel: "dB re 1 kHz",
      unreliable: closed || response.unreliable === true,
      label: closed ? "H of f, the FM path's response: not a measurement, the eye is too closed" : `H of f, the FM path's response: ${fixed(v.h_db_300hz, 1)} dB at 300 Hz, ${v.baud === 2400 ? "up to 1.4 kHz" : `${fixed(v.h_db_3000hz, 1)} dB at 3 kHz`}`,
      ...extra,
    });
  }
  return draws;
}

// The stored eye result for one key-up, with decode details for mode analysers and older combined results.
export function EyePanel({ result, run, rev, n, onRerun }) {
  const v = result.values ?? {};
  const failed = Boolean(result.status && result.status !== "ok");
  const usable = !failed && Boolean(v.mode);
  const preamble = v.mode === "preamble";
  const closed = headlineUnreliable(v); // the headline's levels; H(f) follows the plain decisions (`unreliable`)
  const responseClosed = unreliable(v);
  const views = eyeViews(result);
  const judged = standardJudged(v);
  const [view, setView] = useState(matchedView(result.values));
  const canvases = useRef({});
  const onSwitchKey = (event) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const at = views.findIndex(({ name }) => name === view);
    const next = views[(at + step + views.length) % views.length].name;
    setView(next);
    const buttons = event.currentTarget.querySelectorAll("button");
    requestAnimationFrame(() => buttons[views.findIndex(({ name }) => name === next)]?.focus());
  };
  const bind = (name) => (element) => { canvases.current[name] = element; };

  // One draw function per figure: the card's canvas and the enlarged modal both call it (`extra` adds a larger font).
  const draws = usable ? figureDraws(result, responseClosed, preamble) : {};
  useEffect(() => {
    if (!usable) return undefined;
    const mounts = Object.entries(draws).filter(([name]) => canvases.current[name]).map(([name, draw]) => draw(canvases.current[name]));
    return () => mounts.forEach((mount) => mount.destroy());
  }, [result]);
  // The props that make a figure open larger, and the enlarge icon inside it.
  const enlarge = (name, title, ratio, tall = false) => draws[name] ? enlargeable({ title, kind: "canvas", ratio, tall, draw: draws[name] }) : {};
  const button = (name, title) => draws[name] && html`<${EnlargeButton} title=${title} />`;

  const rerun = legacyEye(result) && onRerun ? () => onRerun() : onRerun;
  const card = (extra, children) => html`<${AnalyserCard} result=${result} builtin className="eye-panel" label=${EYE_LABELS[result.name]} run=${run} rev=${rev} onRerun=${rerun} extra=${extra}>${children}<//>`;
  if (!usable) {
    const notes = result.notes ?? [];
    return card(null, html`
      <p class="live-muted" role="alert">This key-up has no eye figures.</p>
      ${v.sync === false && html`<${ValuesTable} values=${v} units=${result.units} />`}
      ${notes.length > 0 && html`<ul class="eye-notes">${notes.map((note) => html`<${Note} key=${note} text=${note} />`)}</ul>`}`);
  }
  const figures = !preamble && result.table ? figureRows(result) : null;
  const vs = vsNominalText(v);
  const notes = otherNotes(result);
  const voice = voiceRow(v, result.notes);
  const hasResponse = Boolean(named(result.series, "response"));
  const hasHistogram = Boolean(named(result.series, "histogram"));
  const dmr = isDmr(v);
  const matched = matchedView(v);
  const mode = eyeDecodeMode(result);
  const voiceAnalyser = result.name === "fsk4" ? undefined : result.name;
  const rawWider = !preamble && v.baud !== 2400 && v.eye_open_raw > v.eye_open; // at 2400 Bd the pulse line says it
  const fit = pulseFit(v);
  const histogram = histogramOf(result);
  const four = views.length === 4;
  return card(html`<span class="eye-mode">${preamble ? "Preamble" : modeText(v)}${v.protocol ? ` · ${protocolText(v)}` : ""}</span>
    ${fit === "plain_rrc" && html`<span class="badge badge-warn" data-badge="off_standard" title=${OFF_STANDARD.title}>${OFF_STANDARD.text}</span>`}
    ${voiceBadges(v).map((badge) => html`<span key=${badge.key} class="badge badge-warn" data-badge=${badge.key} title=${badge.title}>${badge.text}</span>`)}`, html`
    ${result.status && result.status !== "ok" && html`<p class="live-muted" role="alert">This analyser reported: ${result.status}.</p>`}
    ${v.sync === false && html`<${ValuesTable} values=${v} units=${result.units} />`}
    ${!preamble && html`<p class=${"eye-headline" + (closed ? " is-unreliable" : "")}>${headline(v)}</p>`}
    ${fit && html`<p class="eye-shaping" data-pulse=${fit}>${pulseText(v)}</p>`}
    ${dmr && !preamble && html`<p class="eye-help eye-dmr-eyes">${dmrEyesLine(v)}</p>`}
    ${closed && html`<p class="eye-unreliable" role="note"><strong>Unreliable.</strong> ${unreliableReason(result)}</p>`}
    ${preamble && html`<div class="eye-preamble">
      <dl class="eye-preamble-figures">
        <div><dt>Raw peak</dt><dd>${fixed(v.preamble_raw_peak_hz / 1000, 2)} kHz</dd></div>
        <div><dt>RMS</dt><dd>${fixed(v.preamble_raw_rms_hz / 1000, 2)} kHz</dd></div>
        <div class="is-matched"><dt>Matched (RRC α 0.5)</dt><dd>${fixed(v.preamble_matched_hz / 1000, 2)} kHz</dd></div>
      </dl>
      <p class="eye-rule">${t5Text(v)}</p>
    </div>`}
    ${!preamble && result.density && html`
      <div class=${"eye-switch" + (four ? " eye-switch-four" : "")} role="radiogroup" aria-label="Eye view" onKeyDown=${onSwitchKey}>
        ${views.map(({ name, short }) => html`<button type="button" role="radio" key=${name} aria-checked=${view === name} tabindex=${view === name ? 0 : -1}
          class=${view === name ? "is-on" : ""} onClick=${() => setView(name)}>${short}</button>`)}
      </div>
      <div class=${"eye-views" + (four ? " eye-views-four" : views.length === 2 ? " eye-views-two" : "")}>
        ${views.map(({ name }) => html`<figure key=${name} class=${"eye-view" + (draws[name] ? " enlargeable" : "") + (name === matched ? " is-matched" : "")} data-view=${name} data-active=${view === name} ...${enlarge(name, viewTitle(name, v), 8 / 7)}>
          <figcaption class="eye-title">${viewTitle(name, v)}</figcaption>
          ${draws[name] ? html`<canvas ref=${bind(name)} role="img"></canvas>` : html`<p class="eye-view-missing" role="note">${STANDARD_NOT_DRAWN}</p>`}
          ${button(name, viewTitle(name, v))}
          <figcaption class="eye-caption">${eyeCaption(result, name)}</figcaption>
        </figure>`)}
      </div>`}
    ${figures && html`<table class="eye-figures">
      <thead><tr><th scope="col"></th>${figures.views.map(({ name, short }) => html`<th scope="col" key=${name} class=${name === matched ? "is-matched" : ""}>${short}</th>`)}</tr></thead>
      <tbody>${figures.rows.map((row) => html`<tr key=${row.key} data-figure=${row.key} class=${closed && v.baud !== 2400 && ["outer_hz", "inner_hz", "ratio"].includes(row.key) ? "is-unreliable" : ""}>
        <th scope="row">${row.label}${row.unit && html` <span class="unit">${row.unit}</span>`}</th>
        ${row.cells.map((cell, i) => html`<td key=${i} class=${(views[i].name === matched ? "is-matched" : "") + (v.baud === 2400 && ["outer_hz", "inner_hz", "ratio"].includes(row.key) && viewDoubtful(result, views[i].name) ? " is-unreliable" : "")}>${cell}</td>`)}
      </tr>`)}</tbody>
    </table>`}
    ${!preamble && vs && html`<p class="eye-vs">${vs}</p>`}
    ${!preamble && !vs && html`<p class="eye-vs live-muted">${noNominalText(v)}</p>`}
    ${figures && html`<p class="eye-help">${mode === "dmr" ? DMR_UNITS_HELP : v.baud === 2400 ? (judged ? NXDN48_UNITS_HELP : NXDN48_PLAIN_HELP) : UNITS_HELP}</p>`}
    ${rawWider && html`<p class="eye-help">${RAW_WIDER}</p>`}
    <p class="eye-carrier">${carrierText(v)}</p>
    ${(hasHistogram || hasResponse) && html`<div class="eye-plots">
      ${hasHistogram && html`<figure class=${"eye-plot" + (draws.histogram ? " enlargeable" : "")} ...${enlarge("histogram", histogram.title, 4 / 3, true)}><figcaption class="eye-title">${histogram.title}</figcaption><canvas ref=${bind("histogram")} role="img"></canvas>${button("histogram", histogram.title)}${preamble && html`<figcaption class="eye-caption">Bars depend on the sampling phase; read the figures above.</figcaption>`}</figure>`}
      ${hasResponse && html`<figure class=${"eye-plot" + (draws.response ? " enlargeable" : "")} ...${enlarge("response", "H(f), the FM path" + (responseClosed ? " · not a measurement" : ""), 4 / 3, true)}><figcaption class="eye-title">H(f), the FM path${responseClosed ? " · not a measurement" : ""}</figcaption><canvas ref=${bind("response")} role="img"></canvas>${button("response", "H(f), the FM path")}</figure>`}
    </div>`}
    ${hasResponse && html`<p class="eye-response">${responseText(v)}</p>`}
    ${hasResponse && caveat(result) && html`<p class="eye-help">${caveat(result)}</p>`}
    ${mode === "dmr" && html`<${DmrBlock} values=${v} />`}
    ${mode === "m17" && html`<${M17Block} values=${v} />`}
    ${voice && html`<${VoiceRow} key=${`${rev}/${n}`} row=${voice} run=${run} rev=${rev} n=${n} analyser=${voiceAnalyser} />`}
    ${notes.length > 0 && html`<ul class="eye-notes">${notes.map((note) => html`<${Note} key=${note} text=${note} />`)}</ul>`}
  `);
}
