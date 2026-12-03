"""Project option validation and runtime defaults for AM and SSB."""

from workbench.analysis.builtins import am, ssb

VALIDATORS = {
    "am": {"audio_bw_hz": am.validate_audio_bw},
    "ssb": {"audio_bw_hz": ssb.validate_audio_bw, "sideband": ssb.validate_sideband},
}


def normalize(name: str, options: object) -> dict:
    """Keep valid options from a project or snapshot and let the analyser default the rest."""
    normalized = {}
    if isinstance(options, dict):
        for key, validate in VALIDATORS[name].items():
            if key not in options:
                continue
            try:
                normalized[key] = validate(options[key])
            except ValueError:
                continue
    return normalized
