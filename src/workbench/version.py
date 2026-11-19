import subprocess
from pathlib import Path

from workbench import __version__


def _git_sha() -> str | None:
    try:
        root = Path(__file__).resolve().parents[2]
        if not (root / ".git").exists():
            return None
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=root, capture_output=True, text=True, timeout=2, check=True
        )
        return result.stdout.strip() or None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


_GIT_SHA = _git_sha()


def describe() -> dict:
    return {"version": __version__, "git_sha": _GIT_SHA}
