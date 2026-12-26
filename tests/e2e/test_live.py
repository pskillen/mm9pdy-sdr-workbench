import json
import os
import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import (
    WATERFALL_SIGNAL_JS,
    open_shell,
    signal_rows,
    start_server,
    wait_for_signal_rows,
    watch_errors,
)

pytestmark = pytest.mark.e2e


def test_live_waterfall_and_strip_append_while_markers_save(browser, server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        open_shell(page, server)
        live = page.get_by_role("region", name="Live", exact=True)
        band = page.get_by_role("region", name="Recording status")
        waterfall = live.get_by_role("img", name="Live RF waterfall, newest at top")
        idle_pixels = waterfall.evaluate("canvas => canvas.toDataURL()")

        page.get_by_role("button", name="Start", exact=True).click()
        expect(band.get_by_role("status")).to_have_text("ON AIR", timeout=10_000)
        expect(band).to_have_class(re.compile(r"\bband-on-air\b"))
        page.wait_for_function(
            """idle => {
              const canvas = document.querySelector(".waterfall-chart canvas");
              const pixels = canvas.getContext("2d").getImageData(3, 0, 140, 1).data;
              return canvas.toDataURL() !== idle && pixels.some((value, i) => value !== pixels[i % 4]);
            }""",
            arg=idle_pixels,
        )
        expect(band.get_by_role("status")).to_have_text("LISTENING", timeout=6_000)

        rows = live.locator("tbody tr")
        first = rows.first
        expect(first).to_have_attribute("data-live-id", "1")
        original = first.element_handle()
        expect(rows.nth(1)).to_have_attribute("data-live-id", "2", timeout=8_000)
        assert first.evaluate("(row, original) => row === original", original)

        markers = live.get_by_role("region", name="Markers")
        expect(markers.get_by_role("button", name="5 —")).to_be_disabled()
        marker_text = markers.get_by_role("textbox", name="Marker text")
        marker_text.press("1")
        expect(marker_text).to_have_value("1")
        assert not json.loads(next(server.data.glob("runs/default/*/run.json")).read_text())["marks"]
        marker_text.fill("Bench note")
        markers.get_by_role("button", name="Add marker").click()
        expect(markers.get_by_role("status")).to_contain_text("Marked Bench note")
        page.keyboard.press("1")
        expect(markers.get_by_role("status")).to_contain_text("Marked Voice (marker)")
        with page.expect_response("**/api/runs/current/markers") as saved:
            markers.get_by_role("button", name="1 Voice (marker)").click()
        assert saved.value.ok

        run_path = next(server.data.glob("runs/default/*/run.json"))
        marks = json.loads(run_path.read_text())["marks"]
        assert [mark["label"] for mark in marks] == ["Bench note", "Voice (marker)", "Voice (marker)"]
        assert len({mark["nonce"] for mark in marks}) == 3

        # The Bench is for now: after Stop and a reload nothing of the old run comes back by itself.
        band.get_by_role("button", name="Stop", exact=True).click()
        expect(band.get_by_role("status")).to_have_text("IDLE")
        page.reload(wait_until="commit")
        expect(live.locator("tbody tr")).to_have_count(0)
        expect(page.get_by_role("region", name="Results", exact=True)).to_contain_text("No results to show yet.")
        assert not errors, errors
    finally:
        page.close()


def test_burst_paints_newest_rows_and_moves_down_with_a_current_meter(browser, server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    received = []
    page.on(
        "websocket",
        lambda ws: ws.on(
            "framereceived", lambda payload: received.append(payload) if isinstance(payload, bytes) else 0
        ),
    )
    try:
        errors = watch_errors(page)
        open_shell(page, server)
        live = page.get_by_role("region", name="Live", exact=True)
        status = page.get_by_role("region", name="Recording status").get_by_role("status")
        meter = live.locator(".snr strong")
        page.get_by_role("button", name="Start", exact=True).click()
        expect(status).to_have_text("ON AIR", timeout=10_000)

        # Several rows into the burst the carrier is in the newest rows, not only in older ones.
        wait_for_signal_rows(page, 5)
        assert all(signal_rows(page)[:5])

        # The meter follows the rows themselves, not state coalesced over 100 ms: it shows the highest SNR of the
        # last 300 ms of rows (the display hold in web/steady-model.js). That is 15 rows; a row may be in flight.
        def snr(frame):
            return int.from_bytes(frame[9:11], "little", signed=True) / 100

        current = 0
        for _ in range(12):
            before = len(received)
            shown = meter.text_content()
            rows = [snr(frame) for frame in received[: before + 1]]
            if shown in {f"{max(rows[-count:]):.1f} dB" for count in range(12, 19)}:
                current += 1
            page.wait_for_timeout(30)
        assert current >= 8, current

        # After the burst the newest rows are quiet and the carrier moves down at the sample clock.
        def first_signal():
            return signal_rows(page).index(True)

        page.wait_for_function(f"() => !({WATERFALL_SIGNAL_JS})()[0]", timeout=6_000)  # the carrier has dropped
        before = first_signal()
        # The desktop waterfall is 20 ms per row. Four quiet rows are 80 ms of capture, inside the gap before the
        # next burst; wait until the picture shows them instead of assuming 80 ms of wall clock was enough. 500 ms
        # leaves room for a loaded machine and still fails a waterfall running at a sixth of the sample clock.
        page.wait_for_function(
            f"(start) => {{ const at = ({WATERFALL_SIGNAL_JS})().indexOf(true); return at >= start + 4; }}",
            arg=before,
            timeout=500,
        )
        # ON AIR is held 200 ms after the carrier drops, so the title follows the waterfall by that much.
        expect(status).to_have_text("LISTENING", timeout=6_000)
        assert not errors, errors
    finally:
        page.close()


def test_phone_has_sticky_preview_and_live_tab(browser, server):
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    sent = []
    page.on("websocket", lambda ws: ws.on("framesent", lambda payload: sent.append(payload)))
    try:
        errors = watch_errors(page)
        open_shell(page, server)
        page.get_by_role("button", name="Start", exact=True).click()
        preview = page.get_by_role("img", name="Live RF waterfall preview, newest at top")
        expect(preview).to_be_visible()
        assert {"type": "wf_every", "n": 2} in [json.loads(frame) for frame in sent if isinstance(frame, str)]
        assert preview.evaluate("canvas => getComputedStyle(canvas.parentElement).position") == "sticky"

        nav = page.get_by_role("navigation", name="Views")
        nav.get_by_role("link", name="Live", exact=True).click()
        live = page.get_by_role("region", name="Live", exact=True)
        expect(live.get_by_role("img", name="Live RF waterfall, newest at top")).to_be_visible()
        expect(live.locator(".marker-grid button")).to_have_count(9)
        expect(live.locator("tbody tr").first).to_be_visible(timeout=10_000)
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert not errors, errors
    finally:
        page.close()


def test_fixture_capture_recovers_two_keyups_per_loop(browser):
    filename = os.environ.get("WORKBENCH_DEMO_IQ")
    if not filename:
        pytest.skip("Set WORKBENCH_DEMO_IQ to the read-only bench fixture capture")
    fixture = Path(filename)
    loop_s = fixture.stat().st_size / (2 * 240_000)
    with start_server(demo_iq=fixture) as server:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            server.start_run()
            rows = page.get_by_role("region", name="Key-ups this run").locator("tbody tr")
            expect(rows.nth(3)).to_have_attribute("data-live-id", "4", timeout=40_000)
            times = []
            for clock in rows.locator("td:nth-child(2)").all_text_contents():
                minutes, seconds = clock.split(":")
                times.append(int(minutes) * 60 + float(seconds))
            assert times[:4] == pytest.approx([2.26, 9.98, loop_s + 2.26, loop_s + 9.98], abs=0.1)
            assert not errors, errors
        finally:
            page.close()
