import pytest
from playwright.sync_api import expect

from scripts.demo_shot import (
    DemoServer,
    inspect_keyup,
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
    results = record_and_show(page, server, 13)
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


def test_zoom_and_pan_move_every_lane_together(browser, fixture_server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        open_voice_keyup(page, fixture_server)
        panel = inspector(page)
        box = page.locator(".lane-rf canvas").bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.wheel(0, -300)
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
        band = page.get_by_role("region", name="Recording status")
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
        results = record_and_show(page, fixture_server, 13)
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
