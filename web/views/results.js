import htm from "htm";
import { h } from "preact";
import { useCallback, useEffect, useMemo, useRef, useState } from "preact/hooks";
import { matchKeyup } from "../match.js";
import { editBlocked, matchEditedKeyup } from "../analyse-as-model.js";
import { loadSummary, loadTable, loadTests } from "../results-cache.js";
import { filterText, findRow, rowId, stepKeyup, visibleKeyups } from "../table-model.js";
import { analysisJob, editSelection, selectedKeyup, serverState, shownResults } from "../state.js";
import { phoneWidth } from "../ws.js";
import { useCapture } from "./freerun.js";
import { keyupBlock, runBlock } from "../id-model.js";
import { CopyRef, runFields } from "./copy-ref.js";
import { ChoiceBar, useChoices } from "./analyse-as.js";
import { Inspector } from "./inspector.js";
import { RunCards } from "./run-cards.js";
import { ResultsList } from "./results-list.js";
import { ResultsTabs, RowTiles, StepsTable, TagTable } from "./results-table.js";
import { RunVerdict } from "./run-verdict.js";
import { CaptureView } from "./capture-view.js";
import { Overview } from "./overview.js";
import { ReviewPreview } from "./review-preview.js";
import { useMarking } from "./manual-keyups.js";
import { SpanEditor } from "./span-editor.js";
import { useKeys } from "../keyboard.js";
import { chooseColourBy, colourOptions, keyupColours, rememberColourBy, rememberedColourBy, rowColours } from "../keyup-colour.js";

const html = htm.bind(h);
export function Results({ phone }) {
  const { bench, recording } = useCapture();
  // Results arrive by toast and Show; the Bench never loads an older run's results by itself.
  const run = recording?.run ?? bench;
  const seen = useRef(null);
  // The run is briefly unknown while the page re-reads it after Stop; keep showing the last one.
  if (run) seen.current = `${run.project}/${run.id}`;
  const key = seen.current;
  const shown = shownResults.value;
  const job = analysisJob.value;

  const wanted = shown && shown.run === key ? shown : null;
  const busy = job && job.run === key && ["queued", "running"].includes(job.status);
  let idle = "No results to show yet.";
  if (busy) idle = "Analysing…";
  else if (recording?.run) idle = "Results appear when the run stops, or choose Analyse now.";
  return html`<${ReviewPanels} wanted=${wanted} phone=${phone} idle=${idle} />`;
}

// ◀ #n · i of N ▶: steps through the key-ups on screen. `shown` is that list, `selected` a key-up number or null.
function KeyupStepper({ shown, selected, onStep }) {
  const at = shown.findIndex(({ n }) => n === selected);
  const label = at < 0 ? `— of ${shown.length}` : `#${selected} · ${at + 1} of ${shown.length}`;
  return html`<span class="keyup-stepper" role="group" aria-label="Step through key-ups. Left and right arrow keys work too.">
    <button type="button" aria-label="Previous key-up in the list" disabled=${at === 0} onClick=${() => onStep(-1)}>◀</button>
    <span class="keyup-stepper-at" aria-live="polite">${label}</span>
    <button type="button" aria-label="Next key-up in the list" disabled=${at === shown.length - 1} onClick=${() => onStep(1)}>▶</button>
  </span>`;
}

// The Results and Inspector panels for one analysis revision: `wanted` is `{run: "project/id", rev}` or null, `idle`
// the sentence to show while there is nothing to list. The bench follows its own run; the Runs view opens any run.
export function ReviewPanels({ wanted, phone, idle }) {
  const job = analysisJob.value;
  const recording = serverState.value.recording?.value;
  const editDisabled = editBlocked(recording, job, wanted?.run);
  const [loaded, setLoaded] = useState(null);
  useEffect(() => {
    if (!wanted) {
      setLoaded(null);
      return;
    }
    let live = true;
    const [project, id] = wanted.run.split("/");
    loadSummary(project, id, wanted.rev).then(
      (summary) => live && setLoaded({ key: wanted.run, summary }),
      () => live && setLoaded({ key: wanted.run, error: true }),
    );
    return () => { live = false; };
  }, [wanted?.run, wanted?.rev]);

  const ready = wanted && loaded && loaded.key === wanted.run && loaded.summary?.rev === wanted.rev;
  const summary = ready ? loaded.summary : null;
  // The revision's votes: a revision made before tests existed has none, and its list keeps its own Export menu.
  const [votes, setVotes] = useState(null);
  useEffect(() => {
    setVotes(null);
    if (!summary) return undefined;
    let live = true;
    loadTests(wanted.run, summary.rev).then((tests) => live && setVotes({ key: `${wanted.run}/${summary.rev}`, tests }), () => live && setVotes({ key: `${wanted.run}/${summary.rev}`, tests: false }));
    return () => { live = false; };
  }, [summary]);
  const tests = summary && votes?.key === `${wanted.run}/${summary.rev}` ? votes.tests : null;
  // The results table of the revision: a revision made before tables existed has none, and neither does a free run
  // whose key-ups carry no tags, so those keep the plain list.
  const [tableState, setTableState] = useState(null);
  useEffect(() => {
    if (!summary) {
      setTableState(null);
      return undefined;
    }
    let live = true;
    const key = `${wanted.run}/${summary.rev}`;
    loadTable(wanted.run, summary.rev).then((table) => live && setTableState({ key, table }), () => live && setTableState({ key, table: null }));
    return () => { live = false; };
  }, [summary]);
  // While a new revision's table loads the run's previous one stays, so Show does not flash the plain list.
  const table = summary && tableState?.key.startsWith(`${wanted.run}/`) && tableState.table?.group_by?.length ? tableState.table : null;
  // The tab and the chosen table row belong to the run; a new revision keeps them (the row is found again by its tag
  // values) and shows its own counts only after Show.
  const [tab, setTab] = useState({ run: null, id: "tag" });
  const [rowChoice, setRowChoice] = useState({ run: null, id: null });
  const tabId = !table ? "all" : tab.run === wanted?.run ? tab.id : table.timeline ? "tag" : "all";
  const row = table && rowChoice.run === wanted?.run ? findRow(table, rowChoice.id) : null;
  // Colour by: remembered per project and kind of run; Table row by default for a timeline run, Off for a free one.
  // The kind is known once the run's table has loaded (or failed to), so nothing is coloured before then.
  const kindKnown = Boolean(summary && tableState?.key.startsWith(`${wanted.run}/`));
  const project = wanted ? wanted.run.split("/")[0] : "";
  const timelineRun = Boolean(table?.timeline);
  const [colourPick, setColourPick] = useState(null);
  const colourStore = `${project}/${timelineRun}`;
  const colourChoices = useMemo(() => (summary ? colourOptions(summary.keyups, table) : []), [summary, table]);
  const remembered = colourPick?.store === colourStore ? colourPick.by : rememberedColourBy(project, timelineRun);
  const colourBy = chooseColourBy(remembered, colourChoices, table);
  const colours = useMemo(() => (summary && kindKnown ? keyupColours(summary.keyups, colourBy, table) : null), [summary, kindKnown, colourBy, table]);
  const tableColours = useMemo(() => rowColours(table, colourBy), [table, colourBy]);
  const pickColour = (by) => {
    rememberColourBy(project, timelineRun, by);
    setColourPick({ store: colourStore, by });
  };
  const summaryRef = useRef(null);
  summaryRef.current = summary;
  const wantedRef = useRef(null);
  wantedRef.current = wanted;
  const tableRef = useRef(null);
  tableRef.current = table;

  // The selection follows a Show to the new revision; it never changes on its own before that.
  useEffect(() => {
    if (job?.status === "error" && editSelection.peek()?.run === job.run) editSelection.value = null;
  }, [job]);
  const chosen = selectedKeyup.value;
  const edited = editSelection.value;
  useEffect(() => {
    const current = selectedKeyup.peek();
    if (!summary) return;
    if (edited?.run === wanted.run && edited.rev < summary.rev) {
      const row = edited.removed ? null : matchEditedKeyup(edited, summary);
      if (row && edited.open && phone && !history.state?.inspector) history.pushState({ inspector: true }, "");
      selectedKeyup.value = row ? { run: edited.run, rev: summary.rev, n: row.n, manual: row.manual, t0: row.t0, t1: row.t1, open: edited.open } : null;
      editSelection.value = null;
    } else if (current && current.run !== wanted.run) {
      selectedKeyup.value = null;
    } else if (current && current.rev !== summary.rev) {
      const row = matchKeyup(current, summary);
      selectedKeyup.value = row ? { run: current.run, rev: summary.rev, n: row.n, manual: row.manual, t0: row.t0, t1: row.t1, open: current.open } : null;
    }
  }, [summary, edited]);
  const selected = summary && chosen && chosen.run === wanted.run && chosen.rev === summary.rev ? chosen : null;
  const selectedRef = useRef(null);
  selectedRef.current = selected;
  // The key-ups on screen: a chosen table row's, or all of them. Prev/next and the arrow keys walk these.
  const shown = summary ? visibleKeyups(summary.keyups, row ? row.keyups : null) : [];
  const shownRef = useRef(shown);
  shownRef.current = shown;
  // `open: false` moves the highlight only: on a phone the list and strip stay on screen.
  const select = useCallback((n, { open = true } = {}) => {
    const current = summaryRef.current;
    const row = current?.keyups.find((keyup) => keyup.n === n);
    if (!row) return;
    // On a phone the open inspector is a step of its own: the browser's Back button returns to the list.
    if (open && phoneWidth.matches && !history.state?.inspector) history.pushState({ inspector: true }, "");
    selectedKeyup.value = { run: wantedRef.current.run, rev: current.rev, n, manual: row.manual, t0: row.t0, t1: row.t1, open };
  }, []);
  const pinEdit = useCallback((row, rev, run) => {
    const selection = { run, rev, n: row.n, manual: row.manual, removed: row.removed, open: row.open ?? true };
    editSelection.value = selection;
    return selection;
  }, []);
  const step = useCallback((delta, options) => {
    const next = stepKeyup(shownRef.current, selectedRef.current?.n, delta);
    if (next != null) select(next, options);
  }, [select]);
  // Whether ◀ or ▶ goes anywhere from the selection, within the key-ups on screen.
  const canStep = (delta) => stepKeyup(shown, selected?.n, delta) != null;
  // Prev/next on the Results side keeps the Inspector as it is: open stays open, closed stays closed.
  const browse = useCallback((delta) => step(delta, { open: Boolean(selectedRef.current?.open) }), [step]);
  const close = useCallback(() => {
    const now = selectedKeyup.peek();
    if (now) selectedKeyup.value = { ...now, open: false };
  }, []);
  const back = useCallback(() => {
    if (history.state?.inspector) history.back();
    else close();
  }, [close]);
  useEffect(() => {
    addEventListener("popstate", close);
    return () => removeEventListener("popstate", close);
  }, [close]);
  const chooseRow = useCallback((chosen) => {
    setRowChoice({ run: wantedRef.current.run, id: rowId(tableRef.current, chosen) });
    const first = chosen.keyups[0];
    if (first != null && !phoneWidth.matches) select(first);
  }, [select]);
  const loadSteps = useCallback(async () => {
    const response = await fetch(`api/runs/${wantedRef.current.run}/export/run.json`);
    if (!response.ok) throw new Error("run.json");
    const record = await response.json();
    return Array.isArray(record.steps) ? record.steps : [];
  }, []);
  const inspecting = Boolean(phone && selected?.open);
  // Left and right step through the key-ups on screen; not while the phone's Inspector covers the list.
  useKeys({
    ArrowLeft: () => (ready && !inspecting && shown.length ? browse(-1) : false),
    ArrowRight: () => (ready && !inspecting && shown.length ? browse(1) : false),
  });
  const failed = wanted && loaded?.key === wanted.run && loaded.error;
  const recordingActive = ["starting", "recording", "stopping"].includes(recording?.state);
  const draft = useChoices(wanted?.run, summary, job, selected, pinEdit);
  const pendingChoices = draft.count > 0 || Boolean(draft.status);
  const [detection, setDetection] = useState(null);
  const choiceDisabled = editDisabled || Boolean(summary?.provisional);
  const spanDisabled = choiceDisabled || recordingActive || Boolean(draft.status);
  const bar = html`<${ChoiceBar} draft=${draft} disabled=${choiceDisabled} />`;
  const revisionKey = summary ? `${wanted.run}/${summary.rev}` : "";
  const expanded = detection === revisionKey;
  const plotKey = `${revisionKey}/${tabId}/${rowChoice.id}/${selected?.n}/${inspecting}/${phone}`;
  const mark = useMarking(plotKey, spanDisabled);
  const plot = { marking: mark.marking, span: mark.span, onPreview: mark.onPreview, onComplete: mark.onComplete };
  const captureView = ready && html`<${CaptureView} key=${revisionKey} revision=${summary} run=${wanted.run} ...${plot} />`;
  return html`
    <section class="panel results-panel" aria-label="Results" hidden=${inspecting}>
      <div class="panel-head">
        <h2>Results</h2>
        <${CopyRef} watch=${wanted ? [wanted.run] : []} disabled=${!summary} make=${(runs) => runBlock(runFields(runs, wanted.run, summary.rev, Boolean(summary.provisional)))} />
      </div>
      ${!inspecting && bar}
      <div class="results-body">
        ${ready && summary.keyup_notices?.length > 0 && html`<div class="revision-notes" role="status"><ul>${summary.keyup_notices.map((note) => html`<li key=${note}>${note}</li>`)}</ul></div>`}
        ${ready && tests && html`<${RunVerdict} pendingChoices=${pendingChoices} summary=${summary} run=${wanted.run} tests=${tests} onSelect=${select} />`}
        ${ready && html`<${RunCards} pendingChoices=${pendingChoices} summary=${summary} run=${wanted.run} />`}
        ${ready && html`<div class="capture-mark">
          <div class="capture-mark-bar"><button type="button" aria-pressed=${mark.active} disabled=${spanDisabled} onClick=${() => {
            if (mark.active) mark.close();
            else mark.open();
          }}>Mark key-up</button>
          <button type="button" aria-expanded=${expanded} disabled=${spanDisabled}
            onClick=${() => setDetection(expanded ? null : revisionKey)}>Detection settings</button>
          ${shown.length > 0 && html`<${KeyupStepper} shown=${shown} selected=${selected?.n ?? null} onStep=${browse} />`}
          ${kindKnown && html`<label class="colour-by">Colour by <select value=${colourBy} onChange=${(event) => pickColour(event.currentTarget.value)}>
            ${colourChoices.map((option) => html`<option key=${option.id} value=${option.id}>${option.label}</option>`)}
          </select></label>`}</div>
          ${mark.active && html`<p class="live-muted">Drag or tap twice on a plot, or enter the start and end in seconds.</p>`}
          <${Overview} key=${revisionKey} revision=${summary} run=${wanted.run} selected=${selected?.n} onSelect=${select} colours=${colours} ...${plot} />
          ${mark.active && html`<${SpanEditor} fields=${mark.fields} onFields=${mark.onFields} onSave=${(span) => { draft.mark(null, span); mark.close(); }}
            onCancel=${mark.close} revision=${summary} preview=${mark.preview} disabled=${spanDisabled} />`}
          ${!draft.status && (expanded || draft.mixed) && html`<${ReviewPreview} key=${revisionKey} base=${summary} run=${wanted.run}
            draft=${draft} expanded=${expanded} disabled=${spanDisabled} />`}
        </div>`}
        ${ready && table && html`<${ResultsTabs} tab=${tabId} onTab=${(id) => setTab({ run: wanted.run, id })} keyups=${summary.keyups.length} />`}
        ${ready && table && tabId === "tag" && html`<${TagTable} table=${table} selected=${row ? rowId(table, row) : null} onRow=${chooseRow} colours=${tableColours} />`}
        ${ready && table && tabId === "tag" && row && html`<${RowTiles} choices=${draft.choices} table=${table} row=${row} summary=${summary} tests=${tests || null} selected=${selected?.n ?? null} onSelect=${select} colours=${colours} />`}
        ${ready && table && tabId === "steps" && html`<${StepsTable} loadSteps=${loadSteps} rev=${summary.rev} />`}
        ${ready && tabId === "all" && html`<${ResultsList} pendingChoices=${pendingChoices} choices=${draft.choices} summary=${summary} run=${wanted.run} selected=${selected?.n ?? null} onSelect=${select} colours=${colours} showExport=${tests === false}
          only=${row ? row.keyups : null} filter=${row ? filterText(table, row) : null} onClear=${() => setRowChoice({ run: wanted.run, id: null })} />`}
        ${phone && ready && !inspecting && (mark.active || summary.keyups.length === 0) && captureView}
        ${failed && html`<p class="live-muted" role="alert">Could not load these results. Use Re-analyse in the run header above.</p>`}
        ${!ready && !failed && html`<p class="live-muted">${idle}</p>`}
      </div>
    </section>
    ${(!phone || inspecting) && html`<section class="panel inspector-panel" aria-label="Inspector">
      <div class="panel-head">
        <h2>Inspector <small>one time axis · dashed = key-up</small></h2>
        <${CopyRef} watch=${wanted ? [wanted.run] : []} className="copy-in-heading" disabled=${!selected} make=${(runs) => keyupBlock(runFields(runs, wanted.run, summary.rev, Boolean(summary.provisional)), summary.keyups.find((item) => item.n === selected.n))} />
      </div>
      ${inspecting && bar}
      <div class="inspector-body">
        ${ready && !phone && (mark.active || (!selected && summary.keyups.length === 0))
          ? captureView
          : selected
          ? html`<${Inspector} pendingChoices=${pendingChoices} revision=${summary} run=${wanted.run} n=${selected.n} onBack=${phone ? back : null} onStep=${step} canStep=${canStep} onSelect=${select} editDisabled=${choiceDisabled || Boolean(draft.status)} pending=${draft.choices[selected.n]} onChoose=${draft.choose}
            manualDisabled=${spanDisabled} manualChange=${draft.edits.marks?.[selected.manual]} onManualSubmit=${draft.mark} />`
          : html`<p class="live-muted">${ready ? "Choose a key-up in the list to inspect it." : "Results appear here once they are shown."}</p>`}
      </div>
    </section>`}
  `;
}
