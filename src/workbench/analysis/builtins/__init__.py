"""Built-in analysers. Each module has NAME, VERSION, SCOPE, SUMMARY, OPTIONS, VALUES and a `run` function.

`declared()` is the one list of what they are, read from the modules themselves (see `workbench.analysis.declare`).
"""

from __future__ import annotations

import importlib
from pathlib import Path

NAMES = ("audio", "detector", "fm", "fsk2", "fsk4", "levels", "nxdn", "p25", "spectra")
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
