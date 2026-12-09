"""One handler per step block. The engine owns the state; a handler decides what a command does to one step.

A handler's `activate` runs when its step becomes active and returns True when the step finishes by itself (a
silent set-tags, an analyse step). `tick` runs on the engine's tick (every 0.1 s) for the active step and returns
`ADVANCE` when the step should finish now (an auto-advance), `CHANGED` when it changed what it stores, else None.
`command` runs when a browser sends a verb for the active step and returns True
when that finishes the step. Both may raise `StepError`: status 409 for "this step is not waiting for that", 400
(with `fields`) for input that does not fit. A `check` or `action` step stays active while its command runs; the
engine finishes or fails it when the action lane reports the exit (see `RunEngine._action_exited`).
"""

from __future__ import annotations

import math
import re
from copy import deepcopy
from typing import Protocol

from workbench.project.schema import (
    SCREEN_LOG_LIMIT,
    TEXT_LIMIT,
    ActionStep,
    Analyse,
    Check,
    Input,
    Prompt,
    SetTags,
    Timer,
)

_PLACEHOLDER = re.compile(r"\{\{|\}\}|\{([a-z][a-z0-9_]*)\}")


ADVANCE = "advance"
CHANGED = "changed"


class StepError(ValueError):
    """A command that cannot be done. `status` is the HTTP code, `fields` the per-field messages for a 400."""

    def __init__(self, message: str, status: int = 409, fields: dict[str, str] | None = None):
        super().__init__(message)
        self.status = status
        self.fields = fields or {}


class Context(Protocol):
    """What a handler may ask of the engine."""

    def now(self) -> float: ...
    def apply_tags(self, tags: dict, uid: str) -> None: ...
    def record_input(self, uid: str, step: Input, values: dict, keyup_t: float | None) -> None: ...
    def latest_keyup_t(self) -> float | None: ...
    def heard(self, uid: str) -> int: ...
    def keyed(self) -> bool: ...
    def run_analysis(self, step: Analyse) -> None: ...
    def device(self) -> str: ...
    def prepare_action(self, step, inst: dict) -> None: ...
    def start_when_ready(self, step, inst: dict) -> None: ...
    def run_action(self, step, inst: dict) -> None: ...
    def stop_action(self, inst: dict) -> None: ...
    def record_override(self, inst: dict, note: str) -> None: ...
    def screen_rev(self, uid: str, field: str) -> int | None: ...


def fill(text: str | None, values: dict) -> str | None:
    """Fill `{name}` placeholders for display. A name with no value stays as written; `{{` and `}}` are braces."""
    if text is None:
        return None

    def replace(match: re.Match) -> str:
        if match.group(0) == "{{":
            return "{"
        if match.group(0) == "}}":
            return "}"
        value = values.get(match.group(1))
        return match.group(0) if value is None else str(value)

    return _PLACEHOLDER.sub(replace, text)


def _same(value, allowed) -> bool:
    return type(value) in (str, int, float) and any(type(value) is type(item) and value == item for item in allowed)


def clean_values(step: Input, given) -> dict:
    """Check the typed values of an input step against its fields. Raises a 400 with one message per bad field."""
    if not isinstance(given, dict):
        raise StepError("Send the values as an object", 400)
    known = {field.name: field for field in step.fields}
    errors: dict[str, str] = {name: "There is no such field" for name in given if name not in known}
    values: dict = {}
    for name, field in known.items():
        raw = given.get(name)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            if field.required:
                errors[name] = "This is needed"
            continue
        if field.type == "choice":
            if raw in (field.options or []) and isinstance(raw, str):
                values[name] = raw
            else:
                errors[name] = f"Choose one of: {', '.join(field.options or [])}"
        elif field.type == "text":
            if isinstance(raw, str) and len(raw.strip()) <= TEXT_LIMIT:
                values[name] = raw.strip()
            else:
                errors[name] = f"Enter text of at most {TEXT_LIMIT} characters"
        elif field.type == "screen-log":
            log = (
                "\n".join(line.rstrip() for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")).strip()
                if isinstance(raw, str)
                else None
            )
            if log is not None and len(log) <= SCREEN_LOG_LIMIT:
                values[name] = log
            else:
                errors[name] = f"Enter a log of at most {SCREEN_LOG_LIMIT} characters"
        elif field.type == "int":
            number = _number(raw)
            if number is not None and number == int(number):
                values[name] = int(number)
            else:
                errors[name] = "Enter a whole number"
        else:
            number = _number(raw)
            if number is None:
                errors[name] = "Enter a number"
            else:
                values[name] = number
    if errors:
        raise StepError("Check the fields marked below", 400, errors)
    return values


def _number(raw) -> int | float | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, str):
        try:
            raw = float(raw.strip()) if re.search(r"[.eE]", raw) else int(raw.strip())
        except ValueError:
            return None
    if isinstance(raw, int | float) and math.isfinite(raw):
        return raw
    return None


def clean_choice(step: SetTags, given) -> dict:
    """Check `{tag: value}` against the step's `choose`. Every named tag needs one of its listed values."""
    if not isinstance(given, dict):
        raise StepError("Send the choice as an object", 400)
    wanted = step.choose or {}
    errors: dict[str, str] = {name: "There is no such tag to choose" for name in given if name not in wanted}
    chosen: dict = {}
    for name, allowed in wanted.items():
        if name not in given:
            errors[name] = "Choose a value"
        elif _same(given[name], allowed):
            chosen[name] = given[name]
        else:
            errors[name] = f"Choose one of: {', '.join(str(item) for item in allowed)}"
    if errors:
        raise StepError("Check the choice", 400, errors)
    return chosen


class Handler:
    block = ""

    def view(self, step, inst: dict) -> dict:
        """The step's own part of the published `current`."""
        return {}

    def activate(self, ctx: Context, step, inst: dict) -> bool:
        return False

    def tick(self, ctx: Context, step, inst: dict) -> str | None:
        return None

    def command(self, ctx: Context, step, inst: dict, verb: str, body: dict) -> bool:
        raise StepError("This step does not take that command")


class PromptHandler(Handler):
    block = "prompt"

    def view(self, step: Prompt, inst):
        return {
            "expect": step.expect.model_dump() if step.expect else None,
            "auto_advance": step.auto_advance,
            "advance_after_s": step.advance_after_s if step.auto_advance else None,
            "advance_at": inst.get("advance_at"),
            "advance_left": inst.get("advance_left"),
            "advance_held": inst.get("advance_held"),
        }

    def tick(self, ctx, step: Prompt, inst):
        """Auto-advance after the key-ups. The count is the live key-ups that started during this attempt, as the
        page counts them. It arms when the count is exactly the expected one, and the delay starts then (a key-up is
        counted when it ends). While the radio is keyed the delay pauses (`advance_left`); a count over the expected
        one cancels it (`advance_held: "over"`)."""
        if not step.auto_advance or inst.get("advance_held"):
            return None
        # Keyed first: the live tail says quiet only once a closing key-up is in the count, so reading the count
        # second can never see a quiet radio and the count from before that key-up.
        keyed = ctx.keyed()
        count = ctx.heard(inst["uid"])
        wanted = step.expect.keyups
        if count > wanted:
            inst.pop("advance_at", None)
            inst.pop("advance_left", None)
            inst["advance_held"] = "over"
            return CHANGED
        if count < wanted:
            return None
        now = ctx.now()
        changed = None
        if "advance_at" not in inst and "advance_left" not in inst:
            inst["advance_left"] = float(step.advance_after_s)  # armed, waiting for the radio to be quiet
            changed = CHANGED
        if keyed and "advance_at" in inst:
            inst["advance_left"] = max(0.0, inst.pop("advance_at") - now)
            return CHANGED
        if not keyed and "advance_left" in inst:
            inst["advance_at"] = now + inst.pop("advance_left")
            changed = CHANGED
        if "advance_at" in inst and now >= inst["advance_at"]:
            return ADVANCE
        return changed

    def command(self, ctx, step, inst, verb, body):
        if verb == "hold":
            hold(step, inst)
            return False
        if verb != "next":
            return super().command(ctx, step, inst, verb, body)
        return True


class TimerHandler(Handler):
    block = "timer"

    def view(self, step: Timer, inst):
        return {
            "seconds": step.seconds,
            "timer_end": inst.get("timer_end"),
            "auto_advance": step.auto_advance,
            "advance_held": inst.get("advance_held"),
            "advance_paused": bool(inst.get("advance_paused")),
        }

    def activate(self, ctx, step: Timer, inst):
        if step.auto_start:
            inst["timer_end"] = ctx.now() + step.seconds
        return False

    def tick(self, ctx, step: Timer, inst):
        """Auto-advance at zero, but never while the radio is keyed: at zero it waits (`advance_paused`) until the
        radio is quiet, so a key-up in progress belongs to this step and is not cut off."""
        end = inst.get("timer_end")
        if not step.auto_advance or inst.get("advance_held") or end is None or ctx.now() < end:
            return None
        if ctx.keyed():
            if inst.get("advance_paused"):
                return None
            inst["advance_paused"] = True
            return CHANGED
        return ADVANCE

    def command(self, ctx, step: Timer, inst, verb, body):
        if verb == "hold":
            hold(step, inst)
            return False
        if verb == "start-timer":
            if inst.get("timer_end") is not None:
                raise StepError("The timer is already running")
            inst["timer_end"] = ctx.now() + step.seconds
            return False
        if verb == "next":
            end = inst.get("timer_end")
            if end is None:
                raise StepError("Start the timer first")
            if ctx.now() < end:
                raise StepError("Wait for the timer to finish")
            return True
        return super().command(ctx, step, inst, verb, body)


def hold(step, inst: dict) -> None:
    """The owner's Hold: this attempt no longer moves on by itself. Next, Skip and Redo work as before."""
    if not getattr(step, "auto_advance", False):
        raise StepError("This step does not move on by itself")
    if inst.get("advance_held"):
        raise StepError("This step is already held")
    inst["advance_held"] = "owner"
    inst.pop("advance_at", None)
    inst.pop("advance_left", None)
    inst.pop("advance_paused", None)


class InputHandler(Handler):
    block = "input"

    def view(self, step: Input, inst):
        return {"fields": [field.model_dump(exclude_none=True) for field in step.fields], "bind": step.bind}

    def command(self, ctx, step: Input, inst, verb, body):
        if verb != "input":
            return super().command(ctx, step, inst, verb, body)
        values = clean_values(step, body.get("values"))
        self._check_screens(ctx, step, inst, body)
        keyup_t = None
        if step.bind == "latest-keyup":
            # The page's "Change key-up" picker names another key-up of this run; without it, the latest one.
            if body.get("keyup_t") is not None:
                keyup_t = _number(body.get("keyup_t"))
                if keyup_t is None or keyup_t < 0:
                    raise StepError("Pick the key-up this belongs to", 400, {"keyup_t": "Pick a key-up"})
            else:
                keyup_t = ctx.latest_keyup_t()
            if keyup_t is None:
                raise StepError("No key-up has been heard yet. Key up first, then send this.", 400)
        elif step.bind == "pick":
            keyup_t = _number(body.get("keyup_t"))
            if keyup_t is None or keyup_t < 0:
                raise StepError("Pick the key-up this belongs to", 400, {"keyup_t": "Pick a key-up"})
        ctx.record_input(inst["uid"], step, values, keyup_t)
        return True

    @staticmethod
    def _check_screens(ctx, step: Input, inst, body: dict) -> None:
        """A log made from photos was checked against the screens the page saw: refuse one that is out of date."""
        seen = body.get("shots") if isinstance(body.get("shots"), dict) else {}
        for item in step.fields:
            if item.type != "screen-log":
                continue
            current = ctx.screen_rev(inst["uid"], item.name)
            asked = seen.get(item.name)
            given = asked.get("rev") if isinstance(asked, dict) else None
            if current is not None and current > (given if type(given) is int else 0):
                raise StepError("A new screen arrived; check it, then submit")


class SetTagsHandler(Handler):
    block = "set-tags"

    def view(self, step: SetTags, inst):
        return {"choose": step.choose, "tags": step.tags, "silent": step.silent}

    def activate(self, ctx, step: SetTags, inst):
        if step.silent and step.tags:
            ctx.apply_tags(dict(step.tags), inst["uid"])
            return True
        return False

    def command(self, ctx, step: SetTags, inst, verb, body):
        if verb == "next" and step.tags:
            ctx.apply_tags(dict(step.tags), inst["uid"])
            return True
        if verb == "choose" and step.choose:
            ctx.apply_tags(clean_choice(step, body), inst["uid"])
            return True
        return super().command(ctx, step, inst, verb, body)


class AnalyseHandler(Handler):
    block = "analyse"

    def activate(self, ctx, step: Analyse, inst):
        ctx.run_analysis(step)
        return True


class CommandHandler(Handler):
    """A check or an action: the project's own command, named by the step and run by the action lane.

    The step's `action` record (`inst["action"]`) says where it is: `waiting` (Go starts it), `blocked` (a secret's
    environment variable is missing), `running`, then `ok`, `failed`, `timeout`, `stopped` or `error`.
    """

    def view(self, step: Check | ActionStep, inst):
        return {
            "action": deepcopy(inst.get("action")),
            "cue_text": getattr(step, "cue_text", None),
            "confirm": getattr(step, "confirm", None),
        }

    def activate(self, ctx, step, inst):
        ctx.prepare_action(step, inst)
        if inst["status"] == "active":
            ctx.start_when_ready(step, inst)
        return False

    def command(self, ctx, step, inst, verb, body):
        rec = inst.get("action") or {}
        if verb == "go":
            if rec.get("status") != "waiting":
                raise StepError("This step is not waiting to start")
            ctx.run_action(step, inst)
            return False
        if verb == "stop":
            ctx.stop_action(inst)
            return False
        if verb == "override" and step.block == "check":
            if inst["status"] not in ("failed", "timeout"):
                raise StepError("Only a check that did not pass can be overridden")
            note = " ".join(str(body.get("note") or "").split())
            if not note:
                raise StepError("Say why you are letting this check pass", 400, {"note": "A reason is needed"})
            if len(note) > 200:
                raise StepError("Keep the reason to 200 characters", 400, {"note": "Too long"})
            ctx.record_override(inst, note)
            return True
        return super().command(ctx, step, inst, verb, body)


REGISTRY: dict[str, Handler] = {
    handler.block: handler
    for handler in (PromptHandler(), TimerHandler(), InputHandler(), SetTagsHandler(), AnalyseHandler())
}
for _block in ("check", "action"):
    REGISTRY[_block] = CommandHandler()
VERBS = ("next", "skip", "redo", "start-timer", "hold", "input", "choose", "go", "override", "stop")
