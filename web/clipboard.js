// Copy text for the owner. Call it synchronously from a click: some browsers drop the permission across an `await`.
// `copyText(text)` resolves to "copied", or to "manual" after opening a small dialog with the text selected, for the
// places where the browser will not let the page write the clipboard (plain http on the LAN, a certificate not yet
// trusted). Nothing is logged or sent anywhere.

// The old way: a hidden textarea and the copy command. Still honoured in a click on an insecure page.
function copyByCommand(text) {
  const box = document.createElement("textarea");
  box.value = text;
  box.readOnly = true;
  box.setAttribute("aria-hidden", "true");
  box.className = "clip-offscreen";
  document.body.append(box);
  try {
    box.select();
    box.setSelectionRange(0, text.length);
    return Boolean(document.execCommand?.("copy"));
  } catch {
    return false;
  } finally {
    box.remove();
  }
}

function showBox(text, heading, opener) {
  const dialog = document.createElement("dialog");
  dialog.className = "copy-box";
  dialog.setAttribute("aria-labelledby", "copy-box-title");
  const title = document.createElement("h2");
  title.id = "copy-box-title";
  title.textContent = heading;
  const note = document.createElement("p");
  note.textContent = "Your browser would not copy it for the page. Press Ctrl+C (or long-press, Copy).";
  const area = document.createElement("textarea");
  area.readOnly = true;
  area.value = text;
  area.setAttribute("aria-label", "Reference text");
  const actions = document.createElement("div");
  actions.className = "dialog-actions";
  const close = document.createElement("button");
  close.type = "button";
  close.textContent = "Close";
  close.addEventListener("click", () => dialog.close());
  actions.append(close);
  dialog.append(title, note, area, actions);
  dialog.addEventListener("close", () => {
    dialog.remove();
    opener?.focus?.(); // the keyboard user is back where they were
  });
  document.body.append(dialog);
  dialog.showModal();
  area.focus();
  area.select();
  area.scrollTop = 0; // selecting scrolls to the end; the owner reads from the top
}

export function copyText(text, title = "Copy this reference") {
  const opener = document.activeElement;
  if (window.isSecureContext && navigator.clipboard?.writeText) {
    // The write starts inside the click; only its result is awaited.
    return navigator.clipboard.writeText(text).then(
      () => "copied",
      () => fallback(text, title, opener),
    );
  }
  return Promise.resolve(fallback(text, title, opener));
}

function fallback(text, title, opener) {
  if (copyByCommand(text)) {
    opener?.focus?.(); // selecting the hidden box took the focus
    return "copied";
  }
  showBox(text, title, opener);
  return "manual";
}
