"""Project validation and runtime defaults for detector options."""


def hang(value):
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0.06 <= value <= 10:
        raise ValueError("Detector hang must be a number from 0.06 through 10 seconds.")
    return float(value)


def whole(value):
    if not isinstance(value, bool):
        raise ValueError("Detector whole_capture must be true or false.")  # noqa: TRY004
    return value


VALIDATORS = {"hang_s": hang, "whole_capture": whole}


def normalize(options):
    normalized = {}
    if isinstance(options, dict):
        for key, validate in VALIDATORS.items():
            if key in options:
                try:
                    normalized[key] = validate(options[key])
                except ValueError:
                    pass
    return normalized
