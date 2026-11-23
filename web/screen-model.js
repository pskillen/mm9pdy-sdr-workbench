// Pure helpers for a screen-log field: rows, shot labels, the aligner outline, and client ids. No Preact.

export function rowsView(field) {
  const out = [];
  const rows = field?.rows ?? [];
  const gaps = field?.gaps ?? [];
  const unnumbered = field?.unnumbered;
  if (Array.isArray(unnumbered) ? unnumbered.length : unnumbered) {
    out.push({ kind: "unnumbered", n: Array.isArray(unnumbered) ? unnumbered.length : unnumbered });
  }
  let gi = 0;
  for (const row of rows) {
    while (gi < gaps.length && gaps[gi][1] < row.badge) {
      const [from, to] = gaps[gi++];
      out.push({ kind: "gap", from, to });
    }
    out.push({ kind: "row", row });
  }
  while (gi < gaps.length) {
    const [from, to] = gaps[gi++];
    out.push({ kind: "gap", from, to });
  }
  return out;
}

export function shotRowRange(shot, rowsPerShot = 4) {
  const badges = (shot.rows ?? []).map((row) => row.badge).filter((n) => typeof n === "number");
  if (badges.length) {
    const lo = Math.min(...badges);
    const hi = Math.max(...badges);
    return lo === hi ? `${lo}` : `${lo}–${hi}`;
  }
  const n = shot.n ?? 1;
  const lo = (n - 1) * rowsPerShot + 1;
  return `${lo}–${lo + rowsPerShot - 1}`;
}

export function shotMark(shot) {
  if (shot.state === "reading") return "reading";
  if (shot.state === "read") return "read";
  if (shot.state === "failed") return "failed";
  return shot.state === "none" ? "unread" : shot.state;
}

export function shotMarkChar(mark) {
  return { read: "✓", reading: "…", failed: "!", unread: "!", sending: "↑", edited: "✎" }[mark] ?? "?";
}

export function whoLine(field, phone) {
  const shots = field?.shots ?? [];
  if (!shots.length) return "No screens yet";
  const newest = shots[shots.length - 1];
  const dev = newest.device === "Phone" ? "📱 Phone" : "🖥 Desktop";
  const n = shots.length;
  const tail =
    field.reading > 0
      ? ` · screen ${shots.findIndex((s) => s.state === "reading") + 1 || n} reading…`
      : "";
  return `${dev} is capturing · ${n} screen${n === 1 ? "" : "s"}${tail}`;
}

export function doubtRanges(text, doubt) {
  const raw = String(text ?? "");
  if (!doubt?.length) return [{ text: raw, doubt: false }];
  const marks = new Set(doubt.filter((i) => i >= 0 && i < raw.length));
  const out = [];
  let chunk = "";
  let marking = false;
  for (let index = 0; index < raw.length; index += 1) {
    const here = marks.has(index);
    if (here !== marking) {
      if (chunk) out.push({ text: chunk, doubt: marking });
      chunk = "";
      marking = here;
    }
    chunk += raw[index];
  }
  if (chunk) out.push({ text: chunk, doubt: marking });
  return out.length ? out : [{ text: "", doubt: false }];
}

export function newClientId() {
  const bytes = crypto.getRandomValues(new Uint8Array(8));
  return `client-${[...bytes].map((b) => b.toString(16).padStart(2, "0")).join("")}`;
}

export function fitLongEdge(w, h, max = 1920) {
  const width = Number(w);
  const height = Number(h);
  const long = Math.max(width, height);
  if (!long || long <= max) return [Math.round(width), Math.round(height)];
  const scale = max / long;
  return [Math.round(width * scale), Math.round(height * scale)];
}

/** The preset outline in an aligner view: 72 % of the box width, centred. */
export function alignerOutline(containerW, containerH, presetSize) {
  const [pw, ph] = presetSize;
  const w = containerW * 0.72;
  const h = w * (ph / pw);
  return { x: (containerW - w) / 2, y: (containerH - h) / 2, w, h };
}

/** Map a point in the aligner container to photo-native pixels. */
export function containerToImage(px, py, containerW, containerH, natW, natH, scale, tx, ty) {
  const base = Math.min(containerW / natW, containerH / natH);
  const s = base * scale;
  const cx = containerW / 2 + tx;
  const cy = containerH / 2 + ty;
  return [(px - cx) / s + natW / 2, (py - cy) / s + natH / 2];
}

/**
 * Outline corners in the re-encoded frame: sx, sy, sw, sh, fw, fh for the shots upload query.
 * Round-trip: the same transform at another zoom should map the same screen pixels in the photo.
 */
export function frameToScreenBox({ containerW, containerH, natW, natH, scale, tx, ty, presetSize, outW, outH }) {
  const outline = alignerOutline(containerW, containerH, presetSize);
  const topLeft = containerToImage(outline.x, outline.y, containerW, containerH, natW, natH, scale, tx, ty);
  const bottomRight = containerToImage(
    outline.x + outline.w,
    outline.y + outline.h,
    containerW,
    containerH,
    natW,
    natH,
    scale,
    tx,
    ty,
  );
  const imgSx = Math.min(topLeft[0], bottomRight[0]);
  const imgSy = Math.min(topLeft[1], bottomRight[1]);
  const imgSw = Math.abs(bottomRight[0] - topLeft[0]);
  const imgSh = Math.abs(bottomRight[1] - topLeft[1]);
  const ratioX = outW / natW;
  const ratioY = outH / natH;
  const sx = Math.max(0, imgSx * ratioX);
  const sy = Math.max(0, imgSy * ratioY);
  const sw = Math.max(1, imgSw * ratioX);
  const sh = Math.max(1, imgSh * ratioY);
  return { sx, sy, sw, sh, fw: outW, fh: outH };
}