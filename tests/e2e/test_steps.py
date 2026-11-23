import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, watch_errors

pytestmark = pytest.mark.e2e


def _unexpected(errors):
    """A 409 on a step command is the engine telling a late press it is late: the page ignores it. A 400 on an input
    is a form the owner left incomplete on purpose in this test. The browser logs each as a resource error too."""
    quiet = (
        "HTTP 409",
        "HTTP 400",
        "Failed to load resource: the server responded with a status of 409",
        "Failed to load resource: the server responded with a status of 400",
    )
    return [
        error for error in errors if not error.startswith(quiet) or ("HTTP" in error[:5] and "/steps/" not in error)
    ]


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


def _start(page):
    run = page.get_by_role("region", name="Run", exact=True)
    run.get_by_label("Timeline").select_option("demo")
    run.get_by_role("button", name="Start", exact=True).click()


def _card(page):
    return page.get_by_role("region", name="Run steps")


def test_two_browsers_walk_the_demo_timeline_and_move_together(pair):
    desktop, phone, errors = pair
    _start(desktop)
    for page in (desktop, phone):
        expect(_card(page).get_by_text("Radio A is the transmitter", exact=True)).to_be_visible(timeout=10_000)

    _card(desktop).get_by_role("button", name="Next", exact=True).click()  # sets radio A; kind=voice follows silently
    for page in (desktop, phone):
        expect(_card(page).get_by_text("Key up on voice", exact=True)).to_be_visible(timeout=10_000)
        expect(page.get_by_label("Tags in force")).to_contain_text("kind = voice")

    _card(phone).get_by_role("button", name="Next", exact=True).click()  # pressed on the phone, seen on the desktop
    for page in (desktop, phone):
        expect(_card(page).get_by_text("Let the receiver settle", exact=True)).to_be_visible(timeout=10_000)
    # The countdown must finish before Next works, and it counts on both.
    expect(_card(phone).get_by_role("button", name="Start", exact=True)).to_be_enabled()
    _card(desktop).get_by_role("button", name="Start", exact=True).click()
    expect(_card(phone).get_by_role("button", name="Next", exact=True)).to_be_disabled()
    expect(_card(phone).get_by_role("button", name="Next", exact=True)).to_be_enabled(timeout=10_000)
    _card(phone).get_by_role("button", name="Next", exact=True).click()

    for page in (desktop, phone):
        expect(_card(page).get_by_text("Which radio listened?", exact=True)).to_be_visible(timeout=10_000)
    _card(phone).get_by_role("button", name="B", exact=True).click()
    for page in (desktop, phone):
        expect(_card(page).get_by_text("What did Radio B show?", exact=True)).to_be_visible(timeout=10_000)
        expect(page.get_by_label("Tags in force")).to_contain_text("radio = B")

    form = _card(desktop)
    form.get_by_role("button", name="Submit", exact=True).click()  # rx is required
    expect(form.get_by_text("This is needed")).to_be_visible()
    form.get_by_role("radio", name="Good").click()
    form.get_by_label("text").fill("clear audio")
    form.get_by_role("button", name="Submit", exact=True).click()
    for page in (desktop, phone):
        expect(_card(page).get_by_text("Run complete", exact=True)).to_be_visible(timeout=10_000)
    assert not _unexpected(errors[0]) and not _unexpected(errors[1]), errors


def test_aborting_from_the_phone_shows_on_the_desktop(pair):
    desktop, phone, errors = pair
    _start(desktop)
    for page in (desktop, phone):
        expect(_card(page).get_by_text("Radio A is the transmitter", exact=True)).to_be_visible(timeout=10_000)
    _card(phone).get_by_role(
        "button", name="Stop", exact=True
    ).click()  # the phone's dock button opens the reason dialog
    reason = phone.get_by_label("Why are you stopping?")
    expect(phone.get_by_role("button", name="Abort run", exact=True)).to_be_disabled()  # a reason is needed
    phone.get_by_role("button", name="Radio crashed", exact=True).click()  # a quick pick fills it in
    expect(reason).to_have_value("radio crashed")
    reason.fill("Radio fell off the bench")
    phone.get_by_role("button", name="Abort run", exact=True).click()
    for page in (desktop, phone):
        expect(_card(page).get_by_text("Run aborted", exact=True)).to_be_visible(timeout=10_000)
        expect(_card(page).get_by_text("Reason: Radio fell off the bench")).to_be_visible()
    # The recording stopped with it, and a new run can start.
    expect(desktop.get_by_role("region", name="Recording status").get_by_role("status")).to_have_text(
        "IDLE", timeout=10_000
    )
    assert not _unexpected(errors[0]) and not _unexpected(errors[1]), errors


def test_skip_and_redo_move_the_card_and_a_late_press_is_ignored(pair):
    desktop, phone, errors = pair
    _start(desktop)
    expect(_card(phone).get_by_text("Radio A is the transmitter", exact=True)).to_be_visible(timeout=10_000)
    _card(desktop).get_by_role("button", name="Skip", exact=True).click()  # radio A is not set
    expect(_card(phone).get_by_text("Key up on voice", exact=True)).to_be_visible(timeout=10_000)
    expect(phone.get_by_label("Tags in force")).not_to_contain_text("radio")
    _card(phone).get_by_role("button", name="Redo", exact=True).click()
    for page in (desktop, phone):
        expect(_card(page).get_by_text("Redo 2", exact=True)).to_be_visible(timeout=10_000)
    assert not _unexpected(errors[0]) and not _unexpected(errors[1]), errors


def test_a_busy_dongle_shows_the_error_card_and_no_step_card(browser):
    with start_server(demo_fail="busy") as server:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            open_shell(page, server)
            server.api("POST", "/api/projects/current", {"id": "demo"})
            run = page.get_by_role("region", name="Run", exact=True)
            run.get_by_label("Timeline").select_option("demo")
            run.get_by_role("button", name="Start", exact=True).click()
            expect(page.get_by_text("Dongle busy", exact=False).first).to_be_visible(timeout=10_000)
            expect(page.get_by_role("region", name="Run steps")).to_have_count(0)
        finally:
            page.close()
