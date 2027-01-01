"""`validate_project`: every problem in a project folder, each with where it is, what is wrong and how to fix it.

Schema and shape problems come from the pydantic models (via `read_project`); this module adds the cross-checks the
models cannot make: ids that must exist, tag values that must be declared, sidecars, decode profiles, placeholders,
executables. A problem is an *error* when the project cannot work as written, a *warning* when it works but probably
is not what the author meant.
"""

from __future__ import annotations

import ast
import fnmatch
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from packaging.specifiers import InvalidSpecifier, SpecifierSet

from workbench.analysis import analog_options, detector_options, digital_options, mesh_packets
from workbench.analysis.builtins import DIGITAL_MODES, MESH_MODES, MODES, TEXT_MODES, legacy_fsk4_mode, lora
from workbench.analysis.plugins import NAME as ANALYSER_NAME
from workbench.analysis.plugins import PluginError, _literals, resolve_reference
from workbench.config import FREQUENCY_RANGE, HF_UPPER_HZ
from workbench.profiles import ProfileError, load_profile, resolve_profile
from workbench.project import expr
from workbench.project.loader import MANIFEST, Problem, Project, compatibility, read_project
from workbench.project.schema import (
    BUILTIN_ANALYSERS,
    BUILTIN_COLUMNS,
    PLACEHOLDERS,
    ActionStep,
    Analyse,
    Check,
    Input,
    Manifest,
    Prompt,
    SetTags,
    TagDef,
    Timeline,
)
from workbench.screen_presets import PresetError, preset_problems, preset_warnings, resolve_preset
from workbench.store.paths import PathError, inside

RATE_RANGES = ((225_001, 300_000), (900_001, 3_200_000))
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish"}


def runs_command_string(argv: list[str]) -> bool:
    """Whether argv is a shell given a command string: `bash -c`, `sh -ec`, `env bash -lc` ..."""
    words = list(argv)
    if Path(words[0]).name == "env":
        words = words[1:]
        while words and (words[0].startswith("-") or "=" in words[0]):
            words = words[1:]
    if not words or Path(words[0]).name not in SHELLS:
        return False
    return any(len(word) > 1 and word[0] == "-" and word[1] != "-" and "c" in word[1:] for word in words[1:])


GAIN_ZERO = "gain 0 is automatic gain, not 0 dB; the profiling captures clipped 21–27 % of samples this way"
_BRACES = re.compile(r"\{([^{}]*)\}")


@dataclass
class Report:
    errors: list[Problem] = field(default_factory=list)
    warnings: list[Problem] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "errors": [item.as_dict() for item in self.errors],
            "warnings": [item.as_dict() for item in self.warnings],
        }


def _number_text(value) -> str:
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


def _declared(definition: TagDef, value) -> bool:
    if definition.values is not None:
        return any(_number_text(item) == _number_text(value) for item in definition.values)
    return re.fullmatch(definition.pattern or "", _number_text(value)) is not None


def unknown_placeholders(text: str, allowed: set[str]) -> list[str]:
    """Names inside `{...}` that are not in `allowed`. `{{` and `}}` write a literal brace."""
    plain = text.replace("{{", "").replace("}}", "")
    return [name for name in _BRACES.findall(plain) if name not in allowed]


class _Checker:
    def __init__(self, project: Project, data_dir: Path | None, version: str | None):
        self.project = project
        self.manifest: Manifest = project.manifest
        self.data_dir = data_dir
        self.version = version
        self.report = Report()
        self.allowed = set(PLACEHOLDERS) | set(self.manifest.tags)
        self.analyser_names = set(BUILTIN_ANALYSERS) | {item.name for item in project.analysers}

    def error(self, where: str, message: str, fix: str) -> None:
        self.report.errors.append(Problem(where, message, fix))

    def warn(self, where: str, message: str, fix: str) -> None:
        self.report.warnings.append(Problem(where, message, fix))

    # -- helpers --

    def duplicates(self, where: str, label: str, ids: list[str], key: str = "id") -> None:
        singular = {
            "frequencies": "frequency",
            "markers": "marker",
            "tests": "test",
            "steps": "step",
            "columns": "column",
        }
        seen = set()
        for item in ids:
            if item in seen:
                self.error(
                    where,
                    f"Two {label} share the {key} {item!r}",
                    f"Give each {singular.get(label, label)} its own {key}",
                )
            seen.add(item)

    def tag_value(self, where: str, name: str, value) -> None:
        definition = self.manifest.tags.get(name)
        if definition is None:
            self.error(
                where,
                f"Tag {name!r} is not declared",
                f"Add {name!r} under `tags` in {MANIFEST}, or use a declared tag",
            )
        elif not _declared(definition, value):
            shown = definition.values if definition.values is not None else f"pattern {definition.pattern}"
            self.error(
                where,
                f"{value!r} is not a declared value of tag {name!r}",
                f"Add it to the tag's values ({shown}), or use one of those",
            )

    def placeholders(self, where: str, text: str | None) -> None:
        for name in unknown_placeholders(text or "", self.allowed):
            self.error(
                where,
                f"Unknown placeholder {{{name}}}",
                f"Use one of {', '.join('{' + item + '}' for item in sorted(self.allowed))}, or write {{{{ for a literal brace",
            )

    def leaves_folder(self, relative: str) -> bool:
        try:
            inside(self.project.dir, Path(relative))
        except PathError:
            return True
        return False

    # -- manifest --

    def run(self) -> Report:
        self.compatibility()
        self.frequencies()
        self.dongle()
        self.tags()
        self.markers()
        self.profiles()
        self.analysers()
        self.tests()
        self.results_table()
        self.actions()
        self.screens()
        for key, timeline in self.project.timelines.items():
            self.timeline(key, timeline)
        return self.report

    def compatibility(self) -> None:
        try:
            SpecifierSet(self.manifest.workbench)
        except InvalidSpecifier:
            self.error(
                f"{MANIFEST}: workbench",
                f"{self.manifest.workbench!r} is not a version range",
                'Write a range such as ">=1.0,<2"',
            )
            return
        reason = compatibility(self.manifest, self.version)
        if reason:
            self.warn(
                f"{MANIFEST}: workbench",
                f"{reason}; the project opens read-only",
                "Update the range, or use a matching workbench",
            )

    def frequencies(self) -> None:
        self.duplicates(f"{MANIFEST}: frequencies", "frequencies", [item.id for item in self.manifest.frequencies])
        low, high = FREQUENCY_RANGE
        for index, item in enumerate(self.manifest.frequencies):
            if not low <= item.hz <= high:
                self.error(
                    f"{MANIFEST}: frequencies[{index}].hz",
                    f"{item.hz:g} Hz is outside what the dongle can tune; enter a frequency between 500 kHz and 1.7 GHz",
                    "Give the frequency in hertz, for example 433400000",
                )
            elif item.hz < HF_UPPER_HZ:
                self.warn(
                    f"{MANIFEST}: frequencies[{index}].hz",
                    "HF below 24 MHz needs a dongle with a built-in upconverter; other dongles record noise",
                    "Use an HF-capable dongle with a built-in upconverter",
                )

    def dongle(self) -> None:
        dongle = self.manifest.dongle
        if dongle is None:
            return
        where = f"{MANIFEST}: dongle"
        gain = dongle.gain_db
        if gain == "auto":
            self.warn(
                f"{where}.gain_db",
                "Gain is automatic: the tuner's AGC can clip a strong signal (profiling captures clipped 21-27 % this way)",
                "Watch the clipped share on the recorder panel; give a manual gain in dB if it clips",
            )
        else:
            if gain == 0:
                self.warn(f"{where}.gain_db", GAIN_ZERO, 'Write "auto" for automatic gain, or a manual gain above 0 dB')
            elif not 0 < gain <= 50:
                self.error(
                    f"{where}.gain_db", f"Gain {gain} dB is outside 0 to 50", 'Use "auto" or a gain from 0 to 50 dB'
                )
        if dongle.ppm is not None and not -200 <= dongle.ppm <= 200:
            self.error(
                f"{where}.ppm", f"{dongle.ppm} ppm is outside -200 to 200", "Use the dongle's measured error in ppm"
            )
        rate = dongle.sample_rate
        if rate is not None and not any(low <= rate <= high for low, high in RATE_RANGES):
            self.error(
                f"{where}.sample_rate",
                f"{rate} S/s is not a rate the dongle accepts",
                "Use 225001 to 300000 or 900001 to 3200000 (240000 is the default)",
            )

    def tags(self) -> None:
        for name, definition in self.manifest.tags.items():
            where = f"{MANIFEST}: tags.{name}"
            if name in PLACEHOLDERS:
                self.error(
                    where, f"{name!r} is a placeholder name", "Rename the tag so it does not hide the placeholder"
                )
            if name == "bandwidth":
                values = definition.values
                if values is None or any(isinstance(item, str) for item in values):
                    self.error(
                        where,
                        "`bandwidth` is reserved and takes numeric Hz values only",
                        'Write `"bandwidth": {"values": [12500, 25000]}` with plain numbers, no pattern or text',
                    )

    def markers(self) -> None:
        self.duplicates(f"{MANIFEST}: markers", "markers", [item.key for item in self.manifest.markers], "key")
        for index, marker in enumerate(self.manifest.markers):
            for name, value in (marker.tags or {}).items():
                self.tag_value(f"{MANIFEST}: markers[{index}].tags.{name}", name, value)

    def profiles(self) -> None:
        for index, ref in enumerate(self.manifest.decode_profiles):
            try:
                resolve_profile(ref, self.project.dir, self.data_dir)
            except ProfileError as error:
                self.error(
                    f"{MANIFEST}: decode_profiles[{index}]",
                    str(error),
                    f"Add decode-profiles/{ref}.json to the project, or name a shared or built-in profile",
                )
        for relative in self.project.decode_profile_files:
            try:
                load_profile(self.project.dir / relative)
            except ProfileError as error:
                self.error(relative, str(error), "Fix the profile (see docs/reference/decode-profile.md)")

    def screens(self) -> None:
        for name, preset in self.manifest.screens.items():
            for problem in preset_problems(preset):
                self.error(
                    f"{MANIFEST}: screens.{name}", problem, "Fix the numbers (see docs/reference/screen-presets.md)"
                )
            for problem in preset_warnings(preset):
                self.warn(
                    f"{MANIFEST}: screens.{name}.sample",
                    problem,
                    "Shorten the sample row, or raise max_chars if the radio really fits more",
                )

    def analyser_code(self, relative: str) -> None:
        """What can be checked about an analyser without importing it: it parses, defines `analyse`, and its `SCOPE`
        and `NEEDS` are the allowed literals."""
        try:
            path = inside(self.project.dir, Path(relative))
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (PathError, OSError, ValueError, SyntaxError, RecursionError, MemoryError) as error:
            if not isinstance(error, PathError):
                detail = f"line {error.lineno}: {error.msg}" if isinstance(error, SyntaxError) else str(error)
                self.error(relative, f"The analyser cannot be read as Python ({detail})", "Fix the file")
            return
        has_version = any(
            isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "VERSION" for t in node.targets)
            for node in tree.body
        )
        # A file with no VERSION is already reported above; only one that claims to be an analyser needs `analyse`.
        if has_version and not any(isinstance(node, ast.FunctionDef) and node.name == "analyse" for node in tree.body):
            self.error(
                relative, "The analyser has no analyse(keyup, ctx) function", "Define `def analyse(keyup, ctx):`"
            )
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                if not isinstance(target, ast.Name) or target.id not in ("SCOPE", "NEEDS"):
                    continue
                try:
                    value = ast.literal_eval(node.value)
                except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
                    value = object()
                if target.id == "SCOPE" and value not in ("keyup", "capture"):
                    self.error(relative, 'SCOPE must be the text "keyup" or "capture"', 'Write `SCOPE = "keyup"`')
                if target.id == "NEEDS" and not (
                    isinstance(value, list | tuple) and all(item in ("iq", "audio") for item in value)
                ):
                    self.error(relative, 'NEEDS must be a list of "iq" and/or "audio"', 'Write `NEEDS = ["audio"]`')

    def references(self, name: str, where: str, settings) -> None:
        """`analysers.<name>.references`: each names a plain file inside the project folder (a symbolic link, a path
        out of the folder, a missing file or one over 64 MB is an error), and only a custom analyser may have them."""
        if not settings.references:
            return
        if name in BUILTIN_ANALYSERS:
            self.error(
                f"{where}.references",
                "Built-in analysers take no reference files",
                "Move the references to a custom analyser, or remove them",
            )
            return
        for ref, relative in settings.references.items():
            try:
                resolve_reference(self.project.dir, relative)
            except PluginError as error:
                self.error(
                    f"{where}.references.{ref}",
                    str(error),
                    "Name a plain file inside the project folder, relative to it (for example data/lab-table.json)",
                )

    def analysers(self) -> None:
        for item in self.project.analysers:
            for relative in (item.file, item.sidecar):
                if relative is not None and self.leaves_folder(relative):
                    self.error(
                        relative,
                        "This is a symbolic link, or sits behind one, and the workbench will not follow it",
                        "Copy the real file into the project folder",
                    )
            if item.sidecar is None:
                self.error(
                    item.file,
                    "The analyser has no sidecar description",
                    f"Write {Path(item.file).with_suffix('.md').as_posix()} saying what it measures and what it returns",
                )
            if item.version is None:
                self.warn(item.file, "The analyser has no VERSION", 'Add a module-level `VERSION = "1.0.0"`')
            if item.name in BUILTIN_ANALYSERS or not ANALYSER_NAME.fullmatch(item.name):
                self.error(
                    item.file,
                    f"{item.name!r} is a built-in analyser name or not a usable one",
                    "Rename the file: lowercase letters, digits and _, starting with a letter, and not a built-in name",
                )
            self.analyser_code(item.file)
        for name, settings in self.manifest.analysers.items():
            where = f"{MANIFEST}: analysers.{name}"
            if name not in self.analyser_names:
                self.error(
                    where,
                    f"{name!r} is neither a built-in nor a file in analysers/",
                    f"Add analysers/{name}.py and analysers/{name}.md, or remove the entry",
                )
            elif name in MODES and "enabled" in settings.model_fields_set:
                self.warn(
                    where,
                    "The legacy `enabled` field is ignored for this mode",
                    "Remove `enabled`. Set `mode` to `off`, `detect` or `expect` if needed.",
                )
            elif name in BUILTIN_ANALYSERS and not settings.enabled:
                self.warn(
                    where,
                    "Built-in analysers always run; `enabled: false` is ignored",
                    "Remove `enabled`, or switch off a custom analyser instead",
                )
            self.references(name, where, settings)
            if name == "levels":
                for key, value in settings.options.items():
                    if key not in ("silent_rms_hz", "bandwidth_hz"):
                        self.error(
                            f"{where}.options.{key}",
                            f"`levels` has no option {key!r}",
                            "Use `silent_rms_hz` or `bandwidth_hz`",
                        )
                    elif isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
                        self.error(
                            f"{where}.options.{key}",
                            f"{key} must be a positive number",
                            "Give a number of hertz above 0",
                        )
            if name == "fm":
                for key, value in settings.options.items():
                    if key == "channel":
                        if value not in ("12.5k", "25k"):
                            self.error(
                                f"{where}.options.{key}",
                                f"channel {value!r} is not one fm knows",
                                "Use `12.5k` or `25k`",
                            )
                    elif key == "ctcss_hz":
                        if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
                            self.error(
                                f"{where}.options.{key}",
                                "ctcss_hz must be a positive number",
                                "Give the tone in hertz, such as 88.5",
                            )
                    else:
                        self.error(
                            f"{where}.options.{key}",
                            f"`fm` has no option {key!r}",
                            "Use `channel` or `ctcss_hz`",
                        )
            if name == "lora":
                choices = {option["name"]: option["choices"] for option in lora.OPTIONS}
                for key, value in settings.options.items():
                    option_path = f"{where}.options.{key}"
                    if key not in choices:
                        self.error(option_path, f"`lora` has no option {key!r}", "Use `sf` or `bw_hz`")
                    elif value != "auto" and (type(value) is not int or value not in choices[key]):
                        allowed = ", ".join(str(choice) for choice in choices[key])
                        self.error(option_path, f"LoRa {key} has an unsupported value", f"Use one of {allowed}")
            if name == "dtmf":
                for key in settings.options:
                    self.error(f"{where}.options.{key}", f"`dtmf` has no option {key!r}", "Remove this option")
            if name in TEXT_MODES:
                for key, value in settings.options.items():
                    if key != "rates":
                        self.error(f"{where}.options.{key}", f"`{name}` has no option {key!r}", "Use `rates`")
                    elif (
                        not isinstance(value, list)
                        or not value
                        or any(type(x) not in (int, float) or not 150 <= x <= 4800 for x in value)
                    ):
                        self.error(
                            f"{where}.options.rates",
                            "TEXT rates must be a non-empty list from 150 to 4800",
                            "Use rates such as 450 and 1200",
                        )
            if name in MESH_MODES:
                for key, value in settings.options.items():
                    option_path = f"{where}.options.{key}"
                    if key == "hashtags" and name == "meshcore":
                        if not isinstance(value, list) or any(
                            not isinstance(x, str) or len(x) < 2 or not x.startswith("#") for x in value
                        ):
                            self.error(
                                option_path,
                                "Hashtags must be a list of names starting with #",
                                "Use names such as #scotland",
                            )
                    elif key != "decrypt":
                        self.error(
                            option_path, f"`{name}` has no option {key!r}", "Use `decrypt` or MeshCore `hashtags`"
                        )
                    elif value not in mesh_packets.DECRYPT_CHOICES:
                        self.error(option_path, "Unsupported decrypt setting", "Use `public` or `off`")
            if name in analog_options.VALIDATORS or name == "detector":
                validators = detector_options.VALIDATORS if name == "detector" else analog_options.VALIDATORS[name]
                for key, value in settings.options.items():
                    option_path = f"{where}.options.{key}"
                    validate = validators.get(key)
                    if validate is None:
                        self.error(option_path, f"`{name}` has no option {key!r}", "Remove this option")
                    else:
                        try:
                            validate(value)
                        except ValueError as error:
                            self.error(option_path, str(error), "Use a supported value or remove the option")
            if name in DIGITAL_MODES:
                key = digital_options.LIMIT
                self.digital_limit(
                    f"{where}.options.{key}",
                    settings.options.get(key, digital_options.DEFAULT_MAX_ANALYSED_S),
                    settings.timeout_s,
                )
            if name == "fsk4" or name in DIGITAL_MODES:
                for key, value in settings.options.items():
                    if name in DIGITAL_MODES and key == digital_options.LIMIT:
                        continue
                    if name == "fsk4" and key == "protocol":
                        mode = legacy_fsk4_mode(value)
                        if mode:
                            fix = f'Remove this option. To force a measurement, set `analysers.{mode}` to {{"mode": "expect"}}'
                        elif value == "auto":
                            fix = "Remove this option. The built-in mode analysers gate automatically"
                        else:
                            fix = "Remove this option. Available mode analysers include `dmr`, `m17`, `nxdn`, `dpmr`, `ysf` and `p25`"
                        self.warn(f"{where}.options.{key}", f"The fsk4 protocol option {value!r} is obsolete", fix)
                    else:
                        self.error(
                            f"{where}.options.{key}",
                            f"`{name}` has no option {key!r}",
                            "Remove this option",
                        )

    def digital_limit(self, where: str, value: object, timeout: float | None) -> None:
        try:
            limit = digital_options.validate_limit(value)
        except ValueError as error:
            self.error(where, str(error), f"Give a number {digital_options.DURATION_RANGE}, or remove the option")
            return
        if timeout is not None and limit >= timeout:
            self.warn(
                where,
                f"max_analysed_s is {limit:g} s and timeout_s is {timeout:g} s. "
                "This built-in analyser has no per-analyser timeout.",
                "Set timeout_s higher than max_analysed_s, or lower max_analysed_s.",
            )

    def applies(self, where: str, applies) -> None:
        if applies is None:
            return
        for name, value in (applies.tags or {}).items():
            self.tag_value(f"{where}.applies.tags.{name}", name, value)
        labels = {marker.label for marker in self.manifest.markers}
        for label in applies.markers or []:
            if label not in labels:
                self.error(
                    f"{where}.applies.markers",
                    f"No marker is labelled {label!r}",
                    "Use the label of a marker under `markers`",
                )
        ids = [step.id for timeline in self.project.timelines.values() for step in timeline.steps]
        for pattern in applies.steps or []:
            if not fnmatch.filter(ids, pattern):
                self.warn(
                    f"{where}.applies.steps",
                    f"No timeline step matches {pattern!r}",
                    "Use a step id or a glob such as `send-*`",
                )

    def tests(self) -> None:
        self.duplicates(f"{MANIFEST}: tests", "tests", [item.id for item in self.manifest.tests])
        for index, test in enumerate(self.manifest.tests):
            where = f"{MANIFEST}: tests[{index}]"
            self.applies(where, test.applies)
            if test.kind == "threshold":
                if test.applies is not None and test.applies.scope == "run":
                    self.run_scope_reads(where, test)
                self.expression(f"{where}.pass", test.pass_)
                if test.warn:
                    self.expression(f"{where}.warn", test.warn)
                continue
            try:
                path = inside(self.project.dir, Path(test.file))
            except PathError:
                self.error(
                    f"{where}.file",
                    f"{test.file} is outside the project folder",
                    "Keep test files inside the project folder",
                )
                continue
            if not path.is_file():
                self.error(f"{where}.file", f"{test.file} does not exist", f"Write {test.file}, or remove the test")
            if self.leaves_folder(str(path.relative_to(self.project.dir))):
                self.error(
                    f"{where}.file", f"{test.file} is a symbolic link, which is not followed", "Copy the real file in"
                )
            if not path.with_suffix(".md").is_file():
                self.error(
                    f"{where}.file",
                    f"{Path(test.file).with_suffix('.md').as_posix()} is missing",
                    "Write the sidecar describing what the test checks and why",
                )
            if path.is_file() and not self.leaves_folder(str(path.relative_to(self.project.dir))):
                self.python_test(where, path)

    def run_scope_reads(self, where: str, test) -> None:
        """A run-scope threshold test reads run-level values: the run's typed input (`input.*`) and the values of the
        results actions. A name that is an analyser's has a value per key-up and none for the run, so it never judges."""
        results = {action.results.name for action in self.manifest.actions.values() if action.results}
        reads: list[str] = []
        for text in (test.pass_, test.warn):
            if not text:
                continue
            try:
                tree = expr.parse(text)
            except expr.ExprError:
                continue  # reported by `expression`
            reads += [ref.split(".")[0] for ref in expr.refs(tree)]
        stuck = sorted({name for name in reads if name != "input" and name not in results})
        if stuck:
            self.warn(
                f"{where}.applies.scope",
                f"The run-scope threshold test {test.id!r} reads {', '.join(stuck)}, which has no run-level value, "
                "so it can only come out unrated",
                "A run-scope threshold reads input.* and the values of a results action; for anything else drop "
                'applies.scope to judge every key-up, or write a Python test with SCOPE = "run"',
            )

    def input_fields(self) -> set[str]:
        return {
            field.name
            for timeline in self.project.timelines.values()
            for step in timeline.steps
            if getattr(step, "block", None) == "input"
            for field in step.fields
        }

    def result_names(self) -> set[str]:
        """Names a test may read: the analysers (built-in and the project's own) and the results actions' `name`."""
        found = set(self.analyser_names)
        found.update(action.results.name for action in self.manifest.actions.values() if action.results)
        return found

    def expression(self, where: str, text: str) -> None:
        """Parse a threshold expression (a syntax error shows the expression with a caret) and check what it reads."""
        try:
            tree = expr.parse(text)
        except expr.ExprError as error:
            self.error(where, f"{error}\n{error.caret()}", "Fix the expression")
            return
        names = self.result_names()
        declared_inputs = self.input_fields()
        for ref in expr.refs(tree):
            root, _, rest = ref.partition(".")
            field = rest.split(".")[0]
            if root == "tags":
                if not field:
                    self.error(where, "`tags` needs a tag name, such as tags.rate", "Name a declared tag")
                elif field not in self.manifest.tags:
                    self.error(where, f"Tag {field!r} is not declared", f"Add {field!r} under `tags`, or use another")
            elif root == "input":
                if not field:
                    self.error(where, "`input` needs a field name, such as input.rx", "Name an input field")
                elif field not in declared_inputs:
                    self.error(
                        where,
                        f"No input step asks for a field named {field!r}",
                        "Add the field to an `input` step in a timeline, or use another name",
                    )
            elif root not in names:
                self.error(
                    where,
                    f"{root!r} is not a built-in analyser, one of the project's analysers or an action result",
                    f"Use one of {', '.join(sorted(names))}, tags.<name> or input.<field>",
                )

    def python_test(self, where: str, path: Path) -> None:
        """What the test file declares: a `check` function, a VERSION, a known SCOPE and the analysers it NEEDS."""
        text = path.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError):
            self.error(f"{where}.file", f"{path.name} is not valid Python", "Fix the syntax error")
            return
        if not any(isinstance(node, ast.FunctionDef) and node.name == "check" for node in tree.body):
            self.error(f"{where}.file", f"{path.name} has no check(keyup, run) function", "Define `check(keyup, run)`")
        literals = _literals(text)
        if not isinstance(literals.get("VERSION"), str):
            self.error(f"{where}.file", f"{path.name} has no VERSION", 'Add VERSION = "1.0.0"')
        if literals.get("SCOPE", "keyup") not in ("keyup", "run"):
            self.error(f"{where}.file", 'SCOPE must be "keyup" or "run"', 'Use SCOPE = "keyup" or SCOPE = "run"')
        needs = literals.get("NEEDS", [])
        if not isinstance(needs, list | tuple) or not all(isinstance(item, str) for item in needs):
            self.error(f"{where}.file", "NEEDS must be a list of analyser names", 'Use NEEDS = ["fsk2"]')
            return
        names = self.result_names()
        for name in needs:
            if name not in names:
                self.error(
                    f"{where}.file",
                    f"NEEDS names {name!r}, which is not an analyser of this project",
                    f"Use one of {', '.join(sorted(names))}",
                )

    def results_table(self) -> None:
        table = self.manifest.results_table
        if table is None:
            return
        where = f"{MANIFEST}: results_table"
        for name in table.group_by:
            if name not in self.manifest.tags:
                self.error(
                    f"{where}.group_by",
                    f"Tag {name!r} is not declared",
                    f"Add {name!r} under `tags`, or group by a declared tag",
                )
        custom = []
        for index, column in enumerate(table.columns):
            if isinstance(column, str):
                if column not in BUILTIN_COLUMNS:
                    self.error(
                        f"{where}.columns",
                        f"{column!r} is not a built-in column",
                        f"Use one of {', '.join(BUILTIN_COLUMNS)}, or an object with id, label and count",
                    )
            else:
                custom.append(column.id)
                if column.id in BUILTIN_COLUMNS:
                    self.error(f"{where}.columns", f"{column.id!r} is a built-in column name", "Pick another id")
                self.expression(f"{where}.columns[{index}].count", column.count)
        self.duplicates(f"{where}.columns", "columns", custom)

    def actions(self) -> None:
        for key, action in self.manifest.actions.items():
            where = f"{MANIFEST}: actions.{key}"
            for index, item in enumerate(action.argv):
                self.placeholders(f"{where}.argv[{index}]", item)
            self.placeholders(f"{where}.cwd", action.cwd)
            if action.results is not None:
                if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", action.results.name):
                    self.error(
                        f"{where}.results.name",
                        f"{action.results.name!r} cannot be read by a test",
                        "Use lower-case letters, digits and underscores, starting with a letter, such as rx_chain",
                    )
                elif action.results.name in self.analyser_names:
                    self.error(
                        f"{where}.results.name",
                        f"{action.results.name!r} is also the name of an analyser",
                        "Pick a name no analyser uses",
                    )
                path = action.results.path
                if not path.startswith("{run_dir}/") or ".." in Path(path).parts:
                    self.error(
                        f"{where}.results.path",
                        f"{path!r} is not under {{run_dir}}",
                        "Write the path as {run_dir}/something so results land in the run's own folder",
                    )
                else:
                    from workbench.analysis.external import RESERVED

                    if path[len("{run_dir}/") :].split("/")[0] in RESERVED:
                        self.error(
                            f"{where}.results.path",
                            f"{path!r} is one of the workbench's own file or folder names in the run",
                            "Write the results somewhere else under {run_dir}, such as {run_dir}/results/name.json",
                        )
            self.executable(where, action)

    def executable(self, where: str, action) -> None:
        folder = str(self.project.dir)
        argv0 = action.argv[0]
        if runs_command_string(action.argv):
            self.warn(
                f"{where}.argv[0]",
                "A shell with -c runs a command string",
                "Name the program and its arguments as separate argv items",
            )
        cwd = None
        if action.cwd is not None:
            text = os.path.expanduser(action.cwd.replace("{project_dir}", folder))
            if "{" not in text:
                cwd = Path(text) if os.path.isabs(text) else self.project.dir / text
                if not cwd.is_dir():
                    self.error(
                        f"{where}.cwd", f"{action.cwd!r} is not a folder", "Use an existing folder, or {project_dir}"
                    )
                    return
        else:
            cwd = self.project.dir
        text = os.path.expanduser(argv0.replace("{project_dir}", folder))
        if "{" in text:
            return  # filled in when the action runs
        if "/" not in text:
            if shutil.which(text) is None:
                self.error(
                    f"{where}.argv[0]",
                    f"{argv0!r} is not on PATH",
                    "Give the program's full path, or ./name relative to cwd",
                )
            return
        if cwd is None:
            return
        path = Path(text) if os.path.isabs(text) else cwd / text
        if not (path.is_file() and os.access(path, os.X_OK)):
            self.error(
                f"{where}.argv[0]",
                f"{argv0!r} is not an executable file (looked for {path})",
                "Fix the path, or make the file executable (chmod +x)",
            )

    # -- timelines --

    def timeline(self, key: str, timeline: Timeline) -> None:
        source = self.manifest.timelines[key]
        frequencies = {item.id for item in self.manifest.frequencies}
        if timeline.frequency not in frequencies:
            self.error(
                f"{source}: frequency",
                f"No frequency has the id {timeline.frequency!r}",
                f"Use one of: {', '.join(sorted(frequencies))}",
            )
        ids = [step.id for step in timeline.steps]
        self.duplicates(f"{source}: steps", "steps", ids)
        recording = timeline.recording
        for edge, special in (("from", "start"), ("to", "end")):
            value = recording.from_ if edge == "from" else recording.to
            if value != special and value not in ids:
                self.error(
                    f"{source}: recording.{edge}",
                    f"No step has the id {value!r}",
                    f'Use "{special}" or the id of a step in this timeline',
                )
        first = 0 if recording.from_ == "start" else ids.index(recording.from_) if recording.from_ in ids else None
        last = len(ids) - 1 if recording.to == "end" else ids.index(recording.to) if recording.to in ids else None
        if last is not None and recording.to != "end" and not recording.stop_after_s:
            last -= 1  # recording stops as the `to` step opens
        for index, step in enumerate(timeline.steps):
            where = f"{source}: steps[{index}] ({step.id})"
            if (
                isinstance(step, Prompt)
                and step.auto_advance
                and first is not None
                and last is not None
                and not first <= index <= last
            ):
                self.warn(
                    f"{where}.auto_advance",
                    "This step is outside the recording window, so no key-up is heard and it never moves on by itself",
                    "Move recording.from or recording.to to take this step in, or remove auto_advance",
                )
            for name in ("text", "hint"):
                self.placeholders(f"{where}.{name}", getattr(step, name))
            if isinstance(step, ActionStep):
                self.placeholders(f"{where}.confirm", step.confirm)
            if isinstance(step, Prompt) and "advance_after_s" in step.model_fields_set and not step.auto_advance:
                self.warn(
                    f"{where}.advance_after_s",
                    "advance_after_s is only used with auto_advance",
                    'Add "auto_advance": true, or remove advance_after_s',
                )
            if isinstance(step, SetTags):
                for name, value in (step.tags or {}).items():
                    self.tag_value(f"{where}.tags.{name}", name, value)
                for name, values in (step.choose or {}).items():
                    for value in values:
                        self.tag_value(f"{where}.choose.{name}", name, value)
            if isinstance(step, Input):
                for input_field in step.fields:
                    if input_field.type == "screen-log" and input_field.screen:
                        try:
                            resolve_preset(input_field.screen, self.manifest)
                        except PresetError as error:
                            self.error(
                                f"{where}.fields.{input_field.name}.screen",
                                str(error),
                                f"Name a built-in preset (d890-list@1) or add it under `screens` in {MANIFEST}",
                            )
            if isinstance(step, Check | ActionStep):
                wanted = "check" if isinstance(step, Check) else "action"
                action = self.manifest.actions.get(step.action)
                if action is None:
                    self.error(
                        f"{where}.action",
                        f"No action has the id {step.action!r}",
                        f"Add it under `actions` in {MANIFEST}",
                    )
                elif action.kind != wanted:
                    self.error(
                        f"{where}.action",
                        f"{'A check' if wanted == 'check' else 'An action'} step needs an action of kind {wanted!r}, but {step.action!r} is {action.kind!r}",
                        f"Use a kind={wanted} action, or change the action's kind",
                    )
            if isinstance(step, Analyse):
                for name in step.analysers:
                    if name not in self.analyser_names:
                        self.error(
                            f"{where}.analysers",
                            f"{name!r} is neither a built-in nor a file in analysers/",
                            "Name an analyser that exists",
                        )
                known = {item.id for item in self.manifest.tests}
                for name in step.tests:
                    if name not in known:
                        self.error(
                            f"{where}.tests", f"No test has the id {name!r}", f"Add it under `tests` in {MANIFEST}"
                        )


def check_project(
    project: Project,
    problems: list[Problem] | None = None,
    *,
    data_dir: Path | None = None,
    version: str | None = None,
) -> Report:
    """The cross-checks for an already loaded project; `problems` are the ones its loading found."""
    checked = _Checker(project, data_dir, version).run()
    return Report(errors=[*(problems or []), *checked.errors], warnings=checked.warnings)


def validate_project(path: str | Path, *, data_dir: Path | None = None, version: str | None = None) -> Report:
    """Check a project folder and return every problem found. `data_dir` is where shared decode profiles live;
    `version` is the running workbench version (default: this one)."""
    project, problems = read_project(path)
    if project is None:
        return Report(errors=list(problems))
    return check_project(project, problems, data_dir=data_dir, version=version)
