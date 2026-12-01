import os
import re
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright

from scripts.demo_shot import (
    DemoServer,
    inspect_keyup,
    open_shell,
    record_and_show,
    start_server,
    watch_errors,
)
from tests.e2e.prefix_proxy import prefix_proxy
from workbench import tls

pytestmark = pytest.mark.e2e

NAME = "wb.example.test"  # resolved to this machine by the browser flag below, never by DNS


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch(
            channel="chrome", args=[f"--host-resolver-rules=MAP {NAME} 127.0.0.1", "--ignore-certificate-errors"]
        )
        try:
            yield instance
        finally:
            instance.close()


@contextmanager
def published(tmp_path, **config):
    """A demo workbench behind the prefix-stripping proxy: yields (proxy, the server as the browser sees it)."""
    files = tls.ensure(tmp_path / "proxy", "127.0.0.1")
    with prefix_proxy("/sdr/", files.cert, files.key) as proxy:
        public = f"https://{NAME}:{proxy.port}/sdr"
        with start_server(config={"public_url": f"{public}/", **config}) as server:
            proxy.upstream = urlsplit(server.base_url).port
            # `server` keeps talking to the workbench directly; the browser gets the public address.
            seen = DemoServer(public, server.cli, server.data)
            yield proxy, server, seen


def shot(page, name):
    """Save a picture for a human to look at, when `PUBLIC_URL_SHOTS` names a folder."""
    if folder := os.environ.get("PUBLIC_URL_SHOTS"):
        page.screenshot(path=Path(folder) / f"{name}.png")


def test_the_page_works_under_a_stripped_base_path(browser, tmp_path):
    with published(tmp_path) as (proxy, server, seen):
        context = browser.new_context(ignore_https_errors=True, viewport={"width": 1400, "height": 900})
        try:
            page = context.new_page()
            errors = watch_errors(page)
            open_shell(page, seen)  # pairs, lands on /sdr/ and waits for the websocket to connect
            assert "WS /api/ws" in proxy.forwarded
            (cookie,) = context.cookies()
            assert (cookie["name"], cookie["path"], cookie["secure"]) == ("wb", "/sdr/", True)

            # Recording drives the socket both ways; results, lanes and the clip come back through the base path.
            record = record_and_show(page, _Recorder(server), 12)
            inspect_keyup(page, record, record.locator("tbody tr").first)
            audio = page.get_by_role("region", name="Inspector", exact=True).locator("audio")
            audio.evaluate("node => { node.load(); }")
            page.wait_for_function("() => document.querySelector('audio').readyState > 0")
            shot(page, "bench")

            record.get_by_text("Export", exact=True).click()
            with page.expect_download() as download:
                record.get_by_role("link", name=re.compile("results", re.IGNORECASE)).click()
            assert download.value.path().read_bytes()[:1] == b"{"

            page.get_by_role("button", name="Pair phone").click()
            dialog = page.get_by_role("dialog", name="Pair phone")
            expect(dialog.get_by_role("link")).to_have_attribute(
                "href", re.compile(rf"^https://{NAME}:{proxy.port}/sdr/\?t=[0-9a-f]{{32}}$")
            )
            page.wait_for_function("() => document.querySelector('img.pair-code')?.naturalWidth > 0")
            expect(dialog.get_by_text("Scan this code with your phone")).to_be_visible()
            dialog.get_by_role("button", name="Close").click()

            for view, region in (("runs", "Runs"), ("catalog", "Catalog"), ("project", "Project")):
                page.get_by_role("navigation", name="Views").get_by_role("link", name=region, exact=True).click()
                expect(page).to_have_url(f"{seen.base_url}/#/{view}")
                page.wait_for_load_state("networkidle")
                shot(page, view)
            page.reload()
            expect(page.get_by_text("Connected: this browser")).to_be_visible()

            keys = page.evaluate("Object.keys(localStorage)")
            assert all(key.startswith("sdr-workbench.") for key in keys), keys
            assert proxy.outside == []
            assert errors == []
        finally:
            context.close()


def test_with_auth_off_the_public_page_needs_no_pairing(browser, tmp_path):
    """The gateway's sign-in is the only one: the page opens without a token and offers no pairing there."""
    with published(tmp_path, auth="off") as (proxy, _server, seen):
        context = browser.new_context(ignore_https_errors=True, viewport={"width": 1400, "height": 900})
        try:
            page = context.new_page()
            errors = watch_errors(page)
            page.goto(f"{seen.base_url}/")
            expect(page.get_by_role("status").filter(has_text="Connected: this browser")).to_be_visible(timeout=10_000)
            assert context.cookies() == []
            expect(page.get_by_role("button", name="Pair phone")).to_have_count(0)
            shot(page, "auth-off")

            page.get_by_label("Device options").click()
            page.get_by_role("button", name="Forget all devices").click()
            confirmation = page.get_by_role("dialog", name="Forget all devices")
            expect(confirmation.get_by_text("only affects local browsers and scripts")).to_be_visible()
            confirmation.get_by_role("button", name="Forget all devices").click()
            expect(confirmation).to_be_hidden()
            page.wait_for_timeout(1500)  # the hub checks the token every second
            expect(page.get_by_role("status").filter(has_text="Connected: this browser")).to_be_visible()
            assert proxy.outside == []
            assert errors == []
        finally:
            context.close()


class _Recorder:
    """The direct server, for the helpers that start and stop a run with the token."""

    def __init__(self, server):
        self.start_run = server.start_run
        self.stop_run = server.stop_run
