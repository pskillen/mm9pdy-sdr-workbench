import re

import numpy as np
import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_bench_run, open_shell, record_and_show, start_server, watch_errors
from tests.conftest import FIXTURES
from tests.project_helpers import UV5R
from workbench.sdk import synthetic

pytestmark = pytest.mark.e2e


@pytest.fixture
def fixture_server():
    with start_server(demo_iq=FIXTURES / "uv5r-131941.u8") as server:
        yield server


def stepper(results):
    return results.get_by_role("group", name=re.compile("Step through key-ups"))


def test_prev_next_and_arrow_keys_step_the_selection_on_desktop(browser, fixture_server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        results = record_and_show(page, fixture_server, 13)
        rows = results.locator("tbody tr")
        expect(rows.nth(1)).to_be_visible()  # at least two; the looped fixture can give three
        count = rows.count()
        control = stepper(results)
        expect(control).to_contain_text(f"— of {count}")
        control.get_by_role("button", name="Next key-up in the list").click()
        expect(rows.nth(0)).to_have_attribute("data-selected", "true")
        expect(control).to_contain_text(f"#1 · 1 of {count}")
        inspector = page.get_by_role("region", name="Inspector", exact=True)
        expect(inspector.locator("h3").first).to_have_text("#1")
        expect(control.get_by_role("button", name="Previous key-up in the list")).to_be_disabled()

        page.evaluate("document.activeElement?.blur()")
        page.keyboard.press("ArrowRight")
        expect(rows.nth(1)).to_have_attribute("data-selected", "true")
        overview = results.get_by_role("group", name="Capture overview")
        expect(overview.get_by_role("button", name="Key-up 2", exact=True)).to_have_attribute("aria-pressed", "true")
        for _ in range(count - 2):
            page.keyboard.press("ArrowRight")
        expect(rows.nth(count - 1)).to_have_attribute("data-selected", "true")
        expect(control.get_by_role("button", name="Next key-up in the list")).to_be_disabled()
        for _ in range(count - 2):
            page.keyboard.press("ArrowLeft")
        expect(rows.nth(1)).to_have_attribute("data-selected", "true")
        page.keyboard.press("ArrowLeft")
        expect(rows.nth(0)).to_have_attribute("data-selected", "true")
        expect(inspector.locator("h3").first).to_have_text("#1")

        # A free run is not coloured by default, and arrows in the Colour by select stay with the select.
        colour_by = results.get_by_label("Colour by")
        expect(colour_by).to_have_value("off")
        expect(results.locator(".key-swatch")).to_have_count(0)
        colour_by.focus()
        page.keyboard.press("ArrowRight")
        expect(rows.nth(0)).to_have_attribute("data-selected", "true")
        expect(control).to_contain_text(f"#1 · 1 of {count}")
        assert not errors, errors
    finally:
        page.close()


def test_stepping_on_a_phone_moves_the_highlight_and_keeps_the_list(browser, fixture_server):
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        results = record_and_show(page, fixture_server, 13)
        rows = results.locator("tbody tr")
        expect(rows.nth(1)).to_be_visible()  # at least two; the looped fixture can give three
        control = stepper(results)
        control.get_by_role("button", name="Next key-up in the list").tap()
        expect(rows.nth(0)).to_have_attribute("data-selected", "true")
        control.get_by_role("button", name="Next key-up in the list").tap()
        expect(rows.nth(1)).to_have_attribute("data-selected", "true")
        expect(results).to_be_visible()
        expect(page.get_by_role("region", name="Inspector", exact=True)).to_have_count(0)
        overview = results.get_by_role("group", name="Capture overview")
        expect(overview.get_by_role("button", name="Key-up 2", exact=True)).to_have_attribute("aria-pressed", "true")
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        # Finger-sized: the stepper's buttons and the Colour by select are at least 40 px each way.
        for target in (
            control.get_by_role("button", name="Previous key-up in the list"),
            control.get_by_role("button", name="Next key-up in the list"),
        ):
            box = target.bounding_box()
            assert box["width"] >= 40 and box["height"] >= 40, box
        assert results.get_by_label("Colour by").bounding_box()["height"] >= 40
        assert not errors, errors
    finally:
        page.close()


def test_stepping_walks_only_the_key_ups_a_table_row_shows(browser):
    with start_server(projects=(UV5R,)) as server:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            errors = watch_errors(page)
            results = open_bench_run(page, server)
            results.get_by_role("row", name=re.compile("B · data")).click()
            control = stepper(results)
            expect(control).to_contain_text("#7 · 1 of 2", timeout=15_000)
            page.evaluate("document.activeElement?.blur()")
            page.keyboard.press("ArrowRight")
            expect(control).to_contain_text("#8 · 2 of 2")
            expect(results.locator('[data-tile="8"]')).to_have_attribute("aria-pressed", "true")
            page.keyboard.press("ArrowRight")  # the end of the row: nothing past it
            expect(control).to_contain_text("#8 · 2 of 2")
            # The Inspector's ◀ ▶ walk the same row, so its ▶ is off at the row's end and ◀ at its start.
            inspector = page.get_by_role("region", name="Inspector", exact=True)
            expect(inspector.locator("h3").first).to_have_text("#8")
            expect(inspector.get_by_role("button", name="Next key-up", exact=True)).to_be_disabled()
            inspector.get_by_role("button", name="Previous key-up", exact=True).click()
            expect(inspector.locator("h3").first).to_have_text("#7")
            expect(control).to_contain_text("#7 · 1 of 2")
            expect(inspector.get_by_role("button", name="Previous key-up", exact=True)).to_be_disabled()
            expect(inspector.get_by_role("button", name="Next key-up", exact=True)).to_be_enabled()
            assert not errors, errors
        finally:
            page.close()


def test_one_key_up_leaves_both_steps_off(browser, tmp_path):
    burst = synthetic.tone_burst(1.5, pad=1.0, offset_hz=0, deviation_hz=2500, tone_hz=1000)
    iq = tmp_path / "one-keyup.u8"
    np.concatenate([burst, synthetic.noise(30, sigma=1.0, seed=5)]).tofile(iq)
    with start_server(demo_iq=iq) as server:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            results = record_and_show(page, server, 5, cap=20)
            expect(results.locator("tbody tr")).to_have_count(1, timeout=10_000)
            control = stepper(results)
            expect(control).to_contain_text("— of 1")
            control.get_by_role("button", name="Next key-up in the list").click()
            expect(control).to_contain_text("#1 · 1 of 1")
            expect(control.get_by_role("button", name="Previous key-up in the list")).to_be_disabled()
            expect(control.get_by_role("button", name="Next key-up in the list")).to_be_disabled()
            inspector = page.get_by_role("region", name="Inspector", exact=True)
            expect(inspector.get_by_role("button", name="Previous key-up", exact=True)).to_be_disabled()
            expect(inspector.get_by_role("button", name="Next key-up", exact=True)).to_be_disabled()
            assert not errors, errors
        finally:
            page.close()
