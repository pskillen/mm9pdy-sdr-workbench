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
    fewest tests so far, so the split is the same on every runner and roughly even. Tests without the e2e marker are never dropped.
    """
    spec = os.environ.get("E2E_SHARD")
    if not spec:
        return
    try:
        shard, count = (int(part) for part in spec.split("/"))
    except ValueError:
        raise pytest.UsageError(f"E2E_SHARD={spec!r}: use k/n, e.g. 2/4") from None
    if not 1 <= shard <= count:
        raise pytest.UsageError(f"E2E_SHARD={spec}: needs 1 <= k <= n")
    # By marker, not by file: tests/test_serve.py holds e2e and plain tests side by side.
    e2e = [item for item in items if item.get_closest_marker("e2e")]
    sizes = Counter(item.path for item in e2e)
    loads = [0] * count
    owner = {}
    for path, size in sorted(sizes.items(), key=lambda entry: (-entry[1], str(entry[0]))):
        target = loads.index(min(loads))
        owner[path] = target
        loads[target] += size
    keep, drop = [], []
    for item in items:
        mine = not item.get_closest_marker("e2e") or owner[item.path] == shard - 1
        (keep if mine else drop).append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = keep
