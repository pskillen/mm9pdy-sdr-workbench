"""Built-in analysers. Each module has NAME, VERSION, SCOPE, SUMMARY, OPTIONS, VALUES and a `run` function.

`declared()` is the one list of what they are, read from the modules themselves (see `workbench.analysis.declare`).
"""

from __future__ import annotations

import importlib
from pathlib import Path

NAMES = ("am", "audio", "detector", "dmr", "fm", "fsk2", "fsk4", "levels", "m17", "nxdn", "p25", "spectra", "ssb")
RRC_EYE_ANALYSERS = ("fsk4", "dmr", "m17")
EXPLICIT_SYNC_MODES = ("dmr", "m17", "nxdn")
ANALOG_MODES = ("am", "ssb")
LEGACY_FSK4_MODES = {"dmr": "dmr", "m17": "m17", "nxdn96": "nxdn"}


def legacy_fsk4_mode(protocol: object) -> str | None:
    return LEGACY_FSK4_MODES.get(protocol) if isinstance(protocol, str) else None


def explicit_modes(settings: dict) -> set[str]:
    """Which modes a project explicitly asks to measure."""

    def enabled(entry: object) -> bool:
        return not (isinstance(entry, dict) and entry.get("enabled") is False)

    names = {name for name in EXPLICIT_SYNC_MODES if name in settings and enabled(settings[name])}
    for name in ANALOG_MODES:
        entry = settings.get(name)
        if isinstance(entry, dict) and entry.get("enabled", True) is True:
            names.add(name)
    fsk4 = settings.get("fsk4") or {}
    if isinstance(fsk4, dict) and enabled(fsk4):
        options = fsk4.get("options")
        legacy = legacy_fsk4_mode(options.get("protocol")) if isinstance(options, dict) else None
        if legacy is not None:
            names.add(legacy)
    return names


FOLDER = Path(__file__).resolve().parent
SCOPE_WORDS = {"keyup": "key-up", "capture": "capture"}


def declared() -> list[dict]:
    """Each built-in analyser as the code declares it: name, version, scope ("keyup" or "capture"), summary, options
    and values (in the order the module lists them), sorted by name."""
    rows = []
    for name in NAMES:
        module = importlib.import_module(f"{__name__}.{name}")
        rows.append(
            {
                "name": module.NAME,
                "version": module.VERSION,
                "scope": module.SCOPE,
                "summary": module.SUMMARY,
                "options": [dict(item) for item in module.OPTIONS],
                "values": [{"name": key, **item} for key, item in module.VALUES.items()],
            }
        )
    return sorted(rows, key=lambda row: row["name"])
