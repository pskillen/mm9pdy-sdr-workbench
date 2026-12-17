"""Inspector Listen controls on a synthetic DMR span with a missed middle over."""

import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import (
    dmr_iq,
    dmr_transmissions_config,
    dmr_transmissions_iq,
    dmr_transmissions_project,
    inspect_keyup,
    open_dmr_transmissions,
    open_shell,
    record_and_show,
    start_server,
    watch_errors,
)

pytestmark = pytest.mark.e2e
DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}


@pytest.fixture
def joined_server(tmp_path):
    with start_server(
        demo_iq=dmr_transmissions_iq(tmp_path / "dmr.u8"),
        projects=(dmr_transmissions_project(tmp_path),),
        config=dmr_transmissions_config(tmp_path),
    ) as server:
        yield server


def elapsed(audio):
    return audio.evaluate("audio => audio.currentTime")


def click_lane(page, voice_map, capture_time):
    lane = page.get_by_label("Audio lane", exact=True)
    lane.scroll_into_view_if_needed()
    width = lane.bounding_box()["width"]
    origin = voice_map["analysed_t0_s"]
    span = voice_map["analysed_t1_s"] - origin
    lane.click(position={"x": width * (capture_time - origin + 0.2) / (span + 0.4), "y": 12})


def test_listen_plays_three_overs_with_gap_controls(browser, joined_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, joined_server)
        voice_map = open_dmr_transmissions(page, joined_server)
        first, middle, last = voice_map["transmissions"]
        origin = voice_map["voice_timeline_t0_s"]
        audio = page.get_by_role("group", name="Audio player").locator("audio")
        page.wait_for_function("a => Number.isFinite(a.duration)", arg=audio.element_handle())
        rows = page.locator(".listen-overs li")
        expect(rows).to_have_count(3)
        for row, data in zip(rows.all(), [first, middle, last], strict=True):
            expect(row).to_have_attribute("data-transmission", data["id"])
        expect(rows.nth(1)).to_contain_text(middle["reason"])
        expect(page.get_by_role("button", name="Play over 2")).to_be_disabled()
        decoded = sum(
            run["t1_s"] - run["t0_s"] for over in (first, last) for run in over["runs"] if run["state"] == "decoded"
        )
        expect(page.locator(".tile").filter(has=page.get_by_text("Voice", exact=True)).locator("strong")).to_have_text(
            f"{decoded:.1f}"
        )

        real_time = page.get_by_role("button", name="Real time", exact=True)
        expect(real_time).to_have_attribute("aria-pressed", "true")
        cursor = page.get_by_label("Cursor spectrum", exact=True)
        average = page.get_by_label("Whole-voice average", exact=True)
        voice_run = max(
            (run for run in first["runs"] if run["state"] == "decoded"),
            key=lambda run: run["t1_s"] - run["t0_s"],
        )
        click_lane(page, voice_map, (voice_run["t0_s"] + voice_run["t1_s"]) / 2)
        expect(cursor).to_be_visible()
        gap = (middle["t0_s"] + middle["t1_s"]) / 2
        click_lane(page, voice_map, gap)
        assert elapsed(audio) == pytest.approx(gap - origin, abs=0.025)
        assert audio.evaluate("a => a.paused")
        expect(cursor).to_be_hidden()
        expect(average).to_be_visible()

        page.get_by_role("button", name="Skip gaps", exact=True).click()
        click_lane(page, voice_map, gap)
        assert elapsed(audio) == pytest.approx(last["t0_s"] - origin, abs=0.025)
        assert audio.evaluate("a => a.paused")

        # Each row stops at its own edge even in Skip gaps.
        page.get_by_role("button", name="Play over 1").click()
        page.wait_for_function(
            "([a, end]) => a.paused && Math.abs(a.currentTime - end) < 0.015",
            arg=[audio.element_handle(), first["t1_s"] - origin],
            timeout=8000,
        )

        # Main Play crosses the gap and stops at the end of the last over.
        click_lane(page, voice_map, first["voice_t0_s"])
        audio.evaluate(
            """(element, [start, end]) => {
                element.dataset.playedGap = "false";
                const sample = () => {
                    if (!element.paused && element.currentTime >= start && element.currentTime < end) element.dataset.playedGap = "true";
                    if (element.isConnected) requestAnimationFrame(sample);
                };
                requestAnimationFrame(sample);
            }""",
            [middle["t0_s"] - origin, middle["t1_s"] - origin],
        )
        page.get_by_role("group", name="Audio player").get_by_role("button", name="Play", exact=True).click()
        page.wait_for_function(
            "([a, end]) => a.paused && Math.abs(a.currentTime - end) < 0.015",
            arg=[audio.element_handle(), last["t1_s"] - origin],
            timeout=8000,
        )
        expect(audio).to_have_attribute("data-played-gap", "false")
        expect(average).to_be_visible()

        real_time.click()
        duration = voice_map["voice_timeline_s"]
        click_lane(page, voice_map, origin + duration - 0.12)
        page.get_by_role("group", name="Audio player").get_by_role("button", name="Play", exact=True).click()
        page.wait_for_function("a => a.ended", arg=audio.element_handle(), timeout=5000)
        assert elapsed(audio) == pytest.approx(duration, abs=0.001)
        assert not errors, errors
    finally:
        page.close()


def test_phone_scrub_tracks_the_lanes_and_fits_390_px(browser, joined_server):
    page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
    try:
        open_shell(page, joined_server)
        voice_map = open_dmr_transmissions(page, joined_server)
        first, middle, last = voice_map["transmissions"]
        start = voice_map["analysed_t0_s"]
        length = voice_map["analysed_t1_s"] - start
        audio = page.get_by_role("group", name="Audio player").locator("audio")
        page.wait_for_function("a => Number.isFinite(a.duration)", arg=audio.element_handle())
        scrub = page.get_by_role("slider", name="Seek in key-up")
        panel = page.get_by_role("region", name="Listen")
        panel.evaluate("node => node.scrollIntoView({ block: 'start' })")
        lanes_in_view = page.locator(".lanes").evaluate(
            """lanes => new Promise(resolve => {
                const observer = new IntersectionObserver(([entry]) => {
                    observer.disconnect();
                    resolve(entry.intersectionRatio);
                });
                observer.observe(lanes);
            })"""
        )
        assert lanes_in_view == 0
        box = scrub.bounding_box()
        tabs = page.get_by_role("navigation", name="Views").bounding_box()
        player = page.get_by_role("group", name="Audio player").bounding_box()
        assert player["height"] <= 90
        assert box["height"] >= 32
        assert box["y"] + box["height"] <= tabs["y"]
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")

        gap = (middle["t0_s"] + middle["t1_s"]) / 2

        def scrub_x(at):
            return box["x"] + 7 + (box["width"] - 14) * (at - start) / length

        def assert_seek(at):
            assert elapsed(audio) == pytest.approx(at - start, abs=0.04)
            assert audio.evaluate("a => a.paused")
            assert float(scrub.input_value()) == pytest.approx(at - start, abs=0.04)
            left = page.locator(".playhead").evaluate("node => parseFloat(node.style.left)")
            assert left == pytest.approx(100 * (at - start + 0.2) / (length + 0.4), abs=1)

        y = box["y"] + box["height"] / 2
        page.touchscreen.tap(scrub_x(gap), y)
        assert_seek(gap)
        page.get_by_role("button", name="Skip gaps", exact=True).tap()
        page.touchscreen.tap(scrub_x(gap), y)
        assert_seek(last["t0_s"])
        page.get_by_role("button", name="Real time", exact=True).tap()
        page.mouse.move(scrub_x(gap), y)
        page.mouse.down()
        page.mouse.move(scrub_x(first["voice_t0_s"]), y, steps=8)
        page.mouse.up()
        assert_seek(first["voice_t0_s"])
        scrub.press("ArrowRight")
        assert_seek(first["voice_t0_s"] + length / 100)
    finally:
        page.close()


def test_listen_stays_on_the_shown_revision_until_show(browser, joined_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, joined_server)
        open_dmr_transmissions(page, joined_server)
        inspector = page.locator(".inspector")
        audio = inspector.locator(".player audio")
        audio.evaluate("audio => { audio.playbackRate = 0.1; }")
        page.get_by_role("button", name="Skip gaps", exact=True).click()
        page.get_by_role("button", name="Play over 1").click()
        original = audio.element_handle()

        choice = page.get_by_role("combobox", name="Analyse as")
        expect(choice).to_be_enabled()
        choice.select_option("fm")
        page.locator(".choice-bar").get_by_role("button", name="Re-analyse").click()
        toast = page.get_by_role("status").filter(has_text="Results updated (rev 2)")
        expect(toast).to_be_visible(timeout=40_000)
        expect(inspector).to_have_attribute("data-rev", "1")
        expect(page.get_by_role("button", name="Skip gaps", exact=True)).to_have_attribute("aria-pressed", "true")
        expect(page.locator(".listen-overs li")).to_have_count(3)
        expect(audio).to_have_attribute("src", re.compile(r"/revs/1/voice/1\.wav\?analyser=dmr&timeline=1$"))
        assert audio.evaluate("(a, original) => a === original", original)
        expect(page.get_by_label("Whole-voice average", exact=True)).to_be_visible()

        toast.get_by_role("button", name="Show").click()
        expect(inspector).to_have_attribute("data-rev", "2")
        expect(page.locator(".listen-overs li")).to_have_count(0)
        expect(audio).to_have_attribute("src", re.compile(r"/revs/2/clips/1\.wav$"))
        assert not errors, errors
    finally:
        page.close()


def test_raw_fm_uses_its_own_audio_spectrum(browser, tmp_path):
    with start_server(demo_iq=dmr_iq(tmp_path / "dmr.u8")) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            open_shell(page, server)
            results = record_and_show(page, server, 1.8)
            inspect_keyup(page, results, results.locator("tbody tr").first)
            player = page.get_by_role("group", name="Audio player")
            expect(player.get_by_role("button", name="Play", exact=True)).to_be_disabled()
            player.get_by_role("button", name="Play raw FM", exact=True).click()
            expect(player.locator("audio")).to_have_attribute("src", re.compile(r"/clips/1\.wav$"))
            expect(page.get_by_label("FM audio lane", exact=True)).to_be_visible()
            expect(page.get_by_label("Average audio spectrum", exact=True)).to_be_visible()
            expect(page.get_by_role("button", name="Skip gaps", exact=True)).to_have_count(0)
        finally:
            page.close()


def test_expand_shows_the_decoded_voice_the_lane_plays(browser, joined_server):
    from tests.e2e.detail_helpers import expand_audio

    page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(page)
        open_shell(page, joined_server)
        open_dmr_transmissions(page, joined_server)
        panel = page.get_by_role("region", name="Inspector", exact=True)
        expect(panel.locator(".lane-af")).to_have_attribute("data-source", "DMR decoded voice")
        expand_audio(
            page,
            panel,
            "DMR decoded voice spectrogram (detailed)",
            "DMR decoded voice (8 kHz WAV) · 512-point FFT · 15.6 Hz bins",
        )
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert not errors, errors
    finally:
        page.close()
