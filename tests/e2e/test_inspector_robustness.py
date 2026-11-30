import pytest
from playwright.sync_api import expect

from scripts.demo_shot import (
    DEVIATION_OUTSIDE_ZONE_JS,
    inspect_keyup,
    open_shell,
    record_and_show,
    start_server,
    wait_for_lanes,
    watch_errors,
)
from tests.conftest import FIXTURES

pytestmark = pytest.mark.e2e

LIST_NAME = "Key-ups. Up and down arrows choose one."


@pytest.fixture
def fixture_server():
    with start_server(demo_iq=FIXTURES / "uv5r-131941.u8") as server:
        yield server


def inspector(page):
    return page.get_by_role("region", name="Inspector", exact=True)


def open_keyup(page, server, index):
    results = record_and_show(page, server, 13)
    rows = results.locator("tbody tr")
    expect(rows).to_have_count(2)
    inspect_keyup(page, results, rows.nth(index))
    return results, rows


def test_the_dead_carrier_trace_stays_inside_the_shaded_zone(browser, fixture_server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        open_keyup(page, fixture_server, 1)
        count = page.evaluate(DEVIATION_OUTSIDE_ZONE_JS)
        assert count["inside"] > 20, count
        assert count["outside"] == 0, count
        assert not errors, errors
    finally:
        page.close()


def test_a_very_long_capture_still_draws_the_overview_and_the_inspector(browser, fixture_server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)

        def long_capture(route):
            body = route.fetch().json()
            snr = next(series for series in body["series"] if series["name"] == "snr")
            snr["y"] = [30.0 + (i % 50) / 10 for i in range(200_000)]
            snr["dt"] = body["values"]["seconds"] / 200_000
            route.fulfill(json=body)

        page.route("**/revs/*/capture", long_capture)
        open_shell(page, fixture_server)
        results, _ = open_keyup(page, fixture_server, 0)
        expect(results.get_by_role("group", name="Capture overview")).to_be_visible()
        assert not errors, errors
    finally:
        page.close()


def test_stepping_quickly_between_key_ups_logs_no_errors(browser, fixture_server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        results, _ = open_keyup(page, fixture_server, 0)
        results.get_by_role("group", name=LIST_NAME).focus()
        for i in range(20):
            page.keyboard.press("ArrowDown" if i % 2 == 0 else "ArrowUp")
        page.wait_for_timeout(500)
        wait_for_lanes(page)
        assert not errors, errors
    finally:
        page.close()


def test_the_selected_row_outline_covers_the_flags_cell(browser, fixture_server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        open_shell(page, fixture_server)
        _, rows = open_keyup(page, fixture_server, 1)
        first = rows.nth(1).locator("td").first.bounding_box()
        last = rows.nth(1).locator("td").last.bounding_box()
        assert abs(first["height"] - last["height"]) < 1 and abs(first["y"] - last["y"]) < 1, (first, last)
    finally:
        page.close()


def test_an_inspector_whose_revision_was_replaced_says_so(browser, fixture_server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        open_shell(page, fixture_server)
        _, rows = open_keyup(page, fixture_server, 0)
        band = page.get_by_role("region", name="Recording status")
        for rev in (2, 3):
            page.get_by_role("region", name="This run", exact=True).get_by_role("button", name="Re-analyse").click()
            toast = page.get_by_role("status").filter(has_text=f"Results updated (rev {rev})")
            expect(toast).to_be_visible(timeout=40_000)
        # Revision 1 has lost its files now; key-up 2 was never loaded.
        rows.nth(1).click()
        expect(inspector(page).get_by_role("alert")).to_contain_text("replaced by a newer analysis")
        expect(page.get_by_role("status").filter(has_text="Results updated (rev 3)")).to_be_visible()
    finally:
        page.close()


def test_phone_back_button_returns_to_the_list_on_the_results_tab(browser, fixture_server):
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        results = record_and_show(page, fixture_server, 13)
        results.locator("tbody tr").nth(0).tap()
        expect(inspector(page).locator(".inspector")).to_be_visible()
        wait_for_lanes(page)
        # The time axis fits above the pinned player without scrolling.
        axis = page.locator(".lane-axis canvas").bounding_box()
        player = page.locator(".player").bounding_box()
        assert axis["y"] + axis["height"] <= player["y"] + 1, (axis, player)
        page.go_back()
        expect(results).to_be_visible()
        expect(inspector(page)).to_have_count(0)
        assert page.url.endswith("#/results"), page.url
        assert not errors, errors
    finally:
        page.close()
