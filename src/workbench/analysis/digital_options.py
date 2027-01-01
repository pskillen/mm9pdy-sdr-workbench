"""Project options for the M17, DMR, NXDN, dPMR, YSF and P25 analysers."""

from workbench.analysis.declare import option, value
from workbench.analysis.keyup_audio import MAX_KEYUP_S

DEFAULT_MAX_ANALYSED_S = 10.0
LIMIT = "max_analysed_s"
DURATION_RANGE = f"from 1 to {MAX_KEYUP_S:g} seconds"
OPTIONS = (option(LIMIT, "number", DEFAULT_MAX_ANALYSED_S, f"Maximum key-up duration to analyse, {DURATION_RANGE}."),)
ANALYSED_S = value("s", "How much of the key-up was analysed, up to the configured limit.")


def validate_limit(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 1 <= value <= MAX_KEYUP_S:
        raise ValueError(f"{LIMIT} must be a number {DURATION_RANGE}")
    return float(value)


def normalize(options: dict) -> dict:
    """Use a valid setting from a project or snapshot, or let the analyser use its default."""
    try:
        return {LIMIT: validate_limit(options.get(LIMIT))}
    except ValueError:
        return {}
