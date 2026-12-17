"""The TEXT result is readable on desktop and phone."""

import re

import pytest
from playwright.sync_api import expect

from scripts import demo_shot
from scripts.demo_shot import open_shell, start_server, watch_errors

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
def test_k5_shared_message_card(browser, width):
    with start_server() as server:
        page = browser.new_page(viewport={"width": width, "height": 844})
        try:
            open_shell(page, server)
            page.evaluate("""async () => {
                const { h, render } = await import('preact');
                const { MessageCard } = await import('./static/views/message-card.js');
                const result = {name: "textk5", values: {textk5_text: "Radio", textk5_ok: true},
                    table: {columns: ["Text", "Bytes"], rows: [["Radio", "af".repeat(65)]]}};
                render(h(MessageCard, {mode: result.name, result, open: true}),
                    document.body.appendChild(document.createElement("div")));
            }""")
            card = page.locator(".textk5-card")
            expect(card.locator(".eye-m17-head")).to_contain_text('K5 · "Radio" · CRC ok')
            expect(card.locator("td[data-label=Text]")).to_have_text("Radio")
            assert card.locator(".acard-table").evaluate("el => el.scrollWidth <= el.clientWidth")
        finally:
            page.close()
