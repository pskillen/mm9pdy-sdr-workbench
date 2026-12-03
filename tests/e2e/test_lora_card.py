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
            assert not errors, errors
        finally:
            page.close()
