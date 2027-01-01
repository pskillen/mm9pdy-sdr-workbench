"""The `project.json` schema (version 1), timeline files and their steps, as pydantic models.

Unknown keys are errors everywhere, so a typo is caught instead of ignored. The models check shape and types;
the cross-checks (ids that must exist, tag values that must be declared, executables that must be there) live in
`workbench.project.validate`. The format is described in docs/reference/project-format.md.

Python names that clash with a keyword or with pydantic (`schema`, `pass`, `from`) carry the JSON name as an alias;
`model_dump()` writes the JSON names.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_serializer,
    model_validator,
)

from workbench.analysis.builtins import ANALOG_MODES, LORA_MODES, MODES, TEXT_MODES, ModeIntent

SCHEMA_VERSION = 1

PROJECT_ID = r"^[a-z0-9][a-z0-9-]{0,63}$"
ITEM_ID = r"^[a-z0-9][a-z0-9_-]{0,63}$"
NAME = r"^[a-z][a-z0-9_]{0,63}$"
ENV_NAME = r"^[A-Z_][A-Z0-9_]*$"
PROFILE_REF = r"^[a-z0-9][a-z0-9_-]*@[0-9]+$"
SCREEN_REF = r"^[a-z0-9][a-z0-9_-]*(@[0-9]+)?$"

BUILTIN_COLUMNS = ("sent", "on_air", "decoded", "verdict")
BUILTIN_ANALYSERS = (
    "detector",
    "levels",
    "spectra",
    "audio",
    "fsk2",
    "fsk4",
    "dmr",
    "m17",
    "fm",
    "p25",
    "nxdn",
    "dpmr",
    "ysf",
    *ANALOG_MODES,
    *LORA_MODES,
    *TEXT_MODES,
    "dtmf",
)
BLOCKS = ("prompt", "timer", "input", "set-tags", "check", "action", "analyse")
PLACEHOLDERS = ("run_dir", "run_id", "project_dir", "step", "capture", "firmware")

ProjectId = Annotated[str, StringConstraints(pattern=PROJECT_ID)]
ItemId = Annotated[str, StringConstraints(pattern=ITEM_ID)]
Name = Annotated[str, StringConstraints(pattern=NAME)]
Text = Annotated[str, StringConstraints(min_length=1)]
Number = int | float
TagValue = str | int | float
Reference = Annotated[str, StringConstraints(pattern=PROFILE_REF)]
EnvName = Annotated[str, StringConstraints(pattern=ENV_NAME)]


class Model(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        validate_by_alias=True,
        validate_by_name=False,
        serialize_by_alias=True,
    )


class Firmware(Model):
    name: Text
    expects: Text
    commit: str | None = None
    note: str | None = None


class Frequency(Model):
    id: ItemId
    label: Text
    hz: Annotated[Number, Field(gt=0)]
    bandwidth_hz: Annotated[Number, Field(gt=0)]


class Dongle(Model):
    gain_db: Number | Literal["auto"]
    digital_agc: bool | None = None
    ppm: int | None = None
    sample_rate: int | None = None
    offset_hz: int | None = None


class TagDef(Model):
    values: list[TagValue] | None = None
    pattern: str | None = None

    @model_validator(mode="after")
    def one_form(self):
        if (self.values is None) == (self.pattern is None):
            raise ValueError("give either 'values' (a list) or 'pattern' (a regular expression), not both")
        if self.values is not None and not self.values:
            raise ValueError("'values' needs at least one value")
        if self.pattern is not None:
            try:
                re.compile(self.pattern)
            except re.error as error:
                raise ValueError(f"'pattern' is not a valid regular expression: {error}") from None
            if re.search(r"\([^()]*[*+][^()]*\)[*+{]", self.pattern):
                raise ValueError(
                    "'pattern' repeats a group that itself repeats, which can make matching hang; "
                    "write it without nested repeats"
                )
        return self


class Marker(Model):
    key: Annotated[str, StringConstraints(pattern=r"^[1-9]$")]
    label: Text
    tags: dict[Name, TagValue] | None = None


class AnalyserSettings(Model):
    enabled: bool = True
    mode: ModeIntent | None = None
    options: dict[str, object] = Field(default_factory=dict)
    timeout_s: Annotated[Number, Field(ge=1, le=600)] | None = None
    # Project files the analyser reads, by the name it asks for (`ctx.reference(name)`): a lab table, a known vector.
    references: dict[Name, Annotated[str, StringConstraints(min_length=1, max_length=256)]] = Field(
        default_factory=dict
    )

    @field_validator("mode")
    @classmethod
    def _mode_is_set(cls, value: ModeIntent | None) -> ModeIntent:
        if value is None:
            raise ValueError("Choose off, detect or expect")
        return value


class Applies(Model):
    tags: dict[Name, TagValue] | None = None
    steps: list[str] | None = None
    markers: list[str] | None = None
    scope: Literal["keyup", "run"] | None = None


class ThresholdTest(Model):
    id: ItemId
    kind: Literal["threshold"]
    applies: Applies | None = None
    pass_: Annotated[str, StringConstraints(min_length=1)] = Field(alias="pass")
    warn: str | None = None
    why: str | None = None


class PythonTest(Model):
    id: ItemId
    kind: Literal["python"]
    file: Text
    applies: Applies | None = None


Test = Annotated[ThresholdTest | PythonTest, Field(discriminator="kind")]


class Column(Model):
    id: ItemId
    label: Text
    count: Text


class ResultsTable(Model):
    group_by: list[Name]
    columns: list[Text | Column] = Field(min_length=1)


class ActionResults(Model):
    name: Text
    path: Text


ACTION_KINDS = {
    "check": "A command that answers whether the bench is ready: exit 0 lets the run go on, anything else is red "
    "with its output, and the person may Override with a reason.",
    "action": "A command that does something (send a test, pull results over a cable): shown with its argv, a "
    "running clock and the streamed output, and the run goes on when it exits 0.",
    "results": "An action or check with `results` set: when it exits 0 the workbench reads the file it wrote "
    "(results-1 format), shows it as a card and lets tests read its values as <results.name>.<value>.",
}


class Action(Model):
    """A command a project allows: a list of arguments (never a shell string), run from a timeline step."""

    kind: Literal["action", "check"]
    argv: list[str] = Field(min_length=1)
    cwd: str | None = None
    env: list[EnvName] = Field(default_factory=list)
    timeout_s: Annotated[Number, Field(ge=1, le=3600)] | None = None
    results: ActionResults | None = None


# A sample row is `[badge number or null, text]`; strict mode wants a tuple, JSON gives a list.
SampleRow = Annotated[tuple[int | None, str], BeforeValidator(lambda v: tuple(v) if isinstance(v, list) else v)]


class ScreenBox(Model):
    """A rectangle in screen pixels: `x` and `y` of the top-left corner, then `w` and `h`."""

    x: Annotated[int, Field(ge=0)]
    y: Annotated[int, Field(ge=0)]
    w: Annotated[int, Field(ge=1)]
    h: Annotated[int, Field(ge=1)]

    @model_validator(mode="before")
    @classmethod
    def from_list(cls, value):
        """Accept the short form `[x, y, w, h]` as well as an object."""
        if isinstance(value, list | tuple):
            if len(value) != 4:
                raise ValueError("a box is [x, y, w, h]: four whole numbers")
            return dict(zip(("x", "y", "w", "h"), value, strict=True))
        return value

    @model_serializer
    def as_list(self) -> list[int]:
        return [self.x, self.y, self.w, self.h]


class NamedBox(Model):
    """A named rectangle of the screen, such as the title bar to ignore or the region holding the log rows."""

    name: Text
    box: ScreenBox


class ScreenBadge(Model):
    """The numbered badge at the left of each row: `box_w` pixels of badge column, and/or the badge's own `box`."""

    box_w: Annotated[int, Field(ge=1)] | None = None
    box: ScreenBox | None = None  # [x, y, w, h] inside one row, y counted from the row's top

    @model_validator(mode="after")
    def needs_a_size(self):
        if self.box_w is None and self.box is None:
            raise ValueError("a badge needs 'box_w' (the column width) or 'box' ([x, y, w, h] inside a row)")
        return self


class ScreenRows(Model):
    """How the log rows are laid out: `count` rows, `pitch` pixels apart from `first_y`, about `max_chars` characters each."""

    count: Annotated[int, Field(ge=1, le=20)]
    pitch: Annotated[int, Field(ge=1)]
    first_y: Annotated[int, Field(ge=0)]
    height: Annotated[int, Field(ge=1)] | None = None  # a row's own height, at most `pitch`
    badge: ScreenBadge | None = None
    text_x: Annotated[int, Field(ge=0)] | None = None  # where a row's text starts
    max_chars: Annotated[int, Field(ge=1)]  # advisory: the font is proportional

    @model_validator(mode="after")
    def height_fits_pitch(self):
        if self.height is not None and self.height > self.pitch:
            raise ValueError("a row's 'height' cannot be more than its 'pitch'")
        return self


class ScreenPreset(Model):
    """One radio screen layout in screen pixels: what to ignore, where the log rows are, and how they are spaced."""

    label: Text
    size: Annotated[list[Annotated[int, Field(ge=1, le=2048)]], Field(min_length=2, max_length=2)]
    ignore: list[NamedBox] = Field(default_factory=list)
    regions: list[NamedBox] = Field(min_length=1)
    rows: ScreenRows | None = None
    hint: str | None = None
    sample: list[SampleRow] | None = None


class Manifest(Model):
    schema_: Literal[1] = Field(alias="schema")
    id: ProjectId
    name: Text
    description: str | None = None
    workbench: Text
    firmware: Firmware | None = None
    frequencies: list[Frequency] = Field(min_length=1)
    dongle: Dongle | None = None
    tags: dict[Name, TagDef] = Field(default_factory=dict)
    markers: list[Marker] = Field(default_factory=list)
    decode_profiles: list[Reference] = Field(default_factory=lambda: ["bk4819-2fsk@1"])
    analysers: dict[Name, AnalyserSettings] = Field(default_factory=dict)
    tests: list[Test] = Field(default_factory=list)
    results_table: ResultsTable | None = None
    timelines: dict[ItemId, Text] = Field(default_factory=dict)
    actions: dict[ItemId, Action] = Field(default_factory=dict)
    screens: dict[ItemId, ScreenPreset] = Field(default_factory=dict)

    @field_validator("analysers")
    @classmethod
    def _mode_analysers(cls, settings: dict[str, AnalyserSettings]) -> dict[str, AnalyserSettings]:
        for name, entry in settings.items():
            if entry.mode is not None and name not in MODES:
                raise ValueError(f"analysers.{name}.mode is only available for {', '.join(MODES)}")
        return settings


# --- timeline files -------------------------------------------------------------------------------------------


class Recording(Model):
    from_: str = Field(default="start", alias="from")
    to: str = "end"
    stop_after_s: Annotated[Number, Field(ge=0)] = 0
    max_s: Annotated[int, Field(ge=1, le=3600)] = 3600


class _Step(Model):
    id: ItemId
    text: str
    hint: str | None = None
    group: str | None = None


class Expect(Model):
    keyups: Annotated[int, Field(ge=0)]


class Prompt(_Step):
    """Show an instruction and wait for Next; `expect` shows how many key-ups to look for.

    With `auto_advance` the step moves on by itself `advance_after_s` seconds after the expected number of key-ups
    has been heard, unless the owner presses Hold, more key-ups than expected are heard, or the radio is keyed.
    """

    block: Literal["prompt"]
    expect: Expect | None = None
    auto_advance: bool = False
    advance_after_s: Annotated[Number, Field(ge=0, le=60)] = 2

    @model_validator(mode="after")
    def check_advance(self):
        if self.auto_advance and (self.expect is None or self.expect.keyups < 1):
            raise ValueError("auto_advance needs expect: {keyups: n} with n of 1 or more")
        return self


class Timer(_Step):
    """A countdown of `seconds` that must reach zero before Next is accepted.

    With `auto_start` the countdown starts when the step becomes active (a Redo too), with no Start press. With
    `auto_advance` the step finishes by itself at zero, unless the owner presses Hold.
    """

    block: Literal["timer"]
    seconds: Annotated[int, Field(ge=1, le=3600)]
    auto_start: bool = False
    auto_advance: bool = False


TEXT_LIMIT = 500  # characters in a `text` answer
SCREEN_LOG_LIMIT = 8000  # characters in a typed `screen-log` answer (a D890 dPMR log is about 830)

INPUT_FIELD_TYPES = {
    "choice": "One of a fixed list of options (`options`).",
    "text": f"A line of text, at most {TEXT_LIMIT} characters.",
    "int": "A whole number.",
    "number": "Any number.",
    "screen-log": (
        "A radio's log screens, read through a screen preset (`screen`). "
        f"Typed for now, up to {SCREEN_LOG_LIMIT} characters."
    ),
}


class InputField(Model):
    """One value a person gives in an input step: a choice, text, a whole number, a number, or a photographed screen log.

    A `screen-log` field names a screen preset (`screen`). Until photo capture ships it is answered by typing.
    """

    name: Name
    type: Literal["choice", "text", "int", "number", "screen-log"]
    options: list[str] | None = None
    required: bool = True
    screen: Annotated[str, StringConstraints(pattern=SCREEN_REF)] | None = None

    @model_validator(mode="after")
    def check_shape(self):
        if self.type == "choice" and not self.options:
            raise ValueError("a 'choice' field needs a non-empty 'options' list")
        if self.type != "choice" and self.options is not None:
            raise ValueError("'options' belongs to 'choice' fields only")
        if self.type == "screen-log" and not self.screen:
            raise ValueError(
                "a 'screen-log' field needs a 'screen': a built-in preset such as d890-list@1, or a preset id from project.json"
            )
        if self.type != "screen-log" and self.screen is not None:
            raise ValueError("'screen' belongs to 'screen-log' fields only")
        return self


class Input(_Step):
    """Ask for typed values (`fields`), tied to a key-up by `bind`, for tests to read as input.<name>."""

    block: Literal["input"]
    fields: list[InputField] = Field(min_length=1)
    bind: Literal["latest-keyup", "pick", "run"]


class SetTags(_Step):
    """Set tags for the key-ups that follow: fixed (`tags`), picked by the person (`choose`), or silently."""

    block: Literal["set-tags"]
    tags: dict[Name, TagValue] | None = None
    choose: dict[Name, list[TagValue]] | None = None
    silent: bool = False

    @model_validator(mode="after")
    def one_form(self):
        if (self.tags is None) == (self.choose is None):
            raise ValueError("give either 'tags' (set them) or 'choose' (ask for them), not both")
        return self


class Check(_Step):
    """Run the project's check action; the run goes on when it exits 0, else it is red with Override."""

    block: Literal["check"]
    action: ItemId


class ActionStep(_Step):
    """Run the project's action (a command) with a running clock and an optional cue tick."""

    block: Literal["action"]
    action: ItemId
    confirm: str | None = None
    cue_s: Annotated[Number, Field(ge=0)] | None = None
    cue_text: Annotated[str, StringConstraints(max_length=20)] | None = None

    @model_validator(mode="after")
    def cue_text_needs_cue(self):
        if self.cue_text is not None and self.cue_s is None:
            raise ValueError("'cue_text' labels the tick that 'cue_s' draws, so it needs 'cue_s'")
        return self


class Analyse(_Step):
    """Run an analysis of what has been captured so far and move on."""

    block: Literal["analyse"]
    analysers: list[Name] = Field(default_factory=list)
    tests: list[ItemId] = Field(default_factory=list)


Step = Annotated[Prompt | Timer | Input | SetTags | Check | ActionStep | Analyse, Field(discriminator="block")]


class Timeline(Model):
    name: Text
    frequency: ItemId
    recording: Recording = Field(default_factory=Recording)
    steps: list[Step] = Field(min_length=1)
