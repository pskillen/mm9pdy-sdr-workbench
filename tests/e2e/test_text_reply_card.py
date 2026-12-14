"""The Inspector displays the two scalar 5RM reply fields."""

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server

pytestmark = pytest.mark.e2e


def test_reply_card_values(browser):
    with start_server() as server:
        page = browser.new_page()
        try:
            open_shell(page, server)
            page.evaluate("""async () => {
              const { h, render } = await import('preact');
              const { ValuesTable } = await import('./static/views/analyser-card.js');
              const mount = document.createElement('div');
              mount.id = 'reply-test';
              document.body.appendChild(mount);
              render(h(ValuesTable, { analyser: 'text5rm', values: {
                text5rm_reply_to_sender: 2, text5rm_reply_to_number: 167
              } }), mount);
            }""")
            table = page.locator("#reply-test")
            expect(table.locator("tr", has_text="text5rm_reply_to_sender").locator("td")).to_have_text("2")
            expect(table.locator("tr", has_text="text5rm_reply_to_number").locator("td")).to_have_text("167")
            expect(table).not_to_contain_text("[object Object]")
        finally:
            page.close()
