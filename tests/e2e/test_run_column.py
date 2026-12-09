import pytest
from playwright.sync_api import expect

from scripts.demo_shot import assert_above_fold, open_shell, start_timeline, watch_errors

pytestmark = pytest.mark.e2e

QUIET = ("HTTP 409", "HTTP 400", "Failed to load resource: the server responded with a status of 4")


def _unexpected(errors):
    """A 409 on a step command is the engine telling a late press it is late, and a 400 is a form left incomplete on
    purpose: the page ignores or shows both, and the browser logs each as a resource error too."""
    return [error for error in errors if not error.startswith(QUIET)]


@pytest.fixture
def desktop(browser, server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        server.api("POST", "/api/projects/current", {"id": "demo"})
        open_shell(page, server)
        yield page, errors
    finally:
        page.close()


@pytest.fixture
def phone(browser, server):
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(page)
        server.api("POST", "/api/projects/current", {"id": "demo"})
        open_shell(page, server)
        yield page, errors
    finally:
        page.close()


def _start(page):
    start_timeline(page, "demo")
    card = page.get_by_role("region", name="Run steps")
    expect(card.get_by_text("Radio A is the transmitter", exact=True)).to_be_visible(timeout=10_000)
    return card


def _button(card, name):
    return card.get_by_role("button", name=name, exact=True)


def _at(card, text):
    expect(card.get_by_text(text, exact=True)).to_be_visible(timeout=10_000)


def _to_timer(card):
    _button(card, "Next").click()
    _at(card, "Key up on voice")
    _button(card, "Next").click()
    _at(card, "Let the receiver settle")


def _to_input(page, card):
    _to_timer(card)
    _button(card, "Start").click()
    expect(_button(card, "Next")).to_be_enabled(timeout=10_000)
    _button(card, "Next").click()
    _at(card, "Which radio listened?")
    _button(card, "B").click()
    _at(card, "What did Radio B show?")


def test_every_block_type_has_its_buttons_and_up_next_above_the_fold(desktop):
    page, errors = desktop
    card = _start(page)
    assert_above_fold(page)  # set-tags (Next)
    _button(card, "Next").click()
    _at(card, "Key up on voice")
    expect(card.get_by_text("heard", exact=False)).to_be_visible(timeout=10_000)
    assert_above_fold(page)  # prompt with the key-up tick
    _button(card, "Next").click()
    _at(card, "Let the receiver settle")
    assert_above_fold(page)  # timer, before Start
    _button(card, "Start").click()
    assert_above_fold(page)  # timer, counting
    expect(_button(card, "Next")).to_be_enabled(timeout=10_000)
    _button(card, "Next").click()
    _at(card, "Which radio listened?")
    assert_above_fold(page)  # set-tags choose
    _button(card, "B").click()
    _at(card, "What did Radio B show?")
    assert_above_fold(page)  # input
    assert page.locator(".up-next").is_visible() and page.get_by_role("region", name="Live").is_visible()
    assert not _unexpected(errors), errors


def _key(page, card, key, button):
    """Press a shortcut once the card can take it. The card ignores keys while its previous command is in flight (its
    buttons are disabled then), and the new step's text shows a moment before that command's answer arrives, so the
    step being visible is not enough: wait for the button the key stands for to be enabled. The card clears
    data-keys-ready while the new step's keys are unbound and sets it in the effect that registers them."""
    expect(_button(card, button)).to_be_enabled(timeout=10_000)
    expect(card.locator(".rstep-body")).to_have_attribute("data-keys-ready", "")
    page.keyboard.press(key)


def test_keys_are_unmarked_until_the_step_registers_them(desktop):
    page, errors = desktop
    expect(page.locator(".rstep-body[data-keys-ready]")).to_have_count(0)
    card = _start(page)
    expect(card.locator(".rstep-body")).to_have_attribute("data-keys-ready", "")
    # Across a step change the mark must drop before the next step's keys bind and come back once they have, or
    # _key would press into the gap. Record, per mutation batch, whether any step body is marked.
    card.evaluate(
        """(card) => {
            window.__keysReady = [];
            new MutationObserver(() => window.__keysReady.push(!!card.querySelector(".rstep-body[data-keys-ready]")))
                .observe(card, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-keys-ready"] });
        }"""
    )
    _button(card, "Next").click()
    _at(card, "Key up on voice")
    expect(card.locator(".rstep-body")).to_have_attribute("data-keys-ready", "")
    seen = page.evaluate("window.__keysReady")
    assert False in seen, seen
    assert seen[-1] is True and seen.index(False) < len(seen) - 1, seen
    assert not _unexpected(errors), errors


def test_enter_s_and_r_press_the_card_and_typing_in_a_field_is_left_alone(desktop):
    page, errors = desktop
    card = _start(page)
    _key(page, card, "Enter", "Next")  # Next on the set-tags step
    _at(card, "Key up on voice")
    _key(page, card, "r", "Next")  # Redo
    expect(card.get_by_text("Redo 2", exact=True)).to_be_visible(timeout=10_000)
    _key(page, card, "s", "Next")  # Skip: the timer is next
    _at(card, "Let the receiver settle")
    _key(page, card, "Enter", "Start")  # Start
    expect(_button(card, "Next")).to_be_disabled()
    page.keyboard.press("Enter")  # Next is not allowed until 0: nothing happens
    _at(card, "Let the receiver settle")
    expect(_button(card, "Next")).to_be_enabled(timeout=10_000)
    page.keyboard.press("Enter")
    _at(card, "Which radio listened?")
    _key(page, card, "b", "B")  # the choice's own letter answers it
    _at(card, "What did Radio B show?")
    note = card.get_by_label("text")
    note.click()
    page.keyboard.type("rs")  # letters typed into a field are not shortcuts
    expect(note).to_have_value("rs")
    _at(card, "What did Radio B show?")
    assert not _unexpected(errors), errors


def test_input_errors_show_inline_and_the_picker_binds_another_key_up(desktop):
    page, errors = desktop
    card = _start(page)
    _to_input(page, card)
    _button(card, "Submit").click()  # the choice is required
    field = card.locator(".rstep-field").filter(has_text="rx")
    expect(field.get_by_text("This is needed")).to_be_visible()
    rows = page.locator(".keyup-strip tbody tr")
    expect(rows).not_to_have_count(0)
    expect(card.get_by_text("For key-up", exact=False)).to_be_visible()
    # Several key-ups have been heard: pick the first instead of the latest one.
    card.get_by_role("button", name="Change key-up…").click()
    card.get_by_label("Key-up", exact=True).select_option("1")  # the first key-up, not the latest
    typing = page.locator(".keyup-strip tr.typing")
    expect(typing).to_have_count(1)
    expect(typing).to_have_attribute("data-live-id", "1")  # the first key-up now says "typing now", not the latest
    bound = "1"
    card.get_by_role("radio", name="Good").click()
    _button(card, "Submit").click()
    _at(card, "Run complete")
    expect(page.locator(f'.keyup-strip tr[data-live-id="{bound}"] .keyup-typed')).to_have_text("Good", timeout=10_000)
    assert not _unexpected(errors), errors


def test_the_phone_docks_stop_and_next_and_the_card_reaches_up_next(phone):
    page, errors = phone
    card = _start(page)
    dock = page.locator(".rstep-dock")
    expect(dock).to_be_visible()
    box = dock.bounding_box()
    tabs = page.locator(".phone-tabs").bounding_box()
    assert box["y"] + box["height"] <= tabs["y"] + 1, "the dock sits above the tab bar"
    _button(card, "Next").click()  # the dock's primary button, inside the card's region
    _at(card, "Key up on voice")
    expect(_button(card, "Skip")).to_be_visible()  # Skip and Redo stay on the card
    _button(card, "Next").click()
    _at(card, "Let the receiver settle")
    expect(_button(card, "Start")).to_be_enabled()
    expect(_button(card, "Next")).to_have_count(0)  # the dock shows Start until the timer runs
    # The last up-next row can be scrolled clear of the dock.
    page.evaluate("document.querySelector('.up-next li:last-child').scrollIntoView({block: 'center'})")
    last = page.locator(".up-next li").last.bounding_box()
    assert last["y"] + last["height"] <= dock.bounding_box()["y"] + 1
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    assert not _unexpected(errors), errors


def test_enter_after_clicking_a_choice_sends_the_form(desktop):
    page, errors = desktop
    card = _start(page)
    _to_input(page, card)
    card.get_by_role("radio", name="Good").click()  # focus stays on the button
    page.keyboard.press("Enter")  # means "send", not "choose again"
    _at(card, "Run complete")
    assert not _unexpected(errors), errors


def test_a_refusal_is_shown_but_a_late_press_stays_quiet(desktop):
    page, errors = desktop
    card = _start(page)
    answers = iter(
        [
            {"error": "Wait for the timer to finish"},
            {"error": "That step is not active", "stale": True},
        ]
    )

    page.route("**/steps/*/next", lambda route: route.fulfill(status=409, json=next(answers)))
    _button(card, "Next").click()
    expect(card.get_by_text("Wait for the timer to finish")).to_be_visible()
    _button(card, "Next").click()  # the second is a late press: nothing is shown, and the old message clears
    expect(card.get_by_text("That step is not active")).to_have_count(0)
    expect(card.get_by_text("Wait for the timer to finish")).to_have_count(0)
    assert not _unexpected(errors), errors


@pytest.mark.parametrize("skew_ms", [8000, -8000])
def test_the_countdown_follows_the_server_clock_not_the_browsers(browser, server, skew_ms):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        page.add_init_script(f"const real = Date.now; Date.now = () => real() + ({skew_ms});")
        server.api("POST", "/api/projects/current", {"id": "demo"})
        open_shell(page, server)
        card = _start(page)
        _to_timer(card)
        _button(card, "Start").click()
        clock = card.get_by_label("Seconds left")
        expect(clock).to_be_visible()
        page.wait_for_timeout(1200)
        assert clock.inner_text() in ("00:04", "00:03"), clock.inner_text()  # a 5 s timer, 1 to 2 s in
        expect(_button(card, "Next")).to_be_disabled()
        expect(_button(card, "Next")).to_be_enabled(timeout=10_000)
        assert not _unexpected(errors), errors
    finally:
        page.close()
