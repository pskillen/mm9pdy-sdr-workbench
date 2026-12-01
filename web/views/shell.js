import htm from "htm";
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { access, browserId, conn, presence, selectedKeyup, serverState, shownResults, switchNotice } from "../state.js";
import { Band, DonglePanel } from "./band.js";
import { CertBanner } from "./cert-banner.js";
import { FigureModal } from "./figure-modal.js";
import { CaptureControls, FreeRun, useCapture } from "./freerun.js";
import { Live } from "./live.js";
import { Pins } from "./pins.js";
import { ProjectChip, ProjectSelect, switchProject } from "./project-chip.js";
import { Results } from "./results.js";
import { RunHeader } from "./run-header.js";
import { RunColumn } from "./run-column.js";
import { ResultsLine } from "./results-line.js";

const html = htm.bind(h);

function Navigation({ tabs, active, phone }) {
  const nav = useRef(null);
  // The phone's tab bar publishes its own height as --tabs-h, so whatever docks above it follows its size.
  useEffect(() => {
    const bar = nav.current;
    if (!phone || !bar) return;
    const root = document.documentElement;
    const measure = () => root.style.setProperty("--tabs-h", bar.getBoundingClientRect().height + "px");
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(bar);
    return () => {
      watch.disconnect();
      root.style.removeProperty("--tabs-h");
    };
  }, [phone]);
  return html`<nav ref=${nav} class=${phone ? "phone-tabs" : "desktop-tabs"} aria-label="Views">
    ${tabs.map(([key, name]) => html`<a key=${key} href=${"#/" + key}
      aria-current=${key === active ? "page" : undefined}>${name}</a>`)}
  </nav>`;
}

// The public address signs this page in through the gateway (auth cloudflare or off), not with the token.
function signedInByGateway() {
  const { auth, public: remote } = access.value;
  return remote && auth !== "token";
}

const NO_PAIRING = {
  cloudflare: "The public address needs no pairing: it signs in through Cloudflare Access.",
  off: "The public address needs no pairing.",
};

function Presence({ phone }) {
  const status = conn.value;
  const peers = presence.value.filter(({ id }) => id !== browserId.value);
  const [now, setNow] = useState(Date.now);
  const showPeers = !phone && status === "open" && peers.length > 0;

  useEffect(() => {
    if (!showPeers) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [showPeers]);

  const labels = {
    connecting: "Connecting…",
    open: "Connected: this browser",
    closed: "Connection lost",
    "signed-out": signedInByGateway() ? "Signed out: reload the page to sign in" : "Signed out: pair again",
  };

  return html`<div class="presence">
    <span class="connection" role="status"><span class=${"dot " + status}></span>${
      phone && status === "open"
        ? html`<span>Connected<span class="connection-detail">: this browser</span></span>`
        : labels[status]
    }</span>
    ${showPeers && html`<ul aria-label="Other connected browsers">
      ${peers.map(({ id, label, last_seen }) => {
        const seconds = Math.max(0, Math.floor((now - Date.parse(last_seen)) / 1000));
        return html`<li key=${id}>${label}, ${seconds} s ago</li>`;
      })}
    </ul>`}
  </div>`;
}

function PairDialog({ dialog }) {
  const [data, setData] = useState(null);

  async function loadPairing() {
    setData(null);
    dialog.current.showModal();
    try {
      const response = await fetch("api/pair", { cache: "no-store" });
      if (!response.ok) throw new Error();
      const { url, public: remote, auth } = await response.json();
      const local = ["127.0.0.1", "[::1]", "localhost"].includes(new URL(url).hostname);
      setData({ url, local, remote, note: NO_PAIRING[auth] });
    } catch {
      setData({ error: "Could not load the pairing link. Close this window and try again." });
    }
  }

  return html`
    <button type="button" onClick=${loadPairing}>Pair phone</button>
    <dialog ref=${dialog} aria-labelledby="pair-title" onClose=${() => setData(null)}>
      <h2 id="pair-title">Pair phone</h2>
      ${data?.url ? html`
        <p>${data.remote
          ? "Scan this code with your phone’s camera, then sign in if the site asks."
          : data.local
          ? "Start the workbench with --lan and your computer’s local IP address to pair a phone."
          : "On the same Wi-Fi, scan this code with your phone’s camera."}</p>
        <img class="pair-code" src="api/pair.svg" alt="Pairing QR code" />
        <a class="pair-url" href=${data.url} rel="noreferrer">${data.url}</a>
        ${data.note && html`<p data-public-note>${data.note}</p>`}
      ` : html`<p role="status">${data?.error ?? "Loading pairing link…"}</p>`}
      <form method="dialog"><button>Close</button></form>
    </dialog>
  `;
}

function Header({ navigation, phone }) {
  const status = conn.value;
  const server = serverState.value.server?.value;
  const signedOut = status === "signed-out";
  const gateway = signedInByGateway();
  const tokenOnlyLocal = access.value.auth !== "token";
  const [error, setError] = useState("");
  const [rotating, setRotating] = useState(false);
  const menu = useRef(null);
  const pair = useRef(null);
  const forget = useRef(null);

  useEffect(() => {
    if (status === "signed-out") {
      pair.current?.close();
      forget.current?.close();
      setError("");
    }
  }, [status]);

  async function rotate() {
    setRotating(true);
    setError("");
    try {
      const response = await fetch("api/token/rotate", { method: "POST" });
      if (!response.ok) throw new Error();
      forget.current.close();
      // A page the gateway signed in keeps going: the token only signs in local browsers and scripts.
      if (!gateway) conn.value = "signed-out";
    } catch {
      setError("Could not forget paired devices. Try again.");
    } finally {
      setRotating(false);
    }
  }

  function confirmRotation() {
    menu.current.open = false;
    setError("");
    forget.current.showModal();
  }

  return html`<header class="app-header">
    ${phone
      ? html`<${ProjectChip} phone />`
      : html`<div class="brand">SDR WORKBENCH<small>MM9PDY${server?.version ? " · v" + server.version : ""}</small></div><${ProjectChip} />`}
    ${navigation}
    <${Presence} phone=${phone} />
    ${server?.demo && html`<span class="demo">Demo</span>`}
    ${(phone || !signedOut) && html`<div class="header-actions">
      ${!phone && !gateway && html`<${PairDialog} dialog=${pair} />`}
      <details ref=${menu} class="device-menu">
        <summary aria-label="Device options">⋯</summary>
        <div class="options">
          ${phone && html`<${ProjectSelect} />`}
          ${server?.decoders && Object.entries(server.decoders).map(([mode, d]) => html`<p class="decoder-status" data-decoder-status data-decoder-mode=${mode}>${d.label} voice: ${d.set ? html`<code>${d.program}</code>` : "not set"}</p>`)}
          ${!signedOut && html`<button type="button" onClick=${confirmRotation}>Forget all devices</button>`}
        </div>
      </details>
    </div>`}
    <dialog ref=${forget} aria-labelledby="forget-title">
      <h2 id="forget-title">Forget all devices</h2>
      <p>${tokenOnlyLocal
        ? "Every browser paired on the local address, and every script using the token, will need a new pairing link. This only affects local browsers and scripts: the public address does not use the token."
        : "Every paired browser, including this one, will need a new pairing link."}</p>
      ${error && html`<p role="alert">${error}</p>`}
      <div class="dialog-actions">
        <form method="dialog"><button disabled=${rotating}>Cancel</button></form>
        <button class="danger" type="button" onClick=${rotate} disabled=${rotating}>Forget all devices</button>
      </div>
    </dialog>
  </header>`;
}

// Said once after the selected project changed under this page: the Bench was cleared, and the way back.
export function SwitchNotice() {
  const notice = switchNotice.value;
  const recording = ["starting", "recording", "stopping"].includes(serverState.value.recording?.value.state);
  if (!notice) return null;
  const { to, from, here } = notice;
  return html`<div class="banner banner-info switch-notice" role="status">
    <span>${here ? html`Now in <b>${to.name}</b>.` : html`Another device switched the project to <b>${to.name}</b>.`}
      ${" "}The Bench is cleared: it only shows this project.</span>
    <button type="button" disabled=${recording} title=${recording ? "Stop the current run first" : undefined}
      onClick=${() => switchProject(from.id)}>Back to ${from.name}</button>
    <button type="button" aria-label="Dismiss" onClick=${() => { switchNotice.value = null; }}>✕</button>
  </div>`
}

export function Panel({ title }) {
  return html`<section class="panel" aria-label=${title}><h2>${title}</h2></section>`;
}

// The Bench's review layout: once results of the stopped run are on screen they take the desktop's left column and the
// live column steps aside. The same elements stay mounted, so nothing re-renders when the layout flips.
export function useReview(phone) {
  const { active, benchKey } = useCapture();
  const shown = shownResults.value;
  return !phone && !active && Boolean(shown && benchKey && shown.run === benchKey);
}

export function Bench({ route, phone }) {
  const { active, bench, benchKey } = useCapture();
  const review = useReview(phone);
  // The run header names the Bench's run and holds Re-analyse and New run. On a phone it heads the Results tab.
  // The phone's full-width Inspector takes the whole tab, so the header steps aside there.
  const inspecting = Boolean(phone && selectedKeyup.value?.open);
  const header = Boolean(bench && !active && (!phone || (route === "results" && !inspecting)));
  const classes = ["bench-grid", header && "has-header", review && "review"].filter(Boolean).join(" ");
  return html`<${ResultsLine} />
  <div class=${classes}>
    ${header && html`<${RunHeader} run=${benchKey} mode="bench" />`}
    ${(!phone || route === "bench") && html`
      <div class="bench-column" hidden=${review}><${RunColumn} phone=${phone} /><${FreeRun} phone=${phone} />${phone && html`<${Pins} part="line" phone />`}${phone && html`<${DonglePanel} />`}</div>
    `}
    ${(!phone || route === "live") && html`
      <div class="bench-column" hidden=${review}>${!phone && html`<${Band} variant="strip" />`}<${Live} phone=${phone} />${!phone && html`<${DonglePanel} />`}</div>
    `}
    ${(!phone || route === "results") && html`<${Results} phone=${phone} />`}
  </div>`;
}

// The recorder state outside the Bench's Live column: the phone's banner, and on the desktop one slim line while a
// run records (nothing while idle). Inside CaptureControls because it reads the capture context.
function BandSlot({ phone, route }) {
  const review = useReview(phone);
  if (phone) return html`<${Band} variant="phone" />`;
  if (["bench", "live", "results"].includes(route) && !review) return null;
  return html`<${Band} variant="slim" />`;
}

export function Shell({ tabs, active, phone, children }) {
  const navigation = html`<${Navigation} tabs=${tabs} active=${active} phone=${phone} />`;
  const onBench = ["bench", "live", "results"].includes(active);
  return html`
    <${Header} navigation=${!phone && navigation} phone=${phone} />
    <main>
      <${CaptureControls}>
        <${CertBanner} />
        <${BandSlot} phone=${phone} route=${active} />
        ${onBench && html`<${SwitchNotice} />`}
        ${onBench && html`<${Pins} phone=${phone} part=${phone ? "banners" : "all"} />`}
        ${children}
      <//>
    </main>
    ${phone && navigation}
    <${FigureModal} />
  `;
}
