import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, watch_errors
from tests.conftest import FIXTURES

pytestmark = pytest.mark.e2e


@pytest.fixture
def fixture_server():
    with start_server(demo_iq=FIXTURES / "uv5r-131941.u8") as server:
        yield server


def open_runs(page):
    page.get_by_role("navigation", name="Views").get_by_role("link", name="Runs", exact=True).click()
    return page.get_by_role("region", name="Runs", exact=True)


def clear_all(runs):
    """Clear all…, from the bar's menu (the Default project is the one selected, so the scope is this project)."""
    runs.get_by_label("More for the list").click()
    runs.get_by_role("button", name="Clear this project's runs…").click()


def test_label_edit_persists_and_search_finds_notes(browser, fixture_server):
    voice = fixture_server.record_run(5, "Quiet voice")
    fixture_server.record_run(3, "Second pass")
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        runs = open_runs(page)
        rows = runs.locator("tr[data-run]")
        expect(rows).to_have_count(2)
        expect(rows.first).to_contain_text("Second pass")  # newest first
        expect(runs.locator(".gauge-text")).to_contain_text("used of the 10.0 GB cap")

        # Rename from the row's menu: type, Enter. It survives a reload and is in run.json on disk.
        row = runs.locator(f'tr[data-run="default/{voice["id"]}"]')
        row.get_by_label("More for Quiet voice").click()
        row.get_by_role("button", name="Rename…").click()
        label = row.get_by_label("Label for Quiet voice")
        expect(label).to_be_visible()
        # The field is controlled by the saved label and has no input handler, so a render between typing and Enter
        # puts the old label back. Set it and press Enter in one turn.
        label.evaluate(
            """(input, text) => {
              const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
              set.call(input, text);
              input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
            }""",
            "Voice, squelch 3",
        )
        expect(row.get_by_role("link", name="Voice, squelch 3")).to_be_visible()
        page.reload()
        runs = open_runs(page)
        expect(runs.get_by_role("link", name="Voice, squelch 3")).to_be_visible()

        # Notes live in a row that opens under the run, and the search covers them.
        row = runs.locator(f'tr[data-run="default/{voice["id"]}"]')
        row.get_by_label("More for Voice, squelch 3").click()
        row.get_by_role("button", name="Notes and files").click()
        notes = runs.get_by_label("Notes")
        notes.fill("UV-5R Mini, antenna on, speaking quietly")
        runs.get_by_role("button", name="Save notes").click()
        expect(runs.get_by_role("status").filter(has_text="Saved")).to_be_visible()
        # The box waits a moment, then asks the server. The count below is the answer to that search.
        with page.expect_response(lambda response: "q=antenna" in response.url and response.ok):
            runs.get_by_label("Search runs").fill("antenna")
        shown = runs.locator("tr[data-run]")
        expect(shown).to_have_count(1)
        expect(shown.first).to_contain_text("Voice, squelch 3")
        runs.get_by_label("Search runs").fill("no such thing")
        expect(runs.get_by_text("No run matches that search.")).to_be_visible()
        assert fixture_server.runs()[1]["notes"] == "UV-5R Mini, antenna on, speaking quietly"
        assert not errors, errors
    finally:
        page.close()


def test_open_a_past_run_shows_its_results_and_the_inspector(browser, fixture_server):
    voice = fixture_server.record_run(5, "Quiet voice")
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        runs = open_runs(page)
        row = runs.locator(f'tr[data-run="default/{voice["id"]}"]')
        expect(row).to_contain_text("rev 1")
        row.get_by_role("link", name="Quiet voice").click()
        expect(page.get_by_text("not live")).to_be_visible()
        expect(page).to_have_url(f"{fixture_server.base_url}/#/runs?open=default/{voice['id']}")
        results = page.get_by_role("region", name="Results", exact=True)
        rows = results.locator("tbody tr")
        expect(rows).to_have_count(1)
        rows.first.click()
        inspector = page.get_by_role("region", name="Inspector", exact=True)
        expect(inspector.locator(".lanes")).to_be_visible(timeout=10_000)
        expect(inspector.locator(".inspector")).to_have_attribute("data-keyup", "1")
        page.get_by_role("button", name="Run details").click()
        drawer = page.get_by_role("dialog", name="Run details")
        expect(drawer).to_contain_text("Sample rate")
        expect(drawer).to_contain_text(voice["id"])
        drawer.get_by_label("Run name").fill("M17 check")
        drawer.get_by_label("Notes").fill("Bench test")
        drawer.get_by_role("button", name="Save details").click()
        expect(drawer).to_have_count(0)
        expect(page.locator(".run-name")).to_contain_text("M17 check")
        expect(inspector.locator(".inspector")).to_have_attribute("data-keyup", "1")
        expect(inspector.locator(".inspector")).to_have_attribute("data-rev", "1")
        # The same address reopens the run, and "All runs" goes back to the list.
        page.reload()
        expect(page.get_by_role("region", name="Results", exact=True).locator("tbody tr")).to_have_count(1)
        page.get_by_role("link", name="All runs").click()
        expect(page.get_by_role("region", name="Runs", exact=True)).to_be_visible()
        assert not errors, errors
    finally:
        page.close()


def test_re_analyse_shows_progress_and_a_new_revision(browser, fixture_server):
    voice = fixture_server.record_run(5, "Quiet voice")
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        runs = open_runs(page)
        row = runs.locator(f'tr[data-run="default/{voice["id"]}"]')
        expect(row).to_contain_text("rev 1")
        row.get_by_role("button", name="Re-analyse").click()
        expect(row).to_contain_text("rev 2", timeout=30_000)
        assert fixture_server.runs()[0]["current_rev"] == 2
        assert not errors, errors
    finally:
        page.close()


def test_delete_asks_first_and_the_row_goes_in_a_second_browser_too(browser, fixture_server):
    keep = fixture_server.record_run(3, "Keep me")
    doomed = fixture_server.record_run(3, "Delete me")
    first = browser.new_context(viewport={"width": 1440, "height": 900})
    second = browser.new_context(viewport={"width": 1440, "height": 900})
    page, other = first.new_page(), second.new_page()
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        open_shell(other, fixture_server)
        runs, there = open_runs(page), open_runs(other)
        expect(runs.locator("tr[data-run]")).to_have_count(2)
        expect(there.locator("tr[data-run]")).to_have_count(2)

        row = runs.locator(f'tr[data-run="default/{doomed["id"]}"]')
        row.get_by_label("More for Delete me").click()
        row.get_by_role("button", name="Delete…").click()
        dialog = page.get_by_role("dialog")
        expect(dialog).to_contain_text("Delete me")
        expect(dialog).to_contain_text("cannot be undone")
        dialog.get_by_role("button", name="Cancel").click()
        expect(dialog).to_be_hidden()
        assert len(fixture_server.runs()) == 2  # nothing happened without the confirmation

        row.get_by_label("More for Delete me").click()
        row.get_by_role("button", name="Delete…").click()
        dialog.get_by_role("button", name="Delete run").click()
        expect(runs.locator("tr[data-run]")).to_have_count(1)
        expect(there.locator("tr[data-run]")).to_have_count(1)  # the other browser heard the library notice
        expect(there.locator(f'tr[data-run="default/{keep["id"]}"]')).to_be_visible()
        assert [row["id"] for row in fixture_server.runs()] == [keep["id"]]
        assert not errors, errors
    finally:
        first.close()
        second.close()


def test_clear_all_needs_the_typed_phrase(browser, fixture_server):
    fixture_server.record_run(3, "One")
    fixture_server.record_run(3, "Two")
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        runs = open_runs(page)
        expect(runs.locator("tr[data-run]")).to_have_count(2)
        clear_all(runs)
        dialog = page.get_by_role("dialog")
        go = dialog.get_by_role("button", name="Delete everything")
        expect(go).to_be_disabled()
        dialog.get_by_label("Type delete all to confirm").fill("delete")
        expect(go).to_be_disabled()
        dialog.get_by_label("Type delete all to confirm").fill("delete all")
        expect(go).to_be_enabled()
        go.click()
        expect(runs.get_by_text("No runs in Default project yet.")).to_be_visible()
        assert fixture_server.runs() == []
        assert not errors, errors
    finally:
        page.close()


def test_phone_shows_cards_with_the_same_actions(browser, fixture_server):
    fixture_server.record_run(3, "Phone run")
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        runs = open_runs(page)
        card = runs.locator("article.run-card")
        expect(card).to_have_count(1)
        expect(card).to_contain_text("Phone run")
        for name in ("Open", "Re-analyse", "Notes and files"):
            expect(card.get_by_role("button", name=name, exact=True)).to_be_visible()
        expect(card.get_by_role("link", name="Phone run")).to_be_visible()
        expect(card.get_by_role("button", name="Delete…")).to_be_hidden()
        card.get_by_label("More for Phone run").click()
        for name in ("Rename…", "Copy reference", "Delete…"):
            expect(card.get_by_role("button", name=name)).to_be_visible()
        for button in (card.get_by_role("button", name="Open", exact=True), card.get_by_label("More for Phone run")):
            assert button.bounding_box()["height"] >= 44
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert not errors, errors
    finally:
        page.close()


def test_clear_all_says_it_clears_every_run_even_with_a_search_showing(browser, fixture_server):
    fixture_server.record_run(3, "One")
    fixture_server.record_run(3, "Two")
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        runs = open_runs(page)
        runs.get_by_label("Search runs").fill("One")
        expect(runs.locator("tr[data-run]")).to_have_count(1)
        clear_all(runs)
        dialog = page.get_by_role("dialog")
        expect(dialog).to_contain_text("2 in all")
        expect(dialog).not_to_contain_text("listed")
        dialog.get_by_label("Type delete all to confirm").fill("delete all")
        dialog.get_by_role("button", name="Delete everything").click()
        expect(runs.get_by_text("No run matches that search.")).to_be_visible()
        assert fixture_server.runs() == []  # what the dialog said is what happened
        assert not errors, errors
    finally:
        page.close()
