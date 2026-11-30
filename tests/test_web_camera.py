"""The camera module web/camera.js: its pure helpers and the zoom rules, in Node (no browser, no camera)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

IMPORT = f'import * as camera from "{WEB / "camera.js"}";\n'


def node(body: str):
    out = subprocess.run(
        ["node", "--input-type=module", "-e", IMPORT + body],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip())


def call(name: str, *args):
    return node(f"console.log(JSON.stringify(camera.{name}(...{json.dumps(list(args))})));")


def test_browser_name_is_a_family_without_a_version():
    chrome = "Mozilla/5.0 (Linux; Android 17) AppleWebKit/537.36 Chrome/157.0.0.0 Mobile Safari/537.36"
    firefox = "Mozilla/5.0 (Android 17; Mobile; rv:160.0) Gecko/160.0 Firefox/160.0"
    assert call("browserName", chrome) == "chrome"
    assert call("browserName", firefox) == "firefox"
    assert call("browserName", "Mozilla/5.0 (Linux) Chrome/150 Edg/150") == "edge"
    assert call("browserName", "Mozilla/5.0 (iPhone) Version/17 Mobile Safari/604.1") == "safari"
    assert call("browserName", "curl/8") == "other"


def test_starting_zoom_defaults_to_two_and_stays_in_the_cameras_range():
    optical = {"min": 1, "max": 7}
    assert call("startingZoom", optical, None) == 2
    assert call("startingZoom", optical, "3.5") == 3.5
    assert call("startingZoom", optical, "12") == 7  # a saved value beyond the range is clamped
    assert call("startingZoom", optical, "0.2") == 1
    assert call("startingZoom", optical, "not a number") == 2
    assert call("startingZoom", {"min": 1, "max": 1.5}, None) == 1.5  # a camera that cannot reach the default
    assert call("startingZoom", optical, None, 3) == 3  # a caller's own fallback


def test_the_saved_zoom_is_kept_per_browser():
    assert call("zoomKey", "chrome") == "sdr-workbench.camera.zoom:chrome"
    assert call("zoomKey", "firefox") == "sdr-workbench.camera.zoom:firefox"
    assert call("zoomKey", "something-odd") == "sdr-workbench.camera.zoom:other"


def test_box_to_video_rect_for_a_wide_frame_over_a_wide_video():
    # A 1920 x 1080 video in a 960 x 540 frame fills it exactly: the box is the same fractions of the video.
    rect = call(
        "boxToVideoRect", {"x": 0.25, "y": 0.25, "w": 0.5, "h": 0.5}, {"w": 960, "h": 540}, {"w": 1920, "h": 1080}
    )
    assert rect == {"sx": 480, "sy": 270, "sw": 960, "sh": 540}


def test_box_to_video_rect_crops_a_wide_video_shown_in_a_tall_frame():
    # 1920 x 1080 in a 300 x 600 frame: scaled to 600 high (1066.7 wide), the sides cropped equally (383.3 each).
    rect = call("boxToVideoRect", {"x": 0, "y": 0, "w": 1, "h": 1}, {"w": 300, "h": 600}, {"w": 1920, "h": 1080})
    assert rect["sy"] == 0 and rect["sh"] == 1080
    assert abs(rect["sx"] - 690) <= 1 and abs(rect["sw"] - 540) <= 1  # the middle 540 px of the 1920


def test_box_to_video_rect_for_a_tall_video_in_a_wide_frame():
    # 1080 x 1920 (what the phone delivers) in a 366 x 300 frame: the width fills, the height is cropped.
    rect = call("boxToVideoRect", {"x": 0, "y": 0, "w": 1, "h": 1}, {"w": 366, "h": 300}, {"w": 1080, "h": 1920})
    assert rect["sx"] == 0 and rect["sw"] == 1080
    assert abs(rect["sh"] - 886) <= 1 and abs(rect["sy"] - 517) <= 1


def test_box_to_video_rect_stays_inside_the_video():
    rect = call("boxToVideoRect", {"x": -0.5, "y": 0.9, "w": 3, "h": 1}, {"w": 300, "h": 300}, {"w": 640, "h": 480})
    assert rect["sx"] == 0 and rect["sx"] + rect["sw"] <= 640
    assert rect["sy"] + rect["sh"] <= 480 and rect["sw"] >= 1 and rect["sh"] >= 1


def test_digital_crop_is_the_middle_of_the_frame_at_the_zoom():
    frame = {"w": 1080, "h": 1920}
    assert call("digitalCrop", frame, 2) == {"sx": 270, "sy": 480, "sw": 540, "sh": 960}
    assert call("digitalCrop", frame, 1.5) == {"sx": 180, "sy": 320, "sw": 720, "sh": 1280}
    assert call("digitalCrop", frame, 1) == {"sx": 0, "sy": 0, "sw": 1080, "sh": 1920}
    assert call("digitalCrop", frame, 0.5)["sw"] == 1080  # never zooms out


def test_digital_crop_matches_a_css_scale_about_the_centre():
    # Scaling the video by 2 about the centre of a 300 x 200 frame shows the middle half of what cover showed. The
    # outline's box, mapped through the crop, must land on the same video pixels as through cover then scale.
    script = """
    const strip = {w: 300, h: 200}; const video = {w: 1920, h: 1080}; const z = 2;
    const box = {x: 0.3, y: 0.2, w: 0.4, h: 0.5};
    const crop = camera.digitalCrop(video, z);
    const viaCrop = camera.boxToVideoRect(box, strip, {w: crop.sw, h: crop.sh});
    const full = camera.boxToVideoRect({x: 0.5 + (box.x - 0.5) / z, y: 0.5 + (box.y - 0.5) / z, w: box.w / z, h: box.h / z}, strip, video);
    console.log(JSON.stringify({a: [crop.sx + viaCrop.sx, crop.sy + viaCrop.sy, viaCrop.sw, viaCrop.sh], b: [full.sx, full.sy, full.sw, full.sh]}));
    """
    got = node(script)
    assert all(abs(x - y) <= 2 for x, y in zip(got["a"], got["b"], strict=True)), got


def test_zoom_label_says_digital_only_where_the_page_zooms():
    assert call("zoomLabel", 2, True) == "2.0× digital"
    assert call("zoomLabel", 2, False) == "2.0×"
    assert call("zoomLabel", 1, True) == "1.0×"


def test_camera_errors_are_mapped_to_plain_kinds():
    assert call("classifyError", {"name": "NotAllowedError"}, True) == "denied"
    assert call("classifyError", {"name": "NotReadableError"}, True) == "busy"
    assert call("classifyError", {"name": "NotFoundError"}, True) == "none"
    assert call("classifyError", {"name": "TypeError"}, True) == "failed"
    assert call("classifyError", {"name": "NotAllowedError"}, False) == "insecure"


STREAM = """
const log = [];
function track(caps, refuse) {
  return {
    getCapabilities: () => caps,
    getSettings: () => ({}),
    applyConstraints: async (c) => {
      log.push(c);
      const one = (c.advanced ?? [])[0] ?? {};
      if (refuse && "zoom" in one) throw Object.assign(new Error("no zoom"), {name: "OverconstrainedError"});
    },
  };
}
function devices(caps, refuse) {
  const t = track(caps, refuse);
  return {
    getSupportedConstraints: () => ({}),
    getUserMedia: async (c) => { log.push({asked: c}); return {getVideoTracks: () => [t], getTracks: () => [{stop() {}}]}; },
  };
}
const video = {videoWidth: 1080, videoHeight: 1920, clientWidth: 366, clientHeight: 300, play: async () => {}};
const store = {data: {}, getItem(k) { return k in this.data ? this.data[k] : null; }, setItem(k, v) { this.data[k] = v; }};
"""


def test_a_camera_with_zoom_gets_the_constraint_at_two_and_remembers_a_change():
    out = node(
        STREAM
        + """
    const cam = new camera.CameraStream({mediaDevices: devices({zoom: {min: 1, max: 7, step: 0.1}}),
      storage: store, userAgent: "Chrome/157", secure: true});
    await cam.start(video);
    const first = {zoom: cam.zoom, digital: cam.digital};
    await cam.setZoom(3);
    console.log(JSON.stringify({first, then: {zoom: cam.zoom, digital: cam.digital}, store: store.data,
      asked: log[0].asked.video, applied: log.filter((c) => c.advanced).map((c) => c.advanced[0])}));
    """
    )
    assert out["first"] == {"zoom": 2, "digital": False}
    assert out["then"] == {"zoom": 3, "digital": False}
    assert out["store"] == {"sdr-workbench.camera.zoom:chrome": "3"}
    assert out["asked"] == {"facingMode": "environment", "width": {"ideal": 1920}, "height": {"ideal": 1080}}
    assert {"zoom": 2} in out["applied"] and {"zoom": 3} in out["applied"]


def test_a_camera_without_zoom_falls_back_to_a_digital_zoom():
    out = node(
        STREAM
        + """
    const cam = new camera.CameraStream({mediaDevices: devices({}), storage: store, userAgent: "Firefox/160", secure: true});
    await cam.start(video);
    console.log(JSON.stringify({zoom: cam.zoom, digital: cam.digital, store: store.data,
      zoomApplied: log.some((c) => c.advanced && "zoom" in c.advanced[0])}));
    """
    )
    assert out["zoom"] == 2 and out["digital"] is True
    assert out["zoomApplied"] is False
    assert out["store"] == {}  # the start-up zoom is not a choice, so it is not saved


def test_a_zoom_the_camera_refuses_becomes_digital_and_is_not_thrown():
    out = node(
        STREAM
        + """
    const cam = new camera.CameraStream({mediaDevices: devices({zoom: {min: 1, max: 7, step: 0.1}}, true), storage: store,
      userAgent: "Chrome/157", secure: true});
    await cam.start(video);
    console.log(JSON.stringify({zoom: cam.zoom, digital: cam.digital, refused: Object.keys(cam.refused)}));
    """
    )
    assert out == {"zoom": 2, "digital": True, "refused": ["zoom"]}


def test_storage_that_throws_does_not_stop_the_camera():
    out = node(
        STREAM
        + """
    const bad = {getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); }};
    const cam = new camera.CameraStream({mediaDevices: devices({zoom: {min: 1, max: 7, step: 0.1}}), storage: bad,
      userAgent: "Chrome/157", secure: true});
    await cam.start(video);
    await cam.setZoom(1.5);
    console.log(JSON.stringify({zoom: cam.zoom}));
    """
    )
    assert out == {"zoom": 1.5}


def test_start_reports_why_there_is_no_camera():
    script = (
        STREAM
        + """
    async function kind(opts) {
      try { await new camera.CameraStream(opts).start(video); return "started"; }
      catch (error) { return [error.kind, error.errorName]; }
    }
    const refusing = (name) => ({getUserMedia: async () => { throw Object.assign(new Error("x"), {name}); }});
    console.log(JSON.stringify({
      insecure: await kind({mediaDevices: devices({}), secure: false}),
      none: await kind({mediaDevices: {}, secure: true}),
      denied: await kind({mediaDevices: refusing("NotAllowedError"), secure: true}),
      busy: await kind({mediaDevices: refusing("NotReadableError"), secure: true}),
    }));
    """
    )
    assert node(script) == {
        "insecure": ["insecure", "SecurityError"],
        "none": ["none", ""],
        "denied": ["denied", "NotAllowedError"],
        "busy": ["busy", "NotReadableError"],
    }


FOCUS = (
    STREAM
    + """
const timers = [];
function focusCam(caps, supported) {
  const t = track(caps, false);
  const mediaDevices = {
    getSupportedConstraints: () => supported,
    getUserMedia: async () => ({getVideoTracks: () => [t], getTracks: () => [{stop() {}}]}),
  };
  return new camera.CameraStream({mediaDevices, storage: store, userAgent: "Chrome/157", secure: true,
    setTimeout: (fn, ms) => { timers.push({fn, ms}); return timers.length; }});
}
const applied = () => log.filter((c) => c.advanced).map((c) => c.advanced[0]);
"""
)


def test_tap_to_focus_sends_the_point_in_the_full_frame_and_returns_to_continuous():
    out = node(
        FOCUS
        + """
    const caps = {zoom: {min: 1, max: 7, step: 0.1}, focusMode: ["continuous", "single-shot", "manual"]};
    const cam = focusCam(caps, {pointsOfInterest: true});
    await cam.start(video);
    log.length = 0;
    const ok = await cam.focusAt(0.3, 0.6);
    const during = applied();
    const hold = timers.at(-1);
    hold.fn(); // 1.5 s later
    await new Promise((resolve) => setTimeout(resolve, 0));
    console.log(JSON.stringify({ok, during, ms: hold.ms, after: applied().at(-1)}));
    """
    )
    assert out["ok"] is True
    point = out["during"][0]["pointsOfInterest"][0]
    # A 1080 x 1920 video fills a 366 x 300 frame by width, so the frame shows its middle: 0.6 down the frame is 0.546
    # down the video.
    assert (round(point["x"], 3), round(point["y"], 3)) == (0.3, 0.546)
    assert out["during"][1] == {"focusMode": "single-shot"}
    assert out["ms"] == 1500
    assert out["after"] == {"focusMode": "continuous"}


def test_tap_to_focus_under_a_digital_zoom_maps_into_the_visible_crop():
    out = node(
        FOCUS
        + """
    const cam = focusCam({focusMode: ["continuous", "single-shot"]}, {pointsOfInterest: true});
    await cam.start(video); // no zoom range: the starting 2x is digital, the middle of the picture is shown
    log.length = 0;
    await cam.focusAt(0.3, 0.6);
    console.log(JSON.stringify({digital: cam.digital, point: applied()[0].pointsOfInterest[0]}));
    """
    )
    assert out["digital"] is True
    # The crop is x 270..810 and y 480..1440 of the 1080 x 1920 frame; the point lands inside it, in frame fractions.
    assert (round(out["point"]["x"], 3), round(out["point"]["y"], 3)) == (0.4, 0.523)


def test_tap_to_focus_says_no_when_the_camera_has_no_points_of_interest():
    out = node(
        FOCUS
        + """
    const cam = focusCam({focusMode: ["continuous", "single-shot"]}, {});
    await cam.start(video);
    log.length = 0;
    console.log(JSON.stringify({ok: await cam.focusAt(0.5, 0.5), applied: applied(), timers: timers.length}));
    """
    )
    assert out == {"ok": False, "applied": [], "timers": 0}
