from pathlib import Path


def inside(root: Path, path: Path) -> Path:
    """Resolve a path and reject it if it escapes the root."""
    target = (root / path).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ValueError("Path is outside its root")
    return target
