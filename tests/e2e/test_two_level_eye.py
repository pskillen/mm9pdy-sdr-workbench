"""The fsk2 Decode panel and a text card show their two eyes, figures and histogram without opening a disclosure."""

import pytest
from playwright.sync_api import expect

from scripts import demo_shot
from scripts.demo_shot import inspector_fsk_scene, open_shell, start_server, watch_errors

pytestmark = pytest.mark.e2e

VIEWPORTS = [{"width": 1440, "height": 900}, {"width": 390, "height": 844}]


def assert_eyes(block):
    expect(block.locator(".eye-view canvas")).to_have_count(2)
    expect(block.locator(".eye-view canvas").first).to_be_visible()
    expect(block.locator(".eye-view.is-matched")).to_contain_text("Decoder view (matched)")
    expect(block.locator(".eye-view .eye-caption").last).to_contain_text("open ")
    expect(block.locator(".eye-figures tr[data-figure=separation_hz]")).to_be_visible()
    expect(block.locator(".eye-plot canvas")).to_be_visible()
    expect(block.locator(".eye-unreliable")).to_have_count(0)


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_the_decode_panel_shows_its_eyes(browser, viewport):
    with start_server() as server:
        phone = viewport["width"] == 390
        page = browser.new_page(viewport=viewport, is_mobile=phone, has_touch=phone)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            inspector_fsk_scene(page, server)
            panel = page.get_by_role("region", name="Decode")
            assert_eyes(panel.locator("[data-block=fsk2-eyes]"))
            expect(panel.locator(".decode-eye")).to_contain_text("tones")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors, errors
        finally:
            page.close()


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_a_text_card_shows_its_eyes_up_front(browser, tmp_path, viewport):
    with start_server(demo_iq=demo_shot._scene_iq("inspector-text", tmp_path)) as server:
        phone = viewport["width"] == 390
        page = browser.new_page(viewport=viewport, is_mobile=phone, has_touch=phone)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            demo_shot.inspector_text_scene(page, server)
            card = page.locator("[data-card=text5rm]")
            assert_eyes(card.locator("[data-block=text5rm-eyes]"))
            expect(card.locator("[data-block=text5rm]")).to_contain_text("BAR")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors, errors
        finally:
            page.close()
