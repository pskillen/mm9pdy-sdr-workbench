import pytest
from playwright.sync_api import expect

from scripts.demo_shot import (
    _scene_projects,
    inspector_fsk_scene,
    open_shell,
    plugin_values_scene,
    start_server,
    watch_errors,
)

pytestmark = pytest.mark.e2e

DESKTOP = {"width": 1440, "height": 900}


def test_the_inspector_lists_the_projects_own_analysers_with_one_ok_and_one_error(browser, tmp_path):
    with start_server(projects=_scene_projects("plugin-values", tmp_path)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            plugin_values_scene(page, server)  # asserts the ok and error sections itself
            section = page.get_by_role("region", name="Custom analysers")
            expect(section.locator('[data-analyser="fsk_frame_timing"]').get_by_text("ok", exact=True)).to_be_visible()
            expect(section.locator('[data-analyser="lab_check"]').get_by_text("lab_check.py line 6")).to_be_visible()
            assert not errors
        finally:
            page.close()


def test_a_run_under_the_default_project_has_no_custom_analysers_section(browser, server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        open_shell(page, server)
        inspector_fsk_scene(page, server)
        expect(page.get_by_role("region", name="Custom analysers")).to_have_count(0)
    finally:
        page.close()
