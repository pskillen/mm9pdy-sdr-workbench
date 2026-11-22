import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import (
    EYES_DRAWN_JS,
    inspect_keyup,
    open_shell,
    record_and_show,
    start_server,
    take3_iq,
    wait_for_eyes,
    watch_errors,
)
from tests.conftest import FIXTURES

pytestmark = pytest.mark.e2e

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}


@pytest.fixture
def take3_server(tmp_path):
    with start_server(demo_iq=take3_iq(tmp_path / "take3.u8")) as server:
        yield server


@pytest.fixture
def voice_server():
    with start_server(demo_iq=FIXTURES / "uv5r-131941.u8") as server:
        yield server


def card(page):
    return page.get_by_role("region", name="Eye diagram")


def figure(page, key):
    """The matched (alpha 0.5) column of one row of the figures table, as a number."""
    text = card(page).locator(f"tr[data-figure={key}] td.is-matched").inner_text()
    return float(text.replace(",", "").replace("−", "-"))


def open_row(page, server, index, *, seconds=4.8):
    results = record_and_show(page, server, seconds)
    rows = results.locator("tbody tr")
    expect(rows.first).to_be_visible(timeout=10_000)
    inspect_keyup(page, results, rows.nth(index))
    return results, rows


def test_the_burst_shows_three_drawn_eyes_the_figures_and_the_m17_decode(browser, take3_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, take3_server)
        open_row(page, take3_server, 0)
        expect(card(page)).to_be_visible(timeout=10_000)
        # Three eyes, the histogram and H(f): five canvases, each drawn.
        wait_for_eyes(page, 5)
        assert page.evaluate(f"({EYES_DRAWN_JS})()") == [True] * 5
        assert page.locator(".inspector .eye-panel .eye-view canvas").count() == 3
        assert abs(figure(page, "outer_hz") - 2402) <= 20
        assert abs(figure(page, "inner_hz") - 803) <= 20
        assert abs(figure(page, "eye_open") - 0.98) <= 0.03
        expect(card(page).locator(".eye-headline")).to_contain_text("±2,402 / ±803 Hz")
        expect(card(page)).to_contain_text("MM9PDY → @ALL")
        expect(card(page)).to_contain_text("LSF CRC ok")
        expect(card(page).locator(".eye-ber")).to_contain_text("Pre-FEC BER")
        expect(card(page).locator(".eye-ber")).to_have_attribute("title", re.compile("Frames it could not decode"))
        for name in ("Raw eye", "Matched eye, RRC alpha 0.5", "RRC alpha 0.2 eye"):
            expect(page.locator(f'.eye-panel canvas[aria-label^="{name}"]')).to_have_count(1)
        # The existing inspector counts are untouched by the card.
        assert page.locator(".inspector .tile").count() == 6
        assert page.locator(".inspector .lanes canvas").count() == 6
        assert not errors, errors
    finally:
        page.close()


def test_the_preamble_alone_reads_in_preamble_mode_with_the_t5_rule(browser, take3_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, take3_server)
        open_row(page, take3_server, 1)
        expect(card(page)).to_be_visible(timeout=10_000)
        expect(card(page).locator(".eye-mode")).to_have_text("Preamble")
        assert page.locator(".inspector .eye-panel .eye-view").count() == 0
        figures = card(page).locator(".eye-preamble-figures")
        expect(figures).to_contain_text("Raw peak")
        expect(figures).to_contain_text("3.49 kHz")
        expect(figures).to_contain_text("2.41 kHz")
        expect(card(page).locator(".eye-rule")).to_contain_text("Read the outer deviation from RMS or Matched")
        expect(card(page).locator(".eye-rule")).to_contain_text("3.4 kHz")
        expect(card(page)).to_contain_text("No M17 sync")
        wait_for_eyes(page, 1)  # the histogram only: no eyes and no H(f)
        assert not errors, errors
    finally:
        page.close()


def test_a_voice_key_up_has_no_eye_card(browser, voice_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, voice_server)
        results = record_and_show(page, voice_server, 13)
        rows = results.locator("tbody tr")
        expect(rows).to_have_count(2)
        inspect_keyup(page, results, rows.nth(0))
        expect(page.get_by_role("region", name="Decode")).to_be_visible()
        expect(card(page)).to_have_count(0)
        assert not errors, errors
    finally:
        page.close()
