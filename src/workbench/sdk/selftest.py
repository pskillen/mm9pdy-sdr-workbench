"""Run one analyser's self-test: `python -I -m workbench.sdk.selftest <analysers/name_test.py>`.

It is `python -m unittest` for one file, with the file's own folder on `sys.path` so the test can `import name` (the
`-I` flag that keeps the user's environment out also keeps the current folder out). Exit 0 when every test passes, 1
when one fails or the file holds none, 2 for a usage error. `sdr-workbench selftest` starts one of these per analyser.
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or not args[0].endswith("_test.py"):
        print("usage: python -I -m workbench.sdk.selftest <analysers/name_test.py>", file=sys.stderr)
        return 2
    path = Path(args[0]).resolve()
    analyser = path.stem.removesuffix("_test")
    # `main` may run inside another process's interpreter (the tests call it directly), so whatever it puts on
    # `sys.path` and in `sys.modules` is put back afterwards: an analyser named `random` must not stay `random`.
    saved_path = list(sys.path)
    saved_modules = {name: sys.modules.get(name) for name in (analyser, path.stem)}
    sys.path.insert(0, str(path.parent))
    try:
        return _run(path, analyser)
    finally:
        sys.path[:] = saved_path
        for name, module in saved_modules.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


def _run(path: Path, analyser: str) -> int:
    try:
        if analyser in sys.modules:
            # The analyser is named like a module that is already imported (`random`): load the project's file by path
            # under that name, so the test's own `import <name>` gets it, not the other module.
            spec = importlib.util.spec_from_file_location(analyser, path.parent / f"{analyser}.py")
            if spec is not None and spec.loader is not None:
                module = importlib.util.module_from_spec(spec)
                sys.modules[analyser] = module
                spec.loader.exec_module(module)
        suite = unittest.defaultTestLoader.loadTestsFromName(path.stem)
    except (ImportError, SyntaxError, OSError) as error:
        print(f"Could not load {path.name}: {type(error).__name__}: {error}")
        return 1
    if suite.countTestCases() == 0:
        print(f"{path.name} holds no unittest tests")
        return 1
    result = unittest.TextTestRunner(stream=sys.stdout, verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
