"""The screenshot scenes in scripts/demo_shot.py still match the interface: a scene that no longer finds what it expects
fails here, not for the next person who needs a picture."""

import pytest

from scripts import demo_shot
from scripts.demo_shot import open_shell, runs_open_scene, start_server, watch_errors

pytestmark = pytest.mark.e2e


def test_the_runs_open_scene_runs_to_the_end_on_both_layouts(browser):
    with start_server(demo_iq=demo_shot._FIXTURE_IQ) as server:
        for viewport in ({"width": 1440, "height": 900}, {"width": 390, "height": 844}):
            page = browser.new_page(viewport=viewport)
            try:
                errors = watch_errors(page)
                open_shell(page, server)
                runs_open_scene(page, server)
                assert not errors, errors
            finally:
                page.close()
