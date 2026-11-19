from copy import deepcopy


class StateStore:
    """Revisioned state owned by the hub's event loop."""

    def __init__(self, **parts: dict):
        self._parts = {name: {"rev": 1, "value": deepcopy(value)} for name, value in parts.items()}
        self._dirty: set[str] = set()

    def set(self, name: str, value: dict) -> bool:
        previous = self._parts.get(name)
        if previous is not None and previous["value"] == value:
            return False
        revision = 1 if previous is None else previous["rev"] + 1
        self._parts[name] = {"rev": revision, "value": value}
        self._dirty.add(name)
        return True

    def snapshot(self) -> dict:
        return self._parts.copy()

    def take_changes(self) -> dict:
        changes = {name: self._parts[name] for name in self._dirty}
        self._dirty.clear()
        return changes
