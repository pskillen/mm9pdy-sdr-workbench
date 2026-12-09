"""Open the Inspector's detailed audio spectrogram from a lane and check it draws and reads out."""

import re

from playwright.sync_api import expect

from tests.e2e.test_inspector import DETAIL_DRAWN_JS

WAV_READOUT = re.compile(r"^[+−]\d+\.\d{3} s · \d+\.\d Hz · (≤ )?[−]?\d+\.\d dBFS$")


def expand_audio(page, panel, title: str, note: str) -> None:
    panel.locator(".lane-af").get_by_role(
        "button", name=re.compile(r"^Expand the .*audio spectrogram$", re.IGNORECASE)
    ).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("heading", name=title)).to_be_visible()
    expect(dialog.locator(".figure-note")).to_contain_text(note)
    page.wait_for_function(DETAIL_DRAWN_JS)
    box = dialog.locator("canvas").bounding_box()
    page.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5)
    expect(dialog.locator(".figure-readout")).to_have_text(WAV_READOUT)
    dialog.locator(".figure-done").click()
    expect(dialog).to_be_hidden()
