import re
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, results_action_run, watch_errors

pytestmark = pytest.mark.e2e


@pytest.fixture
def page(browser, server):
    desktop = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(desktop)
        open_shell(desktop, server)
        yield desktop
        assert not errors, errors
    finally:
        desktop.close()


def test_the_card_shows_the_tools_checks_values_plot_and_files_and_has_no_rerun(page, server):
    cards = results_action_run(page, server, "A")
    card = cards.locator('[data-analyser="demo_chain"]')
    expect(card.locator(".badge-action")).to_have_text("action")
    expect(card).to_contain_text("v0.2.0")
    expect(card.get_by_label("Command that ran")).to_contain_text("fake_results.py")
    expect(card.locator('[data-exit="0"]')).to_have_text("exit 0")
    checks = card.get_by_label("Checks made by the tool")
    expect(checks.locator("li")).to_have_count(3)
    expect(checks.locator('[data-check="delay"] .verdict-warn')).to_have_text("warn")
    expect(checks.locator('[data-check="corner"] .verdict-pass')).to_have_text("pass")
    expect(card.locator('[data-series="H(f)"] canvas')).to_be_visible()
    expect(card.get_by_role("button", name="Re-run")).to_have_count(0)
    # The run's own verdict lists the tool's votes under its source.
    verdict = page.get_by_label("Run verdict", exact=True)
    expect(verdict.get_by_label("Run votes")).to_contain_text("demo_chain (action, step chain)")
    expect(verdict).to_have_attribute("data-verdict", "warn")


def test_the_pictures_and_downloads_are_served_from_inside_the_run_only(page, server):
    cards = results_action_run(page, server, "A")
    card = cards.locator('[data-analyser="demo_chain"]')
    picture = card.get_by_alt_text("demo_chain/response.png")
    expect(picture).to_be_visible()
    assert picture.evaluate("node => node.complete && node.naturalWidth === 320")
    link = card.get_by_role("link", name="demo_chain/response.csv")
    href = link.get_attribute("href")
    assert re.fullmatch(r"api/runs/demo/[^/]+/files\?rev=\d+&path=demo_chain%2Fresponse\.csv", href), href
    got = page.request.get(f"{server.base_url}/" + href)
    assert got.status == 200 and got.text().startswith("hz,db\n")
    assert got.headers["content-type"] == "application/octet-stream"
    base = f"{server.base_url}/" + href.split("?")[0]
    rev = parse_qs(urlsplit(href).query)["rev"][0]
    for path in ("run.json", "iq.u8", "../../../etc/hostname", "demo_chain/../run.json", "results/demo_chain.json"):
        refused = page.request.get(base, params={"rev": rev, "path": path})
        assert refused.status == 404, path


def test_an_action_that_wrote_no_file_gets_an_error_card_with_its_last_output_lines(page, server):
    cards = results_action_run(page, server, "B")
    card = cards.locator('[data-analyser="demo_chain"]')
    expect(card).to_have_attribute("data-status", "error")
    expect(card.get_by_role("alert")).to_contain_text("wrote no results file at results/demo_chain.json")
    tail = card.get_by_text("Last 2 lines of its output")
    expect(tail).to_be_visible()
    expect(card.locator(".acard-tail")).to_contain_text("radio B has no pull to read")
    expect(card.get_by_label("Command that ran")).to_contain_text("fake_results.py")
    expect(card.locator('[data-exit="0"]')).to_be_visible()
    expect(card.get_by_role("button", name="Re-run")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
