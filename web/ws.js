import { batch } from "@preact/signals";
import { browserId, conn, serverState } from "./state.js";

export const phoneWidth = matchMedia("(max-width: 700px)");

export function connect() {
  let delay = 250;
  let seq = null;

  function open() {
    conn.value = "connecting";
    const url = new URL("/api/ws", location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(url);
    socket.binaryType = "arraybuffer";

    socket.addEventListener("open", () => {
      if (seq) socket.send(JSON.stringify({ type: "resume", seq }));
      const device = phoneWidth.matches || /Mobi|Android/i.test(navigator.userAgent) ? "Phone" : "Desktop";
      socket.send(JSON.stringify({ type: "hi", device }));
    });

    socket.addEventListener("message", ({ data }) => {
      if (typeof data !== "string") return;
      const message = JSON.parse(data);

      if (message.type === "hello") {
        seq = message.seq;
        delay = 250;
        batch(() => {
          browserId.value = message.client_id;
          serverState.value = message.state;
          conn.value = "open";
        });
      } else if (seq && message.type === "state") {
        seq.state = message.seq;
        const parts = { ...serverState.peek() };
        let changed = false;
        for (const [name, part] of Object.entries(message.state)) {
          if (!parts[name] || part.rev > parts[name].rev) {
            parts[name] = part;
            changed = true;
          }
        }
        if (changed) serverState.value = parts;
      }
    });

    socket.addEventListener("close", async ({ code }) => {
      if (code === 4401) {
        conn.value = "signed-out";
        return;
      }
      conn.value = "closed";
      const retryAt = performance.now() + delay;
      delay = Math.min(delay * 2, 8000);
      // A browser disconnected during rotation may miss the 4401 close.
      try {
        const response = await fetch("/api/health", {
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
