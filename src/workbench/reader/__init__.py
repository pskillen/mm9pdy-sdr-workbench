"""Screen readers: turn one photographed screen into rows of text.

The reader lane (`workbench.server.reader_lane`) calls a `Reader` for each shot, one at a time, away from the run
engine's lock. Readers include `off` (no reading: the owner types the rows), `fake` (tests and the demo), and
`anthropic` (opt-in Claude API). New readers plug into the same `Reader` protocol.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from workbench.project.schema import ScreenPreset

ENGINES = ("off", "fake", "anthropic")
DEMO_DELAY_S = 0.8  # long enough that "reading..." shows in the demo
_ROW_ALNUM = set("0123456789ABCDEFabcdef") | set("OolISB")
_REAL_HEX = set("0123456789ABCDEFabcdef")
_LOOKALIKES = frozenset("OolISB")


@dataclass(frozen=True)
class ShotImage:
    jpeg: bytes
    frame: tuple[int, int]  # width, height
    screen_box: tuple[float, float, float, float]  # the outline in frame pixels
    preset: ScreenPreset
    n: int = 1  # the shot's number in its draft (the demo reader picks its rows by it)


@dataclass(frozen=True)
class Row:
    badge: int | None
    text: str
    doubt: tuple[int, ...] = ()
    cut: bool = False


@dataclass
class Reading:
    rows: list[Row]
    reader: str  # "fake", "anthropic:claude-sonnet-5-5", ...
    seconds: float


class ReadError(Exception):
    """A shot that could not be read. The message is in plain words and is shown on the shot."""


class Reader(Protocol):
    name: str
    label: str
    sends_photos: bool

    def problem(self) -> str | None:
        """Why this reader cannot run now, or None."""
        ...

    def read(self, shot: ShotImage, timeout_s: float) -> Reading: ...


def _hex_or_digit_row(text: str) -> bool:
    letters = [char for char in text if char.isalnum()]
    if not letters or not all(char in _ROW_ALNUM for char in letters):
        return False
    if not any(char in _REAL_HEX for char in letters):
        return False
    if sum(1 for char in letters if char in _LOOKALIKES) > 2:
        return False
    return any(char.isdigit() for char in letters)


def mark_confusions(row: Row) -> Row:
    """Mark lookalike letters O, l, I, S and B (only when every other letter is A–F) in a short hex-looking row."""
    text = row.text or ""
    if not _hex_or_digit_row(text):
        return row
    letters = [char for char in text if char.isalpha()]
    doubt = set(row.doubt)
    for index, char in enumerate(text):
        if char not in _LOOKALIKES:
            continue
        if char == "B" and any(letter.upper() not in "ABCDEF" for letter in letters):
            continue
        doubt.add(index)
    return Row(row.badge, row.text, tuple(sorted(doubt)), row.cut)


class OffReader:
    name = "off"
    label = "No reader"
    sends_photos = False

    def problem(self) -> str | None:
        return "No reader is set up: type the rows"

    def read(self, shot: ShotImage, timeout_s: float) -> Reading:
        raise ReadError(self.problem())


class FakeReader:
    """Answers with the preset's sample rows, four to a shot: shot 1 gets rows 1 to 4, shot 2 rows 5 to 8, and so on
    around the sample. Its first row with a 0 or an O carries a doubt, and a row as long as the preset's `max_chars`
    is `cut`, so a page can show both marks."""

    name = "fake"
    label = "Demo reader"
    sends_photos = False

    def __init__(self, delay_s: float = 0.0):
        self.delay_s = delay_s

    def problem(self) -> str | None:
        return None

    def read(self, shot: ShotImage, timeout_s: float) -> Reading:
        began = time.monotonic()
        if self.delay_s > timeout_s:
            time.sleep(timeout_s)
            raise ReadError("Reading took too long")
        if self.delay_s > 0:
            time.sleep(self.delay_s)
        preset = shot.preset
        limit = preset.rows.max_chars if preset.rows is not None else None
        sample = list(preset.sample or [(index, f"demo row {index}") for index in range(1, 13)])
        start = 4 * (shot.n - 1)
        rows, doubted = [], False
        for offset in range(4):
            badge, text = sample[(start + offset) % len(sample)]
            doubt: tuple[int, ...] = ()
            if not doubted:
                spot = next((index for index, char in enumerate(text) if char in "0O"), None)
                if spot is not None:
                    doubt, doubted = (spot,), True
            rows.append(Row(badge, text, doubt, limit is not None and len(text) >= limit))
        return Reading(rows, self.name, round(time.monotonic() - began, 3))


class DemoAnthropicReader(FakeReader):
    """Demo-only stand-in so screenshots can show the Claude reader line without calling the API."""

    name = "anthropic:claude-sonnet-5-5"
    label = "Claude API (claude-sonnet-5-5)"
    sends_photos = True


def build_reader(cfg_screen_reader: dict | None, env: dict, *, demo: bool) -> Reader:
    """The reader the config asks for. An empty setting is `off`, or the demo reader in `--demo`. `env` is where a
    later reader finds its secret."""
    setting = cfg_screen_reader or {}
    engine = setting.get("engine")
    if engine is None:
        engine = "fake" if demo else "off"
    if demo and env.get("WORKBENCH_DEMO_ANTHROPIC_LINE") == "1":
        return DemoAnthropicReader(float(setting.get("delay_s", DEMO_DELAY_S if not setting else 0.0)))
    if engine == "fake":
        return FakeReader(float(setting.get("delay_s", DEMO_DELAY_S if demo and not setting else 0.0)))
    if engine == "anthropic":
        from workbench.reader.anthropic import AnthropicReader

        anthropic_cfg = setting.get("anthropic") if isinstance(setting.get("anthropic"), dict) else {}
        model = anthropic_cfg.get("model", "claude-sonnet-5-5")
        key_env = anthropic_cfg.get("key_env", "ANTHROPIC_API_KEY")
        key = env.get(key_env) if isinstance(env.get(key_env), str) else ""
        send_photos = bool(anthropic_cfg.get("send_photos"))
        return AnthropicReader(model, key, send_photos, key_env=key_env)
    return OffReader()
