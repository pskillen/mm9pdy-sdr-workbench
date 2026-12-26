import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import (
    EYES_DRAWN_JS,
    TAKE3_RECORD_CAP,
    inspect_keyup,
    open_shell,
    record_and_show,
    start_server,
    take3_iq,
    wait_for_eyes,
    watch_errors,
)
from tests.conftest import FIXTURES

pytestmark = pytest.mark.e2e

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}


@pytest.fixture
def take3_server(tmp_path):
    with start_server(demo_iq=take3_iq(tmp_path / "take3.u8")) as server:
        yield server


@pytest.fixture
def voice_server():
    with start_server(demo_iq=FIXTURES / "uv5r-131941.u8") as server:
        yield server


def card(page, name="M17"):
    return page.get_by_role("region", name=name, exact=True)


def figure(page, key):
    """The matched (alpha 0.5) column of one row of the figures table, as a number."""
    text = card(page).locator(f"tr[data-figure={key}] td.is-matched").inner_text()
    return float(text.replace(",", "").replace("−", "-"))


def figure_for(page, key, view, *, at_2400=False):
    """One row of the figures table in the column of the view named `view` (rrc0.2 is the third at 4800 Bd; at
    2400 Bd the standard view is first and plain RRC second), as a number."""
    order = ("standard", "rrc0.2", "raw", "rrc0.5") if at_2400 else ("raw", "rrc0.5", "rrc0.2")
    column = order.index(view) + 1
    text = card(page, "Eye diagram").locator(f"tr[data-figure={key}] td:nth-of-type({column})").inner_text()
    return float(text.replace(",", "").replace("−", "-"))


def open_row(page, server, index, *, seconds=5.2):
    results = record_and_show(page, server, seconds, cap=TAKE3_RECORD_CAP)
    rows = results.locator("tbody tr")
    expect(rows.first).to_be_visible(timeout=10_000)
    inspect_keyup(page, results, rows.nth(index))
    return results, rows


def test_the_burst_shows_three_drawn_eyes_the_figures_and_the_m17_decode(browser, take3_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, take3_server)
        open_row(page, take3_server, 0)
        expect(card(page)).to_be_visible(timeout=10_000)
        # Three eyes, the histogram and H(f): five canvases, each drawn.
        wait_for_eyes(page, 5)
        assert page.evaluate(f"({EYES_DRAWN_JS})()") == [True] * 5
        assert card(page).locator(".eye-view canvas").count() == 3
        # The eye card is the common card shape: name and built-in badge in its header, the eyes as its body.
        expect(card(page).locator(".acard-head .acard-name")).to_have_text("m17")
        expect(card(page).locator(".acard-head .badge-builtin")).to_have_text("built-in")
        assert abs(figure(page, "outer_hz") - 2402) <= 20
        assert abs(figure(page, "inner_hz") - 803) <= 20
        assert abs(figure(page, "eye_open") - 0.98) <= 0.03
        expect(card(page).locator(".eye-headline")).to_contain_text("±2402 / ±803 Hz")
        expect(card(page)).to_contain_text("MM9PDY → @ALL")
        expect(card(page)).to_contain_text("LSF CRC ok")
        expect(card(page).locator(".eye-ber")).to_contain_text("Pre-FEC BER")
        expect(card(page).locator(".eye-ber")).to_have_attribute("title", re.compile("Frames it could not decode"))
        for name in ("Raw eye", "Matched eye, RRC alpha 0.5", "RRC alpha 0.2 eye"):
            expect(card(page).locator(f'canvas[aria-label^="{name}"]')).to_have_count(1)
        expect(card(page, "Eye diagram").locator("[data-block]")).to_have_count(0)
        # The existing inspector counts are untouched by the card.
        assert page.locator(".inspector .tile").count() == 6
        assert page.locator(".inspector .lanes canvas").count() == 6
        assert not errors, errors
    finally:
        page.close()


def test_the_preamble_alone_reads_in_preamble_mode_with_the_t5_rule(browser, take3_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, take3_server)
        open_row(page, take3_server, 1)
        eye = card(page, "Eye diagram")
        expect(eye).to_be_visible(timeout=10_000)
        expect(eye.locator(".eye-mode")).to_have_text("Preamble")
        assert page.locator(".inspector .eye-panel .eye-view").count() == 0
        figures = eye.locator(".eye-preamble-figures")
        expect(figures).to_contain_text("Raw peak")
        expect(figures).to_contain_text("3.49 kHz")
        expect(figures).to_contain_text("2.41 kHz")
        expect(eye.locator(".eye-rule")).to_contain_text("Read the outer deviation from RMS or Matched")
        expect(eye.locator(".eye-rule")).to_contain_text("3.4 kHz")
        expect(eye.locator("[data-block]")).to_have_count(0)
        expect(card(page)).to_have_count(0)
        wait_for_eyes(page, 1, "fsk4")  # the histogram only: no eyes and no H(f)
        assert not errors, errors
    finally:
        page.close()


def test_a_voice_key_up_of_a_voice_project_shows_nothing_about_an_eye(browser, voice_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, voice_server)
        results = record_and_show(page, voice_server, max_s=13)
        rows = results.locator("tbody tr")
        expect(rows).to_have_count(2)
        inspect_keyup(page, results, rows.nth(0))
        expect(page.get_by_role("region", name="Decode")).to_be_visible()
        expect(page.locator(".inspector .eye-panel")).to_have_count(0)
        expect(page.locator(".inspector .eye-skipped")).to_have_count(0)
        assert not errors, errors
    finally:
        page.close()


def test_a_skipped_key_up_gets_one_line_per_relevant_analyser(browser, take3_server):
    page = browser.new_page(viewport=DESKTOP)

    def patch(route):
        body = route.fetch().json()
        body["results"].pop("fsk4")
        body["results"].pop("m17")
        body["skipped"] = {"fsk4": "too short (0.12 s)", "m17": "too short (0.12 s)"}
        route.fulfill(json=body)

    try:
        errors = watch_errors(page)
        page.route(re.compile(r"/keyups/1$"), patch)
        open_shell(page, take3_server)
        open_row(page, take3_server, 0)
        line = page.locator(".inspector .eye-skipped[data-analyser=fsk4]")
        expect(line).to_have_text("Eye: none. Too short (0.12 s).")
        assert line.bounding_box()["height"] < 24  # one line
        expect(page.locator(".eye-skipped[data-analyser=m17]")).to_have_text("M17: none. Too short (0.12 s).")
        expect(page.locator(".inspector .eye-panel")).to_have_count(0)
        assert not errors, errors
    finally:
        page.close()


def test_the_results_list_has_an_eye_column_and_the_m17_decode(browser, take3_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, take3_server)
        results = record_and_show(page, take3_server, 5.2, cap=TAKE3_RECORD_CAP)
        rows = results.locator("tbody tr")
        expect(rows).to_have_count(2, timeout=10_000)
        expect(results.locator("thead th", has_text="Eye")).to_be_visible()
        expect(rows.nth(0).locator("td.eye-cell")).to_have_text(re.compile(r"^±24\d\d / ±80\d · 0\.9\d$"))
        expect(rows.nth(1).locator("td.eye-cell")).to_have_text(re.compile(r"^pre 24\d\d$"))
        expect(rows.nth(1).locator("td.eye-cell")).to_have_attribute("title", re.compile(r"^Preamble: raw peak 3\d{3}"))
        decode = rows.nth(0).locator("td.decode")
        expect(decode).to_contain_text("M17 MM9PDY → @ALL")
        expect(decode).to_have_class(re.compile("decode-ok"))
        expect(rows.nth(1).locator("td.decode")).to_contain_text("FM tone")
        assert not errors, errors
    finally:
        page.close()


def test_a_voice_run_has_a_dash_in_the_eye_column(browser, voice_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        open_shell(page, voice_server)
        results = record_and_show(page, voice_server, max_s=13)
        cells = results.locator("tbody td.eye-cell")
        expect(cells).to_have_count(2)
        expect(cells.nth(0)).to_have_text("—")
        expect(cells.nth(1)).to_have_text("—")
    finally:
        page.close()


def test_the_card_stays_put_until_show_and_then_shows_the_new_revision(browser, take3_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, take3_server)
        open_row(page, take3_server, 0)
        wait_for_eyes(page, 5)
        panel = page.get_by_role("region", name="Inspector", exact=True)
        expect(panel.locator(".inspector")).to_have_attribute("data-rev", "1")
        element = card(page).element_handle()
        before = card(page).inner_text()
        page.get_by_role("region", name="This run", exact=True).get_by_role("button", name="Re-analyse").click()
        toast = page.get_by_role("status").filter(has_text="Results updated (rev 2)")
        expect(toast).to_be_visible(timeout=40_000)
        # Nothing moved: the same card element, the same text, the same revision.
        expect(panel.locator(".inspector")).to_have_attribute("data-rev", "1")
        assert card(page).element_handle().evaluate("(a, b) => a === b", element)
        assert card(page).inner_text() == before
        toast.get_by_role("button", name="Show").click()
        expect(panel.locator(".inspector")).to_have_attribute("data-rev", "2")
        expect(card(page)).to_contain_text("MM9PDY → @ALL", timeout=10_000)
        wait_for_eyes(page, 5)
        assert abs(figure(page, "outer_hz") - 2402) <= 20
        assert not errors, errors
    finally:
        page.close()


def test_the_phone_shows_one_eye_at_a_time_with_a_switch_and_never_scrolls_sideways(browser, take3_server):
    page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(page)
        open_shell(page, take3_server)
        open_row(page, take3_server, 0)
        switch = card(page).get_by_role("radiogroup", name="Eye view")
        switch.scroll_into_view_if_needed()
        expect(switch).to_be_visible()
        wait_for_eyes(page, 3)  # one eye, the histogram and H(f)
        matched = card(page).locator('.eye-view[data-view="rrc0.5"]')
        raw = card(page).locator('.eye-view[data-view="raw"]')
        expect(matched).to_be_visible()
        expect(raw).to_be_hidden()
        assert matched.bounding_box()["width"] > 300
        expect(switch.get_by_role("radio", name="α 0.5")).to_have_attribute("aria-checked", "true")
        switch.get_by_role("radio", name="Raw").click()
        expect(raw).to_be_visible()
        expect(matched).to_be_hidden()
        expect(switch.get_by_role("radio", name="Raw")).to_have_attribute("aria-checked", "true")
        wait_for_eyes(page, 3)  # the raw eye was drawn once it had a size
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert not errors, errors
    finally:
        page.close()


def test_compare_shows_the_eye_rows_with_a_delta_between_an_ideal_and_a_lossy_take(browser, tmp_path):
    iq = tmp_path / "take3.u8"
    with start_server(demo_iq=take3_iq(iq)) as server:
        ideal = server.record_run(5.2, "Ideal path")
        take3_iq(iq, lossy=True)
        lossy = server.record_run(5.2, "Lossy path")
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            ref = lambda row: f"{row['project']}/{row['id']}/{row['current_rev']}/1"
            page.evaluate("hash => { location.hash = hash; }", f"#/compare?a={ref(ideal)}&b={ref(lossy)}")
            numbers = page.get_by_role("region", name="Numbers")
            expect(numbers.locator("tr[data-metric=eye_open]")).to_be_visible(timeout=15_000)
            for key in ("eye_outer_hz", "eye_inner_hz", "eye_ratio", "eye_open", "eye_snr_db", "ber_est"):
                expect(numbers.locator(f"tr[data-metric={key}]")).to_have_count(1)
            line = numbers.locator("tr[data-metric=eye_open]")
            a, b, delta = (line.locator(f".cell-{part}").inner_text() for part in ("a", "b", "delta"))
            assert float(a.split()[0]) == pytest.approx(0.98, abs=0.03)
            assert float(b.split()[0]) == pytest.approx(0.25, abs=0.06)
            assert float(delta.split()[0].replace("−", "-")) == pytest.approx(-0.73, abs=0.06)
            assert not errors, errors
        finally:
            page.close()


def test_a_narrow_inspector_shows_one_wide_eye_with_the_switch(browser, take3_server):
    page = browser.new_page(viewport={"width": 1000, "height": 800})
    try:
        errors = watch_errors(page)
        open_shell(page, take3_server)
        open_row(page, take3_server, 0)
        switch = card(page).get_by_role("radiogroup", name="Eye view")
        expect(switch).to_be_visible(timeout=10_000)
        matched = card(page).locator('.eye-view[data-view="rrc0.5"] canvas')
        expect(matched).to_be_visible()
        assert matched.bounding_box()["width"] >= 200
        expect(card(page).locator('.eye-view[data-view="raw"]')).to_be_hidden()
        wait_for_eyes(page, 3)
        assert not errors, errors
    finally:
        page.close()


def test_the_eye_switch_moves_with_the_arrow_keys(browser, take3_server):
    page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
    try:
        open_shell(page, take3_server)
        open_row(page, take3_server, 0)
        switch = card(page).get_by_role("radiogroup", name="Eye view")
        switch.get_by_role("radio", name="α 0.5").focus()
        page.keyboard.press("ArrowRight")
        expect(switch.get_by_role("radio", name="α 0.2")).to_have_attribute("aria-checked", "true")
        expect(switch.get_by_role("radio", name="α 0.2")).to_be_focused()
        page.keyboard.press("ArrowLeft")
        page.keyboard.press("ArrowLeft")
        expect(switch.get_by_role("radio", name="Raw")).to_have_attribute("aria-checked", "true")
        assert switch.locator("button[tabindex='0']").count() == 1
    finally:
        page.close()


@pytest.mark.parametrize(
    "fsk4",
    [
        {
            "status": "error",
            "values": {},
            "notes": ["The eye analysis failed: no usable symbols"],
            "error": 'File "fsk4.py", line 9, in run\nValueError: bad',
            "version": "2.0.0",
        },
        {
            "status": "error",
            "values": {},
            "notes": ["The eye analysis failed: no usable symbols"],
            "error": 'File "fsk4.py", line 9, in run\nValueError: bad',
            "version": "1.5.0",
        },
        {"status": "ok"},
    ],
)
def test_a_failed_or_empty_fsk4_result_shows_a_short_card_and_the_page_survives(browser, take3_server, fsk4):
    page = browser.new_page(viewport=DESKTOP)

    def patch(route):
        body = route.fetch().json()
        body["results"]["fsk4"] = {"name": "fsk4", **fsk4}
        route.fulfill(json=body)

    try:
        errors = watch_errors(page)
        page.route(re.compile(r"/keyups/1$"), patch)
        open_shell(page, take3_server)
        open_row(page, take3_server, 0)
        expect(card(page, "Eye diagram")).to_be_visible(timeout=10_000)
        expect(card(page, "Eye diagram")).not_to_contain_text("No M17 sync")
        expect(card(page, "Eye diagram")).not_to_contain_text("No protocol")
        assert card(page, "Eye diagram").locator("canvas").count() == 0
        if fsk4["status"] == "error":
            # The error block holds the plain reason (not the traceback line) and the log lines under it.
            block = card(page, "Eye diagram").locator(".acard-error")
            expect(block).to_be_visible()
            expect(block.locator("p")).to_have_text("The eye analysis failed: no usable symbols")
            expect(block.locator(".acard-tail")).to_contain_text("ValueError: bad")
            rerun = card(page, "Eye diagram").get_by_role("button", name="Re-run")
            expect(rerun).to_be_visible()
            request_url = re.compile(r"/analyse$")
            page.route(request_url, lambda route: route.fulfill(status=202))
            with page.expect_request(request_url) as request:
                rerun.click()
            expected = {} if fsk4["version"] == "1.5.0" else {"only": "fsk4"}
            assert request.value.post_data_json == expected
        else:
            expect(card(page, "Eye diagram")).to_contain_text("This key-up has no eye figures.")
        assert not errors, errors
    finally:
        page.close()


@pytest.fixture
def closed_server(tmp_path):
    with start_server(demo_iq=take3_iq(tmp_path / "take3.u8", closed=True)) as server:
        yield server


def test_a_closed_eye_is_flagged_with_its_reason_and_h_of_f_is_not_a_measurement(browser, closed_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, closed_server)
        open_row(page, closed_server, 0)
        eye = card(page, "Eye diagram")
        expect(eye).to_be_visible(timeout=10_000)
        wait_for_eyes(page, 5, "fsk4")
        reason = eye.locator(".eye-unreliable")
        expect(reason).to_contain_text("The eye is too closed to trust the symbol decisions")
        expect(reason).to_contain_text("not measurements")
        expect(eye.locator(".eye-headline")).to_contain_text("Levels unreliable (closed eye)")
        assert eye.locator("tr.is-unreliable").count() == 3  # outer, inner, ratio
        expect(eye.locator(".eye-plot .eye-title").nth(1)).to_contain_text("not a measurement")
        expect(eye.locator(".eye-response")).to_contain_text("not a measurement")
        # The list flags it too, on its own line, without pushing the table sideways at the Inspector's width.
        results = page.get_by_role("region", name="Results", exact=True)
        cell = results.locator("tbody tr").first.locator("td.eye-cell")
        expect(cell).to_contain_text("closed eye, unreliable")
        sideways = results.locator(".results-scroll").evaluate("(box) => box.scrollWidth - box.clientWidth")
        assert sideways <= 1, f"the table scrolls {sideways}px sideways for a closed-eye row"
        expect(cell.locator(".eye-closed")).to_have_text("closed eye, unreliable")
        assert errors == []
    finally:
        page.close()


@pytest.mark.parametrize("scene", ["eye-2400", "eye-nxdn48"])
def test_a_2400_bd_key_up_gets_an_eye_card_in_nxdn48_dpmr_terms(browser, tmp_path, scene):
    """A clean 2400 Bd key-up gets the card on its own; the owner's weak NXDN48 key-up gets it from Analyse as NXDN.
    Either way: 2400 Bd, four eyes with the standard view as the headline and none called matched, nominal
    1050 / 350, the pulse verdict in plain words, and an H(f) axis that stops at 1.4 kHz."""
    from scripts import demo_shot

    with start_server(demo_iq=demo_shot._scene_iq(scene, tmp_path)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            demo_shot.EYE_SCENES[scene](page, server)
            eye = card(page, "Eye diagram")
            expect(eye.locator(".eye-mode")).to_have_text("4FSK 2400 Bd · NXDN48/dPMR")
            expect(eye.locator("figure.eye-view")).to_have_count(4)
            expect(eye.locator("figure.eye-view canvas")).to_have_count(4)
            expect(eye.locator(".eye-view.is-matched")).to_have_attribute("data-view", "standard")
            expect(eye.locator('figure[data-view="standard"] .eye-title')).to_have_text("Standard (dPMR/NXDN48)")
            expect(eye.locator('figure[data-view="rrc0.2"] .eye-title')).to_have_text("Plain RRC α 0.2")
            expect(eye.locator("th.is-matched")).to_have_text("Standard")
            expect(eye).not_to_contain_text("matched")  # neither view is called matched, nor the histogram
            expect(eye.locator(".eye-plot .eye-title").first).to_have_text("Symbol histogram (standard view)")
            expect(eye.locator(".eye-vs")).to_contain_text("vs NXDN48/dPMR nominal ±1050 / ±350")
            expect(eye.locator(".eye-carrier")).to_contain_text(re.compile(r"\bBd\b|carrier"))
            expect(eye.locator(".eye-help").first).to_contain_text("±1050 / ±350 Hz")
            expect(eye.locator(".eye-response")).not_to_contain_text("3 kHz")
            expect(eye.locator(".eye-help").filter(has_text="H(f) is measured")).to_contain_text("NXDN48/dPMR RRC")
            pulse = eye.locator(".eye-shaping")
            headline = eye.locator(".eye-headline")
            standard_outer = figure_for(page, "outer_hz", "standard", at_2400=True)
            expect(headline).to_contain_text(f"±{standard_outer:.0f} /")  # the headline is the standard view's
            if scene == "eye-2400":  # a plain RRC pulse: true through plain RRC, overstated through the standard
                assert abs(figure_for(page, "outer_hz", "rrc0.2", at_2400=True) - 1050) <= 30
                assert standard_outer > 1150
                expect(pulse).to_have_attribute("data-pulse", "plain_rrc")
                expect(pulse).to_contain_text("This transmitter looks off standard")
                expect(eye.locator("[data-badge=off_standard]")).to_have_text("off standard")
                expect(eye.locator(".eye-carrier")).to_contain_text("2400.0 Bd")
                cell = page.locator(".results-list tbody tr").first.locator(".eye-cell")
                expect(cell.locator(".eye-figures")).to_contain_text(f"±{standard_outer:.0f} /")
                expect(cell.locator("[data-badge=off_standard]")).to_have_text("off standard")
            else:  # the D890's NXDN48 follows the standard
                expect(pulse).to_have_attribute("data-pulse", "standard")
                expect(pulse).to_contain_text("The standard pulse fits better")
                expect(eye.locator("[data-badge=off_standard]")).to_have_count(0)
                assert figure_for(page, "eye_open", "standard", at_2400=True) > figure_for(
                    page, "eye_open", "rrc0.2", at_2400=True
                )
            assert errors == []
        finally:
            page.close()


def test_a_2400_bd_card_on_a_phone_opens_on_the_standard_eye_and_does_not_scroll_sideways(browser, tmp_path):
    from scripts import demo_shot

    with start_server(demo_iq=demo_shot._scene_iq("eye-2400", tmp_path)) as server:
        page = browser.new_page(viewport=PHONE)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            demo_shot.EYE_SCENES["eye-2400"](page, server)
            eye = card(page, "Eye diagram")
            tabs = eye.locator(".eye-switch button")
            expect(tabs).to_have_text(["Standard", "Plain RRC", "Raw", "α 0.5"])
            expect(tabs.first).to_have_attribute("aria-checked", "true")
            expect(eye.locator('figure[data-view="standard"]')).to_be_visible()
            expect(eye.locator('figure[data-view="rrc0.2"]')).to_be_hidden()
            tabs.nth(1).click()
            expect(eye.locator('figure[data-view="rrc0.2"]')).to_be_visible()
            expect(eye.locator('figure[data-view="standard"]')).to_be_hidden()
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
            for tab in tabs.all():  # no label wraps or spills out of its tab
                assert tab.evaluate("(el) => el.scrollWidth <= el.clientWidth && el.clientHeight <= 48")
            assert errors == []
        finally:
            page.close()
