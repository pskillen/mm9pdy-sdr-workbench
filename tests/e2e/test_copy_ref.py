import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, watch_errors
from tests.conftest import FIXTURES

pytestmark = pytest.mark.e2e

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}
LONG = "Copy unique reference"
SHORT = "Copy reference"
HOW = "how to read: docs/guide/agents-reading-results.md in the sdr-workbench repo"
FORCE_INSECURE = """
Object.defineProperty(window, 'isSecureContext', { value: false });
Object.defineProperty(Navigator.prototype, 'clipboard', { value: undefined });
"""
# What the copy command would put on the clipboard: the selected part of the focused text box.
RECORD_COPY = """
window.__copied = null;
document.addEventListener('copy', () => {
  const box = document.activeElement;
  window.__copied = box.value.slice(box.selectionStart, box.selectionEnd);
}, true);
"""


@pytest.fixture(scope="module")
def fixture_server():
    """One server and one recorded run (a quiet voice key-up, then a dead carrier) for every test in this file."""
    with start_server(demo_iq=FIXTURES / "uv5r-131941.u8") as server:
        server.record_run(13, "Voice and dead")
        yield server


@pytest.fixture
def context(browser):
    context = browser.new_context(viewport=DESKTOP, permissions=["clipboard-read", "clipboard-write"])
    yield context
    context.close()


def clipboard(page):
    return page.evaluate("navigator.clipboard.readText()")


def expected(server, row, n=None, hint=True):
    """The block the page should write, built from the API and the temporary data folder."""
    lines = block(server, row, n)
    return [*lines, HOW] if hint else lines


def block(server, row, n):
    run_folder = f"{server.data / 'runs'}/{row['project']}/{row['id']}"
    rev = row["current_rev"]
    head = [f"project: {row['project']}", f'run: {row["id"]} "{row["label"]}"', f"revision: {rev}"]
    if n is None:
        return [
            f"SDR Workbench run {row['project']}/{row['id']}/{rev}",
            *head,
            f"run folder: {run_folder}",
            f"revision folder: {run_folder}/analysis/rev-{rev}",
            f"api: /api/runs/{row['project']}/{row['id']}/revs/{rev}/summary",
        ]
    summary = server.api("GET", f"/api/runs/{row['project']}/{row['id']}/revs/{rev}/summary")
    keyup = next(item for item in summary["keyups"] if item["n"] == n)
    return [
        f"SDR Workbench key-up {row['project']}/{row['id']}/{rev}/{n}",
        *head,
        f"key-up: {n}, at {keyup['t0']:.2f} s, {keyup['length_s']:.2f} s long",
        f"run folder: {run_folder}",
        f"revision folder: {run_folder}/analysis/rev-{rev}",
        f"api: /api/runs/{row['project']}/{row['id']}/revs/{rev}/keyups/{n}",
    ]


def open_run(page, server, row):
    open_shell(page, server)
    page.evaluate("id => { location.hash = `#/runs?open=default/${id}`; }", row["id"])
    results = page.get_by_role("region", name="Results", exact=True)
    expect(results.locator("tbody tr").first).to_be_visible(timeout=10_000)
    return results


def test_every_button_copies_its_block_without_the_token(context, fixture_server):
    server = fixture_server
    row = server.runs()[0]
    page = context.new_page()
    try:
        errors = watch_errors(page)
        results = open_run(page, server, row)
        token = server.token()

        results.get_by_role("button", name=LONG).click()
        expect(results.get_by_role("button", name="Copied")).to_be_visible()
        assert clipboard(page).split("\n") == expected(server, row)
        expect(results.get_by_role("button", name=LONG)).to_be_visible()  # back to its label

        results.locator("tbody tr").nth(0).click()
        inspector = page.get_by_role("region", name="Inspector", exact=True)
        expect(inspector.locator(".lanes")).to_be_visible(timeout=10_000)
        inspector.get_by_role("button", name=LONG).click()
        expect(inspector.get_by_role("button", name="Copied")).to_be_visible()
        text = clipboard(page)
        assert text.split("\n") == expected(server, row, 1)
        assert token not in text

        inspector.get_by_role("link", name="Compare with…").click()
        compare = page.get_by_role("region", name="Compare", exact=True)
        expect(page.get_by_role("region", name="Key-up A").locator(".compare-flags")).to_contain_text(
            "Key-up 1", timeout=10_000
        )
        compare.get_by_role("button", name=LONG).click()
        text = clipboard(page)
        first, page_line = text.split("\n\n")
        assert first.split("\n") == expected(server, row, 1, hint=False)
        assert page_line == f"page: #/compare?a={row['project']}/{row['id']}/{row['current_rev']}/1\n{HOW}"
        assert token not in text

        page.evaluate("id => { location.hash = `#/runs`; }", row["id"])
        runs = page.get_by_role("region", name="Runs", exact=True)
        runs.locator(f'[data-run="default/{row["id"]}"]').get_by_role("button", name="Notes and files").click()
        runs.get_by_role("button", name=LONG).click()
        assert clipboard(page).split("\n") == expected(server, row)

        server.api("POST", "/api/projects/current", {"id": "default"})
        page.evaluate("location.hash = '#/project?section=overview'")
        project = page.get_by_role("region", name="Project", exact=True)
        project.get_by_role("button", name=LONG).click()
        text = clipboard(page)
        detail = server.api("GET", "/api/projects/default")
        assert text.split("\n")[0] == "SDR Workbench project default"
        assert f"project folder: {detail['path']}" in text
        assert f"runs folder: {server.data / 'runs'}/default" in text
        assert text.endswith(f"api: /api/projects/default\n{HOW}")
        assert token not in text
        assert not errors, errors
    finally:
        page.close()


def test_without_a_secure_clipboard_the_copy_command_does_the_job(browser, fixture_server):
    row = fixture_server.runs()[0]
    context = browser.new_context(viewport=DESKTOP)
    context.add_init_script(FORCE_INSECURE)
    context.add_init_script(RECORD_COPY)
    page = context.new_page()
    try:
        results = open_run(page, fixture_server, row)
        assert page.evaluate("window.isSecureContext === false && navigator.clipboard === undefined")
        results.get_by_role("button", name=LONG).click()
        expect(results.get_by_role("button", name="Copied")).to_be_visible()
        assert page.evaluate("window.__copied").split("\n") == expected(fixture_server, row)
        expect(page.locator("dialog[open]")).to_have_count(0)
    finally:
        context.close()


def test_when_nothing_can_copy_a_box_opens_with_the_text_selected(browser, fixture_server):
    row = fixture_server.runs()[0]
    context = browser.new_context(viewport=DESKTOP)
    context.add_init_script(FORCE_INSECURE)
    context.add_init_script("document.execCommand = () => false;")
    page = context.new_page()
    try:
        results = open_run(page, fixture_server, row)
        results.get_by_role("button", name=LONG).click()
        box = page.get_by_role("dialog", name="Copy this reference")
        expect(box).to_be_visible()
        expect(box).to_contain_text("Your browser would not copy it for the page.")
        text = box.get_by_role("textbox").input_value()
        assert text.split("\n") == expected(fixture_server, row)
        selected = page.evaluate(
            "(() => { const b = document.activeElement; return b.value.slice(b.selectionStart, b.selectionEnd); })()"
        )
        assert selected == text
        box.get_by_role("button", name="Close").click()
        expect(page.locator("dialog[open]")).to_have_count(0)
    finally:
        context.close()


def test_a_phone_reads_copy_reference_with_a_touch_sized_button_that_fits(browser, fixture_server):
    row = fixture_server.runs()[0]
    context = browser.new_context(viewport=PHONE, permissions=["clipboard-read", "clipboard-write"])
    page = context.new_page()
    try:
        results = open_run(page, fixture_server, row)
        results.get_by_role("button", name=SHORT).click()
        expect(results.get_by_role("button", name="Copied")).to_be_visible()
        assert clipboard(page).split("\n") == expected(fixture_server, row)
        results.locator("tbody tr, .keyup-row").first.click()
        inspector = page.get_by_role("region", name="Inspector", exact=True)
        button = inspector.get_by_role("button", name=SHORT)
        expect(button).to_be_visible(timeout=10_000)
        assert button.bounding_box()["height"] >= 44
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        button.click()
        assert clipboard(page).split("\n") == expected(fixture_server, row, 1)
        for edge in inspector.locator(".inspector-head > *").all():
            box = edge.bounding_box()
            assert box is None or box["x"] + box["width"] <= PHONE["width"] + 0.5
    finally:
        context.close()


def test_a_run_recorded_on_the_bench_copies_with_its_label(browser):
    with start_server(demo_iq=FIXTURES / "uv5r-131941.u8") as server:
        context = browser.new_context(viewport=DESKTOP, permissions=["clipboard-read", "clipboard-write"])
        page = context.new_page()
        try:
            open_shell(page, server)
            band = page.get_by_role("region", name="Recording status")
            server.start_run("Fresh label")
            expect(band.get_by_role("button", name="Stop", exact=True)).to_be_enabled(timeout=10_000)
            page.wait_for_timeout(6000)
            server.stop_run()
            toast = page.get_by_role("status").filter(has_text="Results updated")
            expect(toast).to_be_visible(timeout=30_000)
            toast.get_by_role("button", name="Show").click()
            results = page.get_by_role("region", name="Results", exact=True)
            expect(results.locator("tbody tr").first).to_be_visible(timeout=10_000)
            results.get_by_role("button", name=LONG).click()
            expect(results.get_by_role("button", name="Copied")).to_be_visible()
            assert "run: " in clipboard(page) and '"Fresh label"' in clipboard(page)
        finally:
            context.close()


def test_the_box_gives_the_focus_back_to_the_button_when_it_closes(browser, fixture_server):
    row = fixture_server.runs()[0]
    context = browser.new_context(viewport=DESKTOP)
    context.add_init_script(FORCE_INSECURE)
    context.add_init_script("document.execCommand = () => false;")
    page = context.new_page()
    try:
        results = open_run(page, fixture_server, row)
        button = results.get_by_role("button", name=LONG)
        button.focus()
        button.press("Enter")
        expect(page.get_by_role("dialog", name="Copy this reference")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator("dialog[open]")).to_have_count(0)
        expect(button).to_be_focused()
    finally:
        context.close()
