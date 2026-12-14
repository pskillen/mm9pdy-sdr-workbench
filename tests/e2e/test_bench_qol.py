"""Bench QoL in a real browser: Refresh projects, the large Live readouts and the clip flag."""

import re
import time

import numpy as np
import pytest
from playwright.sync_api import expect

from scripts.demo_shot import open_shell, start_server, watch_errors
from tests.project_helpers import DM32, UV5R, copy_project
from workbench.profiles import resolve_profile
from workbench.project import registry
from workbench.project.loader import load_project, snapshot
from workbench.sdk import synthetic
from workbench.store.runs import RunStore

pytestmark = pytest.mark.e2e


def test_refresh_projects_shows_a_project_added_while_the_server_runs(browser):
    with start_server(projects=(UV5R,)) as server:
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            header = page.get_by_role("banner")
            header.locator(".project-switch summary").click()
            rows = header.locator(".project-menu li")
            expect(rows).to_have_count(1)  # only the current project

            registry.add(DM32, server.data / "config.json")  # what `sdr-workbench projects add` does
            expect(rows).to_have_count(1)  # nothing changes until Refresh
            header.get_by_role("button", name="Refresh projects").click()
            expect(rows).to_have_count(1)
            expect(header.get_by_role("button", name="DM32 M17 RX")).to_have_count(0)
            header.get_by_role("link", name="All projects…").click()
            expect(page.get_by_role("region", name="All projects")).to_contain_text("DM32 M17 RX")
            header.locator(".project-switch summary").click()
            expect(header.get_by_role("button", name="Default project")).to_have_attribute("aria-current", "true")
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
            assert not errors, errors
        finally:
            page.close()


def test_refresh_projects_is_in_the_phone_menu_and_the_project_view(browser):
    with start_server(projects=(UV5R,)) as server:
        page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            header = page.get_by_role("banner")
            header.get_by_label("Device options").click()
            expect(header.get_by_label("Switch project")).to_have_count(0)
            registry.add(DM32, server.data / "config.json")
            header.get_by_role("button", name="Refresh projects").click()
            expect(header.get_by_label("Switch project")).to_have_count(0)
            header.get_by_role("link", name="All projects…").click()
            expect(page.get_by_role("region", name="All projects")).to_contain_text("DM32 M17 RX")

            page.goto(f"{server.base_url}/#/project")
            view = page.get_by_role("region", name="Project", exact=True)
            registry.remove("dm32-m17-rx", server.data / "config.json")
            view.get_by_role("button", name="Refresh projects").click()
            # The project body has its own "Loading the project…" status until its detail arrives. The count is the
            # refresh row's status, and it can show while that line is still up.
            expect(view.get_by_role("status").filter(has_text="3 projects found.")).to_have_text("3 projects found.")
            assert not errors, errors
        finally:
            page.close()


def test_live_shows_large_level_snr_and_clip_readouts_only_while_recording(browser):
    with start_server() as server:
        for width, height, mobile in ((1440, 900, False), (390, 844, True)):
            page = browser.new_page(viewport={"width": width, "height": height}, is_mobile=mobile, has_touch=mobile)
            try:
                errors = watch_errors(page)
                open_shell(page, server)
                if mobile:
                    page.get_by_role("navigation", name="Views").get_by_role("link", name="Live", exact=True).click()
                live = page.get_by_role("region", name="Live", exact=True)
                readouts = live.get_by_role("group", name="Live levels")
                expect(readouts).to_have_count(0)  # no Monitor mode: nothing to read while idle

                server.start_run()
                expect(readouts).to_be_visible(timeout=10_000)
                level = readouts.locator('[data-readout="RX level"] .readout-value')
                snr = readouts.locator('[data-readout="SNR"] .readout-value')
                clip = readouts.locator('[data-readout^="Clip"] .readout-value')
                expect(level).to_have_text(re.compile(r"^[−-]\d+\.\d$"), timeout=10_000)
                expect(snr).to_have_text(re.compile(r"^[−-]?\d+\.\d$"))
                expect(clip).to_have_text(re.compile(r"^\d+\.\d$"))
                expect(readouts).to_contain_text("dBFS")
                size = level.evaluate("element => parseFloat(getComputedStyle(element).fontSize)")
                assert size >= (26 if mobile else 30), size
                assert level.evaluate("element => element.scrollWidth <= element.clientWidth + 1")
                assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
                server.stop_run()
                expect(readouts).to_have_count(0, timeout=10_000)
                assert not errors, errors
            finally:
                page.close()


def test_a_clipped_key_up_is_flagged_in_the_list_and_the_run_summary(tmp_path, browser):
    project = copy_project(UV5R, tmp_path / "uv5r")
    with start_server(projects=(project,)) as server:
        profile = resolve_profile("bk4819-2fsk@2", project, None)
        frames = [synthetic.fsk_frame(profile, 16, seq, 1200, pad=0.5, seed=seq) for seq in (3, 4)]
        # Gain the second send up until it runs into the rails; the first stays clean.
        hot = np.clip((frames[1].astype(np.float32) - 127.5) * 12 + 127.5, 0, 255).astype(np.uint8)
        store = RunStore(server.data, 10**12)
        ref = store.create("default", "free", {})
        np.concatenate([frames[0], hot]).astype(np.uint8).tofile(ref.dir / "iq.u8")
        store.update(
            ref,
            label="Clip test",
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

        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            errors = watch_errors(page)
            open_shell(page, server)
            page.evaluate("hash => { location.hash = hash; }", f"#/runs?open=default/{ref.id}")
            results = page.get_by_role("region", name="Results", exact=True)
            rows = results.locator("tbody tr")
            expect(rows).to_have_count(2)
            expect(rows.nth(0).locator(".badge-clip")).to_have_count(0)
            expect(rows.nth(1).locator(".badge-clip")).to_have_text(re.compile(r"^clip \d+\.\d %$"))
            expect(results.get_by_label("Clipping")).to_have_text("1 key-up clipped")
            rows.nth(1).click()
            inspector = page.get_by_role("region", name="Inspector", exact=True)
            expect(inspector.locator(".badge-clip")).to_have_text(re.compile(r"^clip \d+\.\d %$"))
            assert not errors, errors
        finally:
            page.close()
