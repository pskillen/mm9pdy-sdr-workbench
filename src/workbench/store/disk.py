import os
import stat
from pathlib import Path

OVERHEAD_BYTES = 2_000_000


class DiskCapError(ValueError):
    pass


def predict(sample_rate: int, seconds: int) -> int:
    return sample_rate * 2 * seconds + OVERHEAD_BYTES


def ensure_room(need: int, *, cap: int, used: int, free_bytes: int | None = None) -> None:
    if need > cap - used:
        raise DiskCapError("Recording disk cap reached. Free some room or raise the cap.")
    if free_bytes is not None and need > free_bytes:
        raise DiskCapError("Not enough free disk space to record.")


def usage_by_project(runs_root: Path) -> dict[str, int]:
    usage = {}
    if runs_root.is_symlink() or not runs_root.is_dir():
        return usage
    for project in runs_root.iterdir():
        if project.is_symlink() or not project.is_dir():
            continue
        total = 0
        for directory, _, files in os.walk(project):
            for name in files:
                try:
                    info = (Path(directory) / name).lstat()
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(info.st_mode):
                    total += info.st_size
        usage[project.name] = total
    return usage
