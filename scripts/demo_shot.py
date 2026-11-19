#!/usr/bin/env python3
"""Exercise a demo scene in system Chrome and save three screenshots."""

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import Request, urlopen

from playwright.sync_api import Page, Response, expect, sync_playwright

_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class DemoServer:
    base_url: str
    cli: tuple[str, ...]

    def token(self) -> str:
        return subprocess.check_output([*self.cli, "token"], text=True, timeout=5).strip()

    def pairing_url(self) -> str:
        return f"{self.base_url}/?{urlencode({'t': self.token()})}"

    def start_run(self) -> None:
        request = Request(
            f"{self.base_url}/api/runs",
            data=b'{"label":"Demo free run"}',
            headers={"Authorization": f"Bearer {self.token()}", "Content-Type": "application/json"},
        )
        with urlopen(request, timeout=5) as response:
            if response.status != 200:
                raise RuntimeError(f"Could not start demo recording (HTTP {response.status})")


@contextmanager
def start_server(*, demo_fail: str | None = None) -> Iterator[DemoServer]:
    with TemporaryDirectory(prefix="sdr-workbench-demo-") as directory:
        data = Path(directory)
        cli = (
            str(Path(sys.executable).with_name("sdr-workbench")),
            "--config",
            str(data / "config.json"),
            "--data",
            str(data),
        )
        command = [*cli, "serve", "--demo", "--lan", "127.0.0.1", "--port", "0"]
        env = os.environ.copy()
        env.pop("WORKBENCH_DEMO_FAIL", None)
        if demo_fail:
            env["WORKBENCH_DEMO_FAIL"] = demo_fail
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
                yield DemoServer(f"http://127.0.0.1:{state['port']}", cli)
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
SCENES = {
    "shell": idle,
    "idle": idle,
    "recording": recording,
    "dongle-busy": dongle_busy,
    "recording-gaps": recording_gaps,
}
_LAYOUTS = (
    ("desktop-light.png", 1440, 900, "light"),
    ("desktop-dark.png", 1440, 900, "dark"),
    ("phone.png", 390, 844, "light"),
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", choices=SCENES)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    busy = args.scene == "dongle-busy"
    with start_server(demo_fail="busy" if busy else None) as server, sync_playwright() as playwright:
        if args.scene == "recording" or busy:
            server.start_run()
        if args.scene == "recording":
            time.sleep(3)
        browser = playwright.chromium.launch(channel="chrome")
        try:
            for name, width, height, scheme in _LAYOUTS:
                mobile = name == "phone.png"
                page = browser.new_page(
                    viewport={"width": width, "height": height}, color_scheme=scheme, is_mobile=mobile, has_touch=mobile
                )
                try:
                    errors = watch_errors(page)
                    if args.scene == "recording-gaps":
                        page.route("**/api/runs/current", lambda route: route.fulfill(json=_RUN_WITH_GAPS))
                    open_shell(page, server)
                    SCENES[args.scene](page)
                    page.evaluate("document.fonts.ready.then(() => true)")
                    page.screenshot(path=args.out / name)
                    if errors:
                        raise RuntimeError(f"{name}: browser logged errors\n" + "\n".join(errors))
                finally:
                    page.close()
        finally:
            browser.close()


if __name__ == "__main__":
    main()
