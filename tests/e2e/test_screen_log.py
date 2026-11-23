"""Screen-log panel: Add photo, rows, Submit, undo, clear, Skip confirm and two browsers."""

from pathlib import Path

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import assert_above_fold, open_shell, watch_errors

pytestmark = pytest.mark.e2e

QUIET = (
    "HTTP 409",
    "HTTP 400",
    "Failed to load resource: the server responded with a status of 409",
    "Failed to load resource: the server responded with a status of 400",
)


def watch(page):
    return [error for error in watch_errors(page) if not error.startswith(QUIET)]


def start_screens(page, server):
    from scripts.demo_shot import start_demo_screens

    return start_demo_screens(page, server)


def add_photo(page, card):
    from scripts.demo_shot import add_synthetic_screen_photo

    add_synthetic_screen_photo(page, card)


def test_screen_log_add_photo_edit_and_submit(browser, server, tmp_path):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch(page)
        open_shell(page, server)
        card = start_screens(page, server)
        add_photo(page, card)
        expect(card.locator(".scr-shot")).to_have_count(1, timeout=25_000)
        expect(card.locator(".scr-row-input").first).to_be_visible(timeout=25_000)
        expect(card.get_by_role("button", name="Submit", exact=True)).to_be_enabled(timeout=15_000)
        card.get_by_role("button", name="Submit", exact=True).click()
        expect(card.get_by_text("Run complete", exact=False)).to_be_visible(timeout=15_000)
        steps = server.api("GET", "/api/runs/current/steps")
        log = next(item["values"]["log"] for item in steps.get("inputs", []) if item.get("values", {}).get("log"))
        assert log.startswith("1 ")
        assert_above_fold(page)
        assert not errors, errors
    finally:
        page.close()


def test_screen_log_undo_clear_and_skip_confirm(browser, server):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch(page)
        open_shell(page, server)
        card = start_screens(page, server)
        add_photo(page, card)
        expect(card.locator(".scr-shot")).to_have_count(1, timeout=20_000)
        card.get_by_role("button", name="Undo last", exact=True).click()
        expect(card.locator(".scr-shot")).to_have_count(0, timeout=10_000)
        add_photo(page, card)
        expect(card.locator(".scr-shot")).to_have_count(1, timeout=20_000)
        card.get_by_role("button", name="Clear…", exact=True).click()
        card.get_by_role("button", name="Clear 1 screens?", exact=True).click()
        expect(card.locator(".scr-shot")).to_have_count(0, timeout=10_000)
        add_photo(page, card)
        card.get_by_role("button", name="Skip", exact=True).click()
        expect(page.get_by_role("button", name="Skip anyway", exact=True)).to_be_visible()
        page.get_by_role("button", name="Skip anyway", exact=True).click()
        assert not errors, errors
    finally:
        page.close()


def test_screen_log_syncs_between_desktop_and_phone(browser, server):
    desktop = browser.new_page(viewport={"width": 1440, "height": 900})
    phone = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        errors = watch(desktop) + watch(phone)
        open_shell(desktop, server)
        open_shell(phone, server)
        card_d = start_screens(desktop, server)
        card_p = phone.get_by_role("region", name="Run steps")
        expect(card_p.get_by_text("Copy the dPMR log", exact=False)).to_be_visible(timeout=15_000)
        add_photo(desktop, card_d)
        expect(card_p.locator(".scr-shot")).to_have_count(1, timeout=25_000)
        card_p.locator(".scr-row-input").first.fill("1 typed on phone")
        card_p.locator(".scr-row-input").first.press("Enter")
        expect(card_d.locator(".scr-row-input").first).to_have_value("1 typed on phone", timeout=10_000)
        assert not errors, errors
    finally:
        desktop.close()
        phone.close()


def test_screen_log_file_picker_rejects_non_images(browser, server):
    page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True)
    try:
        errors = watch(page)
        open_shell(page, server)
        card = start_screens(page, server)
        junk = Path(__file__).with_suffix(".txt")
        junk.write_text("not an image", encoding="utf-8")
        page.locator('.scr-panel input[type="file"]').set_input_files(str(junk))
        expect(card.get_by_text("Use a JPEG or PNG photo")).to_be_visible(timeout=5000)
        junk.unlink(missing_ok=True)
        assert not errors, errors
    finally:
        page.close()
