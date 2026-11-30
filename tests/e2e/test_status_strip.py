"""The recorder strip heads the Live column, the other views get one slim line, a stopped run's card says what
next, the "Results updated" notice is a line in the page, and the phone banner is small."""

import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, watch_errors
from tests.project_helpers import MIC_GAIN, UV5R, copy_project, edit_manifest

pytestmark = pytest.mark.e2e

SCENARIO = Path(__file__).resolve().parents[2] / "scenarios" / "two-keyups.json"
PHONE = {"width": 390, "height": 844}


@contextmanager
def bench(browser, *, width=1440, height=900, mobile=False, guided=False, **options):
    options.setdefault("projects", (MIC_GAIN,))
    with start_server(demo_scenario=SCENARIO, **options) as server:
        page = browser.new_page(viewport={"width": width, "height": height}, is_mobile=mobile, has_touch=mobile)
        try:
            errors = watch_errors(page)
            if guided:
                server.api("POST", "/api/projects/current", {"id": "mic-gain-ab"})
            open_shell(page, server)
            yield server, page, errors
        finally:
            page.close()


def band(page):
    return page.get_by_role("region", name="Recording status")


def start_guided(page):
    page.get_by_role("region", name="Guided run", exact=True).get_by_role("button", name="Start guided run").click()
    expect(page.get_by_role("region", name="Run steps")).to_be_visible(timeout=10_000)


def notice(page):
    return page.get_by_role("status").filter(has_text="Results updated")


def test_the_strip_sits_on_top_of_the_live_column(browser):
    with bench(browser) as (server, page, errors):
        server.start_run()
        expect(band(page).get_by_text("REC", exact=True)).to_be_visible(timeout=10_000)
        strip = band(page).bounding_box()
        live = page.get_by_role("region", name="Live", exact=True).bounding_box()
        fft = page.locator(".spectrum-chart canvas").bounding_box()
        assert strip["x"] >= live["x"] - 1
        assert strip["x"] + strip["width"] <= live["x"] + live["width"] + 1
        assert strip["y"] + strip["height"] <= live["y"] + 1
        assert fft["y"] - (strip["y"] + strip["height"]) <= 200
        assert not errors, errors


def test_a_free_run_gets_a_what_next_card_not_a_dead_form(browser):
    with bench(browser) as (server, page, errors):
        server.start_run()
        card = page.get_by_role("region", name="Free run", exact=True)
        expect(card).to_contain_text("Key up when you are ready", timeout=10_000)
        expect(page.get_by_label("Frequency", exact=True)).to_have_count(0)
        expect(card).to_contain_text("Key-up #1 heard", timeout=30_000)
        assert not errors, errors


def test_the_strip_names_the_guided_run_and_step(browser):
    with bench(browser, guided=True) as (_server, page, errors):
        start_guided(page)
        expect(band(page)).to_contain_text("Mic gain A/B: two key-ups")
        expect(band(page)).to_contain_text("step 1 of 7")
        page.get_by_role("region", name="Run steps").get_by_role("button", name="Next").click()
        expect(band(page)).to_contain_text("step 2 of 7", timeout=10_000)
        assert not errors, errors


def test_other_views_have_no_bar_while_idle_and_a_slim_line_while_recording(browser):
    with bench(browser) as (server, page, errors):
        page.goto(page.url.split("#")[0] + "#/runs")
        expect(band(page)).to_have_count(0)
        server.start_run()
        slim = band(page)
        expect(slim).to_contain_text("Back to the Bench", timeout=10_000)
        slim.get_by_role("button", name="Stop").click()
        expect(band(page)).to_have_count(0, timeout=10_000)
        page.goto(page.url.split("#")[0] + "#/bench")
        expect(band(page)).to_contain_text("IDLE")
        assert not errors, errors


def test_the_ended_card_offers_show_results_not_analyse(browser):
    with bench(browser, guided=True) as (server, page, errors):
        start_guided(page)
        time.sleep(4)
        server.api("POST", "/api/runs/current/abort", {"reason": "test"})
        card = page.get_by_role("region", name="Run steps")
        expect(card).to_contain_text("Run aborted", timeout=10_000)
        expect(card.get_by_role("button", name="Analyse", exact=True)).to_have_count(0)
        show = card.get_by_role("button", name="Show results")
        expect(show).to_be_enabled(timeout=40_000)
        show.click()
        expect(page.get_by_role("region", name="Results", exact=True).locator("tbody tr").first).to_be_visible()
        assert not errors, errors


def test_a_stopped_free_run_card_offers_show_results(browser):
    with bench(browser) as (server, page, errors):
        server.start_run()
        expect(page.get_by_role("region", name="Free run", exact=True)).to_contain_text("Key-up #1", timeout=30_000)
        server.stop_run()
        card = page.get_by_role("region", name="Free run", exact=True)
        expect(card).to_contain_text("Run stopped", timeout=10_000)
        expect(card.get_by_role("button", name="Show results")).to_be_enabled(timeout=40_000)
        expect(page.get_by_role("region", name="Run", exact=True).get_by_role("button", name="Start")).to_be_enabled()
        assert not errors, errors


def test_the_notice_is_in_the_flow_not_floating(browser):
    with bench(browser, **PHONE, mobile=True) as (server, page, errors):
        server.start_run()
        expect(page.get_by_role("region", name="Free run", exact=True)).to_contain_text("Key-up #1", timeout=30_000)
        server.stop_run()
        line = notice(page)
        expect(line).to_be_visible(timeout=40_000)
        assert line.evaluate("el => getComputedStyle(el).position") != "fixed"
        assert page.locator(".toast").count() == 0
        start = page.get_by_role("region", name="Run", exact=True).get_by_role("button", name="Start")
        start.evaluate("el => el.scrollIntoView({ block: 'center' })")
        assert start.evaluate(
            "el => { const r = el.getBoundingClientRect();"
            " return document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === el; }"
        )
        assert not errors, errors


def test_the_phone_banner_is_small(browser):
    with bench(browser, **PHONE, mobile=True) as (server, page, errors):
        server.start_run()
        expect(page.locator(".band-stack .band-waterfall")).to_be_visible(timeout=10_000)
        expect(band(page)).to_contain_text("LISTENING")
        stack = page.locator(".band-stack").bounding_box()
        banner = band(page).bounding_box()
        waterfall = page.locator(".band-waterfall").bounding_box()
        assert banner["height"] <= 76, banner
        assert stack["height"] <= 142, stack
        assert waterfall["height"] >= 56
        text = band(page).inner_text()
        assert "Disk" not in text and "Gapless" not in text
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors, errors


def test_the_pins_line_is_not_under_the_banner_on_a_phone(browser, tmp_path):
    folder = copy_project(UV5R, tmp_path / "old")
    edit_manifest(folder, lambda manifest: manifest.update(workbench=">=9,<10"))
    with bench(browser, **PHONE, mobile=True, guided=True) as (server, page, errors):
        server.start_run()
        expect(page.get_by_role("region", name="Free run", exact=True)).to_be_visible(timeout=10_000)
        card = page.get_by_role("region", name="Free run", exact=True).bounding_box()
        pins = page.get_by_role("region", name="Project pins").bounding_box()
        assert pins["y"] >= card["y"] + card["height"] - 1
        assert not errors, errors
    with start_server(projects=(folder,)) as server:
        page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
            expect(page.get_by_role("alert").filter(has_text="Read-only")).to_be_visible(timeout=10_000)
            banner = page.get_by_role("alert").filter(has_text="Read-only").bounding_box()
            guided = page.get_by_role("region", name="Guided run", exact=True).bounding_box()
            assert banner["y"] < guided["y"]
            assert not errors, errors
        finally:
            page.close()


def test_the_phone_fft_is_taller(browser):
    with bench(browser, **PHONE, mobile=True) as (_server, page, errors):
        page.get_by_role("navigation", name="Views").get_by_role("link", name="Live").click()
        expect(page.locator(".spectrum-chart canvas")).to_be_visible()
        assert page.locator(".spectrum-chart canvas").bounding_box()["height"] >= 70
        assert not errors, errors


def test_markers_are_on_the_phone_steps_tab(browser):
    with bench(browser, **PHONE, mobile=True, guided=True) as (_server, page, errors):
        start_guided(page)
        markers = page.get_by_role("region", name="Markers")
        expect(markers).to_have_count(1)
        assert markers.get_by_role("button").count() >= 3
        expect(markers.get_by_role("button", name="Voice")).to_be_enabled(timeout=20_000)
        markers.get_by_role("button", name="Voice").click()
        expect(markers).to_contain_text("Marked Voice")
        page.get_by_role("navigation", name="Views").get_by_role("link", name="Live").click()
        expect(page.get_by_role("region", name="Markers").locator(".marker-grid button")).to_have_count(9)
        assert not errors, errors


def test_a_slim_error_line_on_the_runs_view(browser):
    with bench(browser, demo_fail="busy") as (_server, page, errors):
        region = page.get_by_role("region", name="Run", exact=True)
        region.get_by_role("button", name="Start").click()
        expect(page.get_by_text("NOT RECORDING").first).to_be_visible(timeout=10_000)
        page.goto(page.url.split("#")[0] + "#/runs")
        expect(band(page)).to_contain_text("NOT RECORDING")
        expect(band(page).get_by_role("link", name="Back to the Bench")).to_be_visible()
        assert all("409" in error for error in errors), errors  # the refused Start is the only error
