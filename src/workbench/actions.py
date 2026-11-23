"""A project's allow-listed commands: filling in an action's argv safely, and the secrets it may be given.

The browser never sends a command. A timeline step names an action by id; the action lives in the project's
`actions` map (in the run's snapshot), and `resolve` turns its argv into the exact list that will run. The rules:

- A placeholder is filled **inside one argument only**: it never splits an argument into two or joins two into one.
- `{run_dir}`, `{run_id}`, `{project_dir}`, `{step}`, `{capture}`, `{firmware}` and every declared tag name are known.
  A tag value must be one of the tag's declared values or look like `[A-Za-z0-9._-]{1,64}`.
- `cwd` may use `~` and the same placeholders; `argv[0]` may start with `~` or be relative to `cwd`.
- Secrets are environment variable **names**. Their values are read from the server's environment, never from a
  project, and are blanked (`***`) out of every line of output.

Nothing here starts a process; `workbench.server.action_lane` does, with `shell=False`. See
docs/features/actions/README.md.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
import shutil
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from workbench.project.schema import Action

PLACEHOLDER = re.compile(r"\{\{|\}\}|\{([a-z][a-z0-9_]*)\}")
SAFE_VALUE = re.compile(r"[A-Za-z0-9._-]{1,64}")
BASE_ENV = ("PATH", "HOME", "LANG")
CHECK_TIMEOUT_S = 60
ACTION_TIMEOUT_S = 600
MASK = "***"


class TemplateError(ValueError):
    """An action that cannot be resolved. The message is in plain words and names what is wrong."""


@dataclass(frozen=True)
class ResolveContext:
    """What the placeholders stand for in one run."""

    run_dir: Path
    run_id: str
    project_dir: Path
    step: str
    firmware: str = ""
    tags: Mapping[str, object] = field(default_factory=dict)
    declared: Mapping[str, list] = field(default_factory=dict)  # tag name -> its declared values (None for a pattern)
    env: Mapping[str, str] = field(default_factory=dict)  # the server's environment, read once at start


@dataclass(frozen=True)
class Resolved:
    argv: list[str]
    parts: list[list[tuple[str, bool]]]  # per argument: (text, substituted) pieces, for the card to highlight
    shell: bool  # the command is a shell given a command string (`bash -c ...`): allowed, but the card says so
    cwd: Path
    env_names: list[str]
    missing_env: list[str]


def _known(ctx: ResolveContext) -> dict[str, str]:
    return {
        "run_dir": str(ctx.run_dir),
        "run_id": ctx.run_id,
        "project_dir": str(ctx.project_dir),
        "step": ctx.step,
        "capture": str(ctx.run_dir / "iq.u8"),
    }


def _tag_text(name: str, value: object, ctx: ResolveContext) -> str:
    text = str(value)
    declared = ctx.declared.get(name)
    if declared and any(type(item) is type(value) and item == value for item in declared):
        return text
    # An undeclared value must look like a plain word, and not like an option or a path step.
    if SAFE_VALUE.fullmatch(text) and not text.startswith("-") and ".." not in text and text not in (".", ""):
        return text
    raise TemplateError(
        f"The value {text!r} of tag {name!r} cannot go in a command: use letters, digits, dot, dash or underscore, "
        "not starting with a dash and without '..'"
    )


def fill_argument(text: str, ctx: ResolveContext) -> list[tuple[str, bool]]:
    """One argument with its placeholders filled, as (text, substituted) pieces. `{{` and `}}` are literal braces."""
    known = _known(ctx)
    pieces: list[tuple[str, bool]] = []
    last = 0
    for match in PLACEHOLDER.finditer(text):
        if match.start() > last:
            pieces.append((text[last : match.start()], False))
        last = match.end()
        token = match.group(0)
        name = match.group(1)
        if name is None:
            pieces.append(("{" if token == "{{" else "}", False))
        elif name in known:
            pieces.append((known[name], True))
        elif name == "firmware":
            if not ctx.firmware:
                raise TemplateError("{firmware} needs the project to say which firmware it expects")
            pieces.append((ctx.firmware, True))
        elif name in ctx.tags:
            pieces.append((_tag_text(name, ctx.tags[name], ctx), True))
        elif name in ctx.declared:
            raise TemplateError(f"{{{name}}} has no value yet: set the tag before this step")
        else:
            raise TemplateError(f"Unknown placeholder {{{name}}}")
    if last < len(text):
        pieces.append((text[last:], False))
    # Adjacent pieces of the same kind read as one.
    merged: list[tuple[str, bool]] = []
    for piece, substituted in pieces:
        if merged and merged[-1][1] == substituted:
            merged[-1] = (merged[-1][0] + piece, substituted)
        else:
            merged.append((piece, substituted))
    return merged


def _join(pieces: list[tuple[str, bool]]) -> str:
    return "".join(text for text, _ in pieces)


def resolve(action: Action, ctx: ResolveContext) -> Resolved:
    """The argv, working directory and environment names an action will use. Raises `TemplateError`."""
    cwd_text = os.path.expanduser(_join(fill_argument(action.cwd, ctx))) if action.cwd is not None else ""
    if "\0" in cwd_text:
        raise TemplateError("A command cannot contain a NUL character")
    if cwd_text:
        cwd = Path(cwd_text) if os.path.isabs(cwd_text) else ctx.project_dir / cwd_text
    else:
        cwd = ctx.project_dir
    cwd = Path(os.path.abspath(cwd))
    if not cwd.is_dir():
        raise TemplateError(f"The working folder {str(cwd)!r} does not exist")

    parts = [fill_argument(item, ctx) for item in action.argv]
    argv = [_join(item) for item in parts]
    if "\0" in str(cwd) or any("\0" in item for item in argv):
        raise TemplateError("A command cannot contain a NUL character")
    first = os.path.expanduser(argv[0])
    if "/" in first:
        path = Path(first) if os.path.isabs(first) else cwd / first
        first = os.path.abspath(path)
        if not (os.path.isfile(first) and os.access(first, os.X_OK)):
            raise TemplateError(f"{argv[0]!r} is not an executable file (looked for {first})")
        parts[0] = [(first, False)]
    elif not first:
        raise TemplateError("The command to run is empty")
    elif shutil.which(first, path=ctx.env.get("PATH") or os.defpath) is None:
        raise TemplateError(f"{first!r} is not on PATH")
    argv[0] = first
    names = list(dict.fromkeys(action.env))
    from workbench.project.validate import runs_command_string

    return Resolved(
        argv, parts, runs_command_string(argv), cwd, names, [name for name in names if not ctx.env.get(name)]
    )


def child_env(names: Iterable[str], env: Mapping[str, str]) -> dict[str, str]:
    """A minimal base (PATH, HOME, LANG) plus the named variables: nothing else of the server's environment."""
    found = {name: env[name] for name in BASE_ENV if env.get(name)}
    found.setdefault("PATH", os.defpath)
    found["PYTHONUNBUFFERED"] = "1"  # so a Python command's output arrives line by line, not in one block at the end
    for name in names:
        if env.get(name):
            found[name] = env[name]
    return found


def secrets_of(names: Iterable[str], env: Mapping[str, str]) -> list[str]:
    """The values to hide from output: those of the named variables that are set, longest first."""
    return sorted({env[name] for name in names if env.get(name)}, key=len, reverse=True)


def _variants(secret: str) -> set[str]:
    """What to hide for one secret: the value, each worthwhile line of a multi-line value, and its base64 and hex forms."""
    found: set[str] = set()
    parts = [line.strip() for line in secret.splitlines()] if "\n" in secret else []
    for item in [secret, *parts]:
        if len(item) < 2 or "\n" in item:
            continue
        found.add(item)
        raw = item.encode("utf-8", errors="replace")
        found.add(binascii.hexlify(raw).decode())
        found.add(binascii.hexlify(raw).decode().upper())
        for encoded in (base64.b64encode(raw), base64.urlsafe_b64encode(raw)):
            text = encoded.decode()
            found.update((text, text.rstrip("=")))
    found.discard("")
    return found


def redact(line: str, secrets: Iterable[str]) -> str:
    """One line with every secret value (and its base64 and hex forms) replaced by `***`, longest first."""
    for variant in sorted({v for secret in secrets for v in _variants(secret)}, key=len, reverse=True):
        line = line.replace(variant, MASK)
    return line


class Redactor:
    """Redacts a stream of lines. A secret the command prints across two lines (a newline in the middle) is caught too:
    a line that ends like the start of a secret waits for the next line (or `flush`) before it goes out."""

    def __init__(self, secrets: Iterable[str], *, clock=None):
        import time

        self._variants = sorted({v for secret in secrets for v in _variants(secret)}, key=len, reverse=True)
        self._held: str | None = None
        self._since = 0.0
        self._clock = clock or time.monotonic

    def _starts(self, line: str) -> bool:
        return any(
            len(variant) > 3 and any(line.endswith(variant[:k]) for k in range(3, len(variant)))
            for variant in self._variants
        )

    def feed(self, line: str) -> list[str]:
        """The lines now safe to show, in order (none, one or two)."""
        out: list[str] = []
        if self._held is not None:
            held, self._held = self._held, None
            for variant in self._variants:
                for k in range(1, len(variant)):
                    if held.endswith(variant[:k]) and line.startswith(variant[k:]):
                        held = held[:-k] + MASK
                        line = line[len(variant) - k :]
                        break
                else:
                    continue
                break
            out.append(self._mask(held))
        line = self._mask(line)
        if self._starts(line):
            self._held, self._since = line, self._clock()
        else:
            out.append(line)
        return out

    def _mask(self, line: str) -> str:
        for variant in self._variants:
            line = line.replace(variant, MASK)
        return line

    def flush(self, *, older_than: float = 0.0) -> list[str]:
        """The held line, once it has waited `older_than` seconds (0 means now)."""
        if self._held is None or self._clock() - self._since < older_than:
            return []
        held, self._held = self._held, None
        return [held]


def default_timeout(action: Action) -> float:
    if action.timeout_s is not None:
        return float(action.timeout_s)
    return float(CHECK_TIMEOUT_S if action.kind == "check" else ACTION_TIMEOUT_S)
