"""The Waterfall explorer: opened from the Inspector and from the run header, drawn, zoomed, read out and locked."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import inspect_keyup, open_shell, record_and_show, start_server, watch_errors
from tests.conftest import FIXTURES

pytestmark = pytest.mark.e2e

DRAWN_JS = """() => {
  const c = document.querySelector("canvas.wf-canvas");
  if (!c || c.width < 4) return false;
  const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
  const seen = new Set();
  for (let i = 0; i < d.length; i += 4) { seen.add(d[i] << 16 | d[i + 1] << 8 | d[i + 2]); if (seen.size > 20) return true; }
  return false;
}"""


@pytest.fixture
def fixture_server():
    with start_server(demo_iq=FIXTURES / "uv5r-131941.u8") as server:
        yield server


def address(page) -> dict[str, str]:
    return {key: values[0] for key, values in parse_qs(urlsplit(page.url).fragment.partition("?")[2]).items()}


def hover_into_a_keyup(page, canvas) -> None:
    """Move down the picture until the readout names a key-up (it sits below the half second of tail on top)."""
    box = canvas.bounding_box()
    readout = page.locator(".wf-readout")
    for fraction in (0.18, 0.25, 0.32, 0.4, 0.5, 0.6):
        page.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * fraction)
        if "from key-up 1" in readout.inner_text():
            return
    expect(readout).to_contain_text("from key-up 1")


def test_the_waterfall_opens_from_a_keyup_and_zooms_reads_out_and_locks(browser, fixture_server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        results = record_and_show(page, fixture_server, max_s=13)
        rows = results.locator("tbody tr")
        expect(rows.nth(1)).to_be_visible()  # at least two key-ups; the looped fixture can give three
        inspect_keyup(page, results, rows.nth(0))
        page.get_by_role("region", name="Inspector", exact=True).get_by_role("link", name="Waterfall").click()
        canvas = page.locator("canvas.wf-canvas")
        expect(canvas).to_be_visible()
        page.wait_for_function(DRAWN_JS, timeout=20_000)
        note = page.locator(".wf-note")
        expect(note).to_contain_text("-point FFT")
        first_note = note.inner_text()
        # The key-up opens with the whole view in the address.
        assert {"run", "k", "t0", "t1", "f0", "f1"} <= set(address(page))
        assert address(page)["k"] == "1"

        box = canvas.bounding_box()
        page.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5)
        with page.expect_request(lambda request: "/waterfall?" in request.url and "rows=16" not in request.url):
            page.keyboard.down("Control")
            page.mouse.wheel(0, -300)
            page.keyboard.up("Control")
        page.keyboard.down("Shift")
        for _ in range(5):
            page.mouse.wheel(0, -300)
        page.keyboard.up("Shift")
        expect(note).not_to_have_text(first_note)
        page.wait_for_function(DRAWN_JS)

        hover_into_a_keyup(page, canvas)
        readout = page.locator(".wf-readout")
        expect(readout).to_contain_text("dBFS")
        # A new picture under a still pointer reads the pointer's cell again.
        pointed = readout.inner_text()
        page.get_by_label("FFT").select_option("256")
        expect(readout).not_to_have_text(pointed)
        expect(readout).to_contain_text("dBFS")
        page.get_by_label("FFT").select_option("auto")

        page.get_by_role("button", name="Key-up + gap").click()
        lock = page.get_by_label("Lock", exact=True)
        lock.check()
        expect(page.get_by_label("FFT")).to_be_disabled()
        page.wait_for_function("location.hash.includes('lock=1')")
        locked = address(page)
        assert "scale" in locked and "nfft" in locked
        before = locked["t0"]

        page.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5)
        page.keyboard.press("]")
        page.wait_for_function("(t0) => new URLSearchParams(location.hash.split('?')[1]).get('t0') !== t0", arg=before)
        after = address(page)
        assert after["lock"] == "1" and after["scale"] == locked["scale"] and after["nfft"] == locked["nfft"]
        assert after["k"] != locked["k"]
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")

        # A hand-edited lock without an FFT size pins the size of the first picture.
        bare = {key: value for key, value in after.items() if key != "nfft"}
        page.evaluate(
            "(query) => { location.hash = '#/waterfall?' + query; }", "&".join(f"{k}={v}" for k, v in bare.items())
        )
        page.wait_for_function("() => new URLSearchParams(location.hash.split('?')[1]).has('nfft')", timeout=20_000)
        expect(page.get_by_label("FFT")).to_be_disabled()
        expect(page.get_by_label("FFT")).not_to_have_value("auto")
        assert errors == []
    finally:
        page.close()


def test_the_phone_waterfall_opens_from_the_run_header_and_reads_out_a_tap(browser, fixture_server):
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(page)
        open_shell(page, fixture_server)
        results = record_and_show(page, fixture_server, max_s=13)
        expect(results.locator("tbody tr").first).to_be_visible()
        page.get_by_role("region", name="This run").get_by_role("link", name="Waterfall").click()
        canvas = page.locator("canvas.wf-canvas")
        expect(canvas).to_be_visible()
        page.wait_for_function(DRAWN_JS, timeout=20_000)
        expect(page.locator(".wf-note")).to_contain_text("-point FFT")
        # The phone shows a view only: its controls are a sheet with the presets, Flip and Lock, no FFT select.
        page.get_by_text("Controls", exact=True).click()
        expect(page.get_by_role("button", name="Whole run")).to_be_visible()
        expect(page.get_by_label("Lock", exact=True)).to_be_visible()
        expect(page.get_by_label("FFT")).to_have_count(0)
        canvas.tap(position={"x": 200, "y": 150})
        expect(page.locator(".wf-readout")).to_contain_text("dBFS")
        expect(page.locator(".wf-readout")).to_be_in_viewport(ratio=1)
        assert re.search(r"dBc|no carrier|recorder gap", page.locator(".wf-readout").inner_text())
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert errors == []
    finally:
        page.close()
