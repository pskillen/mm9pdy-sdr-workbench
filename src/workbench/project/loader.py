"""Read a project folder: the manifest, its timelines, its custom analysers, its decode profiles and README.

`read_project` collects every problem it can find; `load_project` raises `ProjectError` when there is any. Nothing in
a project is ever imported or run here: analyser files are read as text (their `VERSION` with `ast`), so loading a
project, however it was written, executes none of its code.
"""

from __future__ import annotations

import ast
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import Version
from pydantic import ValidationError

from workbench.project.schema import Manifest, Timeline
from workbench.store.paths import PathError, inside

MANIFEST = "project.json"
BUILTIN_DIR = Path(__file__).resolve().parents[1] / "builtin" / "projects"
_SUBTREES = (
    ("timelines", "*.json"),
    ("analysers", "*.py"),
    ("analysers", "*.md"),
    ("decode-profiles", "*.json"),
    ("tests", "*.py"),
    ("tests", "*.md"),
)


@dataclass(frozen=True)
class Problem:
    where: str
    message: str
    fix: str

    def as_dict(self) -> dict:
        return {"where": self.where, "message": self.message, "fix": self.fix}


class ProjectError(ValueError):
    def __init__(self, problems: list[Problem]):
        self.problems = problems
        first = problems[0]
        more = f" (and {len(problems) - 1} more)" if len(problems) > 1 else ""
        super().__init__(f"{first.where}: {first.message}{more}")


@dataclass(frozen=True)
class Analyser:
    name: str
    file: str  # relative to the project folder
    sidecar: str | None
    version: str | None
    has_test: bool


@dataclass
class Project:
    dir: Path
    manifest: Manifest
    timelines: dict[str, Timeline]  # by the id the manifest gives them
    analysers: list[Analyser]
    decode_profile_files: list[str]
    readme: str | None
    builtin: bool
    files: dict[str, str] = field(default_factory=dict)  # relative path -> SHA-256 of every block file

    @property
    def id(self) -> str:
        return self.manifest.id

    @property
    def name(self) -> str:
        return self.manifest.name

    @property
    def content_hash(self) -> str:
        return hash_files(self.files)


# --- problems from pydantic -----------------------------------------------------------------------------------


# What to do about each of the schema's own value checks (their messages are in schema.py).
_VALUE_FIXES = (
    ("needs 'cue_s'", "Add `cue_s` (seconds into the step), or remove `cue_text`"),
    ("'options'", "Give a `choice` field an `options` list, or use another type; other types take no `options`"),
    ("either 'tags'", "Write `tags` to set values or `choose` to ask for them, not both and not neither"),
    ("either 'values'", "Write `values` (a list) or `pattern` (a regular expression), one of the two"),
    ("'values' needs", "List at least one value"),
    ("regular expression", "Fix the regular expression"),
)


def _location(loc: tuple) -> str:
    out = ""
    for part in loc:
        out += f"[{part}]" if isinstance(part, int) else (f".{part}" if out else str(part))
    return out


def _fix(error: dict) -> str:
    kind, ctx, loc = error["type"], error.get("ctx") or {}, error["loc"]
    key = str(loc[-1]) if loc else "the value"
    if kind == "extra_forbidden":
        return f"Remove `{key}` (schema 1 has no such field), or check its spelling"
    if kind == "missing":
        return f"Add `{key}`"
    if kind == "literal_error":
        return f"Use {ctx.get('expected', 'one of the allowed values')}"
    if kind == "union_tag_invalid":
        return f"Use one of {ctx.get('expected_tags', 'the listed kinds')}"
    if kind == "string_pattern_mismatch":
        return f"Use text matching {ctx.get('pattern')}"
    if kind in ("too_short", "too_long"):
        return "Give at least one item" if kind == "too_short" else "Shorten it"
    if kind == "value_error":
        return next((fix for text, fix in _VALUE_FIXES if text in error["msg"]), "Follow the message above")
    if kind.endswith(("_type", "_parsing")):
        return f"Give `{key}` the right kind of value: {error['msg'].lower()}"
    return f"Correct `{key}`: {error['msg'].lower()}"


def pydantic_problems(source: str, error: ValidationError) -> list[Problem]:
    problems = []
    for item in error.errors(include_url=False):
        where = f"{source}: {_location(item['loc'])}" if item["loc"] else source
        message = item["msg"].removeprefix("Value error, ")
        problems.append(Problem(where, message, _fix(item)))
    return problems


# --- files ---------------------------------------------------------------------------------------------------


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def hash_files(files: dict[str, str]) -> str:
    text = "".join(f"{name}\0{files[name]}\n" for name in sorted(files))
    return hashlib.sha256(text.encode()).hexdigest()


def _strings(value) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def block_files(folder: Path, raw: object) -> dict[str, str]:
    """`{relative path: SHA-256}` of every file that defines the project's behaviour: the manifest, timelines,
    analysers and their sidecars, python tests, decode profiles. `raw` is the parsed `project.json` (or anything
    else when it did not parse); files it names are added to the conventional folders. The README is left out."""
    names: set[str] = {MANIFEST}
    for sub, pattern in _SUBTREES:
        base = folder / sub
        if base.is_dir():
            names.update(path.relative_to(folder).as_posix() for path in base.glob(pattern) if path.is_file())
    if isinstance(raw, dict):
        timelines = raw.get("timelines")
        if isinstance(timelines, dict):
            names.update(_strings(list(timelines.values())))
        for test in raw.get("tests") if isinstance(raw.get("tests"), list) else []:
            if isinstance(test, dict) and isinstance(test.get("file"), str):
                names.add(test["file"])
                names.add(str(Path(test["file"]).with_suffix(".md")))
    out = {}
    for name in sorted(names):
        try:
            path = inside(folder, Path(name))
        except PathError:
            continue
        if path.is_file():
            out[name] = _sha256(path)
    return out


def current_hash(folder: Path) -> str:
    """The content hash of the folder as it is on disk now, whether or not it still loads."""
    try:
        raw = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = None
    return hash_files(block_files(folder, raw))


def _version_of(path: Path) -> str | None:
    """The module-level `VERSION = "..."` of an analyser, read without importing it."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return None
    for node in tree.body:
        named = isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "VERSION" for t in node.targets
        )
        if named and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            return node.value.value
    return None


def discover_analysers(folder: Path) -> list[Analyser]:
    base = folder / "analysers"
    if not base.is_dir():
        return []
    found = []
    for path in sorted(base.glob("*.py")):
        if path.name.endswith("_test.py") or path.name.startswith("_") or not path.is_file():
            continue
        sidecar = path.with_suffix(".md")
        found.append(
            Analyser(
                path.stem,
                path.relative_to(folder).as_posix(),
                sidecar.relative_to(folder).as_posix() if sidecar.is_file() else None,
                _version_of(path),
                (base / f"{path.stem}_test.py").is_file(),
            )
        )
    return found


# --- loading -------------------------------------------------------------------------------------------------


def _read_json(path: Path, source: str) -> tuple[object, list[Problem]]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), []
    except FileNotFoundError:
        return None, [Problem(source, "File not found", f"Create {source}, or remove the entry that names it")]
    except OSError as error:
        return None, [Problem(source, f"Could not be read: {error.strerror or error}", "Check the file's permissions")]
    except ValueError as error:
        return None, [Problem(source, f"Not valid JSON: {error}", "Fix the JSON syntax at the position given")]


def read_project(path: str | Path, *, builtin: bool = False) -> tuple[Project | None, list[Problem]]:
    """Load a project and return it with every problem found. The project is None when the manifest itself is
    unusable; a timeline that fails is left out of `timelines` and reported."""
    folder = Path(path).expanduser().resolve()
    if not folder.is_dir():
        return None, [Problem(str(path), "Not a folder", "Give the path of the project folder that holds project.json")]
    raw, problems = _read_json(folder / MANIFEST, MANIFEST)
    if problems:
        return None, problems
    try:
        manifest = Manifest.model_validate(raw)
    except ValidationError as error:
        return None, pydantic_problems(MANIFEST, error)

    timelines: dict[str, Timeline] = {}
    for timeline_id, relative in manifest.timelines.items():
        try:
            file = inside(folder, Path(relative))
        except PathError:
            problems.append(
                Problem(
                    f"{MANIFEST}: timelines.{timeline_id}",
                    f"{relative} is outside the project folder",
                    "Keep timeline files inside the project folder",
                )
            )
            continue
        body, found = _read_json(file, relative)
        if found:
            problems += found
            continue
        try:
            timelines[timeline_id] = Timeline.model_validate(body)
        except ValidationError as error:
            problems += pydantic_problems(relative, error)

    readme_path = folder / "README.md"
    readme = readme_path.read_text(encoding="utf-8", errors="replace") if readme_path.is_file() else None
    profiles = sorted(p.relative_to(folder).as_posix() for p in (folder / "decode-profiles").glob("*.json"))
    project = Project(
        folder,
        manifest,
        timelines,
        discover_analysers(folder),
        profiles,
        readme,
        builtin,
        block_files(folder, raw),
    )
    return project, problems


def load_project(path: str | Path, *, builtin: bool = False) -> Project:
    """Read a project folder. Raises ProjectError (with every problem) when it cannot be loaded cleanly."""
    project, problems = read_project(path, builtin=builtin)
    if problems or project is None:
        raise ProjectError(problems)
    return project


def compatibility(manifest: Manifest, running: str | None = None) -> str | None:
    """None when the running workbench satisfies the manifest's `workbench` range, else why not, in plain words.
    The range is tested against the release part of the version, so `0.1.0.dev0` counts as 0.1.0."""
    if running is None:
        from workbench import __version__ as running
    try:
        spec = SpecifierSet(manifest.workbench)
    except InvalidSpecifier:
        return f"the workbench range {manifest.workbench!r} is not valid"
    if spec.contains(Version(running).base_version):
        return None
    return f"made for workbench {manifest.workbench}, this is {running}"


def builtin_projects() -> list[Project]:
    """The projects that ship with the workbench, by folder name."""
    return [load_project(folder, builtin=True) for folder in sorted(BUILTIN_DIR.iterdir()) if folder.is_dir()]


def snapshot(project: Project) -> dict:
    """What a run keeps of its project: the manifest, the timelines and the SHA-256 of every block file. Later edits
    of the folder never change it."""
    return {
        "schema": 1,
        "path": str(project.dir),
        "builtin": project.builtin,
        "content_hash": project.content_hash,
        "manifest": project.manifest.model_dump(mode="json", exclude_none=True),
        "timelines": {
            key: value.model_dump(mode="json", exclude_none=True) for key, value in project.timelines.items()
        },
        "files": dict(project.files),
    }


def content_hash(project: Project) -> str:
    return project.content_hash
