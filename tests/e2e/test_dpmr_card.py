"""A dPMR key-up in the Inspector (a real cut of a DM-1701, on the demo source, never the dongle): the dPMR card's
lines and, with the owner's dPMR decoder set (a stand-in here), the Decoded voice row naming AMBE+2; without one, the
line pointing at the guide."""

import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import (
    DEMO_SCENES,
    dpmr_decoder_config,
    dpmr_iq,
    inspect_keyup,
    open_shell,
    record_and_show,
    start_server,
    watch_errors,
)

pytestmark = pytest.mark.e2e

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}


def test_with_a_decoder_the_card_has_the_ids_the_filter_and_the_voice_row(browser, tmp_path):
    with start_server(demo_iq=dpmr_iq(tmp_path / "dpmr.u8"), config=dpmr_decoder_config(tmp_path)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            DEMO_SCENES["inspector-dpmr"](page, server)
            card = page.get_by_role("region", name="dPMR", exact=True)
            block = card.locator("[data-block=dpmr]")
            expect(block).to_contain_text("voice, peer-to-peer")
            expect(block).to_contain_text("Frames 24 · control channel 24/24 passed · header 2/2 passed")
            expect(block).to_contain_text(
                "Signalling errors 0.55 % through the standard filter, 0.00 % through plain RRC"
            )
            expect(block).to_contain_text("this transmitter looks off standard (plain RRC pulse)")
            expect(block).to_contain_text("FEC BER")
            row = card.locator(".eye-voice")
            expect(row.locator(".eye-voice-line")).to_contain_text("AMBE+2")
            expect(row.get_by_role("button", name="Play the decoded voice")).to_be_visible()
            expect(card).not_to_contain_text("Set up a decoder")
            eyes = card.locator("[data-block=dpmr-eyes]")
            expect(eyes.locator(".eye-view canvas")).to_have_count(2)
            expect(eyes.locator(".eye-view.is-matched")).to_contain_text("dPMR filter (matched)")
            expect(eyes.locator(".eye-plot canvas")).to_be_visible()
            card.locator(".acard-compact summary").click()
            expect(card.locator(".acard-compact")).to_contain_text("dpmr_colour_code")
            # The player in the Inspector plays the decoded voice of this mode.
            audio = page.get_by_role("region", name="Inspector", exact=True).get_by_role("group", name="Audio player")
            expect(audio.locator("audio")).to_have_attribute("src", re.compile(r"/voice/1\.wav\?analyser=dpmr"))
            # Analyse as offers dpmr.
            choices = page.get_by_label("Analyse as", exact=True).locator("option")
            expect(choices.filter(has_text=re.compile("^dpmr$"))).to_have_count(1)
            assert not errors, errors
        finally:
            page.close()


def test_without_a_decoder_the_card_points_at_the_guide_and_fits_a_phone(browser, tmp_path):
    with start_server(demo_iq=dpmr_iq(tmp_path / "dpmr.u8")) as server:
        page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
        try:
            open_shell(page, server)
            results = record_and_show(page, server, 4)
            rows = results.locator("tbody tr")
            expect(rows.first).to_be_visible(timeout=10_000)
            inspect_keyup(page, results, rows.first)
            card = page.get_by_role("region", name="dPMR", exact=True)
            expect(card.locator("[data-block=dpmr]")).to_contain_text("colour code 1 (577577, group A)", timeout=15_000)
            expect(card).to_contain_text("Set up a decoder: see Voice decoder in the guide")
            expect(card.locator(".eye-voice")).to_have_count(0)
            eyes = card.locator("[data-block=dpmr-eyes]")
            expect(eyes.locator(".eye-view canvas")).to_have_count(2)
            for canvas in eyes.locator("canvas").all():
                box = canvas.bounding_box()
                assert box["x"] >= 0 and box["x"] + box["width"] <= PHONE["width"]
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        finally:
            page.close()
