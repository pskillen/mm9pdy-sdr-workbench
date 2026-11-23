import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_bench_run, start_server, watch_errors
from tests.project_helpers import UV5R

pytestmark = pytest.mark.e2e


@pytest.fixture
def server():
    with start_server(projects=(UV5R,)) as demo:
        yield demo


@pytest.fixture
def desktop(browser, server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        yield page, server, errors
    finally:
        page.close()


def _cells(results, row_text):
    row = results.get_by_role("row", name=re.compile(row_text))
    return [cell.inner_text() for cell in row.locator("td").all()]


def test_the_table_shows_each_row_its_totals_and_the_typed_answers(desktop):
    page, server, errors = desktop
    results = open_bench_run(page, server)
    expect(results.get_by_role("tab", name=re.compile("By tag"))).to_have_attribute("aria-selected", "true")
    headers = [header.inner_text().strip() for header in results.locator("thead th").all()]
    assert headers == ["Row", "Sent", "On air", "Decoded", "Good", "Bad", "Drop", "Verdict"]
    assert _cells(results, "A · voice")[:6] == ["2", "2", "0", "0", "0", "0"]
    assert _cells(results, "A · data")[:6] == ["3", "3", "3", "2", "1", "0"]  # the redone send is not counted
    assert _cells(results, "B · data")[:6] == ["3", "2", "2", "1", "0", "1"]  # one send nobody heard
    assert _cells(results, "All rows")[:6] == ["8", "7", "5", "3", "1", "1"]
    assert not errors, errors


def test_a_row_filters_the_list_and_opens_its_first_key_up(desktop):
    page, server, errors = desktop
    results = open_bench_run(page, server)
    results.get_by_role("row", name=re.compile("B · data")).click()
    tiles = results.locator(".row-tile")
    expect(tiles).to_have_count(2)
    expect(tiles.nth(0)).to_contain_text("Good")
    expect(tiles.nth(1)).to_contain_text("Drop")
    inspector = page.get_by_role("region", name="Inspector")
    expect(inspector.get_by_role("heading", name=re.compile("#7"))).to_be_visible(timeout=15_000)
    tiles.nth(1).click()  # a tile opens its key-up
    expect(inspector.get_by_role("heading", name=re.compile("#8"))).to_be_visible(timeout=15_000)
    results.get_by_role("tab", name=re.compile("All key-ups")).click()
    expect(results.locator(".filter-chip")).to_contain_text("Row B · data")
    expect(results.locator("tbody tr[data-keyup]")).to_have_count(2)
    results.get_by_role("button", name="Show all key-ups").click()
    expect(results.locator("tbody tr[data-keyup]")).to_have_count(8)
    results.get_by_role("tab", name="Steps").click()
    expect(results.locator("tr[data-step]")).to_have_count(10)
    expect(results.locator('tr[data-step="s1#1"]')).to_contain_text("overridden")
    expect(results.locator('tr[data-step="v3#1"]')).to_contain_text("skipped")
    assert not errors, errors


def test_restore_makes_a_new_revision_and_the_open_table_changes_only_after_show(desktop):
    page, server, errors = desktop
    results = open_bench_run(page, server)
    assert _cells(results, "A · data")[1] == "3"
    results.get_by_role("tab", name=re.compile("All key-ups")).click()
    redone = results.locator("tr.is-superseded")
    expect(redone).to_contain_text("attempt 1 (redone)")
    redone.get_by_role("button", name="Restore").click()
    newer = page.locator(".viewer-newer")  # the Runs view offers the new revision beside the run's name
    expect(newer).to_contain_text("Newer results (rev 2)", timeout=30_000)
    expect(results.locator("tr.is-superseded")).to_have_count(1)  # the open results stay put
    results.get_by_role("tab", name=re.compile("By tag")).click()
    assert _cells(results, "A · data")[1] == "3"
    newer.get_by_role("button", name="Show").click()
    expect(results.get_by_role("row", name=re.compile("A · data")).locator("td").nth(1)).to_have_text(
        "4", timeout=15_000
    )
    assert _cells(results, "A · data")[0] == "3"  # sent is the steps' count: the redone attempt was never "done"
    results.get_by_role("tab", name=re.compile("All key-ups")).click()
    expect(results.locator("tr.is-superseded")).to_have_count(0)
    rows = server.api("GET", "/api/runs")
    assert rows and not errors, errors


def test_the_phone_scrolls_the_table_sideways_and_keeps_the_row_visible(browser, server):
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(page)
        results = open_bench_run(page, server)
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        scroller = results.locator(".results-grid-scroll").first
        assert scroller.evaluate("node => node.scrollWidth > node.clientWidth")
        scroller.evaluate("node => { node.scrollLeft = node.scrollWidth; }")
        head = results.locator("tbody .row-head").first
        assert head.bounding_box()["x"] >= scroller.bounding_box()["x"] - 1  # the row names stay in view
        assert not errors, errors
    finally:
        page.close()
