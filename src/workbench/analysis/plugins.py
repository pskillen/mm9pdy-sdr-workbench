"""Run a project's own analysers (`analysers/<name>.py`) in their own processes. See docs/reference/analyser-contract.md.

The worker never imports project code. For each enabled analyser it copies the file into a scratch directory, hashes
the copy, writes `in.json` and starts `python -I -m workbench.sdk.harness block.py in.json out.json` as a child in its own
process group with:

- a wall-clock timeout (`timeout_s`, default 60, at most 600): SIGTERM, then SIGKILL 3 s later;
- `setrlimit`: address space (`plugin_memory_bytes`, 2 GiB), CPU (timeout + 5 s), open files (256), largest file (64 MB);
- an environment of `PATH`, `HOME` (the scratch directory), `LANG`, `PYTHONHASHSEED=0` and `OMP_NUM_THREADS=1`, so no
  action secret reaches it;
- the scratch directory as its cwd, and stdout and stderr in `rev-N/logs/<name>.log`.

Whatever the child writes is checked again here (`plugin_result.clean_plugin_output`): the child is project code and
could write any file. A crash, a timeout or a bad output is that analyser's `error` or `timeout`; it never changes any
other result. This is robustness, not a sandbox: a plug-in runs as the owner's user and can still read the owner's files.
"""

from __future__ import annotations

import ast
import contextlib
import ctypes
import hashlib
import json
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

from workbench.analysis.plugin_result import check_image, clean_plugin_output, clean_verdict
from workbench.analysis.result import validate
from workbench.store.paths import PathError, inside

DEFAULT_TIMEOUT_S = 60
MAX_TIMEOUT_S = 600
KILL_GRACE_S = 3
LOG_KEEP_BYTES = 256 * 1024
LOG_TAIL_LINES = 40
REFERENCE_MAX_BYTES = 64 * 1024 * 1024
NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
_PAGE_MAX_ERROR = 4000


@dataclass(frozen=True)
class Limits:
    memory_bytes: int = 2 * 2**30
    nofile: int = 256
    fsize_bytes: int = 64 * 2**20
    cpu_margin_s: int = 5


class PluginError(ValueError):
    """The analyser cannot be run at all (a bad reference, a missing file); the message is in plain words."""


@dataclass(frozen=True)
class Block:
    name: str
    path: Path  # the file in the project folder
    version: str | None
    scope: str
    needs: tuple[str, ...]
    lanes: tuple[str, ...]
    sha256: str
    options: dict = field(default_factory=dict)
    timeout_s: float = DEFAULT_TIMEOUT_S
    references: dict[str, str] = field(default_factory=dict)  # name -> project-relative path, as written
    reference_sha256: dict[str, str] = field(default_factory=dict)
    problem: str | None = None  # a reference that cannot be used: the analyser is reported as an error, not run
    entry: str = "analyse"  # "check" for a project's Python test (tests_eval), which gives a verdict, not a result

    def fingerprint(self) -> dict:
        """What `stale` compares a stored result with."""
        return {"version": self.version, "sha256": self.sha256, "references": dict(self.reference_sha256)}


_HASHES: dict[tuple[str, int, int], str] = {}


def _sha256(path: Path) -> str:
    """SHA-256 of a file, remembered by (path, size, mtime) so a request that only compares fingerprints does not read
    a 64 MB reference file again."""
    info = path.stat()
    key = (str(path), info.st_size, info.st_mtime_ns)
    if key in _HASHES:
        return _HASHES[key]
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    if len(_HASHES) > 256:
        _HASHES.clear()
    _HASHES[key] = digest.hexdigest()
    return _HASHES[key]


def _literals(source: str) -> dict:
    """The module-level `VERSION`, `SCOPE`, `NEEDS` and `LANES` of an analyser read without importing it."""
    found: dict = {}
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return found
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in ("VERSION", "SCOPE", "NEEDS", "LANES"):
                    with contextlib.suppress(ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
                        found[target.id] = ast.literal_eval(node.value)
    return found


def resolve_reference(project_dir: Path, relative: str) -> Path:
    """The file a `references` entry names, checked: inside the project folder, no symbolic link on the way, a plain
    file, at most 64 MB. Raises PluginError in plain words. Never follows `..` out of the folder."""
    if not isinstance(relative, str) or not relative or "\0" in relative or Path(relative).is_absolute():
        raise PluginError(f"{relative!r} is not a path inside the project folder")
    try:
        path = inside(project_dir, Path(relative))
    except PathError as error:
        raise PluginError(f"{relative}: {error}") from None
    if not path.is_file():
        raise PluginError(f"{relative} is not a file in the project")
    if path.stat().st_size > REFERENCE_MAX_BYTES:
        raise PluginError(f"{relative} is larger than {REFERENCE_MAX_BYTES // 2**20} MB")
    return path


def read_block(project_dir: Path, name: str, settings: dict | None = None) -> Block:
    """The analyser `analysers/<name>.py` of a project as it is on disk now, with its settings from `project.json`
    (`options`, `timeout_s`, `references`). Raises PluginError when the file or a reference cannot be used."""
    settings = settings or {}
    if not NAME.fullmatch(name):
        raise PluginError(f"{name!r} is not a usable analyser name (lowercase letters, digits and _)")
    try:
        path = inside(project_dir, Path("analysers") / f"{name}.py")
    except PathError as error:
        raise PluginError(f"analysers/{name}.py: {error}") from None
    if not path.is_file():
        raise PluginError(f"analysers/{name}.py is not in the project folder any more")
    literals = _literals(path.read_text(encoding="utf-8", errors="replace"))
    version = literals.get("VERSION")
    needs = literals.get("NEEDS", ["iq"])
    references = settings.get("references") or {}
    hashes: dict[str, str] = {}
    problem = None
    for ref, relative in references.items():
        try:
            hashes[ref] = _sha256(resolve_reference(project_dir, relative))
        except PluginError as error:
            problem = problem or f"reference {ref}: {error}"
    timeout = settings.get("timeout_s") or DEFAULT_TIMEOUT_S
    return Block(
        name=name,
        path=path,
        version=version if isinstance(version, str) else None,
        scope=literals.get("SCOPE", "keyup") if literals.get("SCOPE") in ("keyup", "capture") else "keyup",
        needs=tuple(needs) if isinstance(needs, list | tuple) else ("iq",),
        lanes=tuple(item for item in literals.get("LANES", []) if isinstance(item, str))
        if isinstance(literals.get("LANES", []), list | tuple)
        else (),
        sha256=_sha256(path),
        options=dict(settings.get("options") or {}),
        timeout_s=float(min(MAX_TIMEOUT_S, max(1, timeout))),
        references=dict(references),
        reference_sha256=hashes,
        problem=problem,
    )


def stale(result: dict, current: dict | None) -> str | None:
    """Why a stored result no longer matches the analyser, in plain words, or None. `current` is
    `Block.fingerprint()` of the file as it is now (None when the project folder cannot be read: no verdict)."""
    if not current or result.get("source") != "plugin":
        return None
    if result.get("version") != current.get("version"):
        return f"VERSION changed from {result.get('version')} to {current.get('version')}: re-run this analyser"
    if result.get("sha256") != current.get("sha256"):
        return "file changed but VERSION was not bumped: re-run this analyser"
    for name, digest in (result.get("references") or {}).items():
        if current.get("references", {}).get(name) != digest:
            return f"reference file {name} changed: re-run this analyser"
    return None


def with_stale(result: dict, current: dict | None) -> dict:
    """The result as a reader sees it: `status` becomes "stale" (never a verdict) when it was ok but no longer matches,
    and `stale` carries the reason. The stored result is not changed."""
    reason = stale(result, current)
    if reason is None:
        return result
    return {**result, "status": "stale" if result.get("status") == "ok" else result.get("status"), "stale": reason}


def current_fingerprints(record: dict) -> dict[str, dict] | None:
    """`{name: Block.fingerprint()}` for every analyser the run's project folder holds now, or None when the run has
    no project folder to compare with (so nothing is called stale). Settings come from the run's own snapshot."""
    snap = record.get("project_snapshot")
    if not isinstance(snap, dict) or not isinstance(snap.get("path"), str):
        return None
    folder = Path(snap["path"])
    base = folder / "analysers"
    if not base.is_dir():
        return None
    manifest = snap.get("manifest") if isinstance(snap.get("manifest"), dict) else {}
    settings = manifest.get("analysers") if isinstance(manifest.get("analysers"), dict) else {}
    found: dict[str, dict] = {}
    for path in sorted(base.glob("*.py")):
        if path.name.endswith("_test.py") or path.name.startswith("_") or not NAME.fullmatch(path.stem):
            continue
        with contextlib.suppress(PluginError, OSError):
            found[path.stem] = read_block(folder, path.stem, settings.get(path.stem) or {}).fingerprint()
    return found


# --- running -----------------------------------------------------------------------------------------------------


def _scrubbed_env(home: Path) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(home),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "PYTHONHASHSEED": "0",
        "OMP_NUM_THREADS": "1",
    }


def _limiter(limits: Limits, timeout_s: float) -> Callable[[], None]:
    cpu = int(timeout_s) + limits.cpu_margin_s
    try:
        prctl = ctypes.CDLL(None, use_errno=True).prctl
    except (OSError, AttributeError):
        prctl = None

    def apply() -> None:  # runs in the child between fork and exec
        if prctl is not None:
            prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG: if the worker is killed, so is the analyser
        for which, value in (
            (resource.RLIMIT_AS, limits.memory_bytes),
            (resource.RLIMIT_CPU, cpu),
            (resource.RLIMIT_NOFILE, limits.nofile),
            (resource.RLIMIT_FSIZE, limits.fsize_bytes),
            (resource.RLIMIT_CORE, 0),
        ):
            resource.setrlimit(which, (value, value))  # soft = hard: the plug-in cannot raise them

    return apply


def _become_subreaper() -> None:
    """PR_SET_CHILD_SUBREAPER: a process that outlives its parent (and left the process group with setsid) is handed
    to this process instead of to init, so `kill_descendants` can still find it."""
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL(None, use_errno=True).prctl(36, 1)


def _descendants() -> list[int]:
    """Every process below this one, by parent pid from /proc, whatever session or group it is in."""
    parents: dict[int, int] = {}
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            stat = Path(entry.path, "stat").read_text()
            parents[int(entry.name)] = int(stat.rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
    found: list[int] = []
    queue = [os.getpid()]
    while queue:
        parent = queue.pop()
        for pid, ppid in parents.items():
            if ppid == parent and pid not in found:
                found.append(pid)
                queue.append(pid)
    return found


def kill_descendants(keep: frozenset[int] | set[int] = frozenset()) -> None:
    """SIGKILL everything running below this process except the pids in `keep` (the children it already had), and
    reap it. `run_plugin` passes the children that existed before it started, so a caller that has a server or a browser
    of its own (a test, a future in-process caller) only loses what the plug-in created."""
    for _ in range(3):  # a process can fork between the scan and the kill
        pids = [pid for pid in _descendants() if pid not in keep]
        if not pids:
            return
        for pid in pids:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)
        for pid in pids:
            with contextlib.suppress(ChildProcessError, OSError):
                os.waitpid(pid, 0)


def _stop(process: subprocess.Popen) -> None:
    """SIGTERM the process group, SIGKILL it `KILL_GRACE_S` later."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(KILL_GRACE_S)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def _tail(log: Path, lines: int = LOG_TAIL_LINES) -> str:
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.strip().splitlines()[-lines:])[-_PAGE_MAX_ERROR:]


def _shrink_log(log: Path) -> None:
    with contextlib.suppress(OSError):
        if log.stat().st_size > LOG_KEEP_BYTES:
            data = log.read_bytes()[-LOG_KEEP_BYTES:]
            log.write_bytes(data)


def _describe_exit(code: int, log_tail: str, limits: Limits, timeout_s: float, elapsed_s: float = 0.0) -> str:
    if code < 0:
        signal_number = -code
        name = signal.Signals(signal_number).name if signal_number in signal.valid_signals() else str(signal_number)
        cpu = int(timeout_s) + limits.cpu_margin_s
        if signal_number == signal.SIGXCPU or (signal_number == signal.SIGKILL and elapsed_s >= cpu - 0.5):
            return f"Stopped after using more than {cpu} s of CPU time ({name})"
        if signal_number == signal.SIGKILL:
            return "Killed by SIGKILL (the system's out-of-memory killer, or a kill from outside)"
        if signal_number == signal.SIGXFSZ:
            return f"Stopped for writing a file larger than {limits.fsize_bytes // 2**20} MB"
        return f"The analyser's process was killed by {name}"
    if "MemoryError" in log_tail:
        return f"Ran out of memory (the limit is {limits.memory_bytes // 2**20} MiB)"
    return f"The analyser's process stopped with exit code {code}"


def _result(block: Block, scope: str, context: dict, **parts) -> dict:
    result = {
        "name": block.name,
        "version": block.version or "",
        "sha256": block.sha256,
        "scope": scope,
        "source": "plugin",
        "status": parts.pop("status", "ok"),
        "values": {},
        "units": {},
        "series": [],
        "verdict": None,
        "notes": [],
        "images": [],
        "rev": context.get("rev"),
        "profiles": context.get("profiles", []),
        "references": dict(block.reference_sha256),
    }
    result.update({key: value for key, value in parts.items() if value is not None})
    return validate(result)


ERROR_MAX_CHARS = 4000


def failure(block: Block, scope: str, context: dict, status: str, reason: str) -> dict:
    """An error or timeout result. The reason is cut to `ERROR_MAX_CHARS` (keeping the end, where a traceback says
    what happened), so no analyser can fill every result and every response with text."""
    reason = str(reason)
    if len(reason) > ERROR_MAX_CHARS:
        reason = "..." + reason[-ERROR_MAX_CHARS:]
    if block.entry == "check":
        return {"name": block.name, "status": status, "error": reason, "verdict": None}
    return _result(
        block, scope, context, status=status, error=reason, notes=[f"{block.name}: {reason.splitlines()[0]}"]
    )


def _read_entries(out_json: Path, partial: Path) -> tuple[dict | None, dict[str, dict], dict | None]:
    """(fatal, entries by key-up number or "capture", module meta) from `out.json`, else from the lines the child
    managed to write before it stopped."""
    try:
        body = json.loads(out_json.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - forged JSON can be deep (RecursionError) or huge; any failure is "no out.json"
        body = None
    if isinstance(body, dict):
        if isinstance(body.get("fatal"), str):
            return {"fatal": body["fatal"]}, {}, None
        entries = dict(body["keyups"]) if isinstance(body.get("keyups"), dict) else {}
        if isinstance(body.get("capture"), dict):
            entries["capture"] = body["capture"]
        return None, entries, body.get("module") if isinstance(body.get("module"), dict) else None
    entries = {}
    try:
        lines = partial.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            item = json.loads(line)
        except Exception:  # noqa: BLE001, S112 - cut short by a kill, or hostile (too deep): skip the line
            continue
        if isinstance(item, dict) and "n" in item:
            entries[str(item["n"])] = {key: value for key, value in item.items() if key != "n"}
        elif isinstance(item, dict) and isinstance(item.get("capture"), dict):
            entries["capture"] = item["capture"]
    return None, entries, None


def _store_images(output: dict, out_dir: Path, destination: Path, relative: str) -> list[dict]:
    """Copy a key-up's images into the revision and return them with their revision-relative `path`."""
    stored = []
    for image in output["images"]:
        source = check_image(out_dir, image["file"])
        destination.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination / image["file"])
        stored.append({**image, "path": f"{relative}/{image['file']}"})
    return stored


def run_plugin(
    block: Block,
    run_dir: Path,
    rev_dir: Path,
    keyups: list[dict],
    ctx_base: dict,
    timeout_s: float,
    limits: Limits,
    *,
    iq_path: Path,
    total_samples: int,
    capture: dict | None = None,
    context: dict | None = None,
    progress: Callable[[float], None] | None = None,
    project_dir: Path | None = None,
    check: dict | None = None,
) -> dict:
    """Run one analyser over a job and return `{"scope", "status", "results": {n: result} | {"capture": result},
    "error": str | None, "duration_s"}`. `rev_dir` is the directory the revision is being built in: images go to
    `plugins/<name>/k{nn}/` and the log to `logs/<name>.log` beneath it. Never raises for anything the plug-in does."""
    context = context or {}
    started = time.monotonic()
    scope = block.scope
    wanted = ["capture"] if scope == "capture" else ["run"] if scope == "run" else [str(item["n"]) for item in keyups]
    scratch = rev_dir / ".scratch" / block.name
    shutil.rmtree(scratch, ignore_errors=True)
    out_root = scratch / "out"
    out_root.mkdir(parents=True)
    _become_subreaper()
    existing = frozenset(_descendants())  # not ours to kill
    logs = rev_dir / "logs"
    logs.mkdir(exist_ok=True)
    log = logs / f"{block.name}.log"

    def everything(status: str, reason: str) -> dict:
        return {key: failure(block, scope, context, status, reason) for key in wanted}

    try:
        if block.problem:
            raise PluginError(block.problem)
        if block.references and project_dir is None:
            raise PluginError("This analyser needs project files but the run has no project folder")
        references = {
            name: str(resolve_reference(project_dir, relative)) for name, relative in block.references.items()
        }
        copy = scratch / "block.py"
        shutil.copyfile(block.path, copy)
        sha = _sha256(copy)
        block = replace(block, sha256=sha)  # what actually ran
        in_json, out_json = scratch / "in.json", scratch / "out.json"
        spec = {
            "name": block.name,
            "scope": scope,
            "ctx": {**ctx_base, "options": block.options, "references": references, "out_dir": str(out_root)},
            "iq_path": str(iq_path),
            "total_samples": total_samples,
            "out_root": str(out_root),
            "memory_bytes": limits.memory_bytes,
            "keyups": keyups if scope == "keyup" else [],
            "capture": capture if scope == "capture" else None,
            "entry": block.entry,
            "run": check,
        }
        in_json.write_text(json.dumps(spec), encoding="utf-8")
    except (PluginError, OSError) as error:
        shutil.rmtree(scratch, ignore_errors=True)
        with contextlib.suppress(OSError):
            scratch.parent.rmdir()
        return {"scope": scope, "status": "error", "results": everything("error", str(error)), "error": str(error)}

    timed_out = False
    exit_code = 0
    with log.open("ab") as log_handle:
        process = subprocess.Popen(
            [sys.executable, "-I", "-m", "workbench.sdk.harness", str(copy), str(in_json), str(out_json)],
            cwd=scratch,
            env=_scrubbed_env(scratch),
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            preexec_fn=_limiter(limits, timeout_s),  # noqa: PLW1509 - the worker has no threads at this point
        )
        deadline = started + timeout_s
        partial = out_json.with_name("out.json.partial")
        while True:
            try:
                exit_code = process.wait(timeout=1.0)
                break
            except subprocess.TimeoutExpired:
                if progress is not None:
                    done = _count_lines(partial)
                    progress(done / max(1, len(wanted)))
                if time.monotonic() > deadline:
                    timed_out = True
                    _stop(process)
                    exit_code = process.returncode
                    break
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)  # anything the analyser left running in its group
        kill_descendants(existing)  # and anything that left the group with setsid
    _shrink_log(log)
    log_tail = _tail(log)
    try:
        return _finish(
            block,
            scope,
            context,
            wanted,
            out_root,
            out_json,
            rev_dir,
            scratch,
            log_tail,
            exit_code,
            timed_out,
            timeout_s,
            limits,
            started,
        )
    except Exception as error:  # noqa: BLE001 - nothing the plug-in wrote may stop the analysis
        reason = f"The result could not be read: {type(error).__name__}"
        shutil.rmtree(scratch, ignore_errors=True)
        return {"scope": scope, "status": "error", "results": everything("error", reason), "error": reason}


OUT_MAX_BYTES = 64 * 1024 * 1024  # everything an analyser may leave in its ctx.out_dir directories, in all
OUT_MAX_FILES = 2000


def _out_usage(out_root: Path) -> tuple[int, int]:
    files = size = 0
    for path in out_root.rglob("*"):
        files += 1
        with contextlib.suppress(OSError):
            size += path.lstat().st_size
        if files > OUT_MAX_FILES:
            break
    return files, size


def _finish(
    block,
    scope,
    context,
    wanted,
    out_root,
    out_json,
    rev_dir,
    scratch,
    log_tail,
    exit_code,
    timed_out,
    timeout_s,
    limits,
    started,
) -> dict:
    def everything(status: str, reason: str) -> dict:
        return {key: failure(block, scope, context, status, reason) for key in wanted}

    results: dict[str, dict] = {}
    fatal, entries, _meta = _read_entries(out_json, out_json.with_name("out.json.partial"))
    files, size = _out_usage(out_root)
    if files > OUT_MAX_FILES or size > OUT_MAX_BYTES:
        reason = f"It wrote too much to ctx.out_dir (limits: {OUT_MAX_FILES} files, {OUT_MAX_BYTES // 2**20} MB in all)"
        fatal = {"fatal": reason}
    if fatal is not None:
        reason = fatal["fatal"]
        results = everything("error", reason)
        status, error = "error", reason
    else:
        if timed_out:
            gap = f"Took longer than {int(timeout_s)} s and was stopped"
            missing = ("timeout", gap)
        elif exit_code != 0:
            missing = ("error", _describe_exit(exit_code, log_tail, limits, timeout_s, time.monotonic() - started))
        else:
            missing = ("error", "The analyser finished without giving a result")
        for key in wanted:
            entry = entries.get(key)
            results[key] = (
                _accept(block, scope, context, key, entry, out_root, rev_dir)
                if isinstance(entry, dict)
                else failure(block, scope, context, missing[0], missing[1] + (f"\n{log_tail}" if log_tail else ""))
            )
        bad = [item["status"] for item in results.values() if item["status"] != "ok"]
        status = "ok" if not bad else ("timeout" if "timeout" in bad and "error" not in bad else "error")
        error = None if not bad else next(item["error"] for item in results.values() if item["status"] != "ok")
    shutil.rmtree(scratch, ignore_errors=True)
    with contextlib.suppress(OSError):
        scratch.parent.rmdir()
    return {
        "scope": scope,
        "status": status,
        "results": results,
        "error": error,
        "duration_s": round(time.monotonic() - started, 2),
    }


def _count_lines(path: Path) -> int:
    try:
        return path.read_bytes().count(b"\n")
    except OSError:
        return 0


def _accept(block: Block, scope: str, context: dict, key: str, entry: dict, out_root: Path, rev_dir: Path) -> dict:
    """One key-up's (or the capture's) entry from the child, checked again here and turned into a stored result."""
    if entry.get("status") != "ok":
        reason = entry.get("error")
        return failure(block, scope, context, "error", reason if isinstance(reason, str) and reason else "It failed")
    if block.entry == "check":
        try:
            output = entry.get("output")
            found = clean_verdict(output.get("verdict") if isinstance(output, dict) else None)
        except Exception as error:  # noqa: BLE001 - the entry is the child's: any way it can break is a refusal
            return failure(block, scope, context, "error", f"The verdict was refused: {error}")
        if found is None:
            return failure(block, scope, context, "error", "check() returned nothing; return verdict(status, reason)")
        return {"name": block.name, "status": "ok", "verdict": found}
    folder_name = "capture" if key == "capture" else f"k{int(key):02d}"
    try:
        folder = inside(out_root, Path(folder_name))
        output = clean_plugin_output(entry.get("output"), folder)
        relative = f"plugins/{block.name}/{folder_name}"
        images = _store_images(output, folder, rev_dir / relative, relative)
        parts = {**output, "images": images}
        return _result(block, scope, context, **parts)
    except Exception as error:  # noqa: BLE001 - the entry is the child's: any way it can break is a refusal
        if isinstance(error, ValueError | PathError | OSError):
            return failure(block, scope, context, "error", f"The result was refused: {error}")
        return failure(block, scope, context, "error", f"The result was refused ({type(error).__name__})")


# --- storing -----------------------------------------------------------------------------------------------------


def write_results(rev_dir: Path, block: Block, run: dict, *, siblings: dict | None = None) -> dict:
    """Write an analyser's results into the revision being built: `plugins/<name>.json` holds a light result per key-up
    (`{"keyups": {n: ...}}`, or `{"capture": ...}`) and the whole result sits in `plugins/<name>/k{nn}.json`, like the
    four-level FSK built-ins', so the shared file stays small however many key-ups there are. Returns the summary row."""
    folder = rev_dir / "plugins"
    folder.mkdir(exist_ok=True)
    (folder / block.name).mkdir(exist_ok=True)
    light: dict[str, dict] = {}
    for key, result in run["results"].items():
        if result["status"] != "ok":
            light[key] = result
            continue
        part = "capture" if key == "capture" else f"k{int(key):02d}"
        name = f"plugins/{block.name}/{part}.json"
        (rev_dir / name).write_text(json.dumps(result), encoding="utf-8")
        trimmed = {k: v for k, v in result.items() if k not in ("series", "table", "density")}
        light[key] = {**trimmed, "series": [], "series_file": name}
    if siblings is not None:
        light = siblings | light
    body = {"capture": light["capture"]} if "capture" in light else {"keyups": light}
    (folder / f"{block.name}.json").write_text(json.dumps(body), encoding="utf-8")
    row = {
        "status": run["status"],
        "version": block.version,
        "scope": run["scope"],
        "ok": 0,
        "errors": 0,
        "timeouts": 0,
        "lanes": list(block.lanes),
        "stale": None,
    }
    if siblings is not None:
        return summarize_keyups(row, light)
    counts = _result_counts(light)
    row.update(status=run["status"], ok=counts["ok"], errors=counts["error"], timeouts=counts["timeout"])
    if run.get("error"):
        row["error"] = run["error"].splitlines()[0][:300]
    return row


def _result_counts(results: dict) -> dict:
    counts = {"ok": 0, "error": 0, "timeout": 0}
    for result in results.values():
        status = result["status"]
        counts[status] = counts.get(status, 0) + 1
    return counts


def summarize_keyups(row: dict, results: dict) -> dict:
    """Summarize a per-key-up file with results possibly produced by different versions of the analyser."""
    counts = _result_counts(results)
    status = "error" if counts["error"] else "timeout" if counts["timeout"] else "ok"
    summary = {key: value for key, value in row.items() if key != "error"}
    summary.update(status=status, ok=counts["ok"], errors=counts["error"], timeouts=counts["timeout"])
    if status != "ok":
        reason = next((item.get("error") for item in results.values() if item["status"] != "ok"), None)
        if reason:
            summary["error"] = reason.splitlines()[0][:300]
    return summary


# --- self-tests --------------------------------------------------------------------------------------------------

SELFTEST_TIMEOUT_S = 120


def selftest_file(data_dir: Path, project_id: str) -> Path:
    return inside(data_dir, Path("selftest") / f"{project_id}.json")


def load_selftest(data_dir: Path, project_id: str) -> dict:
    """The last `sdr-workbench selftest` record of a project: `{analyser: {status, ran_at, version, sha256,
    output_tail}}`, or `{}` when it has not been run (or the file is unreadable)."""
    try:
        body = json.loads(selftest_file(data_dir, project_id).read_text(encoding="utf-8"))
    except (OSError, ValueError, PathError):
        return {}
    return body if isinstance(body, dict) else {}


def run_selftest(
    project_dir: Path,
    name: str,
    *,
    settings: dict | None = None,
    builtin_options: dict | None = None,
    timeout_s: float = SELFTEST_TIMEOUT_S,
    limits: Limits | None = None,
) -> dict:
    """Run `analysers/<name>_test.py` (stdlib `unittest`, built on `workbench.sdk.synthetic`) in its own process with the
    harness's limits and environment, no dongle and no run. Returns `{status, ran_at, version, sha256, output_tail}`
    where status is "pass", "fail", "timeout" or "none" (there is no test file). `settings` is the analyser's block of
    `project.json` (`references`): the test process is told the project folder and the checked reference paths, so
    `synthetic.make_keyup` gives it the same `ctx.reference(name)` and `ctx.project_dir` a run does."""
    limits = limits or Limits()
    record: dict = {"status": "none", "ran_at": datetime.now(UTC).isoformat(timespec="seconds")}
    try:
        block = read_block(project_dir, name, settings)
    except PluginError as error:
        return {**record, "status": "fail", "version": None, "sha256": None, "output_tail": str(error)}
    record |= {"version": block.version, "sha256": block.sha256}
    try:
        test = inside(project_dir, Path("analysers") / f"{name}_test.py")
    except PathError:
        return {**record, "output_tail": ""}
    if not test.is_file():
        return {**record, "output_tail": ""}
    record["test_sha256"] = _sha256(test)
    if block.problem:
        return {**record, "status": "fail", "output_tail": block.problem}
    references = {ref: str(resolve_reference(project_dir, relative)) for ref, relative in block.references.items()}
    with tempfile.TemporaryDirectory(prefix="workbench-selftest-") as scratch:
        env = _scrubbed_env(Path(scratch))
        env["WORKBENCH_SELFTEST"] = json.dumps(
            {
                "project_dir": str(project_dir),
                "references": references,
                "options": block.options,
                "builtin_options": builtin_options or {},
            }
        )
        out = Path(scratch) / "output.txt"
        with out.open("wb") as handle:
            process = subprocess.Popen(
                [sys.executable, "-I", "-B", "-m", "workbench.sdk.selftest", str(test)],
                cwd=scratch,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                preexec_fn=_limiter(limits, timeout_s),  # noqa: PLW1509
            )
            try:
                code = process.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                _stop(process)
                code = None
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGKILL)
        tail = _tail(out)
    status = "timeout" if code is None else "pass" if code == 0 else "fail"
    if status == "timeout":
        tail = f"Took longer than {int(timeout_s)} s and was stopped\n{tail}".strip()
    return {**record, "status": status, "output_tail": tail}
