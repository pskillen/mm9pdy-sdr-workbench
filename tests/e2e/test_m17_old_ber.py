"""An M17 BER stored before m17 1.2.0 reads a little low (it counted each frame at the timing that decoded best). The
card says so, and Compare shows it beside a newer one without a difference, on a phone without pushing the values off
the screen."""

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import compare_address, inspect_keyup, open_shell, start_server, wait_for_compare, watch_errors
from tests.conftest import FIXTURES

pytestmark = pytest.mark.e2e

PHONE = {"width": 390, "height": 844}
NOTE = "This older result (m17 before 1.2.0) counted each frame's errors at the sample timing that decoded best"
LABEL = "BER est. (M17 before 1.2.0 reads low: re-analyse)"


@pytest.fixture(scope="module")
def server():
    """Two recorded runs of the same M17 capture: "Older" is served as m17 1.1.0 stored it, "Newer" as it is."""
    with start_server(demo_iq=FIXTURES / "m17-155000.u8") as server:
        server.record_run(4, "Older")
        server.record_run(4, "Newer")
        yield server


def as_stored_before(page, row):
    """Serve the run's summary and key-up results without `ber_timing`, as a revision analysed before m17 1.2.0."""

    def summary(route):
        body = route.fetch().json()
        for keyup in body["keyups"]:
            (keyup.get("eye") or {}).pop("ber_timing", None)
        route.fulfill(json=body)

    def keyup(route):
        body = route.fetch().json()
        body["results"]["m17"]["values"].pop("ber_timing", None)
        route.fulfill(json=body)

    page.route(f"**/api/runs/default/{row['id']}/revs/*/summary", summary)
    page.route(f"**/api/runs/default/{row['id']}/revs/*/keyups/*", keyup)


@pytest.mark.parametrize("age", ["Older", "Newer"])
def test_the_m17_card_says_when_its_ber_is_from_before_1_2_0(browser, server, age):
    rows = {row["label"]: row for row in server.runs()}
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        as_stored_before(page, rows["Older"])
        open_shell(page, server)
        page.evaluate("id => { location.hash = `#/runs?open=default/${id}`; }", rows[age]["id"])
        results = page.get_by_role("region", name="Results", exact=True)
        inspect_keyup(page, results, results.locator("tbody tr").first)
        block = page.locator("[data-block=m17]")
        expect(block).to_contain_text("Pre-FEC BER", timeout=15_000)
        note = block.locator("[data-note=m17-ber-old]")
        if age == "Older":
            expect(note).to_contain_text(NOTE)
            expect(note).to_contain_text("Analyse the run again")
        else:
            expect(note).to_have_count(0)
        assert errors == []
    finally:
        page.close()


def test_compare_gives_no_ber_difference_between_an_older_and_a_newer_m17_result_and_fits_a_phone(browser, server):
    rows = {row["label"]: row for row in server.runs()}
    page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(page)
        as_stored_before(page, rows["Older"])
        open_shell(page, server)
        page.evaluate("hash => { location.hash = hash; }", compare_address(rows["Older"], 1, rows["Newer"], 1))
        wait_for_compare(page)
        numbers = page.get_by_role("region", name="Numbers")
        line = numbers.locator("tbody tr", has=page.get_by_role("rowheader", name=LABEL, exact=True))
        expect(line).to_have_count(1)
        expect(line.locator(".cell-a")).to_contain_text("%")
        expect(line.locator(".cell-b")).to_contain_text("%")
        assert line.locator(".cell-delta strong").inner_text().strip() in ("", "—")
        # The long name wraps: every value of the row is on the screen without scrolling sideways.
        for cell in ("a", "b", "delta"):
            box = line.locator(f".cell-{cell}").bounding_box()
            assert box["x"] >= 0 and box["x"] + box["width"] <= PHONE["width"], (cell, box)
        wrap = numbers.locator(".compare-table-wrap")
        assert wrap.evaluate("(el) => el.scrollWidth <= el.clientWidth")
        # Two newer results are compared as before.
        page.evaluate("hash => { location.hash = hash; }", compare_address(rows["Newer"], 1, rows["Newer"], 1))
        wait_for_compare(page)
        same = numbers.locator("tbody tr", has=page.get_by_role("rowheader", name="BER est.", exact=True))
        expect(same).to_have_count(1)
        assert same.locator(".cell-delta strong").inner_text().strip() not in ("", "—")
        assert errors == []
    finally:
        page.close()
