import pytest
from playwright.sync_api import expect

from scripts.demo_shot import decoded_scene, open_shell, start_server, watch_errors
from tests.conftest import FIXTURES

pytestmark = pytest.mark.e2e


@pytest.fixture
def fixture_server():
    with start_server(demo_iq=FIXTURES / "uv5r-131941.u8") as server:
        yield server


def test_toast_then_show_swaps_revisions_and_nothing_moves_before(browser, fixture_server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        band = page.get_by_role("region", name="Recording status")
        results = page.get_by_role("region", name="Results", exact=True)
        rows = results.locator("tbody tr")
        fixture_server.start_run()

        # Analyse now, mid-run: a provisional revision, announced but not shown.
        expect(band.get_by_text("Analyse now")).to_be_enabled(timeout=15_000)
        page.wait_for_timeout(2500)
        band.get_by_role("button", name="Analyse now").click()
        toast = page.get_by_role("status").filter(has_text="Results updated (rev 1)")
        expect(toast).to_be_visible(timeout=30_000)
        expect(toast).to_contain_text("provisional")
        expect(rows).to_have_count(0)
        toast.get_by_role("button", name="Show").click()
        expect(toast).to_be_hidden()
        expect(rows).to_have_count(1)
        expect(results.get_by_text("provisional", exact=True)).to_be_visible()
        first = rows.first.element_handle()

        # Stop: the automatic full pass gives rev 2. The open list stays on rev 1 until Show.
        band.get_by_role("button", name="Stop", exact=True).click()
        toast = page.get_by_role("status").filter(has_text="Results updated (rev 2)")
        expect(toast).to_be_visible(timeout=30_000)
        assert results.locator(".results-head").inner_text().startswith("Rev 1")
        assert rows.first.evaluate("(row, original) => row === original", first)
        toast.get_by_role("button", name="Show").click()
        expect(results.locator(".results-head")).to_contain_text("Rev 2")
        expect(results.locator(".badge-provisional")).to_have_count(0)
        expect(rows.first).to_contain_text("00:01.2")
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert not errors, errors
    finally:
        page.close()


def test_stopped_run_lists_keyups_and_flags_the_dead_carrier(browser, fixture_server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        band = page.get_by_role("region", name="Recording status")
        results = page.get_by_role("region", name="Results", exact=True)
        fixture_server.start_run()
        expect(band.get_by_role("button", name="Stop", exact=True)).to_be_enabled(timeout=10_000)
        page.wait_for_timeout(13_000)
        band.get_by_role("button", name="Stop", exact=True).click()
        toast = page.get_by_role("status").filter(has_text="Results updated")
        expect(toast).to_be_visible(timeout=30_000)
        toast.get_by_role("button", name="Show").click()
        rows = results.locator("tbody tr")
        expect(rows).to_have_count(2)
        expect(rows.nth(1).locator(".badge-silent")).to_have_text("silent")
        expect(rows.nth(0).locator(".badge-silent")).to_have_count(0)

        # Review layout: results take the left column and Live steps aside until New run.
        expect(page.get_by_role("region", name="Live", exact=True)).to_be_hidden()
        expect(page.get_by_role("region", name="Run", exact=True)).to_be_hidden()
        page.get_by_role("region", name="This run", exact=True).get_by_role("button", name="New run").click()
        expect(page.get_by_role("region", name="Live", exact=True)).to_be_visible()
        expect(page.get_by_role("region", name="Run", exact=True).get_by_role("button", name="Start")).to_be_enabled()
        assert not errors, errors
    finally:
        page.close()


def test_the_demo_frame_shows_its_decode_and_the_export_menu(browser, server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, server)
        decoded_scene(page, server)
        results = page.get_by_role("region", name="Results", exact=True)
        assert results.locator("td.decode", has_text="FM voice").count() >= 1
        results.locator(".export-menu summary").click()
        link = results.locator(".export-menu a", has_text="keyups.csv")
        assert link.get_attribute("href").endswith("/export/keyups.csv")
        assert not errors, errors
    finally:
        page.close()
