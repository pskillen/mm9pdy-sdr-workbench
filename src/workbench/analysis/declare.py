"""How a built-in analyser declares what it takes and what it reports, in code, next to the code that does it.

Each module in `workbench.analysis.builtins` has `SUMMARY` (one plain sentence), `OPTIONS` (a tuple of `option(...)`)
and `VALUES` (a dict of value name to `value(...)`). The catalog page, the Project tab and the units written into
every result all read these, so there is one list. `tests/test_catalog_declared.py` runs every analyser on synthetic
captures and fails if one emits a value it does not declare, or declares one it never emits.
"""

from __future__ import annotations

OPTION_TYPES = ("number", "text", "choice", "list")


def value(unit: str | None, meaning: str, when: str | None = None) -> dict:
    """One value an analyser emits: its unit (None for a count, flag or text), what it means, and `when` it is
    present if it is not in every result."""
    entry: dict = {"unit": unit or None, "meaning": meaning}
    if when:
        entry["when"] = when
    return entry


def option(name: str, kind: str, default, meaning: str, choices: tuple | None = None) -> dict:
    """One setting a project can give under `analysers.<name>.options` in project.json."""
    assert kind in OPTION_TYPES, kind
    entry: dict = {"name": name, "type": kind, "default": default, "meaning": meaning}
    if choices:
        entry["choices"] = list(choices)
    return entry


def units(values: dict[str, dict]) -> dict[str, str]:
    """The `units` map of a result: the declared unit of each value that has one."""
    return {name: item["unit"] for name, item in values.items() if item["unit"]}
