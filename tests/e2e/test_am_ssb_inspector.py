import re

import numpy as np
import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, record_and_show, sample_analog_iq, start_server, watch_errors

pytestmark = pytest.mark.e2e
DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}


@pytest.fixture(scope="module")
def analog_server(tmp_path_factory):
    iq = tmp_path_factory.mktemp("analog-inspector") / "analog.u8"
    am = sample_analog_iq("am")
    # End in the samples' own quiet (their first half second, six times): separately generated noise sits above
    # their floor and is detected as a third key-up when the looping recorder runs past one pass.
    np.concatenate([am, sample_analog_iq("ssb"), np.tile(am[:240_000], 6)]).tofile(iq)
    with start_server(demo_iq=iq) as server:
        yield server


def show_keyups(page, server):
    open_shell(page, server)
    results = record_and_show(page, server, max_s=7)
    rows = results.locator("tbody tr")
    expect(rows).to_have_count(2)
    return rows


def open_mode(page, mode):
    card = page.locator(f".inspector .acard[data-analyser={mode}]")
    card.locator("summary").click()
    expect(card.locator(".badge-builtin")).to_be_visible()
    voice = card.get_by_role("group", name="Demodulated audio")
    expect(voice).to_be_visible()
    return card, voice


def check_wav(voice, mode, n, rev):
    audio = voice.locator("audio")
    expect(audio).to_have_attribute("src", re.compile(rf"/revs/{rev}/voice/{n}\.wav\?analyser={mode}$"))
    wav = voice.get_by_role("link", name="WAV", exact=True)
    expect(wav).to_have_attribute("href", re.compile(rf"/revs/{rev}/voice/{n}\.wav\?download=1&analyser={mode}$"))
    expect(voice.locator("[data-download=mp3]")).to_have_count(0)
    assert wav.evaluate("async a => (await fetch(a.href)).status") == 200
    return audio


def test_am_playback_and_download_follow_the_shown_revision(browser, analog_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        show_keyups(page, analog_server).first.click()
        card, voice = open_mode(page, "am")
        expect(card.locator("[data-series] figcaption")).to_have_text(["signed envelope", "audio spectrum"])
        expect(card.get_by_text("Over-modulation.", exact=False)).to_be_visible()
        expect(page.locator(".eye-skipped[data-analyser=ssb]")).to_be_visible()
        audio = check_wav(voice, "am", 1, 1)
        clip = page.get_by_role("group", name="Audio player")
        voice.get_by_role("button", name="Play the demodulated audio").click()
        expect(voice.get_by_role("button", name="Pause the demodulated audio")).to_be_visible()
        assert not audio.evaluate("a => a.paused")
        clip.get_by_role("button", name="Play", exact=True).click()
        expect(voice.get_by_role("button", name="Play the demodulated audio")).to_be_visible()
        expect(clip.get_by_role("button", name="Pause", exact=True)).to_be_visible()
        voice.get_by_role("button", name="Play the demodulated audio").click()
        expect(clip.get_by_role("button", name="Play", exact=True)).to_be_visible()

        page.get_by_role("region", name="This run", exact=True).get_by_role("button", name="Re-analyse").click()
        notice = page.get_by_role("status").filter(has_text="Results updated (rev 2)")
        expect(notice).to_be_visible(timeout=40_000)
        check_wav(voice, "am", 1, 1)
        notice.get_by_role("button", name="Show").click()
        expect(page.locator(".inspector")).to_have_attribute("data-rev", "2")
        _, newer_voice = open_mode(page, "am")
        assert check_wav(newer_voice, "am", 1, 2).evaluate("a => a.paused")
        assert not errors, errors
    finally:
        page.close()


def test_ssb_playback_and_plots_fit_the_phone(browser, analog_server):
    page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(page)
        show_keyups(page, analog_server).nth(1).click()
        card, voice = open_mode(page, "ssb")
        expect(card.get_by_role("row", name="sideband lsb", exact=True)).to_be_visible()
        expect(card.get_by_text("The opposite sideband could not be resolved above the noise.")).to_be_visible()
        expect(card.locator("[data-series] figcaption")).to_have_text(["RF spectrum", "envelope power"])
        audio = check_wav(voice, "ssb", 2, 1)
        play = voice.get_by_role("button", name="Play the demodulated audio")
        assert play.bounding_box()["height"] >= 44
        assert voice.get_by_role("link", name="WAV", exact=True).bounding_box()["height"] >= 44
        play.click()
        expect(voice.get_by_role("button", name="Pause the demodulated audio")).to_be_visible()
        assert not audio.evaluate("a => a.paused")
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert card.evaluate("e => e.scrollWidth <= e.clientWidth")
        assert not errors, errors
    finally:
        page.close()


def test_a_historical_am_plugin_uses_its_own_card(browser, analog_server):
    page = browser.new_page(viewport=DESKTOP)

    def historical(route):
        body = route.fetch().json()
        body["results"]["am"]["source"] = "plugin"
        route.fulfill(json=body)

    try:
        page.route("**/revs/1/keyups/1", historical)
        show_keyups(page, analog_server).first.click()
        card = page.locator(".inspector .acard[data-analyser=am]")
        expect(card).to_have_count(1)
        expect(card.locator(".badge-custom")).to_be_visible()
        expect(card.locator("audio")).to_have_count(0)
    finally:
        page.close()


def test_mode_lanes_follow_the_selected_source(browser, analog_server):
    page = browser.new_page(viewport=DESKTOP)

    def ssb_without_audio(route):
        body = route.fetch().json()
        body["results"]["ssb"]["values"].pop("voice_file")
        route.fulfill(json=body)

    try:
        errors = watch_errors(page)
        page.route("**/revs/1/keyups/2", ssb_without_audio)
        rows = show_keyups(page, analog_server)
        rows.first.click()
        panel = page.locator(".inspector")
        player = panel.get_by_role("group", name="Audio player")
        audio_lane = panel.locator(".lane-af")
        expect(panel.get_by_label("Signed envelope lane")).to_be_visible()
        expect(panel.get_by_label("FM deviation lane")).to_have_count(0)
        expect(audio_lane).to_have_attribute("data-source", "AM demodulated audio")
        expect(audio_lane.get_by_label("Audio lane")).to_be_visible()
        expect(player.locator("audio")).to_have_attribute("src", re.compile(r"voice/1\.wav\?analyser=am$"))

        rows.nth(1).click()
        expect(panel.get_by_label("Envelope power lane")).to_be_visible()
        expect(panel.get_by_label("Signed envelope lane")).to_have_count(0)
        expect(audio_lane.get_by_text("No audio selected.")).to_be_visible()
        expect(audio_lane.locator("canvas")).to_have_count(0)
        player.get_by_role("button", name="Play raw FM").click()
        expect(player.locator("audio")).to_have_attribute("src", re.compile(r"/clips/2\.wav$"))
        expect(audio_lane).to_have_attribute("data-source", "FM-demodulated clip")
        expect(audio_lane.get_by_label("FM audio lane")).to_be_visible()
        expect(panel.get_by_label("Envelope power lane")).to_be_visible()
        assert not errors, errors
    finally:
        page.close()


def test_expand_shows_the_am_and_ssb_audio_the_lane_plays(browser, analog_server):
    from tests.e2e.detail_helpers import expand_audio

    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        rows = show_keyups(page, analog_server)
        panel = page.locator(".inspector")
        for row, mode in ((rows.first, "AM"), (rows.nth(1), "SSB")):
            row.click()
            expect(panel.locator(".lane-af")).to_have_attribute("data-source", f"{mode} demodulated audio")
            expand_audio(
                page,
                panel,
                f"{mode} demodulated audio spectrogram (detailed)",
                f"{mode} demodulated audio (16 kHz WAV) · 1024-point FFT · 15.6 Hz bins",
            )
        assert not errors, errors
    finally:
        page.close()
