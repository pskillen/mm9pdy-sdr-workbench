"""The DMR values in a browser: the Eye card's DMR block on a slice of the owner's DM-32UV speech over, and the
results list's Decode cell. Runs on the demo source, never the dongle."""

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import (
    compare_address,
    dmr_iq,
    inspect_keyup,
    open_shell,
    record_and_show,
    start_server,
    wait_for_compare,
    watch_errors,
)

pytestmark = pytest.mark.e2e

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}


@pytest.fixture
def dmr_server(tmp_path):
    with start_server(demo_iq=dmr_iq(tmp_path / "dmr.u8")) as server:
        yield server


def open_first(page, server):
    results = record_and_show(page, server, 1.8)
    rows = results.locator("tbody tr")
    expect(rows.first).to_be_visible(timeout=10_000)
    return results, rows


def test_the_eye_card_shows_the_dmr_block_and_hides_the_m17_block(browser, dmr_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, dmr_server)
        results, rows = open_first(page, dmr_server)
        inspect_keyup(page, results, rows.first)
        card = page.get_by_role("region", name="DMR", exact=True)
        block = card.locator("[data-block=dmr]")
        expect(block).to_be_visible(timeout=10_000)
        expect(block.locator(".eye-m17-head")).to_have_text(
            "DMR · MS sourced · CC 1 · group call 2357910 → TG 9 · LC header ok"
        )
        expect(block).to_contain_text("Bursts 25 of ~25 in 60 ms frames")
        expect(block.locator(".eye-ber").first).to_contain_text("FEC BER ≈")
        expect(block).to_contain_text("Voice not decoded: DMR voice is AMBE+2, which the workbench does not decode.")
        expect(card.locator(".eye-m17")).to_have_count(1)  # the DMR block replaces the M17 block
        expect(card).not_to_contain_text("No M17 sync")
        expect(card.locator(".eye-mode")).to_have_text("4FSK 4800 Bd · DMR bursts")
        expect(card.locator(".eye-dmr-eyes")).to_contain_text("measured over the 132 symbols of each burst")
        expect(card.locator(".eye-help").filter(has_text="DMR's receive filter (α 0.2)")).to_have_count(1)
        expect(card.locator(".eye-carrier")).to_contain_text("(from the SYNC train)")
        expect(card.locator(".eye-vs")).to_contain_text("vs DMR nominal ±1944 / ±648")
        expect(card.locator(".eye-voice")).to_have_count(0)
        assert not errors, errors
    finally:
        page.close()


def test_the_results_list_decode_cell_reads_the_dmr_decode_in_green(browser, dmr_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        open_shell(page, dmr_server)
        _, rows = open_first(page, dmr_server)
        cell = rows.first.locator("td.decode")
        expect(cell).to_have_text("DMR 2357910 → TG 9 · CC 1")
        expect(cell).to_have_class("decode decode-ok")
    finally:
        page.close()


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_phone_card_does_not_scroll_sideways(browser, dmr_server, scheme):
    page = browser.new_page(viewport=PHONE, color_scheme=scheme)
    try:
        open_shell(page, dmr_server)
        results, rows = open_first(page, dmr_server)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        inspect_keyup(page, results, rows.first)
        block = page.get_by_role("region", name="DMR", exact=True).locator("[data-block=dmr]")
        block.scroll_into_view_if_needed()
        expect(block).to_be_visible(timeout=10_000)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        box = block.bounding_box()
        assert box and box["x"] >= 0 and box["x"] + box["width"] <= PHONE["width"], box
    finally:
        page.close()


def test_the_headline_view_is_the_one_marked_matched_on_a_dmr_card(browser, dmr_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        open_shell(page, dmr_server)
        results, rows = open_first(page, dmr_server)
        inspect_keyup(page, results, rows.first)
        card = page.get_by_role("region", name="DMR", exact=True)
        expect(card.locator(".eye-view.is-matched")).to_have_attribute("data-view", "rrc0.2")
        expect(card.locator(".eye-view.is-matched .eye-title")).to_have_text("RRC α 0.2 (matched)")
        expect(card.locator(".eye-view[data-view='rrc0.5'] .eye-title")).to_have_text("RRC α 0.5")
        expect(card.locator("th.is-matched")).to_have_text("α 0.2")
        expect(card.locator(".eye-switch button[aria-checked=true]")).to_have_text("α 0.2")
        expect(card.locator("[data-block=dmr]")).to_contain_text("Embedded LC: no call ID in any of")
    finally:
        page.close()


def test_compare_names_the_dmr_decode_not_no_sync(browser, dmr_server):
    row = dmr_server.record_run(1.8, "dmr compare")
    page = browser.new_page(viewport=DESKTOP)
    try:
        open_shell(page, dmr_server)
        page.evaluate("hash => { location.hash = hash; }", compare_address(row, 1, row, 1))
        wait_for_compare(page)
        decode = page.get_by_role("region", name="Numbers").locator("tr[data-metric=decode]")
        expect(decode.locator(".cell-a")).to_have_text("DMR 2357910 → TG 9 · CC 1")
        expect(decode.locator(".cell-b")).to_have_text("DMR 2357910 → TG 9 · CC 1")
    finally:
        page.close()
