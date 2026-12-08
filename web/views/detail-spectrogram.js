// "Expand" on the Inspector's RF and audio lanes: a detailed spectrogram of the key-up, computed by the server from
// the run's raw IQ (about 11.7 Hz bins rather than the lane's 156 Hz columns), shown in the shared figure modal with a
// Hz axis, a dB colour bar and a readout under the pointer. The body is never stored server-side; here the last few are
// kept per address (a revision's detail never changes), so reopening or a redraw does not fetch again. Older ones are
// dropped: an RF body is about 2.8 MB, and the browser's HTTP cache makes a later reopen cheap anyway.
import { mountCanvas } from "../plots/canvas.js";
import { token } from "../plots/lanes.js";
import { detailSpectrogram } from "../plots/detail-spectrogram.js";
import { openFigureSpec } from "./figure-modal.js";

const bodies = new Map(); // url -> Promise of the body, oldest first
const KEEP = 4;
const TITLES = { rf: "RF spectrogram (detailed)", af: "FM audio spectrogram (detailed)" };

export function detailUrl(run, rev, n, src) {
  return `api/runs/${run}/revs/${rev}/keyups/${n}/spectrogram?src=${src}`;
}

function load(url) {
  if (bodies.has(url)) {
    const kept = bodies.get(url);
    bodies.delete(url); // most recently used last
    bodies.set(url, kept);
  } else {
    const request = fetch(url).then(async (response) => {
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.error ?? "Could not compute the detailed spectrogram.");
      return body;
    });
    request.catch(() => bodies.delete(url)); // a failure is tried again on the next open
    bodies.set(url, request);
    while (bodies.size > KEEP) bodies.delete(bodies.keys().next().value);
  }
  return bodies.get(url);
}

function message(canvas, text) {
  return mountCanvas(canvas, (ctx, width, height, style) => {
    ctx.fillStyle = token(style, "--muted");
    ctx.font = `14px ${token(style, "--sans") || "sans-serif"}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text, width / 2, height / 2);
  });
}

function describe(body) {
  const kind = body.src === "rf" ? "RF around the channel" : "FM-demodulated audio";
  return `${kind} · ${body.nfft}-point FFT · ${body.df.toFixed(1)} Hz bins · ${Math.round(body.dt * 1000)} ms steps`;
}

export function openDetail({ run, rev, n, src, row, opener }) {
  const url = detailUrl(run, rev, n, src);
  const spec = {
    title: TITLES[src],
    kind: "canvas",
    ratio: 16 / 9,
    tall: true,
    readout: "Point at the plot to read time, frequency and level.",
    draw(canvas, { font, onReadout, onNote }) {
      let current = message(canvas, "Computing the detailed spectrogram…");
      let dead = false;
      load(url).then(
        (body) => {
          if (dead) return;
          current.destroy();
          current = detailSpectrogram(canvas, body, { font, origin: row.t0, end: row.t1, onReadout });
          onNote?.([describe(body), ...body.notes].join(". "));
        },
        (error) => {
          if (dead) return;
          current.destroy();
          current = message(canvas, error.message);
        },
      );
      return {
        destroy() {
          dead = true;
          current.destroy();
        },
      };
    },
  };
  openFigureSpec({ spec, subtitle: `key-up ${n}`, opener });
}
