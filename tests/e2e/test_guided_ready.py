"""The Bench offers a project's guided run before anything records: the timeline by name, every step, Start."""

from contextlib import contextmanager
from pathlib import Path

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, watch_errors
from tests.project_helpers import MIC_GAIN

pytestmark = pytest.mark.e2e

SCENARIO = Path(__file__).resolve().parents[2] / "scenarios" / "two-keyups.json"


@contextmanager
def mic_gain(browser, *, width=1440, height=900, mobile=False, **options):
    """A server on the two-key-ups source with the mic-gain project current, and a page open on its Bench."""
    with start_server(demo_scenario=SCENARIO, projects=(MIC_GAIN,), **options) as server:
        page = browser.new_page(viewport={"width": width, "height": height}, is_mobile=mobile, has_touch=mobile)
        try:
            errors = watch_errors(page)
            server.api("POST", "/api/projects/current", {"id": "mic-gain-ab"})
            open_shell(page, server)
            yield server, page, errors
        finally:
            page.close()


def ready(page):
    card = page.get_by_role("region", name="Guided run", exact=True)
    expect(card).to_be_visible(timeout=10_000)
    return card


def test_a_project_with_a_timeline_offers_the_guided_run_first(browser):
    with mic_gain(browser) as (_server, page, errors):
        card = ready(page)
        expect(page.get_by_role("region", name="Steps", exact=True).locator(".rail-row")).to_have_count(7)
        expect(page.get_by_label("Frequency", exact=True)).to_have_count(0)
        expect(card.get_by_role("button", name="Start guided run")).to_have_class("primary")
        expect(card.get_by_role("button", name="Free run instead")).to_be_visible()
        expect(card).to_contain_text("7 steps · 2 key-ups · 1 question")
        assert not errors


def test_start_begins_the_guided_run_not_a_free_run(browser):
    with mic_gain(browser) as (server, page, errors):
        ready(page).get_by_role("button", name="Start guided run").click()
        expect(page.get_by_role("region", name="Run steps")).to_contain_text("Radio is on mic gain LOW", timeout=10_000)
        run = server.runs()[0]
        assert run["id"].endswith("-ab")
        assert run["kind"] == "timeline"
        assert not errors


def test_enter_starts_the_guided_run(browser):
    with mic_gain(browser) as (server, page, errors):
        card = ready(page)
        # Enter is bound in an effect after paint and ignored until Start is enabled: a press before either is lost.
        expect(card).to_have_attribute("data-keys-ready", "")
        expect(card.get_by_role("button", name="Start guided run")).to_be_enabled()
        with page.expect_request(lambda r: r.url.endswith("/api/runs") and r.method == "POST") as sent:
            page.keyboard.press("Enter")
        assert sent.value.post_data_json["timeline"] == "ab"
        expect(page.get_by_role("region", name="Run steps")).to_be_visible(timeout=10_000)
        assert len(server.runs()) == 1
        assert not errors


def test_free_run_instead_shows_the_form_and_records_a_free_run(browser):
    with mic_gain(browser) as (server, page, errors):
        ready(page).get_by_role("button", name="Free run instead").click()
        run_card = page.get_by_role("region", name="Run", exact=True)
        expect(run_card.get_by_label("Frequency")).to_be_visible()
        run_card.get_by_role("button", name="Back to the guided run").click()
        ready(page).get_by_role("button", name="Free run instead").click()
        run_card.get_by_role("button", name="Start", exact=True).click()
        expect(page.get_by_text("REC", exact=True)).to_be_visible(timeout=10_000)
        assert server.runs()[0]["id"].endswith("-free")
        assert not errors


def test_a_free_run_in_progress_does_not_show_the_ready_card(browser):
    with mic_gain(browser) as (server, page, errors):
        ready(page).get_by_role("button", name="Free run instead").click()
        page.get_by_role("region", name="Run", exact=True).get_by_role("button", name="Start", exact=True).click()
        expect(page.get_by_text("REC", exact=True)).to_be_visible(timeout=10_000)
        expect(page.get_by_text("not recording yet")).to_have_count(0)
        expect(page.get_by_role("button", name="Start guided run")).to_have_count(0)
        assert server.runs()[0]["id"].endswith("-free")
        assert not errors


def test_ready_is_above_the_fold_at_1440(browser):
    with mic_gain(browser) as (_server, page, errors):
        card = ready(page)
        start = card.get_by_role("button", name="Start guided run").bounding_box()
        fifth = page.get_by_role("region", name="Steps", exact=True).locator(".rail-row").nth(4).bounding_box()
        assert start["y"] + start["height"] <= 900
        assert fifth["y"] + fifth["height"] <= 900
        assert not errors


def test_phone_dock_holds_start_guided_run(browser):
    with mic_gain(browser, width=390, height=844, mobile=True) as (_server, page, errors):
        ready(page)
        dock = page.locator(".rstep-dock")
        expect(dock).to_be_visible()
        expect(dock.get_by_role("button", name="Free run instead")).to_be_visible()
        start = dock.get_by_role("button", name="Start guided run")
        expect(start).to_be_visible()
        tabs_top = page.evaluate("document.querySelector('nav.phone-tabs')?.getBoundingClientRect().top")
        box = dock.bounding_box()
        assert tabs_top is not None and box["y"] + box["height"] <= tabs_top + 1
        centre = start.bounding_box()
        hit = page.evaluate(
            "([x, y]) => document.elementFromPoint(x, y).closest('button')?.textContent.trim()",
            [centre["x"] + centre["width"] / 2, centre["y"] + centre["height"] / 2],
        )
        assert hit.startswith("Start guided run")
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert not errors


def test_several_timelines_use_a_select_and_the_choice_is_remembered(browser, server):
    server.api("POST", "/api/projects/current", {"id": "demo"})
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, server)
        card = ready(page)
        choice = card.get_by_label("Timeline")
        expect(choice.locator("option")).to_have_count(4)
        steps = page.get_by_role("region", name="Steps", exact=True)
        first_steps = steps.inner_text()
        choice.select_option("demo-actions")
        expect(steps).not_to_have_text(first_steps)
        card.get_by_role("button", name="Start guided run").click()
        expect(page.get_by_role("region", name="Run steps")).to_be_visible(timeout=10_000)
        server.api("POST", "/api/runs/current/abort", {"reason": "test"})
        page.reload()
        expect(ready(page).get_by_label("Timeline")).to_have_value("demo-actions", timeout=10_000)
        assert not errors
    finally:
        page.close()


def test_project_timelines_page_runs_the_timeline_on_the_bench(browser):
    with mic_gain(browser) as (_server, page, errors):
        page.evaluate("location.hash = '#/project?section=timelines'")
        page.get_by_role("button", name="Run on the Bench").click()
        expect(page).to_have_url(f"{page.url.split('#')[0]}#/bench")
        ready(page)
        expect(page.get_by_text("IDLE", exact=True)).to_be_visible()
        assert not errors


def test_run_on_the_bench_leaves_free_run_mode(browser):
    with mic_gain(browser) as (_server, page, errors):
        ready(page).get_by_role("button", name="Free run instead").click()
        expect(page.get_by_role("region", name="Run", exact=True)).to_be_visible()
        page.evaluate("location.hash = '#/project?section=timelines'")
        page.get_by_role("button", name="Run on the Bench").click()
        ready(page)
        expect(page.get_by_label("Frequency", exact=True)).to_have_count(0)
        assert not errors


def test_try_again_after_a_busy_dongle_starts_the_guided_run_again(browser):
    with mic_gain(browser, demo_fail="busy") as (_server, page, errors):
        ready(page).get_by_role("button", name="Start guided run").click()
        expect(page.get_by_text("Dongle busy", exact=False).first).to_be_visible(timeout=10_000)
        with page.expect_request(lambda r: r.url.endswith("/api/runs") and r.method == "POST") as sent:
            page.get_by_role("button", name="Try again").click()
        assert sent.value.post_data_json["timeline"] == "ab"
        # The only failures are the 409s the busy dongle was set up to cause.
        assert errors and all("409" in e for e in errors)
