"""An aborted guided run is one card on the Bench: the ended card with its actions, never that card with the Ready card
for the next guided run stacked under it."""

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import dismiss_toast, open_shell, start_demo_timeline, watch_errors

pytestmark = pytest.mark.e2e


def abort(page, server, stop_name):
    card = start_demo_timeline(page, server)
    card.get_by_role("button", name="Next", exact=True).click()
    expect(card.get_by_text("Key up on voice", exact=True)).to_be_visible(timeout=10_000)
    page.wait_for_timeout(2500)  # a few seconds of samples, so the ended card offers Analyse
    dismiss_toast(page)
    card.get_by_role("button", name=stop_name, exact=True).click()
    page.get_by_label("Why are you stopping?").fill("Radio B fell off the bench")
    page.get_by_role("button", name="Abort run", exact=True).click()
    expect(card.get_by_text("Run aborted", exact=True)).to_be_visible(timeout=10_000)
    return card


def test_an_aborted_run_shows_the_ended_card_alone_on_the_desktop(browser, server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, server)
        abort(page, server, "Abort…")
        page.wait_for_timeout(500)  # the Ready card, if it is going to appear, has by now
        expect(page.get_by_role("region", name="Run steps")).to_have_count(1)
        expect(page.get_by_role("region", name="Guided run")).to_have_count(0)
        expect(page.locator(".bench-column .run-panel")).to_have_count(1)
        expect(page.get_by_role("button", name="New run", exact=True)).to_have_count(1)  # the run header's, no second
        assert not errors, errors
    finally:
        page.close()


def test_on_a_phone_the_ended_card_has_its_own_new_run_that_brings_the_ready_card_back(browser, server):
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        open_shell(page, server)
        card = abort(page, server, "Stop")
        page.wait_for_timeout(500)
        expect(page.get_by_role("region", name="Guided run")).to_have_count(0)
        expect(page.locator(".bench-column .run-panel")).to_have_count(1)
        card.get_by_role("button", name="New run", exact=True).click()
        expect(page.get_by_role("region", name="Guided run")).to_be_visible(timeout=10_000)
        expect(page.get_by_role("region", name="Run steps")).to_have_count(0)
    finally:
        page.close()
