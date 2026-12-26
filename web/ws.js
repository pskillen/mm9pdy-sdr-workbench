import { batch } from "@preact/signals";
import {
  access, benchRun, browserId, conn, libraryNotice, liveKeyups, liveRun, noteActionJob, onAir, resultsNotice, serverState,
  waterfallFrames,
} from "./state.js";
import { holdOnAir } from "./onair-model.js";

// ON AIR rises at once and falls after a short hold, so a DMR key-up's bursts do not make the title flicker.
const setOnAir = holdOnAir((value) => { onAir.value = value; });

export const phoneWidth = matchMedia("(max-width: 700px)");

// What this browser calls itself to the server ("Desktop" or "Phone"), also kept with an override of a verdict.
export function deviceLabel() {
  return phoneWidth.matches || /Mobi|Android/i.test(navigator.userAgent) ? "Phone" : "Desktop";
}
const HISTORY_ROWS = 400;

function decodeWaterfall(buffer) {
  if (buffer.byteLength !== 153) return null;
  const frame = new DataView(buffer);
  if (frame.getUint8(0) !== 1) return null;
  return {
    seq: frame.getUint32(1, true),
    t: frame.getFloat32(5, true),
    snr: frame.getInt16(9, true) / 100,
    power: frame.getInt16(11, true) / 100,
    bins: new Uint8Array(buffer, 13),
  };
}

function restoreWaterfall(encoded) {
  const frames = new Map(waterfallFrames.peek().map((frame) => [frame.seq, frame]));
  for (const row of encoded) {
    const frame = decodeWaterfall(Uint8Array.from(atob(row), (byte) => byte.charCodeAt(0)).buffer);
    if (frame) frames.set(frame.seq, frame);
  }
  waterfallFrames.value = [...frames.values()].sort((a, b) => a.seq - b.seq).slice(-HISTORY_ROWS);
}

let clearLiveNow = () => {};
// Drops the live waterfall, key-ups and on-air flag: the Bench is cleared (New run, a project switch).
export function clearLive() {
  clearLiveNow();
}

export function connect() {
  let delay = 250;
  let seq = null;
  let keyupRequest;
  const pendingKeyups = new Map();

  function selectRun(run) {
    if (run === liveRun.peek()) return;
    keyupRequest?.abort();
    keyupRequest = null;
    pendingKeyups.clear();
    waterfallFrames.value = [];
    liveKeyups.value = [];
    setOnAir(false, true);
    liveRun.value = run;
  }
  clearLiveNow = () => selectRun(null);

  function mergeKeyups(rows) {
    const existing = liveKeyups.peek();
    for (const row of rows) {
      if (row.live_id > existing.length) pendingKeyups.set(row.live_id, row);
    }
    // If a live event beats the snapshot, hold it until all earlier rows can append in order.
    const added = [];
    let id = existing.length + 1;
    while (pendingKeyups.has(id)) {
      added.push(pendingKeyups.get(id));
      pendingKeyups.delete(id++);
    }
    if (added.length) liveKeyups.value = [...existing, ...added];
  }

  async function restoreKeyups() {
    const run = liveRun.peek();
    if (!run || keyupRequest) return;
    const request = new AbortController();
    keyupRequest = request;
    try {
      const query = new URLSearchParams({ run });
      const response = await fetch(`api/runs/current/live-keyups?${query}`, {
        cache: "no-store", signal: request.signal,
      });
      if (!response.ok) return;
      const rows = await response.json();
      if (!request.signal.aborted) mergeKeyups(rows);
    } catch {
      // A later snapshot or a gap in the live stream can retry the read.
    } finally {
      if (keyupRequest === request) keyupRequest = null;
    }
  }

  function open() {
    conn.value = "connecting";
    const url = new URL("api/ws", location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(url);
    socket.binaryType = "arraybuffer";
    let resetSeq = 0;
    let onAirSeq = 0;
    let sawOnAirEvent = false;
    let stateSeq = 0;
    let ready = false;
    const subscribe = () => {
      if (socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: "wf_every", n: phoneWidth.matches ? 2 : 1 }));
      }
    };
    phoneWidth.addEventListener("change", subscribe);

    socket.addEventListener("open", () => {
      subscribe();
      if (seq) socket.send(JSON.stringify({ type: "resume", seq }));
      socket.send(JSON.stringify({ type: "hi", device: deviceLabel() }));
    });

    socket.addEventListener("message", ({ data }) => {
      if (typeof data !== "string") {
        if (!ready || !liveRun.peek()) return;
        const frame = decodeWaterfall(data);
        const frames = waterfallFrames.peek();
        if (frame && frame.seq > (frames.at(-1)?.seq ?? 0)) {
          waterfallFrames.value = [...frames.slice(1 - HISTORY_ROWS), frame];
        }
        return;
      }
      const message = JSON.parse(data);

      if (message.type === "hello") {
        seq = message.seq;
        delay = 250;
        ready = true;
        batch(() => {
          browserId.value = message.client_id;
          if (message.access) access.value = message.access;
          if ((seq.state ?? 0) >= stateSeq) {
            stateSeq = seq.state ?? 0;
            serverState.value = message.state;
          }
          if ((seq.wf_reset ?? 0) >= resetSeq) {
            if (message.live_run !== liveRun.peek()) sawOnAirEvent = false;
            resetSeq = seq.wf_reset ?? 0;
            // The server keeps `live_run` after a run stops. A page adopts it only while a run records or when it
            // is the run this Bench already follows, so a reload never brings back an older run.
            const benchKey = benchRun.peek() && `${benchRun.peek().project}/${benchRun.peek().id}`;
            const recordingNow = ["starting", "recording", "stopping"].includes(message.state.recording?.value.state);
            const adopt = message.live_run && (recordingNow || message.live_run === benchKey);
            selectRun(adopt ? message.live_run : null);
            if (adopt) restoreWaterfall(message.wf ?? []);
            if (!sawOnAirEvent || (seq.onair ?? 0) > onAirSeq) {
              onAirSeq = seq.onair ?? 0;
              setOnAir(message.state.onair?.value.on ?? false, true);
            }
          }
          conn.value = "open";
        });
        restoreKeyups();
      } else if (ready && message.type === "wf_reset") {
        resetSeq = message.seq;
        sawOnAirEvent = false;
        batch(() => selectRun(message.run));
      } else if (ready && message.type === "onair") {
        onAirSeq = message.seq;
        sawOnAirEvent = true;
        setOnAir(message.on);
      } else if (ready && message.type === "keyup" && liveRun.peek()) {
        mergeKeyups([message]);
        if (pendingKeyups.size) restoreKeyups();
      } else if (ready && message.type === "results") {
        const { project, id } = message.run;
        resultsNotice.value = {
          run: `${project}/${id}`, rev: message.rev, keyups: message.keyups,
          provisional: message.provisional, seq: message.seq,
        };
      } else if (ready && message.type === "job") {
        if (message.lane === "action") noteActionJob(message);
      } else if (ready && message.type === "library") {
        libraryNotice.value = { change: message.change, runs: message.runs, seq: message.seq };
      } else if (ready && message.type === "state") {
        seq.state = stateSeq = message.seq;
        const parts = { ...serverState.peek() };
        let changed = false;
        for (const [name, part] of Object.entries(message.state)) {
          if (!parts[name] || part.rev > parts[name].rev) {
            parts[name] = part;
            changed = true;
          }
        }
        if (changed) batch(() => {
          serverState.value = parts;
          if (!sawOnAirEvent) setOnAir(parts.onair?.value.on ?? false);
        });
        if (parts.live?.value.keyups > liveKeyups.peek().length) restoreKeyups();
      }
    });

    socket.addEventListener("close", async ({ code }) => {
      phoneWidth.removeEventListener("change", subscribe);
      keyupRequest?.abort();
      keyupRequest = null;
      if (code === 4401) {
        conn.value = "signed-out";
        return;
      }
      conn.value = "closed";
      const retryAt = performance.now() + delay;
      delay = Math.min(delay * 2, 8000);
      // A browser disconnected during rotation may miss the 4401 close.
      try {
        const response = await fetch("api/health", {
          cache: "no-store",
          signal: AbortSignal.timeout(2000),
        });
        if (response.status === 401) {
          conn.value = "signed-out";
          return;
        }
      } catch {
        // The server may still be offline.
      }
      setTimeout(open, Math.max(0, retryAt - performance.now()));
    });
  }

  open();
}
