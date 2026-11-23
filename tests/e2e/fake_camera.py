"""A fake phone camera for the e2e suite: `getUserMedia` returns a `canvas.captureStream`, and
`window.__fakeCam.show({rows: [[1, "P2 S0 done 15/"], ...]})` draws a synthetic D890 list screen on it (never a real
photo). No camera is needed, so it runs anywhere.

- `capabilities="chrome"` gives the track zoom 1 to 7 (step 0.1) and focus modes, as Chrome on Android reports, and the
  picture zooms when a zoom constraint is applied. `"none"` reports nothing (Firefox) and refuses a zoom constraint the
  way Chrome does where there is none (`OverconstrainedError`).
- `secure=False` makes `isSecureContext` false, so the page behaves as it does on plain HTTP over the LAN.
- `deny=True` makes `getUserMedia` reject with `NotAllowedError`; `error="NotReadableError"` rejects with that name.
- `delay_ms` holds `getUserMedia` back, to show the "Getting the camera ready" state.
- Every constraint applied to the track is pushed to `window.__fakeCam.applied`; `starts` counts `getUserMedia` calls
  and `stops` the tracks stopped.

A port of the shtf-planner fake camera, with a screen in place of a barcode. Install it before the page loads.
"""

import json

from playwright.sync_api import Page

SCRIPT = r"""
(() => {
  const opts = __OPTIONS__;
  const FRAME = { w: 1080, h: 1920 }; // what a phone's rear camera delivers, portrait
  const canvas = document.createElement("canvas");
  canvas.width = FRAME.w;
  canvas.height = FRAME.h;
  const ctx = canvas.getContext("2d");
  const state = { rows: [[1, "P2 S0 done 15/"], [2, "rx 15 ref 8 ok"], [3, "> 20 30"], [4, "< 20 30 n=0C"]], zoom: 1 };

  // The D890 list screen at the preset's geometry (160 x 128): title bar, four 22 px rows with a numbered badge, soft keys.
  // It is 36 % of the frame's width at zoom 1, so the default 2x fills the 72 % outline the sheet draws.
  function draw() {
    ctx.fillStyle = "#23262b";
    ctx.fillRect(0, 0, FRAME.w, FRAME.h);
    ctx.fillStyle = "#2d3138";
    for (let y = 0; y < FRAME.h; y += 64) ctx.fillRect(0, y, FRAME.w, 2);
    const width = FRAME.w * 0.36 * state.zoom;
    const k = width / 160;
    const left = (FRAME.w - width) / 2;
    const top = (FRAME.h - 128 * k) / 2;
    ctx.fillStyle = "#0b2a55";
    ctx.fillRect(left, top, width, 128 * k);
    ctx.fillStyle = "#2b6cb0";
    ctx.fillRect(left, top, width, 18 * k);
    ctx.fillStyle = "#d6e8ff";
    ctx.font = `bold ${11 * k}px monospace`;
    ctx.textBaseline = "alphabetic";
    ctx.fillText("dPMR Log", left + 8 * k, top + 13 * k);
    state.rows.slice(0, 4).forEach(([badge, text], index) => {
      const y = top + (18 + index * 22) * k;
      ctx.fillStyle = "#1d4f8f";
      ctx.fillRect(left + 5 * k, y + 4 * k, 15 * k, 13 * k);
      ctx.fillStyle = "#fff";
      ctx.font = `${10 * k}px monospace`;
      ctx.fillText(String(badge), left + 8 * k, y + 15 * k);
      ctx.font = `bold ${11 * k}px monospace`;
      ctx.fillText(text, left + 23 * k, y + 16 * k);
    });
    ctx.fillStyle = "#2b6cb0";
    ctx.fillRect(left, top + 106 * k, width, 22 * k);
    ctx.fillStyle = "#d6e8ff";
    ctx.font = `bold ${10 * k}px monospace`;
    ctx.fillText("Select", left + 8 * k, top + 121 * k);
    ctx.fillText("Back", left + width - 34 * k, top + 121 * k);
  }
  draw();
  // A captured canvas only emits when it changes: keep frames flowing.
  let tick = 0;
  setInterval(() => {
    draw();
    ctx.fillStyle = tick++ % 2 ? "#23262b" : "#23262c";
    ctx.fillRect(0, 0, 1, 1);
  }, 66);

  const cam = {
    applied: [],
    starts: 0,
    stops: 0,
    show(what) {
      if (what.rows) state.rows = what.rows;
      draw();
    },
  };
  window.__fakeCam = cam;

  if (opts.secure === false) Object.defineProperty(window, "isSecureContext", { value: false, configurable: true });

  const chrome = opts.capabilities !== "none";
  const devices = navigator.mediaDevices ?? {};
  Object.defineProperty(navigator, "mediaDevices", { value: devices, configurable: true });
  devices.getUserMedia = async () => {
    cam.starts += 1;
    if (opts.delay_ms) await new Promise((resolve) => setTimeout(resolve, opts.delay_ms));
    const failure = opts.deny ? "NotAllowedError" : opts.error;
    if (failure) throw new DOMException("The fake camera says no", failure);
    const stream = canvas.captureStream(15);
    const track = stream.getVideoTracks()[0];
    const realStop = track.stop.bind(track);
    track.stop = () => {
      cam.stops += 1;
      realStop();
    };
    track.getCapabilities = () =>
      chrome ? { zoom: { min: 1, max: 7, step: 0.1 }, focusMode: ["continuous", "single-shot", "manual"] } : {};
    track.getSettings = () => ({ width: FRAME.w, height: FRAME.h });
    track.applyConstraints = async (constraints) => {
      for (const one of constraints.advanced ?? []) {
        if ("zoom" in one && !chrome) throw new DOMException("zoom is not supported", "OverconstrainedError");
        cam.applied.push(one);
        if ("zoom" in one) {
          state.zoom = one.zoom;
          draw();
        }
      }
    };
    return stream;
  };
  devices.getSupportedConstraints = () => (chrome ? { zoom: true, focusMode: true, pointsOfInterest: true } : {});
})();
"""


def install_fake_camera(
    page: Page,
    capabilities: str = "chrome",
    secure: bool = True,
    deny: bool = False,
    error: str | None = None,
    delay_ms: int = 0,
) -> None:
    """Replace the page's camera with the fake one, for every page the browser opens in this context from now on."""
    options = {"capabilities": capabilities, "secure": secure, "deny": deny, "error": error, "delay_ms": delay_ms}
    page.add_init_script(script=SCRIPT.replace("__OPTIONS__", json.dumps(options)))


def applied(page: Page) -> list[dict]:
    """The constraints the page applied to the fake camera's track, in order."""
    return page.evaluate("window.__fakeCam.applied")


def show_screen(page: Page, rows: list[list]) -> None:
    """Draw these `[badge, text]` rows on the fake radio screen."""
    page.evaluate("(rows) => window.__fakeCam.show({ rows })", rows)
