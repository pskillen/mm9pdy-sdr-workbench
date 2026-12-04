// One time axis shared by every lane of the inspector. Times are capture seconds. The axis owns the full domain
// (the key-up span plus a margin), the visible view (zoom and pan), and the playhead. Lanes subscribe and redraw
// when the view changes; the playhead has its own channel so a moving playhead never redraws a spectrogram.
const MIN_SPAN = 0.05;

export function createAxis(t0, t1, marks = []) {
  const domain = { t0, t1 };
  let view = { t0, t1 };
  let playhead = null;
  const viewers = new Set();
  const listeners = new Set();

  function setView(a, b) {
    const span = Math.min(Math.max(b - a, MIN_SPAN), t1 - t0);
    const start = Math.min(Math.max(a, t0), t1 - span);
    if (start === view.t0 && start + span === view.t1) return;
    view = { t0: start, t1: start + span };
    viewers.forEach((fn) => fn());
  }

  const axis = {
    domain,
    marks,
    get view() { return view; },
    get playhead() { return playhead; },
    toX: (t, width) => ((t - view.t0) / (view.t1 - view.t0)) * width,
    toT: (x, width) => view.t0 + (x / width) * (view.t1 - view.t0),
    // Redraw callbacks for lanes: run when zoom or pan changes the view.
    subscribe(fn) {
      viewers.add(fn);
      return () => viewers.delete(fn);
    },
    // Playhead callbacks: run when the playhead moves.
    onPlayhead(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    setPlayhead(t) {
      if (t === playhead) return;
      playhead = t;
      listeners.forEach((fn) => fn(t));
    },
    // Zoom by `factor` (above 1 zooms in) keeping time `at` where it is on screen.
    zoom(factor, at) {
      const span = view.t1 - view.t0;
      const next = Math.min(Math.max(span / factor, MIN_SPAN), t1 - t0);
      const ratio = (at - view.t0) / span;
      setView(at - ratio * next, at - ratio * next + next);
    },
    pan(seconds) {
      setView(view.t0 + seconds, view.t1 + seconds);
    },
    // Show exactly [a, b] (kept inside the domain and no narrower than the minimum span).
    setView,
    reset() {
      setView(t0, t1);
    },
    zoomed: () => view.t0 > t0 || view.t1 < t1,
    // Tick positions with labels relative to `origin` (the key-up start): "-0.1", "+0.0", "+0.2".
    ticks(width, origin = 0, minGap = 54) {
      const span = view.t1 - view.t0;
      const want = Math.max(2, Math.floor(width / minGap));
      const raw = span / want;
      const power = 10 ** Math.floor(Math.log10(raw));
      const step = [1, 2, 5, 10].map((m) => m * power).find((s) => s >= raw);
      const digits = Math.max(0, -Math.floor(Math.log10(step) + 1e-9));
      const out = [];
      for (let k = Math.ceil((view.t0 - origin) / step); k * step + origin <= view.t1; k++) {
        const t = k * step + origin;
        const rel = k * step;
        out.push({ t, label: `${rel < -1e-9 ? "−" : "+"}${Math.abs(rel).toFixed(digits)}` });
      }
      return out;
    },
  };
  return axis;
}

// Two axes that move together: zoom or pan one and the other follows. Each axis keeps its own times (its domain
// starts wherever its key-up does), so what is mirrored is the view's offset from the start of the domain. The two
// domains must be the same length. Returns a function that unlinks them.
export function linkAxes(first, second) {
  let mirroring = false;
  const follow = (from, to) => () => {
    if (mirroring) return;
    mirroring = true;
    try {
      to.setView(from.view.t0 - from.domain.t0 + to.domain.t0, from.view.t1 - from.domain.t0 + to.domain.t0);
    } finally {
      mirroring = false;
    }
  };
  const stops = [first.subscribe(follow(first, second)), second.subscribe(follow(second, first))];
  return () => stops.forEach((stop) => stop());
}

export function attachWheelZoom(el, axis, plot = el) {
  function onWheel(event) {
    const { left, width } = plot.getBoundingClientRect();
    if (!width) return;
    event.preventDefault();
    axis.zoom(event.deltaY < 0 ? 1.25 : 0.8, axis.toT(event.clientX - left, width));
  }
  el.addEventListener("wheel", onWheel, { passive: false });
  return () => el.removeEventListener("wheel", onWheel);
}

// Wheel zooms around the cursor, a drag pans, two fingers pinch, a click (no movement) calls onSeek(time), a double
// click resets the zoom. Returns a function that removes the listeners. Events come from `el`; `plot` is the element
// whose box maps to the axis (the canvas column, without the label gutter).
export function attachGestures(el, axis, onSeek, plot = el) {
  const pointers = new Map();
  let drag = null;
  let pinch = null;

  const width = () => plot.getBoundingClientRect().width;
  const left = () => plot.getBoundingClientRect().left;
  const timeAt = (clientX) => axis.toT(clientX - left(), width());

  function onDown(event) {
    el.setPointerCapture?.(event.pointerId);
    pointers.set(event.pointerId, event.clientX);
    if (pointers.size === 1) drag = { x: event.clientX, moved: false };
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinch = { distance: Math.abs(a - b) || 1, centre: timeAt((a + b) / 2) };
      drag = null;
    }
  }

  function onMove(event) {
    if (!pointers.has(event.pointerId)) return;
    const before = pointers.get(event.pointerId);
    pointers.set(event.pointerId, event.clientX);
    if (pinch && pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const distance = Math.abs(a - b) || 1;
      axis.zoom(distance / pinch.distance, pinch.centre);
      pinch.distance = distance;
    } else if (drag) {
      if (Math.abs(event.clientX - drag.x) > 4) drag.moved = true;
      if (drag.moved) {
        const span = axis.view.t1 - axis.view.t0;
        axis.pan(((before - event.clientX) / width()) * span);
      }
    }
  }

  function onUp(event) {
    pointers.delete(event.pointerId);
    if (drag && !drag.moved && event.type === "pointerup") onSeek?.(timeAt(event.clientX));
    if (pointers.size < 2) pinch = null;
    if (pointers.size === 0) drag = null;
  }

  const onDouble = () => axis.reset();
  const detachWheel = attachWheelZoom(el, axis, plot);
  el.addEventListener("pointerdown", onDown);
  el.addEventListener("pointermove", onMove);
  el.addEventListener("pointerup", onUp);
  el.addEventListener("pointercancel", onUp);
  el.addEventListener("dblclick", onDouble);
  return () => {
    detachWheel();
    el.removeEventListener("pointerdown", onDown);
    el.removeEventListener("pointermove", onMove);
    el.removeEventListener("pointerup", onUp);
    el.removeEventListener("pointercancel", onUp);
    el.removeEventListener("dblclick", onDouble);
  };
}
