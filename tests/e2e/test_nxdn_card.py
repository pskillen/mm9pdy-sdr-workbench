"""An NXDN key-up in the Inspector: the NXDN card's lines and, with the owner's NXDN decoder set (a stand-in here), the
Decoded voice row naming AMBE+2; without one, the line pointing at the guide. Runs on the demo source, never the
dongle."""

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import inspect_keyup, nxdn_iq, open_shell, record_and_show, start_server, watch_errors
from tests.decoder_helpers import fake_decoder, setting

pytestmark = pytest.mark.e2e

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}


def open_nxdn(page, server, rate=48):
    open_shell(page, server)
    results = record_and_show(page, server, 3)
    rows = results.locator("tbody tr")
    expect(rows.first).to_be_visible(timeout=10_000)
    inspect_keyup(page, results, rows.first)
    card = page.get_by_role("region", name="NXDN", exact=True)
    expect(card.locator("[data-block=nxdn]")).to_contain_text(f"NXDN{rate} · RAN 1", timeout=15_000)
    return card


@pytest.mark.parametrize("rate", [48, 96])
def test_with_a_decoder_the_nxdn_card_has_the_call_and_the_voice_row(browser, tmp_path, rate):
    config = {"decoders": {"nxdn": setting(fake_decoder(tmp_path, name="stand-in-nxdn"), 30)}}
    with start_server(demo_iq=nxdn_iq(tmp_path / "nxdn.u8", rate), config=config) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            card = open_nxdn(page, server, rate)
            block = card.locator("[data-block=nxdn]")
            expect(block).to_contain_text("group call to group 100 from 1234")
            expect(block).to_contain_text("clear")
            expect(block).to_contain_text("FEC BER")
            row = card.locator(".eye-voice")
            expect(row.locator(".eye-voice-line")).to_contain_text("AMBE+2")
            expect(row.get_by_role("button", name="Play the decoded voice")).to_be_visible()
            expect(card).not_to_contain_text("Set up a decoder")
            card.locator(".acard-compact summary").click()
            expect(card.locator(".acard-compact")).to_contain_text("nxdn_ran")
            assert not errors, errors
        finally:
            page.close()


def test_without_a_decoder_the_card_points_at_the_guide_and_fits_a_phone(browser, tmp_path):
    with start_server(demo_iq=nxdn_iq(tmp_path / "nxdn.u8")) as server:
        page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
        try:
            card = open_nxdn(page, server)
            expect(card).to_contain_text("Set up a decoder: see Voice decoder in the guide")
            expect(card.locator(".eye-voice")).to_have_count(0)
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        finally:
            page.close()
