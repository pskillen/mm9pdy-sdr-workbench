import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import FORCE_INSECURE_CONTEXT, open_shell, start_server

pytestmark = pytest.mark.e2e


def test_the_certificate_banner_and_download_over_https(browser):
    with start_server(tls=True) as server:
        context = browser.new_context(ignore_https_errors=True)
        context.add_init_script(FORCE_INSECURE_CONTEXT)  # the banner rule forced on: this browser ignores errors
        try:
            page = context.new_page()
            open_shell(page, server)
            assert page.url.startswith("https://127.0.0.1:")
            banner = page.get_by_role("region", name="Workbench certificate")
            expect(banner).to_be_visible()
            expect(banner.get_by_text("Install the workbench certificate to use the camera")).to_be_visible()
            expect(banner.locator(".cert-print code").last).to_have_text(
                re.compile(r"^(?:[0-9A-F]{2}:){31}[0-9A-F]{2}$")
            )
            expect(banner.get_by_role("button", name="Dismiss")).to_have_count(0)  # not trusted: no dismissing
            with page.expect_download() as download:
                banner.get_by_role("link", name="Download certificate").click()
            path = download.value.path()
            assert download.value.suggested_filename == "sdr-workbench-ca.crt"
            assert path.read_bytes()[:1] == b"\x30"  # DER
            pem = context.request.get(f"{server.base_url}/api/tls/ca.pem")
            assert pem.ok
            assert pem.text().startswith("-----BEGIN CERTIFICATE-----")
            assert "PRIVATE" not in pem.text()
        finally:
            context.close()


def test_a_trusting_browser_gets_a_dismissable_hint_that_stays_dismissed(browser):
    with start_server(tls=True) as server:
        context = browser.new_context(ignore_https_errors=True)
        try:
            page = context.new_page()
            open_shell(page, server)
            banner = page.get_by_role("region", name="Workbench certificate")
            expect(banner).to_be_visible()
            expect(banner.get_by_text("This browser trusts the workbench certificate")).to_be_visible()
            banner.get_by_role("button", name="Dismiss").click()
            expect(banner).to_have_count(0)
            page.reload()
            expect(page.get_by_text("Connected: this browser")).to_be_visible()
            expect(page.get_by_role("region", name="Workbench certificate")).to_have_count(0)
        finally:
            context.close()


def test_no_banner_on_plain_http(browser):
    with start_server() as server:
        page = browser.new_page()
        try:
            open_shell(page, server)
            expect(page.get_by_role("region", name="Workbench certificate")).to_have_count(0)
        finally:
            page.close()
