const DECAY_PER_SECOND = 64;

export function spectrum(canvas) {
  const ctx = canvas.getContext("2d");
  const { width, height } = canvas;
  let previousRun;
  let lastFrame;
  let peak;
  let colors;

  function trace(bins, color, dashed) {
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.5;
    ctx.setLineDash(dashed ? [4, 3] : []);
    ctx.beginPath();
    bins.forEach((bin, i) => {
      const x = i * (width - 1) / (bins.length - 1);
      const y = height - 3 - bin * (height - 6) / 255;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
  }

  return (frames, _keyups, run, themeChanged) => {
    if (!colors || themeChanged) {
      const style = getComputedStyle(canvas);
      colors = ["--panel-alt", "--line", "--muted", "--accent"]
        .map((token) => style.getPropertyValue(token).trim());
    }
    if (run !== previousRun) {
      previousRun = run;
      lastFrame = null;
      peak = null;
    }

    const newest = frames.at(-1);
    for (const frame of frames) {
      if (frame.seq <= (lastFrame?.seq ?? 0)) continue;
      if (!peak) {
        peak = Float32Array.from(frame.bins);
      } else {
        const decay = (frame.t - lastFrame.t) * DECAY_PER_SECOND;
        for (let i = 0; i < peak.length; i++) peak[i] = Math.max(frame.bins[i], peak[i] - decay);
      }
      lastFrame = frame;
    }

    const [background, grid, hold, current] = colors;
    ctx.fillStyle = background;
    ctx.fillRect(0, 0, width, height);
    ctx.strokeStyle = grid;
    ctx.lineWidth = 1;
    ctx.setLineDash([]);
    ctx.beginPath();
    for (let i = 1; i < 4; i++) {
      ctx.moveTo(0, i * height / 4);
      ctx.lineTo(width, i * height / 4);
      ctx.moveTo(i * width / 4, 0);
      ctx.lineTo(i * width / 4, height);
    }
    ctx.stroke();
    if (newest) {
      trace(peak, hold, true);
      trace(newest.bins, current, false);
    }
  };
}
