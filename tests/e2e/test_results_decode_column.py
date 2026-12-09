"""The Results list's Decode cell is on screen without scrolling the table sideways: at 1440 px with the Inspector
open, and on a 390 px phone, in light and dark."""

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import dmr_iq, inspect_keyup, open_shell, record_and_show, start_server
from tests.conftest import FIXTURES

pytestmark = pytest.mark.e2e

SIZES = {"desktop": {"width": 1440, "height": 900}, "phone": {"width": 390, "height": 844}}
INSIDE = """(cell) => {
  const box = cell.getBoundingClientRect();
  const frame = cell.closest(".results-scroll").getBoundingClientRect();
  return { left: box.left - frame.left, right: frame.right - box.right, scrolled: cell.closest(".results-scroll").scrollLeft };
}"""


@pytest.fixture(params=["dmr", "m17"])
def dmr_server(request, tmp_path):
    iq = dmr_iq(tmp_path / "dmr.u8") if request.param == "dmr" else FIXTURES / "m17-155000.u8"
    with start_server(demo_iq=iq) as server:
        yield server, request.param


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("size", ["desktop", "phone"])
def test_the_decode_cell_is_inside_the_visible_table(browser, dmr_server, size, scheme):
    server, source = dmr_server
    page = browser.new_page(
        viewport=SIZES[size], color_scheme=scheme, is_mobile=size == "phone", has_touch=size == "phone"
    )
    try:
        open_shell(page, server)
        if source == "dmr":
            results = record_and_show(page, server, 1.8)
        else:  # m17-155000 is 5.1 s long and the demo recorder loops it: stop on samples, before the next pass
            results = record_and_show(page, server, max_s=5)
        rows = results.locator("tbody tr")
        expect(rows.first).to_be_visible(timeout=10_000)
        if size == "desktop":
            inspect_keyup(page, results, rows.first)  # the Inspector takes the right half
        cell = results.locator("tbody tr").first.locator("td.decode")
        if source == "dmr":
            expect(cell).to_have_text("DMR 2357910 → TG 9 · CC 1")
        else:
            expect(cell).to_contain_text("M17")
        # A real callsign pair is longer than the demo's: make the first row's Decode text long, as the owner's are.
        cell.evaluate("(td) => { td.textContent = 'M17 MM9PDY-LONGER → @ALL · LSF ok · DMR 16777215 → TG 16777214'; }")
        place = cell.evaluate(INSIDE)
        assert place["left"] >= -1 and place["right"] >= -1, place  # no sideways scroll needed to read it
        sideways = results.locator(".results-scroll").evaluate("(box) => box.scrollWidth - box.clientWidth")
        assert sideways <= 1, f"the table scrolls {sideways}px sideways: a column is clipped"  # Flags too
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    finally:
        page.close()
