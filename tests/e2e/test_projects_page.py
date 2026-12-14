import json
from datetime import UTC, datetime, timedelta

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, watch_errors
from tests.project_helpers import DM32, UV5R

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("width", [1440, 390])
def test_recent_picker_and_all_projects(browser, width):
    with start_server(projects=(UV5R, DM32)) as server:
        server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
        server.api("POST", "/api/projects/current", {"id": "default"})
        # The manager caches usage, so create an old run before the first list read for the unused DM32 project.
        folder = server.data / "runs" / "dm32-m17-rx" / "old"
        folder.mkdir(parents=True)
        (folder / "run.json").write_text(json.dumps({"started": (datetime.now(UTC) - timedelta(days=8)).isoformat()}))
        page = browser.new_page(
            viewport={"width": width, "height": 900}, is_mobile=width == 390, has_touch=width == 390
        )
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            page.locator(".project-switch summary").click()
            menu = page.locator(".project-menu")
            expect(menu.get_by_role("button", name="UV-5R Mini FSK messaging")).to_be_visible()
            expect(menu.get_by_role("button", name="DM32 M17 RX")).to_have_count(0)
            menu.get_by_role("link", name="All projects…").click()
            view = page.get_by_role("region", name="All projects")
            row = view.get_by_role("listitem").filter(has_text="DM32 M17 RX")
            expect(row).to_be_visible()
            expect(row.get_by_role("link", name="Runs")).to_have_attribute("href", "#/runs?project=dm32-m17-rx")
            expect(row.get_by_role("link", name="Details")).to_have_attribute("href", "#/project?id=dm32-m17-rx")
            view.get_by_label("Search projects").fill("dm32")
            expect(view.get_by_role("listitem")).to_have_count(1)
            row.get_by_role("button", name="Open").click()
            expect(row).to_contain_text("current")
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
            assert not errors, errors
        finally:
            page.close()
