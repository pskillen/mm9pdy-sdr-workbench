"""DTMF Analyse as, Decode and Inspector on desktop and phone."""

import pytest
from playwright.sync_api import expect

from scripts import demo_shot
from scripts.demo_shot import open_shell, start_server, watch_errors

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("viewport", [{"width": 1440, "height": 900}, {"width": 390, "height": 844}])
def test_dtmf_card_and_decode(browser, tmp_path, viewport):
    with start_server(demo_iq=demo_shot._scene_iq("inspector-dtmf", tmp_path)) as server:
        phone = viewport["width"] == 390
        page = browser.new_page(viewport=viewport, is_mobile=phone, has_touch=phone)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            demo_shot.inspector_dtmf_scene(page, server)
            decode = page.locator("tbody tr td.decode").filter(has_text="DTMF D661D").first
            if phone:  # the phone layout hides the Decode column; the cell is still rendered
                expect(decode).to_be_attached()
            else:
                expect(decode).to_be_visible()
            card = page.locator('[data-analyser="dtmf"]')
            expect(card.locator(".acard-table tbody tr")).to_have_count(5)
            expect(card).to_contain_text("Twist (dB)")
            expect(card.get_by_role("link", name="Listen to FM audio above")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if phone:
                assert card.locator(".acard-table").evaluate("""el =>
                    el.offsetWidth > 0 && el.scrollWidth <= el.clientWidth &&
                    [...el.querySelectorAll("tbody td")].every(td =>
                        td.dataset.label && getComputedStyle(td, "::before").content !== "none")""")
            assert not errors, errors
        finally:
            page.close()


def test_dtmf_empty_and_error_cards(browser):
    with start_server() as server:
        page = browser.new_page()
        try:
            open_shell(page, server)
            page.evaluate("""async () => {
              const { h, render } = await import('preact');
              const { MessageCard } = await import('./static/views/message-card.js');
              for (const [id, result] of [
                ['empty', {name: 'dtmf', status: 'ok', values: {dtmf_digits: '', dtmf_count: 0}, notes: []}],
                ['failed', {name: 'dtmf', status: 'error', error: 'DTMF analysis failed', notes: []}],
              ]) {
                const mount = document.createElement('div'); mount.id = id; document.body.appendChild(mount);
                render(h(MessageCard, {mode: "dtmf", result}), mount);
              }
            }""")
            expect(page.locator("#empty")).to_contain_text("No DTMF found")
            expect(page.locator("#failed .acard-error")).to_contain_text("DTMF analysis failed")
        finally:
            page.close()
