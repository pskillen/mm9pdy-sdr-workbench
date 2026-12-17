"""The TEXT result is readable on desktop and phone."""

import gzip
import re

import pytest
from playwright.sync_api import expect

from scripts import demo_shot
from scripts.demo_shot import inspect_keyup, open_shell, record_and_show, start_server, watch_errors
from tests.conftest import FIXTURES

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("viewport", [{"width": 1440, "height": 900}, {"width": 390, "height": 844}])
def test_text_card(browser, tmp_path, viewport):
    with start_server(demo_iq=demo_shot._scene_iq("inspector-text", tmp_path)) as server:
        phone = viewport["width"] == 390
        page = browser.new_page(viewport=viewport, is_mobile=phone, has_touch=phone)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            demo_shot.inspector_text_scene(page, server)
            decode = page.locator("tbody tr td.decode").filter(has_text="5RM").first
            expect(decode).to_contain_text("BAR")
            expect(decode).to_have_class(re.compile("decode-ok"))
            card = page.locator('[data-analyser="text5rm"]')
            expect(card.locator(".acard-table tbody tr")).to_have_count(1)
            expect(card).to_contain_text("BAR")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if phone:
                assert card.locator(".acard-table").evaluate("""el =>
                    el.offsetWidth > 0 && el.scrollWidth <= el.clientWidth &&
                    [...el.querySelectorAll("tbody td")].every(td =>
                        td.dataset.label && getComputedStyle(td, "::before").content !== "none")""")
            assert not errors, errors
        finally:
            page.close()


@pytest.mark.parametrize("width", [390, 1440])
def test_k5_shared_message_card(browser, tmp_path, width):
    path = tmp_path / "k5.u8"
    path.write_bytes(gzip.decompress((FIXTURES / "textk5-hello.u8.gz").read_bytes()))
    with start_server(demo_iq=path) as server:
        page = browser.new_page(
            viewport={"width": width, "height": 844}, is_mobile=width == 390, has_touch=width == 390
        )
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            results = record_and_show(page, server, max_s=3)
            # The first key-up is a short fragment. The second holds the complete HELLO packet.
            inspect_keyup(page, results, results.locator("tbody tr").nth(1))
            page.get_by_label("Analyse as", exact=True).select_option("textk5")
            page.locator(".choice-bar").get_by_role("button", name="Re-analyse").click()
            toast = page.get_by_role("status").filter(has_text="Results updated")
            expect(toast).to_be_visible(timeout=60_000)
            toast.get_by_role("button", name="Show").click()
            card = page.locator(".textk5-card")
            expect(card.locator(".eye-m17-head")).to_contain_text('K5 · "HELLO" · CRC ok', timeout=10_000)
            expect(card.locator(".eye-view")).to_have_count(2)
            details = card.locator("details.acard-compact")
            expect(details).to_have_js_property("open", True)
            for opened in (False, True):
                details.locator("summary").click()
                expect(details).to_have_js_property("open", opened)
            assert card.locator(".acard-table").evaluate("el => el.scrollWidth <= el.clientWidth")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors, errors
        finally:
            page.close()
