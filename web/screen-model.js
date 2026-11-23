// Pure helpers for a screen-log field: rows, shot labels, the aligner outline, and client ids. No Preact.

// Gap ranges with the dropped badges taken out: a dropped row has its own line, so it is not also "missing".
function gapsWithout(gaps, dropped) {
  const out = [];
  for (const [from, to] of gaps) {
    let lo = null;
    for (let n = from; n <= to; n += 1) {
      if (dropped.has(n)) {
        if (lo !== null) out.push([lo, n - 1]);
        lo = null;
      } else if (lo === null) {
        lo = n;
      }
    }
    if (lo !== null) out.push([lo, to]);
  }
  return out;
}

/**
 * The lines the rows box shows, in badge order: `row` items, `dropped` items (badge and the rev a restore sends),
 * `gap` lines between rows, and one `unnumbered` line first when the reader could not number some rows.
 */
export function rowsView(field) {
  const out = [];
  const dropped = (field?.dropped_rows ?? []).map((item) => ({ kind: "dropped", badge: item.badge, rev: item.rev }));
  const items = [...(field?.rows ?? []).map((row) => ({ kind: "row", row, badge: row.badge })), ...dropped].sort(
    (a, b) => a.badge - b.badge,
  );
  const gaps = gapsWithout(field?.gaps ?? [], new Set(dropped.map((item) => item.badge)));
  const unnumbered = field?.unnumbered;
  const unnumberedCount = Array.isArray(unnumbered) ? unnumbered.length : Number(unnumbered) || 0;
  if (unnumberedCount) out.push({ kind: "unnumbered", n: unnumberedCount });
  let gi = 0;
  for (const item of items) {
    while (gi < gaps.length && gaps[gi][1] < item.badge) {
      const [from, to] = gaps[gi++];
      out.push({ kind: "gap", from, to });
    }
    out.push(item.kind === "row" ? { kind: "row", row: item.row } : item);
  }
  while (gi < gaps.length) {
    const [from, to] = gaps[gi++];
    out.push({ kind: "gap", from, to });
  }
  return out;
}

/** The merged rows that were read two ways and still wait for the owner to pick one. None once plain text is set. */
export function unresolvedChoices(field) {
  if (field?.plain != null) return [];
  return (field?.rows ?? []).filter((row) => row.choices);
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

/** The state of one strip thumbnail. `rows` are the merged rows: a shot whose row the owner edited is "edited". */
export function shotMark(shot, rows = []) {
  if (shot.state === "reading") return "reading";
  if (shot.state === "failed") return "failed";
  if (shot.state === "read") {
    return rows.some((row) => row.edited && row.seen?.includes(shot.id)) ? "edited" : "read";
  }
  return shot.state === "none" ? "unread" : shot.state;
}

export function shotMarkChar(mark) {
  return { read: "✓", reading: "…", failed: "!", unread: "!", edited: "✎" }[mark] ?? "?";
}

export function shotMarkTitle(mark) {
  return { read: "Read", reading: "Reading", failed: "Not read", unread: "Not read", edited: "Read, a row edited" }[mark] ?? "";
}

/** The log the rows give, one line per row with its number, as the server joins them for Submit. */
export function rowsText(field) {
  return (field?.rows ?? []).map((row) => (row.badge != null ? `${row.badge} ${row.text}` : row.text)).join("\n");
}

const tidy = (text) =>
  String(text ?? "")
    .replace(/\r\n?/g, "\n")
    .split("\n")
    .map((line) => line.trimEnd())
    .join("\n")
    .trim();

/** Whether two log texts are the same once line ends and outer blanks are ignored, as the server stores them. */
export function sameText(a, b) {
  return tidy(a) === tidy(b);
}

export function whoLine(field) {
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

/** Map a point in the aligner container to photo-native pixels. The photo's centre sits at the box centre plus (tx, ty). */
export function containerToImage(px, py, containerW, containerH, natW, natH, scale, tx, ty) {
  const base = Math.min(containerW / natW, containerH / natH);
  const s = base * scale;
  const cx = containerW / 2 + tx;
  const cy = containerH / 2 + ty;
  return [(px - cx) / s + natW / 2, (py - cy) / s + natH / 2];
}

/** The inverse of `containerToImage`: a photo-native point to its place in the aligner container. */
export function imageToContainer(ix, iy, containerW, containerH, natW, natH, scale, tx, ty) {
  const s = Math.min(containerW / natW, containerH / natH) * scale;
  return [(ix - natW / 2) * s + containerW / 2 + tx, (iy - natH / 2) * s + containerH / 2 + ty];
}

/**
 * The zoom a photo opens at: 1 shows the whole photo; more when that would leave the outline hanging over the photo's
 * edge (a portrait photo in a landscape box), so the first view is one the server accepts.
 */
export function fitScale(containerW, containerH, natW, natH, presetSize) {
  const outline = alignerOutline(containerW, containerH, presetSize);
  const base = Math.min(containerW / natW, containerH / natH);
  return Math.max(1, outline.w / (natW * base), outline.h / (natH * base));
}

/**
 * Outline corners in the re-encoded frame: sx, sy, sw, sh, fw, fh for the shots upload query.
 * Nothing is clamped: an outline that hangs over the photo's edge gives a negative or too large box, and the server
 * refuses it ("The screen's outline does not fit in the photo") rather than the page moving it.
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
  const sx = imgSx * ratioX;
  const sy = imgSy * ratioY;
  const sw = Math.max(1, imgSw * ratioX);
  const sh = Math.max(1, imgSh * ratioY);
  return { sx, sy, sw, sh, fw: outW, fh: outH };
}

/**
 * The screen outline on the phone's camera frame, as fractions of the frame: 72 % of its width, centred, at the preset's
 * shape. A frame too short for that shape gets a smaller outline (never more than 92 % of its height).
 */
export function captureOutline(frameW, frameH, presetSize) {
  const [pw, ph] = presetSize;
  let w = 0.72;
  let h = w * (frameW / frameH) * (ph / pw);
  if (h > 0.92) {
    h = 0.92;
    w = h * (frameH / frameW) * (pw / ph);
  }
  return { x: (1 - w) / 2, y: (1 - h) / 2, w, h };
}

/** The rows a shot read that were its own: the merged rows whose first sighting was this shot. */
export function rowsOfShot(field, shot) {
  return (field?.rows ?? []).filter((row) => (row.seen?.[0] ?? null) === shot.id);
}

/** Whether a merged row needs a look: unsure characters, may be cut off, or read two ways. */
export function needsCheck(row) {
  return Boolean(row.doubt?.length || row.cut || row.choices);
}

/**
 * How to show only the rows band of a shot's photo, in percentages so it scales with its box: `aspect` is the band's
 * shape for the box, the photo is `widthPct` of the box wide, placed `leftPct` / `topPct` (of the box's width / height).
 * The band is the preset's `rows` region, or its whole screen where it has none, found inside the shot's outline.
 */
export function bandCrop(shot, preset) {
  const [pw, ph] = preset.size;
  const [sx, sy, sw, sh] = shot.screen_box;
  const [fw] = shot.frame;
  const region = (preset.regions ?? []).find((item) => item.name === "rows") ?? (preset.regions ?? [])[0];
  const [bx, by, bw, bh] = region ? region.box : [0, 0, pw, ph];
  const kx = sw / pw;
  const ky = sh / ph;
  const rx = sx + bx * kx;
  const ry = sy + by * ky;
  const rw = bw * kx;
  const rh = bh * ky;
  return { aspect: rw / rh, widthPct: (fw / rw) * 100, leftPct: -(rx / rw) * 100, topPct: -(ry / rh) * 100 };
}
