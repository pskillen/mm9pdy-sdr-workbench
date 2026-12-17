"""LoRa results fit the Inspector on desktop and phone."""

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import inspector_lora_scene, lora_iq, open_shell, start_server, watch_errors

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("viewport", [{"width": 1440, "height": 900}, {"width": 390, "height": 844}])
def test_lora_card(browser, tmp_path, viewport):
    with start_server(demo_iq=lora_iq(tmp_path / "lora.u8")) as server:
        phone = viewport["width"] == 390
        page = browser.new_page(viewport=viewport, is_mobile=phone, has_touch=phone)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            inspector_lora_scene(page, server)
            card = page.locator('[data-analyser="lora"]')
            canvas = card.locator('[data-series="chirps"] canvas')
            canvas.wait_for(state="visible")
            page.wait_for_function(
                "canvas => canvas.width > 1 && [...canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data].some((v, i) => i % 4 === 3 && v > 0)",
                arg=canvas.element_handle(),
            )
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert card.locator(".acard-table").evaluate(
                "el => [...el.querySelectorAll('th, td')].every(cell => cell.scrollWidth <= cell.clientWidth)"
            )
            if phone:
                assert card.locator(".acard-table").evaluate("""el =>
                    el.offsetWidth > 0 && el.scrollWidth <= el.clientWidth &&
                    [...el.querySelectorAll("tbody td")].every(td =>
                        td.dataset.label && getComputedStyle(td, "::before").content !== "none")""")
            assert not errors, errors
        finally:
            page.close()


def test_packet_lane_shows_airtime_and_power_without_play(browser, tmp_path):
    with start_server(demo_iq=lora_iq(tmp_path / "lora.u8")) as server:
        page = browser.new_page(viewport={"width": 1440, "height": 900})

        def one_historical_packet(route):
            body = route.fetch().json()
            table = body["results"]["lora"]["table"]
            airtime = table["columns"].index("airtime_ms")
            # Reorder the named columns and drop one end to exercise the historical marker.
            table["columns"] = ["airtime_ms", *table["columns"][:airtime], *table["columns"][airtime + 1 :]]
            first, second = table["rows"]
            table["rows"] = [
                [first[airtime], *first[:airtime], *first[airtime + 1 :]],
                [None, *second[:airtime], *second[airtime + 1 :]],
            ]
            route.fulfill(json=body)

        try:
            errors = watch_errors(page)
            page.route("**/revs/1/keyups/1", one_historical_packet)
            open_shell(page, server)
            inspector_lora_scene(page, server)
            panel = page.locator(".inspector")
            expect(panel.get_by_role("group", name="Packet mode")).to_be_visible()
            expect(panel.locator(".player button", has_text="Play")).to_have_count(0)
            expect(panel.get_by_label("SNR lane")).to_have_count(0)
            expect(panel.get_by_label("Power lane")).to_be_visible()
            expect(panel.get_by_label("RF lane")).to_be_visible()
            expect(panel.get_by_label("Clip lane")).to_be_visible()
            packets = panel.get_by_label("Packets lane")
            expect(packets).to_be_visible()
            # A wide colored span comes before the short marker for the packet without an end.
            page.wait_for_function(
                """canvas => {
                  const { width, height } = canvas;
                  const rgba = canvas.getContext("2d").getImageData(0, Math.floor(height / 2), width, 1).data;
                  const ctx = document.createElement("canvas").getContext("2d");
                  const style = getComputedStyle(canvas);
                  const colors = ["--accent", "--band-on-air"].map(token => {
                    ctx.fillStyle = style.getPropertyValue(token).trim();
                    ctx.fillRect(0, 0, 1, 1);
                    return ctx.getImageData(0, 0, 1, 1).data;
                  });
                  const runs = [];
                  let size = 0;
                  for (let i = 0; i < rgba.length; i += 4) {
                    if (colors.some(color => color.slice(0, 3).every((v, j) => v === rgba[i+j]))) size++;
                    else if (size) {
                      runs.push(size);
                      size = 0;
                    }
                  }
                  const span = runs.findIndex(run => run > width * 0.12);
                  return span >= 0 && runs.slice(span + 1).some(run => run > 0 && run < width * 0.02);
                }""",
                arg=packets.element_handle(),
            )
            assert not errors, errors
        finally:
            page.close()
