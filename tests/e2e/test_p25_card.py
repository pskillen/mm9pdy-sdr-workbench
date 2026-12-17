"""A P25 key-up in the Inspector: the P25 card's lines and, with the owner's P25 decoder set (a stand-in here), the
Decoded voice row naming IMBE; without one, the line pointing at the guide. Runs on the demo source, never the dongle."""

import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import inspect_keyup, open_shell, p25_iq, record_and_show, start_server, watch_errors
from tests.decoder_helpers import fake_decoder, setting

pytestmark = pytest.mark.e2e

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}


def open_p25(page, server):
    open_shell(page, server)
    results = record_and_show(page, server, 3)
    rows = results.locator("tbody tr")
    expect(rows.first).to_be_visible(timeout=10_000)
    inspect_keyup(page, results, rows.first)
    card = page.get_by_role("region", name="P25", exact=True)
    expect(card.locator("[data-block=p25]")).to_contain_text("NAC 0x293", timeout=15_000)
    return card


def test_with_a_decoder_the_p25_card_has_the_call_and_the_voice_row(browser, tmp_path):
    script = fake_decoder(tmp_path, name="stand-in-p25", record=19)
    config = {"decoders": {"p25": setting(script, 30)}}
    with start_server(demo_iq=p25_iq(tmp_path / "p25.u8"), config=config) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            card = open_p25(page, server)
            block = card.locator("[data-block=p25]")
            expect(block).to_contain_text("group call TG 1001 from 1234567")
            expect(block).to_contain_text("clear")
            expect(block).to_contain_text("FEC BER")
            row = card.locator(".eye-voice")
            expect(row.locator(".eye-voice-line")).to_contain_text("IMBE")
            expect(row.get_by_role("button", name="Play the decoded voice")).to_be_visible()
            expect(card).not_to_contain_text("Set up a decoder")
            card.locator(".acard-compact summary").click()
            expect(card.locator(".acard-compact")).to_contain_text("p25_nac")
            # The eyes and the histogram are drawn up front, never again inside the disclosure.
            expect(card.locator(".acard-compact [data-density]")).to_have_count(0)
            expect(card.locator(".acard-compact [data-series=histogram]")).to_have_count(0)
            assert not errors, errors
        finally:
            page.close()


def test_without_a_decoder_the_card_points_at_the_guide_and_fits_a_phone(browser, tmp_path):
    with start_server(demo_iq=p25_iq(tmp_path / "p25.u8")) as server:
        page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
        try:
            card = open_p25(page, server)
            expect(card).to_contain_text("Set up a decoder: see Voice decoder in the guide")
            expect(card.locator(".eye-voice")).to_have_count(0)
            for canvas in card.locator("[data-block=p25-eyes] canvas").all():
                box = canvas.bounding_box()
                assert box["x"] >= 0 and box["x"] + box["width"] <= PHONE["width"]
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        finally:
            page.close()


def test_the_eyes_figures_and_histogram_show_without_opening_the_disclosure(browser, tmp_path):
    with start_server(demo_iq=p25_iq(tmp_path / "p25.u8")) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            card = open_p25(page, server)
            eyes = card.locator("[data-block=p25-eyes]")
            expect(eyes.locator(".eye-view canvas")).to_have_count(2)
            expect(eyes.locator(".eye-view canvas").first).to_be_visible()
            expect(eyes.locator("[data-view=c4fm]")).to_have_class(re.compile("is-matched"))
            expect(eyes.locator("[data-view=c4fm] .eye-title")).to_have_text("C4FM filter (matched)")
            expect(eyes.locator("canvas[aria-label*='levels ±']")).to_have_count(2)
            expect(eyes.locator("table.eye-figures tr[data-figure=outer_hz]")).to_be_visible()
            expect(eyes.locator("table.eye-figures th.is-matched")).to_have_text("C4FM filter")
            expect(eyes.locator("tr.is-unreliable")).to_have_count(0)
            expect(eyes.locator(".eye-plot canvas")).to_be_visible()
            expect(card.locator("details.acard-compact")).not_to_have_attribute("open", "")
            assert not errors, errors
        finally:
            page.close()


def test_a_closed_eye_is_flagged_and_draws_no_fitted_levels(browser, tmp_path):
    def closed(route):
        body = route.fetch().json()
        values = body["results"]["p25"]["values"]
        values["decisions_reliable"] = False
        values["decisions_reason"] = "The eye is too closed to trust the symbol decisions: its SNR is 3.0 dB."
        route.fulfill(json=body)

    with start_server(demo_iq=p25_iq(tmp_path / "p25.u8")) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            page.route("**/keyups/*", closed)
            card = open_p25(page, server)
            eyes = card.locator("[data-block=p25-eyes]")
            expect(eyes.locator(".eye-unreliable")).to_contain_text("Unreliable. The eye is too closed")
            expect(eyes.locator("canvas[aria-label*='levels not trusted']")).to_have_count(2)
            expect(eyes.locator("canvas[aria-label*='levels ±']")).to_have_count(0)
            expect(eyes.locator("tr.is-unreliable")).to_have_count(3)
            expect(eyes.locator(".eye-plot canvas")).to_be_visible()
            expect(card.locator("[data-block=p25]")).to_contain_text("levels unreliable, closed eye")
        finally:
            page.close()


def test_the_results_list_eye_cell_shows_the_p25_figures(browser, tmp_path):
    with start_server(demo_iq=p25_iq(tmp_path / "p25.u8")) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            open_shell(page, server)
            results = record_and_show(page, server, 3)
            expect(results.locator("thead th", has_text="Eye")).to_be_visible(timeout=10_000)
            column = results.locator("thead th").all_inner_texts().index("Eye")
            cell = results.locator("tbody tr").first.locator("td").nth(column)
            # The P25 matched-filter figures (about +-1800 / +-600 Hz), not the generic 4FSK eye's.
            expect(cell).to_contain_text(re.compile(r"±18\d\d / ±6\d\d"), timeout=10_000)
        finally:
            page.close()
