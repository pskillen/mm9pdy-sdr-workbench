import re
import subprocess

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, watch_errors

pytestmark = pytest.mark.e2e


def test_desktop_shell_and_cli_rotation(browser, server):
    page = browser.new_page(viewport={"width": 1440, "height": 900}, color_scheme="dark")
    try:
        errors = watch_errors(page)
        open_shell(page, server)
        expect(page.get_by_role("banner").get_by_text("SDR WORKBENCH")).to_be_visible()
        expect(page.get_by_text("Default project")).to_be_visible()
        nav = page.get_by_role("navigation", name="Views")
        expect(nav.get_by_role("link")).to_have_text(["Bench", "Project", "Runs", "Compare", "Catalog"])
        for name in ("Run", "Live", "Results", "Inspector"):
            expect(page.get_by_role("region", name=name, exact=True)).to_be_visible()
        assert page.evaluate("getComputedStyle(document.documentElement).colorScheme") == "dark"

        nav.get_by_role("link", name="Compare").click()
        expect(page).to_have_url(f"{server.base_url}/#/compare")
        expect(page.get_by_role("region", name="Compare")).to_be_visible()

        subprocess.run([*server.cli, "token", "--rotate", "--yes"], check=True, capture_output=True, timeout=5)
        expect(page.get_by_role("status").filter(has_text="Signed out: pair again")).to_be_visible(timeout=5_000)
        assert not errors, errors
    finally:
        page.close()


def test_phone_tabs_and_presence(browser, server):
    desktop = browser.new_page(viewport={"width": 1440, "height": 900})
    phone = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(desktop)
        phone_errors = watch_errors(phone)
        open_shell(desktop, server)
        open_shell(phone, server)

        desktop_peers = desktop.get_by_role("list", name="Other connected browsers")
        expect(desktop_peers.get_by_text(re.compile(r"^Phone, \d+ s ago$"))).to_be_visible()
        header = phone.get_by_role("banner")
        expect(header.locator(".brand")).to_have_count(0)
        expect(header.get_by_text("Demo", exact=True)).to_be_visible()
        expect(header.get_by_role("button", name="Pair phone")).to_have_count(0)
        expect(header.locator(".project-name")).to_have_count(1)
        expect(header.locator(".project-name")).to_contain_text("Default project")
        bounds = header.bounding_box()
        assert bounds is not None and bounds["height"] <= 48
        menu = header.get_by_label("Device options")
        menu.click()
        expect(header.get_by_role("paragraph").filter(has_text="Default project")).to_be_visible()
        menu.click()

        nav = phone.get_by_role("navigation", name="Views")
        expect(nav.get_by_role("link")).to_have_text(["Steps", "Live", "Results", "Project", "Runs", "Catalog"])
        for label in ("Live", "Results", "Project", "Runs", "Catalog", "Steps"):
            link = nav.get_by_role("link", name=label, exact=True)
            link.click()
            expect(link).to_have_attribute("aria-current", "page")
            expect(phone.get_by_role("region", name="Run" if label == "Steps" else label, exact=True)).to_be_visible()
        assert phone.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert not errors, errors
        assert not phone_errors, phone_errors
    finally:
        phone.close()
        desktop.close()


def test_pair_and_forget_devices(browser, server):
    page = browser.new_page()
    try:
        errors = watch_errors(page)
        open_shell(page, server)
        page.get_by_role("button", name="Pair phone").click()
        dialog = page.get_by_role("dialog", name="Pair phone")
        expect(dialog.get_by_role("link")).to_have_attribute("href", server.pairing_url())
        code = dialog.get_by_role("img", name="Pairing QR code")
        expect(code).to_be_visible()
        page.wait_for_function("document.querySelector('.pair-code')?.naturalWidth > 0")
        dialog.get_by_role("button", name="Close").click()

        page.get_by_label("Device options").click()
        page.get_by_role("button", name="Forget all devices").click()
        confirmation = page.get_by_role("dialog", name="Forget all devices")
        confirmation.get_by_role("button", name="Cancel").click()
        expect(page.get_by_role("status").filter(has_text="Connected: this browser")).to_be_visible()

        page.get_by_label("Device options").click()
        page.get_by_role("button", name="Forget all devices").click()
        confirmation.get_by_role("button", name="Forget all devices").click()
        expect(page.get_by_role("status").filter(has_text="Signed out: pair again")).to_be_visible()
        expect(page.get_by_role("button", name="Pair phone")).to_have_count(0)
        assert not errors, errors
    finally:
        page.close()
