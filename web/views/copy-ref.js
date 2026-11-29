import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { copyText } from "../clipboard.js";
import { fetchRuns } from "../library.js";
import { libraryNotice, resultsNotice, serverState, shownResults } from "../state.js";
import { phoneWidth } from "../ws.js";

const html = htm.bind(h);
export const COPY_TITLE = "Copy a reference an agent can resolve: the project, run, revision and key-up, with their folders";

// The run rows (the label, and the current revision where the page has none) are read when a button that needs them
// is drawn, never in the click, so the click can write the clipboard at once. One request serves every such button
// until the library changes, the run changes or a new analysis arrives. A failed read is not kept: the next draw
// tries again.
let listed = { key: null, request: null };
function runList(key) {
  if (listed.key !== key || !listed.request) {
    const request = fetchRuns();
    listed = { key, request };
    request.catch(() => { if (listed.request === request) listed = { key: null, request: null }; });
  }
  return listed.request;
}

// `watch` is the run ids ("project/id") whose rows the block needs; none means the page has them and reads nothing.
function useRuns(watch) {
  const key = watch.length
    ? `${watch.join(",")}|${libraryNotice.value?.seq ?? 0}|${resultsNotice.value?.seq ?? ""}|${shownResults.value?.rev ?? ""}`
    : null;
  const [runs, setRuns] = useState(null);
  useEffect(() => {
    if (!key) return undefined;
    let live = true;
    runList(key).then((rows) => live && setRuns(rows), () => {});
    return () => { live = false; };
  }, [key]);
  return runs;
}

function usePhone() {
  const [phone, setPhone] = useState(phoneWidth.matches);
  useEffect(() => {
    const change = () => setPhone(phoneWidth.matches);
    phoneWidth.addEventListener("change", change);
    return () => phoneWidth.removeEventListener("change", change);
  }, []);
  return phone;
}

// The run's own fields as the block wants them. `project/id` and a revision come from the page; the label, and the
// revision when the page has none, from the library row.
export function runFields(runs, run, rev, provisional) {
  const [project, id] = run.split("/");
  const row = (runs ?? []).find((item) => item.project === project && item.id === id);
  const shown = rev ?? row?.current_rev ?? null;
  return {
    project,
    id,
    label: row?.label ?? "",
    rev: shown,
    provisional: provisional ?? (rev == null && Boolean(row?.provisional)),
    runsDir: serverState.value.server?.value.runs_dir ?? null,
  };
}

// The button. `make({runs, runsDir})` returns the text to copy, from what the page shows; it runs inside the click.
// `className` places it: the Inspector header, a panel heading row, a row of facts.
export function CopyRef({ make, watch = [], disabled = false, className = "" }) {
  const runs = useRuns(watch);
  const phone = usePhone();
  const [state, setState] = useState("");
  const timer = useRef(0);
  useEffect(() => () => clearTimeout(timer.current), []);
  const press = (event) => {
    event.preventDefault();
    copyText(make(runs)).then((result) => {
      setState(result);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setState(""), 1200);
    });
  };
  const text = state === "copied" ? "Copied" : phone ? "Copy reference" : "Copy unique reference";
  return html`<button type="button" class=${`copy copy-ref ${className}`} title=${COPY_TITLE} disabled=${disabled} onClick=${press}>${text}</button>`;
}
