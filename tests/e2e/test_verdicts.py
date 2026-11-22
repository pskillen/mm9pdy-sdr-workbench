import json
import re
import time

import numpy as np
import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, watch_errors
from tests.project_helpers import UV5R, copy_project
from workbench.profiles import resolve_profile
from workbench.project.loader import load_project, snapshot
from workbench.sdk import synthetic
from workbench.store.runs import RunStore

pytestmark = pytest.mark.e2e


@pytest.fixture
def seeded(tmp_path):
    """A server whose library holds one finished run: three FSK sends from radio A (seq 3, 4, then 2 with no
    "Power cycled" marker), under a copy of the UV-5R project. The run is analysed through the server."""
    project = copy_project(UV5R, tmp_path / "uv5r")
    with start_server(projects=(project,)) as server:
        profile = resolve_profile("bk4819-2fsk@2", project, None)
        frames = [synthetic.fsk_frame(profile, 16, seq, 1200, pad=0.5, seed=seq) for seq in (3, 4, 2)]
        store = RunStore(server.data, 10**12)
        ref = store.create("default", "free", {})
        np.concatenate(frames).astype(np.uint8).tofile(ref.dir / "iq.u8")
        store.update(
            ref,
            label="Seq test",
            dongle={"sample_rate": 240_000, "offset_hz": 50_000},
            frequency_hz=433_400_000.0,
            project_snapshot=snapshot(load_project(project)),
            tags_timeline=[{"t": None, "wall": 1, "tags": {"kind": "data", "radio": "A"}, "source": "x#1"}],
        )
        store.finish(ref, None, (ref.dir / "iq.u8").stat().st_size)
        server.api("POST", f"/api/runs/default/{ref.id}/analyse", {})
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            row = next((r for r in server.runs() if r["id"] == ref.id), None)
            if row and row["current_rev"] and row["verdict"]:
                break
            time.sleep(0.2)
        else:
            raise RuntimeError("The seeded run was not analysed in time")
        yield server, ref


def open_run(page, server, ref):
    open_shell(page, server)
    page.evaluate("hash => { location.hash = hash; }", f"#/runs?open=default/{ref.id}")
    results = page.get_by_role("region", name="Results", exact=True)
    expect(results.locator("tbody tr")).to_have_count(3)
    return results


def test_vote_links_select_the_referenced_keyup_and_scroll_to_the_card(browser, seeded):
    server, ref = seeded
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        results = open_run(page, server, ref)
        rows = results.locator("tbody tr")
        expect(rows.nth(2).locator(".verdict-warn")).to_be_visible()
        expect(rows.nth(1).locator(".verdict-unrated")).to_be_visible()
        rows.nth(2).click()
        block = page.get_by_role("region", name="Inspector", exact=True).get_by_label("Verdict", exact=True)
        vote = block.locator('[data-vote="seq-increments"]')
        expect(vote.locator(".vote-text")).to_contain_text("warn: seq-increments: seq went back to 2 from 4")
        expect(block).to_contain_text("decided by seq-increments")
        # "(key-up 2)" selects key-up 2: the inspector, the list and the verdict block all move.
        vote.locator(".vote-ref").click()
        inspector = page.get_by_role("region", name="Inspector", exact=True)
        expect(inspector.locator(".inspector")).to_have_attribute("data-keyup", "2")
        expect(rows.nth(1)).to_have_attribute("data-selected", "true")
        expect(block.locator('[data-vote="seq-increments"] .vote-text')).to_contain_text(
            "pass: seq-increments: seq 4 = 3 + 1"
        )
        # An analyser the vote read opens its card and scrolls to it.
        block.locator('[data-vote="send-decodes"] [data-reads=fsk2]').click()
        card = inspector.locator('[data-analyser="fsk2"]')
        expect(card).to_be_in_viewport()
        expect(card).to_have_class(re.compile("acard-flash"))
        assert not errors, errors
    finally:
        page.close()


def test_an_override_persists_shows_set_by_you_survives_reanalysis_and_reaches_the_export(browser, seeded):
    server, ref = seeded
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        results = open_run(page, server, ref)
        card = results.get_by_label("Run verdict", exact=True)
        expect(card).to_have_attribute("data-verdict", "warn")
        expect(card).to_contain_text("0 pass · 1 warn · 0 fail · 2 unrated")
        expect(card).not_to_contain_text("set by you")
        card.get_by_role("button", name="Override…").click()
        card.get_by_label("Your verdict").select_option("pass")
        card.get_by_label("Why").fill("Radio A was power cycled; I forgot the marker")
        card.get_by_role("button", name="Set verdict").click()
        expect(card).to_have_attribute("data-set-by-you", "true")
        expect(card).to_contain_text("set by you")
        expect(card.locator(".rv-computed")).to_contain_text("warn")
        expect(card).to_contain_text("Radio A was power cycled")

        page.reload()
        results = open_run(page, server, ref)
        card = results.get_by_label("Run verdict", exact=True)
        expect(card).to_have_attribute("data-set-by-you", "true")
        expect(card).to_contain_text("Radio A was power cycled; I forgot the marker")

        # A new analysis makes a new revision; the override stays and so does the computed verdict beside it.
        server.api("POST", f"/api/runs/default/{ref.id}/analyse", {})
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and next(r for r in server.runs() if r["id"] == ref.id)["current_rev"] < 2:
            time.sleep(0.2)
        row = next(r for r in server.runs() if r["id"] == ref.id)
        assert row["current_rev"] == 2 and row["verdict"]["status"] == "pass" and row["verdict"]["set_by_you"] is True
        exported = json.loads((ref.dir / "export" / "results.json").read_text())
        assert exported["verdict"]["status"] == "pass" and exported["verdict"]["computed"]["status"] == "warn"
        assert exported["verdict"]["override"]["note"] == "Radio A was power cycled; I forgot the marker"
        assert [k["verdict"]["status"] for k in exported["keyups"]] == ["unrated", "unrated", "warn"]
        assert any(v["source"] == "seq-increments" and v["verdict"] == "warn" for v in exported["keyups"][2]["votes"])
        csv_rows = (ref.dir / "export" / "keyups.csv").read_text().splitlines()
        assert csv_rows[0].split(",")[13:15] == ["verdict", "verdict_reason"]

        # The library shows it too, and Clear takes it away.
        page.get_by_role("navigation", name="Views").get_by_role("link", name="Runs", exact=True).click()
        library = page.get_by_role("region", name="Runs", exact=True)
        row_el = library.locator(f'tr[data-run="default/{ref.id}"]')
        expect(row_el.locator(".verdict-pass")).to_be_visible()
        expect(row_el.locator(".rv-you")).to_have_text("you")
        row_el.get_by_role("button", name="Open", exact=True).click()
        results = page.get_by_role("region", name="Results", exact=True)
        card = results.get_by_label("Run verdict", exact=True)
        card.get_by_role("button", name="Clear override").click()
        expect(card).to_have_attribute("data-set-by-you", "false")
        expect(card).to_have_attribute("data-verdict", "warn")
        assert next(r for r in server.runs() if r["id"] == ref.id)["verdict"]["status"] == "warn"
        assert not errors, errors
    finally:
        page.close()


def test_an_override_note_is_shown_as_text_and_cannot_be_blank(browser, seeded):
    server, ref = seeded
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    try:
        errors = watch_errors(page)
        results = open_run(page, server, ref)
        card = results.get_by_label("Run verdict", exact=True)
        card.get_by_role("button", name="Override…").click()
        save = card.get_by_role("button", name="Set verdict")
        expect(save).to_be_disabled()
        card.get_by_label("Why").fill("   ")
        expect(save).to_be_disabled()
        hostile = '<img src=x onerror="window.pwned=1">'
        card.get_by_label("Why").fill(hostile)
        save.click()
        expect(card).to_have_attribute("data-set-by-you", "true")
        expect(card.locator(".rv-override")).to_contain_text(hostile)
        assert card.locator(".rv-override img").count() == 0
        assert page.evaluate("window.pwned === undefined")
        assert not errors, errors
    finally:
        page.close()
