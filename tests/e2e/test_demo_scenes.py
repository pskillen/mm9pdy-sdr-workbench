"""The screenshot scenes in scripts/demo_shot.py still match the interface: a scene that no longer finds what it expects
fails here, not for the next person who needs a picture."""

import pytest

from scripts import demo_shot
from scripts.demo_shot import open_shell, runs_open_scene, start_server, watch_errors

pytestmark = pytest.mark.e2e


def test_the_runs_open_scene_runs_to_the_end_on_both_layouts(browser):
    with start_server(demo_iq=demo_shot._FIXTURE_IQ) as server:
        for viewport in ({"width": 1440, "height": 900}, {"width": 390, "height": 844}):
            page = browser.new_page(viewport=viewport)
            try:
                errors = watch_errors(page)
                open_shell(page, server)
                runs_open_scene(page, server)
                assert not errors, errors
            finally:
                page.close()


@pytest.mark.parametrize("scene", ["inspector-dmr", "inspector-m17", "inspector-ysf"])
def test_the_mode_inspector_scenes_run_on_both_layouts(browser, tmp_path, scene):
    with start_server(demo_iq=demo_shot._scene_iq(scene, tmp_path)) as server:
        for viewport in ({"width": 1440, "height": 900}, {"width": 390, "height": 844}):
            phone = viewport["width"] == 390
            page = browser.new_page(viewport=viewport, is_mobile=phone, has_touch=phone)
            try:
                errors = watch_errors(page)
                open_shell(page, server)
                demo_shot.EYE_SCENES[scene](page, server)
                assert not errors, errors
            finally:
                page.close()


@pytest.mark.parametrize("mode", ["m17", "dmr", "nxdn", "p25", "ysf"])
@pytest.mark.parametrize("viewport", [{"width": 1440, "height": 900}, {"width": 390, "height": 844}])
def test_expect_without_sync_shows_one_warning_and_measurements(browser, tmp_path, mode, viewport):
    import json

    from playwright.sync_api import expect

    project = demo_shot._scene_projects("inspector-expect", tmp_path)[0]
    manifest_path = project / "project.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["analysers"]["nxdn"] = {"mode": "off"}
    manifest["analysers"][mode] = {"mode": "expect"}
    manifest_path.write_text(json.dumps(manifest))
    with start_server(demo_iq=demo_shot._scene_iq("inspector-expect", tmp_path), projects=(project,)) as server:
        phone = viewport["width"] == 390
        page = browser.new_page(viewport=viewport, is_mobile=phone, has_touch=phone)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
            results = demo_shot.record_and_show(page, server, 3.5)
            row = results.locator("tbody tr").first
            expect(row.locator("td.decode .badge-warn")).to_have_text("no frame sync")
            expect(row.locator("td.decode")).to_contain_text(mode.upper())
            demo_shot.inspect_keyup(page, results, row)
            card = page.get_by_role("region", name=mode.upper(), exact=True)
            expect(card.locator(".acard-status.badge-warn")).to_have_text("no frame sync")
            expect(card.locator(".acard-status.badge-on")).to_have_count(0)
            expect(card.locator(".acard-compact")).to_have_count(0)
            expect(card).to_contain_text("sync")
            expect(card.locator(".acard-values")).to_be_visible()
            assert card.locator(".acard-values tr").count() > 1  # available measurements accompany the sync flag
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
            assert not errors, errors
        finally:
            page.close()


def test_inspector_expect_scene_runs_on_both_layouts(browser, tmp_path):
    project = demo_shot._scene_projects("inspector-expect", tmp_path)
    with start_server(demo_iq=demo_shot._scene_iq("inspector-expect", tmp_path), projects=project) as server:
        for viewport in ({"width": 1440, "height": 900}, {"width": 390, "height": 844}):
            phone = viewport["width"] == 390
            page = browser.new_page(viewport=viewport, is_mobile=phone, has_touch=phone)
            try:
                errors = watch_errors(page)
                open_shell(page, server)
                demo_shot.inspector_expect_scene(page, server)
                assert not errors, errors
            finally:
                page.close()


def test_inspector_lora_scene_runs_on_both_layouts(browser, tmp_path):
    with start_server(demo_iq=demo_shot._scene_iq("inspector-lora", tmp_path)) as server:
        for viewport in ({"width": 1440, "height": 900}, {"width": 390, "height": 844}):
            phone = viewport["width"] == 390
            page = browser.new_page(viewport=viewport, is_mobile=phone, has_touch=phone)
            try:
                errors = watch_errors(page)
                open_shell(page, server)
                demo_shot.DEMO_SCENES["inspector-lora"](page, server)
                assert not errors, errors
            finally:
                page.close()


@pytest.mark.parametrize("scene", ["analyse-as", "manual-cover", "manual-keyup", "results-no-keyups"])
def test_keyup_edit_scenes_on_both_layouts(browser, tmp_path, scene):
    with start_server(demo_iq=demo_shot._scene_iq(scene, tmp_path)) as server:
        for viewport in ({"width": 1440, "height": 900}, {"width": 390, "height": 844}):
            phone = viewport["width"] == 390
            page = browser.new_page(viewport=viewport, is_mobile=phone, has_touch=phone)
            try:
                errors = watch_errors(page)
                open_shell(page, server)
                demo_shot.FIXTURE_SCENES[scene](page, server)
                assert not errors, errors
            finally:
                page.close()
