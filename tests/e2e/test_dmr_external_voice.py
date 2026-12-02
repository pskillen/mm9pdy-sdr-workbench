"""A DMR key-up with the owner's decoder (a fake one here) configured shows the voice row and player, and the menu says
the decoder is set. Runs on the demo source, never the dongle."""

import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import dmr_iq, inspect_keyup, open_shell, record_and_show, start_server, watch_errors
from tests.decoder_helpers import fake_decoder, setting

pytestmark = pytest.mark.e2e

DESKTOP = {"width": 1440, "height": 900}


def status(page, mode="dmr"):
    page.locator("summary[aria-label='Device options']").click()
    return page.locator(f"[data-decoder-mode={mode}]")


def test_with_a_decoder_the_dmr_card_has_the_voice_row_and_the_menu_says_set(browser, tmp_path):
    script = fake_decoder(tmp_path)
    with start_server(demo_iq=dmr_iq(tmp_path / "dmr.u8"), config={"decoders": {"dmr": setting(script, 30)}}) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            expect(status(page)).to_have_text("DMR voice: fake-dmr-ok", timeout=10_000)
            results = record_and_show(page, server, 1.8)
            rows = results.locator("tbody tr")
            expect(rows.first).to_be_visible(timeout=10_000)
            inspect_keyup(page, results, rows.first)
            row = page.locator(".eye-panel[data-analyser=dmr] .eye-voice")
            expect(row).to_be_visible(timeout=15_000)
            expect(row.locator(".eye-voice-line")).to_contain_text("AMBE+2")
            expect(row.get_by_role("button", name="Play the decoded voice")).to_be_visible()
            expect(row.locator("audio")).to_have_attribute("src", re.compile(r"/voice/1\.wav\?analyser=dmr$"))
            expect(row.locator('a[data-download="wav"]')).to_have_attribute(
                "href", re.compile(r"/voice/1\.wav\?download=1&analyser=dmr$")
            )
            card = page.get_by_role("region", name="DMR", exact=True)
            expect(card).not_to_contain_text("Voice not decoded: DMR voice is AMBE+2")
            assert not errors, errors
        finally:
            page.close()


def test_without_a_decoder_the_menu_says_not_set_and_the_card_points_at_the_guide(browser, tmp_path):
    with start_server(demo_iq=dmr_iq(tmp_path / "dmr.u8")) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            open_shell(page, server)
            expect(status(page)).to_have_text("DMR voice: not set", timeout=10_000)
            expect(status(page, "p25")).to_have_text("P25 voice: not set")
            expect(status(page, "nxdn")).to_have_text("NXDN voice: not set")
            results = record_and_show(page, server, 1.8)
            rows = results.locator("tbody tr")
            expect(rows.first).to_be_visible(timeout=10_000)
            inspect_keyup(page, results, rows.first)
            card = page.get_by_role("region", name="DMR", exact=True)
            expect(card).to_contain_text("Set up a decoder: see Voice decoder in the guide")
            expect(card.locator(".eye-voice")).to_have_count(0)
        finally:
            page.close()
