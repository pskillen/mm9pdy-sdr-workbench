import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { copyText } from "../clipboard.js";
import { fetchRuns } from "../library.js";
import { libraryNotice, serverState } from "../state.js";
import { phoneWidth } from "../ws.js";

const html = htm.bind(h);
export const COPY_TITLE = "Copy a reference an agent can resolve: the project, run, revision and key-up, with their folders";

// The run rows (label, current revision) are read when a button is drawn, never in the click, so the click can write
// the clipboard at once. One request serves every button on the page until the library changes.
let listed = { seq: null, request: null };
function runList(seq) {
  if (listed.seq !== seq || !listed.request) {
    const request = fetchRuns().catch(() => []);
    listed = { seq, request };
  }
  return listed.request;
}

function useRuns() {
  const seq = libraryNotice.value?.seq ?? 0;
  const [runs, setRuns] = useState(null);
  useEffect(() => {
    let live = true;
    runList(seq).then((rows) => live && setRuns(rows));
    return () => { live = false; };
  }, [seq]);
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
export function CopyRef({ make, disabled = false, className = "" }) {
  const runs = useRuns();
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
