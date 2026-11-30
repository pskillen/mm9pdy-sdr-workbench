"""Shared helpers for the project tests: the example projects and a way to copy and change one."""

import json
import shutil
from pathlib import Path

PROJECTS = Path(__file__).parent / "fixtures" / "projects"
UV5R = PROJECTS / "uv5r-mini-messaging"
DM32 = PROJECTS / "dm32-m17-rx"
BROKEN = PROJECTS / "broken"
MIC_GAIN = PROJECTS / "mic-gain-ab"


def copy_project(source: Path, target: Path) -> Path:
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"))
    return target


def edit_manifest(folder: Path, change) -> dict:
    """Load `project.json`, let `change(manifest)` edit it in place, write it back and return it."""
    path = folder / "project.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    change(manifest)
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def edit_json(path: Path, change) -> dict:
    body = json.loads(path.read_text(encoding="utf-8"))
    change(body)
    path.write_text(json.dumps(body, indent=2), encoding="utf-8")
    return body
