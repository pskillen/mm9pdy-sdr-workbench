"""Built-in analysers. Each module has NAME, VERSION, SCOPE, SUMMARY, OPTIONS, VALUES and a `run` function.

`declared()` is the one list of what they are, read from the modules themselves (see `workbench.analysis.declare`).
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Literal

NAMES = (
    "am",
    "audio",
    "detector",
    "dmr",
    "dpmr",
    "dtmf",
    "fm",
    "fsk2",
    "fsk4",
    "levels",
    "lora",
    "m17",
    "meshcore",
    "meshtastic",
    "nxdn",
    "p25",
    "spectra",
    "ssb",
    "text5rm",
    "textk5",
    "ysf",
)
RRC_EYE_ANALYSERS = ("fsk4", "dmr", "m17")
DIGITAL_MODES = ("dmr", "m17", "nxdn", "dpmr", "p25", "ysf")
ANALOG_MODES = ("am", "ssb")
MESH_MODES = ("meshtastic", "meshcore")
LORA_MODES = ("lora", *MESH_MODES)
TEXT_MODES = ("text5rm", "textk5")
MODES = (*DIGITAL_MODES, "fm", *ANALOG_MODES, *LORA_MODES, *TEXT_MODES, "dtmf")
ModeIntent = Literal["off", "detect", "expect"]
LEGACY_FSK4_MODES = {"dmr": "dmr", "m17": "m17", "nxdn96": "nxdn"}


def legacy_fsk4_mode(protocol: object) -> str | None:
    return LEGACY_FSK4_MODES.get(protocol) if isinstance(protocol, str) else None


def mode_intent(entry: object, *, named: bool = False) -> ModeIntent:
    """Resolve a mode entry from a project or saved snapshot. Off also applies to named requests."""
    mode = entry.get("mode") if isinstance(entry, dict) else None
    if mode == "off":
        return "off"
    return "expect" if named or mode == "expect" else "detect"


OPT_IN_MODES = ("text5rm", "textk5", "dtmf")


def intent(name: str, settings: dict, *, named: bool = False) -> ModeIntent:
    """Resolve a mode, keeping opt-in modes off until named or configured."""
    if name in OPT_IN_MODES and name not in settings:
        return "expect" if named else "off"
    return mode_intent(settings.get(name), named=named)


def snapshot_analyser_settings(record: dict) -> dict:
    """Read analyser entries from a run without consulting the current project."""
    snap = record.get("project_snapshot")
    manifest = snap.get("manifest") if isinstance(snap, dict) else None
    settings = manifest.get("analysers") if isinstance(manifest, dict) else None
    return settings if isinstance(settings, dict) else {}


def legacy_explicit_modes(settings: dict) -> set[str]:
    """Recover which skip reasons older revisions show in the Inspector."""

    def enabled(entry: object) -> bool:
        return not (isinstance(entry, dict) and entry.get("enabled") is False)

    names = {name for name in ("dmr", "m17", "nxdn") if name in settings and enabled(settings[name])}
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
