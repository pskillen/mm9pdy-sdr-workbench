import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import (
    DemoServer,
    dmr_transmissions_config,
    dmr_transmissions_iq,
    dmr_transmissions_project,
    inspect_keyup,
    open_dmr_transmissions,
    open_shell,
    record_and_show,
    start_server,
    wait_for_lanes,
    watch_errors,
)
from tests.conftest import FIXTURES

pytestmark = pytest.mark.e2e

PLAYHEAD_LEFT_JS = "document.querySelector('.playhead').style.left"


@pytest.fixture
def fixture_server():
    with start_server(demo_iq=FIXTURES / "uv5r-131941.u8") as server:
        yield server


def inspector(page):
    return page.get_by_role("region", name="Inspector", exact=True)


def open_voice_keyup(page, server: DemoServer):
    results = record_and_show(page, server, max_s=13)
    rows = results.locator("tbody tr")
    expect(rows).to_have_count(2)
    inspect_keyup(page, results, rows.nth(0))
    return results, rows


def test_selecting_a_row_fills_the_inspector_and_every_lane_is_drawn(browser, fixture_server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        results, rows = open_voice_keyup(page, fixture_server)
        panel = inspector(page)
        expect(panel.locator("h3").first).to_have_text("#1")
        expect(rows.nth(0)).to_have_attribute("data-selected", "true")
        expect(panel.locator(".tile")).to_have_count(6)
        expect(panel.locator(".lanes canvas")).to_have_count(6)
        wait_for_lanes(page)
        expect(panel.get_by_role("region", name="Decode")).to_contain_text("No sync")

        # Arrow keys on the list move the selection; the dead carrier is key-up 2.
        results.get_by_role("group", name="Key-ups. Up and down arrows choose one.").focus()
        page.keyboard.press("ArrowDown")
        expect(panel.locator("h3").first).to_have_text("#2")
        expect(panel.locator(".badge-silent")).to_be_visible()
        expect(rows.nth(1)).to_have_attribute("data-selected", "true")
        wait_for_lanes(page)

        # A key-up span on the overview strip selects too.
        results.get_by_role("button", name="Key-up 1", exact=True).click()
        expect(panel.locator("h3").first).to_have_text("#1")
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert not errors, errors
    finally:
        page.close()


def test_playing_the_clip_moves_the_playhead_across_the_lanes(browser, fixture_server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        open_voice_keyup(page, fixture_server)
        panel = inspector(page)
        expect(page.locator(".playhead")).to_be_hidden()
        panel.get_by_role("button", name="Play", exact=True).click()
        expect(panel.get_by_role("button", name="Pause", exact=True)).to_be_visible()
        expect(page.locator(".playhead")).to_be_visible(timeout=5000)
        first = page.evaluate(PLAYHEAD_LEFT_JS)
        page.wait_for_function(f"previous => {PLAYHEAD_LEFT_JS} !== previous", arg=first, timeout=5000)
        assert page.evaluate("document.querySelector('.inspector audio').currentTime") > 0

        # Space pauses; clicking a lane seeks and puts the playhead where it was clicked.
        page.keyboard.press("Space")
        expect(panel.get_by_role("button", name="Play", exact=True)).to_be_visible()
        box = page.locator(".lane-deviation canvas").bounding_box()
        page.mouse.click(box["x"] + box["width"] * 0.75, box["y"] + box["height"] / 2)
        left = float(page.evaluate(PLAYHEAD_LEFT_JS).rstrip("%"))
        assert 72 < left < 78, left
        assert not errors, errors
    finally:
        page.close()


def test_joined_digital_span_plays_across_silence(browser, tmp_path):
    with start_server(
        demo_iq=dmr_transmissions_iq(tmp_path / "dmr.u8"),
        projects=(dmr_transmissions_project(tmp_path),),
        config=dmr_transmissions_config(tmp_path),
    ) as server:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            voice_map = open_dmr_transmissions(page, server)
            player = inspector(page).get_by_role("group", name="Audio player")
            audio = player.locator("audio").element_handle()
            duration = voice_map["voice_timeline_s"]
            origin = voice_map["voice_timeline_t0_s"]
            first, middle, last = voice_map["transmissions"]
            page.wait_for_function("audio => Number.isFinite(audio.duration)", arg=audio)
            assert audio.evaluate("audio => audio.duration") == pytest.approx(duration, abs=0.001)
            source = audio.evaluate("audio => audio.currentSrc")
            audio.evaluate("audio => { audio.playbackRate = 1.5; }")
            player.get_by_role("button", name="Play", exact=True).click()

            def wait_for_cursor(capture_time):
                page.wait_for_function(
                    """([audio, elapsed, duration]) => {
                        const left = parseFloat(document.querySelector(".playhead").style.left);
                        const percent = 100 * (audio.currentTime + 0.2) / (duration + 0.4);
                        return !audio.paused && audio.currentTime >= elapsed && Math.abs(left - percent) < 2;
                    }""",
                    arg=[audio, capture_time - origin, duration],
                    timeout=7000,
                )

            wait_for_cursor(first["voice_t0_s"])
            wait_for_cursor((middle["t0_s"] + middle["t1_s"]) / 2)
            assert audio.evaluate("audio => audio.currentTime") < last["voice_t0_s"] - origin
            wait_for_cursor(last["voice_t0_s"])
            assert audio.evaluate("audio => audio.isConnected && audio.currentSrc") == source
            assert not errors, errors
        finally:
            page.close()


def test_zoom_and_pan_move_every_lane_together(browser, fixture_server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        open_voice_keyup(page, fixture_server)
        panel = inspector(page)
        box = page.locator(".lane-rf canvas").bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.keyboard.down("Control")
        page.mouse.wheel(0, -300)
        page.keyboard.up("Control")
        expect(panel.get_by_role("button", name="Reset zoom")).to_be_visible()
        wait_for_lanes(page)
        panel.get_by_role("button", name="Reset zoom").click()
        expect(panel.get_by_role("button", name="Reset zoom")).to_have_count(0)
        assert not errors, errors
    finally:
        page.close()


def test_a_new_revision_changes_nothing_until_show_and_a_playing_clip_keeps_playing(browser, fixture_server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        results, rows = open_voice_keyup(page, fixture_server)
        panel = inspector(page)
        expect(panel.locator(".inspector")).to_have_attribute("data-rev", "1")
        audio = page.locator(".inspector audio").element_handle()
        panel.get_by_role("button", name="Play", exact=True).click()
        expect(panel.get_by_role("button", name="Pause", exact=True)).to_be_visible()
        # Slow the clip right down so it is still playing when the second revision arrives.
        audio.evaluate("element => { element.playbackRate = 0.1; }")
        started = audio.evaluate("element => element.currentTime")

        page.get_by_role("region", name="This run", exact=True).get_by_role("button", name="Re-analyse").click()
        toast = page.get_by_role("status").filter(has_text="Results updated (rev 2)")
        expect(toast).to_be_visible(timeout=40_000)

        # Nothing moved: same revision, same selection, same audio element still playing, same list rows.
        expect(panel.locator(".inspector")).to_have_attribute("data-rev", "1")
        assert audio.evaluate("element => !element.paused && !element.ended")
        assert audio.evaluate("(element, started) => element.currentTime > started", started)
        assert (
            page.locator(".inspector audio")
            .element_handle()
            .evaluate("(element, original) => element === original", audio)
        )
        assert results.locator(".results-head").inner_text().startswith("Rev 1")
        expect(rows.nth(0)).to_have_attribute("data-selected", "true")

        # Show swaps the list and the inspector to rev 2 and keeps the same transmission selected.
        toast.get_by_role("button", name="Show").click()
        expect(results.locator(".results-head")).to_contain_text("Rev 2")
        expect(panel.locator(".inspector")).to_have_attribute("data-rev", "2")
        expect(panel.locator("h3").first).to_have_text("#1")
        expect(rows.nth(0)).to_have_attribute("data-selected", "true")
        wait_for_lanes(page)
        assert not errors, errors
    finally:
        page.close()


def test_phone_opens_the_inspector_full_width_and_back_returns_to_the_list(browser, fixture_server):
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        results = record_and_show(page, fixture_server, max_s=13)
        rows = results.locator("tbody tr")
        expect(rows).to_have_count(2)
        expect(results.get_by_role("group", name="Capture overview")).to_be_visible()
        assert inspector(page).count() == 0
        rows.nth(1).tap()
        panel = inspector(page)
        expect(panel.locator(".inspector")).to_be_visible()
        expect(panel.locator("h3").first).to_have_text("#2")
        expect(results).to_be_hidden()
        wait_for_lanes(page)
        assert panel.locator(".lanes").bounding_box()["width"] > 330
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        panel.get_by_role("button", name="← Back").tap()
        expect(results).to_be_visible()
        expect(inspector(page)).to_have_count(0)
        expect(rows.nth(1)).to_have_attribute("data-selected", "true")
        assert not errors, errors
    finally:
        page.close()


SELECTION_GEOMETRY_JS = r"""
() => {
  const strip = document.querySelector('.overview');
  const canvas = strip.querySelector('canvas').getBoundingClientRect();
  const button = strip.querySelector('.overview-span.is-selected');
  const outline = strip.querySelector('.overview-selection').getBoundingClientRect();
  // paint() draws the bar from the same t0/total and (t1 - t0)/total fractions the button's style carries.
  const left = parseFloat(button.style.left);
  const span = parseFloat(button.style.width.match(/,\s*([\d.e-]+)%/)[1]);
  return {
    bar: { left: canvas.left + (left / 100) * canvas.width, width: Math.max(2, (span / 100) * canvas.width) },
    outline: { left: outline.left, width: outline.width, top: outline.top, height: outline.height },
    canvas: { top: canvas.top, height: canvas.height },
    button: { width: button.getBoundingClientRect().width, shadow: getComputedStyle(button).boxShadow },
  };
}
"""


@pytest.mark.parametrize("width", [1280, 390])
def test_the_selection_outline_on_the_overview_matches_a_short_bar(browser, fixture_server, width):
    phone = width <= 700
    page = browser.new_page(viewport={"width": width, "height": 900}, is_mobile=phone, has_touch=phone)
    try:
        errors = watch_errors(page)

        # A 0.05 s key-up 1, as a short key-up in a long run would be: its bar is narrower than its tap target.
        def shorten(route):
            response = route.fetch()
            body = response.json()
            first = body["keyups"][0]
            first["t1"] = first["t0"] + 0.05
            first["length_s"] = 0.05
            route.fulfill(response=response, json=body)

        page.route("**/summary", shorten)
        open_shell(page, fixture_server)
        results = record_and_show(page, fixture_server, max_s=13)
        overview = results.get_by_role("group", name="Capture overview")
        overview.get_by_role("button", name="Key-up 1", exact=True).click()
        if phone:
            # A phone opens the Inspector on its own screen; go back to the list to see the strip.
            inspector(page).get_by_role("button", name="← Back").click()
        expect(overview.locator(".overview-selection")).to_have_count(1)
        geometry = page.evaluate(SELECTION_GEOMETRY_JS)
        bar, outline = geometry["bar"], geometry["outline"]
        assert abs(outline["left"] - bar["left"]) <= 0.5, geometry
        assert abs(outline["width"] - bar["width"]) <= 0.5, geometry
        assert abs(outline["top"] - geometry["canvas"]["top"]) <= 0.5, geometry
        assert abs(outline["height"] - geometry["canvas"]["height"]) <= 0.5, geometry
        # The tap target stays wider than the bar and draws no outline of its own.
        assert geometry["button"]["width"] >= (16 if phone else 8), geometry
        assert geometry["button"]["shadow"] == "none", geometry
        assert not errors, errors
    finally:
        page.close()


DETAIL_DRAWN_JS = """() => {
  const c = document.querySelector("dialog[open] canvas");
  if (!c || c.width < 4) return false;
  const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
  const seen = new Set();
  for (let i = 0; i < d.length; i += 4) { seen.add(d[i] << 16 | d[i + 1] << 8 | d[i + 2]); if (seen.size > 20) return true; }
  return false;
}"""
READOUT = re.compile(r"^[+−]\d+\.\d{3} s · [+−]?\d+\.\d Hz · (≤ )?[−]?\d+\.\d (dBFS|dB re 1 Hz)$")


@pytest.mark.parametrize(
    "viewport", [{"width": 1440, "height": 900}, {"width": 390, "height": 844}], ids=["desktop", "phone"]
)
def test_expand_opens_a_detailed_spectrogram_with_a_readout(browser, fixture_server, viewport):
    phone = viewport["width"] < 700
    page = browser.new_page(viewport=viewport, is_mobile=phone, has_touch=phone)
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        results = record_and_show(page, fixture_server, max_s=13)
        rows = results.locator("tbody tr")
        expect(rows).to_have_count(2)
        if phone:
            rows.nth(0).tap()
        else:
            inspect_keyup(page, results, rows.nth(0))
        panel = inspector(page)
        wait_for_lanes(page)
        selector = panel.get_by_role("combobox", name="FM audio", exact=True)
        expect(selector).to_have_value("filtered")
        for name, unit, title in (
            ("RF", "dBFS", "RF spectrogram (detailed)"),
            ("FM audio", "dBFS", "Filtered FM audio spectrogram (detailed)"),
            ("FM audio", "dB re 1 Hz", "FM audio spectrogram (detailed)"),
        ):
            if unit == "dB re 1 Hz":
                selector.select_option("original")
            panel.get_by_role("button", name=f"Expand the {name} spectrogram").click()
            dialog = page.get_by_role("dialog")
            expect(dialog.get_by_role("heading", name=title)).to_be_visible()
            expect(dialog).to_contain_text("key-up 1")
            expect(dialog.locator(".figure-note")).to_contain_text("4096-point FFT · 11.7 Hz bins")
            page.wait_for_function(DETAIL_DRAWN_JS)
            readout = dialog.locator(".figure-readout")
            expect(readout).to_contain_text("Point at the plot")
            box = dialog.locator("canvas").bounding_box()
            page.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.4)
            expect(readout).to_have_text(READOUT)
            assert unit in readout.inner_text()
            first = readout.inner_text()
            page.mouse.move(box["x"] + box["width"] * 0.6, box["y"] + box["height"] * 0.3)
            expect(readout).not_to_have_text(first)
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
            dialog.locator(".figure-done").click()
            expect(dialog).to_be_hidden()
        # The button is the label's, not the lanes': clicking it never seeked.
        expect(page.locator(".playhead")).to_be_hidden()
        assert not errors, errors
    finally:
        page.close()


def test_fm_squelch_playback_switches_in_place_and_resets_on_next_keyup(browser, tmp_path):
    import numpy as np

    from workbench.sdk import synthetic

    iq = tmp_path / "fm.u8"
    np.concatenate([synthetic.fm_voice(3, ctcss_hz=88.5), synthetic.fm_voice(2, dcs=0o023)]).tofile(iq)
    with start_server(demo_iq=iq) as server:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            results = record_and_show(page, server, max_s=7)
            rows = results.locator("tbody tr")
            expect(rows).to_have_count(2)
            expect(rows.first).to_contain_text("CTCSS 88.5 Hz")
            expect(rows.last).to_contain_text("DCS 023N / 047I")
            inspect_keyup(page, results, rows.first)
            panel = inspector(page)
            expect(panel.locator(".analyse-as")).to_contain_text("CTCSS 88.5 Hz")
            player = panel.get_by_role("group", name="Audio player")
            selector = player.get_by_role("combobox", name="FM audio")
            audio = player.locator("audio")
            expect(selector).to_have_value("filtered")
            expect(audio).to_have_attribute("src", re.compile(r"/revs/1/voice/1\.wav\?analyser=fm$"))
            expect(player.get_by_role("link", name="Download filtered FM WAV")).to_be_visible()
            player.get_by_role("button", name="Play", exact=True).click()
            page.wait_for_function("a => a.currentTime > 0.5", arg=audio.element_handle())
            selector.select_option("original")
            expect(audio).to_have_attribute("src", re.compile(r"/revs/1/clips/1\.wav$"))
            expect(player.get_by_role("link", name="Download original FM WAV")).to_be_visible()
            page.wait_for_function("a => !a.seeking && a.readyState >= 2", arg=audio.element_handle())
            assert audio.evaluate("a => !a.paused && a.currentTime >= 0.5")
            player.get_by_role("button", name="Pause", exact=True).click()
            at = audio.evaluate("a => a.currentTime")
            selector.select_option("filtered")
            expect(audio).to_have_attribute("src", re.compile(r"/revs/1/voice/1\.wav\?analyser=fm$"))
            page.wait_for_function("a => !a.seeking && a.readyState >= 2", arg=audio.element_handle())
            assert audio.evaluate("a => a.paused")
            assert audio.evaluate("a => a.currentTime") == pytest.approx(at, abs=0.02)
            selector.select_option("original")
            rows.last.click()
            expect(panel.locator(".analyse-as")).to_contain_text("DCS 023N / 047I")
            expect(selector).to_have_value("filtered")
            expect(audio).to_have_attribute("src", re.compile(r"/revs/1/voice/2\.wav\?analyser=fm$"))
            assert not errors, errors
        finally:
            page.close()
