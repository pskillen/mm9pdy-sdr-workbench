"""Immutable analysis revisions: `<run>/analysis/rev-<N>/`, written to a temp dir and renamed into place."""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

from workbench.analysis.keyup_edits import KeyupEdits
from workbench.store.paths import inside
from workbench.store.runs import write_json

KEEP = 2
_REV = re.compile(r"rev-(\d+)")


def analysis_dir(run_dir: Path) -> Path:
    return inside(run_dir, Path("analysis"))


def rev_dir(run_dir: Path, rev: int) -> Path:
    return inside(run_dir, Path("analysis") / f"rev-{int(rev)}")


def _existing(run_dir: Path) -> list[int]:
    root = analysis_dir(run_dir)
    if not root.is_dir():
        return []
    found = []
    for entry in root.iterdir():
        match = _REV.fullmatch(entry.name)
        if match and entry.is_dir() and not entry.is_symlink():
            found.append(int(match.group(1)))
    return sorted(found)


def _read_run(run_dir: Path) -> dict:
    return json.loads((run_dir / "run.json").read_text(encoding="utf-8"))


def current(run_dir: Path) -> int | None:
    """The revision `run.json` points at, or None before the first analysis."""
    try:
        rev = _read_run(run_dir).get("analysis", {}).get("current_rev")
    except (OSError, ValueError):
        return None
    return rev if type(rev) is int and rev_dir(run_dir, rev).is_dir() else None


def next_rev(run_dir: Path) -> int:
    try:
        pointed = _read_run(run_dir).get("analysis", {}).get("current_rev") or 0
    except (OSError, ValueError):
        pointed = 0
    return max([pointed, *_existing(run_dir)]) + 1


def begin_rev(run_dir: Path, rev: int) -> Path:
    """Make the empty staging directory for rev-N, removing leftovers of a killed worker first.

    Files that must live inside the revision but are too big to hold in memory (audio clips) are written into it
    while the analysis runs; `write_rev(..., staging=<this>)` adds the JSON and renames it into place."""
    root = analysis_dir(run_dir)
    root.mkdir(exist_ok=True)
    for stale in root.glob(".rev-*.tmp"):
        shutil.rmtree(stale, ignore_errors=True)
    if rev_dir(run_dir, rev).exists():
        raise FileExistsError(f"Revision {rev} already exists")
    temporary = root / f".rev-{int(rev)}.tmp"
    temporary.mkdir()
    return temporary


class Staging:
    """The staging directory for rev-N, made on first use so a worker killed before it needs one leaves nothing."""

    def __init__(self, run_dir: Path, rev: int):
        self.run_dir, self.rev = run_dir, rev
        self._path: Path | None = None

    def copy_from(self, base_rev: int) -> None:
        """Copy the pinned revision into staging using independent files."""
        source = rev_dir(self.run_dir, base_rev)

        def ignore(folder, names):
            if any((Path(folder) / name).is_symlink() for name in names):
                raise ValueError("The base revision contains a symbolic link.")
            return {".scratch"} & set(names)

        shutil.copytree(source, self.path, dirs_exist_ok=True, ignore=ignore)

    def discard(self) -> None:
        if self._path is not None:
            shutil.rmtree(self._path, ignore_errors=True)

    @property
    def path(self) -> Path:
        if self._path is None:
            self._path = begin_rev(self.run_dir, self.rev)
        return self._path


def write_rev(
    run_dir: Path,
    rev: int,
    files: dict[str, object],
    *,
    provisional: bool,
    upto_bytes: int | None,
    staging: Staging | None = None,
) -> Path:
    """Write `files` (name -> JSON-able object) as rev-N. Leftover temp dirs from a killed worker are removed first.

    The directory only appears once complete (a rename), so a reader never sees half a revision.
    """
    temporary = (staging or Staging(run_dir, rev)).path
    final = rev_dir(run_dir, rev)
    if final.exists():
        shutil.rmtree(temporary, ignore_errors=True)
        raise FileExistsError(f"Revision {rev} already exists")
    try:
        for name, body in files.items():
            if "/" in name or name.startswith("."):
                raise ValueError("Invalid revision file name")
            write_json(temporary / name, body)
        (temporary / "meta.json").write_text(
            json.dumps({"rev": rev, "provisional": provisional, "upto_bytes": upto_bytes}), encoding="utf-8"
        )
        os.rename(temporary, final)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return final


def analysis_block(run_dir: Path, rev: int, *, provisional: bool, upto_bytes: int | None, threshold_db: float) -> dict:
    """The `run.json` `analysis` object after `rev` becomes current."""
    try:
        old = _read_run(run_dir).get("analysis", {})
    except (OSError, ValueError):
        old = {}
    entry = {
        "rev": rev,
        "provisional": provisional,
        "upto_bytes": upto_bytes,
        "threshold_db": threshold_db,
        "created": datetime.now(UTC).isoformat(),
    }
    revs = [r for r in old.get("revs", []) if r.get("rev") != rev][-(KEEP - 1) :] + [entry]
    return {
        "current_rev": rev,
        "revs": revs,
        "provisional": provisional,
        "upto_bytes": upto_bytes,
        "threshold_db": threshold_db,
    }


def point_run_json(run_dir: Path, block: dict, *, edits: KeyupEdits | None = None) -> None:
    """Point `run.json` at a new revision (atomic replace of the whole file)."""
    record = _read_run(run_dir)
    record["analysis"] = block
    if edits is not None:
        edits.write_to(record)
    write_json(run_dir / "run.json", record)


def prune(run_dir: Path, keep: int = KEEP, *, published: list[int] | None = None) -> list[int]:
    """Delete all but the newest `keep` revisions. Call only after the newer one is written and pointed at."""
    revs = _existing(run_dir)
    retained = (revs if published is None else published)[-keep:]
    removed = [rev for rev in revs if rev not in retained]
    for rev in removed:
        shutil.rmtree(rev_dir(run_dir, rev), ignore_errors=True)
    return removed
