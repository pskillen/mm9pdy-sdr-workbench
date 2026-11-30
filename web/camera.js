// The phone's camera for screen shots: one stream, zoom (the camera's own, or a digital crop where it has none), tap to
// focus, and a grab that returns a JPEG with the screen outline mapped into it. Plain JS with no Preact, so Node can test
// the pure parts. Frames are only ever used as an image source for the upload; nothing here talks to the server.
import { fitLongEdge } from "./screen-model.js";

export const DEFAULT_ZOOM = 2;
export const DIGITAL_MAX = 4;
export const FOCUS_HOLD_MS = 1500;
const IDEAL = { width: 1920, height: 1080 };
const LOW_EDGE = 1280;
const PLAIN_BROWSERS = ["firefox", "edge", "samsung", "chrome", "safari"];

/** The browser family, without a version: the same phone can run Chrome and Firefox, and each keeps its own zoom. */
export function browserName(ua) {
  const text = String(ua ?? "");
  if (/Firefox\/|FxiOS\//.test(text)) return "firefox";
  if (/Edg(A|iOS)?\//.test(text)) return "edge";
  if (/SamsungBrowser\//.test(text)) return "samsung";
  if (/Chrome\/|CriOS\//.test(text)) return "chrome";
  if (/Safari\//.test(text)) return "safari";
  return "other";
}

export const zoomKey = (browser) => `sdr-workbench.camera.zoom:${PLAIN_BROWSERS.includes(browser) ? browser : "other"}`;

/** The zoom this browser last used, or the default, kept inside the camera's range. */
export function startingZoom(range, saved, fallback = DEFAULT_ZOOM) {
  const n = saved === null || saved === undefined ? Number.NaN : Number.parseFloat(saved);
  const want = Number.isFinite(n) ? n : fallback;
  return Math.min(range.max, Math.max(range.min, want));
}

/**
 * Where a box on the visible frame falls in the video's pixels. The video fills the frame with `object-fit: cover`: it
 * is scaled until both sides are covered and the overflow is cropped equally at the ends, so a fraction of the frame
 * is not a fraction of the video. `box` is {x, y, w, h}, each 0 to 1 of the frame.
 */
export function boxToVideoRect(box, strip, video) {
  const scale = Math.max(strip.w / video.w, strip.h / video.h);
  const shownW = video.w * scale;
  const shownH = video.h * scale;
  const offX = (shownW - strip.w) / 2;
  const offY = (shownH - strip.h) / 2;
  const clamp = (value, max) => Math.min(max, Math.max(0, value));
  const x0 = clamp((offX + box.x * strip.w) / scale, video.w);
  const y0 = clamp((offY + box.y * strip.h) / scale, video.h);
  const x1 = clamp((offX + (box.x + box.w) * strip.w) / scale, video.w);
  const y1 = clamp((offY + (box.y + box.h) * strip.h) / scale, video.h);
  return {
    sx: Math.round(x0),
    sy: Math.round(y0),
    sw: Math.max(1, Math.round(x1 - x0)),
    sh: Math.max(1, Math.round(y1 - y0)),
  };
}

/**
 * The part of a frame a digital zoom keeps: the middle 1/zoom of it, the same shape as the frame. Scaling the video by
 * CSS about its centre shows exactly this (cover then crops it to the frame's shape), so the picture sent matches
 * the picture seen.
 */
export function digitalCrop(frame, zoom) {
  const z = Math.max(1, Number(zoom) || 1);
  const sw = Math.max(1, Math.round(frame.w / z));
  const sh = Math.max(1, Math.round(frame.h / z));
  return { sx: Math.round((frame.w - sw) / 2), sy: Math.round((frame.h - sh) / 2), sw, sh };
}

/** A zoom as the chip writes it: "2.0×", "2.0× digital" where the page does the zooming. */
export function zoomLabel(zoom, digital) {
  return `${Number(zoom).toFixed(1)}×${digital && zoom > 1 ? " digital" : ""}`;
}

/** A browser's camera error as one of `denied | busy | none | insecure | failed`; the browser's own name is kept apart. */
export function classifyError(error, secure = true) {
  const name = error?.name ?? "";
  if (!secure) return "insecure";
  if (name === "NotAllowedError" || name === "PermissionDeniedError" || name === "SecurityError") return "denied";
  if (name === "NotReadableError" || name === "TrackStartError" || name === "AbortError") return "busy";
  if (name === "NotFoundError" || name === "DevicesNotFoundError" || name === "OverconstrainedError") return "none";
  return "failed";
}

export class CameraError extends Error {
  constructor(kind, name = "", message = "") {
    super(message || kind);
    this.kind = kind;
    this.errorName = name;
  }
}

const frameEdge = (video) => Math.max(video?.videoWidth ?? 0, video?.videoHeight ?? 0);

export class CameraStream {
  /** `opts` lets a test pass `mediaDevices`, `storage`, `userAgent`, `secure` and `setTimeout`. */
  constructor(opts = {}) {
    this.opts = opts;
    this.refused = {}; // constraints the browser refused, by name, with the reason: never thrown
    this.zoom = 1;
    this.digital = false;
    this.lowRes = false;
    this.video = undefined;
    this.stream = undefined;
    this.focusTimer = undefined;
    this.epoch = 0; // bumped by stop(): a start() still waiting for permission sees it changed and lets go
  }

  get storage() {
    try {
      return this.opts.storage ?? globalThis.localStorage;
    } catch {
      return undefined;
    }
  }

  get browser() {
    return browserName(this.opts.userAgent ?? globalThis.navigator?.userAgent ?? "");
  }

  get secure() {
    return this.opts.secure ?? globalThis.isSecureContext !== false;
  }

  get running() {
    return this.stream !== undefined;
  }

  get devices() {
    return this.opts.mediaDevices ?? globalThis.navigator?.mediaDevices;
  }

  /** Opens the camera into `video`. Rejects with a CameraError (`kind` says why). */
  async start(video) {
    if (this.stream) return;
    const devices = this.devices;
    if (!this.secure) throw new CameraError("insecure", "SecurityError", "The camera needs the secure link");
    if (!devices?.getUserMedia) throw new CameraError("none", "", "This browser has no camera API");
    const epoch = this.epoch;
    let stream;
    try {
      stream = await devices.getUserMedia({
        video: { facingMode: "environment", width: { ideal: IDEAL.width }, height: { ideal: IDEAL.height } },
        audio: false,
      });
    } catch (error) {
      throw new CameraError(classifyError(error, this.secure), error?.name ?? "", error?.message ?? "");
    }
    if (epoch !== this.epoch) {
      // The sheet closed (or the page hid) while the browser was still asking: the camera must not come on after.
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    this.stream = stream;
    this.video = video;
    video.srcObject = stream;
    await video.play?.().catch(() => undefined);
    if (epoch !== this.epoch) return;
    await this.settleSize(epoch);
    if (epoch !== this.epoch) return;
    await this.setUp();
  }

  stop() {
    this.epoch += 1;
    clearTimeout(this.focusTimer);
    this.stream?.getTracks().forEach((track) => track.stop());
    this.stream = undefined;
    if (this.video) this.video.srcObject = null;
    this.video = undefined;
    this.zoom = 1;
    this.digital = false;
  }

  track() {
    return this.stream?.getVideoTracks()[0];
  }

  // Firefox fell back to 480 x 640 after a restart: look at what the camera delivered, ask again for 1920 x 1080 if it
  // is small, and keep the answer for the sheet to mention.
  async settleSize(epoch) {
    const video = this.video;
    const until = Date.now() + 2000;
    while (video && frameEdge(video) === 0 && Date.now() < until && epoch === this.epoch) {
      await new Promise((resolve) => setTimeout(resolve, 40));
    }
    this.lowRes = false;
    if (!video || frameEdge(video) === 0 || frameEdge(video) >= LOW_EDGE) return;
    try {
      await this.track()?.applyConstraints({ width: { ideal: IDEAL.width }, height: { ideal: IDEAL.height } });
      await new Promise((resolve) => setTimeout(resolve, 120));
    } catch (error) {
      this.refused.size = `${error?.name ?? "Error"}`;
    }
    this.lowRes = frameEdge(video) < LOW_EDGE;
  }

  /** What this browser and camera can do. Firefox may say nothing, which reads as nothing. */
  capabilities() {
    const read = (call) => {
      try {
        return call() ?? {};
      } catch {
        return {};
      }
    };
    const caps = read(() => this.track()?.getCapabilities?.());
    const supported = read(() => this.devices?.getSupportedConstraints?.());
    const settings = read(() => this.track()?.getSettings?.());
    const z = caps.zoom;
    const zoom =
      z && typeof z.min === "number" && typeof z.max === "number" && z.max > z.min
        ? { min: z.min, max: z.max, step: typeof z.step === "number" && z.step > 0 ? z.step : 0.1 }
        : undefined;
    return {
      ...(zoom ? { zoom } : {}),
      focusModes: Array.isArray(caps.focusMode) ? caps.focusMode.filter((mode) => typeof mode === "string") : [],
      pointsOfInterest:
        supported.pointsOfInterest === true || "pointsOfInterest" in caps || "pointsOfInterest" in settings,
    };
  }

  /** Applies one constraint on its own. A refusal is kept in `refused`; this never throws. */
  async applyOne(name, value) {
    const track = this.track();
    if (!track) return false;
    try {
      await track.applyConstraints({ advanced: [{ [name]: value }] });
      delete this.refused[name];
      return true;
    } catch (error) {
      this.refused[name] = error instanceof Error ? `${error.name}: ${error.message}`.slice(0, 80) : String(error);
      return false;
    }
  }

  async setUp() {
    const caps = this.capabilities();
    if (caps.focusModes.includes("continuous")) await this.applyOne("focusMode", "continuous");
    let saved = null;
    try {
      saved = this.storage?.getItem(zoomKey(this.browser)) ?? null;
    } catch {
      // a private window: the default zoom
    }
    await this.setZoom(startingZoom(caps.zoom ?? { min: 1, max: DIGITAL_MAX }, saved), false);
  }

  /**
   * Sets the zoom and remembers it for this browser. The camera's own zoom is used when the track has one and accepts it
   * (kept inside its range); otherwise the zoom is digital, and `digital` is true so the page scales the video.
   */
  async setZoom(value, remember = true) {
    const range = this.capabilities().zoom;
    let digital = true;
    let zoom = Math.min(DIGITAL_MAX, Math.max(1, value));
    if (range) {
      const wanted = Math.min(range.max, Math.max(range.min, value));
      if (await this.applyOne("zoom", wanted)) {
        digital = false;
        zoom = wanted;
      }
    }
    this.digital = digital;
    this.zoom = zoom;
    if (remember) {
      try {
        this.storage?.setItem(zoomKey(this.browser), String(zoom));
      } catch {
        // storage off: the zoom is just not remembered
      }
    }
    return { zoom, digital };
  }

  stripSize() {
    const video = this.video;
    return video && video.clientWidth > 0 && video.clientHeight > 0
      ? { w: video.clientWidth, h: video.clientHeight }
      : undefined;
  }

  frameSize() {
    const video = this.video;
    return video && video.videoWidth > 0 && video.videoHeight > 0 ? { w: video.videoWidth, h: video.videoHeight } : undefined;
  }

  /** Whether a frame can be read yet. */
  ready() {
    return this.stripSize() !== undefined && this.frameSize() !== undefined;
  }

  // The part of the video the frame shows: all of it, or the middle of it under a digital zoom.
  visible(frame) {
    return this.digital && this.zoom > 1 ? digitalCrop(frame, this.zoom) : { sx: 0, sy: 0, sw: frame.w, sh: frame.h };
  }

  /**
   * Focus where the person tapped (fractions of the frame): the point of interest, then single-shot focus where it is
   * offered, back to continuous after 1.5 s. Resolves true when the camera took the point.
   */
  async focusAt(fx, fy) {
    const caps = this.capabilities();
    const strip = this.stripSize();
    const frame = this.frameSize();
    if (!caps.pointsOfInterest || !strip || !frame) return false;
    const view = this.visible(frame);
    const r = boxToVideoRect({ x: fx, y: fy, w: 0, h: 0 }, strip, { w: view.sw, h: view.sh });
    const point = { x: (view.sx + r.sx) / frame.w, y: (view.sy + r.sy) / frame.h };
    const ok = await this.applyOne("pointsOfInterest", [point]);
    if (ok && caps.focusModes.includes("single-shot")) {
      await this.applyOne("focusMode", "single-shot");
      clearTimeout(this.focusTimer);
      const later = this.opts.setTimeout ?? setTimeout;
      this.focusTimer = later(() => {
        if (caps.focusModes.includes("continuous")) void this.applyOne("focusMode", "continuous");
      }, FOCUS_HOLD_MS);
    }
    return ok;
  }

  /**
   * The current frame as a JPEG (0.85) with the outline's place in it. `box` is the outline as fractions of the frame.
   * Under a digital zoom only the visible part is sent, so the outline sits inside the crop the server is given.
   */
  async grab(box) {
    const video = this.video;
    const strip = this.stripSize();
    const frame = this.frameSize();
    if (!video || !strip || !frame) throw new Error("The camera is not ready");
    const view = this.visible(frame);
    const rect = boxToVideoRect(box, strip, { w: view.sw, h: view.sh });
    const [outW, outH] = fitLongEdge(view.sw, view.sh);
    const canvas = document.createElement("canvas");
    canvas.width = outW;
    canvas.height = outH;
    canvas.getContext("2d").drawImage(video, view.sx, view.sy, view.sw, view.sh, 0, 0, outW, outH);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
    if (!blob) throw new Error("Could not prepare that picture");
    const kx = outW / view.sw;
    const ky = outH / view.sh;
    return {
      blob,
      frame: { w: outW, h: outH },
      screenBox: {
        sx: Math.round(rect.sx * kx),
        sy: Math.round(rect.sy * ky),
        sw: Math.max(1, Math.round(rect.sw * kx)),
        sh: Math.max(1, Math.round(rect.sh * ky)),
      },
      zoom: this.zoom,
    };
  }
}
