import json
import re
import subprocess

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import (
    _scene_projects,
    card_error_scene,
    card_stale_scene,
    cards_drawn,
    cards_scene,
    frame_row,
    inspect_keyup,
    open_cards_keyup,
    open_shell,
    record_and_show,
    start_server,
    watch_errors,
)

pytestmark = pytest.mark.e2e

DESKTOP = {"width": 1440, "height": 900}
CUSTOM_LANE_JS = "document.querySelector('.lanes .lane-custom canvas').toDataURL()"


def card(page, name):
    return page.locator(f'.inspector [data-analyser="{name}"]')


def test_every_result_renders_a_card_and_an_error_card_sits_beside_ok_ones(browser, tmp_path):
    with start_server(projects=_scene_projects("card-error", tmp_path)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            card_error_scene(page, server)  # opens the frame's key-up with every lane drawn (the helper waits for 7)
            for name in ("levels", "fsk2", "spectra", "audio"):
                expect(card(page, name)).to_have_attribute("data-status", "ok")
                expect(card(page, name).locator(".badge-builtin")).to_have_text("built-in")
            expect(card(page, "card_demo")).to_have_attribute("data-status", "ok")
            expect(card(page, "card_demo").locator(".badge-custom")).to_have_text("custom")
            expect(card(page, "fsk_frame_timing")).to_have_attribute("data-status", "ok")
            expect(card(page, "lab_check")).to_have_attribute("data-status", "error")
            assert page.locator(".inspector .lanes canvas").count() == 7
            # The error card holds its message and log, and the page around it is intact.
            expect(card(page, "lab_check").locator(".acard-tail")).to_contain_text("lab-table.json")
            expect(page.get_by_role("region", name="Decode")).to_contain_text("MM9PDY TEST")
            assert not errors
        finally:
            page.close()


def test_card_values_plots_images_table_and_notes(browser, tmp_path):
    with start_server(projects=_scene_projects("cards", tmp_path)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            cards_scene(page, server)
            demo = card(page, "card_demo")
            expect(demo.locator("tr", has_text="peak_level").locator("td")).to_contain_text("counts")
            expect(demo.locator("tr", has_text="settled").locator(".chip-on")).to_have_text("yes")
            expect(demo.locator("tr", has_text="clipping").locator(".chip-off")).to_have_text("no")
            # The lane series is on the shared axis, the x-y series is a plot on the card.
            expect(demo.locator('.acard-plot[data-series="response"] canvas')).to_have_attribute(
                "aria-label", "response: dB against kHz"
            )
            expect(demo.locator('.acard-plot[data-series="level"]')).to_have_count(0)
            expect(demo.locator(".acard-table tbody tr")).to_have_count(3)
            # The plug-in's own density is drawn: many distinct colours on its canvas.
            colours = page.evaluate(
                """() => {
                  const c = document.querySelector('.inspector [data-density="spread"] canvas');
                  const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
                  const seen = new Set();
                  for (let i = 0; i < d.length; i += 4) seen.add(d[i] << 16 | d[i + 1] << 8 | d[i + 2]);
                  return seen.size;
                }"""
            )
            assert colours > 20, colours
            expect(demo.locator(".acard-notes .badge-inferred")).to_have_text("inferred")
            expect(demo.locator(".acard-verdict")).to_have_attribute(
                "title", "gain falls 14 dB by 3 kHz; at most 10 dB wanted"
            )
            # Click an image to open it in the figure modal; Esc closes it.
            image = demo.locator(".acard-image").first
            image.locator("button").click()
            expect(page.get_by_role("dialog")).to_be_visible()
            page.keyboard.press("Escape")
            expect(page.get_by_role("dialog")).to_have_count(0)
            # A built-in is one line, with its values on demand.
            levels = card(page, "levels")
            expect(levels.locator(".acard-values")).to_have_count(0)
            levels.locator("summary").click()
            expect(levels.locator(".acard-values")).to_be_visible()
            assert not errors
        finally:
            page.close()


def test_re_run_on_the_error_card_after_fixing_the_file_makes_a_new_revision_and_the_card_turns_ok(browser, tmp_path):
    folder = _scene_projects("card-error", tmp_path)[0]
    with start_server(projects=(folder,)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            card_error_scene(page, server)
            first = page.evaluate("document.querySelector('.inspector').dataset.rev")
            (folder / "data").mkdir(exist_ok=True)
            (folder / "data" / "lab-table.json").write_text(json.dumps({"rows": [1, 2, 3]}), encoding="utf-8")
            card(page, "lab_check").get_by_role("button", name="Re-run").click()
            # Progress is on the card, and the card does not change until Show is pressed.
            expect(card(page, "lab_check").locator(".acard-progress")).to_contain_text("Queued")
            toast = page.get_by_role("status").filter(has_text="Results updated")
            expect(toast).to_be_visible(timeout=30_000)
            expect(card(page, "lab_check")).to_have_attribute("data-status", "error")
            assert page.evaluate("document.querySelector('.inspector').dataset.rev") == first
            toast.get_by_role("button", name="Show").click()
            expect(card(page, "lab_check")).to_have_attribute("data-status", "ok", timeout=15_000)
            assert page.evaluate("document.querySelector('.inspector').dataset.rev") != first
            expect(card(page, "card_demo")).to_have_attribute("data-status", "ok")
            assert not errors
        finally:
            page.close()


def test_a_stale_card_says_why_and_keeps_its_old_values(browser, tmp_path):
    folder = _scene_projects("card-stale", tmp_path)[0]
    with start_server(projects=(folder,)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            card_stale_scene(page, server, folder)
            stale = card(page, "card_demo")
            expect(stale.locator(".acard-status")).to_have_text("STALE")
            expect(stale.locator(".acard-stale")).to_have_text(
                "STALE file changed but VERSION was not bumped: re-run this analyser"
            )
            expect(stale.locator("tr", has_text="peak_level")).to_be_visible()
            assert not errors
        finally:
            page.close()


def test_an_svg_image_is_only_ever_an_img_and_is_served_under_a_locked_down_policy(browser, tmp_path):
    with start_server(projects=_scene_projects("cards", tmp_path)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            open_shell(page, server)
            cards_scene(page, server)
            svg = card(page, "card_demo").locator('img[src$="trend.svg"]')
            expect(svg).to_have_count(1)
            assert page.locator(".inspector svg").count() == 0, "an SVG is never inlined"
            assert page.evaluate("document.querySelector('.inspector img[src$=\"trend.svg\"]').naturalWidth") > 0
            headers = page.evaluate(
                """async () => {
                  const src = document.querySelector('.inspector img[src$="trend.svg"]').getAttribute("src");
                  const response = await fetch(src);
                  return {type: response.headers.get("content-type"), csp: response.headers.get("content-security-policy")};
                }"""
            )
            assert headers == {"type": "image/svg+xml", "csp": "default-src 'none'; style-src 'unsafe-inline'"}
        finally:
            page.close()


def test_a_plug_in_lane_is_on_the_shared_axis_and_zooms_with_the_others(browser, tmp_path):
    with start_server(projects=_scene_projects("cards", tmp_path)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            results, lanes = open_cards_keyup(page, server)
            inspect_keyup(page, results, frame_row(results), lanes)
            custom = page.locator(".inspector .lanes .lane-custom")
            expect(custom.locator(".lane-label strong")).to_have_text("card_demo")
            expect(custom.locator(".lane-label span")).to_contain_text("level")
            order = page.evaluate(
                "[...document.querySelectorAll('.inspector .lanes .lane')].map((lane) => lane.className.split(' ')[1])"
            )
            assert order[-2:] == ["lane-custom", "lane-axis"], "after the built-in lanes, before the time axis"
            before = page.evaluate(CUSTOM_LANE_JS)
            box = page.locator(".inspector .lanes").bounding_box()
            page.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + 40)
            page.keyboard.down("Control")
            page.mouse.wheel(0, -600)
            page.keyboard.up("Control")
            expect(page.get_by_role("button", name="Reset zoom")).to_be_visible()
            page.wait_for_function(f"() => ({CUSTOM_LANE_JS}) !== {json.dumps(before)}")
            cards_drawn(page)
            assert not errors
        finally:
            page.close()


def test_the_project_view_shows_each_analysers_last_self_test(browser, tmp_path):
    folder = _scene_projects("cards", tmp_path)[0]
    with start_server(projects=(folder,)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
            open_shell(page, server)
            page.goto(f"{server.base_url}/#/project?section=analysers")
            page.reload()
            demo = page.locator(".project-view li.card", has_text="card_demo")
            expect(demo.locator("[data-selftest]")).to_contain_text(
                "Self-test not run: sdr-workbench selftest uv5r-mini-messaging", timeout=10_000
            )
            done = subprocess.run(
                [*server.cli, "selftest", str(folder)], capture_output=True, text=True, timeout=120, check=False
            )
            assert done.returncode == 0, done.stdout + done.stderr
            page.reload()
            expect(
                page.locator(".project-view li.card", has_text="fsk_frame_timing").locator('[data-selftest="pass"]')
            ).to_contain_text("self-test passed", timeout=10_000)
            assert not errors
        finally:
            page.close()


LONG_LOG = "\n".join(["boom: it broke"] + [f"log line {i}" for i in range(1, 61)])


def _inject_failure(page):
    def patch(route):
        body = route.fetch().json()
        body["results"]["noisy"] = {
            "name": "noisy",
            "version": "1.0.0",
            "source": "plugin",
            "scope": "keyup",
            "status": "error",
            "values": {},
            "units": {},
            "series": [],
            "notes": [],
            "error": LONG_LOG,
        }
        route.fulfill(json=body)

    page.route(re.compile(r"/keyups/\d+$"), patch)


def test_an_error_card_keeps_only_the_last_40_lines_of_the_log(browser, tmp_path):
    with start_server(projects=_scene_projects("cards", tmp_path)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            _inject_failure(page)
            open_shell(page, server)
            results, lanes = open_cards_keyup(page, server)
            inspect_keyup(page, results, frame_row(results), lanes)
            tail = card(page, "noisy").locator(".acard-tail")
            expect(card(page, "noisy").locator("summary")).to_have_text("Last 40 lines of its log")
            lines = tail.inner_text().split("\n")
            assert len(lines) == 40 and lines[-1] == "log line 60" and lines[0] == "log line 21", lines[:2]
        finally:
            page.close()


def test_the_error_tail_is_collapsed_on_a_phone(browser, tmp_path):
    with start_server(projects=_scene_projects("cards", tmp_path)) as server:
        page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        try:
            _inject_failure(page)
            open_shell(page, server)
            server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
            results = record_and_show(page, server, 12)
            frame_row(results).click()
            error = card(page, "noisy").locator(".acard-error")
            expect(error).to_be_visible(timeout=15_000)
            expect(error.locator("details")).not_to_have_attribute("open", "")
            expect(error.locator(".acard-tail")).not_to_be_visible()
            error.locator("summary").click()
            expect(error.locator(".acard-tail")).to_be_visible()
        finally:
            page.close()
