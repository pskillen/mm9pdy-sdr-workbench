from pathlib import Path


class PathError(ValueError):
    pass


def inside(root: Path, path: Path) -> Path:
    """Resolve a path below the root without following symlinks inside it."""
    target = root.absolute() / path
    try:
        relative = target.relative_to(root.absolute())
    except ValueError:
        raise PathError("Path is outside its root") from None

    base = root.resolve()
    current = base
    for part in relative.parts:
        current = current.parent if part == ".." else current / part
        if not current.is_relative_to(base):
            raise PathError("Path is outside its root")
        if current.is_symlink():
            raise PathError("Symbolic links are not allowed")
    return current
