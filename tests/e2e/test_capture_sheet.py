"""The phone's capture sheet and Review in a real browser (390 x 844, touch), on a fake camera that draws a synthetic
D890 screen: opening the camera, zoom, Capture and its queue, Undo and Clear, the states (no camera, no secure page,
blocked, slow, busy), Take a photo, a step finished from the desktop, Review and Submit log."""

import json
from urllib.parse import parse_qs, urlsplit

import pytest
from fake_camera import applied, install_fake_camera, show_screen
from playwright.sync_api import expect

from scripts.demo_shot import (
    draw_synthetic_d890_jpeg,
    open_shell,
    start_demo_screens,
    start_server,
    watch_errors,
)

pytestmark = pytest.mark.e2e

PHONE = {"width": 390, "height": 844}
DESKTOP = {"width": 1440, "height": 900}
ROWS = ["1 P2 S0 done 15/", "2 rx 15 ref 8 ok", "3 > 20 30", "4 < 20 30 n=0C"]  # the demo reader's first shot
KEPT = "This step is finished. The last screen was kept in the run folder."


@pytest.fixture
def server_no_reader():
    """A server whose screen reader is off, so the sheet has nothing to read the rows with."""
    with start_server(config={"screen_reader": {"engine": "off"}}) as demo:
        yield demo


@pytest.fixture
def server_claude_line():
    """Demo server with the Claude API reader line, without calling the API."""
    with start_server(demo_anthropic_line=True) as demo:
        yield demo


CLAUDE_READER_LINE = "Read by the Claude API: photos leave this computer"


def phone_page(browser, **camera):
    page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
    install_fake_camera(page, **camera)
    return page


def watch(page, quiet=()):
    """The page's errors, minus the ones a test provokes on purpose (named by that test)."""
    return [
        error
        for error in watch_errors(page)
        if not any(q(error) if callable(q) else error.startswith(q) for q in quiet)
    ]


def open_sheet(page, server):
    open_shell(page, server)
    card = start_demo_screens(page, server)
    card.get_by_role("button", name="Open camera", exact=True).click()
    sheet = page.get_by_role("dialog", name="Capture sheet")
    expect(sheet).to_be_visible()
    return card, sheet


def wait_ready(page):
    expect(page.locator(".cap-frame")).to_have_attribute("data-camera", "ready", timeout=10_000)


def capture(page):
    page.get_by_role("button", name="Capture screen").click()


def record_uploads(page):
    """Every shot upload the page sends, as {name: value} of its query."""
    uploads = []

    def seen(request):
        parts = urlsplit(request.url)
        if request.method == "POST" and parts.path.endswith("/shots"):
            uploads.append({key: value[0] for key, value in parse_qs(parts.query).items()})

    page.on("request", seen)
    return uploads


def box_of(page, selector):
    return page.locator(selector).first.bounding_box()


def run_log(server):
    steps = server.api("GET", "/api/runs/current/steps")
    return next(item["values"]["log"] for item in steps["inputs"] if item.get("values", {}).get("log"))


def three_shots(page, sheet):
    for count in (1, 2, 3):
        capture(page)
        expect(sheet.locator(".cap-strip .cap-shot-range")).to_have_count(count, timeout=20_000)
    expect(sheet.locator(".cap-log-head")).to_contain_text("12 rows", timeout=20_000)
    expect(sheet.locator(".cap-log-head")).not_to_contain_text("reading", timeout=20_000)


# -- reader line --


def test_the_capture_sheet_shows_the_claude_reader_line(browser, server_claude_line):
    page = phone_page(browser)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server_claude_line)
        wait_ready(page)
        line = sheet.locator(".cap-log .scr-reader")
        expect(line).to_have_text(CLAUDE_READER_LINE)
        assert line.bounding_box()["x"] >= 0
        assert line.bounding_box()["x"] + line.bounding_box()["width"] <= PHONE["width"] + 0.5
        assert not errors, errors
    finally:
        page.close()


def test_the_review_sheet_shows_the_claude_reader_line(browser, server_claude_line):
    page = phone_page(browser)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server_claude_line)
        wait_ready(page)
        sheet.get_by_role("button", name="Review").click()
        review = page.get_by_role("dialog", name="Review sheet")
        line = review.locator(".rev-scroll > .scr-reader")
        expect(line).to_have_text(CLAUDE_READER_LINE)
        assert line.bounding_box()["x"] >= 0
        assert line.bounding_box()["x"] + line.bounding_box()["width"] <= PHONE["width"] + 0.5
        assert not errors, errors
    finally:
        page.close()


def test_the_sheets_reader_line_matches_the_desktop_panel(browser, server):
    page = phone_page(browser)
    desktop = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch(page)
        # The phone starts the run; the desktop then joins the same step (a second Start would race a toast).
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        open_shell(desktop, server)
        desktop_reader = desktop.locator(".scr-panel .scr-reader")
        expect(desktop_reader).to_have_text("Read by Demo reader", timeout=10_000)
        desktop_line = desktop_reader.inner_text()
        expect(sheet.locator(".cap-log .scr-reader")).to_have_text(desktop_line)
        sheet.get_by_role("button", name="Review").click()
        review = page.get_by_role("dialog", name="Review sheet")
        expect(review.locator(".rev-scroll > .scr-reader")).to_have_text(desktop_line)
        assert desktop_line == "Read by Demo reader"
        assert not errors, errors
    finally:
        page.close()
        desktop.close()


# -- opening, layout, zoom --


def test_open_camera_fills_the_screen_and_every_part_can_be_reached(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page)
        open_shell(page, server)
        card = start_demo_screens(page, server)
        # On a phone a screen-log step's primary is Open camera, and the camera has not started yet.
        assert page.evaluate("window.__fakeCam.starts") == 0
        expect(card.get_by_role("button", name="Open camera", exact=True)).to_be_visible()
        card.get_by_role("button", name="Open camera", exact=True).click()
        sheet = page.get_by_role("dialog", name="Capture sheet")
        expect(sheet).to_be_visible()
        wait_ready(page)
        page.wait_for_timeout(300)
        frame = box_of(page, ".cap-frame")
        # The sheet covers the whole viewport: tab bar and dock are under it.
        outer = sheet.bounding_box()
        assert (outer["x"], outer["y"], outer["width"], outer["height"]) == (0, 0, PHONE["width"], PHONE["height"])
        assert page.evaluate(
            "() => { const n = document.elementFromPoint(195, 820); return Boolean(n && n.closest('.cap-sheet')); }"
        )
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        # Top to bottom, as designed: header 48, run line 22, frame full width - 24 and 300 high, strip, log, row, Capture.
        assert box_of(page, ".cap-head")["height"] >= 48
        assert box_of(page, ".cap-run")["height"] == 22
        assert abs(frame["width"] - (PHONE["width"] - 24)) < 1 and abs(frame["height"] - 300) < 1, frame
        capture_box = box_of(page, ".cap-capture")
        assert capture_box["height"] >= 80 and abs(capture_box["width"] - (PHONE["width"] - 24)) < 1, capture_box
        assert capture_box["y"] + capture_box["height"] <= PHONE["height"]
        order = [
            box_of(page, sel)["y"]
            for sel in (".cap-head", ".cap-run", ".cap-frame", ".cap-strip", ".cap-log", ".cap-second", ".cap-capture")
        ]
        assert order == sorted(order), order
        # Stop is at the top, Capture at the bottom; ‹ Step is top left.
        assert box_of(page, ".cap-stop")["y"] < 50 and box_of(page, ".cap-stop")["x"] > PHONE["width"] / 2
        assert box_of(page, ".cap-back")["x"] < 20
        # Everything pressable is at least 44 px each way and reachable (the top element at its centre is itself).
        small = page.evaluate(
            """() => [...document.querySelectorAll('.cap-sheet button')]
              .filter((node) => node.getClientRects().length)
              .map((node) => {
                const r = node.getBoundingClientRect();
                const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
                return [node.textContent.trim() || node.className, r.width, r.height, Boolean(hit && node.contains(hit))];
              })
              .filter(([, w, h, reachable]) => w < 44 || h < 44 || !reachable)"""
        )
        assert not small, small
        # The outline is centred in the frame at 72 % of its width, and the rows region is drawn.
        x, y, w, h = (float(n) for n in page.locator(".cap-overlay").get_attribute("data-outline").split(","))
        assert abs(x + w / 2 - frame["width"] / 2) < 1 and abs(y + h / 2 - frame["height"] / 2) < 1
        assert abs(w / frame["width"] - 0.72) < 0.01 and abs(w / h - 160 / 128) < 0.02
        # The default zoom 2 reached the camera as a constraint, and the chip says so.
        assert {"zoom": 2} in applied(page)
        expect(sheet.get_by_role("button", name="2×")).to_have_attribute("aria-pressed", "true")
        expect(sheet.locator(".cap-readout")).to_have_text("2.0×")
        assert not errors, errors
    finally:
        page.close()


def test_the_sheet_is_modal_so_nothing_behind_it_can_be_reached(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        assert page.evaluate("document.querySelector('dialog.cap-sheet').matches(':modal')")
        # Tab goes round inside the sheet: never to the page's own dock or tab bar behind it.
        outside = []
        for _ in range(40):
            page.keyboard.press("Tab")
            # Focus is in the sheet, or has left the page for the browser's own controls (the body): never behind it.
            if not page.evaluate(
                "document.activeElement === document.body || Boolean(document.activeElement.closest('dialog.cap-sheet'))"
            ):
                outside.append(page.evaluate("document.activeElement.outerHTML.slice(0, 80)"))
        assert not outside, outside
        # Escape goes back a step; so does Escape on Review, to the camera.
        sheet.get_by_role("button", name="Capture screen").click()
        expect(sheet.locator(".cap-shot-range")).to_have_count(1, timeout=20_000)
        sheet.get_by_role("button", name="Review").click()
        review = page.get_by_role("dialog", name="Review sheet")
        expect(review).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.get_by_role("dialog", name="Capture sheet")).to_be_visible()
        expect(review).to_have_count(0)
        page.keyboard.press("Escape")
        expect(page.locator("dialog.cap-sheet")).to_have_count(0)
        assert not errors, errors
    finally:
        page.close()


def test_zoom_chips_set_the_camera_zoom_and_the_choice_is_remembered(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        sheet.get_by_role("button", name="3×").click()
        expect(sheet.locator(".cap-readout")).to_have_text("3.0×")
        assert {"zoom": 3} in applied(page)
        assert page.evaluate("localStorage.getItem('sdr-workbench.camera.zoom:chrome')") == "3"
        sheet.get_by_role("button", name="Step").click()  # the camera stops with the sheet
        expect(sheet).to_have_count(0)
        page.wait_for_function("() => window.__fakeCam.stops >= 1")
        page.get_by_role("region", name="Run steps").get_by_role("button", name="Open camera", exact=True).click()
        wait_ready(page)
        expect(page.locator(".cap-readout")).to_have_text("3.0×")  # this browser starts where it left off
        assert not errors, errors
    finally:
        page.close()


def test_a_camera_without_zoom_zooms_digitally_and_sends_the_cropped_picture(browser, server):
    page = phone_page(browser, capabilities="none")
    try:
        errors = watch(page)
        uploads = record_uploads(page)
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        expect(sheet.locator(".cap-readout")).to_have_text("2.0× digital")
        # The page scales the video about its centre; no zoom constraint went to the camera.
        assert page.locator(".cap-video").evaluate("(v) => v.style.transform") == "scale(2)"
        assert not [one for one in applied(page) if "zoom" in one]
        capture(page)
        expect(sheet.locator(".cap-shot-range")).to_have_count(1, timeout=20_000)
        shot = uploads[-1]
        # The middle half of the 1080 x 1920 frame is sent, and the outline inside it keeps the preset's shape.
        assert (shot["fw"], shot["fh"]) == ("540", "960"), shot
        assert shot["zoom"] == "2.0"
        assert abs(float(shot["sw"]) / float(shot["sh"]) - 160 / 128) < 0.03
        assert abs(float(shot["sx"]) + float(shot["sw"]) / 2 - 270) < 4  # centred in the crop
        assert not errors, errors
    finally:
        page.close()


# -- capture, undo, review, submit --


def test_three_captures_make_three_shots_and_review_submits_an_edited_log(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page)
        uploads = record_uploads(page)
        _card, sheet = open_sheet(page, server)
        wait_ready(page)
        three_shots(page, sheet)
        expect(sheet.locator(".cap-strip .cap-shot")).to_have_count(3)
        # Each upload carried the real zoom, the frame's size and an outline at the preset's shape inside the frame.
        assert len(uploads) == 3
        for shot in uploads:
            assert shot["zoom"] == "2.0" and (shot["fw"], shot["fh"]) == ("1080", "1920"), shot
            assert abs(float(shot["sw"]) / float(shot["sh"]) - 160 / 128) < 0.03
            assert float(shot["sx"]) >= 0 and float(shot["sx"]) + float(shot["sw"]) <= 1081
            # The outline is the middle of the picture: the screen was drawn there at 2x.
            assert abs(float(shot["sx"]) + float(shot["sw"]) / 2 - 540) < 4
        # The log so far shows the demo reader's rows, newest in view.
        expect(sheet.locator(".cap-row")).to_have_count(12)
        assert page.locator(".cap-log-body").evaluate("(n) => n.scrollTop + n.clientHeight >= n.scrollHeight - 2")
        # Review: groups by screen, with the band of the photo, then the rows to edit.
        sheet.get_by_role("button", name="Review").click()
        review = page.get_by_role("dialog", name="Review sheet")
        expect(review).to_be_visible()
        expect(review.locator(".rev-group")).to_have_count(3)
        expect(review.locator(".rev-band")).to_have_count(3)
        expect(review.locator(".scr-row-input")).to_have_count(12)
        for band in review.locator(".rev-band").all():
            box = band.bounding_box()
            assert 0 <= box["x"] and box["x"] + box["width"] <= PHONE["width"]
        third = review.get_by_label("Row 3", exact=True)
        assert page.evaluate("(n) => getComputedStyle(n).fontSize", third.element_handle()) == "16px"
        assert third.bounding_box()["height"] >= 44
        third.fill("> 20 31")
        third.evaluate("(node) => node.blur()")
        expect(review.locator('[data-badge="3"]')).to_contain_text("edited", timeout=10_000)
        # Everything on the review sheet that is in view is a 44 px target a thumb can reach, and nothing sticks out sideways.
        bad = page.evaluate(
            """() => [...document.querySelectorAll('dialog.rev-sheet button, dialog.rev-sheet input')]
              .filter((n) => n.getClientRects().length && !n.classList.contains('sr-only'))
              .map((n) => {
                const r = n.getBoundingClientRect();
                const dockTop = document.querySelector('.cap-dock').getBoundingClientRect().top;
                const scroll = document.querySelector('.rev-scroll').getBoundingClientRect();
                const inDock = n.closest('.cap-dock') !== null;
                const middle = r.y + r.height / 2;
                const inView = inDock || (middle > scroll.top && middle < dockTop);
                const hit = document.elementFromPoint(Math.min(innerWidth - 1, r.x + r.width / 2), Math.min(innerHeight - 1, r.y + r.height / 2));
                return [n.getAttribute('aria-label') || n.textContent.trim() || n.className, Math.round(r.width), Math.round(r.height), inView, Boolean(hit && n.contains(hit)), r.x >= 0 && r.right <= innerWidth + 0.5];
              })
              .filter(([, w, h, inView, reachable, inside]) => inView && (w < 44 || h < 44 || !reachable || !inside))"""
        )
        assert not bad, bad
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        # Submit log is the primary, 52 px high, in view and not covered.
        submit = review.get_by_role("button", name="Submit log")
        box = submit.bounding_box()
        assert box["height"] >= 52 and box["y"] + box["height"] <= PHONE["height"], box
        assert page.evaluate(
            "() => { const b = [...document.querySelectorAll('.cap-dock button')].find((n) => n.textContent.includes('Submit'));"
            " const r = b.getBoundingClientRect(); const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);"
            " return Boolean(hit && b.contains(hit)); }"
        )
        submit.click()
        expect(review).to_have_count(0, timeout=15_000)
        expect(page.get_by_role("region", name="Run steps")).to_contain_text("Run complete", timeout=15_000)
        log = run_log(server)
        assert "3 > 20 31" in log and "1 P2 S0 done 15/" in log and "12 > 23 32" in log, log
        assert page.locator(".cap-notice").count() == 0  # our own Submit is no surprise
        assert not errors, errors
    finally:
        page.close()


def test_undo_last_takes_the_newest_shot_away_for_every_browser(browser, server):
    page = phone_page(browser)
    desktop = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        three_shots(page, sheet)
        sheet.get_by_role("button", name="Undo last").click()
        expect(sheet.locator(".cap-strip .cap-shot-range")).to_have_count(2, timeout=10_000)
        expect(sheet.locator(".cap-log-head")).to_contain_text("8 rows")
        # A desktop page on the same server sees the two shots, and the phone as who is capturing.
        open_shell(desktop, server)
        card = desktop.get_by_role("region", name="Run steps")
        expect(card.locator(".scr-shot")).to_have_count(2, timeout=10_000)
        expect(card.locator(".scr-who")).to_contain_text("Phone is capturing")
        assert not errors, errors
    finally:
        page.close()
        desktop.close()


def test_clear_asks_first_and_review_goes_back_to_the_camera(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        capture(page)
        expect(sheet.locator(".cap-shot-range")).to_have_count(1, timeout=20_000)
        sheet.get_by_role("button", name="Clear…").click()
        expect(sheet.get_by_role("button", name="Clear 1?")).to_be_visible()
        expect(sheet.locator(".cap-shot-range")).to_have_count(1)  # nothing is deleted by the first press
        sheet.get_by_role("button", name="Clear 1?").click()
        expect(sheet.locator(".cap-shot-range")).to_have_count(0, timeout=10_000)
        capture(page)
        expect(sheet.locator(".cap-shot-range")).to_have_count(1, timeout=20_000)
        sheet.get_by_role("button", name="Review").click()
        review = page.get_by_role("dialog", name="Review sheet")
        expect(review).to_be_visible()
        review.get_by_role("button", name="Camera").last.click()
        expect(page.get_by_role("dialog", name="Capture sheet")).to_be_visible()
        assert not errors, errors
    finally:
        page.close()


def test_enlarging_a_shot_in_review_opens_the_figure_pop_up(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        capture(page)
        expect(sheet.locator(".cap-shot-range")).to_have_count(1, timeout=20_000)
        expect(sheet.locator(".cap-row")).to_have_count(4, timeout=20_000)
        sheet.get_by_role("button", name="Review").click()
        page.get_by_role("button", name="Enlarge screen 1").click()
        figure = page.locator("dialog.figure-dialog[open]")  # over the review sheet
        expect(figure.locator("img").first).to_be_visible()
        assert page.evaluate("[...document.querySelectorAll('dialog[open]')].at(-1).matches(':modal')")
        assert page.locator("dialog[open]").count() == 2
        page.keyboard.press("Escape")
        expect(page.locator("dialog[open]")).to_have_count(1)  # back to the sheet, which is still open
        expect(page.get_by_role("dialog", name="Review sheet")).to_be_visible()
        assert not errors, errors
    finally:
        page.close()


# -- the stop dialog, hiding the page --


def test_stop_opens_the_abort_dialog_over_the_sheet(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        sheet.get_by_role("button", name="Stop…").click()
        dialog = page.get_by_role("dialog", name="Abort this run")
        expect(dialog.get_by_role("heading", name="Abort this run")).to_be_visible()
        assert page.evaluate("[...document.querySelectorAll('dialog[open]')].at(-1).matches(':modal')")
        # Its buttons are what a thumb hits, not the sheet behind.
        for name in ("Keep going",):
            assert page.evaluate(
                """(name) => {
                  const b = [...document.querySelectorAll('dialog[open]')].at(-1)
                    .querySelectorAll('button').values().find((n) => n.textContent.trim() === name);
                  const r = b.getBoundingClientRect();
                  const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
                  return Boolean(hit && b.contains(hit)) && r.height >= 44;
                }""",
                name,
            )
        dialog.get_by_role("button", name="Keep going").click()
        expect(dialog).to_have_count(0)
        expect(sheet).to_be_visible()
        assert not errors, errors
    finally:
        page.close()


def test_the_camera_stops_when_the_page_hides_and_starts_again_on_return(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page)
        open_sheet(page, server)
        wait_ready(page)
        stops = page.evaluate("window.__fakeCam.stops")
        starts = page.evaluate("window.__fakeCam.starts")
        page.evaluate(
            "Object.defineProperty(document, 'hidden', {value: true, configurable: true});"
            "document.dispatchEvent(new Event('visibilitychange'))"
        )
        page.wait_for_function("(n) => window.__fakeCam.stops > n", arg=stops)
        assert page.locator(".cap-video").evaluate("(v) => v.srcObject === null")
        page.evaluate(
            "Object.defineProperty(document, 'hidden', {value: false, configurable: true});"
            "document.dispatchEvent(new Event('visibilitychange'))"
        )
        page.wait_for_function("(n) => window.__fakeCam.starts > n", arg=starts)
        wait_ready(page)
        assert not errors, errors
    finally:
        page.close()


# -- the states --


def test_a_page_that_is_not_secure_offers_take_a_photo_and_the_aligner(browser, server):
    page = phone_page(browser, secure=False)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server)
        expect(sheet.locator(".cap-state")).to_contain_text("The camera needs the secure link")
        assert page.evaluate("window.__fakeCam.starts") == 0  # no camera was asked for
        # Capture became Take a photo: a hidden file input for the phone's camera app.
        expect(sheet.get_by_role("button", name="Capture screen")).to_have_count(0)
        expect(sheet.get_by_role("button", name="Take a photo")).to_be_visible()
        attributes = sheet.locator('input[type="file"]').evaluate("(n) => [n.accept, n.getAttribute('capture')]")
        assert attributes == ["image/*", "environment"]
        jpeg = draw_synthetic_d890_jpeg(page)
        try:
            sheet.locator('input[type="file"]').set_input_files(str(jpeg))
            expect(page.get_by_role("heading", name="Line up the screen")).to_be_visible(timeout=5000)
        finally:
            jpeg.unlink(missing_ok=True)
        assert page.evaluate("document.querySelector('dialog.scr-aligner-dialog').matches(':modal')")
        # The photo sits in the middle of its box, and the buttons are what a thumb hits (not the sheet behind).
        box = page.locator(".scr-aligner").bounding_box()
        photo = page.locator(".scr-aligner-photo").bounding_box()
        assert abs((photo["x"] + photo["width"] / 2) - (box["x"] + box["width"] / 2)) < 2, (photo, box)
        assert abs((photo["y"] + photo["height"] / 2) - (box["y"] + box["height"] / 2)) < 2, (photo, box)
        assert box["x"] >= 0 and box["x"] + box["width"] <= PHONE["width"]
        for name in ("Add", "Cancel"):
            assert page.evaluate(
                """(name) => {
                  const b = [...document.querySelectorAll('dialog.scr-aligner-dialog button')].find((n) => n.textContent.trim() === name);
                  const r = b.getBoundingClientRect();
                  const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
                  return Boolean(hit && b.contains(hit)) && r.height >= 44;
                }""",
                name,
            ), name
        page.get_by_role("button", name="Add", exact=True).click()
        expect(page.get_by_role("heading", name="Line up the screen")).to_have_count(0, timeout=10_000)
        expect(sheet.locator(".cap-shot-range")).to_have_count(1, timeout=20_000)
        expect(sheet.locator(".cap-row")).to_have_count(4, timeout=20_000)
        assert not errors, errors
    finally:
        page.close()


def test_blocked_camera_says_how_to_allow_it_and_capture_is_off(browser, server):
    page = phone_page(browser, deny=True)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server)
        state = sheet.locator(".cap-state")
        expect(state).to_contain_text("Camera blocked")
        expect(state).to_contain_text("padlock → Permissions → Camera")
        expect(sheet.get_by_role("button", name="Capture screen")).to_be_disabled()
        expect(state.get_by_role("button", name="Try again")).to_be_visible()
        expect(state.get_by_role("button", name="Take a photo instead")).to_be_visible()
        starts = page.evaluate("window.__fakeCam.starts")
        state.get_by_role("button", name="Try again").click()
        page.wait_for_function("(n) => window.__fakeCam.starts > n", arg=starts)
        assert not errors, errors
    finally:
        page.close()


def test_a_camera_another_app_holds_is_named_and_can_be_tried_again(browser, server):
    page = phone_page(browser, error="NotReadableError")
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server)
        expect(sheet.locator(".cap-state")).to_contain_text("Another app is using the camera")
        expect(sheet.locator(".cap-state").get_by_role("button", name="Try again")).to_be_visible()
        assert not errors, errors
    finally:
        page.close()


def test_a_slow_camera_start_shows_getting_ready_and_capture_waits(browser, server):
    page = phone_page(browser, delay_ms=1800)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server)
        expect(sheet.locator(".cap-state")).to_contain_text("Getting the camera ready…", timeout=3000)
        expect(sheet.get_by_role("button", name="Capture screen")).to_be_disabled()
        wait_ready(page)
        expect(sheet.locator(".cap-state")).to_have_count(0)
        expect(sheet.get_by_role("button", name="Capture screen")).to_be_enabled()
        assert not errors, errors
    finally:
        page.close()


def test_with_no_reader_the_sheet_says_to_type_the_rows_in_review(browser, server_no_reader):
    page = phone_page(browser)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server_no_reader)
        wait_ready(page)
        expect(sheet.locator(".cap-log-body")).to_contain_text("No reader is set up: type the rows in Review")
        # Review is open to the owner with no photos at all: the text box is there, and Submit log sends what was just typed.
        sheet.get_by_role("button", name="Review").click()
        review = page.get_by_role("dialog", name="Review sheet")
        box = review.get_by_label("Log as plain text")
        expect(box).to_be_visible()
        typed = "1 P2 S0 done 15/\n2 rx 15 ref 8 ok"
        box.click()
        box.press_sequentially(typed, delay=30)
        review.get_by_role("button", name="Submit log").click()  # the first tap after typing
        expect(page.get_by_role("region", name="Run steps")).to_contain_text("Run complete", timeout=15_000)
        assert run_log(server_no_reader) == typed
        assert not errors, errors
    finally:
        page.close()


# -- the step moves, the network drops --


def test_a_step_finished_on_the_desktop_closes_the_sheet_and_says_where_the_screen_went(browser, server):
    page = phone_page(browser)
    desktop = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        capture(page)
        expect(sheet.locator(".cap-shot-range")).to_have_count(1, timeout=20_000)
        open_shell(desktop, server)
        card = desktop.get_by_role("region", name="Run steps")
        card.get_by_role("button", name="Skip", exact=True).click()
        desktop.get_by_role("dialog").get_by_role("button", name="Skip anyway").click()
        expect(sheet).to_have_count(0, timeout=10_000)
        notice = page.get_by_role("region", name="Run steps").locator(".cap-notice")
        expect(notice).to_contain_text(KEPT)
        page.wait_for_function("() => window.__fakeCam.stops >= 1")
        assert not [e for e in errors if "409" not in e], errors
    finally:
        page.close()
        desktop.close()


def test_a_capture_after_the_step_finished_is_kept_and_the_sheet_closes(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page, quiet=(lambda error: error.startswith("HTTP 409 ") and "/shots" in error,))
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        page.route(
            "**/shots?*",
            lambda route: route.fulfill(
                status=409,
                content_type="application/json",
                body=json.dumps(
                    {
                        "error": "This step is finished. The photo was kept in the run folder.",
                        "stale": True,
                        "kept": True,
                    }
                ),
            ),
        )
        capture(page)
        expect(sheet).to_have_count(0, timeout=10_000)
        expect(page.get_by_role("region", name="Run steps").locator(".cap-notice")).to_contain_text(KEPT)
        # The unsent shot was dropped, not retried; and the old notice does not close the next sheet at once.
        page.unroute("**/shots?*")
        page.get_by_role("region", name="Run steps").get_by_role("button", name="Open camera", exact=True).click()
        sheet = page.get_by_role("dialog", name="Capture sheet")
        wait_ready(page)
        page.wait_for_timeout(800)
        expect(sheet).to_be_visible()
        expect(page.locator(".cap-notice")).to_have_count(0)
        expect(sheet.locator(".cap-shot-sending")).to_have_count(0)
        assert not errors, errors
    finally:
        page.close()


def test_a_disk_full_refusal_is_a_toast_and_the_sheet_stays(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page, quiet=(lambda error: error.startswith("HTTP 409 ") and "/shots" in error,))
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        message = "The run folder is full. Delete an old run to make room."
        page.route(
            "**/shots?*",
            lambda route: route.fulfill(
                status=409, content_type="application/json", body=json.dumps({"error": message})
            ),
        )
        capture(page)
        expect(sheet.get_by_role("alert").filter(has_text=message)).to_be_visible(timeout=10_000)
        expect(sheet).to_be_visible()
        expect(sheet.get_by_role("button", name="Capture screen")).to_be_enabled()  # a refusal is not retried forever
        assert not errors, errors
    finally:
        page.close()


def test_shots_that_cannot_be_sent_wait_in_memory_and_arrive_once_when_the_network_returns(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page, quiet=(lambda error: "net::ERR_FAILED" in error,))
        uploads = record_uploads(page)
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        page.route("**/shots?*", lambda route: route.abort())
        capture(page)
        capture(page)
        expect(sheet.locator(".cap-shot-sending")).to_have_count(2, timeout=10_000)
        expect(sheet.locator(".cap-log-head")).to_contain_text("2 waiting to send")
        expect(sheet.locator(".cap-shot-range")).to_have_count(0)  # nothing reached the server
        # Leaving the page while shots are unsent asks first.
        assert page.evaluate(
            "() => { const e = new Event('beforeunload', {cancelable: true}); window.dispatchEvent(e); return e.defaultPrevented; }"
        )
        sent = len(uploads)
        page.unroute("**/shots?*")
        expect(sheet.locator(".cap-shot-range")).to_have_count(2, timeout=20_000)
        expect(sheet.locator(".cap-shot-sending")).to_have_count(0)
        page.wait_for_timeout(4000)  # a stray retry would make a third
        expect(sheet.locator(".cap-shot-range")).to_have_count(2)
        assert len(uploads) >= sent + 2
        assert not page.evaluate(
            "() => { const e = new Event('beforeunload', {cancelable: true}); window.dispatchEvent(e); return e.defaultPrevented; }"
        )
        assert not errors, errors
    finally:
        page.close()


def test_a_tenth_waiting_shot_makes_capture_say_so(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page, quiet=(lambda error: "net::ERR_FAILED" in error,))
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        page.route("**/shots?*", lambda route: route.abort())
        for _ in range(10):
            capture(page)
            page.wait_for_timeout(150)
        expect(sheet.locator(".cap-shot-sending")).to_have_count(10, timeout=10_000)
        waiting = sheet.get_by_role("button", name="Waiting to send")
        expect(waiting).to_be_visible()
        expect(waiting).to_be_disabled()
        assert not errors, errors
    finally:
        page.close()


def test_the_picture_sent_is_the_camera_frame_with_the_screen_inside_the_outline(browser, server):
    """The uploaded JPEG is the fake camera's frame: its title bar is where the outline says the screen's top is."""
    page = phone_page(browser)
    try:
        errors = watch(page)
        uploads = record_uploads(page)
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        show_screen(page, [[1, "P2 S0 done 15/"], [2, "rx 15 ref 8 ok"], [3, "> 20 30"], [4, "< 20 30 n=0C"]])
        page.wait_for_timeout(600)  # the zoomed frame has to reach the video before it is photographed
        capture(page)
        expect(sheet.locator(".cap-shot-range")).to_have_count(1, timeout=20_000)
        shot = uploads[-1]
        picture = page.evaluate(
            """async (src) => {
              const blob = await (await fetch(src)).blob();
              const bitmap = await createImageBitmap(blob);
              const canvas = document.createElement('canvas');
              canvas.width = bitmap.width; canvas.height = bitmap.height;
              const ctx = canvas.getContext('2d');
              ctx.drawImage(bitmap, 0, 0);
              const at = (x, y) => [...ctx.getImageData(x, y, 1, 1).data].slice(0, 3);
              return { w: bitmap.width, h: bitmap.height, at: Object.fromEntries(
                [[540, 700], [540, 1500], [60, 60]].map(([x, y]) => [x + ',' + y, at(x, y)])) };
            }""",
            sheet.locator(".cap-shot img").first.get_attribute("src"),
        )
        assert (picture["w"], picture["h"]) == (1080, 1920)
        title_bar = picture["at"]["540,700"]  # inside the screen's blue title bar at 2x
        assert title_bar[2] > 150 and title_bar[0] < 80, title_bar
        assert picture["at"]["60,60"][2] < 60  # outside the screen: the dark bench
        # The outline's top edge is the screen's top edge (649 px) to within a few pixels.
        assert abs(float(shot["sy"]) - 649) < 8, shot
        assert not errors, errors
    finally:
        page.close()


# -- zoom by pinch, focus by tap --


def pinch(page, centre, start, end, steps=6):
    """Two fingers on the page at `centre`, `start` px either side of it, moving to `end` px (CDP touch points)."""
    cdp = page.context.new_cdp_session(page)
    cx, cy = centre

    def points(spread):
        return [{"x": cx - spread, "y": cy, "id": 1}, {"x": cx + spread, "y": cy, "id": 2}]

    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": points(start)})
    for step in range(1, steps + 1):
        spread = start + (end - start) * step / steps
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": points(spread)})
        page.wait_for_timeout(40)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    cdp.detach()


def test_pinching_the_frame_zooms_the_camera_and_remembers_where_it_ended(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        frame = box_of(page, ".cap-frame")
        centre = (frame["x"] + frame["width"] / 2, frame["y"] + frame["height"] / 2)
        before = len(applied(page))
        pinch(page, centre, 30, 90)  # fingers three times as far apart: 2x becomes about 6x
        zoom = float(page.locator(".cap-frame").get_attribute("data-zoom"))
        assert 5 <= zoom <= 7, zoom
        expect(sheet.locator(".cap-readout")).to_have_text(f"{zoom:.1f}×")
        zooms = [one["zoom"] for one in applied(page)[before:] if "zoom" in one]
        assert zooms and abs(zooms[-1] - zoom) < 0.06, (zooms, zoom)  # the camera was given the zoom, not just the page
        assert zooms == sorted(zooms)  # the fingers only spread
        assert abs(float(page.evaluate("localStorage.getItem('sdr-workbench.camera.zoom:chrome')")) - zoom) < 0.06
        # And back in: fingers closing bring it down, never below 1x.
        pinch(page, centre, 90, 10)
        assert float(page.locator(".cap-frame").get_attribute("data-zoom")) < 2
        assert not errors, errors
    finally:
        page.close()


def test_tapping_the_frame_focuses_there_and_goes_back_to_continuous(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        frame = box_of(page, ".cap-frame")
        before = len(applied(page))
        page.touchscreen.tap(frame["x"] + 0.3 * frame["width"], frame["y"] + 0.6 * frame["height"])
        expect(sheet.locator(".cap-readout")).to_contain_text("focus ✓", timeout=5000)
        expect(sheet.locator(".cap-ring")).to_have_count(1)
        taken = applied(page)[before:]
        point = taken[0]["pointsOfInterest"][0]
        # The 1080 x 1920 picture fills the frame by width, so the frame shows its middle: 0.6 down is 0.546 down.
        assert abs(point["x"] - 0.3) < 0.01 and abs(point["y"] - 0.546) < 0.01, point
        assert taken[1] == {"focusMode": "single-shot"}
        for _ in range(50):  # 1.5 s after the tap the camera goes back to continuous focus
            if applied(page)[-1] == {"focusMode": "continuous"}:
                break
            page.wait_for_timeout(100)
        assert applied(page)[-1] == {"focusMode": "continuous"}, applied(page)[before:]
        expect(sheet.locator(".cap-ring")).to_have_count(0, timeout=3000)
        assert not errors, errors
    finally:
        page.close()


# -- Submit log and the shots still waiting to send --


def test_a_failed_submit_log_says_why_on_the_review_sheet(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page, quiet=(lambda error: error.startswith("HTTP 422 ") and "/input" in error,))
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        capture(page)
        expect(sheet.locator(".cap-log-head")).to_contain_text("4 rows", timeout=20_000)
        sheet.get_by_role("button", name="Review").click()
        review = page.get_by_role("dialog", name="Review sheet")
        expect(review).to_be_visible()
        words = "A new screen arrived; check it, then submit"
        page.route(
            "**/input",
            lambda route: route.fulfill(status=422, content_type="application/json", body=json.dumps({"error": words})),
        )
        review.get_by_role("button", name="Submit log").click()
        # The message is on the sheet the owner is looking at, not behind it.
        alert = review.get_by_role("alert").filter(has_text=words)
        expect(alert).to_be_visible(timeout=10_000)
        assert page.evaluate(
            "(node) => { const r = node.getBoundingClientRect(); const hit = document.elementFromPoint(r.x + 4, r.y + r.height / 2);"
            " return Boolean(hit && node.contains(hit)); }",
            alert.element_handle(),
        )
        expect(review.get_by_role("button", name="Submit log")).to_be_enabled()
        # Pressing again clears the line first; the server then answers properly and the step finishes.
        page.unroute("**/input")
        review.get_by_role("button", name="Submit log").click()
        expect(review).to_have_count(0, timeout=15_000)
        expect(page.get_by_role("region", name="Run steps")).to_contain_text("Run complete", timeout=15_000)
        assert not errors, errors
    finally:
        page.close()


def test_submit_log_sends_the_shots_still_waiting_first(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page, quiet=(lambda error: "net::ERR_FAILED" in error,))
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        capture(page)
        expect(sheet.locator(".cap-log-head")).to_contain_text("4 rows", timeout=20_000)
        page.route("**/shots?*", lambda route: route.abort())
        capture(page)
        expect(sheet.locator(".cap-shot-sending")).to_have_count(1, timeout=10_000)
        sheet.get_by_role("button", name="Review").click()
        review = page.get_by_role("dialog", name="Review sheet")
        expect(review.locator(".rev-unsent")).to_contain_text("1 screen is waiting to send")
        # The connection is still down: Submit log says so and does not send the log.
        review.get_by_role("button", name="Submit log").click()
        expect(review.get_by_role("alert").filter(has_text="1 screen has not been sent yet")).to_be_visible(
            timeout=10_000
        )
        expect(review).to_be_visible()
        assert not [item for item in server.api("GET", "/api/runs/current/steps")["inputs"] if item.get("values")]
        # The connection is back: the same press sends the screen first, then the log, and nothing is refused.
        page.unroute("**/shots?*")
        review.get_by_role("button", name="Submit log").click()
        expect(review).to_have_count(0, timeout=20_000)
        expect(page.get_by_role("region", name="Run steps")).to_contain_text("Run complete", timeout=15_000)
        log = run_log(server)
        saved = next(item for item in server.api("GET", "/api/runs/current/steps")["inputs"] if item.get("values"))
        assert saved["screens"]["log"]["shots"] == ["s01", "s02"], (
            saved
        )  # the late screen is in the log it was sent with
        assert len([line for line in log.splitlines() if line.strip()]) == 4, (
            log
        )  # both screens show the same four rows
        assert page.locator(".cap-notice").count() == 0
        assert not [error for error in errors if "409" in error], errors
        assert not errors, errors
    finally:
        page.close()


# -- the upload queue: the edges --


def test_a_stalled_upload_is_given_up_so_the_next_shot_is_not_stuck_behind_it(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page, quiet=(lambda error: "net::ERR_FAILED" in error,))
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        page.evaluate("import('/static/views/screen-shared.js').then((module) => { module.limits.uploadMs = 600; })")
        held = []

        def stall_first(route):
            if not held:
                held.append(route)  # the Wi-Fi is up but nothing comes back: never answered
            else:
                route.continue_()

        page.route("**/shots?*", stall_first)
        capture(page)
        capture(page)
        expect(sheet.locator(".cap-shot-sending")).to_have_count(2, timeout=10_000)
        # Without a limit the first request would hold the queue for as long as the browser waits.
        expect(sheet.locator(".cap-shot-range")).to_have_count(2, timeout=15_000)
        expect(sheet.locator(".cap-shot-sending")).to_have_count(0)
        assert not errors, errors
    finally:
        page.close()


def test_a_kept_answer_still_sends_the_other_waiting_shots_of_the_step(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(
            page,
            quiet=(
                lambda error: "net::ERR_FAILED" in error,
                lambda error: error.startswith("HTTP 409 ") and "/shots" in error,
            ),
        )
        uploads = record_uploads(page)
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        # One handler for the whole test: swapping handlers (unroute, then route) leaves a gap in which a shot retry
        # reaches the real server and is never answered "kept".
        mode = {"kept": False}
        answered = []

        def shots(route):
            if not mode["kept"]:
                route.abort()
                return
            answered.append(route.request.url)
            route.fulfill(
                status=409,
                content_type="application/json",
                body=json.dumps({"error": "This step is finished.", "stale": True, "kept": True}),
            )

        page.route("**/shots?*", shots)
        capture(page)
        capture(page)
        expect(sheet.locator(".cap-shot-sending")).to_have_count(2, timeout=10_000)
        sent = len(uploads)
        mode["kept"] = True
        expect(sheet).to_have_count(0, timeout=15_000)
        expect(page.get_by_role("region", name="Run steps").locator(".cap-notice")).to_contain_text(KEPT)
        for _ in range(150):  # the second screen is sent on, not thrown away unasked
            if len(answered) >= 2:
                break
            page.wait_for_timeout(100)
        assert len(answered) >= 2 and len(uploads) >= sent + 2, (answered, uploads)
        assert not errors, errors
    finally:
        page.close()


def test_clear_waits_for_a_shot_on_its_way_so_nothing_is_left_behind(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page)
        _, sheet = open_sheet(page, server)
        wait_ready(page)
        held = []
        page.route("**/shots?*", lambda route: held.append(route))  # the upload is on its way and not answered yet
        capture(page)
        expect(sheet.locator(".cap-shot-sending")).to_have_count(1, timeout=10_000)
        sheet.get_by_role("button", name="Clear…").click()
        sheet.get_by_role("button", name="Clear 1?").click()
        page.wait_for_timeout(500)
        assert held, "the upload never left"
        held[0].continue_()  # the server stores it; the Clear has to come after
        page.unroute("**/shots?*")
        page.wait_for_timeout(2500)
        expect(sheet.locator(".cap-shot-range")).to_have_count(0)
        expect(sheet.locator(".cap-shot-sending")).to_have_count(0)
        expect(sheet.locator(".cap-log-head")).to_contain_text("0 rows")
        assert not errors, errors
    finally:
        page.close()


def test_undo_does_not_bring_back_a_shot_whose_answer_was_lost(browser, server):
    page = phone_page(browser)
    try:
        errors = watch(page, quiet=(lambda error: "net::ERR_FAILED" in error,))
        _, sheet = open_sheet(page, server)
        wait_ready(page)

        def store_then_lose_the_answer(route):
            route.fetch()  # the server keeps the shot ...
            route.abort()  # ... and the phone never hears

        page.route("**/shots?*", store_then_lose_the_answer)
        capture(page)
        expect(sheet.locator(".cap-shot-range")).to_have_count(1, timeout=20_000)  # the draft shows it all the same
        sheet.get_by_role("button", name="Undo last").click()
        expect(sheet.locator(".cap-shot-range")).to_have_count(0, timeout=10_000)
        page.unroute("**/shots?*")
        page.wait_for_timeout(4500)  # past the retry
        expect(sheet.locator(".cap-shot-range")).to_have_count(0)
        expect(sheet.locator(".cap-shot-sending")).to_have_count(0)
        assert not errors, errors
    finally:
        page.close()
