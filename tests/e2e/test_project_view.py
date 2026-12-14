import json
import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, watch_errors
from tests.project_helpers import DM32, UV5R, copy_project, edit_manifest

pytestmark = pytest.mark.e2e

DESKTOP = {"width": 1440, "height": 900}


def show(page, server, project, section):
    server.api("POST", "/api/projects/current", {"id": project})
    page.goto(f"{server.base_url}/#/project?section={section}")
    page.reload()
    return page.get_by_role("region", name="Project", exact=True)


UV5R_SECTIONS = {
    "overview": ["Validates with no problems", "UV-5R Mini FSK messaging", "Radio A sends"],
    "frequencies": ["433.400 MHz", "12.5 kHz", "No dongle settings"],
    "tags": ["radio", "A, B", "Armed send", "kind=data"],
    "analysers": ["levels", "built-in", "fsk_frame_timing", "Self-test not run", "min_preamble_bits"],
    "tests": ["voice-has-audio", "levels.rms_dev_audio_hz >= 20", "seq-increments", "applies to tags kind=data"],
    "decode": ["bk4819-2fsk@2", "this project"],
    "timelines": ["Bench 2: Radio A, then Radio B", "A · voice", "expects 1 key-up"],
    "actions": ["No actions"],
    "files": ["No files/ folder"],
}
DM32_SECTIONS = {
    "overview": ["DM32 M17 RX", "Gain is automatic"],
    "frequencies": ["438.800 MHz", "Hotspot TX", "Gain", "auto", "can clip a strong signal"],
    "tags": ["variant", "A3-RF, A1-80", "No markers"],
    "analysers": ["detector", "None: this project uses only the built-in analysers"],
    "tests": ["halves", "rx_chain.corner_hz <= 300 and rx_chain.order == 1", "the whole run"],
    "decode": ["bk4819-2fsk@1", "built in"],
    "timelines": ["L3 RX-A", "Pick the variant", "recording from boot"],
    "actions": ["send6", "rx-chain", "{run_dir}", "LAB_SRC", "results"],
    "files": ["files/lab_layout.json"],
}


@pytest.mark.parametrize(
    ("project", "folder", "sections"),
    [("uv5r-mini-messaging", UV5R, UV5R_SECTIONS), ("dm32-m17-rx", DM32, DM32_SECTIONS)],
)
def test_every_section_renders(browser, project, folder, sections):
    with start_server(projects=(folder,)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            for section, wanted in sections.items():
                view = show(page, server, project, section)
                expect(view).to_contain_text(wanted[0], timeout=10_000)
                if section == "analysers":
                    view.locator("summary", has_text="levels").click()  # a built-in's text loads when opened
                    expect(view.locator(".md").first).to_contain_text("Measures one key-up", timeout=10_000)
                for text in wanted:
                    expect(view).to_contain_text(text)
                expect(view).not_to_contain_text("Loading")
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
            assert not errors, errors
        finally:
            page.close()


def test_a_script_in_markdown_is_text_and_bad_links_are_not_links(browser, tmp_path):
    folder = copy_project(UV5R, tmp_path / "hostile")
    (folder / "README.md").write_text(
        '# Hostile\n\n<script>window.pwned = 1</script>\n\n<img src=x onerror="window.pwned = 2">\n\n'
        "[click](javascript:window.pwned=3) [data](data:text/html,<b>x</b>) [fine](https://example.org)\n",
        encoding="utf-8",
    )
    with start_server(projects=(folder,)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            view = show(page, server, "uv5r-mini-messaging", "overview")
            expect(view.locator(".md")).to_contain_text("<script>window.pwned = 1</script>", timeout=10_000)
            expect(view.locator(".md")).to_contain_text("[click](javascript:")
            assert page.evaluate("window.pwned === undefined")
            assert page.locator(".md script, .md img").count() == 0
            assert page.locator(".md a[href^='javascript'], .md a[href^='data']").count() == 0
            link = view.locator(".md a[href='https://example.org']")
            expect(link).to_have_attribute("rel", re.compile("noopener"))
            expect(link).to_have_attribute("target", "_blank")
            assert not errors, errors
        finally:
            page.close()


def test_switching_project_changes_the_pins_the_markers_and_the_free_run_frequency(browser):
    with start_server(projects=(UV5R, DM32)) as server:
        for identity in ("uv5r-mini-messaging", "dm32-m17-rx", "default"):
            server.api("POST", "/api/projects/current", {"id": identity})
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            pins = page.get_by_role("region", name="Project pins")
            expect(pins).to_contain_text("made for >=1.0,<2")
            expect(pins).to_contain_text("not pinned")  # the default project pins no firmware
            frequency = page.get_by_label("Frequency")
            expect(frequency).to_have_value("433.4M")

            header = page.get_by_role("banner")
            header.locator(".project-switch summary").click()
            expect(header.locator(".project-menu")).to_contain_text("sdr-workbench projects add <path>")
            header.get_by_role("button", name="DM32 M17 RX").click()
            expect(pins).to_contain_text("dm32-mod 7c4f06c")
            expect(pins).to_contain_text("shown only")
            page.get_by_role("button", name="Free run instead").click()  # a project with a timeline offers it first
            expect(frequency).to_have_value("438.8M")
            channel = page.get_by_label("Channel")
            expect(channel).to_contain_text("Hotspot TX (DIG 438.8) · 438.800 MHz")
            expect(page.get_by_role("region", name="Markers")).not_to_contain_text("Voice")

            channel.select_option("other")  # Other... leaves the typed value to the Frequency field
            expect(frequency).to_be_focused()
            frequency.fill("446.0M")
            expect(channel).to_have_value("other")

            header.locator(".project-switch summary").click()
            header.get_by_role("button", name="UV-5R Mini FSK messaging").click()
            expect(pins).to_contain_text("uv5rmini-mod 0.9.2-rc.1")
            page.get_by_role("button", name="Free run instead").click()  # a new project starts on its guided run
            expect(frequency).to_have_value("433.4M")
            expect(page.get_by_role("region", name="Markers")).to_contain_text("Armed send")
            assert not errors, errors
        finally:
            page.close()


def test_a_project_outside_its_range_shows_the_mismatch_banner_and_the_reason(browser, tmp_path):
    folder = copy_project(UV5R, tmp_path / "old")
    edit_manifest(folder, lambda manifest: manifest.update(workbench=">=9,<10"))
    with start_server(projects=(folder,)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
            pins = page.get_by_role("region", name="Project pins")
            expect(pins).to_contain_text("Read-only: made for workbench >=9,<10", timeout=10_000)
            expect(pins.locator(".pin-bad")).to_be_visible()
            expect(page.get_by_role("button", name="Start guided run")).to_be_disabled()
            assert not errors, errors
        finally:
            page.close()


def test_the_pins_say_when_the_project_changed_on_disk(browser, tmp_path):
    folder = copy_project(UV5R, tmp_path / "mine")
    with start_server(projects=(folder,)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
            pins = page.get_by_role("region", name="Project pins")
            expect(pins).to_contain_text("uv5rmini-mod", timeout=10_000)
            expect(pins).not_to_contain_text("changed on disk")
            edit_manifest(folder, lambda manifest: manifest.update(description="edited"))
            server.api("GET", "/api/projects/uv5r-mini-messaging")  # a project request checks the folder at once
            expect(pins).to_contain_text("Project changed on disk: the next run uses the new version")
            server.start_run()
            expect(pins).not_to_contain_text("changed on disk", timeout=10_000)
            server.stop_run()
            assert not errors, errors
        finally:
            page.close()


def test_switching_is_disabled_while_a_run_records(browser):
    with start_server(projects=(UV5R,)) as server:
        for identity in ("uv5r-mini-messaging", "default"):
            server.api("POST", "/api/projects/current", {"id": identity})
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            server.start_run()
            expect(page.get_by_role("button", name="Stop", exact=True)).to_be_enabled(timeout=10_000)
            header = page.get_by_role("banner")
            header.locator(".project-switch summary").click()
            menu = header.locator(".project-menu")
            expect(menu).to_contain_text("Stop the run to switch project.")
            expect(menu.get_by_role("button", name="UV-5R Mini FSK messaging")).to_be_disabled()
            assert not errors, errors
        finally:
            server.stop_run()
            page.close()


def test_environment_names_show_set_or_missing_and_never_a_value(browser, monkeypatch):
    monkeypatch.setenv("LAB_SRC", "secret-value-1234")
    with start_server(projects=(DM32,)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            view = show(page, server, "dm32-m17-rx", "actions")
            expect(view.locator(".env").first).to_contain_text("LAB_SRC: set", timeout=10_000)
            for section in ("overview", "frequencies", "tests", "timelines", "actions", "files"):
                view = show(page, server, "dm32-m17-rx", section)
                expect(view).not_to_contain_text("Loading", timeout=10_000)
                assert "secret-value-1234" not in page.content()
                assert "secret-value-1234" not in page.inner_text("body")
            for path in ("/api/projects", "/api/projects/dm32-m17-rx", "/api/dongle/defaults"):
                assert "secret-value-1234" not in json.dumps(server.api("GET", path)), path
            assert not errors, errors
        finally:
            page.close()


def test_a_missing_environment_name_says_missing(browser, monkeypatch):
    monkeypatch.delenv("LAB_SRC", raising=False)
    with start_server(projects=(DM32,)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            open_shell(page, server)
            view = show(page, server, "dm32-m17-rx", "actions")
            expect(view.locator(".env").first).to_contain_text("LAB_SRC: missing", timeout=10_000)
        finally:
            page.close()


def test_the_phone_shows_one_section_at_a_time(browser):
    with start_server(projects=(UV5R,)) as server:
        page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            view = show(page, server, "uv5r-mini-messaging", "overview")
            expect(view.get_by_role("link", name="Overview")).to_have_attribute("aria-expanded", "true")
            expect(view.get_by_text("Validates with no problems")).to_be_visible(timeout=10_000)
            view.get_by_role("link", name="Tests").click()
            expect(view.get_by_role("link", name="Tests")).to_have_attribute("aria-expanded", "true")
            expect(view.get_by_role("link", name="Overview")).to_have_attribute("aria-expanded", "false")
            expect(view.get_by_text("voice-has-audio").first).to_be_visible(timeout=10_000)
            expect(view.get_by_text("Validates with no problems")).to_have_count(0)
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
            assert not errors, errors
        finally:
            page.close()
