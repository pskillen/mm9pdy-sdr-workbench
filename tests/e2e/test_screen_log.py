"""A `screen-log` field in the step card: the text box renders like the other fields, takes a multi-line log and submits."""

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, screen_log_project, start_screen_log_timeline, start_server, watch_errors

pytestmark = pytest.mark.e2e


@pytest.fixture
def screen_server(tmp_path):
    with start_server(projects=(screen_log_project(tmp_path),)) as demo:
        yield demo


def test_the_screen_log_textarea_matches_the_other_fields_and_submits_a_multi_line_log(browser, screen_server):
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(page)
        open_shell(page, screen_server)
        card = start_screen_log_timeline(page, screen_server)
        box = card.get_by_label("dpmr log")
        assert box.evaluate("(n) => n.tagName") == "TEXTAREA"
        style = box.evaluate("(n) => { const s = getComputedStyle(n); return [s.fontSize, s.borderRadius]; }")
        assert style == ["16px", "6px"]  # a phone does not zoom in on a 16 px field; the corners match the inputs
        box.fill("1 P2 S0 done 15/\n2 rx 15 ref 8 ok  \n3 > 20 30")
        card.get_by_role("button", name="Submit", exact=True).click()
        expect(card.get_by_label("dpmr log")).to_have_count(0, timeout=10_000)
        assert not errors, errors
    finally:
        page.close()
