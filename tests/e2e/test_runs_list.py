"""The Runs list: it opens on the selected project, All projects is in the address, the row is the link, and what
acts on a run sits behind its ⋯ menu. Runs of two projects, on the two-key-ups test source."""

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
MIC = "mic-gain-ab"


@contextmanager
def two_projects(browser, *, width=1440, height=900, mobile=False, record=True):
    """A server with a run in Default and one in Mic gain A/B (selected), and a page on the Bench."""
    with start_server(demo_scenario=SCENARIO, projects=(MIC_GAIN,)) as server:
        rows = {}
        if record:
            rows["default"] = server.record_run(3, "Default run")
            server.api("POST", "/api/projects/current", {"id": MIC})
            rows["mic"] = server.record_run(3, "Mic run")
        else:
            server.api("POST", "/api/projects/current", {"id": MIC})
        page = browser.new_page(viewport={"width": width, "height": height}, is_mobile=mobile, has_touch=mobile)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            yield server, page, rows, errors
        finally:
            page.close()


def go_runs(page, scope=None):
    page.evaluate("hash => { location.hash = hash; }", "#/runs" + (f"?scope={scope}" if scope else ""))
    runs = page.get_by_role("region", name="Runs", exact=True)
    expect(runs).to_be_visible()
    return runs


def test_runs_opens_on_the_selected_project_and_all_is_one_click(browser):
    with two_projects(browser) as (server, page, rows, errors):
        runs = go_runs(page)
        expect(runs.locator("tr[data-run]")).to_have_count(1)
        expect(runs.locator(f'tr[data-run="{MIC}/{rows["mic"]["id"]}"]')).to_be_visible()
        expect(runs.get_by_role("link", name="Mic gain A/B 1")).to_have_attribute("aria-current", "page")
        runs.get_by_role("link", name="All projects 2").click()
        expect(page).to_have_url(f"{server.base_url}/#/runs?scope=all")
        expect(runs.locator("tr[data-run]")).to_have_count(2)
        page.reload()
        runs = page.get_by_role("region", name="Runs", exact=True)
        expect(runs.locator("tr[data-run]")).to_have_count(2)
        expect(runs.get_by_role("link", name="All projects 2")).to_have_attribute("aria-current", "page")
        assert not errors, errors


def test_clicking_the_label_does_not_rename(browser):
    with two_projects(browser) as (server, page, rows, errors):
        runs = go_runs(page)
        runs.get_by_role("link", name="Mic run").click()
        expect(page).to_have_url(f"{server.base_url}/#/runs?open={MIC}/{rows['mic']['id']}")
        expect(page.get_by_label("Label for Mic run")).to_have_count(0)
        assert not errors, errors


def test_clicking_a_row_opens_the_run(browser):
    with two_projects(browser) as (server, page, rows, errors):
        runs = go_runs(page)
        address = f"{server.base_url}/#/runs?open={MIC}/{rows['mic']['id']}"
        runs.locator("tr[data-run] td.num").first.click()
        expect(page).to_have_url(address)
        go_runs(page)
        row = page.get_by_role("region", name="Runs", exact=True).locator("tr[data-run]")
        row.focus()
        page.keyboard.press("Enter")
        expect(page).to_have_url(address)
        assert not errors, errors


def test_all_projects_rows_name_their_project(browser):
    with two_projects(browser) as (_server, page, _rows, errors):
        runs = go_runs(page, "all")
        rows = runs.locator("tr[data-run]")
        expect(rows).to_have_count(2)
        names = []
        for index in range(2):
            chips = rows.nth(index).locator(".rchip-project")
            expect(chips).to_have_count(1)
            names.append(chips.inner_text())
            expect(rows.nth(index).locator(".rchip-kind")).to_have_text("Free run")
        assert sorted(names) == ["Default project", "Mic gain A/B"]
        expect(runs.locator(".rchip-project.is-selected")).to_have_text("Mic gain A/B")
        expect(runs.locator(".rchip-project.is-other")).to_have_text("Default project")
        runs = go_runs(page)
        expect(runs.locator(".rchip-project")).to_have_count(0)
        assert not errors, errors


def test_a_guided_run_row_names_its_timeline(browser):
    with two_projects(browser, record=False) as (server, page, _rows, errors):
        page.get_by_role("region", name="Guided run", exact=True).get_by_role("button", name="Start guided run").click()
        expect(page.get_by_role("region", name="Run steps")).to_be_visible(timeout=10_000)
        time.sleep(4)
        server.api("POST", "/api/runs/current/abort", {"reason": "test"})
        deadline = time.monotonic() + 40
        row = None
        while time.monotonic() < deadline:
            row = next((r for r in server.runs() if r["id"].endswith("-ab")), None)
            if row and row["current_rev"] is not None:
                break
            time.sleep(0.3)
        assert row and row["kind"] == "timeline"
        runs = go_runs(page)
        guided = runs.locator(f'tr[data-run="{MIC}/{row["id"]}"]')
        expect(guided).to_contain_text("Mic gain A/B: two key-ups")
        expect(guided.locator(".rchip-kind")).to_contain_text("Mic gain A/B: two key-ups")
        assert not errors, errors


def test_rename_is_in_the_row_menu(browser):
    with two_projects(browser) as (server, page, rows, errors):
        runs = go_runs(page)
        row = runs.locator("tr[data-run]")
        expect(row.get_by_role("button", name="Rename…")).to_be_hidden()
        row.get_by_label("More for Mic run").click()
        expect(row.get_by_role("button", name="Rename…")).to_be_visible()
        for name in ("Notes and files", "Copy unique reference", "Delete…"):
            expect(row.get_by_role("button", name=name)).to_be_visible()
        page.keyboard.press("Escape")
        expect(row.get_by_role("button", name="Rename…")).to_be_hidden()
        row.get_by_label("More for Mic run").click()
        row.get_by_role("button", name="Rename…").click()
        row.get_by_label("Label for Mic run").fill("Louder")
        page.keyboard.press("Escape")  # backs out: nothing saved
        expect(row.get_by_role("link", name="Mic run")).to_be_visible()
        assert next(r for r in server.runs() if r["id"] == rows["mic"]["id"])["label"] == "Mic run"
        row.get_by_label("More for Mic run").click()
        row.get_by_role("button", name="Rename…").click()
        row.get_by_label("Label for Mic run").fill("Louder")
        page.keyboard.press("Enter")
        expect(row.get_by_role("link", name="Louder")).to_be_visible()
        assert next(r for r in server.runs() if r["id"] == rows["mic"]["id"])["label"] == "Louder"
        assert not errors, errors


def test_the_bar_menu_names_the_scope_of_clear_all(browser):
    with two_projects(browser) as (_server, page, _rows, errors):
        runs = go_runs(page)
        runs.get_by_label("More for the list").click()
        runs.get_by_role("button", name="Clear this project's runs…").click()
        dialog = page.get_by_role("dialog")
        expect(dialog).to_contain_text("Clear all runs of Mic gain A/B?")
        expect(dialog).to_contain_text("every run of the Mic gain A/B project")
        expect(dialog).to_contain_text("1 in all")
        dialog.get_by_role("button", name="Cancel").click()
        runs = go_runs(page, "all")
        runs.get_by_label("More for the list").click()
        runs.get_by_role("button", name="Clear all…").click()
        expect(dialog).to_contain_text("every run")
        expect(dialog).to_contain_text("2 in all")
        dialog.get_by_role("button", name="Cancel").click()
        assert not errors, errors


def test_empty_project_offers_all_projects(browser):
    with two_projects(browser, record=False) as (server, page, _rows, errors):
        server.api("POST", "/api/projects/current", {"id": "default"})
        server.record_run(3, "Default only")
        server.api("POST", "/api/projects/current", {"id": MIC})
        runs = go_runs(page)
        expect(runs.get_by_text("No runs in Mic gain A/B yet.")).to_be_visible()
        expect(runs).to_contain_text("All projects has 1.")
        runs.get_by_role("link", name="Show all projects").click()
        expect(page).to_have_url(f"{server.base_url}/#/runs?scope=all")
        expect(runs.locator("tr[data-run]")).to_have_count(1)
        assert not errors, errors


def test_compare_pickers_group_by_project(browser):
    with two_projects(browser) as (_server, page, _rows, errors):
        page.evaluate("location.hash = '#/compare'")
        picker = page.get_by_label("Run for A")
        expect(picker).to_be_visible()
        expect(picker.locator("optgroup")).to_have_count(2)
        groups = picker.locator("optgroup").evaluate_all("nodes => nodes.map(node => node.label)")
        assert groups == ["Mic gain A/B", "Default project"]  # the selected project first
        assert picker.locator("optgroup").first.locator("option").first.inner_text().startswith("Mic run")
        assert not errors, errors


def test_the_scope_survives_open_and_back(browser):
    with two_projects(browser) as (_server, page, rows, errors):
        runs = go_runs(page, "all")
        runs.locator(f'tr[data-run="default/{rows["default"]["id"]}"]').get_by_role("link", name="Default run").click()
        expect(page.get_by_role("region", name="This run", exact=True)).to_be_visible()
        page.get_by_role("link", name="All runs").click()
        expect(page).to_have_url(re.compile(r"#/runs\?scope=all$"))
        expect(page.get_by_role("region", name="Runs", exact=True).locator("tr[data-run]")).to_have_count(2)
        assert not errors, errors
