import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import (
    TAKE3_RECORD_CAP,
    _scene_projects,
    action_card_scene,
    cards_drawn,
    cards_scene,
    open_eye_keyup,
    open_shell,
    start_demo_timeline,
    start_server,
    take3_iq,
    watch_errors,
)

pytestmark = pytest.mark.e2e

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}

# The modal's canvas holds more than one colour (a drawn plot, not a blank bitmap).
DRAWN_JS = """() => {
  const c = document.querySelector("dialog[open] canvas");
  if (!c || c.width < 4) return false;
  const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
  const seen = new Set();
  for (let i = 0; i < d.length; i += 4) { seen.add(d[i] << 16 | d[i + 1] << 8 | d[i + 2]); if (seen.size > 3) return true; }
  return false;
}"""


def modal(page):
    return page.get_by_role("dialog")


def width(locator):
    return locator.evaluate("node => node.getBoundingClientRect().width")


def test_a_card_plot_opens_larger_redrawn_and_the_arrows_step_between_the_cards_figures(browser, tmp_path):
    with start_server(projects=_scene_projects("cards", tmp_path)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            cards_scene(page, server)
            demo = page.locator('.inspector [data-analyser="card_demo"]')
            plot = demo.locator('.acard-plot[data-series="response"]')
            small = width(plot.locator("canvas"))
            # Clicking the figure opens it; the title and subtitle name the figure, the analyser and the key-up.
            plot.locator("canvas").click()
            expect(modal(page)).to_be_visible()
            expect(modal(page).get_by_role("heading", name="response")).to_be_visible()
            expect(modal(page)).to_contain_text("card_demo · key-up")
            page.wait_for_function(DRAWN_JS)
            assert width(modal(page).locator("canvas")) > small * 1.8
            # The card's figures in page order: two plots and a density, then two pictures; the arrows step through.
            count = demo.locator("[data-enlarge]").count()
            assert count >= 4, count
            expect(modal(page).locator(".figure-count")).to_contain_text(f" of {count}")
            first = modal(page).get_by_role("heading").inner_text()
            page.keyboard.press("ArrowRight")
            assert modal(page).get_by_role("heading").inner_text() != first
            page.keyboard.press("ArrowLeft")
            expect(modal(page).get_by_role("heading")).to_have_text(first)
            # A picture shows an <img> with the original beside it.
            while modal(page).locator("img").count() == 0:
                page.keyboard.press("ArrowRight")
            expect(modal(page).get_by_role("link", name="Open original")).to_have_attribute(
                "href", re.compile(r"api/.+\.(png|svg)")
            )
            assert modal(page).locator("img").evaluate("node => node.complete && node.naturalWidth > 0")
            # Esc closes it and focus goes back to the figure's enlarge button.
            page.keyboard.press("Escape")
            expect(modal(page)).to_have_count(0)
            expect(page.locator(":focus")).to_have_attribute("aria-label", "Enlarge response")
            assert not errors
        finally:
            page.close()


def test_the_enlarge_button_opens_by_keyboard_and_a_backdrop_click_closes(browser, tmp_path):
    with start_server(projects=_scene_projects("cards", tmp_path)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            open_shell(page, server)
            cards_scene(page, server)
            cards_drawn(page)
            button = page.locator('.inspector [data-analyser="card_demo"] .enlarge').first
            button.focus()
            page.keyboard.press("Enter")
            expect(modal(page)).to_be_visible()
            page.mouse.click(5, 5)  # on the backdrop
            expect(modal(page)).to_have_count(0)
            expect(button).to_be_focused()
        finally:
            page.close()


def test_an_open_modal_keeps_enter_s_and_r_from_the_run_column_behind_it(browser):
    with start_server() as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            open_shell(page, server)
            card = start_demo_timeline(page, server)
            expect(card).to_contain_text("Radio A is the transmitter")
            # The page's own dialog opened empty is enough: the Bench keys look for any open <dialog>.
            page.evaluate("document.querySelector('dialog.figure-dialog').showModal()")
            for key in ("Enter", "s", "r", "Enter"):
                page.keyboard.press(key)
            page.evaluate("document.querySelector('dialog.figure-dialog').close()")
            page.wait_for_timeout(500)
            expect(card).to_contain_text("Radio A is the transmitter")
            # With it closed again, Enter does advance the step.
            page.keyboard.press("Enter")
            expect(card.get_by_text("Radio A is the transmitter")).to_have_count(0)
        finally:
            page.close()


def test_the_eye_cards_figures_open_larger_and_the_phone_gets_a_full_screen_modal(browser, tmp_path):
    with start_server(demo_iq=take3_iq(tmp_path / "take3.u8")) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            card = open_eye_keyup(page, server, 0, canvases=5, cap=TAKE3_RECORD_CAP)
            response = card.locator("figure.eye-plot", has_text="H(f)")
            small = width(response.locator("canvas"))
            card.get_by_role("button", name="Enlarge H(f), the FM path").click()
            expect(modal(page).get_by_role("heading", name="H(f), the FM path")).to_be_visible()
            expect(modal(page)).to_contain_text("m17 · key-up")
            page.wait_for_function(DRAWN_JS)
            assert width(modal(page).locator("canvas")) > small * 1.5
            # Three eyes, the histogram and H(f): five figures, stepped in page order.
            expect(modal(page).locator(".figure-count")).to_have_text("5 of 5")
            page.keyboard.press("ArrowLeft")
            expect(modal(page).get_by_role("heading")).to_have_text("Symbol histogram (matched)")
            page.keyboard.press("Escape")
            expect(modal(page)).to_have_count(0)
            assert not errors
        finally:
            page.close()
        phone = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
        try:
            open_shell(phone, server)
            card = open_eye_keyup(phone, server, 0, canvases=3, cap=TAKE3_RECORD_CAP)
            card.get_by_role("button", name="Enlarge H(f), the FM path").click()
            expect(modal(phone)).to_be_visible()
            box = modal(phone).bounding_box()
            assert box["width"] >= PHONE["width"] - 1 and box["height"] >= PHONE["height"] - 1, box
            phone.get_by_role("button", name="Close").last.click()
            expect(modal(phone)).to_have_count(0)
        finally:
            phone.close()


def test_a_results_action_picture_opens_in_the_modal(browser):
    with start_server() as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            open_shell(page, server)
            action_card_scene(page, server)
            card = page.locator('[data-analyser="demo_chain"]')
            card.get_by_role("button", name="Enlarge demo_chain/response.png").click()
            expect(modal(page).get_by_role("heading", name="response.png")).to_be_visible()
            assert modal(page).locator("img").evaluate("node => node.complete && node.naturalWidth > 0")
            page.keyboard.press("Escape")
            expect(modal(page)).to_have_count(0)
        finally:
            page.close()


def test_space_does_not_play_the_inspector_audio_while_a_figure_is_open(browser, tmp_path):
    with start_server(projects=_scene_projects("cards", tmp_path)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            open_shell(page, server)
            cards_scene(page, server)
            page.evaluate(
                "window.__plays = 0; for (const a of document.querySelectorAll('.inspector audio')) a.addEventListener('play', () => window.__plays++)"
            )
            page.locator('.inspector [data-analyser="card_demo"] .acard-plot canvas').first.click()
            expect(modal(page)).to_be_visible()
            page.evaluate("document.activeElement && document.activeElement.blur()")
            page.keyboard.press("Space")
            page.wait_for_timeout(400)
            assert page.evaluate("window.__plays") == 0
            page.keyboard.press("Escape")
            expect(modal(page)).to_have_count(0)
            page.evaluate("document.activeElement && document.activeElement.blur()")
            page.keyboard.press("Space")  # with the modal closed the same key plays the clip
            page.wait_for_function("() => window.__plays > 0")
        finally:
            page.close()


# --- pinch, pan, double-tap and Reset inside the modal (a phone) -------------------------------------------------


def _touch(cdp, kind, points):
    cdp.send(
        "Input.dispatchTouchEvent",
        {"type": kind, "touchPoints": [{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(points)]},
    )


def _pinch(cdp, centre, start, end, steps=8):
    (cx, cy) = centre
    _touch(cdp, "touchStart", [(cx - start, cy), (cx + start, cy)])
    for i in range(1, steps + 1):
        gap = start + (end - start) * i / steps
        _touch(cdp, "touchMove", [(cx - gap, cy), (cx + gap, cy)])
    _touch(cdp, "touchEnd", [])


def _drag(cdp, a, b, steps=8):
    _touch(cdp, "touchStart", [a])
    for i in range(1, steps + 1):
        _touch(cdp, "touchMove", [(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps)])
    _touch(cdp, "touchEnd", [])


def _tap(cdp, point):
    _touch(cdp, "touchStart", [point])
    _touch(cdp, "touchEnd", [])


def _rects(page):
    return page.evaluate(
        """() => {
          const s = document.querySelector('.figure-stage').getBoundingClientRect();
          const c = document.querySelector('.figure-stage canvas, .figure-stage img').getBoundingClientRect();
          return {sl: s.left, sr: s.right, st: s.top, sb: s.bottom, cl: c.left, cr: c.right, ct: c.top, cb: c.bottom, w: c.width,
                  scale: window.visualViewport.scale, back: document.querySelector('.figure-stage canvas')?.width ?? 0};
        }"""
    )


def test_pinch_pan_double_tap_and_reset_stay_inside_the_modal_on_a_phone(browser, tmp_path):
    with start_server(projects=_scene_projects("cards", tmp_path)) as server:
        page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            cards_scene(page, server)
            plot = page.locator('.inspector [data-analyser="card_demo"] .acard-plot[data-series="response"]')
            plot.get_by_role("button", name="Enlarge response").click()
            expect(modal(page)).to_be_visible()
            page.wait_for_function(DRAWN_JS)
            # Held upright, the plot uses the height: taller than wide, not a landscape band.
            fit = _rects(page)
            assert fit["cb"] - fit["ct"] > fit["w"], fit
            assert (fit["sb"] - fit["st"]) - (fit["cb"] - fit["ct"]) < 8, fit
            assert page.locator(".figure-reset").count() == 0
            cdp = page.context.new_cdp_session(page)
            centre = ((fit["sl"] + fit["sr"]) / 2, (fit["st"] + fit["sb"]) / 2)
            _pinch(cdp, centre, 40, 110)
            expect(page.get_by_role("button", name="Reset")).to_be_visible()
            zoomed = _rects(page)
            assert zoomed["w"] > fit["w"] * 2, (fit, zoomed)
            assert zoomed["scale"] == 1, "the page itself zoomed"
            # The plot was redrawn at the zoomed size: its backing store grew.
            page.wait_for_function(
                "(back) => document.querySelector('.figure-stage canvas').width > back * 1.5", arg=fit["back"]
            )
            # Panning far one way stops at the plot's edge: the stage stays covered.
            _drag(cdp, (centre[0] - 100, centre[1]), (centre[0] + 140, centre[1] + 200))
            _drag(cdp, (centre[0] - 100, centre[1]), (centre[0] + 140, centre[1] + 200))
            panned = _rects(page)
            assert panned["cl"] <= panned["sl"] + 1 and panned["cr"] >= panned["sr"] - 1, panned
            assert panned["ct"] <= panned["st"] + 1 and panned["cb"] >= panned["sb"] - 1, panned
            assert panned["scale"] == 1
            # A horizontal drag while zoomed pans; it did not step to the next figure.
            expect(modal(page).locator(".figure-count")).to_contain_text("1 of")
            # Double-tap goes back to fit, again goes in to 2.5x at the tap.
            _tap(cdp, centre)
            _tap(cdp, centre)
            page.wait_for_function("() => !document.querySelector('.figure-reset')")
            assert abs(_rects(page)["w"] - fit["w"]) < 2
            _tap(cdp, centre)
            _tap(cdp, centre)
            expect(page.get_by_role("button", name="Reset")).to_be_visible()
            assert abs(_rects(page)["w"] / fit["w"] - 2.5) < 0.15
            page.get_by_role("button", name="Reset").click()
            expect(page.get_by_role("button", name="Reset")).to_have_count(0)
            assert abs(_rects(page)["w"] - fit["w"]) < 2
            # Stepping to another figure starts at fit again.
            _pinch(cdp, centre, 40, 100)
            expect(page.get_by_role("button", name="Reset")).to_be_visible()
            page.get_by_role("button", name="Next figure").click()
            expect(page.get_by_role("button", name="Reset")).to_have_count(0)
            assert not errors
        finally:
            page.close()


def _big_png(width=3000, height=2000):
    import struct
    import zlib

    row = b"\x00" + bytes((x * 255 // width) % 256 for x in range(width) for _ in range(3))
    raw = row * height

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 1))
        + chunk(b"IEND", b"")
    )


def test_a_picture_from_anywhere_zooms_to_twice_its_size_and_only_ctrl_wheel_zooms_on_a_desktop(browser):
    with start_server() as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            page.route("**/big-picture.png", lambda route: route.fulfill(body=_big_png(), content_type="image/png"))
            open_shell(page, server)
            page.evaluate(
                """async () => {
                  const { openFigureImage } = await import("/static/views/figure-modal.js");
                  openFigureImage({ src: "/big-picture.png", title: "A big picture", subtitle: "from elsewhere" });
                }"""
            )
            expect(modal(page).get_by_role("heading", name="A big picture")).to_be_visible()
            page.wait_for_function("() => document.querySelector('.figure-stage img').complete")
            fit = _rects(page)
            page.mouse.move(720, 450)
            page.mouse.wheel(0, -400)  # a plain wheel never zooms
            page.wait_for_timeout(300)
            assert abs(_rects(page)["w"] - fit["w"]) < 1
            page.keyboard.down("Control")
            page.mouse.wheel(0, -2000)
            page.keyboard.up("Control")
            page.wait_for_function("() => document.querySelector('.figure-reset')")
            zoomed = _rects(page)
            # At most twice the picture's own size: 6000 px wide.
            assert fit["w"] < zoomed["w"] <= 6010, (fit, zoomed)
            assert zoomed["cl"] <= zoomed["sl"] + 1 and zoomed["cr"] >= zoomed["sr"] - 1
            page.mouse.move(720, 450)
            page.mouse.down()
            page.mouse.move(2000, 450, steps=6)  # a drag far past the edge stays clamped
            page.mouse.up()
            panned = _rects(page)
            assert panned["cl"] <= panned["sl"] + 1 and panned["cr"] >= panned["sr"] - 1
            page.get_by_role("button", name="Reset").click()
            assert abs(_rects(page)["w"] - fit["w"]) < 1
        finally:
            page.close()
