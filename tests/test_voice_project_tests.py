"""The ready-made voice tests in the project guide: they must parse, and on the readings of a healthy, a faulty, a
muted, a 1600 and an undecoded key-up they only ever pass, warn or leave the key-up unrated. They never fail."""

import json
import re
from pathlib import Path

import pytest

from workbench.analysis.tests_eval import run_threshold
from workbench.project import expr

GUIDE = Path(__file__).parent.parent / "docs" / "guide" / "writing-a-project.md"


def _tests() -> list[dict]:
    block = re.search(r"```json\n(\{\"id\": \"m17-voice-level\".*?)\n```", GUIDE.read_text(encoding="utf-8"), re.DOTALL)
    assert block, "the guide's M17 voice tests are missing"
    return json.loads(f"[{block.group(1)}]")


HEALTHY = {
    "voice_decoded": True,
    "voice_silent": False,
    "voice_rms_dbfs": -19.2,
    "voice_low_share": 0.13,
    "c2_energy_median": 23.0,
    "c2_lsp1_min_share": 0.0,
}
FAULTY = {
    **HEALTHY,
    "voice_rms_dbfs": -38.9,
    "voice_low_share": 0.95,
    "c2_energy_median": 8.0,
    "c2_lsp1_min_share": 0.98,
}
MUTED = {**HEALTHY, "voice_silent": True, "voice_rms_dbfs": None, "voice_low_share": None, "c2_energy_median": None}
AT_1600 = {**HEALTHY, "c2_energy_median": None, "c2_lsp1_min_share": None}
UNDECODED = {
    "voice_decoded": False,
    "voice_reason": "Encrypted (AES 128): the voice cannot be decoded without the key.",
}


def _verdicts(values: dict | None) -> dict[str, str]:
    row: dict = {"n": 1, "tags": {"kind": "voice"}}
    results = {} if values is None else {"fsk4": values}
    return {test["id"]: run_threshold(test, row, results).verdict for test in _tests()}


def test_the_guides_tests_parse_and_apply_to_voice_key_ups():
    tests = _tests()
    assert [t["id"] for t in tests] == ["m17-voice-level", "m17-encoder-input"]
    for test in tests:
        assert test["kind"] == "threshold" and test["applies"] == {"tags": {"kind": "voice"}}
        expr.parse(test["pass"])
        expr.parse(test["warn"])  # the warn line is the only fallback: there is no fail line to write


@pytest.mark.parametrize(
    ("values", "level", "encoder"),
    [
        (HEALTHY, "pass", "pass"),
        (FAULTY, "warn", "warn"),
        (MUTED, "warn", "unrated"),
        (AT_1600, "pass", "unrated"),
        (UNDECODED, "unrated", "unrated"),
        (None, "unrated", "unrated"),
    ],
)
def test_healthy_voice_passes_everything_else_warns_or_is_unrated_and_nothing_fails(values, level, encoder):
    assert _verdicts(values) == {"m17-voice-level": level, "m17-encoder-input": encoder}
