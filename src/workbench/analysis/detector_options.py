"""Project validation and runtime defaults for detector options."""

import math

from pydantic import BaseModel, ConfigDict, Field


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


class RunDetector(BaseModel):
    """Run overrides use integer units on the detector's window grid."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    gap_ms: int = Field(default=60, ge=10, le=10000, multiple_of=10)
    minimum_ms: int = Field(default=50, ge=10, le=10000, multiple_of=10)
    whole_capture: bool = False
    threshold_db: float = Field(default=10, ge=1, le=40)

    @classmethod
    def project(cls, options: dict):
        normalized = normalize(options)
        return cls(
            gap_ms=math.ceil(normalized.get("hang_s", 0.06) * 100 - 1e-9) * 10,
            whole_capture=normalized.get("whole_capture", False),
        )

    def grouping(self) -> dict:
        return {"hang_s": self.gap_ms / 1000, "whole_capture": self.whole_capture, "min_windows": self.minimum_ms // 10}
