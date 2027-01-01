import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import compare_address, open_shell, start_server, wait_for_compare, watch_errors
from tests.conftest import FIXTURES

pytestmark = pytest.mark.e2e

DIGITS = {"level_db": 1, "snr_db": 1, "offset_hz": 0, "peak_dev_hz": 0, "rms_dev_audio_hz": 1}


@pytest.fixture(scope="module")
def fixture_server():
    """One server and one recorded run (a quiet voice key-up, then a dead carrier) for every test in this file."""
    with start_server(demo_iq=FIXTURES / "uv5r-131941.u8") as server:
        server.record_run(13, "Voice and dead")
        yield server


def run_row(server):
    return server.runs()[0]


def number(text):
    return float(re.search(r"[+−-]?\d+(?:\.\d+)?", text).group().replace("−", "-"))


def test_delta_column_is_b_minus_a_and_the_address_reopens_it(browser, fixture_server):
    row = run_row(fixture_server)
    summary = fixture_server.api("GET", f"/api/runs/default/{row['id']}/revs/{row['current_rev']}/summary")
    first, second = summary["keyups"]
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        # The way a person gets here: open the run, open a key-up, "Compare with…", then pick B.
        page.evaluate("id => { location.hash = `#/runs?open=default/${id}`; }", row["id"])
        results = page.get_by_role("region", name="Results", exact=True)
        results.locator("tbody tr").nth(0).click()
        inspector = page.get_by_role("region", name="Inspector", exact=True)
        expect(inspector.locator(".lanes")).to_be_visible(timeout=10_000)
        inspector.get_by_role("link", name="Compare with…").click()
        expect(page).to_have_url(f"{fixture_server.base_url}/#/compare?a=default/{row['id']}/{row['current_rev']}/1")
        pane_a = page.get_by_role("region", name="Key-up A")
        pane_b = page.get_by_role("region", name="Key-up B")
        expect(pane_a.locator(".compare-flags")).to_contain_text("Key-up 1", timeout=10_000)
        expect(pane_b).to_contain_text("Choose the key-up to compare it with.")
        pane_b.get_by_label("Run for B").select_option(f"default/{row['id']}")
        expect(page).to_have_url(re.compile(r"&b=default/.*/1$"))
        pane_b.get_by_label("Key-up for B").select_option("2")
        expect(page).to_have_url(f"{fixture_server.base_url}{compare_address(row, 1, row, 2).replace('#', '/#')}")
        wait_for_compare(page)

        numbers = page.get_by_role("region", name="Numbers")
        for key, digits in DIGITS.items():
            line = numbers.locator(f"tr[data-metric={key}]")
            a, b, delta = (line.locator(f".cell-{part}").inner_text() for part in ("a", "b", "delta"))
            want = second["values"][key] - first["values"][key]
            assert number(a) == pytest.approx(first["values"][key], abs=0.5 * 10**-digits), key
            assert number(b) == pytest.approx(second["values"][key], abs=0.5 * 10**-digits), key
            assert number(delta) == pytest.approx(want, abs=0.5 * 10**-digits + 1e-9), (key, delta, want)
            if round(want, digits) != 0:
                assert delta.lstrip().startswith("+" if want > 0 else "−"), (key, delta)
        length = numbers.locator("tr[data-metric=length_s]")
        assert number(length.locator(".cell-delta").inner_text()) == pytest.approx(
            second["length_s"] - first["length_s"], abs=0.006
        )
        expect(numbers.locator("tr[data-metric=silent] .cell-a")).to_have_text("no")
        expect(numbers.locator("tr[data-metric=silent] .cell-b")).to_have_text("yes")
        expect(pane_b.locator(".badge-silent")).to_be_visible()

        # Both sides use the same scales: the same deviation range and the same dB ranges in their lane labels.
        labels = [
            [pane.locator(f".lane-{kind} .lane-label span").inner_text() for kind in ("rf", "af", "deviation", "snr")]
            for pane in (pane_a, pane_b)
        ]
        assert labels[0] == labels[1]

        # The address is the state: reloading shows the same comparison.
        page.reload()
        wait_for_compare(page)
        expect(numbers.locator("tr[data-metric=silent] .cell-b")).to_have_text("yes")
        assert not errors, errors
    finally:
        page.close()


def test_zoom_on_one_side_moves_the_other(browser, fixture_server):
    row = run_row(fixture_server)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        page.evaluate("hash => { location.hash = hash; }", compare_address(row, 1, row, 2))
        wait_for_compare(page)
        lanes_a = page.get_by_role("region", name="Key-up A").locator(".lanes")
        lanes_b = page.get_by_role("region", name="Key-up B").locator(".lanes")

        def view(lanes):
            start, end = lanes.get_attribute("data-view").split()
            return float(start), float(end)

        whole = view(lanes_a)
        assert view(lanes_b) == whole
        box = lanes_a.locator("canvas").nth(2).bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        for _ in range(4):
            page.keyboard.down("Control")
            page.mouse.wheel(0, -120)
            page.keyboard.up("Control")
        expect(lanes_a).not_to_have_attribute("data-view", f"{whole[0]:.3f} {whole[1]:.3f}")
        zoomed = view(lanes_a)
        assert zoomed[1] - zoomed[0] < (whole[1] - whole[0]) * 0.6
        assert view(lanes_b) == zoomed  # B followed A

        # Panning B pans A too, and Reset zoom puts both back.
        before = view(lanes_a)
        box = lanes_b.locator("canvas").nth(2).bounding_box()
        page.mouse.move(box["x"] + box["width"] * 0.7, box["y"] + 20)
        page.mouse.down()
        page.mouse.move(box["x"] + box["width"] * 0.3, box["y"] + 20, steps=6)
        page.mouse.up()
        assert view(lanes_a) != before
        assert view(lanes_a) == view(lanes_b)
        page.get_by_role("button", name="Reset zoom").click()
        assert view(lanes_a) == whole and view(lanes_b) == whole
        assert not errors, errors
    finally:
        page.close()


def test_swap_and_a_missing_side(browser, fixture_server):
    row = run_row(fixture_server)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        page.evaluate("hash => { location.hash = hash; }", compare_address(row, 1, row, 2))
        wait_for_compare(page)
        numbers = page.get_by_role("region", name="Numbers")
        a_before = numbers.locator("tr[data-metric=level_db] .cell-a").inner_text()
        page.get_by_role("button", name="Swap A ↔ B").click()
        expect(numbers.locator("tr[data-metric=silent] .cell-a")).to_have_text("yes")
        assert numbers.locator("tr[data-metric=level_db] .cell-b").inner_text() == a_before

        # A key-up that does not exist says so in words and does not break the other side.
        page.evaluate("id => { location.hash = `#/compare?a=default/${id}/1/99`; }", row["id"])
        expect(page.get_by_role("region", name="Key-up A")).to_contain_text("not in this revision")
        assert not errors or all("404" in error for error in errors), errors
    finally:
        page.close()


def test_phone_stacks_a_over_b(browser, fixture_server):
    row = run_row(fixture_server)
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        page.evaluate("hash => { location.hash = hash; }", compare_address(row, 1, row, 2))
        wait_for_compare(page)
        a = page.get_by_role("region", name="Key-up A").bounding_box()
        b = page.get_by_role("region", name="Key-up B").bounding_box()
        assert a["x"] == b["x"] and a["width"] == b["width"]
        assert b["y"] >= a["y"] + a["height"] - 1
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert not errors, errors
    finally:
        page.close()
