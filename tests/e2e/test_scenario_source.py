"""The workbench on a test scenario: live FFT, and a key-up detected from the scenario's FM burst."""

import json
import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, wait_for_signal_rows, watch_errors

pytestmark = pytest.mark.e2e

SCENARIO = {
    "segments": [
        {"type": "noise", "seconds": 1},
        {"type": "fm", "seconds": 1.5},
        {"type": "noise", "seconds": 1},
    ]
}


def test_test_scenario_drives_fft_and_keyup(browser, tmp_path):
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps(SCENARIO))
    with start_server(demo_scenario=path) as server:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            live = page.get_by_role("region", name="Live", exact=True)
            page.get_by_role("button", name="Start", exact=True).click()
            band = page.get_by_role("region", name="Recording status")
            expect(band.get_by_role("status")).to_have_text(re.compile("LISTENING|ON AIR"), timeout=10_000)
            wait_for_signal_rows(page, 1)  # the FFT paints the scenario's burst
            expect(live.locator("tbody tr").first).to_have_attribute("data-live-id", "1", timeout=10_000)
            server.stop_run()
            assert not [item for item in errors if "409" not in item], errors
        finally:
            page.close()
