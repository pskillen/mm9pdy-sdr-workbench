"""LoRa results fit the Inspector on desktop and phone."""

import pytest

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
            assert not errors, errors
        finally:
            page.close()
