// Plumbing for small stand-alone plots (no shared time axis): backing-store size in device pixels, one redraw per
// animation frame, and a redraw when the canvas is resized or the colour scheme flips. `paint(ctx, width, height,
// style)` draws in CSS pixels. Returns `{redraw, destroy}`.
export function mountCanvas(canvas, paint) {
  let frame = 0;
  let dead = false;

  function draw() {
    frame = 0;
    if (dead || !canvas.isConnected) return;
    const ratio = window.devicePixelRatio || 1;
    const box = canvas.getBoundingClientRect();
    if (box.width < 1 || box.height < 1) return;
    const width = Math.max(1, Math.round(box.width * ratio));
    const height = Math.max(1, Math.round(box.height * ratio));
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, box.width, box.height);
    paint(ctx, box.width, box.height, getComputedStyle(canvas));
  }

  const redraw = () => {
    if (!frame && !dead) frame = requestAnimationFrame(draw);
  };
  const observer = new ResizeObserver(redraw);
  observer.observe(canvas);
  const scheme = matchMedia("(prefers-color-scheme: dark)");
  scheme.addEventListener("change", redraw);
  // A window dragged to a screen with another pixel density changes no size: watch the density itself.
  let density = null;
  const watchDensity = () => {
    density?.removeEventListener("change", onDensity);
    density = matchMedia(`(resolution: ${window.devicePixelRatio || 1}dppx)`);
    density.addEventListener("change", onDensity);
  };
  function onDensity() {
    watchDensity();
    redraw();
  }
  watchDensity();
  redraw();
  return {
    redraw,
    destroy() {
      dead = true;
      observer.disconnect();
      scheme.removeEventListener("change", redraw);
      density?.removeEventListener("change", onDensity);
      if (frame) cancelAnimationFrame(frame);
    },
  };
}
