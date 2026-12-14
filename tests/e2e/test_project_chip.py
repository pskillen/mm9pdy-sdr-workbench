import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, watch_errors
from tests.project_helpers import BROKEN, DM32, UV5R, copy_project, edit_manifest

pytestmark = pytest.mark.e2e


def chip(page):
    return page.get_by_role("banner").locator(".project-switch summary")


def test_pick_a_project_from_the_header(browser):
    with start_server(projects=(UV5R, DM32, BROKEN)) as server:
        server.api("POST", "/api/projects/current", {"id": "dm32-m17-rx"})
        server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
        server.api("POST", "/api/projects/current", {"id": "default"})
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            expect(chip(page)).to_contain_text("Default project")
            frequency = page.get_by_label("Frequency")
            expect(frequency).to_have_value("433.4M")

            chip(page).click()
            menu = page.locator(".project-menu")
            expect(menu.locator("li button")).to_have_count(3)  # current and two recently used
            expect(menu.get_by_role("button", name="Default project")).to_have_attribute("aria-current", "true")
            expect(menu.get_by_role("button", name="Broken demo")).to_have_count(0)
            menu.get_by_role("link", name="All projects…").click()
            expect(page.get_by_role("region", name="All projects")).to_contain_text("Broken demo")
            page.goto(f"{server.base_url}/#/bench")
            chip(page).click()
            menu = page.locator(".project-menu")
            menu.get_by_role("button", name="DM32 M17 RX").click()
            expect(menu).to_have_count(0)  # picking closes the menu
            expect(chip(page)).to_contain_text("DM32 M17 RX")
            expect(chip(page)).to_contain_text("fw 7c4f06c")
            page.get_by_role("button", name="Free run instead").click()  # a project with a timeline offers it first
            expect(frequency).to_have_value("438.8M")  # the form takes the project's frequency
            expect(page.get_by_role("region", name="Markers")).not_to_contain_text("Voice")

            page.reload()  # the choice is the server's, so it survives a reload
            expect(chip(page)).to_contain_text("DM32 M17 RX")
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
            assert not errors, errors
        finally:
            page.close()


def test_the_list_is_locked_while_recording(browser):
    with start_server(projects=(UV5R,)) as server:
        server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
        server.api("POST", "/api/projects/current", {"id": "default"})
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            server.start_run()
            expect(page.get_by_role("button", name="Stop", exact=True)).to_be_enabled(timeout=10_000)
            chip(page).click()
            menu = page.locator(".project-menu")
            expect(menu).to_contain_text("Stop the run to switch project.")
            expect(menu.get_by_role("button", name="UV-5R Mini FSK messaging")).to_be_disabled()
            server.stop_run()
            expect(menu.get_by_role("button", name="UV-5R Mini FSK messaging")).to_be_enabled(timeout=10_000)
            assert not errors, errors
        finally:
            page.close()


def test_a_read_only_project_cannot_start(browser, tmp_path):
    folder = copy_project(UV5R, tmp_path / "old")
    edit_manifest(folder, lambda m: m.update(workbench=">=9,<10"))
    with start_server(projects=(folder,)) as server:
        server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
        server.api("POST", "/api/projects/current", {"id": "default"})
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            chip(page).click()
            page.locator(".project-menu").get_by_role("button", name="UV-5R Mini FSK messaging").click()
            expect(chip(page)).to_contain_text("read-only")
            expect(page.get_by_text("This project is read-only: it was made for workbench >=9,<10")).to_be_visible()
            expect(page.get_by_role("button", name="Start guided run")).to_be_disabled()
            assert not errors, errors
        finally:
            page.close()


def test_the_chip_says_when_the_project_changed_on_disk(browser, tmp_path):
    folder = copy_project(UV5R, tmp_path / "mine")
    with start_server(projects=(folder,)) as server:
        server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
        server.api("POST", "/api/projects/current", {"id": "default"})
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            chip(page).click()
            page.locator(".project-menu").get_by_role("button", name="UV-5R Mini FSK messaging").click()
            expect(chip(page)).to_contain_text("fw 0.9.2-rc.1")  # the server has made it current
            expect(chip(page)).not_to_contain_text("changed on disk")
            edit_manifest(folder, lambda m: m.update(description="edited"))
            server.api("GET", "/api/projects/uv5r-mini-messaging")  # a project request checks the folder at once
            expect(chip(page)).to_contain_text("changed on disk")
            server.start_run()  # the next run picks the edit up
            expect(chip(page)).not_to_contain_text("changed on disk", timeout=10_000)
            server.stop_run()
            assert not errors, errors
        finally:
            page.close()


def test_the_phone_switches_project_in_the_device_menu(browser):
    with start_server(projects=(UV5R,)) as server:
        server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
        server.api("POST", "/api/projects/current", {"id": "default"})
        page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            header = page.get_by_role("banner")
            expect(header.locator(".project-name")).to_have_count(1)
            expect(header.locator(".brand")).to_have_count(0)
            header.get_by_label("Device options").click()
            header.get_by_label("Switch project").select_option("uv5r-mini-messaging")
            expect(header.locator(".menu-project")).to_have_text("UV-5R Mini FSK messaging")
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
            assert not errors, errors
        finally:
            page.close()


def test_the_desktop_chip_says_project(browser):
    with start_server(projects=(UV5R,)) as server:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            key = page.get_by_role("banner").locator(".project-key")
            expect(key).to_have_text("Project")
            assert key.evaluate("node => getComputedStyle(node).textTransform") == "uppercase"
            expect(chip(page)).to_contain_text("Default project")
            assert not errors, errors
        finally:
            page.close()


def test_the_phone_header_shows_and_switches_the_project(browser):
    with start_server(projects=(UV5R,)) as server:
        server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
        server.api("POST", "/api/projects/current", {"id": "default"})
        page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            header = page.get_by_role("banner")
            button = header.locator(".project-name")
            expect(button).to_contain_text("Default project")
            button.click()
            menu = page.locator(".project-menu")
            expect(menu).to_be_visible()
            box = menu.bounding_box()
            assert box is not None and box["x"] >= 0 and box["x"] + box["width"] <= 390
            rows = menu.locator("li button")
            for index in range(rows.count()):
                row_box = rows.nth(index).bounding_box()
                assert row_box is not None and row_box["height"] >= 44
            menu.get_by_role("button", name="UV-5R Mini FSK messaging").click()
            expect(button).to_contain_text("UV-5R Mini FSK messaging")
            assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
            expect(page.get_by_text("Now in UV-5R Mini FSK messaging").first).to_be_visible()
            bounds = header.bounding_box()
            assert bounds is not None and bounds["height"] <= 48
            assert not errors, errors
        finally:
            page.close()
