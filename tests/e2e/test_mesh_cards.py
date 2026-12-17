"""Mesh packet tables and Decode labels fit the desktop and phone Inspector."""

import pytest

from scripts.demo_shot import DEMO_SCENES, mesh_iq, open_shell, start_server, watch_errors

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("mode", ["meshtastic", "meshcore"])
@pytest.mark.parametrize("viewport", [{"width": 1440, "height": 900}, {"width": 390, "height": 844}])
def test_mesh_card(browser, tmp_path, mode, viewport):
    with start_server(demo_iq=mesh_iq(tmp_path / f"{mode}.u8", mode), data_parent=tmp_path) as server:
        phone = viewport["width"] == 390
        page = browser.new_page(viewport=viewport, is_mobile=phone, has_touch=phone)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            DEMO_SCENES[f"inspector-{mode}"](page, server)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            card = page.locator(f'.packet-card[data-analyser="{mode}"]')
            if phone:
                assert card.locator(".acard-table").evaluate("""el =>
                    el.offsetWidth > 0 && el.scrollWidth <= el.clientWidth &&
                    [...el.querySelectorAll("tbody td")].every(td =>
                        td.dataset.label && getComputedStyle(td, "::before").content !== "none")""")
            assert not errors, errors
        finally:
            page.close()
