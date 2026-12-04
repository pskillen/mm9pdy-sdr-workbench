import os
from collections import Counter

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
    with start_server() as demo:
        yield demo


def pytest_collection_modifyitems(config, items):
    """`E2E_SHARD=k/n` keeps only shard k (1-based) of n of the browser tests, whole files at a time.

    GitHub Actions runs the e2e suite as n parallel jobs. Files are dealt out largest first to the shard with the
    fewest tests so far, so the split is the same on every runner and roughly even. Unit tests are never dropped.
    """
    spec = os.environ.get("E2E_SHARD")
    if not spec:
        return
    shard, count = (int(part) for part in spec.split("/"))
    if not 1 <= shard <= count:
        raise pytest.UsageError(f"E2E_SHARD={spec}: shard must be 1..{count}")
    sizes = Counter(item.path for item in items if "e2e" in item.keywords)
    loads = [0] * count
    owner = {}
    for path, size in sorted(sizes.items(), key=lambda entry: (-entry[1], str(entry[0]))):
        target = loads.index(min(loads))
        owner[path] = target
        loads[target] += size
    keep, drop = [], []
    for item in items:
        (drop if item.path in owner and owner[item.path] != shard - 1 else keep).append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = keep
