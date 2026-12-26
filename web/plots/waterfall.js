const BIN_COUNT = 140;
const GUTTER = 3;
const COLORS = ["--wf-floor", "--wf-noise", "--wf-signal", "--wf-hot", "--wf-peak"];

export function waterfall(canvas, secondsPerPixel) {
  const ctx = canvas.getContext("2d");
  const ramp = document.createElement("canvas");
  ramp.width = 256;
  ramp.height = 1;
  const paletteContext = ramp.getContext("2d", { willReadFrequently: true });
  const { width, height } = canvas;
  const image = ctx.createImageData(width, height);
  const pixels = new Uint32Array(image.data.buffer);
  let palette;
  let mark;

  function setColors() {
    const style = getComputedStyle(canvas);
    const gradient = paletteContext.createLinearGradient(0, 0, 256, 0);
    [0, 0.22, 0.48, 0.78, 1].forEach((stop, i) => {
      gradient.addColorStop(stop, style.getPropertyValue(COLORS[i]).trim());
    });
    paletteContext.fillStyle = gradient;
    paletteContext.fillRect(0, 0, 256, 1);
    palette = new Uint32Array(paletteContext.getImageData(0, 0, 256, 1).data.buffer);
    paletteContext.fillStyle = style.getPropertyValue("--wf-keyup").trim();
    paletteContext.fillRect(0, 0, 1, 1);
    mark = new Uint32Array(paletteContext.getImageData(0, 0, 1, 1).data.buffer)[0];
  }

  return (frames, keyups, _run, themeChanged) => {
    // A queued theme repaint can outlive the Bench canvas and read empty CSS colours.
    if (!canvas.isConnected) return;
    if (!palette || themeChanged) setColors();
    pixels.fill(palette[0]);
    const newest = frames.at(-1);
    if (newest) {
      const rowAt = (t) => Math.round((newest.t - t) / secondsPerPixel);
      // The latest frame is row zero. Capture time, including any dropped frames, runs down.
      let usedRow = -1;
      for (let i = frames.length - 1; i >= 0; i--) {
        const frame = frames[i];
        const y = rowAt(frame.t);
        if (y >= height) break;
        if (y === usedRow) continue;
        const start = y * width + GUTTER;
        for (let x = 0; x < BIN_COUNT; x++) pixels[start + x] = palette[frame.bins[x]];
        usedRow = y;
      }

      for (let i = keyups.length - 1; i >= 0; i--) {
        const { t0, t1 } = keyups[i];
        const start = Math.max(0, rowAt(t1));
        if (start >= height) break;
        const end = Math.min(height - 1, rowAt(t0));
        for (let y = start; y <= end; y++) pixels.fill(mark, y * width, y * width + GUTTER);
      }
    }
    ctx.putImageData(image, 0, 0);
  };
}
