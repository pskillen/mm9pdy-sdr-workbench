// Capture coordinates use the visible axis and the canvas column, excluding the lane labels.
export function markTime(axis, rect, clientX) {
  const x = Math.min(Math.max(clientX - rect.left, 0), rect.width);
  return rect.width > 0 ? axis.toT(x, rect.width) : axis.view.t0;
}

// Marking replaces pan and seek while enabled. A drag or two taps completes a span;
// cancellation and multiple simultaneous pointers discard the entire gesture.
export function attachMarkGestures(el, axis, plot, onPreview, onComplete) {
  const pointers = new Set();
  let start = null;
  let down = null;
  let invalid = false;
  const time = (event) => markTime(axis, plot.getBoundingClientRect(), event.clientX);
  const span = (a, b) => ({ t0: Math.min(a, b), t1: Math.max(a, b) });
  function reset() {
    start = null;
    down = null;
    onPreview(null);
  }
  function onDown(event) {
    if (event.button > 0) return;
    pointers.add(event.pointerId);
    el.setPointerCapture?.(event.pointerId);
    if (pointers.size > 1) {
      invalid = true;
      reset();
      return;
    }
    if (!invalid) down = { x: event.clientX, t: time(event), moved: false };
  }
  function onMove(event) {
    if (invalid || !down || !pointers.has(event.pointerId)) return;
    if (Math.abs(event.clientX - down.x) > 4) down.moved = true;
    if (down.moved) onPreview(span(start ?? down.t, time(event)));
  }
  function onUp(event) {
    if (!pointers.has(event.pointerId)) return;
    pointers.delete(event.pointerId);
    if (event.type !== "pointerup") {
      invalid = true;
      reset();
    } else if (!invalid && down) {
      const end = time(event);
      if (start != null || down.moved || Math.abs(event.clientX - down.x) > 4) {
        const result = span(start ?? down.t, end);
        reset();
        onComplete(result);
      } else {
        start = down.t;
        down = null;
      }
    }
    if (!pointers.size) invalid = false;
  }
  el.addEventListener("pointerdown", onDown);
  el.addEventListener("pointermove", onMove);
  el.addEventListener("pointerup", onUp);
  el.addEventListener("pointercancel", onUp);
  el.addEventListener("lostpointercapture", onUp);
  const unsubscribe = axis.subscribe(() => {
    invalid = pointers.size > 0;
    reset();
  });
  return () => {
    unsubscribe();
    el.removeEventListener("lostpointercapture", onUp);
    el.removeEventListener("pointerdown", onDown);
    el.removeEventListener("pointermove", onMove);
    el.removeEventListener("pointerup", onUp);
    el.removeEventListener("pointercancel", onUp);
    for (const id of pointers) {
      if (el.hasPointerCapture?.(id)) el.releasePointerCapture(id);
    }
    reset();
  };
}
