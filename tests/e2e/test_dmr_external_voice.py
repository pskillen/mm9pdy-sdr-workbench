"""A DMR key-up with the owner's decoder (a fake one here) configured shows the voice row and player, and the menu says
the decoder is set. Runs on the demo source, never the dongle."""

import re
import time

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


@pytest.mark.parametrize("decoded", [True, False], ids=["decoded-voice", "raw-fm"])
def test_digital_playback_and_raw_fm_follow_the_capture_cursor(browser, tmp_path, decoded):
    config = {"decoders": {"dmr": setting(fake_decoder(tmp_path), 30)}} if decoded else {}
    with start_server(demo_iq=dmr_iq(tmp_path / "dmr.u8"), config=config) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            results = record_and_show(page, server, 1.8)
            row = results.locator("tbody tr").first
            inspect_keyup(page, results, row)
            panel = page.get_by_role("group", name="Audio player")
            play = panel.get_by_role("button", name="Play", exact=True)
            raw = panel.get_by_role("button", name="Play raw FM", exact=True)
            audio = panel.locator("audio")
            run = server.api("GET", "/api/runs/current")
            rev = run["analysis"]["current_rev"]
            prefix = f"/api/runs/current/revs/{rev}"
            span = server.api("GET", f"{prefix}/summary")["keyups"][0]
            stored = server.api("GET", f"{prefix}/keyups/{span['n']}")["results"]

            if decoded:
                expect(raw).to_have_count(0)
                expect(audio).to_have_attribute("src", re.compile(rf"/revs/{rev}/voice/1\.wav\?analyser=dmr$"))
                start = stored["dmr"]["values"]["voice_t0_s"]
                capture_time = start + 0.2
                play.click()
            else:
                expect(play).to_be_disabled()
                expect(page.locator(".playhead")).to_be_hidden()
                raw.click()
                expect(audio).to_have_attribute("src", re.compile(rf"/revs/{rev}/clips/1\.wav$"))
                start = stored["audio"]["values"]["start_s"]
                capture_time = span["t0"] + 0.2

            pause = panel.get_by_role("button", name="Pause", exact=True)
            expect(pause).to_be_visible()
            expect(page.locator(".playhead")).to_be_visible()
            axis_start, axis_end = span["t0"] - 0.2, span["t1"] + 0.2
            cursor_follows_audio = """([start, lo, hi]) => {
                const elapsed = document.querySelector('.player audio').currentTime;
                const left = parseFloat(document.querySelector('.playhead').style.left);
                return elapsed > 0.08 && Math.abs(left - 100 * (start + elapsed - lo) / (hi - lo)) < 3;
            }"""
            deadline = time.monotonic() + 5
            while not page.evaluate(cursor_follows_audio, [start, axis_start, axis_end]):
                assert time.monotonic() < deadline, "The playhead did not follow the audio's capture position."
                page.wait_for_timeout(50)
            pause.click()
            lane = page.locator(".lane-deviation canvas")
            lane.scroll_into_view_if_needed()
            box = lane.bounding_box()
            fraction = (capture_time - axis_start) / (axis_end - axis_start)
            lane.click(position={"x": box["width"] * fraction, "y": box["height"] / 2}, force=True)
            assert audio.evaluate("a => a.currentTime") == pytest.approx(capture_time - start, abs=0.025)
            assert not errors, errors
        finally:
            page.close()
