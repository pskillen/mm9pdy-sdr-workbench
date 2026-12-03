"""The Eye card's Decoded voice row, in a browser: the real ECHO burst (healthy), a slice of the faulty DM-32UV, the
players pausing each other, the downloads and the warning badges. Skips cleanly without libcodec2."""

import json
import re

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import (
    compare_address,
    fault_iq,
    inspect_keyup,
    open_shell,
    record_and_show,
    start_server,
    wait_for_compare,
    watch_errors,
)
from tests.conftest import FIXTURES
from workbench.analysis.revs import rev_dir
from workbench.dsp import codec2
from workbench.store.runs import write_json

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not codec2.available()[0], reason="libcodec2 not installed"),
]

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}


@pytest.fixture
def good_server():
    with start_server(demo_iq=FIXTURES / "m17-155000.u8") as server:
        yield server


@pytest.fixture
def fault_server(tmp_path):
    with start_server(demo_iq=fault_iq(tmp_path / "fault.u8")) as server:
        yield server


def open_first(page, server, *, seconds=5.2):
    results = record_and_show(page, server, seconds)
    rows = results.locator("tbody tr")
    expect(rows.first).to_be_visible(timeout=10_000)
    inspect_keyup(page, results, rows.first)
    row = page.locator(".eye-panel[data-analyser=m17] .eye-voice")
    expect(row).to_be_visible(timeout=10_000)
    return results, rows, row


@pytest.fixture
def legacy_voice_revision(good_server):
    """Seed the combined on-disk layout in temporary data before the browser opens the run."""
    run = good_server.record_run(5.2, "Combined Eye")
    root = rev_dir(good_server.data / "runs" / run["project"] / run["id"], run["current_rev"])
    index = json.loads((root / "m17.json").read_text())
    for light in index["keyups"].values():
        full = json.loads((root / light["series_file"]).read_text())
        for result in (light, full):
            result.update(name="fsk4", version="1.5.0")
            for key in ("voice_file", "voice_mp3_file"):
                if result["values"].get(key):
                    source = result["values"][key]
                    result["values"][key] = source.replace("m17/", "fsk4/", 1)
        light["series_file"] = light["series_file"].replace("m17/", "fsk4/", 1)
        write_json(root / light["series_file"], full)
    for path in (root / "m17").glob("*-voice.*"):
        path.rename(root / "fsk4" / path.name)
    write_json(root / "fsk4.json", index)
    (root / "m17.json").unlink()
    return run


def test_a_stored_combined_card_keeps_its_decode_and_voice_across_full_reanalysis(
    browser, good_server, legacy_voice_revision
):
    page = browser.new_page(viewport=DESKTOP)
    try:
        open_shell(page, good_server)
        legacy = legacy_voice_revision
        page.evaluate("hash => { location.hash = hash; }", f"#/runs?open={legacy['project']}/{legacy['id']}")
        results = page.get_by_role("region", name="Results", exact=True)
        row = results.locator("tbody tr").first
        expect(row.locator("td.decode")).to_contain_text("M17 MM9PDY → ECHO")
        inspect_keyup(page, results, row)
        old_card = page.get_by_role("region", name="Eye diagram", exact=True)
        expect(old_card.locator("[data-block=m17]")).to_contain_text("MM9PDY → ECHO")

        def check_voice(card, selector):
            voice = card.locator(".eye-voice")
            audio = voice.locator("audio")
            expect(audio).to_have_attribute("src", re.compile(rf"/voice/1\.wav{selector}$"))
            voice.get_by_role("button", name="Play the decoded voice").click()
            expect(voice.get_by_role("button", name="Pause the decoded voice")).to_be_visible()
            for ext in ("wav", "mp3"):
                link = voice.locator(f'a[data-download="{ext}"]')
                query = selector.replace(r"\?", "&")
                expect(link).to_have_attribute("href", re.compile(rf"/voice/1\.{ext}\?download=1{query}$"))
                assert link.evaluate("async a => (await fetch(a.href)).status") == 200

        check_voice(old_card, "")
        header = page.get_by_role("region", name="This run", exact=True)
        header.get_by_role("button", name="Re-analyse").click()
        newer = header.locator(".viewer-newer")
        expect(newer).to_contain_text("Newer results (rev 2) are ready", timeout=40_000)
        expect(old_card.locator("[data-block=m17]")).to_contain_text("MM9PDY → ECHO")
        newer.get_by_role("button", name="Show").click()
        mode_card = page.get_by_role("region", name="M17", exact=True)
        expect(mode_card.locator("[data-block=m17]")).to_contain_text("MM9PDY → ECHO")
        expect(old_card.locator("[data-block]")).to_have_count(0)
        check_voice(mode_card, r"\?analyser=m17")

        current = {**legacy, "current_rev": 2}
        page.evaluate("hash => { location.hash = hash; }", compare_address(legacy, 1, current, 1))
        wait_for_compare(page)
        numbers = page.get_by_role("region", name="Numbers")
        for metric in ("decode", "eye_outer_hz", "eye_inner_hz", "eye_open", "ber_est"):
            line = numbers.locator(f"tr[data-metric={metric}]")
            expect(line.locator(".cell-a")).to_be_visible()
            assert line.locator(".cell-a").inner_text() == line.locator(".cell-b").inner_text()
    finally:
        page.close()


def test_a_healthy_voice_has_the_row_the_level_line_and_both_downloads(browser, good_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, good_server)
        _, rows, row = open_first(page, good_server)
        expect(row).to_contain_text("Decoded voice")
        expect(row.locator(".eye-voice-line")).to_have_text(
            re.compile(r"^Codec 2 3200 · −\d\d\.\d dBFS · \d+ % under 300 Hz · energy \d+$")
        )
        expect(row.locator(".eye-voice-time")).to_have_text(re.compile(r"^0\.00 / \d\.\d\d s$"))
        expect(row.locator(".badge")).to_have_count(0)
        expect(page.locator(".inspector-head .badge-warn")).to_have_count(0)
        expect(rows.first.locator(".badge-warn")).to_have_count(0)
        for ext, kind in (("wav", "audio/wav"), ("mp3", "audio/mpeg")):
            link = row.locator(f'a[data-download="{ext}"]')
            expect(link).to_have_attribute("href", re.compile(rf"/voice/1\.{ext}\?download=1&analyser=m17$"))
            expect(link).to_have_attribute("download", "")
            reply = link.evaluate(
                "async a => { const r = await fetch(a.href); return [r.status, r.headers.get('content-type'), "
                "r.headers.get('content-disposition'), (await r.arrayBuffer()).byteLength]; }"
            )
            assert reply[0] == 200 and reply[1] == kind and reply[3] > 1000
            assert re.search(rf'filename="[^"]+-k01-voice\.{ext}"', reply[2])
        assert not errors, errors
    finally:
        page.close()


def test_the_voice_and_the_clip_pause_each_other(browser, good_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        open_shell(page, good_server)
        open_first(page, good_server)
        voice = page.locator(".eye-voice audio")
        clip = page.locator(".player audio")
        page.locator(".eye-voice-play").click()
        expect(page.locator(".eye-voice-play")).to_have_text("❚❚ Pause")
        for _ in range(50):  # wait_for_function evaluates a string, which the page's CSP refuses
            if voice.evaluate("a => a.currentTime") > 0.1:
                break
            page.wait_for_timeout(100)
        assert voice.evaluate("a => !a.paused") and clip.evaluate("a => a.paused")
        page.locator(".player button.primary").click()
        expect(page.locator(".eye-voice-play")).to_have_text("▶ Play")
        assert voice.evaluate("a => a.paused") and clip.evaluate("a => !a.paused")
        page.locator(".eye-voice-play").click()
        expect(page.locator(".eye-voice-play")).to_have_text("❚❚ Pause")
        assert clip.evaluate("a => a.paused")
        page.locator(".eye-voice-play").click()
        expect(page.locator(".eye-voice-play")).to_have_text("▶ Play")
    finally:
        page.close()


def test_the_faulty_radio_gets_amber_warning_badges_on_the_card_the_header_and_the_list(browser, fault_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        errors = watch_errors(page)
        open_shell(page, fault_server)
        results, rows, row = open_first(page, fault_server, seconds=1.8)
        expect(row.locator(".badge-warn")).to_have_text(["quiet voice", "bass-heavy voice"])
        expect(row).to_contain_text("the first LSP at its minimum")
        expect(row).to_contain_text("DC offset")
        # Warnings, not failures: amber styling, never the red silent badge, in all three places.
        for place in (
            row,
            page.locator(".eye-panel[data-analyser=m17] .acard-head"),
            page.locator(".inspector-head"),
            rows.first,
        ):
            expect(place.locator(".badge-warn")).to_have_count(2)
            expect(place.locator(".badge-silent")).to_have_count(0)
        # In the list the badges are in the first column and visible inside the scrolling pane, not past its edge.
        pane = results.locator(".results-scroll").bounding_box()
        for badge in rows.first.locator(".badge-warn").all():
            box = badge.bounding_box()
            assert box and box["x"] >= pane["x"] and box["x"] + box["width"] <= pane["x"] + pane["width"], box
            expect(badge).to_be_in_viewport()
        red = page.locator(".inspector-head .badge-warn").first.evaluate("e => getComputedStyle(e).color")
        r, g, b = (int(v) for v in re.findall(r"\d+", red)[:3])
        assert r > g > b and g > 60, red  # amber: red above green above blue, not a pure red
        assert not errors, errors
    finally:
        page.close()


def test_a_missing_mp3_library_disables_only_the_mp3_button_with_the_reason(browser, good_server):
    reason = "MP3 not made: the LAME library (libmp3lame) is not installed on the workbench computer."

    def patch(route):
        body = route.fetch().json()
        m17 = body["results"]["m17"]
        m17["values"]["voice_mp3_file"] = None
        m17["notes"].append(reason)
        route.fulfill(json=body)

    page = browser.new_page(viewport=DESKTOP)
    try:
        page.route(re.compile(r"/keyups/1$"), patch)
        open_shell(page, good_server)
        _, _, row = open_first(page, good_server)
        expect(row.locator('a[data-download="wav"]')).to_be_visible()
        button = row.locator('button[data-download="mp3"]')
        expect(button).to_be_disabled()
        expect(button).to_have_attribute("title", reason)
        expect(row.locator(".eye-voice-notes")).to_contain_text(reason)
        expect(page.locator(".eye-panel[data-analyser=m17] .eye-notes")).to_have_count(0)  # said once, in the row
        expect(page.locator(".eye-voice-play")).to_be_enabled()
    finally:
        page.close()


def test_a_replaced_revision_says_so_and_stops_the_play_button(browser, good_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        page.route(re.compile(r"/voice/1\.wav\?analyser=m17$"), lambda route: route.fulfill(status=404, body="gone"))
        open_shell(page, good_server)
        _, _, row = open_first(page, good_server)
        page.locator(".eye-voice-play").click()
        expect(row.locator("[role=alert]")).to_contain_text("These results were replaced by a newer analysis")
        expect(page.locator(".eye-voice-play")).to_be_disabled()
        expect(row.locator("a[data-download]")).to_have_count(0)
        for button in row.locator("button[data-download]").all():
            expect(button).to_be_disabled()
    finally:
        page.close()


def test_the_states_with_no_audio_say_why_in_one_line_and_have_no_buttons(browser, good_server):
    reason = "Encrypted (AES 128): the voice cannot be decoded without the key."

    def patch(route):
        body = route.fetch().json()
        values = body["results"]["m17"]["values"]
        for key in [key for key in values if key.startswith(("voice_", "c2_"))]:
            del values[key]
        values.update(voice_decoded=False, voice_reason=reason)
        body["results"]["m17"]["notes"] = []
        route.fulfill(json=body)

    page = browser.new_page(viewport=DESKTOP)
    try:
        page.route(re.compile(r"/keyups/1$"), patch)
        open_shell(page, good_server)
        _, _, row = open_first(page, good_server)
        expect(row).to_have_text(f"Decoded voice{reason}")
        expect(row.locator("button, a, audio")).to_have_count(0)
    finally:
        page.close()


def test_the_phone_wraps_the_row_into_44_px_buttons_with_no_sideways_scroll(browser, fault_server):
    page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
    try:
        errors = watch_errors(page)
        open_shell(page, fault_server)
        _, _, row = open_first(page, fault_server, seconds=1.8)
        row.scroll_into_view_if_needed()
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        for selector in (".eye-voice-play", 'a[data-download="wav"]', 'a[data-download="mp3"]'):
            assert row.locator(selector).bounding_box()["height"] >= 44, selector
        assert not errors, errors
    finally:
        page.close()


def test_a_double_click_on_play_before_the_file_loads_is_not_a_replaced_revision(browser, good_server):
    page = browser.new_page(viewport=DESKTOP)
    try:
        open_shell(page, good_server)
        _, _, row = open_first(page, good_server)
        play = page.locator(".eye-voice-play")
        play.evaluate("b => { b.click(); b.click(); }")  # two clicks in one tick: play, then pause, before any data
        page.wait_for_timeout(500)
        expect(row.locator("[role=alert]")).to_have_count(0)
        expect(play).to_be_enabled()
        play.click()
        expect(play).to_have_text("❚❚ Pause")
    finally:
        page.close()


def test_the_list_badges_are_visible_on_the_phone_without_scrolling_sideways(browser, fault_server):
    page = browser.new_page(viewport=PHONE, is_mobile=True, has_touch=True)
    try:
        open_shell(page, fault_server)
        results = record_and_show(page, fault_server, 1.8)
        badges = results.locator("tbody tr").first.locator(".badge-warn")
        expect(badges).to_have_count(2)
        pane = results.locator(".results-scroll").bounding_box()
        for badge in badges.all():
            box = badge.bounding_box()
            assert box["x"] >= pane["x"] and box["x"] + box["width"] <= pane["x"] + pane["width"], (box, pane)
    finally:
        page.close()
