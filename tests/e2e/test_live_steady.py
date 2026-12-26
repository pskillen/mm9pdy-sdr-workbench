"""The live level numbers on a DMR key-up. Its 30 ms bursts and 30 ms gaps make the raw SNR and RX level swing over
35 dB about 18 times a second; the page shows them steadied (web/steady-model.js). Sampled every animation frame."""

import pytest
from playwright.sync_api import expect

from scripts.demo_shot import dmr_iq, open_shell, start_server, watch_errors
from workbench.sdk import synthetic

pytestmark = pytest.mark.e2e

# One [ms, SNR readout, RX level readout, SNR meter, band title] row per animation frame; "—" reads as null.
SAMPLER = """() => {
  window.__shown = [];
  const number = (text) => { const value = parseFloat((text ?? "").replace("−", "-")); return Number.isNaN(value) ? null : value; };
  const text = (query) => document.querySelector(query)?.textContent;
  const tick = () => {
    window.__shown.push([performance.now(), number(text('[data-readout="SNR"] .readout-value')),
      number(text('[data-readout="RX level"] .readout-value')), number(text(".snr strong")),
      text('[aria-label="Recording status"] [role=status]')]);
    requestAnimationFrame(tick);
  };
  tick();
}"""


@pytest.fixture(scope="module")
def dmr_server(tmp_path_factory):
    """The D890's DMR key-up (5.5 s, on air from about 0.8 s to 5.2 s) and then 3 s of noise, looping."""
    iq = dmr_iq(tmp_path_factory.mktemp("dmr") / "dmr.u8", "d890-round1-dmr")
    with iq.open("ab") as out:
        synthetic.noise(3, sigma=0.7, seed=5).tofile(out)
    with start_server(demo_iq=iq) as server:
        yield server


@pytest.mark.parametrize("phone", [False, True], ids=["desktop", "phone"])
def test_a_dmr_key_up_reads_steady_and_falls_after_it_ends(browser, dmr_server, phone):
    size = {"width": 390, "height": 844} if phone else {"width": 1440, "height": 900}
    page = browser.new_page(viewport=size, is_mobile=phone, has_touch=phone)
    try:
        errors = watch_errors(page)
        open_shell(page, dmr_server)
        if phone:
            page.get_by_role("navigation", name="Views").get_by_role("link", name="Live", exact=True).click()
        status = page.get_by_role("region", name="Recording status").get_by_role("status")
        page.evaluate(SAMPLER)
        dmr_server.start_run()
        try:
            expect(status).to_have_text("ON AIR", timeout=10_000)
            expect(status).to_have_text("LISTENING", timeout=10_000)
            page.wait_for_timeout(2_000)  # the fall, inside the 3 s of noise
            rows = page.evaluate("window.__shown")
        finally:
            dmr_server.stop_run(missing_ok=True)

        first = next(index for index, row in enumerate(rows) if row[4] == "ON AIR")
        last = next(index for index in range(first, len(rows)) if rows[index][4] != "ON AIR") - 1
        start, end = rows[first][0], rows[last][0]
        assert end - start > 3_500, (start, end)  # the whole key-up was seen as one
        # The body of the key-up: after its first rows, and before ON AIR's own 200 ms hold and the last burst.
        body = [row for row in rows[first : last + 1] if start + 300 <= row[0] <= end - 500]
        assert len(body) > 60
        for column, name in ((1, "SNR"), (2, "RX level"), (3, "SNR meter")):
            values = [row[column] for row in body]
            assert None not in values, name
            # Raw, these swing 37 dB (SNR) and 35 dB (level). The fixture's own level drifts about 4 dB.
            assert max(values) - min(values) < 6, (name, min(values), max(values))
        assert min(row[1] for row in body) > 30 and min(row[2] for row in body) > -30

        shown = [row for row in rows if row[1] is not None or row[3] is not None]
        assert shown and all(row[1] == row[3] for row in shown)  # the readout and the meter agree in every frame

        # After the last burst the number is held, eases down and reaches the noise within two seconds.
        after = [row for row in rows[last + 1 :] if row[1] is not None]
        idle = next(row[0] for row in after if row[1] < 5)
        assert idle - end < 2_000, idle - end
        assert any(5 < row[1] < 28 for row in after if row[0] < idle)  # seen on the way down: eased, not dropped
        settled = [row for row in after if idle + 300 <= row[0]]
        assert settled and all(row[1] < 5 and row[2] < -45 for row in settled)
        assert not errors, errors
    finally:
        page.close()


def test_reduced_motion_steps_down_without_an_ease(browser, dmr_server):
    context = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page = context.new_page()
    try:
        open_shell(page, dmr_server)
        status = page.get_by_role("region", name="Recording status").get_by_role("status")
        page.evaluate(SAMPLER)
        dmr_server.start_run()
        try:
            expect(status).to_have_text("ON AIR", timeout=10_000)
            expect(status).to_have_text("LISTENING", timeout=10_000)
            page.wait_for_timeout(1_000)
            rows = page.evaluate("window.__shown")
        finally:
            dmr_server.stop_run(missing_ok=True)
        first = next(index for index, row in enumerate(rows) if row[4] == "ON AIR")
        last = next(index for index in range(first, len(rows)) if rows[index][4] != "ON AIR")
        body = [row[1] for row in rows[first:last] if rows[first][0] + 300 <= row[0] <= rows[last][0] - 500]
        assert None not in body and max(body) - min(body) < 6  # still steady through the bursts
        after = [row[1] for row in rows[last - 30 :] if row[1] is not None]
        assert min(after) < 5 and not any(5 < value < 28 for value in after)  # held, then one step to the noise
    finally:
        context.close()
