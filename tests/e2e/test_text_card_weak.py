"""The Inspector renders weak 5RM checks as warnings."""

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server

pytestmark = pytest.mark.e2e


def test_weak_text_card_values(browser):
    with start_server() as server:
        page = browser.new_page()
        try:
            open_shell(page, server)
            page.evaluate("""async () => {
              const { h, render } = await import('preact');
              const { ValuesTable } = await import('./static/views/analyser-card.js');
              const mount = document.createElement('div');
              mount.id = 'weak-test';
              document.body.appendChild(mount);
              render(h(ValuesTable, { analyser: "text5rm", values: { text5rm_ok: true, text5rm_weak: true, other: true } }), mount);
            }""")
            table = page.locator("#weak-test")
            expect(table.locator("tr", has_text="text5rm_ok").locator(".badge-warn")).to_have_text("ok (weak)")
            expect(table.locator("tr", has_text="text5rm_weak").locator(".badge-warn")).to_have_text("weak")
            expect(table.locator("tr", has_text="text5rm_").locator(".chip-on")).to_have_count(0)
            expect(table.locator("tr", has_text="other").locator(".chip-on")).to_have_text("yes")
        finally:
            page.close()
