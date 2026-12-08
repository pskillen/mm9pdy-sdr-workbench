import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_bench_run, start_server, watch_errors
from tests.project_helpers import UV5R

pytestmark = pytest.mark.e2e


def swatch(locator):
    return locator.locator(".key-swatch").first.get_attribute("data-colour")


def test_a_timeline_run_colours_key_ups_by_table_row_and_the_choice_is_remembered(browser):
    with start_server(projects=(UV5R,)) as server:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            errors = watch_errors(page)
            results = open_bench_run(page, server)
            colour_by = results.get_by_label("Colour by")
            expect(colour_by).to_have_value("row")
            a_data = results.get_by_role("row", name=re.compile("A · data"))
            b_data = results.get_by_role("row", name=re.compile("B · data"))
            expect(a_data.locator(".key-swatch")).to_have_count(1)
            assert swatch(a_data) != swatch(b_data)

            # The chosen row's tiles carry the row's colour, and so do its rows in the list.
            b_data.click()
            tiles = results.locator(".row-tile")
            expect(tiles).to_have_count(2)
            assert {swatch(tile) for tile in tiles.all()} == {swatch(b_data)}
            results.get_by_role("tab", name=re.compile("All key-ups")).click()
            results.get_by_role("button", name="Show all key-ups").click()
            rows = results.locator("tbody tr[data-keyup]")
            expect(rows).to_have_count(8)
            by_key = {}
            for row in rows.all():
                mark = row.locator(".key-swatch")
                expect(mark).to_have_count(1)
                by_key.setdefault(mark.get_attribute("data-colour-key"), set()).add(mark.get_attribute("data-colour"))
            assert all(len(tokens) == 1 for tokens in by_key.values()), by_key  # one colour per row of the table

            colour_by.select_option("verdict")
            expect(rows.first.locator(".key-swatch")).to_have_attribute(
                "data-colour-key", re.compile("pass|warn|fail|none")
            )
            colour_by.select_option("off")
            expect(results.locator(".key-swatch")).to_have_count(0)
            results = open_bench_run(page, server)  # opened afresh, the run keeps the choice
            expect(results.get_by_label("Colour by")).to_have_value("off")
            expect(results.locator(".key-swatch")).to_have_count(0)
            assert not errors, errors
        finally:
            page.close()
