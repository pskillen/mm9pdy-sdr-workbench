"""The screen-log panel in a real browser: the aligner, Add photo, rows, Drop and Restore, the plain-text box, the gate
for a row read two ways, Submit, undo, clear, the Skip confirm, and two browsers on one server."""

import json
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import (
    assert_above_fold,
    draw_synthetic_d890_jpeg,
    open_shell,
    quiet_skip_409,
    start_demo_screens,
    start_server,
    watch_errors,
)

pytestmark = pytest.mark.e2e

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}
SKIP_409 = (quiet_skip_409,)
ROWS = ["1 P2 S0 done 15/", "2 rx 15 ref 8 ok", "3 > 20 30", "4 < 20 30 n=0C"]  # the demo reader's first shot


def watch(page, quiet=()):
    """The page's errors. `quiet` names the ones the test provokes on purpose; nothing else is hidden."""
    return [
        error
        for error in watch_errors(page)
        if not any(q(error) if callable(q) else error.startswith(q) for q in quiet)
    ]


def pick_photo(page):
    """Choose a canvas-drawn 400 x 520 photo; the aligner opens."""
    jpeg = draw_synthetic_d890_jpeg(page)
    try:
        # The browser reads the file when the page opens it, so it must stay until the aligner shows.
        page.locator('.scr-panel input[type="file"]').set_input_files(str(jpeg))
        expect(page.get_by_role("heading", name="Line up the screen")).to_be_visible(timeout=5000)
    finally:
        jpeg.unlink(missing_ok=True)


def press_add(page):
    page.get_by_role("button", name="Add", exact=True).click()
    expect(page.get_by_role("heading", name="Line up the screen")).to_have_count(0, timeout=10_000)


def add_photo(page):
    pick_photo(page)
    press_add(page)


def record_uploads(page):
    """Every photo upload the page sends, as {name: float} of its query."""
    uploads = []

    def seen(request):
        parts = urlsplit(request.url)
        if request.method == "POST" and parts.path.endswith("/shots"):
            uploads.append({key: value[0] for key, value in parse_qs(parts.query).items()})

    page.on("request", seen)
    return uploads


def with_photo_and_rows(page, server):
    """Start the demo screens step, add one photo and wait for the demo reader's four rows."""
    card = start_demo_screens(page, server)
    add_photo(page)
    expect(card.locator(".scr-shot")).to_have_count(1, timeout=25_000)
    expect(card.locator(".scr-row-input")).to_have_count(4, timeout=25_000)
    expect(card.locator(".scr-who")).not_to_contain_text("reading", timeout=20_000)
    return card


def submit_button(card):
    return card.get_by_role("button", name="Submit", exact=True)


def run_log(server):
    """The log the finished run kept, from the run's steps."""
    steps = server.api("GET", "/api/runs/current/steps")
    return next(item["values"]["log"] for item in steps["inputs"] if item.get("values", {}).get("log"))


def run_manifest(server):
    """The run's `run.json`: the only run in this server's data folder."""
    (path,) = (server.data / "runs").glob("*/*/run.json")
    return json.loads(path.read_text(encoding="utf-8"))


def tamper(page, change):
    """Rewrite the `screens` part of the server's state messages to this page while `change["on"]` is true. The
    server keeps the real draft: this only shows the page a draft the demo reader cannot make (a row read two ways,
    a read that failed), and the page's own requests go to the real server."""
    hold = {"on": True, "change": change}

    def rewrite(text):
        try:
            message = json.loads(text)
        except ValueError:
            return text
        part = (message.get("state") or {}).get("screens") if isinstance(message, dict) else None
        if hold["on"] and part and part.get("value"):
            for field in part["value"]["fields"].values():
                hold["change"](field)
            return json.dumps(message)
        return text

    def handler(ws):
        upstream = ws.connect_to_server()
        ws.on_message(lambda message: upstream.send(message))
        upstream.on_message(lambda message: ws.send(rewrite(message) if isinstance(message, str) else message))

    page.route_web_socket(lambda url: "/api/ws" in url, handler)
    return hold


def test_the_aligner_centres_the_photo_and_its_buttons_can_be_clicked(browser, server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch(page)
        open_shell(page, server)
        start_demo_screens(page, server)
        pick_photo(page)
        box = page.locator(".scr-aligner").bounding_box()
        photo = page.locator(".scr-aligner-photo").bounding_box()
        assert abs((photo["x"] + photo["width"] / 2) - (box["x"] + box["width"] / 2)) < 2, (photo, box)
        assert abs((photo["y"] + photo["height"] / 2) - (box["y"] + box["height"] / 2)) < 2, (photo, box)
        # Add and Cancel are what a mouse hits, not the card behind the dialog.
        for name in ("Add", "Cancel", "Zoom in"):
            hit = page.evaluate(
                """(name) => {
                  const button = [...document.querySelectorAll('dialog.scr-aligner-dialog button')]
                    .find((node) => (node.getAttribute('aria-label') || node.textContent.trim()) === name);
                  const rect = button.getBoundingClientRect();
                  const found = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
                  return Boolean(found && button.contains(found));
                }""",
                name,
            )
            assert hit, f"{name} is covered by something else"
        assert page.evaluate("document.querySelector('dialog.scr-aligner-dialog').matches(':modal')")
        page.keyboard.press("Escape")  # a modal: Escape cancels
        expect(page.get_by_role("heading", name="Line up the screen")).to_have_count(0)
        expect(page.locator(".scr-shot")).to_have_count(0)
        assert not errors, errors
    finally:
        page.close()


def test_the_aligner_works_on_a_phone(browser, server):
    page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
    try:
        errors = watch(page)
        open_shell(page, server)
        start_demo_screens(page, server)
        pick_photo(page)
        box = page.locator(".scr-aligner").bounding_box()
        photo = page.locator(".scr-aligner-photo").bounding_box()
        assert abs((photo["x"] + photo["width"] / 2) - (box["x"] + box["width"] / 2)) < 2, (photo, box)
        assert box["x"] >= 0 and box["x"] + box["width"] <= PHONE["width"]
        for name in ("Add", "Cancel"):
            hit = page.evaluate(
                """(name) => {
                  const button = [...document.querySelectorAll('dialog.scr-aligner-dialog button')]
                    .find((node) => node.textContent.trim() === name);
                  const rect = button.getBoundingClientRect();
                  const found = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
                  return Boolean(found && button.contains(found)) && rect.height >= 44;
                }""",
                name,
            )
            assert hit, f"{name} is covered or too small on a phone"
        assert not errors, errors
    finally:
        page.close()


def test_the_box_sent_is_the_outline_and_follows_the_zoom_buttons(browser, server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch(page)
        open_shell(page, server)
        card = start_demo_screens(page, server)
        uploads = record_uploads(page)
        add_photo(page)
        expect(card.locator(".scr-shot")).to_have_count(1, timeout=20_000)
        first = uploads[-1]
        fw, fh = float(first["fw"]), float(first["fh"])
        assert (fw, fh) == (400, 520)
        # The default view puts the outline in the middle of the photo, at the preset's aspect (160 x 128).
        assert abs(float(first["sx"]) + float(first["sw"]) / 2 - fw / 2) <= 2, first
        assert abs(float(first["sy"]) + float(first["sh"]) / 2 - fh / 2) <= 2, first
        assert abs(float(first["sw"]) / float(first["sh"]) - 160 / 128) < 0.02
        # "+" zooms in: the outline covers less of the photo, still centred.
        card.get_by_role("button", name="Undo last", exact=True).click()
        expect(card.locator(".scr-shot")).to_have_count(0, timeout=10_000)
        pick_photo(page)
        for _ in range(3):
            page.get_by_role("button", name="Zoom in").click()
        press_add(page)
        zoomed = uploads[-1]
        assert float(zoomed["sw"]) < float(first["sw"]) * 0.85 and float(zoomed["sh"]) < float(first["sh"]) * 0.85
        assert abs(float(zoomed["sx"]) + float(zoomed["sw"]) / 2 - fw / 2) <= 2, zoomed
        assert abs(float(zoomed["sy"]) + float(zoomed["sh"]) / 2 - fh / 2) <= 2, zoomed
        # Zoomed out so the box hangs over the photo: refused with the reason, nothing sent, the aligner stays open.
        count = len(uploads)
        pick_photo(page)
        page.get_by_role("button", name="Zoom out").click()
        page.get_by_role("button", name="Add", exact=True).click()
        expect(page.get_by_role("dialog").get_by_role("alert")).to_contain_text("does not fit in the photo")
        assert len(uploads) == count
        # The keyboard works on the focused photo: arrows move it, "-" and "+" zoom.
        page.locator(".scr-aligner").focus()
        before = page.locator(".scr-aligner-photo").bounding_box()
        page.keyboard.press("ArrowRight")
        after = page.locator(".scr-aligner-photo").bounding_box()
        assert abs(after["x"] - before["x"] - 8) < 1
        page.get_by_role("button", name="Cancel").click()
        expect(page.get_by_role("heading", name="Line up the screen")).to_have_count(0)
        assert not errors, errors
    finally:
        page.close()


def pointer(page, kind, pointer_id, x, y):
    page.evaluate(
        """([kind, id, x, y]) => document.querySelector('.scr-aligner').dispatchEvent(new PointerEvent(kind,
          {pointerId: id, clientX: x, clientY: y, bubbles: true, pointerType: 'touch', isPrimary: id === 1}))""",
        [kind, pointer_id, x, y],
    )


def test_two_fingers_zoom_the_photo_and_one_finger_moves_it(browser, server):
    page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
    try:
        errors = watch(page)
        open_shell(page, server)
        start_demo_screens(page, server)
        pick_photo(page)
        box = page.locator(".scr-aligner").bounding_box()
        cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        start = page.locator(".scr-aligner-photo").bounding_box()
        pointer(page, "pointerdown", 1, cx - 50, cy)
        pointer(page, "pointerdown", 2, cx + 50, cy)
        pointer(page, "pointermove", 1, cx - 75, cy)  # the fingers spread from 100 to 150 apart, then to 200
        pointer(page, "pointermove", 2, cx + 75, cy)
        pointer(page, "pointermove", 1, cx - 100, cy)
        pointer(page, "pointermove", 2, cx + 100, cy)
        pointer(page, "pointerup", 1, cx - 100, cy)
        pointer(page, "pointerup", 2, cx + 100, cy)
        zoomed = page.locator(".scr-aligner-photo").bounding_box()
        assert zoomed["width"] / start["width"] == pytest.approx(2.0, rel=0.05)
        pointer(page, "pointerdown", 3, cx, cy)
        pointer(page, "pointermove", 3, cx + 30, cy + 12)
        pointer(page, "pointerup", 3, cx + 30, cy + 12)
        moved = page.locator(".scr-aligner-photo").bounding_box()
        assert moved["x"] - zoomed["x"] == pytest.approx(30, abs=1)
        assert moved["y"] - zoomed["y"] == pytest.approx(12, abs=1)
        assert not errors, errors
    finally:
        page.close()


def test_a_double_tap_on_add_uploads_the_photo_once(browser, server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch(page)
        open_shell(page, server)
        card = start_demo_screens(page, server)
        uploads = record_uploads(page)
        pick_photo(page)
        add = page.get_by_role("button", name="Add", exact=True)
        add.dblclick()
        expect(page.get_by_role("heading", name="Line up the screen")).to_have_count(0, timeout=10_000)
        expect(card.locator(".scr-shot")).to_have_count(1, timeout=20_000)
        assert len(uploads) == 1, uploads
        assert not errors, errors
    finally:
        page.close()


def test_add_a_photo_edit_a_row_and_submit_straight_after(browser, server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch(page)
        open_shell(page, server)
        card = start_demo_screens(page, server)
        add_photo(page)
        add_photo(page)
        expect(card.locator(".scr-shot")).to_have_count(2, timeout=25_000)
        expect(card.locator(".scr-row-input")).to_have_count(8, timeout=25_000)
        expect(card.locator(".scr-who")).not_to_contain_text("reading", timeout=20_000)
        assert_above_fold(page)  # the card with two shots and eight rows still fits the window
        row = card.get_by_label("Row 2", exact=True)
        row.fill("rx 15 ref 8 edited")
        # No blur in between: pressing Submit takes focus from the box, and the edit goes first.
        submit_button(card).click()
        expect(card.get_by_text("Run complete", exact=False)).to_be_visible(timeout=15_000)
        log = run_log(server)
        assert log.splitlines()[1] == "2 rx 15 ref 8 edited", log
        assert log.splitlines()[0] == "1 P2 S0 done 15/"
        assert len(log.splitlines()) == 8
        manifest = run_manifest(server)
        entry = next(item for item in manifest["inputs"] if item["step_uid"] == "copy-log#1")
        summary = entry["screens"]["log"]
        assert summary["shots"] == ["s01", "s02"] and summary["edited_rows"] == 1 and not summary["plain"], summary
        assert [(item["state"], len(item["shots"])) for item in manifest["screen_drafts"]] == [("submitted", 2)]
        assert not errors, errors
    finally:
        page.close()


def test_a_dropped_row_can_be_restored(browser, server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch(page)
        open_shell(page, server)
        card = with_photo_and_rows(page, server)
        expect(card.locator(".scr-row-ghost span.scr-doubt")).to_have_count(1)  # demo reader doubt on row 1 only
        card.get_by_role("button", name="Drop row 3").click()
        dropped = card.locator('[data-badge="3"]')
        expect(dropped).to_contain_text("Dropped", timeout=10_000)
        expect(card.locator(".scr-row-input")).to_have_count(3)
        expect(card.get_by_role("button", name="Restore row 3")).to_be_visible()
        expect(card.get_by_text("missing row 3")).to_have_count(0)
        card.get_by_role("button", name="Restore row 3").click()
        expect(card.locator(".scr-row-input")).to_have_count(4, timeout=10_000)
        expect(card.get_by_label("Row 3", exact=True)).to_have_value("> 20 30")
        expect(card.get_by_role("button", name="Restore row 3")).to_have_count(0)
        # A restored row is in the log that Submit sends.
        submit_button(card).click()
        expect(card.get_by_text("Run complete", exact=False)).to_be_visible(timeout=15_000)
        assert run_log(server).splitlines() == ROWS
        assert not errors, errors
    finally:
        page.close()


def test_a_row_read_two_ways_must_be_picked_before_submit(browser, server):
    def read_two_ways(field):
        rows = field.get("rows") or []
        if len(rows) > 1:
            rows[1]["choices"] = [
                {"text": rows[1]["text"], "from": ["s01"]},
                {"text": "rx 15 ref 8 lost", "from": ["s02"]},
            ]

    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch(page)
        hold = tamper(page, read_two_ways)
        open_shell(page, server)
        card = start_demo_screens(page, server)
        add_photo(page)
        expect(card.locator(".scr-row-input")).to_have_count(4, timeout=25_000)
        expect(card.get_by_role("group", name="Readings for row 2")).to_be_visible()
        expect(card.get_by_role("alert").first).to_contain_text("Row 2 was read two ways: pick one before you submit")
        expect(submit_button(card)).to_be_disabled()
        # Enter does not get round the gate.
        inputs = []
        page.on("request", lambda request: inputs.append(request.url) if request.url.endswith("/input") else None)
        card.locator(".scr-who").click()
        page.keyboard.press("Enter")
        expect(card.get_by_role("alert").first).to_contain_text("pick one before you submit")
        assert inputs == []
        hold["on"] = False  # the server's own draft comes through again once a reading is picked
        card.get_by_role("button", name="rx 15 ref 8 lost").click()
        expect(card.get_by_role("group", name="Readings for row 2")).to_have_count(0, timeout=10_000)
        expect(submit_button(card)).to_be_enabled()
        submit_button(card).click()
        expect(card.get_by_text("Run complete", exact=False)).to_be_visible(timeout=15_000)
        assert run_log(server).splitlines()[1] == "2 rx 15 ref 8 lost"
        assert not errors, errors
    finally:
        page.close()


def test_a_read_that_took_too_long_can_be_read_again(browser, server):
    def timed_out(field):
        for shot in field.get("shots") or []:
            shot["state"], shot["error"] = "failed", "Not read: it took too long"

    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch(page)
        hold = tamper(page, timed_out)
        open_shell(page, server)
        card = start_demo_screens(page, server)
        add_photo(page)
        expect(card.get_by_role("alert").filter(has_text="Screen 1: Not read: it took too long")).to_be_visible(
            timeout=20_000
        )
        expect(card.locator(".scr-shot-state")).to_have_attribute("title", "Not read")
        reads = []
        page.on(
            "response",
            lambda response: reads.append(response) if response.url.split("?")[0].endswith("/read") else None,
        )
        hold["on"] = False
        card.get_by_role("button", name="Read again").click()
        expect(card.locator(".scr-row-input")).to_have_count(4, timeout=25_000)
        assert [item.status for item in reads] == [200]
        assert not errors, errors
    finally:
        page.close()


def wait_for_draft_plain(server, want, timeout=10.0):
    """Wait until the saved draft's plain text is `want`: the page saves a moment after the box changes or blurs."""
    deadline = time.monotonic() + timeout
    seen = "no draft file yet"
    while time.monotonic() < deadline:
        found = next((server.data / "runs").glob("*/*/inputs/copy-log#1/log/draft.json"), None)
        if found is not None:
            try:
                seen = json.loads(found.read_text(encoding="utf-8"))["plain"]
            except (OSError, ValueError, KeyError):
                seen = "draft file being written"
            if seen == want:
                return
        time.sleep(0.05)
    pytest.fail(f"The saved draft's plain text never became {want!r}; last seen {seen!r}")


def test_plain_text_keeps_every_keystroke_and_back_to_rows_restores_the_rows(browser, server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch(page)
        open_shell(page, server)
        card = with_photo_and_rows(page, server)
        card.get_by_role("button", name="Edit as plain text").click()
        box = card.get_by_label("Log as plain text")
        expect(box).to_have_value("\n".join(ROWS))
        typed = "1 abcdefghij klmnopqrst"
        box.press("ControlOrMeta+a")
        box.press_sequentially(typed, delay=30)
        assert box.input_value() == typed
        page.wait_for_timeout(1200)  # the pause that sends it, then the server's answer
        assert box.input_value() == typed
        card.locator(".scr-who").click()  # blur
        expect(submit_button(card)).to_be_enabled()
        wait_for_draft_plain(server, typed)  # the blur's save is asynchronous: the button enabling does not wait for it
        # Back to rows: the typed text would be lost, so it asks once, then the rows are the log again.
        card.get_by_role("button", name="Back to rows").click()
        expect(card.get_by_role("button", name="Discard typed text?")).to_be_visible()
        card.get_by_role("button", name="Discard typed text?").click()
        expect(card.locator(".scr-row-input")).to_have_count(4, timeout=10_000)
        wait_for_draft_plain(server, None)
        # A row saves on blur. Set the text and leave the field in one turn, then wait until the draft shows the
        # edit: a library refresh between fill() and the click can put the old row back before Submit reads it.
        card.get_by_label("Row 1", exact=True).evaluate(
            """(input, text) => {
              input.focus();
              const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
              set.call(input, text);
              input.dispatchEvent(new InputEvent("input", { bubbles: true }));
              input.blur();
            }""",
            "P2 S0 rows again",
        )
        expect(card.locator(".scr-row").filter(has_text="edited").first).to_be_visible()
        submit_button(card).click()
        expect(card.get_by_text("Run complete", exact=False)).to_be_visible(timeout=15_000)
        assert run_log(server).splitlines()[0] == "1 P2 S0 rows again"
        assert not errors, errors
    finally:
        page.close()


def test_two_devices_resync_plain_text_when_one_box_was_focused_and_idle(browser):
    with start_server(config={"screen_reader": {"engine": "off"}}) as server:
        a = browser.new_page(viewport=DESKTOP)
        b = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch(a) + watch(b)
            open_shell(a, server)
            open_shell(b, server)
            card_a = start_demo_screens(a, server)
            start_demo_screens(b, server)
            box_a = card_a.get_by_label("Log as plain text")
            box_b = b.get_by_label("Log as plain text")
            box_a.click()
            box_a.press_sequentially("1 from A", delay=30)
            a.wait_for_timeout(1200)
            box_b.click()
            box_b.fill("1 from A plus B")
            box_b.press("Tab")
            card_a.locator(".scr-who").click()
            expect(box_a).to_have_value("1 from A plus B", timeout=10_000)
            box_a.click()
            box_a.press_sequentially("!", delay=30)
            a.wait_for_timeout(1200)
            assert not errors, errors
        finally:
            a.close()
            b.close()


def test_plain_text_submit_on_the_first_tap_after_typing(browser):
    with start_server(config={"screen_reader": {"engine": "off"}}) as server:
        page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
        try:
            errors = watch(page)
            open_shell(page, server)
            card = start_demo_screens(page, server)
            box = card.get_by_label("Log as plain text")
            typed = "1 P2 S0 done 15/\n2 rx 15 ref 8 ok"
            box.click()
            box.press_sequentially(typed, delay=30)
            # On a phone the card's button is Review (not Submit), and it already says so for text not sent yet. One tap
            # opens Review with what was typed; one tap on Submit log sends it.
            card.get_by_role("button", name="Review", exact=True).click()
            review = page.get_by_role("dialog", name="Review sheet")
            expect(review).to_be_visible(timeout=10_000)
            expect(review.get_by_label("Log as plain text")).to_have_value(typed)
            review.get_by_role("button", name="Submit log").click()
            expect(card.get_by_text("Run complete", exact=False)).to_be_visible(timeout=15_000)
            assert run_log(server) == typed
            assert not errors, errors
        finally:
            page.close()


def test_with_no_reader_the_owner_types_the_log(browser):
    with start_server(config={"screen_reader": {"engine": "off"}}) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch(page)
            open_shell(page, server)
            card = start_demo_screens(page, server)
            expect(card.get_by_text("No reader is set up: type the rows")).to_be_visible(timeout=10_000)
            expect(card.get_by_text("Read by No reader")).to_have_count(0)
            box = card.get_by_label("Log as plain text")
            expect(box).to_be_visible()
            expect(card.get_by_role("button", name="Back to rows")).to_have_count(0)
            add_photo(page)
            expect(card.locator(".scr-shot")).to_have_count(1, timeout=20_000)
            expect(card.locator(".scr-shot-state")).to_have_attribute("title", "Not read", timeout=20_000)
            expect(card.get_by_role("button", name="Read again")).to_have_count(0)
            typed = "1 P2 S0 done 15/\n2 rx 15 ref 8 ok"
            box.click()
            box.press_sequentially(typed, delay=30)
            assert box.input_value() == typed
            expect(submit_button(card)).to_be_enabled(timeout=10_000)
            assert box.input_value() == typed
            submit_button(card).click()
            expect(card.get_by_text("Run complete", exact=False)).to_be_visible(timeout=15_000)
            assert run_log(server) == typed
            assert not errors, errors
        finally:
            page.close()


def test_undo_clear_and_the_skip_confirm(browser, server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch(page, quiet=SKIP_409)  # the Skip confirm is the server's 409, provoked here
        open_shell(page, server)
        card = start_demo_screens(page, server)
        add_photo(page)
        expect(card.locator(".scr-shot")).to_have_count(1, timeout=20_000)
        card.get_by_role("button", name="Undo last", exact=True).click()
        expect(card.locator(".scr-shot")).to_have_count(0, timeout=10_000)
        add_photo(page)
        expect(card.locator(".scr-shot")).to_have_count(1, timeout=20_000)
        card.get_by_role("button", name="Clear…", exact=True).click()
        expect(card.get_by_role("button", name="Clear 1 screen?", exact=True)).to_be_visible()
        expect(card.get_by_text("Their photos are deleted.")).to_be_visible()
        card.get_by_role("button", name="Clear 1 screen?", exact=True).click()
        expect(card.locator(".scr-shot")).to_have_count(0, timeout=10_000)
        add_photo(page)
        expect(card.locator(".scr-shot")).to_have_count(1, timeout=20_000)
        photo = card.locator(".scr-shot img").get_attribute("src")
        card.get_by_role("button", name="Skip", exact=True).click()
        dialog = page.get_by_role("dialog")
        expect(dialog).to_contain_text("This step has 1 screen. Skip anyway? The photos stay in the run folder.")
        dialog.get_by_role("button", name="Keep it").click()  # still on the step
        expect(page.get_by_role("dialog")).to_have_count(0)
        expect(card.get_by_role("button", name="Skip", exact=True)).to_be_visible()
        card.get_by_role("button", name="Skip", exact=True).click()
        page.get_by_role("dialog").get_by_role("button", name="Skip anyway", exact=True).click()
        expect(card.get_by_text("Run complete", exact=False)).to_be_visible(timeout=15_000)
        steps = server.api("GET", "/api/runs/current/steps")
        copy = next(item for item in steps["steps"] if item["uid"] == "copy-log#1")
        assert copy["status"] == "skipped", copy
        assert page.request.get(f"{server.base_url}/{photo}").status == 200  # the photo stays
        drafts = run_manifest(server)["screen_drafts"]
        assert [(item["state"], item["reason"], len(item["shots"])) for item in drafts] == [("abandoned", "skipped", 1)]
        assert not errors, errors
    finally:
        page.close()


def test_a_photo_added_on_the_desktop_shows_on_the_phone_and_row_edits_cross_over(browser, server):
    desktop = browser.new_page(viewport=DESKTOP)
    phone = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
    try:
        errors = watch(desktop) + watch(phone)
        open_shell(desktop, server)
        open_shell(phone, server)
        card_d = start_demo_screens(desktop, server)
        card_p = phone.get_by_role("region", name="Run steps")
        expect(card_p.get_by_text("Copy the dPMR log", exact=False)).to_be_visible(timeout=15_000)
        add_photo(desktop)
        expect(card_p.locator(".scr-shot")).to_have_count(1, timeout=25_000)
        expect(card_p.locator(".scr-row-input")).to_have_count(4, timeout=25_000)
        card_p.get_by_label("Row 1", exact=True).fill("typed on phone")
        card_p.get_by_label("Row 1", exact=True).press("Enter")
        expect(card_d.get_by_label("Row 1", exact=True)).to_have_value("typed on phone", timeout=10_000)
        card_d.get_by_label("Row 4", exact=True).fill("typed on desktop")
        card_d.get_by_label("Row 4", exact=True).press("Enter")
        expect(card_p.get_by_label("Row 4", exact=True)).to_have_value("typed on desktop", timeout=10_000)
        assert not errors, errors
    finally:
        desktop.close()
        phone.close()


def test_on_a_phone_nothing_clips_and_every_target_is_big_enough(browser, server):
    page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
    try:
        errors = watch(page)
        open_shell(page, server)
        card = with_photo_and_rows(page, server)
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        small = page.evaluate(
            """() => [...document.querySelectorAll('.scr-panel button, .scr-panel input:not([type=file]), .scr-panel textarea')]
              .filter((node) => node.getClientRects().length)
              .map((node) => [node.getAttribute('aria-label') || node.textContent.trim(), node.getBoundingClientRect()])
              .filter(([, rect]) => rect.width < 44 || rect.height < 44)
              .map(([name, rect]) => `${name}: ${Math.round(rect.width)} x ${Math.round(rect.height)}`)"""
        )
        assert not small, small
        clipped = page.evaluate(
            """() => [...document.querySelectorAll('.scr-panel button')]
              .filter((node) => node.scrollWidth > node.clientWidth + 1).map((node) => node.textContent.trim())"""
        )
        assert not clipped, clipped
        expect(card.get_by_role("button", name="Drop row 1")).to_be_visible()
        assert not errors, errors
    finally:
        page.close()


@pytest.mark.parametrize("viewport", [DESKTOP, PHONE], ids=["desktop", "phone"])
def test_the_file_picker_refuses_what_is_not_a_jpeg_or_png(browser, server, tmp_path, viewport):
    page = browser.new_page(viewport=viewport, is_mobile=viewport is PHONE)
    try:
        errors = watch(page)
        open_shell(page, server)
        card = start_demo_screens(page, server)
        junk = tmp_path / "log.txt"
        junk.write_text("not an image", encoding="utf-8")
        page.locator('.scr-panel input[type="file"]').set_input_files(str(junk))
        expect(card.get_by_text("Use a JPEG or PNG photo")).to_be_visible(timeout=5000)
        expect(page.get_by_role("heading", name="Line up the screen")).to_have_count(0)
        assert not errors, errors
    finally:
        page.close()
