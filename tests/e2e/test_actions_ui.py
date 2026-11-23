import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, watch_errors

DM32 = Path(__file__).resolve().parents[1] / "fixtures" / "projects" / "dm32-m17-rx"

pytestmark = pytest.mark.e2e


@pytest.fixture
def pair(browser, server):
    """The desktop and a phone, both paired to the same server and showing the Bench."""
    desktop = browser.new_page(viewport={"width": 1440, "height": 900})
    phone = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        errors = [watch_errors(desktop), watch_errors(phone)]
        server.api("POST", "/api/projects/current", {"id": "demo"})
        open_shell(desktop, server)
        open_shell(phone, server)
        yield desktop, phone, errors
    finally:
        desktop.close()
        phone.close()


def _card(page):
    return page.get_by_role("region", name="Run steps")


def _start(pair_pages, radio):
    desktop, phone = pair_pages
    run = desktop.get_by_role("region", name="Run", exact=True)
    run.get_by_label("Timeline").select_option("demo-actions")
    run.get_by_role("button", name="Start", exact=True).click()
    for page in (desktop, phone):
        expect(_card(page).get_by_text("Which radio is on the bench?", exact=True)).to_be_visible(timeout=10_000)
    _card(desktop).get_by_role("button", name=radio, exact=True).click()


def _seconds(text):
    minutes, rest = text.split(":")
    return int(minutes) * 60 + float(rest)


def test_the_send_shows_its_argv_before_go_then_streams_runs_a_clock_and_ticks_at_the_cue(pair):
    desktop, phone, errors = pair
    _start((desktop, phone), "A")  # radio A: the check passes by itself
    for page in (desktop, phone):
        card = _card(page)
        expect(card.get_by_text("Ready to start the pretend send?")).to_be_visible(timeout=10_000)
        expect(card.get_by_label("Command that will run")).to_contain_text("fake_send.py --overs 3")
        expect(card.get_by_role("log", name="Command output")).to_have_count(0)  # nothing ran yet
    expect(_card(desktop).get_by_role("button", name="Go", exact=True)).to_be_enabled()
    # Substituted parts are lit: the project folder inside the path.
    assert _card(desktop).locator(".act-lit").count() >= 1
    _card(desktop).get_by_role("button", name="Skip", exact=True).wait_for()

    _card(phone).get_by_role("button", name="Go", exact=True).first.click()  # pressed on the phone
    for page in (desktop, phone):
        expect(_card(page).get_by_role("log", name="Command output")).to_contain_text("over 1/3", timeout=10_000)

    card = _card(desktop)
    expect(card.get_by_role("button", name="Skip", exact=True)).to_be_disabled()
    expect(card.get_by_role("button", name="Redo", exact=True)).to_be_disabled()
    expect(card.get_by_role("button", name="Next", exact=True)).to_be_disabled()
    expect(card.get_by_text("press OK · 5 s")).to_be_visible()  # the cue tick, labelled by the step's cue_text
    first = _seconds(card.locator(".clock-number").inner_text())
    expect(card.locator(".act-callout.cue-now")).to_be_visible(timeout=10_000)  # the hint lights at the cue
    later = _seconds(card.locator(".clock-number").inner_text())
    assert later > first and 4 <= later < 12  # a running clock, and the cue has just passed

    # The command ends by itself: the run goes on to its last step and finishes.
    expect(card.get_by_text("Run complete", exact=True)).to_be_visible(timeout=30_000)
    expect(_card(phone).get_by_text("Run complete", exact=True)).to_be_visible(timeout=10_000)
    assert not [error for error in errors[0] if "/steps/" not in error]


def test_stop_action_ends_the_send_and_shows_why_and_redo_runs_it_again(pair):
    desktop, phone, _ = pair
    _start((desktop, phone), "A")
    card = _card(desktop)
    card.get_by_role("button", name="Go", exact=True).click()
    expect(card.get_by_role("log", name="Command output")).to_contain_text("over 1/3", timeout=10_000)
    expect(desktop.get_by_role("dialog")).to_have_count(0)
    card.get_by_role("button", name="Stop action…").click()  # it asks first
    dialog = desktop.get_by_role("dialog", name="Stop this command")
    dialog.get_by_role("button", name="Keep running").click()
    expect(card.get_by_role("button", name="Stop action…")).to_be_enabled()  # kept: still running
    card.get_by_role("button", name="Stop action…").click()
    dialog.get_by_role("button", name="Stop action", exact=True).click()
    expect(card.get_by_text("stopped by you")).to_be_visible(timeout=10_000)
    expect(card.locator(".act-exit")).to_contain_text("exit")  # the exit code of the stopped command
    for name in ("Redo", "Skip"):
        expect(card.get_by_role("button", name=name, exact=True)).to_be_enabled()
    expect(card.get_by_role("button", name="Stop action…")).to_have_count(0)
    expect(card.get_by_text("Redo 2")).to_have_count(0)
    card.get_by_role("button", name="Redo", exact=True).click()
    expect(card.get_by_text("Redo 2")).to_be_visible(timeout=10_000)
    expect(card.get_by_role("button", name="Go", exact=True)).to_be_enabled()  # waiting for Go again


def test_a_page_opened_late_reads_the_output_so_far_and_follows_the_rest(pair, server):
    desktop, phone, _ = pair
    _start((desktop, phone), "A")
    _card(desktop).get_by_role("button", name="Go", exact=True).click()
    expect(_card(desktop).get_by_role("log", name="Command output")).to_contain_text("frame 24 of 96", timeout=10_000)
    open_shell(phone, server)  # a reload: the phone has missed every line so far
    log = _card(phone).get_by_role("log", name="Command output")
    expect(log).to_contain_text("over 1/3", timeout=10_000)
    expect(log).to_contain_text("over 2/3", timeout=15_000)  # and then it keeps following
    _card(desktop).get_by_role("button", name="Stop action…").click()
    desktop.get_by_role("dialog", name="Stop this command").get_by_role(
        "button", name="Stop action", exact=True
    ).click()
    expect(_card(phone).get_by_text("stopped by you")).to_be_visible(timeout=10_000)


def test_a_failed_check_is_red_with_its_output_and_override_lets_the_run_go_on(pair):
    desktop, phone, _ = pair
    _start((desktop, phone), "B")  # radio B is not paired: the check exits 1
    for page in (desktop, phone):
        card = _card(page)
        expect(card.locator(".act-exit")).to_have_text("exit 1", timeout=10_000)
        expect(card.get_by_role("log", name="Check output")).to_contain_text("not paired")
    expect(_card(desktop).locator(".act-exit")).to_have_text("exit 1")
    expect(desktop.get_by_role("region", name="All steps").get_by_role("img", name="failed")).to_be_visible()

    _card(desktop).get_by_role("button", name="Override…").click()
    dialog = desktop.get_by_role("dialog", name="Override this check")
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Cancel").click()
    expect(_card(desktop).locator(".act-exit")).to_have_text("exit 1")  # cancelled: nothing changed
    _card(desktop).get_by_role("button", name="Override…").click()
    dialog = desktop.get_by_role("dialog", name="Override this check")
    expect(dialog.get_by_role("button", name="Override", exact=True)).to_be_disabled()  # a reason is needed
    dialog.get_by_label("Why are you letting it pass?").fill("radio B is paired by hand")
    dialog.get_by_role("button", name="Override", exact=True).click()

    for page in (desktop, phone):
        expect(_card(page).get_by_text("Send three overs (about 12 s)", exact=True)).to_be_visible(timeout=10_000)
    rail = desktop.get_by_role("region", name="All steps")
    rail.get_by_role("button", name=re.compile("Setup")).click()
    mark = rail.get_by_role("img", name="check overridden")
    expect(mark).to_be_visible()
    expect(mark).to_have_attribute("title", re.compile("radio B is paired by hand"))
    expect(rail.get_by_text("radio B is paired by hand")).to_be_visible()


def test_the_firmware_pin_is_shown_only_until_a_check_that_uses_it_has_passed(browser):
    with start_server(projects=(DM32,)) as server:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            server.api("POST", "/api/projects/current", {"id": "dm32-m17-rx"})
            open_shell(page, server)
            pins = page.get_by_label("Project pins")
            expect(pins).to_contain_text("7c4f06c")
            expect(pins).to_contain_text("shown only")
            run = page.get_by_role("region", name="Run", exact=True)
            run.get_by_label("Timeline").select_option("rxa")
            run.get_by_role("button", name="Start", exact=True).click()
            card = _card(page)
            card.get_by_role("button", name="A3-RF", exact=True).click()
            expect(card.locator(".act-exit")).to_have_text("exit 1", timeout=10_000)  # the reflector is not running
            expect(pins).to_contain_text("shown only")
            card.get_by_role("button", name="Override…").click()
            dialog = page.get_by_role("dialog", name="Override this check")
            dialog.get_by_label("Why are you letting it pass?").fill("no reflector on this bench")
            dialog.get_by_role("button", name="Override", exact=True).click()
            # `layout` greps the lab layout for the pinned build: it passes, and the pin says so.
            expect(card.get_by_text("On the radio: select the DIG 438.8 channel")).to_be_visible(timeout=10_000)
            expect(pins).to_contain_text("checked by layout", timeout=10_000)
            expect(pins).not_to_contain_text("shown only")
        finally:
            page.close()
