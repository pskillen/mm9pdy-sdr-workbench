"""Analysis worker: `python -I -m workbench.analysis.worker <run_dir> --rev N [--only NAME] [--upto-bytes B]`.

Prints one JSON progress object per line (`{"phase", "frac"}`), then a last `{"phase": "done", ...}` line. Writes
`analysis/rev-N/{detector,levels,summary}.json` through `revs.write_rev`. An analyser that raises gets
`status: error` with the end of its traceback and never stops the others.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import traceback
from pathlib import Path

from workbench.analysis import revs
from workbench.analysis.builtins import detector, levels
from workbench.analysis.result import make_result
from workbench.analysis.stream import detect

ANALYSERS = ("detector", "levels")
SUMMARY_VALUES = ("level_db", "snr_db", "offset_hz", "peak_dev_hz", "rms_dev_audio_hz", "silent", "clip_frac")


def emit(phase: str, frac: float, **extra) -> None:
    print(json.dumps({"phase": phase, "frac": round(frac, 3), **extra}), flush=True)


def _failure(module, error: BaseException) -> dict:
    tail = "".join(traceback.format_exception(error)).strip().splitlines()[-6:]
    return make_result(
        module.NAME,
        module.VERSION,
        module.SHA256,
        module.SCOPE,
        status="error",
        error="\n".join(tail),
        notes=[f"{module.NAME} failed: {type(error).__name__}: {error}"],
    )


def _load_previous(run_dir: Path, name: str):
    rev = revs.current(run_dir)
    if rev is None:
        return None
    path = revs.rev_dir(run_dir, rev) / f"{name}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def analyse_run(
    run_dir: Path,
    rev: int,
    *,
    only: str | None = None,
    upto_bytes: int | None = None,
    threshold_db: float = 10.0,
    point: bool = True,
) -> dict:
    record = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    rate = int(record["dongle"]["sample_rate"])
    offset_hz = float(record["dongle"].get("offset_hz") or 0.0)
    try:
        gaps = json.loads((run_dir / "rec.json").read_text(encoding="utf-8")).get("gaps", [])
    except (OSError, ValueError):
        gaps = []
    iq = run_dir / "iq.u8"
    provisional = upto_bytes is not None
    run_names = ANALYSERS if only is None else tuple(dict.fromkeys(("detector", only)))
    files: dict[str, object] = {}
    errors = 0
    keyups: list[dict] = []
    emit("detect", 0.0)
    try:
        det = detect(
            iq,
            rate,
            offset_hz,
            threshold_db=threshold_db,
            upto_bytes=upto_bytes,
            gaps=gaps,
            progress=lambda frac: emit("detect", 0.8 * frac),
        )
    except Exception as error:  # noqa: BLE001
        files["detector.json"] = _failure(detector, error)
        errors += 1
        det = None
    if det is not None:
        files["detector.json"] = detector.run(det)
        if "levels" in run_names:
            per_keyup: dict[str, dict] = {}
            for index, keyup in enumerate(det.keyups):
                emit("levels", 0.8 + 0.2 * index / max(1, len(det.keyups)))
                try:
                    per_keyup[str(keyup.n)] = levels.run(
                        det,
                        keyup,
                        iq,
                        progress=lambda frac, index=index: emit("levels", 0.8 + 0.2 * (index + frac) / len(det.keyups)),
                    )
                except Exception as error:  # noqa: BLE001
                    per_keyup[str(keyup.n)] = _failure(levels, error)
                    errors += 1
            files["levels.json"] = {"keyups": per_keyup}
        else:
            kept = _load_previous(run_dir, "levels")
            # Carry the old results over only when the key-ups are numbered the same way.
            if kept is not None and len(kept.get("keyups", {})) == len(det.keyups):
                files["levels.json"] = kept
        by_n = files.get("levels.json", {}).get("keyups", {})
        for keyup in det.keyups:
            values = by_n.get(str(keyup.n), {}).get("values", {})
            keyups.append(
                {
                    "n": keyup.n,
                    "t0": round(keyup.t0, 3),
                    "t1": round(keyup.t1, 3),
                    "length_s": round(keyup.length_s, 3),
                    "after_gap": keyup.after_gap,
                    "near_gap": keyup.near_gap,
                    "values": {name: values.get(name) for name in SUMMARY_VALUES},
                }
            )
    files["summary.json"] = {
        "rev": rev,
        "provisional": provisional,
        "upto_bytes": upto_bytes,
        "keyups": keyups,
        "errors": errors,
    }
    emit("write", 1.0)
    revs.write_rev(run_dir, rev, files, provisional=provisional, upto_bytes=upto_bytes)
    block = revs.analysis_block(run_dir, rev, provisional=provisional, upto_bytes=upto_bytes, threshold_db=threshold_db)
    if point:
        revs.point_run_json(run_dir, block)
        revs.prune(run_dir)
    emit("done", 1.0, rev=rev, keyups=len(keyups), errors=errors, analysis=block)
    return block


def main(argv: list[str] | None = None) -> int:
    with contextlib.suppress(OSError):
        os.nice(10)  # a mid-run analysis must not take CPU from the recorder
    parser = argparse.ArgumentParser(prog="workbench.analysis.worker")
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--rev", type=int, required=True)
    parser.add_argument("--only", choices=ANALYSERS)
    parser.add_argument("--upto-bytes", type=int)
    parser.add_argument("--threshold-db", type=float, default=10.0)
    parser.add_argument(
        "--no-point", action="store_true", help="write the revision but leave run.json to the caller (the server)"
    )
    args = parser.parse_args(argv)
    try:
        analyse_run(
            args.run_dir.resolve(),
            args.rev,
            only=args.only,
            upto_bytes=args.upto_bytes,
            threshold_db=args.threshold_db,
            point=not args.no_point,
        )
    except Exception as error:  # noqa: BLE001
        print(f"Analysis failed: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
