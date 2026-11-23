"""The plug-in's process: `python -I -m workbench.sdk.harness <block.py> <in.json> <out.json>`.

The parent (`workbench.analysis.plugins`) starts one of these per analyser per job, with limits, a scrubbed environment
and a scratch directory as cwd. It loads the analyser file by path, checks its `VERSION`, `SCOPE`, `NEEDS` and `LANES`,
builds the inputs from `in.json`, calls `analyse` once per key-up (or once for the capture), checks each output against
the contract and writes the answers.

Results go two places. Each finished key-up is appended to `<out.json>.partial` (one JSON object per line) at once, so a
timeout or a crash keeps everything finished before it. At the end `out.json` holds all of them:
`{"module": {...}, "keyups": {"1": {"status": "ok", "output": {...}}, "2": {"status": "error", "error": "..."}}}`
or `{"module": {...}, "capture": {...}}` for capture scope, or `{"fatal": "reason"}` when the file could not be loaded.
A key-up that raises is that key-up's error; the others carry on.

`in.json`: `{"name", "scope", "ctx": {...}, "iq_path", "total_samples", "out_root", "memory_bytes", "keyups": [...],
"capture": {...}}`; see `workbench.analysis.plugins.build_input`.

Nothing here prints to stdout except what the analyser prints itself; the parent keeps it in the revision's log.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import os
import sys
import traceback
from collections.abc import Callable
from pathlib import Path

import numpy as np

from workbench.analysis.keyup_audio import load_span
from workbench.analysis.plugin_result import clean_plugin_output, clean_verdict
from workbench.analysis.stream import CONTEXT_WINDOWS, window_raw
from workbench.dsp import core
from workbench.sdk.run import Run, keyup_from_record
from workbench.sdk.types import AUDIO_RATE, IQ_MAX_SAMPLES, Capture, Context, Keyup, SdkError, chunk_samples

NEEDS_ALLOWED = ("iq", "audio")
SCOPES = ("keyup", "capture")


class Fatal(Exception):
    """The file cannot be used at all (a missing module, a missing VERSION): the whole job is an error."""


def load_block(path: Path, entry: str = "analyse"):
    """Import the analyser file and check its attributes. Returns `(module, meta)`. With `entry="check"` the file is a
    project's Python test instead: `SCOPE` is "keyup" or "run", `NEEDS` names analysers and `check(keyup, run)` is
    the function."""
    spec = importlib.util.spec_from_file_location("workbench_plugin", path)
    if spec is None or spec.loader is None:
        raise Fatal("The file could not be loaded as Python")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except ModuleNotFoundError as error:
        raise Fatal(f"missing module {error.name}: it is not installed in the workbench's Python") from None
    except ImportError as error:
        raise Fatal(f"could not import: {error}") from None
    except SyntaxError as error:
        raise Fatal(f"syntax error on line {error.lineno}: {error.msg}") from None
    except Exception as error:  # noqa: BLE001 - the file's own top-level code failed
        tail = traceback.format_exception(error)[-4:]
        raise Fatal("the file failed on load: " + "".join(tail).strip()) from None
    version = getattr(module, "VERSION", None)
    if not isinstance(version, str) or not version.strip() or len(version) > 40:
        raise Fatal('VERSION must be a short string such as "1.0.0"')
    scope = getattr(module, "SCOPE", "keyup")
    if entry == "check":
        if scope not in ("keyup", "run"):
            raise Fatal('SCOPE must be "keyup" or "run"')
        needs = getattr(module, "NEEDS", [])
        if not isinstance(needs, list | tuple) or not all(isinstance(item, str) for item in needs):
            raise Fatal("NEEDS must be a list of analyser names")
        if not callable(getattr(module, "check", None)):
            raise Fatal("The file has no check(keyup, run) function")
        return module, {"version": version, "scope": scope, "needs": list(needs), "lanes": []}
    if scope not in SCOPES:
        raise Fatal('SCOPE must be "keyup" or "capture"')
    needs = getattr(module, "NEEDS", ["iq"])
    if not isinstance(needs, list | tuple) or any(item not in NEEDS_ALLOWED for item in needs):
        raise Fatal('NEEDS must be a list holding "iq" and/or "audio"')
    lanes = getattr(module, "LANES", [])
    if not isinstance(lanes, list | tuple) or not all(isinstance(item, str) for item in lanes):
        raise Fatal("LANES must be a list of series names")
    if not callable(getattr(module, "analyse", None)):
        raise Fatal("The file has no analyse(keyup, ctx) function")
    meta = {"version": version, "scope": scope, "needs": list(needs), "lanes": list(lanes)}
    return module, meta


def _read_raw(path: Path, total: int) -> Callable[[int, int], np.ndarray]:
    """`read(start, stop)`: the raw bytes of samples [start, stop) as a read-only memmap of just that slice, so the
    address space this process uses never depends on the size of the capture."""

    def read(start: int, stop: int) -> np.ndarray:
        if not 0 <= start <= stop <= total:
            raise SdkError(f"samples {start} to {stop} are outside the capture's {total}")
        if stop == start:
            return np.zeros(0, np.uint8)
        return np.memmap(path, dtype=np.uint8, mode="r", offset=2 * start, shape=(2 * (stop - start),))

    return read


def _chunks(read, lo: int, hi: int, seconds: float, rate: int, offset_hz: float):
    step = chunk_samples(seconds, rate)
    for start in range(lo, hi, step):
        stop = min(hi, start + step)
        yield core._complex_from(np.asarray(read(start, stop)), start, rate, offset_hz)


def build_keyup(record: dict, wide: dict, needs: tuple[str, ...]) -> Keyup:
    rate, offset_hz = wide["sample_rate"], wide["offset_hz"]
    read = wide["read"]
    seg_start, seg_end = record["segment"]
    win = window_raw(rate)
    w0, w1 = record["w0"], record["w1"]
    lo_w, hi_w = max(0, w0 - CONTEXT_WINDOWS), min(record["nwin_seg"], w1 + CONTEXT_WINDOWS)
    lo, hi = seg_start + lo_w * win, min(seg_end, seg_start + hi_w * win)
    core_span = (seg_start + w0 * win - lo, min(seg_end, seg_start + w1 * win) - lo)

    def iq() -> np.ndarray:
        if hi - lo > IQ_MAX_SAMPLES:
            raise SdkError(
                f"This key-up is {(hi - lo) / rate:.0f} s ({hi - lo} samples), too long for keyup.iq "
                f"(the limit is {IQ_MAX_SAMPLES}). Use keyup.iq_chunks(seconds)"
            )
        return core._complex_from(np.asarray(read(lo, hi)), lo, rate, offset_hz)

    def audio() -> np.ndarray:
        loaded = load_span(read, rate, offset_hz, (seg_start, seg_end), record["nwin_seg"], w0, w1)
        return loaded.freq

    keyup = Keyup(
        n=record["n"],
        t0=record["t0"],
        t1=record["t1"],
        tags=record.get("tags") or {},
        step=record.get("step"),
        marker=record.get("marker"),
        input=record.get("input") or {},
        values=record.get("values") or {},
        core=core_span,
        audio_core=(0, 0),
        needs=needs,
        _iq_u8=lambda: read(lo, hi),
        _iq=iq,
        _chunks=lambda seconds: _chunks(read, lo, hi, seconds, rate, offset_hz),
        _audio=audio,
    )
    # `audio_core` is known without demodulating: the same window arithmetic `load_span` does.
    a0 = (w0 - lo_w) * (AUDIO_RATE // 100)
    keyup.audio_core = (a0, a0 + (w1 - w0) * (AUDIO_RATE // 100))
    return keyup


def build_capture(spec: dict, wide: dict) -> Capture:
    rate, offset_hz, total = wide["sample_rate"], wide["offset_hz"], spec["total_samples"]
    read = wide["read"]
    return Capture(
        keyups=spec["keyups"],
        iq_path=Path(spec["iq_path"]),
        total_samples=total,
        sample_rate=rate,
        offset_hz=offset_hz,
        values=spec.get("values") or {},
        _chunks=lambda seconds: _chunks(read, 0, total, seconds, rate, offset_hz),
        _slice=lambda start, stop: core._complex_from(np.asarray(read(start, stop)), start, rate, offset_hz),
    )


def _tail(error: BaseException, lines: int = 6) -> str:
    """The analyser's own lines of the traceback (the harness's frames are noise) and the exception, at most `lines`
    lines. The file is shown as its project name, not the scratch copy's path."""
    frames = [frame for frame in traceback.extract_tb(error.__traceback__) if frame.filename.endswith("block.py")]
    if not frames:
        return "\n".join("".join(traceback.format_exception(error)).strip().splitlines()[-lines:])
    out = []
    for frame in frames:
        out.append(f"{_NAME[0]}.py line {frame.lineno}, in {frame.name}")
        if frame.line:
            out.append(f"    {frame.line}")
    out.extend("".join(traceback.format_exception_only(error)).strip().splitlines())
    return "\n".join(out[-lines:])


_NAME = ["analyser"]  # set from in.json so a traceback names the project's file


def _failure(error: BaseException, memory_bytes: int) -> str:
    """The plain-words reason an analyser's own call failed, at most `ERROR_CHARS` long (the end is kept)."""
    text = _reason(error, memory_bytes)
    return text if len(text) <= ERROR_CHARS else "..." + text[-ERROR_CHARS:]


ERROR_CHARS = 4000


def _reason(error: BaseException, memory_bytes: int) -> str:
    if isinstance(error, MemoryError):
        return f"Ran out of memory (the limit is {memory_bytes // 2**20} MiB). {_tail(error, 3)}"
    if isinstance(error, SdkError) or (isinstance(error, ValueError) and not _from_plugin(error)):
        return str(error)
    return _tail(error)


def _from_plugin(error: BaseException) -> bool:
    """A ValueError raised inside the analyser's own code is a bug to show with its traceback; one raised by the
    output check carries only the reason."""
    frames = traceback.extract_tb(error.__traceback__)
    return any(frame.filename.endswith("block.py") for frame in frames)


def _append(partial: Path, entry: dict) -> None:
    with partial.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")
        handle.flush()


def _run_checks(module, meta: dict, spec: dict, partial: Path, target: Path, memory_bytes: int) -> int:
    """A Python test: call `check(keyup, run)` for each key-up (or once with `None` for a run-scope test)."""
    run = Run.from_record(spec["run"])

    def attempt(keyup) -> dict:
        try:
            raw = module.check(keyup, run)
            return {"status": "ok", "output": {"verdict": clean_verdict(raw) if raw is not None else None}}
        except (Exception, SystemExit) as error:  # noqa: BLE001 - the test's own failure, reported as its error
            reason = "check() called sys.exit()" if isinstance(error, SystemExit) else _failure(error, memory_bytes)
            return {"status": "error", "error": reason}

    outcome: dict = {"module": meta}
    if meta["scope"] == "run":
        entry = attempt(None)
        outcome["keyups"] = {"run": entry}
        _append(partial, {"n": "run", **entry})
    else:
        outcome["keyups"] = {}
        for row in spec["keyups"]:
            entry = attempt(keyup_from_record(row))
            outcome["keyups"][str(row["n"])] = entry
            _append(partial, {"n": row["n"], **entry})
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text(json.dumps(outcome), encoding="utf-8")
    os.replace(temporary, target)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 3:
        print("usage: python -I -m workbench.sdk.harness <block.py> <in.json> <out.json>", file=sys.stderr)
        return 2
    block, source, target = (Path(arg) for arg in args)
    partial = target.with_name(target.name + ".partial")
    spec = json.loads(source.read_text(encoding="utf-8"))
    _NAME[0] = str(spec.get("name") or "analyser")
    memory_bytes = int(spec.get("memory_bytes") or 0)
    check = spec.get("entry") == "check"
    try:
        module, meta = load_block(block, "check" if check else "analyse")
        if meta["scope"] != spec["scope"]:
            raise Fatal(f"SCOPE is {meta['scope']!r} in the file but the workbench read {spec['scope']!r}")
    except Fatal as error:
        target.write_text(json.dumps({"fatal": str(error)}), encoding="utf-8")
        return 2
    if check:
        return _run_checks(module, meta, spec, partial, target, memory_bytes)
    base = spec["ctx"]
    wide = {
        "sample_rate": int(base["sample_rate"]),
        "offset_hz": float(base["offset_hz"]),
        "read": _read_raw(Path(spec["iq_path"]), int(spec["total_samples"])),
    }
    out_root = Path(spec["out_root"])
    ctx = Context(
        sample_rate=wide["sample_rate"],
        audio_rate=AUDIO_RATE,
        channel_hz=base.get("channel_hz"),
        bandwidth_hz=float(base["bandwidth_hz"]),
        offset_hz=wide["offset_hz"],
        options=base.get("options") or {},
        run_dir=Path(base["run_dir"]),
        project_dir=Path(base["project_dir"]) if base.get("project_dir") else None,
        out_dir=out_root,
        references={name: Path(path) for name, path in (base.get("references") or {}).items()},
    )
    needs = tuple(meta["needs"])
    outcome: dict = {"module": meta}

    def attempt(make_args: Callable, folder: Path) -> dict:
        folder.mkdir(parents=True, exist_ok=True)
        try:
            raw = module.analyse(*make_args(dataclasses.replace(ctx, out_dir=folder)))
            return {"status": "ok", "output": clean_plugin_output(raw, folder)}
        except (Exception, SystemExit) as error:  # noqa: BLE001 - the analyser's own failure, reported as its error
            reason = "analyse() called sys.exit()" if isinstance(error, SystemExit) else _failure(error, memory_bytes)
            return {"status": "error", "error": reason}

    if meta["scope"] == "capture":
        entry = attempt(lambda c: (build_capture(spec["capture"], wide), c), out_root / "capture")
        outcome["capture"] = entry
        _append(partial, {"capture": entry})
    else:
        outcome["keyups"] = {}
        for record in spec["keyups"]:
            keyup = build_keyup(record, wide, needs)
            entry = attempt(lambda c, k=keyup: (k, c), out_root / f"k{record['n']:02d}")
            keyup.free()
            del keyup
            outcome["keyups"][str(record["n"])] = entry
            _append(partial, {"n": record["n"], **entry})
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text(json.dumps(outcome), encoding="utf-8")
    os.replace(temporary, target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
