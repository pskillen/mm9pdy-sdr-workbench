#!/usr/bin/env python3
"""Exercise a demo scene in system Chrome and save three screenshots."""

import argparse
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import Request, urlopen

import numpy as np
from playwright.sync_api import Locator, Page, Response, expect, sync_playwright

_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class DemoServer:
    base_url: str
    cli: tuple[str, ...]
    data: Path
    tls: bool = False

    def _open(self, request: Request, timeout: float):
        """urlopen, trusting the workbench's own CA when the server is on HTTPS."""
        if not self.tls:
            return urlopen(request, timeout=timeout)
        context = ssl.create_default_context(cafile=str(self.data / "tls" / "ca.pem"))
        return urlopen(request, timeout=timeout, context=context)

    def token(self) -> str:
        return subprocess.check_output([*self.cli, "token"], text=True, timeout=5).strip()

    def pairing_url(self) -> str:
        return f"{self.base_url}/?{urlencode({'t': self.token()})}"

    def stop_run(self, *, missing_ok: bool = False) -> None:
        """Stop the recording. With `missing_ok`, a recorder that already stopped itself (its `max_s`) is fine."""
        request = Request(
            f"{self.base_url}/api/runs/current/stop", method="POST", headers={"Authorization": f"Bearer {self.token()}"}
        )
        try:
            with self._open(request, 10) as response:
                if response.status != 204:
                    raise RuntimeError(f"Could not stop demo recording (HTTP {response.status})")
        except HTTPError as error:
            body = error.read().decode(errors="replace")
            if missing_ok and error.code == 409 and "Nothing is recording" in body:
                return
            raise RuntimeError(f"Could not stop demo recording (HTTP {error.code}: {body})") from None

    def start_run(self, label: str = "Demo free run", *, max_s: int | None = None) -> None:
        body = {"label": label} if max_s is None else {"label": label, "max_s": max_s}
        request = Request(
            f"{self.base_url}/api/runs",
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.token()}", "Content-Type": "application/json"},
        )
        with self._open(request, 5) as response:
            if response.status != 200:
                raise RuntimeError(f"Could not start demo recording (HTTP {response.status})")

    def api(self, method: str, path: str, body: object = None):
        """A token-authenticated call to the demo server. Returns the parsed JSON body, or None for no body."""
        request = Request(
            f"{self.base_url}{path}",
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.token()}", "Content-Type": "application/json"},
        )
        with self._open(request, 10) as response:
            text = response.read()
        return json.loads(text) if text else None

    def runs(self) -> list[dict]:
        return self.api("GET", "/api/runs")

    def record_run(self, seconds: float, label: str, *, timeout: float = 60) -> dict:
        """Record for `seconds`, stop, and wait until the automatic analysis has finished. Returns the library row."""
        self.start_run(label)
        time.sleep(seconds)
        self.stop_run()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            row = next((row for row in self.runs() if row["label"] == label), None)
            if row and row["state"] == "stopped" and row["current_rev"] is not None and not row["provisional"]:
                return row
            time.sleep(0.2)
        raise RuntimeError(f"The run {label!r} was not analysed in time")


@contextmanager
def start_server(
    *,
    demo_fail: str | None = None,
    demo_anthropic_line: bool = False,
    demo_iq: Path | None = None,
    demo_scenario: Path | None = None,
    projects: tuple[Path, ...] = (),
    tls: bool = False,
    config: dict | None = None,
    data_parent: Path | None = None,
) -> Iterator[DemoServer]:
    """Start `sdr-workbench serve --demo` on a temporary data dir and a free port. `projects` are registered in the
    temporary config.json before the server starts, with any other `config` keys (a test's `screen_reader`). `tls`
    serves HTTPS with the workbench's own CA (the CA file is `<data>/tls/ca.pem`)."""
    with TemporaryDirectory(prefix="sdr-workbench-demo-", dir=data_parent) as directory:
        data = Path(directory)
        settings = dict(config or {})
        if projects:
            settings["projects"] = [str(Path(project).resolve()) for project in projects]
        if settings:
            (data / "config.json").write_text(json.dumps(settings), encoding="utf-8")
        cli = (
            str(Path(sys.executable).with_name("sdr-workbench")),
            "--config",
            str(data / "config.json"),
            "--data",
            str(data),
        )
        command = [*cli, "serve", "--demo", "--lan", "127.0.0.1", "--port", "0"]
        if tls:
            command.append("--tls")
        if demo_iq is not None:
            command += ["--demo-iq", str(demo_iq.resolve())]
        if demo_scenario is not None:
            command += ["--demo-scenario", str(demo_scenario.resolve())]
        env = os.environ.copy()
        env.pop("WORKBENCH_DEMO_FAIL", None)
        env.pop("WORKBENCH_DEMO_ANTHROPIC_LINE", None)
        if demo_fail:
            env["WORKBENCH_DEMO_FAIL"] = demo_fail
        if demo_anthropic_line:
            env["WORKBENCH_DEMO_ANTHROPIC_LINE"] = "1"
        with (
            NamedTemporaryFile(mode="w+", encoding="utf-8", dir=data) as stderr,
            subprocess.Popen(command, cwd=_ROOT, env=env, stdout=subprocess.DEVNULL, stderr=stderr) as process,
        ):
            try:
                state_path = data / "server.json"
                deadline = time.monotonic() + 10
                while not state_path.exists():
                    if process.poll() is not None or time.monotonic() >= deadline:
                        stderr.seek(0)
                        raise RuntimeError(f"Demo server did not start.\n{stderr.read()}")
                    time.sleep(0.025)
                state = json.loads(state_path.read_text(encoding="utf-8"))
                scheme = "https" if tls else "http"
                yield DemoServer(f"{scheme}://127.0.0.1:{state['port']}", cli, data, tls)
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)


def watch_errors(page: Page) -> list[str]:
    errors: list[str] = []

    def record_response(response: Response) -> None:
        if response.status >= 400:
            url = urlsplit(response.url)
            params = parse_qsl(url.query, keep_blank_values=True)
            if any(key == "t" for key, _ in params):
                query = urlencode([(key, "<redacted>" if key == "t" else value) for key, value in params])
                url = url._replace(query=query)
            errors.append(f"HTTP {response.status} {url.geturl()}")

    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("response", record_response)
    return errors


def open_shell(page: Page, server: DemoServer) -> None:
    page.goto(server.pairing_url(), wait_until="commit")
    expect(page.get_by_role("status").filter(has_text="Connected: this browser")).to_be_visible(timeout=10_000)
    expect(page).to_have_url(f"{server.base_url}/")


def idle(page: Page) -> None:
    expect(page.get_by_text("IDLE", exact=True)).to_be_visible()
    expect(page.get_by_text("Demo", exact=True)).to_be_visible()
    expect(page.get_by_role("region", name="Run", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Start", exact=True)).to_be_enabled()


def recording(page: Page) -> None:
    expect(page.get_by_text("REC", exact=True)).to_be_visible()
    expect(page.get_by_text("Demo free run", exact=True)).to_be_visible()


def dongle_busy(page: Page) -> None:
    expect(page.get_by_text("NOT RECORDING", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Try again")).to_be_enabled()


def recording_gaps(page: Page) -> None:
    expect(page.get_by_text("STOPPED", exact=True)).to_be_visible()
    expect(page.get_by_text("0.3 s of samples missing (2 gaps, latest at 12:41)", exact=True)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


# Per waterfall row, whether the channel centre is hotter than the rest of the row. Quiet rows differ by
# under 20 (sum of RGB); a carrier or FSK burst by about 180 or more.
WATERFALL_SIGNAL_JS = """() => {
  const canvas = document.querySelector(".waterfall-chart canvas");
  const { width, height } = canvas;
  const data = canvas.getContext("2d").getImageData(0, 0, width, height).data;
  const rows = [];
  for (let y = 0; y < height; y++) {
    let centre = 0, outer = 0, centreCount = 0, outerCount = 0;
    for (let x = 3; x < 143; x++) {
      const i = (y * width + x) * 4;
      const sum = data[i] + data[i + 1] + data[i + 2];
      if (x >= 61 && x <= 85) { centre += sum; centreCount++; } else { outer += sum; outerCount++; }
    }
    rows.push(centre / centreCount - outer / outerCount > 100);
  }
  return rows;
}"""


def signal_rows(page: Page) -> list[bool]:
    """Newest row first: whether each row of the Live waterfall holds a signal."""
    return page.evaluate(WATERFALL_SIGNAL_JS)


def wait_for_signal_rows(page: Page, count: int, *, timeout: float = 15_000) -> None:
    """Wait until the newest `count` waterfall rows all hold a signal, so the burst has been painting."""
    page.wait_for_function(
        f"count => ({WATERFALL_SIGNAL_JS})().slice(0, count).every(Boolean)", arg=count, timeout=timeout
    )


def live_scene(page: Page, server: DemoServer, *, on_air: bool) -> None:
    phone = page.viewport_size["width"] <= 700
    if phone:
        page.get_by_role("navigation", name="Views").get_by_role("link", name="Live", exact=True).click()
    live = page.get_by_role("region", name="Live", exact=True)
    band = page.get_by_role("region", name="Recording status")
    status = band.get_by_role("status")
    expect(live.get_by_role("img", name="Live RF waterfall, newest at top")).to_be_visible()
    # Start a fresh run now that the view is open, so the page sees every burst from its start.
    server.start_run()
    # The first key-up is the voice burst. The second is the FSK burst, which lasts about 0.4 s.
    expect(live.locator("tbody tr").first).to_be_visible(timeout=12_000)
    if on_air:
        expect(status).to_have_text("ON AIR", timeout=12_000)
        # Shoot well into the burst: the newest rows hold the carrier and have moved down the plot.
        wait_for_signal_rows(page, 4 if phone else 6)
    else:
        # Shortly after the FSK burst ends its key-up joins and ON AIR clears.
        expect(live.locator("tbody tr").nth(1)).to_be_visible(timeout=12_000)
        expect(status).to_have_text("LISTENING", timeout=12_000)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def live_shot_is_valid(page: Page, *, on_air: bool) -> bool:
    """After the screenshot, the scene must still show the state the picture is meant to show."""
    status = page.get_by_role("region", name="Recording status").get_by_role("status").text_content()
    if status != ("ON AIR" if on_air else "LISTENING"):
        return False
    return not on_air or all(signal_rows(page)[:4])


# One pass of take3_iq is 6.0 s and then the file loops. A 5.2 s recording has to stop before that, including
# the time the Stop button takes to appear.
TAKE3_RECORD_CAP = 5.6


def record_and_show(
    page: Page, server: DemoServer, seconds: float | None = None, *, cap: float | None = None, max_s: int | None = None
):
    """Record for `seconds`, stop, wait for the toast and press Show. Returns the Results region.

    `max_s` (instead of `seconds`) has the recorder stop itself after exactly that many seconds of samples, however
    late the stop request lands. Use it whenever a test counts key-ups from a looping file: a wall-clock wait that
    ends late reaches the file's next pass and gives one key-up more.

    `cap` is the longest the recorder may run from the start request. The Stop button can be slow while other
    tests load the machine, and that wait is on top of `seconds`. A looping file (see `TAKE3_RECORD_CAP`) passes
    a cap so the next pass does not start.
    """
    if (seconds is None) == (max_s is None):
        raise ValueError("record_and_show takes seconds or max_s")
    phone = page.viewport_size["width"] <= 700
    band = page.get_by_role("region", name="Recording status")
    started = time.monotonic()
    server.start_run(max_s=max_s)
    expect(band.get_by_role("button", name="Stop", exact=True)).to_be_enabled(timeout=10_000)
    if max_s is not None:
        # The recorder counts samples against its own clock from before Stop showed, so by now it has stopped
        # itself; a stop that still finds it recording only trims the end, it never reaches the next pass.
        page.wait_for_timeout(int((max_s + 0.5) * 1000))
        server.stop_run(missing_ok=True)
    else:
        pause_ms = int(seconds * 1000)
        if cap is not None:
            room_ms = int((cap - (time.monotonic() - started)) * 1000)
            pause_ms = min(pause_ms, max(0, room_ms))
        if pause_ms > 0:
            page.wait_for_timeout(pause_ms)
        server.stop_run()
    toast = page.get_by_role("status").filter(has_text="Results updated")
    expect(toast).to_be_visible(timeout=30_000)
    toast.get_by_role("button", name="Show").click()
    if phone:
        page.get_by_role("navigation", name="Views").get_by_role("link", name="Results", exact=True).click()
    return page.get_by_role("region", name="Results", exact=True)


def analysed_scene(page: Page, server: DemoServer) -> None:
    """Record the fixture capture for about 13 s, stop, wait for the toast and show the analysed results."""
    results = record_and_show(page, server, max_s=13)
    expect(results.locator("tbody tr")).to_have_count(2)
    expect(results.locator(".badge-silent")).to_have_count(1)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def pending_choices_scene(page: Page, server: DemoServer) -> None:
    """Make three choices, correcting the last one before applying."""
    results = record_and_show(page, server, max_s=5)
    rows = results.locator("tr[data-keyup]")
    expect(rows).to_have_count(3)
    inspect_keyup(page, results, rows.first)
    selector = page.get_by_label("Analyse as", exact=True)
    for n, mode in enumerate(("fm", "am", "dmr"), 1):
        if n > 1:
            page.get_by_role("button", name="Next key-up", exact=True).click()
        expect(page.locator(".inspector")).to_have_attribute("data-keyup", str(n))
        selector.select_option(mode)
    selector.select_option("p25")
    expect(page.locator(".choice-bar")).to_contain_text("3 changes")
    expect(selector).to_have_value("p25")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def analyse_as_scene(page: Page, server: DemoServer) -> None:
    """Apply an analyser choice through the Inspector and show the resulting revision."""
    results = record_and_show(page, server, max_s=13)
    inspect_keyup(page, results, results.locator("tbody tr").first)
    selector = page.get_by_label("Analyse as", exact=True)
    expect(selector).to_be_enabled(timeout=10_000)
    selector.select_option("fm")
    page.locator(".choice-bar").get_by_role("button", name="Re-analyse").click()
    toast = page.get_by_role("status").filter(has_text="Results updated")
    expect(toast).to_be_visible(timeout=60_000)
    toast.get_by_role("button", name="Show").click()
    inspector = page.get_by_role("region", name="Inspector", exact=True)
    expect(inspector.locator(".inspector-head")).to_contain_text("analysed as fm")
    expect(selector).to_have_value("fm")
    expect(inspector.get_by_role("group", name="Audio player")).to_be_visible(timeout=10_000)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def manual_cover_scene(page: Page, server: DemoServer) -> None:
    """Create a manual key-up over two detections for the capture-view edit fixture."""
    results = record_and_show(page, server, max_s=13)
    record = server.api("GET", "/api/runs/current")
    rev = record["analysis"]["current_rev"]
    summary = server.api("GET", f"/api/runs/current/revs/{rev}/summary")
    first, second = summary["keyups"][:2]
    response = server.api(
        "POST", "/api/runs/current/manual-keyups", {"base_rev": rev, "t0": first["t0"], "t1": second["t1"]}
    )
    toast = page.get_by_role("status").filter(has_text="Results updated")
    expect(toast).to_be_visible(timeout=60_000)
    toast.get_by_role("button", name="Show").click()
    row = results.locator("tbody tr").filter(has_text="manual").first
    expect(row).to_be_visible(timeout=10_000)
    record = server.api("GET", "/api/runs/current")
    summary = server.api("GET", f"/api/runs/current/revs/{record['analysis']['current_rev']}/summary")
    assert any(item.get("manual") == response["manual"] for item in summary["keyups"])
    assert len(summary.get("keyup_notices", [])) >= 2
    row.click()
    inspector = page.get_by_role("region", name="Inspector", exact=True)
    expect(inspector.locator(".inspector-head")).to_contain_text("manual")
    expect(inspector.get_by_role("group", name="Audio player")).to_be_visible(timeout=10_000)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def manual_keyup_scene(page: Page, server: DemoServer) -> None:
    """Show the covering manual key-up with the Inspector's span editor open."""
    manual_cover_scene(page, server)
    inspector = page.get_by_role("region", name="Inspector", exact=True)
    inspector.get_by_role("button", name="Edit span", exact=True).click()
    expect(inspector.get_by_text("Replaces 2 detected key-ups", exact=True)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def no_keyups_scene(page: Page, server: DemoServer) -> None:
    """Record noise alone: no key-ups, so the page shows the detector's series for the whole capture."""
    results = record_and_show(page, server, 3)
    expect(results.get_by_text("No key-ups found in this recording.", exact=False)).to_be_visible(timeout=10_000)
    view = page.locator(".capture-view")
    expect(view).to_be_visible()
    expect(view.locator(".lane canvas")).to_have_count(5)
    expect(page.locator(".overview")).to_be_visible()
    results.get_by_role("button", name="Mark key-up", exact=True).click()
    results.get_by_label("Start (s)", exact=True).fill("0.6")
    results.get_by_label("End (s)", exact=True).fill("1.2")
    expect(results.get_by_role("button", name="Add key-up", exact=True)).to_be_enabled()
    expect(view.locator(".mark-span")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def decoded_scene(page: Page, server: DemoServer) -> None:
    """Record the default demo source (a voice burst, then a 1200 bit/s 44-byte frame) for 12 s and show the decode."""
    results = record_and_show(page, server, 12)
    rows = results.locator("tbody tr")
    expect(rows.first).to_be_visible()
    decoded = results.locator("td.decode-ok").first
    expect(decoded).to_contain_text("FSK 1200 · CRC ok · seq 3")
    expect(decoded.locator(".badge-inferred")).to_have_text("inferred")
    expect(results.locator(".export-menu summary")).to_have_text("Export")
    results.locator(".export-menu summary").click()
    expect(results.locator(".export-menu a")).to_have_count(5)
    expect(results.locator(".export-menu a").first).to_be_visible()
    results.locator(".export-menu summary").click()  # close it again: the picture is about the decode column
    expect(results.locator(".export-menu a").first).to_be_hidden()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


# For each lane canvas of the open inspector: whether real data has been drawn on it. The dashed key-up marks and
# the zone fill do not count for a trace. RF and FM audio need many distinct colours. Decoded voice can be
# silent, so its audio lane needs only a painted background. Other lanes need more than one flat colour.
LANES_DRAWN_JS = """() => [...document.querySelectorAll(".inspector .lanes canvas")].map((canvas) => {
  const kind = canvas.closest(".lane").className;
  const { width, height } = canvas;
  const data = canvas.getContext("2d").getImageData(0, 0, width, height).data;
  const x0 = Math.floor(width * 0.3), x1 = Math.floor(width * 0.7);
  if (kind.includes("lane-af") && canvas.getAttribute("aria-label") === "Audio lane") return data[3] > 0;
  if (/lane-(rf|af)/.test(kind)) {
    const colours = new Set();
    for (let y = 0; y < height; y++) for (let x = x0; x < x1; x++) { const i = (y * width + x) * 4; colours.add(data[i] << 16 | data[i + 1] << 8 | data[i + 2]); }
    return colours.size > 12;
  }
  if (/lane-(deviation|snr|power)/.test(kind)) {
    const probe = document.createElement("canvas").getContext("2d");
    probe.fillStyle = getComputedStyle(canvas).getPropertyValue("--accent").trim();
    probe.fillRect(0, 0, 1, 1);
    const [r, g, b] = probe.getImageData(0, 0, 1, 1).data;
    let hits = 0;
    for (let y = 0; y < height; y++) for (let x = x0; x < x1; x++) {
      const i = (y * width + x) * 4;
      if (Math.abs(data[i] - r) + Math.abs(data[i + 1] - g) + Math.abs(data[i + 2] - b) < 150) hits++;
    }
    return hits > 20;
  }
  for (let i = 4; i < data.length; i += 4) {
    if (data[i] !== data[0] || data[i + 1] !== data[1] || data[i + 2] !== data[2] || data[i + 3] !== data[3]) return true;
  }
  return false;
})"""

# Trace-coloured pixels of the deviation lane that lie outside the dead-carrier band (middle 60 % of the lane).
DEVIATION_OUTSIDE_ZONE_JS = """() => {
  const lane = document.querySelector(".inspector .lane-deviation");
  const canvas = lane.querySelector("canvas");
  const reach = Number(/±(\\d+)/.exec(lane.querySelector(".lane-label span").textContent)[1]);
  const { width, height } = canvas;
  const data = canvas.getContext("2d").getImageData(0, 0, width, height).data;
  const probe = document.createElement("canvas").getContext("2d");
  probe.fillStyle = getComputedStyle(canvas).getPropertyValue("--accent").trim();
  probe.fillRect(0, 0, 1, 1);
  const [r, g, b] = probe.getImageData(0, 0, 1, 1).data;
  const half = Math.max(3, (100 / reach) * height / 2) + 2;
  let inside = 0, outside = 0;
  for (let y = 0; y < height; y++) for (let x = Math.floor(width * 0.2); x < Math.floor(width * 0.8); x++) {
    const i = (y * width + x) * 4;
    if (Math.abs(data[i] - r) + Math.abs(data[i + 1] - g) + Math.abs(data[i + 2] - b) >= 150) continue;
    if (Math.abs(y - height / 2) <= half) inside++; else outside++;
  }
  return { inside, outside };
}"""


def wait_for_lanes(page: Page, count: int | None = None) -> None:
    """Wait for painted Inspector canvases. A scene can require a count when it knows the mode's plots."""
    page.wait_for_function(
        f"count => {{ const drawn = ({LANES_DRAWN_JS})(); return drawn.length > 0 && (count === null || drawn.length === count) && drawn.every(Boolean); }}",
        arg=count,
        timeout=10_000,
    )


def inspect_keyup(page: Page, results, row, lanes: int | None = None) -> None:
    """Click a results row and wait for the inspector to fill. `results` is the Results region."""
    row.click()
    inspector = page.get_by_role("region", name="Inspector", exact=True)
    expect(inspector.locator(".inspector")).to_be_visible()
    expect(inspector.locator(".lanes")).to_be_visible(timeout=10_000)
    wait_for_lanes(page, lanes)
    page.evaluate("document.fonts.ready.then(() => true)")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def inspector_voice_scene(page: Page, server: DemoServer) -> None:
    """The fixture capture (a quiet voice key-up, then a dead carrier): open key-up 1, the voice."""
    results = record_and_show(page, server, max_s=13)
    rows = results.locator("tbody tr")
    expect(rows).to_have_count(2)
    inspect_keyup(page, results, rows.nth(0))


def inspector_detail_scene(page: Page, server: DemoServer) -> None:
    """Key-up 1's RF lane expanded: the detailed spectrogram in the figure modal, the pointer reading out a point."""
    results = record_and_show(page, server, max_s=13)
    rows = results.locator("tbody tr")
    expect(rows.first).to_be_visible()
    inspect_keyup(page, results, rows.nth(0))
    page.get_by_role("region", name="Inspector", exact=True).get_by_role(
        "button", name="Expand the RF spectrogram"
    ).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.locator(".figure-note")).to_contain_text("FFT", timeout=20_000)
    page.wait_for_function(
        """() => {
          const c = document.querySelector("dialog[open] canvas");
          if (!c || c.width < 4) return false;
          const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
          const seen = new Set();
          for (let i = 0; i < d.length; i += 4) { seen.add(d[i] << 16 | d[i + 1] << 8 | d[i + 2]); if (seen.size > 20) return true; }
          return false;
        }"""
    )
    box = dialog.locator("canvas").bounding_box()
    page.mouse.move(box["x"] + box["width"] * 0.45, box["y"] + box["height"] * 0.5)
    expect(dialog.locator(".figure-readout")).to_contain_text("dBFS")
    page.wait_for_timeout(300)


def waterfall_explorer_scene(page: Page, server: DemoServer) -> None:
    """Key-up 1's RF lane to the Waterfall: the key-up and its gap at +-35 kHz, the pointer on the carrier's edge.
    The phone has no Inspector link: it opens the whole run from the run header and taps the picture."""
    phone = page.viewport_size["width"] <= 700
    results = record_and_show(page, server, max_s=13)
    rows = results.locator("tbody tr")
    expect(rows.first).to_be_visible()
    if phone:
        page.get_by_role("region", name="This run").get_by_role("link", name="Waterfall").click()
    else:
        inspect_keyup(page, results, rows.nth(0))
        page.get_by_role("region", name="Inspector", exact=True).get_by_role("link", name="Waterfall").click()
    canvas = page.locator("canvas.wf-canvas")
    expect(canvas).to_be_visible()
    page.wait_for_function(
        """() => {
          const c = document.querySelector("canvas.wf-canvas");
          if (!c || c.width < 4) return false;
          const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
          const seen = new Set();
          for (let i = 0; i < d.length; i += 4) { seen.add(d[i] << 16 | d[i + 1] << 8 | d[i + 2]); if (seen.size > 20) return true; }
          return false;
        }""",
        timeout=20_000,
    )
    expect(page.locator(".wf-note")).to_contain_text("-point FFT")
    box = canvas.bounding_box()
    readout = page.locator(".wf-readout")
    for fraction in (0.25, 0.32, 0.4, 0.5):
        if phone:
            canvas.tap(position={"x": box["width"] * 0.56, "y": box["height"] * fraction})
            if "dBFS" in readout.inner_text():
                break
            continue
        page.mouse.move(box["x"] + box["width"] * 0.56, box["y"] + box["height"] * fraction)
        if "from key-up" in readout.inner_text():
            break
    page.wait_for_timeout(300)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def inspector_dead_scene(page: Page, server: DemoServer) -> None:
    """The fixture capture: open key-up 2, the dead carrier, whose deviation stays inside the shaded zone."""
    results = record_and_show(page, server, max_s=13)
    rows = results.locator("tbody tr")
    expect(rows).to_have_count(2)
    inspect_keyup(page, results, rows.nth(1))
    expect(page.get_by_role("region", name="Inspector", exact=True).locator(".badge-silent")).to_be_visible()


LIBRARY_RUNS = (
    (13, "Quiet voice, squelch 3", "UV-5R Mini, stock antenna, speaking quietly from about 2 m."),
    (13, "Menu, EXIT, PTT (dead key-up)", "Pressed PTT with no audio, to see how a silent carrier looks."),
    (4, "Antenna out", ""),
)


def library_rows(server: DemoServer) -> list[dict]:
    """Three labelled runs of the fixture capture. Made once per server, however many layouts are shot."""
    for seconds, label, notes in LIBRARY_RUNS:
        if not any(row["label"] == label for row in server.runs()):
            row = server.record_run(seconds, label)
            if notes:
                server.api("PATCH", f"/api/runs/{row['project']}/{row['id']}", {"notes": notes})
    return {row["label"]: row for row in server.runs()}


def dismiss_toast(page: Page) -> None:
    """Close a "Results updated" toast left over from recording the library, so it does not cover the picture."""
    dismiss = page.get_by_role("status").get_by_role("button", name="Dismiss")
    if dismiss.count():
        dismiss.click()
        expect(dismiss).to_have_count(0)


def open_runs_view(page: Page) -> None:
    page.get_by_role("navigation", name="Views").get_by_role("link", name="Runs", exact=True).click()
    expect(page.get_by_role("region", name="Runs", exact=True)).to_be_visible()


def runs_library_scene(page: Page, server: DemoServer) -> None:
    """Three runs in the library, the first with its notes and files opened under it."""
    rows = library_rows(server)
    open_runs_view(page)
    runs = page.get_by_role("region", name="Runs", exact=True)
    phone = page.viewport_size["width"] <= 700
    expect(runs.locator("tr[data-run], article.run-card")).to_have_count(3)
    first = runs.locator(f'[data-run="default/{rows["Quiet voice, squelch 3"]["id"]}"]')
    dismiss_toast(page)
    if not phone:  # a phone card with its notes open is a screen long: the card list is the picture
        first.get_by_label("More for Quiet voice, squelch 3").click()
        first.get_by_role("button", name="Notes and files").click()
        expect(runs.get_by_label("Notes")).to_have_value(LIBRARY_RUNS[0][2])
    expect(runs.locator(".gauge-text")).to_contain_text("used of the")
    page.evaluate("document.fonts.ready.then(() => true)")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def runs_open_scene(page: Page, server: DemoServer) -> None:
    """A past run opened from the library: results on the left, the first key-up in the inspector."""
    rows = library_rows(server)
    open_runs_view(page)
    runs = page.get_by_role("region", name="Runs", exact=True)
    runs.locator(f'[data-run="default/{rows["Quiet voice, squelch 3"]["id"]}"]').get_by_role(
        "link", name="Quiet voice, squelch 3"
    ).click()
    expect(page.get_by_text("not live")).to_be_visible()
    results = page.get_by_role("region", name="Results", exact=True)
    expect(results.locator("tbody tr")).to_have_count(2)
    dismiss_toast(page)
    inspect_keyup(page, results, results.locator("tbody tr").nth(0))


def copy_ref_scene(page: Page, server: DemoServer) -> None:
    """The Inspector header with Copy unique reference, then the box that opens where the browser will not copy."""
    rows = library_rows(server)
    open_runs_view(page)
    runs = page.get_by_role("region", name="Runs", exact=True)
    runs.locator(f'[data-run="default/{rows["Quiet voice, squelch 3"]["id"]}"]').get_by_role(
        "link", name="Quiet voice, squelch 3"
    ).click()
    results = page.get_by_role("region", name="Results", exact=True)
    expect(results.locator("tbody tr")).to_have_count(2)
    dismiss_toast(page)
    inspect_keyup(page, results, results.locator("tbody tr").nth(0))
    # No secure clipboard and no copy command, as on plain http over the LAN.
    page.evaluate(
        "Object.defineProperty(window, 'isSecureContext', { value: false }); document.execCommand = () => false;"
    )
    inspector = page.get_by_role("region", name="Inspector", exact=True)
    inspector.get_by_role("button", name=re.compile(r"^Copy (unique )?reference$")).click()
    expect(page.get_by_role("dialog", name="Copy this reference")).to_be_visible()
    page.evaluate("document.fonts.ready.then(() => true)")


def compare_address(a: dict, a_n: int, b: dict, b_n: int) -> str:
    """The Compare address for key-up `a_n` of library row `a` against key-up `b_n` of row `b`."""
    ref = lambda row, n: f"{row['project']}/{row['id']}/{row['current_rev']}/{n}"
    return f"#/compare?a={ref(a, a_n)}&b={ref(b, b_n)}"


# Per Compare pane: how many lane canvases it has, and whether each trace lane holds trace-coloured pixels.
COMPARE_LANES_JS = """() => [...document.querySelectorAll(".compare-pane")].map((pane) => {
  const canvases = [...pane.querySelectorAll(".lanes canvas")];
  const probe = document.createElement("canvas").getContext("2d");
  const traces = canvases.filter((canvas) => /lane-(deviation|snr)/.test(canvas.closest(".lane").className)).map((canvas) => {
    probe.fillStyle = getComputedStyle(canvas).getPropertyValue("--accent").trim();
    probe.fillRect(0, 0, 1, 1);
    const [r, g, b] = probe.getImageData(0, 0, 1, 1).data;
    const data = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
    let hits = 0;
    for (let i = 0; i < data.length; i += 4) if (Math.abs(data[i] - r) + Math.abs(data[i + 1] - g) + Math.abs(data[i + 2] - b) < 150) hits++;
    return hits > 20;
  });
  return { canvases: canvases.length, traces };
})"""


def wait_for_compare(page: Page, sides: int = 2) -> None:
    """Wait until every chosen side has its five lane canvases and its trace lanes show a trace."""
    page.wait_for_function(
        f"count => {{ const panes = ({COMPARE_LANES_JS})(); return panes.filter((p) => p.canvases === 5 && p.traces.every(Boolean)).length === count; }}",
        arg=sides,
        timeout=15_000,
    )


def compare_scene(page: Page, server: DemoServer) -> None:
    """The quiet voice (key-up 1 of one run) against the dead carrier (key-up 2 of another) on shared scales."""
    rows = library_rows(server)
    page.evaluate(
        "hash => { location.hash = hash; }",
        compare_address(rows["Quiet voice, squelch 3"], 1, rows["Menu, EXIT, PTT (dead key-up)"], 2),
    )
    expect(page.get_by_role("region", name="Numbers")).to_be_visible()
    expect(
        page.get_by_role("region", name="Numbers").locator("tr[data-metric=snr_db] .cell-delta")
    ).not_to_contain_text("—")
    wait_for_compare(page)
    dismiss_toast(page)
    page.evaluate("document.fonts.ready.then(() => true)")
    page.wait_for_timeout(300)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def reset_run(server: DemoServer) -> None:
    """Leave no run going, so each layout's scene starts its own."""
    run = server.api("GET", "/api/runs/current")
    if run and run["state"] == "recording":
        server.stop_run()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            run = server.api("GET", "/api/runs/current")
            if run["state"] != "recording":
                break
            time.sleep(0.1)


def start_timeline(page: Page, timeline: str | None = None) -> None:
    """Start a project's guided run from the Ready card: pick `timeline` when the card offers a choice, then press
    Start guided run. A new run's results may fill the page, so New run is pressed first when it is there."""
    new_run = page.get_by_role("button", name="New run", exact=True)
    if new_run.is_visible():
        new_run.click()
    ready = page.get_by_role("region", name="Guided run", exact=True)
    expect(ready).to_be_visible(timeout=10_000)
    if timeline is not None:
        choice = ready.get_by_label("Timeline")
        if choice.count():
            choice.select_option(timeline)
    dismiss_toast(page)
    ready.get_by_role("button", name="Start guided run", exact=True).click()


def start_demo_timeline(
    page: Page, server: DemoServer, timeline: str = "demo", first: str = "Radio A is the transmitter"
):
    """Choose the demo project, then Start one of its timelines from the page. Returns the step card."""
    reset_run(server)
    server.api("POST", "/api/projects/current", {"id": "demo"})
    start_timeline(page, timeline)
    card = page.get_by_role("region", name="Run steps")
    expect(card.get_by_text(first)).to_be_visible(timeout=10_000)
    return card


def start_actions_timeline(page: Page, server: DemoServer, radio: str):
    """The demo project's `demo-actions` timeline with `radio` chosen: its check runs by itself, then the send waits."""
    card = start_demo_timeline(page, server, "demo-actions", "Which radio is on the bench?")
    card.get_by_role("button", name=radio, exact=True).click()
    return card


def show_card(page: Page, button) -> None:
    """Leave the page where the owner would be looking: at the top on a desktop, and on a phone scrolled just far
    enough that the card's own button (not the dock) is in view."""
    page.evaluate("window.scrollTo(0, 0)")
    if page.viewport_size["width"] <= 700:
        button.evaluate("node => node.scrollIntoView({ block: 'center' })")


def action_confirm_scene(page: Page, server: DemoServer) -> None:
    """The pretend send waiting for Go: the argv with its filled parts lit, where it runs, the question and Go."""
    card = start_actions_timeline(page, server, "A")
    expect(card.get_by_text("Ready to start the pretend send?")).to_be_visible(timeout=10_000)
    expect(card.get_by_role("button", name="Go", exact=True)).to_be_enabled()
    expect(card.get_by_label("Command that will run")).to_contain_text("fake_send.py")
    expect(card.get_by_role("button", name="Stop action…")).to_have_count(0)
    dismiss_toast(page)
    show_card(page, card.get_by_role("button", name="Go", exact=True))
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def action_running_scene(page: Page, server: DemoServer) -> None:
    """The pretend send about 6 s in: the clock counting up, the cue tick passed, the output and Stop action."""
    card = start_actions_timeline(page, server, "A")
    card.get_by_role("button", name="Go", exact=True).click()
    expect(card.get_by_role("log", name="Command output")).to_contain_text("over 1/3", timeout=10_000)
    page.wait_for_timeout(5500)  # past the cue at 5 s
    if page.viewport_size["width"] > 700:  # a phone drops Skip and Redo while the command runs
        expect(card.get_by_role("button", name="Skip", exact=True)).to_be_disabled()
        expect(card.get_by_role("button", name="Redo", exact=True)).to_be_disabled()
    else:
        expect(card.get_by_role("button", name="Skip", exact=True)).to_have_count(0)
    expect(card.get_by_role("button", name="Stop action…")).to_be_enabled()
    dismiss_toast(page)
    show_card(page, card.get_by_role("button", name="Stop action…"))
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def check_failed_scene(page: Page, server: DemoServer) -> None:
    """Radio B is not paired: the check is red with what it printed, and offers Override, Redo, Skip and Abort."""
    card = start_actions_timeline(page, server, "B")
    expect(card.get_by_text("exit 1")).to_be_visible(timeout=10_000)
    expect(card.get_by_role("log", name="Check output")).to_contain_text("not paired")
    expect(card.get_by_role("button", name="Override…")).to_be_enabled()
    dismiss_toast(page)
    show_card(page, card.get_by_role("button", name="Override…"))
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def results_action_run(page: Page, server: DemoServer, radio: str):
    """The demo project's `demo-results` timeline with `radio` chosen: its action runs by itself (radio A writes a
    results file, radio B exits 0 without one), the run ends and the results are shown. Returns the Run analysers
    region of the Results panel."""
    phone = page.viewport_size["width"] <= 700
    card = start_demo_timeline(page, server, "demo-results", "Which radio is on the bench?")
    card.get_by_role("button", name=radio, exact=True).click()
    toast = page.get_by_role("status").filter(has_text="Results updated")
    expect(toast).to_be_visible(timeout=60_000)
    toast.get_by_role("button", name="Show").click()
    if phone:
        page.get_by_role("navigation", name="Views").get_by_role("link", name="Results", exact=True).click()
    results = page.get_by_role("region", name="Results", exact=True)
    cards = results.get_by_label("Run analysers")
    expect(cards.locator('[data-analyser="demo_chain"]')).to_be_visible(timeout=30_000)
    # The action step asks for a mid-run revision and the run's end for the final one: show the final one.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and results.get_by_text("provisional", exact=True).count():
        later = page.get_by_role("status").filter(has_text="Results updated")
        if later.count():
            later.get_by_role("button", name="Show").click()
        page.wait_for_timeout(300)
    expect(results.get_by_text("provisional", exact=True)).to_have_count(0)
    return cards


def show_action_card(page: Page, cards) -> None:
    dismiss_toast(page)
    if page.viewport_size["width"] <= 700:  # the status band is fixed above the page: leave the card's head clear of it
        page.evaluate(
            """node => window.scrollTo(0, Math.min(
                document.documentElement.scrollHeight - innerHeight,
                Math.max(0, scrollY + node.getBoundingClientRect().top - 130)))""",
            cards.element_handle(),
        )
    else:
        cards.evaluate("node => node.scrollIntoView({ block: 'start' })")
    page.evaluate("document.fonts.ready.then(() => true)")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def action_card_scene(page: Page, server: DemoServer) -> None:
    """Radio A: the tool's results as a card badged "action": the command that ran and its exit code, three checks
    with their verdicts, the values, the response plot, the picture and a CSV to download."""
    cards = results_action_run(page, server, "A")
    card = cards.locator('[data-analyser="demo_chain"]')
    expect(card.locator(".badge-action")).to_have_text("action")
    expect(card.get_by_label("Command that ran")).to_contain_text("fake_results.py")
    expect(card.locator('[data-check="delay"] .verdict-warn')).to_be_visible()
    expect(card.locator('[data-series="H(f)"] canvas')).to_be_visible()
    expect(card.get_by_role("link", name="demo_chain/response.csv")).to_be_visible()
    expect(card.get_by_role("button", name="Re-run")).to_have_count(0)
    img = card.get_by_alt_text("demo_chain/response.png")
    expect(img).to_be_visible()
    assert img.evaluate("node => node.complete && node.naturalWidth > 0"), "the picture did not load"
    show_action_card(page, cards)


def action_card_error_scene(page: Page, server: DemoServer) -> None:
    """Radio B: the tool exits 0 and writes no file, so the card says so, with the command's last output lines."""
    cards = results_action_run(page, server, "B")
    card = cards.locator('[data-analyser="demo_chain"]')
    expect(card).to_have_attribute("data-status", "error")
    expect(card.get_by_role("alert")).to_contain_text("wrote no results file at results/demo_chain.json")
    expect(card).to_contain_text("radio B has no pull to read")
    expect(card.get_by_label("Command that ran")).to_contain_text("fake_results.py")
    show_action_card(page, cards)


def step_prompt_scene(page: Page, server: DemoServer) -> None:
    """The demo timeline at its voice prompt: the step count, the large text, the hint, Next, Skip, Redo and Abort,
    with the tags set so far."""
    card = start_demo_timeline(page, server)
    card.get_by_role("button", name="Next", exact=True).click()
    expect(card.get_by_text("Key up on voice", exact=True)).to_be_visible(timeout=10_000)
    dismiss_toast(page)
    band = page.get_by_role("region", name="Recording status")
    expect(band.get_by_text("REC", exact=True)).to_be_visible(timeout=10_000)  # samples are being kept
    expect(card.get_by_text("Step 3 of 7")).to_be_visible()
    expect(card.get_by_label("Tags in force")).to_contain_text("radio: A")
    expect(card.get_by_label("Tags in force")).to_contain_text("kind: voice")
    for name in ("Next", "Skip", "Redo", "Abort"):
        expect(card.get_by_role("button", name=name, exact=True)).to_be_enabled()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def assert_above_fold(page: Page) -> None:
    """On the desktop, everything the owner presses (the card's buttons) and the up-next list sit inside the window,
    beside the Live column, with no page scroll needed. On a phone the dock and its buttons are in view instead."""
    page.evaluate("window.scrollTo(0, 0)")  # a click may have scrolled the page; the owner starts from the top
    boxes = page.evaluate(
        """() => [...document.querySelectorAll('.rstep-panel button, .rstep-panel input, .up-next, .rstep-dock')]
            .filter((node) => node.getClientRects().length)
            .filter((node) => !node.closest('.scr-rows'))
            .map((node) => [String(node.className || node.tagName), node.getBoundingClientRect().bottom])"""
    )
    assert boxes, "the run column has nothing to press"
    height = page.viewport_size["height"]
    if page.viewport_size["width"] > 700:
        below = [name for name, bottom in boxes if bottom > height]
        # The rows sit in a scroll box of fixed height, so only its top edge is held to the fold: the first rows show.
        tops = page.evaluate(
            "() => [...document.querySelectorAll('.scr-rows')].map((n) => n.getBoundingClientRect().top)"
        )
        below += [f"scr-rows top {top:.0f}" for top in tops if top > height - 60]
    else:  # the card scrolls on a phone; the dock is what must be in view
        below = [name for name, bottom in boxes if "rstep-dock" in name and bottom > height]
    assert not below, f"below the fold at {page.viewport_size}: {below}"
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def walk_demo(page: Page, server: DemoServer, to: str):
    """Start the demo timeline from the page and walk it to the step whose text is `to`. Returns the step card."""
    card = start_demo_timeline(page, server)

    def press(name: str, then: str) -> None:
        card.get_by_role("button", name=name, exact=True).click()
        expect(card.get_by_text(then, exact=True)).to_be_visible(timeout=10_000)

    press("Next", "Key up on voice")
    if to == "Key up on voice":
        return card
    press("Next", "Let the receiver settle")
    card.get_by_role("button", name="Start", exact=True).click()
    if to == "Let the receiver settle":
        page.wait_for_timeout(2000)  # mid-countdown
        return card
    expect(card.get_by_role("button", name="Next", exact=True)).to_be_enabled(timeout=10_000)
    press("Next", "Which radio listened?")
    if to == "What did Radio B show?":
        press("B", to)
    return card


def run_prompt_scene(page: Page, server: DemoServer) -> None:
    """The demo timeline at its voice prompt, a key-up heard: the tags bar, the large step, the heard tick, Next, Skip,
    Redo and Abort, up next and the rail, all above the fold."""
    card = walk_demo(page, server, "Key up on voice")
    expect(card.get_by_text("heard", exact=False)).to_be_visible(timeout=10_000)
    dismiss_toast(page)
    assert_above_fold(page)


def run_timer_scene(page: Page, server: DemoServer) -> None:
    """The demo timeline's timer part-way through its countdown: the clock, its bar and Next waiting for zero."""
    card = walk_demo(page, server, "Let the receiver settle")
    dismiss_toast(page)
    expect(card.get_by_role("button", name="Next", exact=True)).to_be_disabled()
    assert_above_fold(page)


def run_choose_scene(page: Page, server: DemoServer) -> None:
    """The demo timeline at "Which radio listened?": one large button per value."""
    card = walk_demo(page, server, "Which radio listened?")
    dismiss_toast(page)
    expect(card.get_by_role("button", name="B", exact=True)).to_be_enabled()
    assert_above_fold(page)


def run_input_scene(page: Page, server: DemoServer) -> None:
    """The demo timeline at its typed answer, bound to the latest key-up, with a choice and an optional text."""
    card = walk_demo(page, server, "What did Radio B show?")
    dismiss_toast(page)
    expect(card.get_by_text("For key-up", exact=False)).to_be_visible(timeout=10_000)
    card.get_by_role("radio", name="Good", exact=True).click()
    assert_above_fold(page)


def run_rail_groups_scene(page: Page, server: DemoServer) -> None:
    """The UV-5R project's Bench 2 timeline a few steps in: its groups fold into one rail row each, with counts."""
    reset_run(server)
    server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
    start_timeline(page, "bench2")
    card = page.get_by_role("region", name="Run steps")
    for _ in range(4):  # the two set-tags prompts, then the first two voice prompts
        card.get_by_role("button", name="Next", exact=True).click()
        page.wait_for_timeout(500)
    dismiss_toast(page)
    assert_above_fold(page)


def step_aborted_scene(page: Page, server: DemoServer) -> None:
    """The demo timeline aborted with a reason after some recording: the reason, and Analyse offered."""
    card = start_demo_timeline(page, server)
    card.get_by_role("button", name="Next", exact=True).click()
    expect(card.get_by_text("Key up on voice", exact=True)).to_be_visible(timeout=10_000)
    page.wait_for_timeout(2500)  # a few seconds of samples, so there is something to analyse
    dismiss_toast(page)
    card.get_by_role("button", name="Abort", exact=True).click()
    card.get_by_label("Why are you stopping?").fill("Radio B fell off the bench")
    card.get_by_role("button", name="Abort run", exact=True).click()
    expect(card.get_by_text("Run aborted", exact=True)).to_be_visible(timeout=10_000)
    expect(card.get_by_text("Reason: Radio B fell off the bench")).to_be_visible()
    expect(card.get_by_role("button", name="Analyse", exact=True)).to_be_visible(timeout=15_000)
    page.wait_for_timeout(1500)
    dismiss_toast(page)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def inspector_fsk_scene(page: Page, server: DemoServer) -> None:
    """The default demo source: open the FSK key-up and read its decode."""
    results = record_and_show(page, server, 12)
    inspect_keyup(page, results, results.locator("tbody tr").filter(has=page.locator("td.decode-ok")).first)
    expect(page.get_by_role("region", name="Decode")).to_contain_text("MM9PDY TEST")


def inspector_fm_scene(page: Page, server: DemoServer) -> None:
    """The default demo source: open the voice key-up and its fm card (deviation, tone, audio)."""
    results = record_and_show(page, server, 12)
    expect(results.locator("tbody tr").first.locator("td.decode")).to_contain_text("FM tone")
    inspect_keyup(page, results, results.locator("tbody tr").first)
    card = page.locator('.acard[data-analyser="fm"]')
    card.locator("summary").click()
    expect(card).to_contain_text("peak_dev_hz")
    card.scroll_into_view_if_needed()


def sample_analog_iq(mode: str) -> np.ndarray:
    """A generated key-up with padding, for the replay scenes."""
    from workbench.sdk import synthetic

    if mode == "am":
        return synthetic.am_voice(1.8, pad=0.65, depth=1.25, amp=38, offset_hz=85, seed=21)
    return synthetic.ssb_voice(1.8, pad=0.65, sideband="lsb", pauses=False, residual_carrier_dbc=-26, seed=22)


def inspector_analog_scene(page: Page, server: DemoServer, mode: str) -> None:
    results = record_and_show(page, server, 3.5)
    row = results.locator("tbody tr").first
    expect(row).to_be_visible(timeout=10_000)
    row.click()
    card = page.locator(f".inspector .acard[data-analyser={mode}]")
    card.locator("summary").click()
    expect(card.get_by_role("group", name="Demodulated audio")).to_be_visible()
    expect(card.locator(".acard-plot canvas")).to_have_count(2)
    cards_drawn(page)
    card.evaluate("element => element.scrollIntoView({ block: 'start' })")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def inspector_am_scene(page: Page, server: DemoServer) -> None:
    inspector_analog_scene(page, server, "am")


def inspector_ssb_scene(page: Page, server: DemoServer) -> None:
    inspector_analog_scene(page, server, "ssb")


def inspector_text_scene(page: Page, server: DemoServer) -> None:
    """Decode the real 5RM BAR fixture through Analyse as."""
    results = record_and_show(page, server, max_s=3)
    inspect_keyup(page, results, results.locator("tbody tr").first)
    page.get_by_label("Analyse as", exact=True).select_option("text5rm")
    page.locator(".choice-bar").get_by_role("button", name="Re-analyse").click()
    toast = page.get_by_role("status").filter(has_text="Results updated")
    expect(toast).to_be_visible(timeout=60_000)
    toast.get_by_role("button", name="Show").click()
    card = page.locator('[data-analyser="text5rm"]')
    expect(card).to_be_visible(timeout=10_000)
    expect(card).to_contain_text("BAR")
    card.evaluate("element => element.scrollIntoView({ block: 'start' })")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def inspector_dtmf_scene(page: Page, server: DemoServer) -> None:
    """Decode the cleared DTMF clip carried by synthetic FM IQ."""
    results = record_and_show(page, server, max_s=3)
    inspect_keyup(page, results, results.locator("tbody tr").first)
    page.get_by_label("Analyse as", exact=True).select_option("dtmf")
    page.locator(".choice-bar").get_by_role("button", name="Re-analyse").click()
    toast = page.get_by_role("status").filter(has_text="Results updated")
    expect(toast).to_be_visible(timeout=60_000)
    toast.get_by_role("button", name="Show").click()
    card = page.locator('[data-analyser="dtmf"]')
    expect(card).to_contain_text("D661D", timeout=10_000)
    card.locator("details summary").click()
    card.evaluate("element => element.scrollIntoView({ block: 'start' })")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def dtmf_iq() -> np.ndarray:
    """Put the cleared discriminator WAV on a synthetic FM carrier."""
    import gzip
    import io
    import wave

    from workbench.sdk import synthetic

    fixture = _ROOT / "tests/fixtures/audio/dtmf-k01.wav.gz"
    with wave.open(io.BytesIO(gzip.decompress(fixture.read_bytes())), "rb") as wav:
        assert wav.getframerate() == 48_000
        audio = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2") * (5000 / 30000)
    pad = np.zeros(120_000)
    freq = np.r_[pad, np.repeat(audio, 5), pad]
    on = np.r_[np.zeros(len(pad), bool), np.ones(len(audio) * 5, bool), np.zeros(len(pad), bool)]
    return synthetic._fm_iq(freq, on, 50_000, 40, np.random.default_rng(4), 240_000)


def inspector_lora_scene(page: Page, server: DemoServer) -> None:
    """Two synthetic LoRa frames in one key-up."""
    results = record_and_show(page, server, 3)
    row = results.locator("tbody tr").first
    expect(row.locator("td.decode")).to_contain_text("LoRa SF8 · 62.5 kHz · CRC ok · 2 frames")
    inspect_keyup(page, results, row, lanes=5)
    card = page.locator('[data-analyser="lora"]')
    expect(card).to_be_visible()
    expect(card).to_have_js_property("open", True)  # LoRa decoded this key-up, so its card starts open
    expect(card.locator(".acard-table tbody tr")).to_have_count(2)
    card.evaluate("element => element.scrollIntoView({ block: 'start' })")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def inspector_mesh_scene(page: Page, server: DemoServer, mode: str, decode: str, messages: tuple[str, str]) -> None:
    results = record_and_show(page, server, 3)
    row = results.locator("tbody tr").first
    expect(row.locator("td.decode")).to_have_text(decode)
    inspect_keyup(page, results, row, lanes=5)
    card = page.locator(f'[data-analyser="{mode}"]')
    expect(card).to_be_visible()
    # The card that decoded the key-up starts open; the others stay folded.
    expect(card).to_have_js_property("open", True)
    expect(page.locator('[data-analyser="lora"]')).to_have_js_property("open", False)
    rows = card.locator(".acard-table tbody tr")
    expect(rows).to_have_count(2)
    for index, message in enumerate(messages):
        expect(rows.nth(index)).to_contain_text(message)
    card.evaluate("element => element.scrollIntoView({ block: 'start' })")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def inspector_meshtastic_scene(page: Page, server: DemoServer) -> None:
    inspector_mesh_scene(
        page, server, "meshtastic", "Meshtastic · !1a83cf89 → all · TEXT", ("hello from the bench", "Bench node")
    )


def inspector_meshcore_scene(page: Page, server: DemoServer) -> None:
    inspector_mesh_scene(
        page, server, "meshcore", "MeshCore · ADVERT · MM9PDY rpt", ("signature ok", "unverified sender")
    )


def inspector_p25_scene(page: Page, server: DemoServer) -> None:
    """A synthetic P25 group call with a stand-in P25 voice decoder set: the P25 card's call, frames, eye and BER lines,
    and the Decoded voice row naming IMBE."""
    results = record_and_show(page, server, 3)
    rows = results.locator("tbody tr")
    expect(rows.first).to_be_visible(timeout=10_000)
    expect(rows.first.locator("td.decode")).to_contain_text("P25")
    inspect_keyup(page, results, rows.first)
    card = page.get_by_role("region", name="P25", exact=True)
    expect(card.locator("[data-block=p25]")).to_contain_text("group call TG 1001 from 1234567", timeout=15_000)
    expect(card.locator(".eye-voice-line")).to_contain_text("IMBE")
    card.evaluate("element => element.scrollIntoView({ block: 'start' })")
    page.wait_for_timeout(200)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def inspector_nxdn_scene(page: Page, server: DemoServer) -> None:
    """A synthetic half-rate NXDN96 group call with a stand-in voice decoder: the NXDN card's call, frames, eye and BER
    lines, and the Decoded voice row naming AMBE+2."""
    results = record_and_show(page, server, 3)
    rows = results.locator("tbody tr")
    expect(rows.first).to_be_visible(timeout=10_000)
    expect(rows.first.locator("td.decode")).to_contain_text("NXDN96")
    inspect_keyup(page, results, rows.first)
    card = page.get_by_role("region", name="NXDN", exact=True)
    expect(card.locator("[data-block=nxdn]")).to_contain_text("NXDN96 · RAN 1", timeout=15_000)
    expect(card.locator("[data-block=nxdn]")).to_contain_text("group call to group 100 from 1234", timeout=15_000)
    expect(card.locator(".eye-voice-line")).to_contain_text("AMBE+2")
    card.evaluate("element => element.scrollIntoView({ block: 'start' })")
    page.wait_for_timeout(200)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def inspector_ysf_scene(page: Page, server: DemoServer) -> None:
    """A synthetic Fusion V/D 2 call, with a checked header, six communication frames and a terminator."""
    results = record_and_show(page, server, max_s=2)
    row = results.locator("tbody tr").first
    expect(row.locator("td.decode")).to_contain_text("YSF · V/D 2 · DG-ID 23", timeout=15_000)
    inspect_keyup(page, results, row)
    card = page.get_by_role("region", name="YSF", exact=True)
    expect(card).to_contain_text("from MM9PDY", timeout=15_000)
    expect(card).to_contain_text("Frames 8 of 8")
    expect(card.locator(".eye-view canvas")).to_have_count(2)
    card.locator(".acard-compact summary").first.click()
    card.locator(".ysf-log > summary").click()
    expect(card.locator(".ysf-log details")).to_have_count(8)
    card.locator(".ysf-log details summary").first.click()
    expect(card.locator(".ysf-log")).to_contain_text("d471c9634d")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    card.locator(".acard-compact summary").first.click()
    card.evaluate("element => element.scrollIntoView({ block: 'start' })")


def inspector_dpmr_scene(page: Page, server: DemoServer) -> None:
    """A real dPMR446 key-up from a Baofeng DM-1701 (plain RRC shaping) with a stand-in voice decoder: the dPMR card's
    colour code and IDs, the frames, the eye, the standard filter's errors beside plain RRC's and the Decoded voice row."""
    results = record_and_show(page, server, 4)
    rows = results.locator("tbody tr")
    expect(rows.first).to_be_visible(timeout=10_000)
    expect(rows.first.locator("td.decode")).to_contain_text("dPMR · CC 1")
    inspect_keyup(page, results, rows.first)
    card = page.get_by_role("region", name="dPMR", exact=True)
    block = card.locator("[data-block=dpmr]")
    expect(block).to_contain_text("colour code 1 (577577, group A)", timeout=15_000)
    expect(block).to_contain_text("to Common ID 1 (0x01FFFF) from Common ID 1 (0x01FFFF)")
    expect(block).to_contain_text("Signalling errors 0.55 % through the standard filter, 0.00 % through plain RRC")
    expect(card.locator(".eye-voice-line")).to_contain_text("AMBE+2")
    card.evaluate("element => element.scrollIntoView({ block: 'start' })")
    page.wait_for_timeout(200)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def open_dmr_transmissions(page: Page, server: DemoServer) -> dict:
    server.api("POST", "/api/projects/current", {"id": "dmr-transmissions"})
    results = record_and_show(page, server, 4.3)
    rows = results.locator("tbody tr")
    expect(rows).to_have_count(1)
    inspect_keyup(page, results, rows.first)
    run = server.api("GET", "/api/runs/current")
    rev = run["analysis"]["current_rev"]
    voice_map = server.api("GET", f"/api/runs/current/revs/{rev}/keyups/1")["results"]["dmr"]["voice_map"]
    first, middle, last = voice_map["transmissions"]
    assert first["reason"] is None and last["reason"] is None
    assert middle["reason"] == "No DMR burst sync was confirmed."
    panel = page.get_by_role("region", name="Inspector", exact=True)
    expect(panel.get_by_role("group", name="Audio player").locator("audio")).to_have_attribute(
        "src", re.compile(rf"/revs/{rev}/voice/1\.wav\?analyser=dmr&timeline=1$")
    )
    expect(panel.get_by_role("img", name=re.compile("Over 2. No DMR burst sync"))).to_be_visible()
    return voice_map


def inspector_dmr_transmissions_scene(page: Page, server: DemoServer) -> None:
    """Two playable DMR overs with an unconfirmed DMR candidate between them."""
    voice_map = open_dmr_transmissions(page, server)
    first = voice_map["transmissions"][0]
    run = max(
        (run for run in first["runs"] if run["state"] == "decoded"),
        key=lambda run: run["t1_s"] - run["t0_s"],
    )
    lane = page.get_by_label("Audio lane", exact=True)
    lane.evaluate("element => element.scrollIntoView({ block: 'center' })")
    at = (run["t0_s"] + run["t1_s"]) / 2
    origin = voice_map["analysed_t0_s"]
    length = voice_map["analysed_t1_s"] - origin
    lane.click(position={"x": lane.bounding_box()["width"] * (at - origin + 0.2) / (length + 0.4), "y": 12})
    expect(page.get_by_label("Cursor spectrum", exact=True)).to_be_visible()
    target = ".listen" if page.viewport_size["width"] <= 700 else ".inspector"
    page.locator(target).evaluate("element => element.scrollIntoView({ block: 'start' })")


def inspector_expect_scene(page: Page, server: DemoServer) -> None:
    """An unframed burst measured as NXDN: show its warning and diagnostic values."""
    server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
    results = record_and_show(page, server, 3.5)
    row = results.locator("tbody tr").first
    expect(row.locator("td.decode")).to_contain_text("NXDN · no frame sync")
    inspect_keyup(page, results, row)
    card = page.get_by_role("region", name="NXDN", exact=True)
    expect(card.locator(".acard-status.badge-warn")).to_have_text("no frame sync")
    expect(card.locator(".acard-values")).to_be_visible()
    card.evaluate("element => element.scrollIntoView({ block: 'start' })")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


# For each canvas of the open eye card that is on screen: whether real data has been drawn on it. Eyes sit on the
# deep-navy floor, so a drawn one has many distinct colours in its middle third; the histogram and H(f) sit on the
# card, so a drawn one has marks (non-transparent pixels) beyond its frame.
EYES_DRAWN_JS = """(analyser = "m17") => [...document.querySelectorAll(`.inspector .eye-panel[data-analyser="${analyser}"] canvas`)].filter((canvas) => canvas.offsetParent !== null).map((canvas) => {
  const { width, height } = canvas;
  if (width < 4 || height < 4) return false;
  const data = canvas.getContext("2d").getImageData(0, 0, width, height).data;
  const colours = new Set();
  const eye = !!canvas.closest(".eye-view");
  const x0 = eye ? Math.floor(width / 3) : 0, x1 = eye ? Math.floor(width * 2 / 3) : width;
  for (let y = 0; y < height; y++) for (let x = x0; x < x1; x++) {
    const i = (y * width + x) * 4;
    if (data[i + 3] > 0) colours.add(data[i] << 16 | data[i + 1] << 8 | data[i + 2]);
  }
  return colours.size > (eye ? 40 : 6);
})"""


def wait_for_eyes(page: Page, count: int, analyser: str = "m17") -> None:
    """Wait until the eye card shows `count` canvases and each has been drawn."""
    page.wait_for_function(
        f"([count, analyser]) => {{ const drawn = ({EYES_DRAWN_JS})(analyser); return drawn.length === count && drawn.every(Boolean); }}",
        arg=[count, analyser],
        timeout=10_000,
    )


def take3_iq(path: Path, *, lossy: bool = False, closed: bool = False) -> Path:
    """Write the synthetic D890 take-3 (0.5 s noise, an M17 burst, 0.5 s noise, one second of preamble, then 1.5 s more noise) as
    a u8 IQ file at `path` and return it. The demo recorder loops it: record about 5.2 s, one pass and no more.
    `closed` sends both tables through a radio audio path that high-passes at 600 Hz (and low-passes at 3 kHz): the
    eye closes, as on the real D890 take 3."""
    from scipy import signal

    from workbench.sdk import synthetic

    tables = np.load(_ROOT / "tests" / "fixtures" / "m17" / "lab-burst.npz")
    burst, preamble = tables["burst"] / 16384, tables["preamble"] / 16384
    if closed:
        low, high = signal.butter(2, 3000, fs=8000), signal.butter(1, 600, "high", fs=8000)
        burst, preamble = (signal.lfilter(*high, signal.lfilter(*low, table)) for table in (burst, preamble))
    iq = synthetic.m17_lab_capture(burst, preamble, path="lossy" if lossy else "ideal")
    # 1.5 s more noise at the end (the first half second again, three times): the recorder loops the file, so a
    # recording a little over one pass must end in quiet, not in the start of a second burst.
    np.concatenate([iq, np.tile(iq[:240_000], 3)]).tofile(path)
    return path


def open_eye_keyup(
    page: Page,
    server: DemoServer,
    index: int,
    *,
    seconds: float = 5.2,
    canvases: int,
    analyser: str = "m17",
    cap: float | None = None,
) -> Locator:
    """Record, show the results, open row `index` and wait for the eye card with `canvases` drawn canvases."""
    results = record_and_show(page, server, seconds, cap=cap)
    rows = results.locator("tbody tr")
    expect(rows.first).to_be_visible(timeout=10_000)
    inspect_keyup(page, results, rows.nth(index))
    card = page.locator(f".inspector .eye-panel[data-analyser={analyser}]")
    card.scroll_into_view_if_needed()
    expect(card).to_be_visible(timeout=10_000)
    wait_for_eyes(page, canvases, analyser)
    dismiss_toast(page)
    card.evaluate("element => element.scrollIntoView({ block: 'start' })")
    page.evaluate("document.fonts.ready.then(() => true)")
    page.wait_for_timeout(300)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    return card


def eye_take3_scene(page: Page, server: DemoServer) -> None:
    """The synthetic take-3: key-up 1 is the ideal M17 burst. Three open eyes, ±2402 / ±803, MM9PDY → @ALL."""
    open_eye_keyup(page, server, 0, canvases=5 if page.viewport_size["width"] > 700 else 3, cap=TAKE3_RECORD_CAP)
    expect(page.get_by_role("region", name="M17", exact=True)).to_contain_text("MM9PDY → @ALL")


def eye_closed_scene(page: Page, server: DemoServer) -> None:
    """The same capture through a high-passing audio path: the eye is shut, the card says so and greys H(f)."""
    card = open_eye_keyup(
        page, server, 0, canvases=5 if page.viewport_size["width"] > 700 else 3, analyser="fsk4", cap=TAKE3_RECORD_CAP
    )
    expect(card).to_contain_text("The eye is too closed to trust the symbol decisions")
    expect(card).to_contain_text("not a measurement")


def eye_preamble_scene(page: Page, server: DemoServer) -> None:
    """The same capture, key-up 2: the preamble alone, with the T5 reading rule."""
    open_eye_keyup(page, server, 1, canvases=1, analyser="fsk4", cap=TAKE3_RECORD_CAP)
    expect(page.get_by_role("region", name="Eye diagram")).to_contain_text("RMS or Matched")


def nxdn48_iq(path: Path, *, weak: bool = True) -> Path:
    """A 2400 Bd 4FSK capture as a u8 IQ file at `path`: the owner's weak NXDN48 key-up (`weak`, a real capture of a
    D890) or a clean synthetic one (alpha 0.2, nominal +-1050 / +-350 Hz)."""
    from workbench.sdk import synthetic

    if weak:
        import gzip

        fixture = _ROOT / "tests" / "fixtures" / "iq" / "nxdn48-d890-short.u8.gz"
        data = np.frombuffer(gzip.decompress(fixture.read_bytes()), np.uint8)
        data = np.concatenate(
            [data, data[: 2 * 120_000]]
        )  # the cut ends inside the over: 0.5 s of its quiet start closes it
        # The capture was tuned 60 kHz off, the demo recorder 50 kHz: move it down 10 kHz.
        iq = data[0::2].astype(np.float32) - 127.5 + 1j * (data[1::2].astype(np.float32) - 127.5)
        iq *= np.exp(-2j * np.pi * 10_000 / 240_000 * np.arange(len(iq))).astype(np.complex64)
        synthetic.to_u8(iq).tofile(path)
        return path
    synthetic.fsk4_burst(2.0, 0.5, baud=2400.0, alpha=0.2, outer_hz=1050.0, seed=11).tofile(path)
    return path


def eye_2400_scene(page: Page, server: DemoServer) -> None:
    """A clean synthetic 2400 Bd key-up sent with a plain RRC pulse gets the generic Eye card on its own: NXDN48/dPMR,
    four eyes, the headline from the standard view and the plain statement that it looks off standard."""
    results = record_and_show(page, server, max_s=3)
    inspect_keyup(page, results, results.locator("tbody tr").first)
    card = page.locator(".inspector .eye-panel[data-analyser=fsk4]")
    expect(card).to_be_visible(timeout=10_000)
    wait_for_eyes(page, 6 if page.viewport_size["width"] > 700 else 3, "fsk4")
    expect(card).to_contain_text("2400 Bd")
    expect(card).to_contain_text("NXDN48/dPMR")
    expect(card).to_contain_text("looks off standard")
    card.evaluate("element => element.scrollIntoView({ block: 'start' })")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def eye_nxdn48_scene(page: Page, server: DemoServer) -> None:
    """The owner's weak NXDN48 key-up (a standard pulse): Analyse as NXDN gives the Eye card at 2400 Bd, next to the
    NXDN card. The standard view is the more open one."""
    results = record_and_show(page, server, max_s=5)
    inspect_keyup(page, results, results.locator("tbody tr").first)
    page.get_by_label("Analyse as", exact=True).select_option("nxdn")
    page.locator(".choice-bar").get_by_role("button", name="Re-analyse").click()
    toast = page.get_by_role("status").filter(has_text="Results updated")
    expect(toast).to_be_visible(timeout=60_000)
    toast.get_by_role("button", name="Show").click()
    card = page.locator(".inspector .eye-panel[data-analyser=fsk4]")
    expect(card).to_be_visible(timeout=10_000)
    wait_for_eyes(page, 6 if page.viewport_size["width"] > 700 else 3, "fsk4")
    expect(card).to_contain_text("4FSK 2400 Bd")
    expect(card).to_contain_text("vs NXDN48/dPMR nominal")
    card.evaluate("element => element.scrollIntoView({ block: 'start' })")
    page.evaluate("document.fonts.ready.then(() => true)")
    page.wait_for_timeout(300)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def eye_real_scene(page: Page, server: DemoServer) -> None:
    """The real M17 ECHO burst (an M17 radio): the raw eye opens wider than the matched one, and the card says so."""
    open_eye_keyup(page, server, 0, canvases=5 if page.viewport_size["width"] > 700 else 3)
    expect(page.get_by_role("region", name="M17", exact=True)).to_contain_text("shape its symbols")


def _show_voice_row(page: Page) -> None:
    """Scroll the Decoded voice row to the middle of the screen, clear of the sticky clip player."""
    row = page.locator(".eye-panel .eye-voice")
    expect(row).to_be_visible(timeout=10_000)
    row.evaluate("element => element.scrollIntoView({ block: 'center' })")
    page.wait_for_timeout(200)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def eye_voice_scene(page: Page, server: DemoServer) -> None:
    """The real M17 ECHO burst from a healthy transmitter: the Decoded voice row with Play, the level line and downloads."""
    open_eye_keyup(page, server, 0, canvases=5 if page.viewport_size["width"] > 700 else 3)
    row = page.locator(".eye-panel .eye-voice")
    expect(row).to_contain_text("Codec 2 3200")
    expect(row.locator(".badge-warn")).to_have_count(0)
    _show_voice_row(page)


def eye_voice_fault_scene(page: Page, server: DemoServer) -> None:
    """A slice of the owner's faulty DM-32UV: quiet, almost all bass, the first LSP pinned. Amber warning badges, no verdict."""
    open_eye_keyup(page, server, 0, seconds=1.8, canvases=5 if page.viewport_size["width"] > 700 else 3)
    row = page.locator(".eye-panel .eye-voice")
    expect(row.locator(".badge-warn")).to_have_count(2)
    expect(row).to_contain_text("DC offset")
    _show_voice_row(page)


def eye_dmr_scene(page: Page, server: DemoServer) -> None:
    """A slice of the owner's DM-32UV speech over, as DMR: the DMR block, the burst line and the FEC BER."""
    card = open_eye_keyup(
        page, server, 0, seconds=1.8, canvases=4 if page.viewport_size["width"] > 700 else 2, analyser="dmr"
    )
    expect(card.locator("[data-block=dmr]")).to_contain_text("group call 2357910 → TG 9")
    expect(card.locator(".eye-m17-head")).to_have_count(1)
    card.locator("[data-block=dmr]").evaluate("element => element.scrollIntoView({ block: 'center' })")
    page.wait_for_timeout(200)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def inspector_m17_scene(page: Page, server: DemoServer) -> None:
    """The committed M17 ECHO capture with its dedicated mode card."""
    card = open_eye_keyup(page, server, 0, canvases=5 if page.viewport_size["width"] > 700 else 3)
    expect(card.locator("[data-block=m17]")).to_contain_text("ECHO")


def project_chip_scene(page: Page, server: DemoServer) -> None:
    """A recent project in the picker, with the current project's firmware pin."""
    for identity in ("dm32-m17-rx", "uv5r-mini-messaging"):
        server.api("POST", "/api/projects/current", {"id": identity})
    page.reload()
    header = page.get_by_role("banner")
    expect(header.locator(".project-name")).to_contain_text("UV-5R Mini FSK messaging")
    header.locator(".project-switch summary").click()
    expect(header.get_by_role("button", name="DM32 M17 RX")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def project_refresh_scene(page: Page, server: DemoServer) -> None:
    """Register a project, refresh, and find the never-used project on All projects."""
    from workbench.project import registry

    config = server.data / "config.json"
    if str(_EXAMPLE_PROJECTS[1].resolve()) not in config.read_text(encoding="utf-8"):
        registry.add(_EXAMPLE_PROJECTS[1], config)
    header = page.get_by_role("banner")
    header.locator(".project-switch summary").click()
    header.get_by_role("button", name="Refresh projects").click()
    header.get_by_role("link", name="All projects…").click()
    expect(page.get_by_role("region", name="All projects")).to_contain_text("DM32 M17 RX")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def projects_page_scene(page: Page, server: DemoServer) -> None:
    """All registered projects, including ones that have never been used."""
    server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
    page.goto(f"{server.base_url}/#/projects")
    expect(page.get_by_role("region", name="All projects")).to_contain_text("DM32 M17 RX")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def project_view_scene(page: Page, server: DemoServer) -> None:
    """The UV-5R example project is current and its Timelines section is open: the pins line, the section list (an
    accordion on a phone) and the timeline as a step list with its groups."""
    server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
    page.goto(f"{server.base_url}/#/project?section=timelines")
    page.reload()
    expect(page.get_by_role("region", name="Project pins")).to_contain_text("uv5rmini-mod 0.9.2-rc.1")
    expect(page.get_by_text("Bench 2: Radio A, then Radio B")).to_be_visible(timeout=10_000)
    expect(page.get_by_text("Msg Test closed: key up on voice").first).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def project_mismatch_scene(page: Page, server: DemoServer) -> None:
    """A copy of the UV-5R project that asks for workbench >=9,<10 (registered in its place): the pins line turns
    amber with the read-only banner, over the Overview."""
    server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
    page.goto(f"{server.base_url}/#/project?section=overview")
    page.reload()
    pins = page.get_by_role("region", name="Project pins")
    expect(pins).to_contain_text("Read-only")
    expect(page.get_by_text("the project opens read-only")).to_be_visible(timeout=10_000)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def open_catalog(page: Page, server: DemoServer) -> None:
    page.goto(f"{server.base_url}/#/catalog")
    page.reload()
    expect(page.get_by_role("region", name="Catalog", exact=True)).to_be_visible()
    expect(page.locator("[data-analyser]")).to_have_count(6, timeout=10_000)


def catalog_scene(page: Page, server: DemoServer) -> None:
    """The Catalog tab: the filter, the section index (links above the page on a phone) and the built-in analysers,
    the `levels` card open to show its options and what each value means."""
    open_catalog(page, server)
    page.locator("[data-analyser=levels] > details > summary").click()
    expect(page.get_by_text("levels.rms_dev_audio_hz").first).to_be_visible()
    page.evaluate("scrollTo(0, 0)")  # the click scrolled the card into view; the picture starts at the top
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def catalog_filter_scene(page: Page, server: DemoServer) -> None:
    """The filter narrowed to `rms_dev`: the index counts what is left, the analyser cards open on the matching values."""
    open_catalog(page, server)
    page.get_by_role("searchbox", name="Filter the catalog").fill("rms_dev")
    expect(page.locator("[data-ref='levels.rms_dev_audio_hz']")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def draw_synthetic_d890_jpeg(page: Page) -> Path:
    """A canvas-drawn JPEG of a fake D890 list screen, written to a temp file for set_input_files."""
    data = page.evaluate(
        """async () => {
      const canvas = document.createElement('canvas');
      canvas.width = 400; canvas.height = 520;
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#1a2030';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = '#2b4a7a';
      ctx.fillRect(0, 0, canvas.width, 44);
      ctx.fillStyle = '#b8d4ff';
      ctx.font = 'bold 18px monospace';
      ctx.fillText('dPMR Log', 12, 28);
      ctx.fillStyle = '#9ad0e8';
      for (let row = 0; row < 4; row++) {
        const y = 56 + row * 48;
        ctx.fillStyle = '#0e4a6e';
        ctx.fillRect(12, y, 22, 22);
        ctx.fillStyle = '#e8f4ff';
        ctx.font = '15px monospace';
        ctx.fillText(String(row + 1), 18, y + 16);
        ctx.fillText(`${row + 1} P2 S0 done 15/`, 42, y + 16);
      }
      ctx.fillStyle = '#2b4a7a';
      ctx.fillRect(0, canvas.height - 36, canvas.width, 36);
      ctx.fillStyle = '#b8d4ff';
      ctx.fillText('Select', 20, canvas.height - 12);
      ctx.fillText('Back', canvas.width - 60, canvas.height - 12);
      const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.85));
      const buffer = await blob.arrayBuffer();
      return Array.from(new Uint8Array(buffer));
    }"""
    )
    with NamedTemporaryFile(suffix=".jpg", delete=False) as handle:
        handle.write(bytes(data))
    return Path(handle.name)


def start_demo_screens(page: Page, server: DemoServer):
    card = start_demo_timeline(page, server, "demo-screens", "A screen log step is next")
    card.get_by_role("button", name="Next", exact=True).click()
    expect(card.get_by_text("Copy the dPMR log", exact=False)).to_be_visible(timeout=10_000)
    return card


def add_synthetic_screen_photo(page: Page, card) -> None:
    jpeg = draw_synthetic_d890_jpeg(page)
    try:
        page.locator('.scr-panel input[type="file"]').set_input_files(str(jpeg))
        expect(page.get_by_role("heading", name="Line up the screen")).to_be_visible(timeout=5000)
        page.get_by_role("button", name="Add", exact=True).click()
        expect(page.get_by_role("heading", name="Line up the screen")).to_have_count(0, timeout=10_000)
    finally:
        jpeg.unlink(missing_ok=True)


def screen_log_desktop_scene(page: Page, server: DemoServer) -> None:
    """The screen-log panel with two synthetic shots, one edited row, and the demo reader's rows."""
    card = start_demo_screens(page, server)
    add_synthetic_screen_photo(page, card)
    add_synthetic_screen_photo(page, card)
    expect(card.locator(".scr-shot")).to_have_count(2, timeout=20_000)
    expect(card.locator(".scr-row-input").first).to_be_visible(timeout=20_000)
    expect(card.locator(".scr-who")).not_to_contain_text("reading", timeout=20_000)
    third = card.get_by_label("Row 3", exact=True)
    third.fill("> 20 31")
    third.evaluate("(node) => node.blur()")
    expect(card.locator('[data-badge="3"]')).to_contain_text("edited")
    assert_above_fold(page)
    if page.viewport_size["width"] <= 700:  # the card scrolls on a phone: show the strip, buttons, rows and reader line
        page.evaluate("document.querySelector('.scr-toolbar')?.scrollIntoView({ block: 'center' })")
        page.evaluate("document.querySelector('.scr-reader')?.scrollIntoView({ block: 'center' })")
    dismiss_toast(page)


def screen_log_align_scene(page: Page, server: DemoServer) -> None:
    start_demo_screens(page, server)
    jpeg = draw_synthetic_d890_jpeg(page)
    try:
        page.locator('.scr-panel input[type="file"]').set_input_files(str(jpeg))
        expect(page.get_by_role("heading", name="Line up the screen")).to_be_visible(timeout=5000)
    finally:
        jpeg.unlink(missing_ok=True)
    dismiss_toast(page)


def screen_log_confirm_scene(page: Page, server: DemoServer) -> None:
    card = start_demo_screens(page, server)
    add_synthetic_screen_photo(page, card)
    expect(card.locator(".scr-shot")).to_have_count(1, timeout=15_000)
    expect(card.locator(".scr-row-input")).to_have_count(4, timeout=20_000)  # read, so the card shows what is at stake
    card.get_by_role("button", name="Skip", exact=True).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("button", name="Skip anyway", exact=True)).to_be_visible()
    expect(dialog).to_contain_text("This step has 1 screen. Skip anyway? The photos stay in the run folder.")
    dismiss_toast(page)  # the dialog stays open for the picture


def _fake_camera():
    """The e2e suite's fake camera (a synthetic D890 screen on a canvas), loaded by path: `tests/e2e` is not a package."""
    import importlib.util

    path = _ROOT / "tests" / "e2e" / "fake_camera.py"
    spec = importlib.util.spec_from_file_location("wb_fake_camera", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def open_phone_sheet(page: Page, server: DemoServer):
    """Start the demo screens step and tap Open camera on a phone. Returns the capture sheet once the camera is live."""
    card = start_demo_screens(page, server)
    card.get_by_role("button", name="Open camera", exact=True).click()
    sheet = page.get_by_role("dialog", name="Capture sheet")
    expect(sheet).to_be_visible()
    expect(page.locator(".cap-frame")).to_have_attribute("data-camera", "ready", timeout=10_000)
    page.wait_for_timeout(500)  # the zoomed frame reaches the video
    return sheet


def screen_capture_phone_scene(page: Page, server: DemoServer) -> None:
    """The capture sheet with three shots (a slow demo reader leaves the third one reading), at the default 2x."""
    sheet = open_phone_sheet(page, server)
    for count in (1, 2, 3):
        sheet.get_by_role("button", name="Capture screen").click()
        expect(sheet.locator(".cap-shot-range")).to_have_count(count, timeout=20_000)
        if count < 3:
            expect(sheet.locator(".cap-log-head")).not_to_contain_text("reading", timeout=20_000)
    expect(sheet.locator(".cap-log-head")).to_contain_text("1 reading")
    page.wait_for_timeout(400)  # the white flash of the third Capture (120 ms) has to be gone before the picture
    dismiss_toast(page)


def _tamper_screens(page: Page, change) -> None:
    """Rewrite the `screens` part of the server's state messages to this page, so a picture can show a draft the demo
    reader cannot make (a missing row, a cut one). The server keeps the real draft."""

    def rewrite(text):
        try:
            message = json.loads(text)
        except ValueError:
            return text
        part = (message.get("state") or {}).get("screens") if isinstance(message, dict) else None
        if part and part.get("value"):
            for field in part["value"]["fields"].values():
                change(field)
            return json.dumps(message)
        return text

    def handler(ws):
        upstream = ws.connect_to_server()
        ws.on_message(lambda message: upstream.send(message))
        upstream.on_message(lambda message: ws.send(rewrite(message) if isinstance(message, str) else message))

    page.route_web_socket(lambda url: "/api/ws" in url, handler)


def _gap_and_cut(field: dict) -> None:
    field["rows"] = [row for row in field["rows"] if row["badge"] not in (6, 7)]
    field["gaps"] = [[6, 7]]
    for row in field["rows"]:
        if row["badge"] == 10:
            row["cut"] = True


def screen_review_phone_scene(page: Page, server: DemoServer) -> None:
    """Review on a phone: three screens (rows 6 and 7 are missing and row 10 may be cut: the draft is shown that way),
    row 1 with an unsure character, and the Submit log dock."""
    _tamper_screens(page, _gap_and_cut)
    page.reload()
    sheet = open_phone_sheet(page, server)
    for count in (1, 2, 3):
        sheet.get_by_role("button", name="Capture screen").click()
        expect(sheet.locator(".cap-shot-range")).to_have_count(count, timeout=20_000)
        expect(sheet.locator(".cap-log-head")).not_to_contain_text("reading", timeout=20_000)
    sheet.get_by_role("button", name="Review").click()
    review = page.get_by_role("dialog", name="Review sheet")
    expect(review).to_be_visible()
    expect(review.locator(".rev-band")).to_have_count(3)
    expect(review.get_by_text("missing rows 6–7")).to_be_visible()
    review.locator(".rev-scroll").evaluate("(node) => { node.scrollTop = 0; }")
    dismiss_toast(page)


def screen_states_phone_scene(page: Page, server: DemoServer) -> None:
    """The capture sheet when the browser says no to the camera (the permission is denied)."""
    sheet = open_phone_sheet_blocked(page, server)
    expect(sheet.locator(".cap-state")).to_contain_text("Camera blocked")
    expect(sheet.get_by_role("button", name="Capture screen")).to_be_disabled()
    dismiss_toast(page)


def open_phone_sheet_blocked(page: Page, server: DemoServer):
    card = start_demo_screens(page, server)
    card.get_by_role("button", name="Open camera", exact=True).click()
    sheet = page.get_by_role("dialog", name="Capture sheet")
    expect(sheet).to_be_visible()
    return sheet


def catalog_screens_scene(page: Page, server: DemoServer) -> None:
    """The Catalog filtered to `d890`: the Screen presets section with the built-in preset and its layout drawing."""
    open_catalog(page, server)
    page.get_by_role("searchbox", name="Filter the catalog").fill("d890")
    expect(page.locator("[data-preset='d890-list@1']")).to_be_visible()
    expect(page.locator("[data-preset='d890-list@1'] svg.cat-screen")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


# Scene project folders by scene name, filled in by `_scene_projects` (a scene that edits a file reads its folder here).
_SCENE_FOLDERS: dict[str, Path] = {}
_PLUGIN_FIXTURES = _ROOT / "tests" / "fixtures" / "plugins"


def frame_row(results):
    """The results row of the FSK frame (the one whose decode is ok)."""
    return results.locator("tbody tr").filter(has=results.page.locator("td.decode-ok")).first


def cards_drawn(page: Page) -> None:
    """Wait for the cards' x-y plots to hold marks and their images to have loaded. The images load lazily, so each is
    scrolled into view first (the eye card above the analysers, even a short one, can push them off the first screen)."""
    for image in page.locator(".inspector .acard-image img").all():
        image.scroll_into_view_if_needed()
    page.wait_for_function(
        """() => {
          const plots = [...document.querySelectorAll(".inspector .acard-plot canvas")];
          const marked = (c) => c.width > 4 && c.getContext("2d").getImageData(0, 0, c.width, c.height).data.some((v, i) => i % 4 === 3 && v > 0);
          const images = [...document.querySelectorAll(".inspector .acard-image img")];
          return plots.length > 0 && plots.every(marked) && images.every((img) => img.complete && img.naturalWidth > 0);
        }""",
        timeout=10_000,
    )


def open_cards_keyup(page: Page, server: DemoServer, lanes: int = 7):
    """Record the demo source (a voice burst, then a 1200 bit/s frame), show the results and open the frame's key-up.
    The project's `card_demo` draws one lane of its own, hence one more lane canvas than the usual six."""
    server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
    results = record_and_show(page, server, 12)
    return results, lanes


def cards_scene(page: Page, server: DemoServer) -> None:
    """The UV-5R project with the preamble timer and `card_demo` (a lane of its own, an x-y plot, two images, a table,
    notes and a verdict): the frame's key-up shows both cards under the lanes, beside the built-ins' one-line cards."""
    results, lanes = open_cards_keyup(page, server)
    inspect_keyup(page, results, frame_row(results), lanes)
    cards = page.get_by_role("region", name="Analysers")
    expect(cards.locator('[data-analyser="fsk_frame_timing"]')).to_contain_text("preamble_bits")
    expect(cards.locator('[data-analyser="card_demo"] .acard-verdict')).to_have_text("warn")
    cards_drawn(page)
    cards.locator('[data-analyser="card_demo"]').scroll_into_view_if_needed()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def card_error_scene(page: Page, server: DemoServer) -> None:
    """The same project with `lab_check` added, which fails because its table is missing: its card shows the error in
    place with the end of its log and Re-run, beside the working cards, and the lanes still draw."""
    results, lanes = open_cards_keyup(page, server)
    inspect_keyup(page, results, frame_row(results), lanes)
    card = page.locator('.inspector [data-analyser="lab_check"]')
    expect(card.locator(".acard-error")).to_contain_text("lab-table.json")
    expect(card.get_by_role("button", name="Re-run")).to_be_visible()
    expect(page.locator('.inspector [data-analyser="fsk_frame_timing"]')).to_have_attribute("data-status", "ok")
    cards_drawn(page)
    card.scroll_into_view_if_needed()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def edit_analyser(folder: Path, name: str, extra: str = "\n# edited\n") -> None:
    """Change an analyser's file without touching its VERSION."""
    path = folder / "analysers" / f"{name}.py"
    path.write_text(path.read_text(encoding="utf-8") + extra, encoding="utf-8")


def card_stale_scene(page: Page, server: DemoServer, folder: Path | None = None) -> None:
    """`card_demo`'s file is edited after the run was analysed, its VERSION left alone: its card shows STALE with the
    reason and Re-run, still readable; the others are untouched."""
    results, lanes = open_cards_keyup(page, server)
    edit_analyser(folder or _SCENE_FOLDERS["card-stale"], "card_demo")
    inspect_keyup(page, results, frame_row(results), lanes)
    card = page.locator('.inspector [data-analyser="card_demo"]')
    expect(card).to_have_attribute("data-status", "stale")
    expect(card.locator(".acard-stale")).to_contain_text("file changed but VERSION was not bumped")
    expect(card.get_by_role("button", name="Re-run")).to_be_visible()
    expect(page.locator('.inspector [data-analyser="fsk_frame_timing"]')).to_have_attribute("data-status", "ok")
    cards_drawn(page)
    card.scroll_into_view_if_needed()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def verdict_run(page: Page, server: DemoServer):
    """The UV-5R project (its `voice-has-audio` applied to a free run, which has no tags) on the fixture capture: record
    about 13 s, stop and show the results. Returns the Results region."""
    server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
    return record_and_show(page, server, max_s=13)


def verdicts_scene(page: Page, server: DemoServer) -> None:
    """The fixture capture (a quiet voice, then a dead carrier) under the UV-5R project's tests: the dead key-up is
    open and its verdict block says "fail: voice-has-audio" with the RMS value, and which analyser it read."""
    results = verdict_run(page, server)
    rows = results.locator("tbody tr")
    expect(rows).to_have_count(3)
    expect(rows.nth(0).locator(".verdict-cell .verdict-pass")).to_be_visible()
    expect(rows.nth(1).locator(".verdict-cell .verdict-fail")).to_be_visible()
    inspect_keyup(page, results, rows.nth(1))
    block = page.get_by_role("region", name="Inspector", exact=True).get_by_label("Verdict", exact=True)
    expect(block.locator(".vote-text").first).to_contain_text("fail: voice-has-audio")
    expect(block).to_contain_text("rms_dev_audio_hz = 2.23")
    expect(block.locator("[data-reads=levels]").first).to_be_visible()
    dismiss_toast(page)
    page.evaluate("document.querySelector('.inspector-body').scrollTo(0, 0); window.scrollTo(0, 0)")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def run_verdict_override_scene(page: Page, server: DemoServer) -> None:
    """The same run: the run verdict card at the top of the results says fail, then you override it with a note and
    the card shows your pass "set by you" beside the computed fail."""
    results = verdict_run(page, server)
    card = results.get_by_label("Run verdict", exact=True)
    expect(card).to_have_attribute("data-verdict", "fail")
    expect(card).to_contain_text("1 pass · 0 warn · 1 fail · 0 unrated")
    card.get_by_role("button", name="Override…").click()
    card.get_by_label("Your verdict").select_option("pass")
    card.get_by_label("Why").fill("Key-up 2 was me testing PTT with the mic muted, on purpose")
    card.get_by_role("button", name="Set verdict").click()
    expect(card).to_have_attribute("data-set-by-you", "true")
    expect(card).to_contain_text("set by you")
    expect(card.locator(".rv-computed")).to_contain_text("fail")
    dismiss_toast(page)
    page.evaluate("document.fonts.ready.then(() => true)")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


_RUN_WITH_GAPS = {
    "id": "demo-with-gaps",
    "state": "stopped",
    "label": "Demo free run",
    "frequency_hz": 433400000,
    "dongle": {"sample_rate": 240000, "offset_hz": 50000},
    "recorder": {"source": "demo"},
    "bytes": 384000000,
    "seconds": 800,
    "gaps": [{"at_s": 240, "missing_samples": 24000}, {"at_s": 761, "missing_samples": 48000}],
}

# -- the results table: a Bench 2 run, seeded through the run store and analysed by the server -----------------------

_BENCH_RUNS: dict[Path, dict] = {}  # one seeded run per server data folder


def seed_bench_run(server: DemoServer, project: Path | None = None, *, label: str = "Bench 2 (seeded)") -> dict:
    """A finished UV-5R Bench 2 run, made once per server: Radio A voice (two heard, a third skipped), Radio A
    450 / 16 / IRQ off (one send redone, so its first key-up is set aside, then three heard sends answered Good, Bad,
    Good) and Radio B on the same row (two heard, answered Good and Drop, a third never heard). The capture is
    synthetic; the tags, steps, inputs and the redo are written into `run.json` the way the run engine writes them,
    then the server analyses it. Returns the library row."""
    if server.data in _BENCH_RUNS:
        return _BENCH_RUNS[server.data]
    from workbench.profiles import resolve_profile
    from workbench.project.loader import load_project, snapshot
    from workbench.sdk import synthetic
    from workbench.store.runs import RunStore

    project = project or _ROOT / "tests" / "fixtures" / "projects" / "uv5r-mini-messaging"
    profile = resolve_profile("bk4819-2fsk@2", project, None)
    rate = 240_000
    voice_tags = {"radio": "A", "kind": "voice", "bandwidth": 12500}
    row_tags = {"radio": "A", "kind": "data", "rate": 450, "length": 16, "irq": "off", "bandwidth": 12500}
    # (step uid, tags that start here, capture or None for a send nobody heard, answer typed for it)
    plan = [
        ("v1#1", voice_tags, "voice", None),
        ("v2#1", None, "voice", None),
        ("s1#1", row_tags, "frame", None),  # redone: this key-up is set aside
        ("s1#2", None, "frame", "Good"),
        ("s2#1", None, "frame", "Bad"),
        ("s3#1", None, "frame", "Good"),
        ("s4#1", {**row_tags, "radio": "B"}, "frame", "Good"),
        ("s5#1", None, "frame", "Drop"),
        ("s6#1", None, None, None),
    ]
    pieces, steps, timeline, inputs, spans = [], [], [], [], []
    clock = 0.0
    for index, (uid, tags, kind, answer) in enumerate(plan):
        if kind == "voice":
            iq = synthetic.tone_burst(1.0, 0.5, 300.0, 2000.0, 1000.0, amp=50, seed=index + 1)
        elif kind == "frame":
            iq = synthetic.fsk_frame(profile, 16, index, 1200, pad=0.5, seed=index + 1)
        else:
            iq = synthetic.noise(2.0, fs=rate, sigma=1.2, seed=index + 1)
        start = clock
        clock += len(iq) / 2 / rate
        pieces.append(np.asarray(iq, np.uint8))
        step_id = uid.split("#")[0]
        steps.append(
            {
                "uid": uid,
                "step_id": step_id,
                "attempt": int(uid.split("#")[1]),
                "block": "prompt",
                "status": "overridden" if uid == "s1#1" else "done",
                "t_start": round(start, 3),
                "t_end": round(clock, 3),
                "expect": {"keyups": 1},
            }
        )
        if tags is not None:
            timeline.append(
                {"t": None if not timeline else round(start, 3), "wall": index, "tags": tags, "source": uid}
            )
        if uid == "s1#1":
            spans.append({"attempt_uid": uid, "t_from": round(start, 3), "t_to": round(clock, 3)})
        if answer:
            inputs.append(
                {
                    "step_uid": f"i{index}#1",
                    "bind": "keyup",
                    "t": round((start + clock) / 2, 3),
                    "values": {"rx": answer},
                    "at": "2026-11-23T12:00:00+00:00",
                    "device": "bench",
                }
            )
    steps.insert(2, {**steps[1], "uid": "v3#1", "step_id": "v3", "status": "skipped", "t_start": steps[1]["t_end"]})
    steps[2]["t_end"] = steps[1]["t_end"]
    store = RunStore(server.data, 10**12)
    ref = store.create("uv5r-mini-messaging", "timeline", {"timeline_id": "bench2"})
    np.concatenate(pieces).tofile(ref.dir / "iq.u8")
    store.update(
        ref,
        label=label,
        dongle={"sample_rate": rate, "offset_hz": 50_000},
        frequency_hz=433_400_000.0,
        project_snapshot=snapshot(load_project(project)),
        tags_timeline=timeline,
        steps=steps,
        inputs=inputs,
        superseded=spans,
        restored=[],
    )
    store.finish(ref, None, (ref.dir / "iq.u8").stat().st_size)
    server.api("POST", f"/api/runs/uv5r-mini-messaging/{ref.id}/analyse", {})
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        row = next((r for r in server.runs() if r["id"] == ref.id), None)
        if row and row["current_rev"] and row["verdict"]:
            _BENCH_RUNS[server.data] = row
            return row
        time.sleep(0.2)
    raise RuntimeError("The seeded Bench 2 run was not analysed in time")


def open_bench_run(page: Page, server: DemoServer):
    """Seed the Bench 2 run (once), open it from the Runs address and wait for its table. Returns the Results region."""
    row = seed_bench_run(server)
    server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
    open_shell(page, server)
    page.evaluate("hash => { location.hash = hash; }", f"#/runs?open={row['project']}/{row['id']}")
    results = page.get_by_role("region", name="Results", exact=True)
    expect(results.get_by_role("table", name="Results by tag")).to_be_visible(timeout=15_000)
    return results


def table_by_tag_scene(page: Page, server: DemoServer) -> None:
    """The finished Bench 2 run: the By tag table with its totals row, one row chosen, its key-ups as tiles."""
    results = open_bench_run(page, server)
    expect(results.locator("tbody tr")).to_have_count(3)
    dismiss_toast(page)
    page.evaluate("document.fonts.ready.then(() => true)")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def table_row_open_scene(page: Page, server: DemoServer) -> None:
    """A table row chosen: its key-ups as tiles with what was typed, and the first one open in the inspector."""
    results = open_bench_run(page, server)
    phone = page.viewport_size["width"] <= 700
    results.get_by_role("row", name=re.compile("A · data")).click()
    expect(results.locator(".row-tile")).to_have_count(3)
    if not phone:
        expect(page.get_by_role("region", name="Inspector").locator("canvas").first).to_be_visible(timeout=15_000)
        wait_for_lanes(page)
    dismiss_toast(page)
    results.locator(".row-tiles").evaluate('node => node.scrollIntoView({ block: "center" })')
    page.evaluate("document.fonts.ready.then(() => true)")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


def superseded_scene(page: Page, server: DemoServer) -> None:
    """The All key-ups tab: the key-up a Redo set aside is greyed, says which attempt it was, and offers Restore."""
    results = open_bench_run(page, server)
    results.get_by_role("tab", name=re.compile("All key-ups")).click()
    redone = results.locator("tr.is-superseded")
    expect(redone).to_have_count(1)
    expect(redone).to_contain_text("attempt 1 (redone)")
    expect(redone.get_by_role("button", name="Restore")).to_be_visible()
    dismiss_toast(page)
    redone.evaluate('node => node.scrollIntoView({ block: "center" })')
    page.evaluate("document.fonts.ready.then(() => true)")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


RESULTS_SCENES = {
    "table-by-tag": table_by_tag_scene,
    "table-row-open": table_row_open_scene,
    "superseded": superseded_scene,
}  # a seeded Bench 2 run opened from the Runs view, under the UV-5R project


def figure_modal_scene(page: Page, server: DemoServer) -> None:
    """The take-3 eye card with its H(f) figure open in the figure modal, drawn at the modal's size."""
    card = open_eye_keyup(page, server, 0, canvases=5 if page.viewport_size["width"] > 700 else 3, cap=TAKE3_RECORD_CAP)
    card.get_by_role("button", name="Enlarge H(f), the FM path").click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("heading", name="H(f), the FM path")).to_be_visible()
    page.wait_for_function(
        """() => {
          const c = document.querySelector("dialog[open] canvas");
          if (!c || c.width < 4) return false;
          const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
          return d.some((v, i) => i % 4 === 3 && v > 0);
        }"""
    )
    page.wait_for_timeout(300)


def figure_modal_zoom_scene(page: Page, server: DemoServer) -> None:
    """The take-3 H(f) open in the figure modal and zoomed in: a two-finger pinch on the phone, a double-click on a
    desktop (the same double-tap gesture). The Reset control shows, and the plot is redrawn at the zoomed size."""
    figure_modal_scene(page, server)
    box = page.locator(".figure-stage").bounding_box()
    centre = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    if page.viewport_size["width"] <= 700:
        cdp = page.context.new_cdp_session(page)

        def touch(kind, points):
            cdp.send(
                "Input.dispatchTouchEvent",
                {"type": kind, "touchPoints": [{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(points)]},
            )

        touch("touchStart", [(centre[0] - 40, centre[1]), (centre[0] + 40, centre[1])])
        for step in range(1, 9):
            gap = 40 + 80 * step / 8
            touch("touchMove", [(centre[0] - gap, centre[1]), (centre[0] + gap, centre[1])])
        touch("touchEnd", [])
        # Drag the top-left corner into view: the axis labels, drawn again at the zoomed size.
        start = (centre[0] - 100, centre[1] - 100)
        touch("touchStart", [start])
        for step in range(1, 9):
            touch("touchMove", [(start[0] + 600 * step / 8, start[1] + 900 * step / 8)])
        touch("touchEnd", [])
    else:
        page.mouse.dblclick(*centre)
        page.mouse.move(*centre)
        page.mouse.down()
        page.mouse.move(centre[0] + 900, centre[1] + 600, steps=8)
        page.mouse.up()
    expect(page.get_by_role("button", name="Reset")).to_be_visible()
    page.wait_for_timeout(500)


def figure_modal_picture_scene(page: Page, server: DemoServer) -> None:
    """The cards project's picture open in the figure modal, with its original beside it."""
    cards_scene(page, server)
    demo = page.locator('.inspector [data-analyser="card_demo"]')
    demo.locator(".acard-image button").first.click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("link", name="Open original")).to_be_visible()
    page.wait_for_function(
        "() => { const i = document.querySelector('dialog[open] img'); return i && i.complete && i.naturalWidth > 0; }"
    )
    page.wait_for_timeout(300)


def tls_banner_scene(page: Page, server: DemoServer) -> None:
    """The certificate banner on the workbench's own HTTPS page, with the Android steps open. The browser here
    trusts the certificate by ignoring errors, so main() forces `isSecureContext` false to show the banner."""
    banner = page.get_by_role("region", name="Workbench certificate")
    expect(banner).to_be_visible()
    expect(banner.get_by_role("link", name="Download certificate")).to_be_visible()
    expect(banner.locator("code")).to_have_text(re.compile(r"^(?:[0-9A-F]{2}:){31}[0-9A-F]{2}$"))
    banner.get_by_text("Steps on Android").click()
    expect(banner.get_by_text("Android warns that the network may be monitored")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")


FORCE_INSECURE_CONTEXT = "Object.defineProperty(window, 'isSecureContext', { get: () => false })"


SCENES = {
    "shell": idle,
    "idle": idle,
    "recording": recording,
    "dongle-busy": dongle_busy,
    "recording-gaps": recording_gaps,
}
TLS_SCENES = {"tls-banner": tls_banner_scene}  # on an HTTPS server, the banner rule forced on
LIVE_SCENES = {
    "live-listening": lambda page, server: live_scene(page, server, on_air=False),
    "live-on-air": lambda page, server: live_scene(page, server, on_air=True),
}
FIXTURE_SCENES = {
    "analysed": analysed_scene,
    "analyse-as": analyse_as_scene,
    "pending-choices": pending_choices_scene,
    "manual-cover": manual_cover_scene,
    "manual-keyup": manual_keyup_scene,
    "results-no-keyups": no_keyups_scene,
    "inspector-voice": inspector_voice_scene,
    "inspector-dead": inspector_dead_scene,
    "inspector-detail": inspector_detail_scene,
    "waterfall-explorer": waterfall_explorer_scene,
    "runs-library": runs_library_scene,
    "runs-open": runs_open_scene,
    "compare": compare_scene,
    "copy-ref": copy_ref_scene,
}
PROJECT_SCENES = {
    "project-chip": project_chip_scene,
    "project-view": project_view_scene,
    "projects-page": projects_page_scene,
    "project-refresh": project_refresh_scene,
    "project-mismatch": project_mismatch_scene,
    "cards": cards_scene,
    "figure-modal-picture": figure_modal_picture_scene,
    "card-error": card_error_scene,
    "card-stale": card_stale_scene,
    "run-rail-groups": run_rail_groups_scene,
}  # on the demo source with the example projects registered
EYE_SCENES = {
    "eye-take3": eye_take3_scene,
    "eye-preamble": eye_preamble_scene,
    "eye-real": eye_real_scene,
    "eye-2400": eye_2400_scene,
    "eye-nxdn48": eye_nxdn48_scene,
    "eye-closed": eye_closed_scene,
    "eye-voice": eye_voice_scene,
    "eye-voice-fault": eye_voice_fault_scene,
    "eye-dmr": eye_dmr_scene,
    "inspector-dmr": eye_dmr_scene,
    "inspector-m17": inspector_m17_scene,
    "inspector-ysf": inspector_ysf_scene,
    "figure-modal": figure_modal_scene,
    "figure-modal-zoom": figure_modal_zoom_scene,
}  # each on its own capture: the synthetic take-3, or the real M17 ECHO burst
VERDICT_SCENES = {
    "verdicts": verdicts_scene,
    "run-verdict-override": run_verdict_override_scene,
}  # the fixture capture under a copy of the UV-5R project whose voice test applies to a free run
DEMO_SCENES = {
    "decoded": decoded_scene,
    "inspector-fsk": inspector_fsk_scene,
    "inspector-fm": inspector_fm_scene,
    "inspector-am": inspector_am_scene,
    "inspector-ssb": inspector_ssb_scene,
    "inspector-p25": inspector_p25_scene,
    "inspector-lora": inspector_lora_scene,
    "inspector-text": inspector_text_scene,
    "inspector-dtmf": inspector_dtmf_scene,
    "inspector-meshtastic": inspector_meshtastic_scene,
    "inspector-meshcore": inspector_meshcore_scene,
    "inspector-nxdn": inspector_nxdn_scene,
    "inspector-dpmr": inspector_dpmr_scene,
    "inspector-dmr-transmissions": inspector_dmr_transmissions_scene,
    "inspector-expect": inspector_expect_scene,
    "step-prompt": step_prompt_scene,
    "step-aborted": step_aborted_scene,
    "run-prompt": run_prompt_scene,
    "run-timer": run_timer_scene,
    "run-choose": run_choose_scene,
    "run-input": run_input_scene,
    "action-confirm": action_confirm_scene,
    "action-running": action_running_scene,
    "check-failed": check_failed_scene,
    "action-card": action_card_scene,
    "action-card-error": action_card_error_scene,
    "catalog": catalog_scene,
    "catalog-filter": catalog_filter_scene,
    "catalog-screens": catalog_screens_scene,
    "screen-log-desktop": screen_log_desktop_scene,
    "screen-log-align": screen_log_align_scene,
    "screen-log-confirm": screen_log_confirm_scene,
}  # run on the built-in demo source, not the fixture capture
# The phone's camera sheets: a fake camera draws a synthetic D890 screen, and only the two phone layouts are taken.
PHONE_SCENES = {
    "screen-capture-phone": screen_capture_phone_scene,
    "screen-review-phone": screen_review_phone_scene,
    "screen-states-phone": screen_states_phone_scene,
}
PHONE_CAMERA = {"screen-states-phone": {"deny": True}}  # what the fake camera does in a scene
# A server setting a scene needs: the capture picture wants a slow reader so one shot is still reading.
SCENE_CONFIG = {"screen-capture-phone": {"screen_reader": {"engine": "fake", "delay_s": 3.0}}}
_FIXTURE_IQ = _ROOT / "tests" / "fixtures" / "iq" / "uv5r-131941.u8"
_ECHO_IQ = _ROOT / "tests" / "fixtures" / "iq" / "m17-155000.u8"
_FAULT_IQ = _ROOT / "tests" / "fixtures" / "iq" / "dm32-fault-short.u8.gz"
_EXAMPLE_PROJECTS = tuple(
    _ROOT / "tests" / "fixtures" / "projects" / name for name in ("uv5r-mini-messaging", "dm32-m17-rx", "broken")
)


def fault_iq(path: Path) -> Path:
    """The faulty DM-32UV slice (its carrier at +60 kHz) moved to the demo's +50 kHz offset, as u8 IQ at `path`."""
    import gzip

    raw = np.frombuffer(gzip.decompress(_FAULT_IQ.read_bytes()), np.uint8).astype(np.float32) - 127.5
    iq = raw[0::2] + 1j * raw[1::2]
    iq *= np.exp(-2j * np.pi * 10_000 * np.arange(len(iq)) / 240_000)
    out = np.empty(2 * len(iq), np.uint8)
    out[0::2], out[1::2] = (np.clip(np.round(part + 127.5), 0, 255) for part in (iq.real, iq.imag))
    out.tofile(path)
    return path


def dmr_iq(path: Path, name: str = "dmr-speech-short") -> Path:
    """A committed DMR slice of the owner's DM-32UV run (carrier at +60 kHz) moved to the demo's +50 kHz offset."""
    import gzip

    raw = np.frombuffer(gzip.decompress((_ROOT / "tests" / "fixtures" / "iq" / f"{name}.u8.gz").read_bytes()), np.uint8)
    iq = raw.astype(np.float32) - 127.5
    iq = iq[0::2] + 1j * iq[1::2]
    iq *= np.exp(-2j * np.pi * 10_000 * np.arange(len(iq)) / 240_000)
    out = np.empty(2 * len(iq), np.uint8)
    out[0::2], out[1::2] = (np.clip(np.round(part + 127.5), 0, 255) for part in (iq.real, iq.imag))
    out.tofile(path)
    return path


def lora_iq(path: Path) -> Path:
    """Two SF8 frames starting 0.5 seconds apart, followed by receiver noise."""
    from workbench.sdk import synthetic

    # The first byte marks an unsupported mesh payload version, keeping this a bare LoRa example.
    packet = synthetic.lora_packet(bytes([0x40, *range(1, 40)]), frames=2, gap_s=0.02384, pad=0.6)
    np.concatenate([packet, synthetic.noise(3, sigma=0.7, seed=23)]).tofile(path)
    return path


def mesh_iq(path: Path, mode: str) -> Path:
    """Two synthetic mesh packets at 240 kS/s with a short gap in one key-up."""
    from workbench.mesh import meshtastic, pbwire
    from workbench.sdk import synthetic

    if mode == "meshtastic":
        sync_word, cr = 0x2B, 2  # NarrowSlow
        node = pbwire.message((1, 2, b"!1a83cf89"), (2, 2, b"Bench node"), (3, 2, b"BEN"))
        channel = meshtastic.channel_hash("NarrowSlow", meshtastic.DEFAULT_PSK)
        payloads = (
            synthetic.meshtastic_frame(channel_hash=channel),
            synthetic.meshtastic_frame(packet_id=2, port=4, data=node, channel_hash=channel),
        )
    else:
        sync_word, cr = 0x12, 4  # MeshCore UK narrow
        payloads = (synthetic.meshcore_advert(), synthetic.meshcore_group_text(text="hello from the bench"))
    first, second = (
        synthetic.lora_packet(payload, sync_word=sync_word, cr=cr, pad=0, seed=seed)
        for seed, payload in enumerate(payloads, 1)
    )
    np.concatenate(
        [
            synthetic.noise(0.6, seed=21),
            first,
            synthetic.noise(0.02384, seed=22),
            second,
            synthetic.noise(3, seed=23),
        ]
    ).tofile(path)
    return path


def p25_iq(path: Path) -> Path:
    """A synthetic P25 Phase 1 group call (TG 1001 from 1234567, NAC 0x293) at the demo's +50 kHz, built from the spec."""
    from workbench.sdk import synthetic

    synthetic.p25_voice(6, offset_hz=150, snr_db=25, pad=0.6).tofile(path)
    return path


def p25_decoder_config(scratch: Path) -> dict:
    """A config whose `decoders.p25` is the tests' stand-in decoder (one tone per frame): it decodes nothing."""
    sys.path.insert(0, str(_ROOT))
    from tests.decoder_helpers import fake_decoder, setting

    return {"decoders": {"p25": setting(fake_decoder(scratch, name="stand-in-p25", record=19), 30)}}


def nxdn_iq(path: Path, rate: int = 48) -> Path:
    """A synthetic NXDN group call (to group 100 from 1234, RAN 1) at the demo's +50 kHz."""
    from workbench.sdk import synthetic

    frames = synthetic.nxdn_frames(4, seed=3, mode=2 if rate == 96 else 0)
    if rate == 96:
        header, *voice, release = frames
        frames = [frame for voice_frame in voice for frame in (header, voice_frame)] + [release]
    synthetic.nxdn_voice(rate=rate, frames=frames, offset_hz=150, snr_db=35, pad=0.6).tofile(path)
    return path


def nxdn_decoder_config(scratch: Path) -> dict:
    """A config whose `decoders.nxdn` is the tests' stand-in decoder (one tone per frame): it decodes nothing."""
    sys.path.insert(0, str(_ROOT))
    from tests.decoder_helpers import fake_decoder, setting

    return {"decoders": {"nxdn": setting(fake_decoder(scratch, name="stand-in-nxdn"), 30)}}


def dpmr_iq(path: Path, name: str = "dpmr-dm1701-short") -> Path:
    """A real dPMR key-up (a fixture cut of the owner's capture) moved to the demo's +50 kHz."""
    import gzip

    from workbench.sdk import synthetic

    fixture = _ROOT / "tests" / "fixtures" / "iq" / f"{name}.u8.gz"
    data = np.frombuffer(gzip.decompress(fixture.read_bytes()), np.uint8)
    # The capture was tuned 60 kHz off, the demo recorder 50 kHz: move it down 10 kHz.
    iq = data[0::2].astype(np.float32) - 127.5 + 1j * (data[1::2].astype(np.float32) - 127.5)
    iq *= np.exp(-2j * np.pi * 10_000 / 240_000 * np.arange(len(iq))).astype(np.complex64)
    synthetic.to_u8(iq).tofile(path)
    return path


def dpmr_decoder_config(scratch: Path) -> dict:
    """A config whose `decoders.dpmr` is the tests' stand-in decoder (one tone per frame): it decodes nothing."""
    sys.path.insert(0, str(_ROOT))
    from tests.decoder_helpers import fake_decoder, setting

    return {"decoders": {"dpmr": setting(fake_decoder(scratch, name="stand-in-dpmr"), 30)}}


def dmr_transmissions_iq(path: Path) -> Path:
    from workbench.sdk import synthetic

    np.concatenate(
        [
            synthetic.dmr_voice(2, pad=0.2, seed=2, src=1002),
            synthetic.fm_voice(0.7, pad=0.2, seed=3),
            synthetic.dmr_voice(2, pad=0.2, seed=4, src=1004),
            synthetic.noise(4, sigma=0.7, seed=5),
        ]
    ).tofile(path)
    return path


def dmr_transmissions_project(scratch: Path) -> Path:
    project = scratch / "dmr-transmissions"
    project.mkdir()
    manifest = {
        "schema": 1,
        "id": "dmr-transmissions",
        "name": "DMR transmissions",
        "workbench": ">=1.0,<2",
        "frequencies": [{"id": "dmr", "label": "DMR 438.8", "hz": 438800000, "bandwidth_hz": 12500}],
        "dongle": {"gain_db": 20, "ppm": 0, "sample_rate": 240000, "offset_hz": 50000},
        "analysers": {"detector": {"options": {"whole_capture": True}}, "dmr": {"mode": "detect"}},
    }
    (project / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
    return project


def dmr_transmissions_config(scratch: Path) -> dict:
    sys.path.insert(0, str(_ROOT))
    from tests.decoder_helpers import fake_decoder, setting

    return {"decoders": {"dmr": setting(fake_decoder(scratch, name="stand-in-dmr"), 30)}}


_DECODER_SCENES = {
    "inspector-p25": p25_decoder_config,
    "inspector-nxdn": nxdn_decoder_config,
    "inspector-dpmr": dpmr_decoder_config,
    "inspector-dmr-transmissions": dmr_transmissions_config,
}


def _scene_iq(scene: str, scratch: Path) -> Path | None:
    if scene == "pending-choices":
        from workbench.sdk import synthetic

        path = scratch / "choices.u8"
        np.concatenate([synthetic.fm_voice(0.8, pad=0.45, seed=seed) for seed in range(3)]).tofile(path)
        return path
    if scene == "inspector-expect":
        from workbench.sdk import synthetic

        path = scratch / "expect.u8"
        synthetic.fsk4_burst(2.0, 0.3, outer_hz=1944, seed=5).tofile(path)
        return path
    if scene == "results-no-keyups":
        from workbench.sdk import synthetic

        path = scratch / "noise.u8"
        synthetic.noise(6, sigma=0.7, seed=31).tofile(path)
        return path
    if scene in FIXTURE_SCENES or scene in VERDICT_SCENES:
        return _FIXTURE_IQ
    if scene in ("inspector-am", "inspector-ssb"):
        from workbench.sdk import synthetic

        mode = scene.removeprefix("inspector-")
        path = scratch / f"{mode}.u8"
        np.concatenate([sample_analog_iq(mode), synthetic.noise(3, sigma=0.7, seed=23)]).tofile(path)
        return path
    if scene in ("eye-dmr", "inspector-dmr"):
        return dmr_iq(scratch / "dmr.u8")
    if scene == "inspector-dmr-transmissions":
        return dmr_transmissions_iq(scratch / "dmr.u8")
    if scene == "inspector-dtmf":
        path = scratch / "dtmf.u8"
        dtmf_iq().tofile(path)
        return path
    if scene == "inspector-text":
        import gzip

        fixture = Path(__file__).resolve().parents[1] / "tests/fixtures/iq/text5rm-bar.u8.gz"
        path = scratch / "text5rm.u8"
        path.write_bytes(gzip.decompress(fixture.read_bytes()))
        return path
    if scene == "inspector-lora":
        return lora_iq(scratch / "lora.u8")
    if scene in ("inspector-meshtastic", "inspector-meshcore"):
        mode = scene.removeprefix("inspector-")
        return mesh_iq(scratch / f"{mode}.u8", mode)
    if scene == "inspector-p25":
        return p25_iq(scratch / "p25.u8")
    if scene == "inspector-nxdn":
        return nxdn_iq(scratch / "nxdn.u8", rate=96)
    if scene == "inspector-ysf":
        sys.path.insert(0, str(_ROOT))
        from tests.reference_ysf import capture

        path = scratch / "ysf.u8"
        np.pad(capture(), (0, 480_000), constant_values=128).tofile(path)
        return path
    if scene == "inspector-dpmr":
        return dpmr_iq(scratch / "dpmr.u8")
    if scene in ("eye-2400", "eye-nxdn48"):
        return nxdn48_iq(scratch / "nxdn48.u8", weak=scene == "eye-nxdn48")
    if scene in ("eye-real", "eye-voice", "inspector-m17"):
        return _ECHO_IQ
    if scene == "eye-voice-fault":
        return fault_iq(scratch / "fault.u8")
    if scene == "eye-closed":
        return take3_iq(scratch / "take3.u8", closed=True)
    return take3_iq(scratch / "take3.u8") if scene in EYE_SCENES else None


def _scene_projects(scene: str, scratch: Path) -> tuple[Path, ...]:
    if scene == "run-auto-advance":
        return (auto_advance_project(scratch),)
    if scene == "inspector-dmr-transmissions":
        return (dmr_transmissions_project(scratch),)
    if scene == "inspector-expect":
        folder = scratch / "uv5r-mini-messaging"
        shutil.copytree(_EXAMPLE_PROJECTS[0], folder, ignore=shutil.ignore_patterns("__pycache__"))
        manifest = json.loads((folder / "project.json").read_text(encoding="utf-8"))
        manifest["analysers"].update({mode: {"mode": "off"} for mode in ("m17", "dmr", "p25", "fm", "am", "ssb")})
        manifest["analysers"]["nxdn"] = {"mode": "expect"}
        (folder / "project.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return (folder,)
    if scene == "project-mismatch":  # the UV-5R project, made for a workbench that does not exist yet
        folder = scratch / "uv5r-mini-messaging"
        shutil.copytree(_EXAMPLE_PROJECTS[0], folder, ignore=shutil.ignore_patterns("__pycache__"))
        manifest = json.loads((folder / "project.json").read_text(encoding="utf-8"))
        manifest["workbench"] = ">=9,<10"
        (folder / "project.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return (folder,)
    if scene in (
        "cards",
        "card-error",
        "card-stale",
        "figure-modal-picture",
    ):  # the UV-5R project plus card_demo (and lab_check, which fails)
        folder = scratch / "uv5r-mini-messaging"
        shutil.copytree(_EXAMPLE_PROJECTS[0], folder, ignore=shutil.ignore_patterns("__pycache__"))
        names = ["card_demo"]
        for name in names:
            for suffix in (".py", ".md"):
                shutil.copyfile(_PLUGIN_FIXTURES / f"{name}{suffix}", folder / "analysers" / f"{name}{suffix}")
        manifest = json.loads((folder / "project.json").read_text(encoding="utf-8"))
        manifest["analysers"]["card_demo"] = {}
        if scene == "card-error":
            (folder / "analysers" / "lab_check.py").write_text(_LAB_CHECK, encoding="utf-8")
            (folder / "analysers" / "lab_check.md").write_text(
                "# lab_check\n\nCompares the decoded frame.\n", encoding="utf-8"
            )
            manifest["analysers"]["lab_check"] = {}
        (folder / "project.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        _SCENE_FOLDERS[scene] = folder
        return (folder,)
    if scene in VERDICT_SCENES:  # the UV-5R project, its voice test without the `kind: voice` tag a free run lacks
        folder = scratch / "uv5r-mini-messaging"
        shutil.copytree(_EXAMPLE_PROJECTS[0], folder, ignore=shutil.ignore_patterns("__pycache__"))
        manifest = json.loads((folder / "project.json").read_text(encoding="utf-8"))
        next(test for test in manifest["tests"] if test["id"] == "voice-has-audio").pop("applies")
        (folder / "project.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return (folder,)
    if scene == "project-refresh":
        return _EXAMPLE_PROJECTS[:1]
    if scene in RESULTS_SCENES:
        return _EXAMPLE_PROJECTS[:1]
    return _EXAMPLE_PROJECTS if scene in PROJECT_SCENES else ()


_LAB_CHECK = """VERSION = "0.1.0"
SCOPE = "keyup"


def analyse(keyup, ctx):
    with open(ctx.project_dir / "data" / "lab-table.json") as handle:
        return {"values": {"rows": len(handle.read())}}
"""


def quiet_skip_409(error: str) -> bool:
    """The Skip or Redo confirm is the server's own 409; other 409s in the same scene must still show up."""
    return error.startswith("HTTP 409 ") and ("/skip" in error or "/redo" in error)


# Errors a scene provokes on purpose, quiet for that scene only: the Skip confirm is the server's own 409.
QUIET_SCENES = {
    "screen-log-confirm": quiet_skip_409,
}


def guided_ready_scene(page: Page, server: DemoServer) -> None:
    """A project with a timeline, before Start: the guided run and its steps, not the free-run form."""
    reset_run(server)
    server.api("POST", "/api/projects/current", {"id": "mic-gain-ab"})
    expect(page.get_by_role("region", name="Guided run", exact=True)).to_be_visible(timeout=10_000)
    expect(page.get_by_role("region", name="Steps", exact=True)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "the page scrolls sideways"


def _default_project(page: Page, server: DemoServer) -> None:
    """Start a layout on the Default project with nothing recording. A earlier layout may have left another project
    selected; the page then shows the switch notice, which is dismissed so it does not sit in the picture."""
    reset_run(server)
    if next(row for row in server.api("GET", "/api/projects") if row["current"])["id"] == "default":
        return
    server.api("POST", "/api/projects/current", {"id": "default"})
    notice = page.get_by_role("status").filter(has_text="The Bench is cleared")
    expect(notice).to_be_visible(timeout=10_000)
    notice.get_by_role("button", name="Dismiss").click()


def project_switch_scene(page: Page, server: DemoServer) -> None:
    """A run in the Default project is shown, then the project is switched: the Bench is empty, says so and offers
    the way back, with the new project's guided run ready."""
    _default_project(page, server)
    record_and_show(page, server, 4)
    phone = page.viewport_size["width"] <= 700
    header = page.get_by_role("banner")
    if phone:
        header.get_by_label("Device options").click()
        header.get_by_label("Switch project").select_option("mic-gain-ab")
        page.keyboard.press("Escape")
        page.get_by_role("navigation", name="Views").get_by_role("link", name="Steps", exact=True).click()
    else:
        header.locator(".project-switch summary").click()
        header.get_by_role("button", name="Mic gain A/B").click()
    expect(page.get_by_role("status").filter(has_text="The Bench is cleared")).to_be_visible(timeout=10_000)
    expect(page.get_by_role("region", name="Guided run", exact=True)).to_be_visible()
    page.get_by_label("Device options").evaluate("element => element.closest('details')?.removeAttribute('open')")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "the page scrolls sideways"


def bench_results_scene(page: Page, server: DemoServer) -> None:
    """A run just stopped and shown: the run header names it and holds Re-analyse and New run."""
    _default_project(page, server)
    record_and_show(page, server, 4)
    expect(page.get_by_role("region", name="This run", exact=True)).to_be_visible()
    expect(page.get_by_role("region", name="Results", exact=True).locator("tbody tr").first).to_be_visible(
        timeout=20_000
    )
    expect(page.locator(".run-progress")).to_have_count(0, timeout=30_000)
    dismiss_toast(page)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "the page scrolls sideways"


def viewer_other_scene(page: Page, server: DemoServer) -> None:
    """A Default-project run opened while Mic gain A/B is selected: the amber frame and Switch to ..."""
    _default_project(page, server)
    row = server.record_run(4, "Squelch check")
    server.api("POST", "/api/projects/current", {"id": "mic-gain-ab"})
    page.evaluate(f"location.hash = '#/runs?open=default/{row['id']}'")
    header = page.get_by_role("region", name="This run", exact=True)
    expect(header).to_have_class(re.compile(r"\bforeign\b"))
    expect(page.get_by_role("region", name="Results", exact=True).locator("tbody tr").first).to_be_visible(
        timeout=15_000
    )
    dismiss_toast(page)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "the page scrolls sideways"


def _two_project_runs(page: Page, server: DemoServer) -> None:
    """A run in Default and two in Mic gain A/B (selected), then the page on its Bench."""
    reset_run(server)
    if not server.runs():  # once per server: a later layout finds the library as the first one left it
        server.api("POST", "/api/projects/current", {"id": "default"})
        server.record_run(3, "Squelch check")
    server.api("POST", "/api/projects/current", {"id": "mic-gain-ab"})
    if len(server.runs()) < 3:
        server.record_run(3, "Mic gain LOW")
        server.record_run(3, "Mic gain HIGH")
    page.reload()
    expect(page.get_by_role("navigation", name="Views")).to_be_visible(timeout=10_000)


def _runs_page(page: Page, address: str) -> None:
    page.evaluate("hash => { location.hash = hash; }", address)
    runs = page.get_by_role("region", name="Runs", exact=True)
    expect(runs.locator("tr[data-run], article.run-card").first).to_be_visible(timeout=10_000)
    dismiss_toast(page)
    page.evaluate("document.fonts.ready.then(() => true)")


def runs_this_project_scene(page: Page, server: DemoServer) -> None:
    """Runs on the selected project: the title links, the kind chips, the scope links with their counts."""
    _two_project_runs(page, server)
    _runs_page(page, "#/runs")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "the page scrolls sideways"


def runs_all_projects_scene(page: Page, server: DemoServer) -> None:
    """Runs on All projects with a row's ⋯ menu open: project chips outlined (selected) and filled (other)."""
    _two_project_runs(page, server)
    _runs_page(page, "#/runs?scope=all")
    runs = page.get_by_role("region", name="Runs", exact=True)
    runs.locator("tr[data-run], article.run-card").first.get_by_label(re.compile("^More for")).click()
    expect(runs.get_by_role("button", name="Rename…")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "the page scrolls sideways"


def phone_header_scene(page: Page, server: DemoServer) -> None:
    """The phone header showing the project, its menu open to switch."""
    _default_project(page, server)
    header = page.get_by_role("banner")
    header.locator(".project-name").click()
    expect(header.locator(".project-menu")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "the page scrolls sideways"


def _project(page: Page, server: DemoServer, project: str) -> None:
    """Start a layout on `project` with nothing recording; the switch notice an earlier layout's project leaves is
    dismissed so it does not sit in the picture."""
    reset_run(server)
    if next(row for row in server.api("GET", "/api/projects") if row["current"])["id"] == project:
        return
    server.api("POST", "/api/projects/current", {"id": project})
    notice = page.get_by_role("status").filter(has_text="The Bench is cleared")
    expect(notice).to_be_visible(timeout=10_000)
    notice.get_by_role("button", name="Dismiss").click()


def _settled(page: Page) -> None:
    page.evaluate("document.fonts.ready.then(() => true)")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "the page scrolls sideways"


def strip_guided_scene(page: Page, server: DemoServer) -> None:
    """ON AIR mid guided run: the strip heads the Live column and names the timeline and step."""
    _project(page, server, "mic-gain-ab")
    start_timeline(page)
    band = page.get_by_role("region", name="Recording status")
    # The phone's small banner carries no run name; the Steps card has it.
    expect(band).to_contain_text("step 1 of 7" if page.viewport_size["width"] > 700 else "LISTENING", timeout=10_000)
    time.sleep(5)
    _settled(page)


def run_auto_advance_scene(page: Page, server: DemoServer) -> None:
    """A key-up prompt that moves on by itself: its key-up heard, "Moving on in 1.x s" counting down, with Hold."""
    _project(page, server, "auto-advance")
    start_timeline(page)
    card = page.get_by_role("region", name="Run steps")
    expect(card.get_by_text("Moving on in")).to_be_visible(timeout=15_000)
    dismiss_toast(page)
    _settled(page)


def auto_advance_project(scratch: Path) -> Path:
    """The mic gain project with one timeline whose prompt and timer move on by themselves."""
    folder = scratch / "auto-advance"
    shutil.copytree(_MIC_GAIN, folder)
    manifest = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    manifest.update(id="auto-advance", name="Auto-advance", timelines={"auto": "timelines/auto.json"})
    (folder / "project.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (folder / "timelines" / "ab.json").unlink()
    steps = [
        {"id": "low", "block": "set-tags", "text": "Mic gain LOW", "silent": True, "tags": {"mic_gain": "low"}},
        {
            "id": "key1",
            "block": "prompt",
            "group": "Key-up 1",
            "text": "Key up and say your callsign",
            "hint": "The step moves on by itself 1.9 s after the key-up.",
            "expect": {"keyups": 1},
            "auto_advance": True,
            "advance_after_s": 1.9,
        },
        {
            "id": "rest",
            "block": "timer",
            "text": "Let the receiver settle",
            "seconds": 5,
            "auto_start": True,
            "auto_advance": True,
        },
        {"id": "key2", "block": "prompt", "text": "Key up again", "expect": {"keyups": 1}},
    ]
    timeline = {"name": "Auto-advance", "frequency": "dig", "recording": {"from": "start"}, "steps": steps}
    (folder / "timelines" / "auto.json").write_text(json.dumps(timeline, indent=2), encoding="utf-8")
    return folder


def strip_free_scene(page: Page, server: DemoServer) -> None:
    """A free run: the strip, the Free run card and no form."""
    _project(page, server, "default")
    server.start_run("Free run")
    expect(page.get_by_role("region", name="Free run", exact=True)).to_contain_text("Key up when you are ready")
    time.sleep(5)
    _settled(page)


def strip_ended_scene(page: Page, server: DemoServer) -> None:
    """An aborted guided run: its card offers Show results."""
    _project(page, server, "mic-gain-ab")
    start_timeline(page)
    expect(page.get_by_role("region", name="Run steps")).to_be_visible(timeout=10_000)
    time.sleep(4)
    server.stop_run()
    card = page.get_by_role("region", name="Run steps")
    expect(card.get_by_role("button", name="Show results")).to_be_enabled(timeout=60_000)
    _settled(page)


def strip_runs_view_scene(page: Page, server: DemoServer) -> None:
    """The slim line on Runs while a run records."""
    _project(page, server, "default")
    server.start_run("Free run")
    time.sleep(3)
    page.evaluate("hash => { location.hash = hash; }", "#/runs")
    band = page.get_by_role("region", name="Recording status")
    expect(band).to_contain_text("Back to the Bench" if page.viewport_size["width"] > 700 else "REC", timeout=10_000)
    _settled(page)


def phone_recording_scene(page: Page, server: DemoServer) -> None:
    """The phone while recording: the small banner over the FFT preview, the card, the markers row and the pins line.
    (The desktop pages show the same free run on the Bench.)"""
    _project(page, server, "mic-gain-ab")
    start_timeline(page)
    expect(page.get_by_role("region", name="Run steps")).to_be_visible(timeout=10_000)
    time.sleep(6)
    _settled(page)


def pair_phone_scene(page: Page, server: DemoServer) -> None:
    """The Pair phone dialog. The scratch server listens on 127.0.0.1, so the dialog shows its "start with --lan"
    wording. The one-off token in the link text is hidden."""
    _default_project(page, server)
    if page.viewport_size["width"] <= 700:  # a phone has no Pair phone button; its device menu holds the rest
        page.get_by_label("Device options").click()
        return
    page.get_by_role("button", name="Pair phone").click()
    dialog = page.get_by_role("dialog", name="Pair phone")
    expect(dialog.locator("a.pair-url")).to_be_visible(timeout=10_000)
    dialog.locator("a.pair-url").evaluate("link => { link.textContent = link.textContent.replace(/t=.*/, 't=...'); }")
    _settled(page)


def project_menu_scene(page: Page, server: DemoServer) -> None:
    """The project list open. A project's folder is shown as a short example path, not the machine's own."""
    _default_project(page, server)
    page.get_by_role("banner").locator(".project-switch summary").click()
    menu = page.get_by_role("banner").locator(".project-menu")
    expect(menu.get_by_role("button", name="Mic gain A/B")).to_be_visible(timeout=10_000)
    menu.locator("small").evaluate_all(
        "items => items.forEach(item => { if (item.textContent.startsWith('/')) item.textContent = '~/projects/mic-gain-ab'; })"
    )
    _settled(page)


def runs_open_own_scene(page: Page, server: DemoServer) -> None:
    """A run of the selected project opened from Runs: results on the left, the run header with Re-analyse."""
    _two_project_runs(page, server)
    _runs_page(page, "#/runs")
    runs = page.get_by_role("region", name="Runs", exact=True)
    runs.get_by_role("link", name="Mic gain HIGH").first.click()
    expect(page.get_by_role("region", name="Results", exact=True).locator("tbody tr").first).to_be_visible(
        timeout=15_000
    )
    expect(page.get_by_text("not live")).to_be_visible()
    dismiss_toast(page)
    _settled(page)


# Scenes for the interface review: run on the two-key-ups test source with the mic-gain project, in four layouts.
UI_SCENES = {
    "guided-ready": guided_ready_scene,
    "pair-phone": pair_phone_scene,
    "project-menu": project_menu_scene,
    "runs-open-own": runs_open_own_scene,
    "project-switch": project_switch_scene,
    "bench-results": bench_results_scene,
    "viewer-other": viewer_other_scene,
    "runs-this-project": runs_this_project_scene,
    "runs-all-projects": runs_all_projects_scene,
    "phone-header": phone_header_scene,
    "strip-guided": strip_guided_scene,
    "strip-free": strip_free_scene,
    "strip-ended": strip_ended_scene,
    "strip-runs-view": strip_runs_view_scene,
    "phone-recording": phone_recording_scene,
    "run-auto-advance": run_auto_advance_scene,
}
_UI_SCENARIO = _ROOT / "scenarios" / "two-keyups.json"
_MIC_GAIN = _ROOT / "tests" / "fixtures" / "projects" / "mic-gain-ab"
_UI_LAYOUTS = (
    ("desktop-light.png", 1440, 900, "light"),
    ("desktop-dark.png", 1440, 900, "dark"),
    ("phone.png", 390, 844, "light"),
    ("phone-dark.png", 390, 844, "dark"),
)

_LAYOUTS = (
    ("desktop-light.png", 1440, 900, "light"),
    ("desktop-dark.png", 1440, 900, "dark"),
    ("phone.png", 390, 844, "light"),
)
_PHONE_LAYOUTS = (("phone.png", 390, 844, "light"), ("phone-dark.png", 390, 844, "dark"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "scene",
        choices=[
            *SCENES,
            *TLS_SCENES,
            *LIVE_SCENES,
            *FIXTURE_SCENES,
            *EYE_SCENES,
            *DEMO_SCENES,
            *PHONE_SCENES,
            *PROJECT_SCENES,
            *VERDICT_SCENES,
            *RESULTS_SCENES,
            *UI_SCENES,
        ],
    )
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    busy = args.scene == "dongle-busy"
    with (
        TemporaryDirectory(prefix="sdr-workbench-projects-") as scratch,
        start_server(
            demo_fail="busy" if busy else None,
            demo_anthropic_line=args.scene.startswith("screen-log")
            or args.scene in ("screen-capture-phone", "screen-review-phone"),
            demo_iq=_scene_iq(args.scene, Path(scratch)),
            demo_scenario=_UI_SCENARIO if args.scene in UI_SCENES else None,
            projects=(
                (_MIC_GAIN, *_scene_projects(args.scene, Path(scratch)))
                if args.scene in UI_SCENES
                else _scene_projects(args.scene, Path(scratch))
            ),
            tls=args.scene in TLS_SCENES,
            config=(
                _DECODER_SCENES[args.scene](Path(scratch))
                if args.scene in _DECODER_SCENES
                else SCENE_CONFIG.get(args.scene)
            ),
        ) as server,
        sync_playwright() as playwright,
    ):
        if args.scene == "recording" or busy:
            server.start_run()
        if args.scene == "recording":
            time.sleep(3)
        browser = playwright.chromium.launch(channel="chrome")
        try:
            layouts = (
                _PHONE_LAYOUTS if args.scene in PHONE_SCENES else _UI_LAYOUTS if args.scene in UI_SCENES else _LAYOUTS
            )
            for name, width, height, scheme in layouts:
                mobile = name.startswith("phone")
                page = browser.new_page(
                    viewport={"width": width, "height": height},
                    color_scheme=scheme,
                    is_mobile=mobile,
                    has_touch=mobile,
                    ignore_https_errors=server.tls,
                )
                try:
                    errors = watch_errors(page)
                    if args.scene in TLS_SCENES:
                        page.add_init_script(FORCE_INSECURE_CONTEXT)
                    if args.scene in PHONE_SCENES:
                        _fake_camera().install_fake_camera(page, **PHONE_CAMERA.get(args.scene, {}))
                    if args.scene == "recording-gaps":
                        page.route("**/api/runs/current", lambda route: route.fulfill(json=_RUN_WITH_GAPS))
                    open_shell(page, server)
                    page.evaluate("document.fonts.ready.then(() => true)")
                    if args.scene in LIVE_SCENES:
                        # Each layout gets its own run, so the burst always starts from the same point.
                        for _ in range(3):
                            LIVE_SCENES[args.scene](page, server)
                            page.screenshot(path=args.out / name)
                            valid = live_shot_is_valid(page, on_air=args.scene == "live-on-air")
                            server.stop_run()
                            if valid:
                                break
                        else:
                            raise RuntimeError(f"{name}: the burst ended before the screenshot, three times")
                    elif args.scene in (
                        every := {
                            **TLS_SCENES,
                            **FIXTURE_SCENES,
                            **EYE_SCENES,
                            **DEMO_SCENES,
                            **PHONE_SCENES,
                            **PROJECT_SCENES,
                            **VERDICT_SCENES,
                            **RESULTS_SCENES,
                            **UI_SCENES,
                        }
                    ):
                        every[args.scene](page, server)
                        page.screenshot(path=args.out / name)
                    else:
                        SCENES[args.scene](page)
                        page.screenshot(path=args.out / name)
                    quiet = QUIET_SCENES.get(args.scene)
                    errors = [
                        error
                        for error in errors
                        if not (quiet(error) if callable(quiet) else error.startswith(quiet or ()))
                    ]
                    if errors:
                        raise RuntimeError(f"{name}: browser logged errors\n" + "\n".join(errors))
                finally:
                    page.close()
        finally:
            browser.close()


if __name__ == "__main__":
    main()
