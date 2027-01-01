import json

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, watch_errors
from tests.project_helpers import UV5R
from workbench.analysis import builtins, external
from workbench.project import schema

pytestmark = pytest.mark.e2e

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}
RESULTS_KEYS = json.loads(external.SCHEMA_FILE.read_text(encoding="utf-8"))["properties"]


def catalog(page):
    return page.get_by_role("region", name="Catalog", exact=True)


def test_filter_to_rms_dev_finds_the_levels_value_and_narrows_every_section(browser, server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, server)
        page.get_by_role("navigation", name="Views").get_by_role("link", name="Catalog").click()
        expect(page).to_have_url(f"{server.base_url}/#/catalog")
        expect(page.locator("[data-analyser]")).to_have_count(len(builtins.NAMES), timeout=10_000)
        for name in ("Analysers", "Tests", "Values a test can read", "Timeline step blocks", "Action kinds"):
            expect(page.get_by_role("navigation", name="Catalog sections")).to_contain_text(name)
        expect(page.locator("[data-block]")).to_have_count(
            len(schema.BLOCKS)
        )  # every timeline block, with nothing typed

        page.get_by_role("searchbox", name="Filter the catalog").fill("rms_dev")
        expect(page.locator("[data-ref='levels.rms_dev_audio_hz']")).to_be_visible()
        expect(page.locator("[data-analyser]")).to_have_count(1)  # only levels has it
        expect(page.locator("[data-block]")).to_have_count(0)  # the other sections narrowed away
        expect(page.locator("[data-values] li")).to_have_count(1)
        expect(catalog(page).get_by_role("status")).to_contain_text("matches")

        page.get_by_role("searchbox", name="Filter the catalog").fill("zzzz-nothing")
        expect(page.get_by_text("Nothing in the catalog matches")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert not errors, errors
    finally:
        page.close()


def test_the_catalog_lists_the_code_not_a_copy(browser, server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, server)
        page.goto(f"{server.base_url}/#/catalog?section=sdk")
        page.reload()
        expect(page.locator("[data-sdk]").first).to_be_visible(timeout=10_000)
        expect(page.locator("[data-sdk=verdict]")).to_contain_text("A verdict for the result")
        expect(page.locator("[data-sdk=Run]")).to_contain_text("previous")
        expect(page.locator("[data-test-kind]")).to_have_count(2)
        expect(page.locator("[data-action-kind]")).to_have_count(len(schema.ACTION_KINDS))
        expect(page.locator("[data-results-key]")).to_have_count(len(RESULTS_KEYS))
        expect(page.get_by_role("link", name="Download the full schema")).to_have_attribute(
            "href", "api/catalog/results-schema.json"
        )
        assert not errors, errors
    finally:
        page.close()


def test_an_analyser_card_opens_to_options_values_and_its_description(browser, server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, server)
        page.goto(f"{server.base_url}/#/catalog")
        page.reload()
        card = page.locator("[data-analyser=fsk4]")
        expect(card).to_be_visible(timeout=10_000)
        card.locator("> details > summary").click()
        # fsk4 offers no options (the old protocol option is gone) but emits a protocol value at 2400 Bd
        expect(card).to_contain_text("fsk4.protocol")
        expect(card).not_to_contain_text("fsk4.m17_src")
        expect(card).to_contain_text("No options.")
        expect(card).to_contain_text("fsk4.outer_hz")
        expect(card.locator(".md")).to_be_hidden()  # the sidecar is collapsed until asked for
        card.locator(".cat-sidecar summary").click()
        expect(card.locator(".md")).to_contain_text("four-level FSK")
        for mode, value in (
            ("dmr", "dmr.dmr_colour_code"),
            ("ysf", "ysf.ysf_dg_id"),
            ("m17", "m17.m17_src"),
            ("am", "am.over_modulation"),
            ("ssb", "ssb.sideband"),
        ):
            mode_card = page.locator(f"[data-analyser={mode}]")
            mode_card.locator("> details > summary").click()
            expect(mode_card).to_contain_text(value)
        assert not errors, errors
    finally:
        page.close()


def test_the_phone_gets_a_single_column_and_a_catalog_tab(browser, server):
    page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(page)
        open_shell(page, server)
        page.get_by_role("navigation", name="Views").get_by_role("link", name="Catalog").click()
        expect(catalog(page)).to_be_visible()
        expect(page.locator("[data-analyser]")).to_have_count(len(builtins.NAMES), timeout=10_000)
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        nav = page.get_by_role("navigation", name="Catalog sections").bounding_box()
        body = page.locator(".catalog-body").bounding_box()
        assert nav["x"] == body["x"] and nav["width"] == body["width"], "one column"
        assert not errors, errors
    finally:
        page.close()


def test_the_project_tab_still_lists_the_built_in_analysers_from_the_new_source(browser):
    with start_server(projects=(UV5R,)) as server:
        page = browser.new_page(viewport=DESKTOP)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            server.api("POST", "/api/projects/current", {"id": "uv5r-mini-messaging"})
            page.goto(f"{server.base_url}/#/project?section=analysers")
            page.reload()
            view = page.get_by_role("region", name="Project", exact=True)
            built_in = view.locator("li.card").filter(has=page.locator(".badge", has_text="built-in"))
            expect(built_in).to_have_count(len(builtins.NAMES), timeout=10_000)
            for row in builtins.declared():
                scope = builtins.SCOPE_WORDS[row["scope"]]
                expect(view.locator("li.card", has_text=row["name"]).first).to_contain_text(
                    f"v{row['version']} · {scope} scope"
                )
            assert not errors, errors
        finally:
            page.close()


def test_a_catalog_copy_button_copies_and_over_plain_http_opens_the_box(browser, server):
    context = browser.new_context(viewport=DESKTOP, permissions=["clipboard-read", "clipboard-write"])
    page = context.new_page()
    try:
        open_shell(page, server)
        page.goto(f"{server.base_url}/#/catalog")
        page.reload()
        copy = page.locator("[data-ref='levels.rms_dev_audio_hz'] .copy").first
        expect(copy).to_be_visible(timeout=10_000)
        copy.click()
        expect(copy).to_have_text("Copied")
        assert page.evaluate("navigator.clipboard.readText()") == "levels.rms_dev_audio_hz"
    finally:
        context.close()
    # No clipboard at all (plain http on the LAN) and no copy command: the box opens instead of failing silently.
    context = browser.new_context(viewport=DESKTOP)
    context.add_init_script(
        "Object.defineProperty(window, 'isSecureContext', { value: false }); document.execCommand = () => false;"
    )
    page = context.new_page()
    try:
        open_shell(page, server)
        page.goto(f"{server.base_url}/#/catalog")
        page.reload()
        copy = page.locator("[data-ref='levels.rms_dev_audio_hz'] .copy").first
        expect(copy).to_be_visible(timeout=10_000)
        copy.click()
        expect(page.get_by_role("dialog", name="Copy this text")).to_be_visible()
    finally:
        context.close()
