import os
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from scripts.demo_shot import start_server


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch(channel="chrome")
        try:
            yield instance
        finally:
            instance.close()


@pytest.fixture
def server():
    iq = os.environ.get("WORKBENCH_DEMO_IQ")
    with start_server(demo_iq=Path(iq) if iq else None) as demo:
        yield demo
