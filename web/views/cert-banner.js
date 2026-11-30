import htm from "htm";
import { h } from "preact";
import { useEffect, useState } from "preact/hooks";

const html = htm.bind(h);
const KEY = "sdr-workbench.cert-hint-dismissed";

function wasDismissed() {
  try {
    return localStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

function remember() {
  try {
    localStorage.setItem(KEY, "1");
  } catch {
    // Private windows and blocked site data: the hint just comes back next time.
  }
}

// Shown on the workbench's own HTTPS pages until the browser trusts its certificate: a browser only offers the
// camera on a page it trusts. A browser that already trusts it (isSecureContext) sees a one-time hint it can dismiss;
// one that does not sees the banner every time. Never shown on plain HTTP (loopback).
export function CertBanner() {
  const [tls, setTls] = useState(null);
  const [dismissed, setDismissed] = useState(wasDismissed);
  const https = location.protocol === "https:";

  useEffect(() => {
    if (!https) return;
    let live = true;
    fetch("api/tls", { cache: "no-store" })
      .then((response) => (response.ok ? response.json() : null))
      .then((state) => live && setTls(state))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [https]);

  if (!https || !tls?.on) return null;
  const trusted = window.isSecureContext;
  if (trusted && dismissed) return null;
  const title = trusted
    ? "This browser trusts the workbench certificate"
    : "Install the workbench certificate to use the camera";
  return html`<section class=${"banner cert-banner " + (trusted ? "banner-info" : "banner-warn")}
    role="region" aria-label="Workbench certificate">
    <p class="cert-title"><b>${title}</b></p>
    <p>${trusted
      ? "Install the certificate once on this device if the camera still does not start."
      : "This browser does not trust the workbench yet, so it will not offer the camera. Install the certificate once, then reload this page."}</p>
    <p class="cert-actions">
      <a class="cert-download" href="api/tls/ca.crt" download="sdr-workbench-ca.crt">Download certificate</a>
      <a href="api/tls/ca.pem" download="sdr-workbench-ca.pem">PEM copy</a>
      ${trusted && html`<button type="button" onClick=${() => { remember(); setDismissed(true); }}>Dismiss</button>`}
    </p>
    <p class="cert-print">Compare the fingerprint with the one from <code>sdr-workbench tls ca</code> on the computer.
      ${trusted ? "The value below is a convenience on a trusted connection." : ""}
      <code>${tls.fingerprint}</code></p>
    <details>
      <summary>Steps on Android</summary>
      <ol>
        <li>Download the certificate above.</li>
        <li>Open Settings and search for “certificate”.</li>
        <li>Choose Install a certificate, then CA certificate. Android warns that the network may be monitored: that is expected.</li>
        <li>Pick the downloaded file and check the fingerprint matches <code>sdr-workbench tls ca</code> on the computer.</li>
        <li>Come back here and reload the page.</li>
      </ol>
    </details>
  </section>`;
}
