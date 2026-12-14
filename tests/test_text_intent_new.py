"""Opt-in intent preserves the legacy helper for other built-ins."""

from pathlib import Path

import pytest

from workbench.analysis.builtins import intent, mode_intent


@pytest.mark.parametrize("name", ["text5rm", "textk5"])
def test_opt_in_modes(name):
    assert intent(name, {}) == "off"
    assert intent(name, {}, named=True) == "expect"
    assert intent(name, {name: {"mode": "off"}}, named=True) == "off"
    assert intent(name, {name: {"mode": "detect"}}) == "detect"
    assert intent(name, {name: {"mode": "detect"}}, named=True) == "expect"
    assert intent(name, {name: {"mode": "expect"}}) == "expect"


def test_other_modes_keep_legacy_behaviour():
    for entry in (None, False, [], {}, {"mode": "off"}, {"mode": "expect"}):
        for named in (False, True):
            assert intent("m17", {"m17": entry}, named=named) == mode_intent(entry, named=named)


def test_source_does_not_import_legacy_helper():
    source = Path(__file__).resolve().parents[1] / "src/workbench"
    offenders = [
        path for path in source.rglob("*.py") if path.name != "__init__.py" and "mode_intent" in path.read_text()
    ]
    assert offenders == []
