"""An NXDN key-up in the Inspector: the NXDN card's lines and, with the owner's NXDN decoder set (a stand-in here), the
Decoded voice row naming AMBE+2; without one, the line pointing at the guide. Runs on the demo source, never the
dongle."""

import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import inspect_keyup, nxdn_iq, open_shell, record_and_show, start_server, watch_errors
from tests import reference_modulation as ref
from tests.decoder_helpers import fake_decoder, setting
from workbench.sdk import synthetic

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
            # The eyes and the histogram are on the card without opening "nxdn values".
            eyes = card.locator("[data-block=nxdn-eyes]")
            expect(eyes.locator(".eye-view canvas")).to_have_count(2)
            expect(eyes.locator(".eye-view canvas").first).to_be_visible()
            expect(eyes.locator(".eye-view.is-matched")).to_contain_text("NXDN filter (matched)")
            expect(eyes.locator(".eye-view .eye-caption").last).to_contain_text("open ")
            expect(eyes.locator(".eye-plot canvas")).to_be_visible()
            expect(eyes.locator(".eye-unreliable")).to_have_count(0)
            expect(eyes.locator("canvas[aria-label*='levels ±']")).to_have_count(2)
            expect(card.locator(".acard-compact")).not_to_have_attribute("open", "")
            card.locator(".acard-compact summary").click()
            expect(card.locator(".acard-compact")).to_contain_text("nxdn_ran")
            # The eyes and histogram are drawn up front, not again here. (A voice decoder adds its own
            # "playback audio" spectrogram to the disclosure, so canvases as such are not counted.)
            expect(card.locator(".acard-compact [data-density]")).to_have_count(0)
            expect(card.locator(".acard-compact [data-series=histogram]")).to_have_count(0)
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
            eyes = card.locator("[data-block=nxdn-eyes]")
            expect(eyes.locator(".eye-view canvas")).to_have_count(2)
            for canvas in eyes.locator("canvas").all():
                box = canvas.bounding_box()
                assert box["x"] >= 0 and box["x"] + box["width"] <= PHONE["width"]
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        finally:
            page.close()


def test_a_closed_eye_is_flagged_and_draws_no_fitted_levels(browser, tmp_path):
    def closed(route):
        body = route.fetch().json()
        values = body["results"]["nxdn"]["values"]
        values["decisions_reliable"] = False
        values["decisions_reason"] = "The eye is too closed to trust the symbol decisions: its SNR is 3.0 dB."
        route.fulfill(json=body)

    with start_server(demo_iq=nxdn_iq(tmp_path / "nxdn.u8")) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            page.route("**/keyups/*", closed)
            card = open_nxdn(page, server)
            eyes = card.locator("[data-block=nxdn-eyes]")
            expect(eyes.locator(".eye-unreliable")).to_contain_text("Unreliable. The eye is too closed")
            expect(eyes.locator("canvas[aria-label*='levels not trusted']")).to_have_count(2)
            expect(eyes.locator("canvas[aria-label*='levels ±']")).to_have_count(0)
            expect(eyes.locator("tr.is-unreliable")).to_have_count(3)
            expect(eyes.locator(".eye-plot canvas")).to_be_visible()
            expect(card.locator("[data-block=nxdn]")).to_contain_text("levels unreliable, closed eye")
        finally:
            page.close()


def test_the_results_list_eye_cell_shows_the_nxdn_figures(browser, tmp_path):
    with start_server(demo_iq=nxdn_iq(tmp_path / "nxdn.u8")) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            open_shell(page, server)
            results = record_and_show(page, server, 3)
            expect(results.locator("thead th", has_text="Eye")).to_be_visible(timeout=10_000)
            column = results.locator("thead th").all_inner_texts().index("Eye")
            cell = results.locator("tbody tr").first.locator("td").nth(column)
            # The NXDN48 matched-filter figures (about +-1050 / +-350 Hz), not the generic 4FSK eye's.
            expect(cell).to_contain_text(re.compile(r"±10\d\d / ±3\d\d"), timeout=10_000)
        finally:
            page.close()


def plain_rrc_iq(path):
    """The demo's NXDN48 call from a transmitter that sends a plain root-raised cosine, off standard."""
    frames = synthetic.nxdn_frames(4, seed=3)
    synthetic.nxdn_voice(frames=frames, offset_hz=150, snr_db=35, pad=0.6, plain_rrc=True).tofile(path)
    return path


def unreadable_iq(path):
    """An NXDN48 call only the plain RRC comparison can frame: the reference modulator's inverse-sinc pulse."""
    ref.signal("nx48", ref.air("nx48", 7), "inv").tofile(path)
    return path


def test_a_plain_rrc_transmitter_shows_the_standard_filters_errors_beside_plain_rrcs(browser, tmp_path):
    config = {"decoders": {"nxdn": setting(fake_decoder(tmp_path, name="stand-in-nxdn"), 30)}}
    with start_server(demo_iq=plain_rrc_iq(tmp_path / "nxdn.u8"), config=config) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            block = open_nxdn(page, server).locator("[data-block=nxdn]")
            # The reported error figure is the standard filter's, and it is not the clean one plain RRC gives.
            expect(block).to_contain_text(
                re.compile(
                    r"Signalling errors 0\.(0[1-9]|[1-9]\d) % through the standard filter, 0\.00 % through plain RRC"
                )
            )
            expect(block).to_contain_text("this transmitter looks off standard (plain RRC pulse)")
            expect(block).to_contain_text(
                re.compile(r"FEC BER ≈ 0\.(0[1-9]|[1-9]\d) % .* read through the standard filter")
            )
            expect(block).not_to_contain_text("decoded through")
            assert not errors, errors
        finally:
            page.close()


def test_a_key_up_only_plain_rrc_can_read_is_named_nxdn_with_no_error_figure_or_voice(browser, tmp_path):
    config = {"decoders": {"nxdn": setting(fake_decoder(tmp_path, name="stand-in-nxdn"), 30)}}
    with start_server(demo_iq=unreadable_iq(tmp_path / "nxdn.u8"), config=config) as server:
        page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            results = record_and_show(page, server, 3)
            rows = results.locator("tbody tr")
            expect(rows.first).to_be_visible(timeout=10_000)
            unread = "NXDN48 · not readable through the standard receive filter"
            expect(results).to_contain_text(unread, timeout=10_000)
            inspect_keyup(page, results, rows.first)
            card = page.get_by_role("region", name="NXDN", exact=True)
            block = card.locator("[data-block=nxdn]")
            expect(block).to_contain_text(unread, timeout=15_000)
            expect(block).to_contain_text(
                "Frames 0 through the standard filter · plain RRC found 18 frames (comparison only)"
            )
            expect(block).to_contain_text("No IDs, no error estimate and no voice")
            expect(block).not_to_contain_text("FEC BER")
            expect(card.get_by_role("button", name="Play the decoded voice")).to_have_count(0)
            expect(card).not_to_contain_text("Set up a decoder")
            # The standard filter's eyes are still drawn: they are what the standard filter saw.
            expect(card.locator("[data-block=nxdn-eyes] .eye-view canvas")).to_have_count(2)
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
            assert not errors, errors
        finally:
            page.close()


def test_an_older_revision_read_through_plain_rrc_still_opens_and_says_so(browser, tmp_path):
    def stored(route):
        body = route.fetch().json()
        values = body["results"]["nxdn"]["values"]
        for key in [key for key in values if key == "nxdn_standard_read" or key.startswith("plain_rrc_")]:
            del values[key]
        values.update(nxdn_shaping="plain_rrc", nxdn_decode_view="plain_rrc", ber_est=0.0, ber_errors=0)
        route.fulfill(json=body)

    with start_server(demo_iq=plain_rrc_iq(tmp_path / "nxdn.u8")) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            page.route("**/keyups/*", stored)
            block = open_nxdn(page, server).locator("[data-block=nxdn]")
            expect(block).to_contain_text("group call to group 100 from 1234")
            expect(block).to_contain_text("decoded through plain RRC view")
            expect(block).to_contain_text(
                "This older result read its frames, error estimate, IDs and voice through plain RRC"
            )
            expect(block).to_contain_text("FEC BER ≈ 0.00 %")
            expect(block).to_contain_text("read through plain RRC, not the standard filter")
            assert not errors, errors
        finally:
            page.close()
