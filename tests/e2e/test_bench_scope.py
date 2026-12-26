"""The Bench belongs to the selected project: it shows a run while it records and until New run or a project switch."""

import re
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, watch_errors
from tests.project_helpers import MIC_GAIN

pytestmark = pytest.mark.e2e

SCENARIO = Path(__file__).resolve().parents[2] / "scenarios" / "two-keyups.json"
NOTHING = "No results to show yet."


@contextmanager
def bench(browser, *, width=1440, height=900, mobile=False):
    with start_server(demo_scenario=SCENARIO, projects=(MIC_GAIN,)) as server:
        for identity in ("mic-gain-ab", "default"):
            server.api("POST", "/api/projects/current", {"id": identity})
        page = browser.new_page(viewport={"width": width, "height": height}, is_mobile=mobile, has_touch=mobile)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            yield server, page, errors
        finally:
            page.close()


def chip(page):
    return page.get_by_role("banner").locator(".project-switch summary")


def results(page):
    return page.get_by_role("region", name="Results", exact=True)


def live_rows(page):
    return page.get_by_role("region", name="Live", exact=True).locator("tbody tr")


def this_run(page):
    return page.get_by_role("region", name="This run", exact=True)


def record_and_show(page, server, label="Demo free run"):
    """Record a free run in the selected project until one key-up is listed, stop, and press Show."""
    server.start_run(label)
    expect(live_rows(page).first).to_be_visible(timeout=30_000)
    server.stop_run()
    toast = page.get_by_role("status").filter(has_text="Results updated")
    expect(toast).to_be_visible(timeout=30_000)
    toast.get_by_role("button", name="Show").click()
    expect(results(page).locator("tbody tr").first).to_be_visible()
    return next(row for row in server.runs() if row["label"] == label)


def wait_for(check, timeout=40):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = check()
        if found:
            return found
        time.sleep(0.3)
    raise AssertionError("The condition was not met in time")


def test_a_project_switch_clears_the_bench(browser):
    with bench(browser) as (server, page, errors):
        record_and_show(page, server)
        chip(page).click()
        page.locator(".project-menu").get_by_role("button", name="Mic gain A/B").click()
        notice = page.get_by_role("status").filter(has_text="Now in")
        expect(notice).to_contain_text("Mic gain A/B")
        expect(notice.get_by_role("button", name="Back to Default project")).to_be_visible()
        expect(results(page)).to_contain_text(NOTHING)
        expect(live_rows(page)).to_have_count(0)
        expect(page.get_by_role("region", name="Guided run", exact=True)).to_be_visible()
        expect(this_run(page)).to_have_count(0)
        assert not errors, errors


def test_reanalyse_acts_on_the_run_it_names(browser):
    with bench(browser) as (server, page, errors):
        first = server.record_run(3, "Run A")
        server.api("POST", "/api/projects/current", {"id": "mic-gain-ab"})
        second = server.record_run(3, "Run B")
        assert (first["current_rev"], second["current_rev"]) == (1, 1)
        page.evaluate(f"location.hash = '#/runs?open=default/{first['id']}'")
        header = this_run(page)
        expect(header).to_have_class(re.compile(r"\bforeign\b"))
        header.get_by_role("button", name="Re-analyse this run").click()

        def revisions():
            rows = {row["label"]: row["current_rev"] for row in server.runs()}
            return rows if rows["Run A"] == 2 else None

        assert wait_for(revisions)["Run B"] == 1
        assert not errors, errors


def test_nothing_loads_by_itself_after_a_reload(browser):
    with bench(browser) as (server, page, errors):
        row = record_and_show(page, server)
        page.reload()
        expect(results(page)).to_contain_text(NOTHING)
        expect(live_rows(page)).to_have_count(0)
        last = page.get_by_text("Last run here")
        expect(last).to_be_visible(timeout=10_000)
        expect(last.get_by_role("link", name="Open results")).to_have_attribute(
            "href", f"#/runs?open=default/{row['id']}"
        )
        assert not errors, errors


def test_the_other_device_is_cleared_too(browser):
    with bench(browser) as (server, page, errors):
        record_and_show(page, server)
        phone = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        try:
            open_shell(phone, server)
            phone.get_by_label("Device options").click()
            phone.get_by_label("Switch project").select_option("mic-gain-ab")
            expect(page.get_by_role("status").filter(has_text="Another device switched the project to")).to_be_visible(
                timeout=10_000
            )
            expect(results(page)).to_contain_text(NOTHING)
            expect(live_rows(page)).to_have_count(0)
        finally:
            phone.close()
        assert not errors, errors


def test_new_run_clears_the_bench(browser):
    with bench(browser) as (server, page, errors):
        record_and_show(page, server)
        this_run(page).get_by_role("button", name="New run").click()
        expect(results(page)).to_contain_text(NOTHING)
        expect(live_rows(page)).to_have_count(0)
        expect(page.get_by_role("region", name="Run", exact=True).get_by_role("button", name="Start")).to_be_enabled()
        expect(this_run(page)).to_have_count(0)
        assert not errors, errors


def test_the_top_band_does_not_describe_a_stopped_run(browser):
    with bench(browser) as (server, page, errors):
        server.start_run("Band check")
        band = page.get_by_role("region", name="Recording status")
        expect(band.get_by_text("Band check")).to_be_visible(timeout=10_000)
        server.stop_run()
        expect(band.get_by_role("status")).to_have_text("IDLE")
        expect(band.get_by_text("STOPPED")).to_have_count(0)
        expect(band.get_by_text("Band check")).to_have_count(0)
        expect(band.get_by_role("button", name="Re-analyse")).to_have_count(0)
        expect(band.get_by_role("button", name="New run")).to_have_count(0)
        expect(this_run(page)).to_contain_text("Band check")
        assert not errors, errors


def test_a_foreign_run_is_framed_and_a_own_run_is_not(browser):
    with bench(browser) as (server, page, errors):
        row = server.record_run(3, "Default run")
        server.api("POST", "/api/projects/current", {"id": "mic-gain-ab"})
        expect(chip(page)).to_contain_text("Mic gain A/B")
        page.evaluate(f"location.hash = '#/runs?open=default/{row['id']}'")
        header = this_run(page)
        expect(header).to_have_class(re.compile(r"\bforeign\b"))
        expect(header).to_contain_text("Viewing a run from another project")
        expect(header).to_contain_text("Default project")
        switch = header.get_by_role("button", name="Switch to Default project")
        expect(switch).to_have_class(re.compile(r"\bprimary\b"))
        switch.click()
        expect(chip(page)).to_contain_text("Default project")
        expect(this_run(page)).not_to_have_class(re.compile(r"\bforeign\b"))
        expect(this_run(page)).to_contain_text("Viewing run")
        assert not errors, errors


def test_the_nameplate_for_each_run_kind(browser):
    with bench(browser) as (server, page, errors):
        server.start_run("")
        expect(page.get_by_text("REC", exact=True)).to_be_visible(timeout=10_000)
        server.stop_run()
        expect(this_run(page)).to_contain_text(
            re.compile(r"Default project\s*›\s*Free run · \d\d:\d\d"), timeout=10_000
        )

        server.api("POST", "/api/projects/current", {"id": "mic-gain-ab"})
        server.api("POST", "/api/runs", {"timeline": "ab", "label": "Take 1"})
        expect(page.get_by_role("region", name="Run steps")).to_be_visible(timeout=10_000)
        server.api("POST", "/api/runs/current/abort", {"reason": "test"})
        expect(this_run(page)).to_contain_text(
            re.compile(r"Mic gain A/B\s*›\s*Mic gain A/B: two key-ups\s*›\s*Take 1"), timeout=10_000
        )
        assert not errors, errors


def test_newer_results_band_on_the_bench_and_in_runs(browser):
    with bench(browser) as (server, page, errors):
        row = record_and_show(page, server)
        for rev, title in [(2, "Results updated"), (3, "Newer results")]:
            if rev == 3:
                page.evaluate(f"location.hash = '#/runs?open=default/{row['id']}'")
                expect(this_run(page).get_by_role("link", name="All runs")).to_be_visible()
            heading = results(page).locator(".results-head")
            expect(heading).to_contain_text(f"Rev {rev - 1}")
            this_run(page).get_by_role("button", name="Re-analyse", exact=True).click()
            band = page.get_by_role("status").filter(has_text=f"{title} (rev {rev})")
            expect(band).to_contain_text("The figures on screen are from the older analysis.", timeout=40_000)
            show = band.get_by_role("button", name="Show", exact=True)
            for width in (375, 1440):
                page.set_viewport_size({"width": width, "height": 844})
                if width == 375 and rev == 2:
                    page.evaluate("location.hash = '#/results'")
                for theme in ("dark", "light"):
                    page.emulate_media(color_scheme=theme)
                    expect(show).to_be_visible()
                    expect(heading).to_contain_text(f"Rev {rev - 1}")
                    assert show.bounding_box()["height"] >= 44
                    assert band.evaluate("""el => {
                        const parent = el.parentElement;
                        const css = getComputedStyle(parent);
                        const available = parent.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight);
                        return Math.abs(el.offsetWidth - available) <= 1 && el.scrollWidth <= el.clientWidth
                          && document.documentElement.scrollWidth <= innerWidth;
                    }""")
            show.click()
            expect(heading).to_contain_text(f"Rev {rev}", timeout=15_000)
            expect(band).to_be_hidden()
        assert not errors, errors
