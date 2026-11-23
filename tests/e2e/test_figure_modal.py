import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import (
    _scene_projects,
    action_card_scene,
    cards_drawn,
    cards_scene,
    open_eye_keyup,
    open_shell,
    start_demo_timeline,
    start_server,
    take3_iq,
    watch_errors,
)

pytestmark = pytest.mark.e2e

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}

# The modal's canvas holds more than one colour (a drawn plot, not a blank bitmap).
DRAWN_JS = """() => {
  const c = document.querySelector("dialog[open] canvas");
  if (!c || c.width < 4) return false;
  const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
  const seen = new Set();
  for (let i = 0; i < d.length; i += 4) { seen.add(d[i] << 16 | d[i + 1] << 8 | d[i + 2]); if (seen.size > 3) return true; }
  return false;
}"""


def modal(page):
    return page.get_by_role("dialog")


def width(locator):
    return locator.evaluate("node => node.getBoundingClientRect().width")


def test_a_card_plot_opens_larger_redrawn_and_the_arrows_step_between_the_cards_figures(browser, tmp_path):
    with start_server(projects=_scene_projects("cards", tmp_path)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            cards_scene(page, server)
            demo = page.locator('.inspector [data-analyser="card_demo"]')
            plot = demo.locator('.acard-plot[data-series="response"]')
            small = width(plot.locator("canvas"))
            # Clicking the figure opens it; the title and subtitle name the figure, the analyser and the key-up.
            plot.locator("canvas").click()
            expect(modal(page)).to_be_visible()
            expect(modal(page).get_by_role("heading", name="response")).to_be_visible()
            expect(modal(page)).to_contain_text("card_demo · key-up")
            page.wait_for_function(DRAWN_JS)
            assert width(modal(page).locator("canvas")) > small * 1.8
            # The card's figures in page order: two plots and a density, then two pictures; the arrows step through.
            count = demo.locator("[data-enlarge]").count()
            assert count >= 4, count
            expect(modal(page).locator(".figure-count")).to_contain_text(f" of {count}")
            first = modal(page).get_by_role("heading").inner_text()
            page.keyboard.press("ArrowRight")
            assert modal(page).get_by_role("heading").inner_text() != first
            page.keyboard.press("ArrowLeft")
            expect(modal(page).get_by_role("heading")).to_have_text(first)
            # A picture shows an <img> with the original beside it.
            while modal(page).locator("img").count() == 0:
                page.keyboard.press("ArrowRight")
            expect(modal(page).get_by_role("link", name="Open original")).to_have_attribute(
                "href", re.compile(r"/api/.+\.(png|svg)")
            )
            assert modal(page).locator("img").evaluate("node => node.complete && node.naturalWidth > 0")
            # Esc closes it and focus goes back to the figure's enlarge button.
            page.keyboard.press("Escape")
            expect(modal(page)).to_have_count(0)
            expect(page.locator(":focus")).to_have_attribute("aria-label", "Enlarge response")
            assert not errors
        finally:
            page.close()


def test_the_enlarge_button_opens_by_keyboard_and_a_backdrop_click_closes(browser, tmp_path):
    with start_server(projects=_scene_projects("cards", tmp_path)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            open_shell(page, server)
            cards_scene(page, server)
            cards_drawn(page)
            button = page.locator('.inspector [data-analyser="card_demo"] .enlarge').first
            button.focus()
            page.keyboard.press("Enter")
            expect(modal(page)).to_be_visible()
            page.mouse.click(5, 5)  # on the backdrop
            expect(modal(page)).to_have_count(0)
            expect(button).to_be_focused()
        finally:
            page.close()


def test_an_open_modal_keeps_enter_s_and_r_from_the_run_column_behind_it(browser):
    with start_server() as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            open_shell(page, server)
            card = start_demo_timeline(page, server)
            expect(card).to_contain_text("Radio A is the transmitter")
            # The page's own dialog opened empty is enough: the Bench keys look for any open <dialog>.
            page.evaluate("document.querySelector('dialog.figure-dialog').showModal()")
            for key in ("Enter", "s", "r", "Enter"):
                page.keyboard.press(key)
            page.evaluate("document.querySelector('dialog.figure-dialog').close()")
            page.wait_for_timeout(500)
            expect(card).to_contain_text("Radio A is the transmitter")
            # With it closed again, Enter does advance the step.
            page.keyboard.press("Enter")
            expect(card.get_by_text("Radio A is the transmitter")).to_have_count(0)
        finally:
            page.close()


def test_the_eye_cards_figures_open_larger_and_the_phone_gets_a_full_screen_modal(browser, tmp_path):
    with start_server(demo_iq=take3_iq(tmp_path / "take3.u8")) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            open_eye_keyup(page, server, 0, canvases=5)
            card = page.get_by_role("region", name="Eye diagram")
            response = card.locator("figure.eye-plot", has_text="H(f)")
            small = width(response.locator("canvas"))
            page.get_by_role("button", name="Enlarge H(f), the FM path").click()
            expect(modal(page).get_by_role("heading", name="H(f), the FM path")).to_be_visible()
            expect(modal(page)).to_contain_text("fsk4 · key-up")
            page.wait_for_function(DRAWN_JS)
            assert width(modal(page).locator("canvas")) > small * 1.5
            # Three eyes, the histogram and H(f): five figures, stepped in page order.
            expect(modal(page).locator(".figure-count")).to_have_text("5 of 5")
            page.keyboard.press("ArrowLeft")
            expect(modal(page).get_by_role("heading")).to_have_text("Symbol histogram (matched)")
            page.keyboard.press("Escape")
            expect(modal(page)).to_have_count(0)
            assert not errors
        finally:
            page.close()
        phone = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
        try:
            open_shell(phone, server)
            open_eye_keyup(phone, server, 0, canvases=3)
            phone.get_by_role("button", name="Enlarge H(f), the FM path").click()
            expect(modal(phone)).to_be_visible()
            box = modal(phone).bounding_box()
            assert box["width"] >= PHONE["width"] - 1 and box["height"] >= PHONE["height"] - 1, box
            phone.get_by_role("button", name="Close").last.click()
            expect(modal(phone)).to_have_count(0)
        finally:
            phone.close()


def test_a_results_action_picture_opens_in_the_modal(browser):
    with start_server() as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            open_shell(page, server)
            action_card_scene(page, server)
            card = page.locator('[data-analyser="demo_chain"]')
            card.get_by_role("button", name="Enlarge demo_chain/response.png").click()
            expect(modal(page).get_by_role("heading", name="response.png")).to_be_visible()
            assert modal(page).locator("img").evaluate("node => node.complete && node.naturalWidth > 0")
            page.keyboard.press("Escape")
            expect(modal(page)).to_have_count(0)
        finally:
            page.close()
