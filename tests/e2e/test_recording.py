import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, watch_errors

pytestmark = pytest.mark.e2e

_POSITIVE_SIZE = re.compile(r"^[1-9]\d*(?:\.\d+)? (?:B|kB|MB)$")


def _bytes(size):
    amount, unit = size.split()
    return float(amount) * {"B": 1, "kB": 1000, "MB": 1_000_000}[unit]


def test_start_record_and_stop_from_the_page(browser, server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, server)
        run = page.get_by_role("region", name="Run", exact=True)
        band = page.get_by_role("region", name="Recording status")
        run.get_by_label("Frequency").fill("433.4M")
        run.get_by_label("Label (optional)").fill("Bench recording")
        run.get_by_role("button", name="Start", exact=True).click()

        expect(band.get_by_text("LISTENING", exact=True)).to_be_visible(timeout=10_000)
        expect(band.get_by_text("REC", exact=True)).to_be_visible()
        expect(band.get_by_text("Bench recording", exact=True)).to_be_visible()
        expect(band.get_by_text("433.400 MHz · tuned −50 kHz", exact=True)).to_be_visible()
        size = band.locator('[aria-label="Recorded size"]')
        expect(size).to_have_text(_POSITIVE_SIZE)
        first_size = size.inner_text()
        expect(size).not_to_have_text(first_size, timeout=10_000)
        assert _bytes(size.inner_text()) > _bytes(first_size)

        band.get_by_role("button", name="Stop", exact=True).click()
        expect(band.get_by_role("status")).to_have_text("IDLE")
        # The band no longer describes a stopped run: no STOPPED chip, no run name; the run header names it.
        expect(band.get_by_text("STOPPED", exact=True)).to_have_count(0)
        expect(band.get_by_text("Bench recording")).to_have_count(0)
        expect(page.get_by_role("region", name="This run", exact=True)).to_contain_text("Bench recording")
        expect(run.get_by_role("button", name="Start", exact=True)).to_be_enabled()
        assert not errors, errors
    finally:
        page.close()


def test_dongle_busy_explains_how_to_retry(browser):
    with start_server(demo_fail="busy") as server:
        page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            run = page.get_by_role("region", name="Run", exact=True)
            band = page.get_by_role("region", name="Recording status")
            run.get_by_label("Gain", exact=True).select_option("manual")
            run.get_by_label("Gain (dB)").fill("28")
            run.get_by_role("button", name="Start", exact=True).click()

            alert = run.get_by_role("alert")
            expect(alert).to_have_text("Dongle busy: another program has it open")
            expect(band.get_by_role("status")).to_have_text("NOT RECORDING")
            expect(run.get_by_text(re.compile(r"Close any SDR program.*gqrx"))).to_be_visible()
            expect(run.get_by_text(re.compile(r"unplug the dongle"))).to_be_visible()
            expect(page.get_by_role("region", name="Dongle").get_by_text("28 dB", exact=True)).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")

            retry = run.get_by_role("button", name="Try again")
            with page.expect_request(
                lambda request: request.url.endswith("/api/runs") and request.method == "POST"
            ) as sent:
                retry.click()
            assert sent.value.post_data_json["gain"] == 28
            expect(alert).to_have_text("Dongle busy: another program has it open")
            # The refused start answers 409 (the browser logs each one); nothing else may go wrong.
            unexpected = [item for item in errors if "409" not in item]
            assert not unexpected, errors
            assert any(item.startswith("HTTP 409") and item.endswith("/api/runs") for item in errors), errors
        finally:
            page.close()
