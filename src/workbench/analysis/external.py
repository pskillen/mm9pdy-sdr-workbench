"""Results written by a project's action: the file, how it is checked, and how it joins an analysis revision.

A tool that cannot run as a plug-in (it needs its own Python, working folder or flags) runs as an **action** whose
`results.path` names a JSON file in the run's folder (docs/reference/results-file.md, schema
`schemas/results-1.json`). When the action exits 0 the file is read, checked and copied into the next revision as
`external/<name>.json` in the analyser result's shape plus `producer`, `checks`, `files` and the action's provenance.
A file that is missing, too big or wrong, or an action that failed, is written as an `error` record with the reason
and the last lines of the command's output, so the card says what happened. Later revisions carry the record forward
unchanged; only a newer run of the action (Redo) replaces it.

Safety, as for every action: the path is a project's text, so it is resolved inside the run's folder with
`workbench.store.paths.inside` (no `..`, no symbolic link, nothing outside), the file is at most `FILE_BYTES`, JSON with
no NaN, and every value, series and name is held to the analyser limits (`plugin_result`). Nothing here runs a command.
"""

from __future__ import annotations

import errno
import hashlib
import json
import math
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

from workbench.analysis import plugin_result as limits
from workbench.analysis.verdicts import Vote
from workbench.store.paths import PathError, inside

SCHEMA_ID = "sdr-workbench.results/1"
SCHEMA_FILE = Path(__file__).resolve().parent.parent / "schemas" / "results-1.json"
FIELD_MEANING = {  # what each top-level key of the file is for, shown by the catalog page
    "schema": 'Exactly "sdr-workbench.results/1".',
    "producer": "The tool that wrote the file ({name, version?}), shown on the card.",
    "scope": 'run (the default: values are about the whole run) or keyup (values come only through "keyups").',
    "values": "Name to a number, a short text, true, false or null: the values tests read as <results.name>.<name>.",
    "units": "Value name to a unit string.",
    "series": "Plots. Each is {name, unit?, x_unit?, x, y} for an x-y curve, or {name, unit?, t0, dt, y} for a time "
    "series; null in y is a gap.",
    "checks": "The tool's own checks, each {id, status, reason?}; every one votes on the run's verdict.",
    "verdict": "The tool's overall verdict, {status, reason?}, status being pass, warn, fail or unrated.",
    "keyups": "Per-key-up values, each {t, values}; t is capture seconds and binds to the key-up covering that time.",
    "files": "Paths under the run folder. PNG and SVG files show on the card as pictures, others as downloads.",
    "notes": "Plain-text lines shown on the card.",
}
FILE_BYTES = 2 * 1024 * 1024
FILES_MAX = 20
TAIL_LINES = 8
TAIL_WIDTH = 300
NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
FINISHED = ("ok", "failed", "timeout", "stopped", "error")
IMAGE_SUFFIXES = (".png", ".svg")
# The workbench's own files in a run folder: a results file may name any other file of the run, never these.
# Keep this in step with the run folder's layout (docs/reference/run-folder.md): a new file the workbench writes there
# belongs in this list. `rtl.log` is the recorder's own stderr.
RESERVED = ("run.json", "iq.u8", "rec.json", "rtl.log", "analysis", "actions", "export")
MAX_NUMBER = 1e308


@dataclass(frozen=True)
class Error:
    """A results file that could not be used, with the reason in plain words."""

    reason: str


# -- the schema -----------------------------------------------------------------------------------------------------


def schema() -> dict:
    return json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))


def _kind(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int | float):
        return "number"
    return {str: "string", list: "array", dict: "object"}.get(type(value), type(value).__name__)


def _walk(rule: dict, value, where: str, problems: list[tuple[str, str]]) -> None:
    """The subset of JSON Schema `results-1.json` uses: type, const, enum, required, properties,
    additionalProperties, items, and the length, count and range limits."""
    if "const" in rule and value != rule["const"]:
        problems.append((where, f"must be {json.dumps(rule['const'])}"))
        return
    if "enum" in rule and value not in rule["enum"]:
        problems.append((where, "must be one of " + ", ".join(str(item) for item in rule["enum"])))
        return
    wanted = rule.get("type")
    if wanted is not None:
        names = wanted if isinstance(wanted, list) else [wanted]
        if _kind(value) not in names:
            problems.append((where, f"must be {' or '.join(names)}, not {_kind(value)}"))
            return
    if isinstance(value, str):
        if len(value) < rule.get("minLength", 0):
            problems.append((where, "must not be empty"))
        if len(value) > rule.get("maxLength", len(value)):
            problems.append((where, f"is {len(value)} characters; the limit is {rule['maxLength']}"))
        if "pattern" in rule and not re.fullmatch(rule["pattern"], value):
            problems.append((where, f"does not match {rule['pattern']}"))
    elif isinstance(value, int | float) and not isinstance(value, bool):
        if isinstance(value, int):
            if abs(value) > MAX_NUMBER:  # also keeps a huge integer away from float maths (OverflowError)
                problems.append((where, "is too large a number (the limit is about 1e308)"))
                return
        elif not math.isfinite(value):
            problems.append((where, "must be a finite number"))
        if "minimum" in rule and value < rule["minimum"]:
            problems.append((where, f"must be at least {rule['minimum']}"))
        if "exclusiveMinimum" in rule and value <= rule["exclusiveMinimum"]:
            problems.append((where, f"must be above {rule['exclusiveMinimum']}"))
    elif isinstance(value, list):
        if len(value) > rule.get("maxItems", len(value)):
            problems.append((where, f"has {len(value)} items; the limit is {rule['maxItems']}"))
            return
        if "items" in rule:
            for index, item in enumerate(value):
                _walk(rule["items"], item, f"{where}[{index}]", problems)
    elif isinstance(value, dict):
        if len(value) > rule.get("maxProperties", len(value)):
            problems.append((where, f"has {len(value)} entries; the limit is {rule['maxProperties']}"))
            return
        for key in rule.get("required", []):
            if key not in value:
                problems.append((where, f"is missing {key!r}"))
        known = rule.get("properties", {})
        extra = rule.get("additionalProperties", True)
        for key, item in value.items():
            if key in known:
                _walk(known[key], item, f"{where}.{key}", problems)
            elif extra is False:
                problems.append((f"{where}.{key}", "is not a key of the results file"))
            elif isinstance(extra, dict):
                _walk(extra, item, f"{where}.{key}", problems)


def check_schema(document) -> list[tuple[str, str]]:
    """Every way `document` departs from `schemas/results-1.json`, as `(json path, message)`; empty when it fits."""
    problems: list[tuple[str, str]] = []
    _walk(schema(), document, "$", problems)
    return problems


# -- reading a document ---------------------------------------------------------------------------------------------


def _refuse_constant(text: str):
    raise ValueError(f"{text} is not allowed in JSON; write null")


def parse(raw: bytes) -> object:
    """The JSON of a results file. ValueError (plain words) for text that is not JSON, NaN or too deeply nested."""
    try:
        return json.loads(raw.decode("utf-8"), parse_constant=_refuse_constant)
    except UnicodeDecodeError:
        raise ValueError("The file is not text (it must be UTF-8 JSON)") from None
    except RecursionError:
        raise ValueError("The file is nested too deeply") from None
    except json.JSONDecodeError as error:
        raise ValueError(
            f"The file is not valid JSON: {error.msg} at line {error.lineno}, column {error.colno}"
        ) from None


def clean(document: dict) -> dict:
    """The analyser-shaped part of a schema-valid document, held to the analyser limits. Raises ValueError."""
    values = {
        limits._text(key, "a value name", 100): limits._scalar(item, f"values.{key}")
        for key, item in (document.get("values") or {}).items()
    }
    units = {
        limits._text(k, "a unit name", 100): limits._text(v, f"units.{k}")
        for k, v in (document.get("units") or {}).items()
    }
    series = []
    for index, entry in enumerate(document.get("series") or []):
        item = limits._series(entry, index)
        if "x" in item and "x_unit" not in item:
            item["x_unit"] = ""
        series.append(item)
    checks = [
        {"id": item["id"], "status": item["status"], "reason": item.get("reason", "")}
        for item in document.get("checks") or []
    ]
    ids = [item["id"] for item in checks]
    if len(set(ids)) != len(ids):
        raise ValueError(f"two checks have the same id ({next(i for i in ids if ids.count(i) > 1)!r})")
    verdict = document.get("verdict")
    verdict = {"status": verdict["status"], "reason": verdict.get("reason", "")} if isinstance(verdict, dict) else None
    keyups = [
        {"t": item["t"], "values": {k: limits._scalar(v, f"keyups[{i}].values.{k}") for k, v in item["values"].items()}}
        for i, item in enumerate(document.get("keyups") or [])
    ]
    producer = document["producer"]
    return {
        "producer": {"name": producer["name"], "version": producer.get("version", "")},
        "scope": document.get("scope", "run"),
        "values": values,
        "units": units,
        "series": series,
        "checks": checks,
        "verdict": verdict,
        "keyups": keyups,
        "notes": [limits._text(note, "a note", limits.NOTE_MAX) for note in document.get("notes") or []],
    }


def check_text(raw: bytes) -> tuple[dict | None, list[tuple[str, str]]]:
    """Check a results file's bytes: `(cleaned document, [])` or `(None, [(json path, message), ...])`. The files it
    names are not looked at (that needs a run folder: `load_results_file`)."""
    if len(raw) > FILE_BYTES:
        return None, [("$", f"The file is {len(raw)} bytes; the limit is {FILE_BYTES} (2 MB)")]
    try:
        document = parse(raw)
    except ValueError as error:
        return None, [("$", str(error))]
    try:
        problems = check_schema(document)
        if problems:
            return None, problems
        found = clean(document)
    except (ValueError, OverflowError, RecursionError) as error:
        return None, [("$", str(error) or "The file could not be checked")]
    return {**found, "files": list(document.get("files") or [])}, []


class NotPlain(OSError):
    """The path is not a plain file (a link, a pipe, a device, a folder, or a file with other names)."""


def open_regular(path: Path) -> tuple[int, os.stat_result]:
    """A descriptor for a plain file and its `fstat`. The open does not follow a link at the last step and never blocks
    on a pipe, and what is checked is the descriptor itself, so nothing can be swapped in between the check and the
    read. A file with other hard links is refused: it may be a file outside the run. The caller closes the descriptor."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise NotPlain(error.errno, "a symbolic link") from None
        raise
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
            raise NotPlain(errno.EINVAL, "not a plain file")
    except BaseException:
        os.close(fd)
        raise
    return fd, info


def _read(path: Path, limit: int = FILE_BYTES + 1) -> tuple[bytes, os.stat_result]:
    """Up to `limit` bytes of a plain file, with its stat (one more byte than the cap is read, so a bigger file is
    noticed without reading all of it)."""
    fd, info = open_regular(path)
    with os.fdopen(fd, "rb") as file:
        return file.read(limit), info


def _inside_run(run_dir: Path, text: str) -> tuple[Path, Path]:
    """`(path, run folder)` for a path a project or a results file wrote. PathError when it leaves the run folder."""
    if not isinstance(text, str) or not text or "\0" in text:
        raise PathError("The path is empty")
    last: PathError | None = None
    for base in dict.fromkeys((run_dir, run_dir.resolve())):
        try:
            return inside(base, Path(text)), base
        except PathError as error:
            last = error
    raise last or PathError("Path is outside its root")


def _shown(run_dir: Path, text: str) -> str:
    try:
        return Path(text).relative_to(run_dir).as_posix()
    except ValueError:
        return text


def _image_ok(path: Path) -> bool:
    try:
        head, info = _read(path, limits.IMAGE_BYTES + 1)
    except OSError:
        return False
    if info.st_size > limits.IMAGE_BYTES or len(head) > limits.IMAGE_BYTES:
        return False
    if path.suffix.lower() == ".png":
        return head.startswith(limits._PNG)
    return b"<svg" in head[:4096].lower() and not limits._SVG_UNSAFE.search(head)


def _files(names: list[str], run_dir: Path) -> tuple[list[dict], list[str]]:
    """The files a results file names that really are plain files inside the run folder: `[{path, kind, size}]`, and
    a note for each one left out. PNG and SVG pictures are `image`, anything else `file`."""
    kept: list[dict] = []
    notes: list[str] = []
    for text in names[:FILES_MAX]:
        try:
            path, base = _inside_run(run_dir, text)
        except PathError:
            notes.append(f"The file {text!r} is not inside the run's folder, so it is not shown")
            continue
        try:
            fd, info = open_regular(path)
            os.close(fd)
        except NotPlain:
            notes.append(f"The file {text!r} is not a plain file, so it is not shown")
            continue
        except OSError:
            notes.append(f"The file {text!r} cannot be read, so it is not shown")
            continue
        relative = path.relative_to(base.resolve()).as_posix()
        if relative.split("/")[0] in RESERVED:
            notes.append(f"The file {text!r} belongs to the workbench's own record of the run, so it is not shown")
            continue
        if path.suffix.lower() in IMAGE_SUFFIXES:
            if not _image_ok(path):
                notes.append(f"The picture {text!r} is not a valid PNG or SVG of at most 2 MB, so it is not shown")
                continue
            kept.append({"path": relative, "kind": "image", "size": info.st_size, "mtime_ns": info.st_mtime_ns})
        else:
            kept.append({"path": relative, "kind": "file", "size": info.st_size, "mtime_ns": info.st_mtime_ns})
    return kept, notes


def load_results_file(path: str, run_dir: Path) -> dict | Error:
    """The checked results of the file at `path` (a templated project path, resolved), or an `Error` with the reason.

    The result is analyser-shaped: `producer, scope, values, units, series, checks, verdict, keyups, notes, files`,
    plus `sha256` of the file."""
    shown = _shown(run_dir, path) if isinstance(path, str) else "the results file"
    outside = Error("The results path is outside the run's folder: a results file must be written inside it")
    try:
        found, base = _inside_run(run_dir, path)
    except PathError:
        return outside
    if found.relative_to(base.resolve()).parts[0] in RESERVED:
        return outside  # the workbench's own files are never a tool's results
    try:
        raw, info = _read(found)
    except FileNotFoundError:
        return Error(f"The command ran but wrote no results file at {shown}")
    except NotPlain:
        return Error(f"{shown} is not a plain file")
    except OSError as error:
        return Error(f"The results file {shown} cannot be read: {error.strerror or error}")
    if info.st_size > FILE_BYTES or len(raw) > FILE_BYTES:
        return Error(f"The results file {shown} is {info.st_size} bytes; the limit is {FILE_BYTES} (2 MB)")
    document, problems = check_text(raw)
    if document is None:
        first = problems[0]
        more = f" (and {len(problems) - 1} more)" if len(problems) > 1 else ""
        return Error(f"The results file {shown} does not match the schema: {first[0]} {first[1]}{more}")
    kept, notes = _files(document.pop("files"), run_dir)
    document["files"] = kept
    document["notes"] = [*document["notes"], *notes]
    document["sha256"] = hashlib.sha256(raw).hexdigest()
    return document


# -- binding key-up values ------------------------------------------------------------------------------------------


def bind_keyups(result: dict, keyups: list[dict]) -> dict[int, dict]:
    """`{key-up number: values}` for the `keyups` entries of a results file. An entry's `t` (seconds on the capture
    clock) binds to the final key-up whose span contains it, as typed input does; later entries win."""
    bound: dict[int, dict] = {}
    for entry in result.get("keyups") or []:
        t = entry.get("t")
        for row in keyups:
            if row.get("superseded"):
                continue
            if isinstance(t, int | float) and row["t0"] <= t <= row["t1"]:
                bound.setdefault(row["n"], {}).update(entry["values"])
                break
    return bound


# -- picking the results up from a run -------------------------------------------------------------------------------


def declared(record: dict) -> dict[str, str]:
    """`{results name: action id}` for the actions of the run's project snapshot that write results."""
    snap = record.get("project_snapshot")
    manifest = snap.get("manifest") if isinstance(snap, dict) else None
    actions = manifest.get("actions") if isinstance(manifest, dict) else None
    found: dict[str, str] = {}
    for key, action in (actions or {}).items():
        results = action.get("results") if isinstance(action, dict) else None
        if isinstance(results, dict) and isinstance(results.get("name"), str) and NAME.fullmatch(results["name"]):
            found[results["name"]] = key
    return found


def source_label(name: str, step: str) -> str:
    """The vote source of an action's own verdicts: stable, because reports and the page read it."""
    return f"{name} (action, step {step})"


def _tail(run_dir: Path, log) -> list[str]:
    """The last lines of the action's (already redacted) log."""
    if not isinstance(log, str):
        return []
    try:
        path, _ = _inside_run(run_dir, log)
        size = path.stat().st_size
        with open(path, "rb") as file:
            file.seek(max(0, size - 16384))
            text = file.read().decode("utf-8", errors="replace")
    except (OSError, PathError):
        return []
    lines = [line[:TAIL_WIDTH] for line in text.splitlines() if line.strip()]
    return lines[-TAIL_LINES:]


def _why_not(name: str, rec: dict) -> str:
    code = rec.get("exit")
    status = rec.get("status")
    if status == "timeout":
        return f"{name} timed out and was stopped"
    if status == "stopped":
        return f"{name} was stopped before it finished"
    if status == "error":
        return str(rec.get("message") or f"{name} could not run")
    if isinstance(code, int) and code < 0:
        return f"{name} ended by signal {-code}"
    return f"{name} exited with code {code}"


def _provenance(inst: dict, rec: dict) -> dict:
    return {
        "step": inst.get("step_id"),
        "uid": inst.get("uid"),
        "id": rec.get("id"),
        "argv": list(rec.get("argv") or []),
        "cwd": rec.get("cwd"),
        "exit": rec.get("exit"),
        "status": rec.get("status"),
        "started": rec.get("started"),
        "ended": rec.get("ended"),
    }


def _same_run(a: dict, b: dict) -> bool:
    return all(a.get(key) == b.get(key) for key in ("uid", "started", "ended", "exit", "status"))


def _build(name: str, inst: dict, rec: dict, run_dir: Path) -> dict:
    wanted = rec.get("results") or {}
    base = {"name": name, "source": "action", "action": _provenance(inst, rec), "producer": None, "files": []}
    base["action"]["results_path"] = _shown(run_dir, wanted["path"]) if isinstance(wanted.get("path"), str) else None
    failure: str | None = None
    if rec.get("status") != "ok":
        failure = _why_not(name, rec)
    elif not isinstance(wanted.get("path"), str):
        failure = str(wanted.get("error") or "The results path could not be worked out")
    if failure is None:
        loaded = load_results_file(wanted["path"], run_dir)
        if isinstance(loaded, Error):
            failure = loaded.reason
        else:
            return {
                **base,
                "version": loaded["producer"]["version"],
                "sha256": loaded.pop("sha256"),
                "status": "ok",
                **loaded,
            }
    return _failed(name, inst, rec, run_dir, failure)


def _failed(name: str, inst: dict, rec: dict, run_dir: Path, failure: str) -> dict:
    """The record of a results action that gave nothing usable: the reason and the end of the command's output."""
    action = _provenance(inst, rec)
    wanted = rec.get("results") or {}
    action["results_path"] = _shown(run_dir, wanted["path"]) if isinstance(wanted.get("path"), str) else None
    return {
        "name": name,
        "source": "action",
        "action": action,
        "producer": None,
        "files": [],
        "version": None,
        "sha256": None,
        "scope": "run",
        "status": "error",
        "error": failure,
        "tail": _tail(run_dir, rec.get("log")),
        "values": {},
        "units": {},
        "series": [],
        "checks": [],
        "verdict": None,
        "keyups": [],
        "notes": [],
    }


def collect(record: dict, run_dir: Path, carried: Path | None) -> dict[str, dict]:
    """`{name: external record}` for the run's results actions that finished, from `run.json`'s steps. For each name
    the newest finished run of its action counts (a Redo's newer file wins). A record in `carried` (the previous
    revision's `external` folder) that came from the same run of the action is kept as it is: Re-analyse never reads
    the file again, and never runs the action."""
    names = declared(record)
    found: dict[str, tuple[dict, dict]] = {}
    for inst in record.get("steps") or []:
        rec = inst.get("action") if isinstance(inst, dict) else None
        results = rec.get("results") if isinstance(rec, dict) else None
        if not isinstance(results, dict) or rec.get("status") not in FINISHED:
            continue
        name = results.get("name")
        if isinstance(name, str) and NAME.fullmatch(name) and name in names:
            found[name] = (inst, rec)
    made: dict[str, dict] = {}
    for name, (inst, rec) in found.items():
        before = None
        if carried is not None:
            try:
                before = json.loads((carried / f"{name}.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                before = None
        if (
            isinstance(before, dict)
            and isinstance(before.get("action"), dict)
            and _same_run(before["action"], rec | {"uid": inst.get("uid")})
        ):
            made[name] = before
        else:
            try:
                made[name] = _build(name, inst, rec, run_dir)
            except Exception as error:  # noqa: BLE001 - one tool's bad file must not lose the others' results
                made[name] = _failed(name, inst, rec, run_dir, f"The results could not be read: {type(error).__name__}")
    return made


def write(directory: Path, made: dict[str, dict]) -> None:
    """Write each record as `<directory>/external/<name>.json` (the revision's staging directory)."""
    if not made:
        return
    from workbench.store.runs import write_json

    folder = directory / "external"
    folder.mkdir(exist_ok=True)
    for name, body in made.items():
        write_json(folder / f"{name}.json", body)


def read(directory: Path) -> dict[str, dict]:
    """The records of a revision (or its staging directory): `{name: record}`."""
    found: dict[str, dict] = {}
    folder = directory / "external"
    if not folder.is_dir():
        return found
    for path in sorted(folder.glob("*.json")):
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(body, dict) and NAME.fullmatch(path.stem):
            found[path.stem] = body
    return found


# -- what the tests and the page see --------------------------------------------------------------------------------


@dataclass
class ExternalSet:
    """A revision's results actions: the records read, and the names the project declares (so one that never ran is
    known as `did not run`)."""

    records: dict[str, dict] = field(default_factory=dict)
    names: dict[str, str] = field(default_factory=dict)  # results name -> action id
    used: frozenset[str] = frozenset()  # the names whose action a step of this run's timeline uses

    @classmethod
    def build(cls, record: dict, records: dict[str, dict]) -> ExternalSet:
        names = declared(record)
        timeline = (record.get("timeline") or {}).get("id") if isinstance(record.get("timeline"), dict) else None
        snap = record.get("project_snapshot")
        steps = ((snap.get("timelines") or {}).get(timeline) or {}).get("steps") if isinstance(snap, dict) else None
        actions = {step.get("action") for step in steps or [] if isinstance(step, dict)}
        return cls(records, names, frozenset(name for name, action in names.items() if action in actions))

    @classmethod
    def of(cls, record: dict, directory: Path) -> ExternalSet:
        return cls.build(record, read(directory))

    def keyup_values(self, rows: list[dict]) -> dict[str, dict[int, dict]]:
        """`{name: {n: values}}` for the key-ups a results file bound values to, from its `keyups` entries."""
        return {
            name: bound
            for name, body in self.records.items()
            if body.get("status") == "ok" and (bound := bind_keyups(body, rows))
        }

    def results(self, rows: list[dict]) -> dict[str, dict]:
        """`{name: {n: result}}` the way the tests and the table read analyser results. A run-scope file's values
        are every key-up's, with the values bound to a key-up on top; a key-up-scope file gives only the bound ones.
        An action that errored is an error result, and one that never ran has `did_not_run`."""
        bound = self.keyup_values(rows)
        live = [row for row in rows if not row.get("superseded")]
        out: dict[str, dict] = {}
        for name in dict.fromkeys([*self.names, *self.records]):
            body = self.records.get(name)
            found: dict[str, dict] = {}
            for row in live:
                n = row["n"]
                if body is None:
                    found[str(n)] = {"status": "did_not_run", "source": "action", "values": {}}
                elif body.get("status") != "ok":
                    found[str(n)] = {"status": "error", "source": "action", "values": {}, "error": body.get("error")}
                else:
                    own = bound.get(name, {}).get(n)
                    values = {**(body.get("values") or {}), **(own or {})} if body.get("scope") != "keyup" else own
                    if values is not None:
                        found[str(n)] = {"status": "ok", "source": "action", "values": values}
            out[name] = found
        return out

    def run_values(self) -> tuple[dict, dict]:
        """`(values, failed)` for a run-scope test: the run-level values of each results file that gave any, and the
        status (`error`, `did_not_run`) of each one that did not."""
        values: dict = {}
        failed: dict = {}
        for name in dict.fromkeys([*self.names, *self.records]):
            body = self.records.get(name)
            if body is None:
                failed[name] = "did_not_run"
            elif body.get("status") != "ok":
                failed[name] = "error"
            else:
                values[name] = body.get("values") or {}
        return values, failed

    def votes(self) -> list[Vote]:
        """Each file's own `checks` and `verdict` as votes on the run, and an error for a file that could not be used.
        They are analyser votes: an `unrated` of theirs decides only when nothing else judged (decision 84)."""
        out: list[Vote] = []
        for name, body in self.records.items():
            source = source_label(name, str((body.get("action") or {}).get("step")))
            if body.get("status") != "ok":
                reason = str(body.get("error") or "It failed")[-600:]
                out.append(Vote(source, "analyser", status="error", reason=reason))
                # The tool gave no verdict, so nothing judged what it was there to judge: a test that could not
                # rate, which a pass never outranks (decision 83), so the run does not read as a pass.
                out.append(Vote(source, "test", verdict="unrated", reason=reason, reads=[name]))
                continue
            for check in body.get("checks") or []:
                reason = f"{check['id']}: {check['reason']}" if check.get("reason") else str(check["id"])
                out.append(Vote(source, "analyser", verdict=check["status"], reason=reason, reads=[name]))
            verdict = body.get("verdict")
            if isinstance(verdict, dict):
                out.append(
                    Vote(source, "analyser", verdict=verdict["status"], reason=verdict.get("reason", ""), reads=[name])
                )
        return out

    def summary(self) -> dict:
        """The light rows the revision summary carries so the page knows which cards to fetch."""
        out = {}
        for name in dict.fromkeys([*self.names, *self.records]):
            body = self.records.get(name)
            if body is None:
                if name in self.used:  # a run of another timeline of the project never meant to run it
                    out[name] = {"status": "did_not_run", "step": None}
                continue
            out[name] = {
                "status": body.get("status"),
                "step": (body.get("action") or {}).get("step"),
                "scope": body.get("scope"),
                "producer": body.get("producer"),
                "verdict": body.get("verdict"),
                "error": body.get("error"),
            }
        return out

    def attach(self, rows: list[dict]) -> None:
        """Put each key-up's bound values on its summary row as `external`, for the inspector."""
        for row in rows:
            row.pop("external", None)
        for name, bound in self.keyup_values(rows).items():
            for row in rows:
                if row["n"] in bound:
                    row.setdefault("external", {})[name] = bound[row["n"]]
