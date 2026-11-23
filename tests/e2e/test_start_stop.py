"""Stop while a free start is still waiting for the recorder's first buffer."""

import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, watch_errors

pytestmark = pytest.mark.e2e


def test_stop_works_while_a_start_is_still_waiting_for_the_recorder(browser):
    with start_server() as server:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            band = page.get_by_role("region", name="Recording status")
            page.get_by_role("button", name="Start", exact=True).click()  # answers after the first buffer
            stop = band.get_by_role("button", name="Stop", exact=True)
            expect(stop).to_be_enabled(timeout=3_000)
            stop.click()
            expect(band.get_by_role("status")).to_have_text("IDLE", timeout=10_000)
            page.get_by_role("button", name="Start", exact=True).click()  # recording still works afterwards
            expect(band.get_by_role("status")).to_have_text(re.compile("LISTENING|ON AIR"), timeout=10_000)
            server.stop_run()
            assert not [item for item in errors if "409" not in item], errors
        finally:
            page.close()
