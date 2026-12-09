// One keyboard for the page. A view registers the keys it answers to; the single listener here decides when a
// keypress counts: never while typing in a field, never with a modifier, never behind an open dialog, and Enter
// never when a button or link has focus (it presses that itself), save on a choice button.
import { useEffect, useRef } from "preact/hooks";

const registered = new Set();
let installed = false;

function editing(target) {
  return target instanceof Element &&
    Boolean(target.closest("input, textarea, select, [role=textbox]") || target.isContentEditable);
}

function onKey(event) {
  if (event.defaultPrevented || event.repeat || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return;
  if (editing(event.target) || document.querySelector("dialog[open]")) return;
  // Enter on a focused button presses it, except on a choice button (role=radio): it already answered when clicked,
  // so Enter there means "send the form".
  const pressing = event.target instanceof Element && event.target.closest("button, a, summary");
  if (event.key === "Enter" && pressing && !pressing.matches("[role=radio]")) return;
  const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
  for (const keys of registered) {
    const handler = keys.current[key];
    if (typeof handler !== "function") continue;
    if (handler(event) === false) continue;
    event.preventDefault();
    return;
  }
}

// `keys` maps a key ("Enter", "s", "1") to a function. A function that returns `false` did not take the key and the
// next view gets it. Escape is left to the browser: a modal dialog closes itself.
// `ready`, when a step card or the Guided run card passes it (`{ ref, generation }`), marks that element with `data-keys-ready` in this
// effect (the same moment the keys are registered) and clears it on the render that starts a new generation, so a
// caller can see the gap before the new keys are bound.
export function useKeys(keys, ready = null) {
  const latest = useRef(keys);
  latest.current = keys;
  const generation = ready ? String(ready.generation) : null;
  const node = ready?.ref.current ?? null;
  if (node && node.dataset.keysBound !== generation) node.removeAttribute("data-keys-ready");
  useEffect(() => {
    registered.add(latest);
    const el = ready?.ref.current ?? null;
    if (el) {
      el.dataset.keysBound = generation;
      el.setAttribute("data-keys-ready", "");
    }
    if (!installed) {
      installed = true;
      addEventListener("keydown", onKey);
    }
    return () => {
      registered.delete(latest);
      if (el && el.dataset.keysBound === generation) el.removeAttribute("data-keys-ready");
    };
  }, [generation]);
}
