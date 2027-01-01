"""Exercise manual capture spans through the browser and the real analysis lane."""

import pytest
from playwright.sync_api import expect

from scripts import demo_shot

pytestmark = pytest.mark.e2e


def _current(server):
    rev = server.api("GET", "/api/runs/current")["analysis"]["current_rev"]
    return server.api("GET", f"/api/runs/current/revs/{rev}/summary")


def _apply(page):
    page.locator(".choice-bar").get_by_role("button", name="Re-analyse", exact=True).click()


def _show(page, rev):
    toast = page.get_by_role("status").filter(has_text=f"Results updated (rev {rev})")
    expect(toast).to_be_visible(timeout=60_000)
    toast.get_by_role("button", name="Show", exact=True).click()


@pytest.mark.parametrize("width", [1440, 390], ids=["desktop", "phone"])
def test_add_move_remove_covering_keyup(browser, width):
    phone = width == 390
    with (
        demo_shot.start_server(demo_iq=demo_shot._FIXTURE_IQ) as server,
        browser.new_page(viewport={"width": width, "height": 900}, is_mobile=phone, has_touch=phone) as page,
    ):
        errors = demo_shot.watch_errors(page)
        demo_shot.open_shell(page, server)
        results = demo_shot.record_and_show(page, server, max_s=13)
        original = _current(server)
        rev = original["rev"]
        first, second = original["keyups"]
        total = server.api("GET", f"/api/runs/current/revs/{rev}/capture")["values"]["seconds"]

        results.get_by_role("button", name="Mark key-up", exact=True).click()
        overview = results.get_by_role("group", name="Capture overview")
        expect(overview.get_by_role("button", name=f"Key-up {first['n']}", exact=True)).to_be_disabled()
        canvas = overview.locator("canvas")
        expect(canvas).to_be_visible()
        canvas.scroll_into_view_if_needed()
        box = canvas.bounding_box()
        assert box is not None
        y = box["y"] + box["height"] / 2
        x0 = box["x"] + max(0, first["t0"] - 0.03) / total * box["width"]
        x1 = box["x"] + (second["t1"] + 0.03) / total * box["width"]
        if phone:
            page.touchscreen.tap(x0, y)
            page.touchscreen.tap(x1, y)
        else:
            page.mouse.move(x0, y)
            page.mouse.down()
            page.mouse.move(x1, y, steps=6)
            page.mouse.up()

        expect(results.get_by_text("Replaces 2 detected key-ups", exact=True)).to_be_visible()
        results.get_by_role("button", name="Add key-up", exact=True).click()
        expect(results.locator("tbody tr")).to_have_count(2)
        assert _current(server)["rev"] == rev
        expect(results.locator(".detection-track .manual")).to_have_count(1)
        _apply(page)
        _show(page, rev + 1)

        inspector = page.get_by_role("region", name="Inspector", exact=True)
        header = inspector.locator(".inspector-head")
        expect(header.get_by_text("manual", exact=True)).to_be_visible()
        covered = _current(server)
        (manual,) = covered["keyups"]
        assert manual["manual"]
        assert len(covered["keyup_notices"]) == 2

        if phone:
            inspector.get_by_role("button", name="← Back", exact=True).click()
        expect(
            results.get_by_text(f"Automatic key-up #{first['n']} overlaps manual key-up", exact=False)
        ).to_be_visible()
        expect(results.locator("tbody tr")).to_have_count(1)
        expect(results.locator(f"tbody tr[data-keyup='{first['n']}']")).to_have_count(0)
        expect(results.locator(f"tbody tr[data-keyup='{second['n']}']")).to_have_count(0)
        if phone:
            overview.get_by_role("button", name=f"Key-up {manual['n']}, manual", exact=True).click()

        inspector.get_by_role("button", name="Edit span", exact=True).click()
        expect(inspector.get_by_text("Replaces 2 detected key-ups", exact=True)).to_be_visible()
        inspector.get_by_label("End (s)", exact=True).fill(str(first["t1"]))
        expect(inspector.get_by_text("Replaces 1 detected key-up", exact=True)).to_be_visible()
        inspector.get_by_role("button", name="Save span", exact=True).click()
        _apply(page)
        _show(page, rev + 2)
        expect(inspector.locator(".inspector")).to_have_attribute("data-rev", str(rev + 2))
        expect(header.get_by_text("manual", exact=True)).to_be_visible()
        moved = _current(server)
        saved = next(row for row in moved["keyups"] if row.get("manual"))
        assert saved["manual"] == manual["manual"]
        assert saved["t1"] == first["t1"]
        assert [row["n"] for row in moved["keyups"] if not row.get("manual")] == [second["n"]]

        inspector.get_by_role("button", name="Remove key-up", exact=True).click()
        _apply(page)
        _show(page, rev + 3)
        expect(results.locator("tbody tr")).to_have_count(2)
        expect(results.locator(".revision-notes")).to_have_count(0)
        assert [row["n"] for row in _current(server)["keyups"]] == [first["n"], second["n"]]
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert not errors, errors


@pytest.mark.parametrize("width", [1440, 390], ids=["desktop", "phone"])
def test_mark_zero_detections_with_keyboard(browser, tmp_path, width):
    phone = width == 390
    iq = demo_shot._scene_iq("results-no-keyups", tmp_path)
    with (
        demo_shot.start_server(demo_iq=iq) as server,
        browser.new_page(viewport={"width": width, "height": 900}, is_mobile=phone, has_touch=phone) as page,
    ):
        errors = demo_shot.watch_errors(page)
        demo_shot.open_shell(page, server)
        results = demo_shot.record_and_show(page, server, 3)
        expect(results.get_by_text("No key-ups found in this recording.", exact=True)).to_be_visible()
        rev = _current(server)["rev"]
        mark = results.get_by_role("button", name="Mark key-up", exact=True)
        mark.focus()
        mark.press("Enter")
        start = results.get_by_label("Start (s)", exact=True)
        end = results.get_by_label("End (s)", exact=True)
        add = results.get_by_role("button", name="Add key-up", exact=True)
        expect(add).to_be_disabled()
        start.press_sequentially("0")
        start.press("Tab")
        expect(end).to_be_focused()
        end.press_sequentially("1")
        expect(page.locator(".capture-view .mark-span")).to_be_visible()
        expect(results.get_by_text("0.000–1.000 s · Length 1.000 s", exact=True)).to_be_visible()
        end.press("Enter")
        _apply(page)
        _show(page, rev + 1)
        inspector = page.get_by_role("region", name="Inspector", exact=True)
        expect(inspector.locator(".inspector")).to_have_attribute("data-rev", str(rev + 1))
        expect(inspector.locator(".inspector-head").get_by_text("manual", exact=True)).to_be_visible()
        assert [(row["t0"], row["t1"]) for row in _current(server)["keyups"]] == [(0, 1)]
        assert not errors, errors


@pytest.mark.parametrize("width", [1440, 390], ids=["desktop", "phone"])
def test_queue_correct_apply_once_and_discard(browser, tmp_path, width):
    phone = width == 390
    iq = demo_shot._scene_iq("pending-choices", tmp_path)
    with (
        demo_shot.start_server(demo_iq=iq) as server,
        browser.new_page(viewport={"width": width, "height": 900}, is_mobile=phone, has_touch=phone) as page,
    ):
        errors = demo_shot.watch_errors(page)
        requests = []
        page.on(
            "request",
            lambda r: (
                requests.append(r.post_data_json) if r.method == "PUT" and r.url.endswith("/analyse-as") else None
            ),
        )
        demo_shot.open_shell(page, server)
        demo_shot.pending_choices_scene(page, server)
        assert not requests and _current(server)["rev"] == 1
        if phone:
            page.locator(".inspector .back").click()
        bar = page.get_by_role("group", name="Pending analyser choices")
        expect(bar).to_be_visible()
        retest = page.locator(".rv-actions").get_by_text("Test again", exact=True)
        expect(retest).to_be_disabled()
        expect(page.locator("tr[data-keyup] .badge-pending")).to_have_count(3)
        expect(page.locator("tr[data-keyup='3'] .badge-pending")).to_contain_text("p25")
        bar.get_by_role("button", name="Re-analyse").click()
        _show(page, 2)
        saved = _current(server)
        assert len(requests) == 1 and saved["rev"] == 2
        assert [row["analyse_as"]["analyser"] for row in saved["keyups"]] == ["fm", "am", "p25"]
        expect(bar).to_have_count(0)
        row = page.locator("tr[data-keyup='1']")
        row.click()
        selector = page.get_by_label("Analyse as", exact=True)
        expect(selector).to_have_value("fm")
        selector.select_option("")
        expect(bar).to_contain_text("1 change")
        selector.select_option("fm")
        expect(bar).to_have_count(0)
        selector.select_option("")
        run = server.runs()[0]
        page.goto(f"{server.base_url}/#/runs?open={run['project']}/{run['id']}")
        page.reload()
        expect(row.locator(".badge-pending")).to_contain_text("Automatic")
        row.click()
        expect(selector).to_be_enabled()
        expect(selector).to_have_value("")
        expect(retest).to_be_disabled()
        bar.get_by_role("button", name="Discard").click()
        expect(selector).to_have_value("fm")
        expect(bar).to_have_count(0)
        expect(page.locator("tr[data-keyup] .badge-pending")).to_have_count(0)
        expect(retest).to_be_enabled()
        assert len(requests) == 1 and _current(server) == saved
        assert not errors, errors


def test_reload_during_interrupted_choice_job_restores_retry(browser, tmp_path):
    iq = demo_shot._scene_iq("pending-choices", tmp_path)
    with demo_shot.start_server(demo_iq=iq) as server, browser.new_page() as page:
        errors = demo_shot.watch_errors(page)
        demo_shot.open_shell(page, server)
        demo_shot.record_and_show(page, server, max_s=5)
        run = server.runs()[0]
        page.goto(f"{server.base_url}/#/runs?open={run['project']}/{run['id']}")
        page.locator("tr[data-keyup='1']").click()
        page.get_by_label("Analyse as", exact=True).select_option("fm")
        bar = page.locator(".choice-bar")
        # Simulate losing the worker after acceptance, with no terminal notification. The server
        # still has the original revision when the reloaded viewer checks the run's status.
        page.route("**/keyups/analyse-as", lambda route: route.fulfill(status=202, json={"queued": True}), times=1)
        bar.get_by_role("button", name="Re-analyse").click()
        expect(bar).to_contain_text("Analysis queued")
        page.reload()
        expect(bar).to_contain_text("Analysis failed. Try again.", timeout=10_000)
        expect(page.locator("tr[data-keyup='1'] .badge-pending")).to_contain_text("fm")
        bar.get_by_role("button", name="Re-analyse").click()
        expect(bar).to_contain_text("Analysis finished", timeout=60_000)
        page.locator(".viewer-newer").get_by_role("button", name="Show").click()
        expect(bar).to_have_count(0)
        assert _current(server)["keyups"][0]["analyse_as"]["analyser"] == "fm"

        # A different browser can still publish a revision. Show must warn before leaving the draft.
        page.locator("tr[data-keyup='1']").click()
        page.get_by_label("Analyse as", exact=True).select_option("am")
        expect(bar).to_contain_text("1 change")
        server.api("POST", "/api/runs/current/retest")
        newer = page.locator(".viewer-newer")
        expect(newer).to_contain_text("Discard pending choices", timeout=30_000)
        expect(newer.get_by_role("button", name="Show")).to_be_disabled()
        bar.get_by_role("button", name="Discard").click()
        expect(newer.get_by_role("button", name="Show")).to_be_enabled()
        assert not errors, errors


@pytest.mark.parametrize("width", [1440, 390])
def test_detection_and_two_manual_spans_apply_once(browser, tmp_path, width):
    iq = demo_shot._scene_iq("results-no-keyups", tmp_path)
    with (
        demo_shot.start_server(demo_iq=iq) as server,
        browser.new_page(viewport={"width": width, "height": 900}, is_mobile=width == 390) as page,
    ):
        errors = demo_shot.watch_errors(page)
        demo_shot.open_shell(page, server)
        results = demo_shot.record_and_show(page, server, 3)
        results.get_by_role("button", name="Detection settings").click()
        preview = results.get_by_role("region", name="Key-up preview")
        preview.get_by_label("Find key-ups").select_option("whole")
        expect(preview).to_contain_text("0 → 1")
        preview.get_by_label("Find key-ups").select_option("auto")
        gap = preview.get_by_label("Minimum gap (ms)")
        gap.fill("30")
        gap.press("Tab")
        expect(preview).to_contain_text("DMR bursts")
        for start in (0, 1):
            results.get_by_role("button", name="Mark key-up", exact=True).click()
            results.get_by_label("Start (s)", exact=True).fill(str(start))
            results.get_by_label("End (s)", exact=True).fill(str(start + 0.6))
            results.get_by_role("button", name="Add key-up").click()
            expect(preview.locator(".manual")).to_have_count(start + 1)
        # Undoing the open mark must not retarget its editor at the remaining span.
        preview.get_by_role("button", name="Adjust span").click()
        expect(preview.get_by_role("form", name="Edit key-up span")).to_be_visible()
        page.locator(".choice-bar").get_by_role("button", name="Review").click()
        page.locator(".edit-list li").filter(has_text="1.000–1.600").get_by_role("button", name="Undo").click()
        expect(preview.locator(".manual")).to_have_count(1)
        expect(preview.get_by_role("form", name="Edit key-up span")).to_have_count(0)
        results.get_by_role("button", name="Mark key-up", exact=True).click()
        results.get_by_label("Start (s)", exact=True).fill("1")
        results.get_by_label("End (s)", exact=True).fill("1.6")
        results.get_by_role("button", name="Add key-up").click()
        expect(preview.locator(".manual")).to_have_count(2)
        preview.get_by_label("Analyse preview as").select_option("m17")
        expect(preview.get_by_label("Analyse preview as")).to_have_value("m17")
        expect(page.locator(".choice-bar")).to_contain_text("3 changes")
        assert _current(server)["rev"] == 1
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        _apply(page)
        _show(page, 2)
        saved = _current(server)
        assert len(saved["keyups"]) == 2
        assert saved["keyups"][1]["analyse_as"]["analyser"] == "m17"
        assert saved["detector"]["gap_ms"] == 30
        assert not errors, errors
