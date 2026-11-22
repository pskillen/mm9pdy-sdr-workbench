"""What the Project view needs beyond the manifest: where decode profiles come from, the `files/` listing, which
action environment names are set (never their values), the built-in analysers, and rendered Markdown."""

from __future__ import annotations

import os
import re
from pathlib import Path

from workbench import markdown
from workbench.profiles import BUILTIN_DIR as BUILTIN_PROFILES
from workbench.profiles import load_profile
from workbench.project import Project, read_text_limited
from workbench.store.paths import PathError, inside

BUILTIN_ANALYSERS = Path(__file__).resolve().parents[1] / "analysis" / "builtins"
DOC_LIMIT = 200_000
FILES_LIMIT = 500
_NAME = re.compile(r"[a-z][a-z0-9_]*")
_TITLE = re.compile(r"#\s+(\S+)\s+(\S+)")


def selftest_record(record: dict | None, sha256: str | None, version: str | None) -> dict | None:
    """An analyser's last `sdr-workbench selftest` record for the Project view, or None when it was never run.
    `outdated` is true when the analyser's file or VERSION is not the one the test ran against."""
    if not isinstance(record, dict) or record.get("status") not in ("pass", "fail", "timeout", "none"):
        return None
    return {
        "status": record["status"],
        "ran_at": record.get("ran_at"),
        "version": record.get("version"),
        "output_tail": str(record.get("output_tail") or "")[-4000:],
        "outdated": record.get("sha256") != sha256 or record.get("version") != version,
    }


def builtin_analysers() -> list[dict]:
    """The analysers that ship with the workbench: name, version, scope and the sidecar to render."""
    rows = []
    for doc in sorted(BUILTIN_ANALYSERS.glob("*.md")):
        text = doc.read_text(encoding="utf-8")
        title = _TITLE.match(text)
        scope = "capture" if "Capture scope" in text[:400] else "key-up"
        rows.append(
            {"name": doc.stem, "version": title.group(2) if title else None, "scope": scope, "builtin": doc.stem}
        )
    return rows


def render_builtin(name: str) -> str | None:
    if not _NAME.fullmatch(name or ""):
        return None
    try:
        path = inside(BUILTIN_ANALYSERS, Path(f"{name}.md"))
        return markdown.render(path.read_text(encoding="utf-8")[:DOC_LIMIT])
    except (OSError, PathError):
        return None


def render_project_doc(project: Project, relative: str) -> str | None:
    """The rendered `.md` at `relative` inside the project folder, or None when it is not there or not allowed."""
    if not relative or not relative.endswith(".md") or "\x00" in relative or Path(relative).is_absolute():
        return None
    text = read_text_limited(project.dir, relative, DOC_LIMIT)
    return None if text is None else markdown.render(text)


def decode_profile_rows(project: Project, data_dir: Path) -> list[dict]:
    """Each decode profile the manifest names, where it resolves from and its status."""
    rows = []
    for ref in project.manifest.decode_profiles:
        source, status, problem = "missing", None, None
        for label, folder in (
            ("project", project.dir / "decode-profiles"),
            ("shared", data_dir / "decode-profiles"),
            ("built-in", BUILTIN_PROFILES),
        ):
            path = folder / f"{ref}.json"
            if path.is_file() and not path.is_symlink():
                source = label
                try:
                    status = load_profile(path).status
                except Exception as error:  # noqa: BLE001 - shown in plain words, never a traceback
                    problem = str(error)[:200]
                break
        rows.append({"ref": ref, "source": source, "status": status, "problem": problem})
    return rows


def env_status(project: Project) -> dict[str, bool]:
    """For every environment name any action lists: whether the server's environment has it. Never the value."""
    names = {name for action in project.manifest.actions.values() for name in action.env}
    return {name: bool(os.environ.get(name)) for name in sorted(names)}


def file_listing(project: Project) -> dict:
    """The `files/` folder: relative path and size of each regular file, symlinks left out. Bounded."""
    root = project.dir / "files"
    rows: list[dict] = []
    truncated = False
    if root.is_dir() and not root.is_symlink():
        for path in sorted(root.rglob("*")):
            if len(rows) >= FILES_LIMIT:
                truncated = True
                break
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                rows.append({"path": path.relative_to(project.dir).as_posix(), "bytes": path.stat().st_size})
            except OSError:
                continue
    return {"present": root.is_dir(), "files": rows, "truncated": truncated}
