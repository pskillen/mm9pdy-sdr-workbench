"""A run with no key-ups still shows the whole capture: the overview strip and the detector's lanes."""

import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, record_and_show, start_server, watch_errors
from workbench.sdk import synthetic

pytestmark = pytest.mark.e2e
DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}


@pytest.fixture(scope="module")
def noise_server(tmp_path_factory):
    iq = tmp_path_factory.mktemp("no-keyups") / "noise.u8"
    synthetic.noise(6, sigma=0.7, seed=31).tofile(iq)
    with start_server(demo_iq=iq) as server:
        yield server


@pytest.mark.parametrize("viewport", [DESKTOP, PHONE], ids=["desktop", "phone"])
def test_no_keyups_shows_the_capture(browser, noise_server, viewport):
    page = browser.new_page(viewport=viewport, is_mobile=viewport is PHONE, has_touch=viewport is PHONE)
    try:
        errors = watch_errors(page)
        open_shell(page, noise_server)
        results = record_and_show(page, noise_server, 3)
        expect(results.get_by_text("No key-ups found in this recording.")).to_be_visible(timeout=10_000)
        expect(page.locator(".overview")).to_be_visible()
        view = page.locator(".capture-view")
        expect(view).to_be_visible()
        expect(view.locator(".lane canvas")).to_have_count(5)
        expect(view.locator(".tile-label")).to_have_text(["Floor", "Threshold", "Peak SNR", "Length"])
        expect(view.get_by_text("Floor taken from the whole capture.")).to_be_visible()
        expect(results.get_by_role("group", name=re.compile("Step through key-ups"))).to_have_count(0)
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert errors == []
    finally:
        page.close()
