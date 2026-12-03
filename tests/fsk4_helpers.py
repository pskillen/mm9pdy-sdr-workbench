"""Shared helpers for the fsk4 tests: the lab burst tables, runs built from synthetic IQ, and whole results."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from workbench.analysis.worker import analyse_run
from workbench.sdk import synthetic

LAB = Path(__file__).parent / "fixtures" / "m17" / "lab-burst.npz"
FS = 240_000


def lab_tables() -> tuple[np.ndarray, np.ndarray]:
    """The D890 lab burst and preamble as floats (1.0 is an outer symbol at the matched filter)."""
    with np.load(LAB) as tables:
        return tables["burst"] / 16384, tables["preamble"] / 16384


def lab_capture(path: str = "ideal", **kw) -> np.ndarray:
    burst, preamble = lab_tables()
    return synthetic.m17_lab_capture(burst, preamble, path=path, **kw)


def build_run(root: Path, iq, *, name="run", sample_rate=FS, offset_hz=50_000, manifest: dict | None = None) -> Path:
    """A run folder under `root` holding `iq` (an array or a file path); `manifest` becomes a project snapshot."""
    folder = root / name
    folder.mkdir(parents=True)
    target = folder / "iq.u8"
    if isinstance(iq, str | Path):
        target.write_bytes(Path(iq).read_bytes())
    else:
        np.asarray(iq, np.uint8).tofile(target)
    record: dict = {"dongle": {"sample_rate": sample_rate, "offset_hz": offset_hz}, "marks": []}
    if manifest is not None:
        record["project_snapshot"] = {"manifest": manifest}
    (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
    return folder


def analyse_to(root: Path, iq, *, name="run", rev=1, sample_rate=FS, offset_hz=50_000, manifest=None, **kw) -> Path:
    folder = build_run(root, iq, name=name, sample_rate=sample_rate, offset_hz=offset_hz, manifest=manifest)
    analyse_run(folder, rev, **kw)
    return folder


def rev_dir(folder: Path, rev: int = 1) -> Path:
    return folder / "analysis" / f"rev-{rev}"


def load(folder: Path, name: str, rev: int = 1):
    return json.loads((rev_dir(folder, rev) / name).read_text(encoding="utf-8"))


def whole(folder: Path, rev: int = 1, *, analyser: str = "fsk4") -> tuple[dict[str, dict], dict[str, str]]:
    """Every result of an analyser in a revision, whole (an offloaded result is read from its own file), and the skipped map."""
    body = load(folder, f"{analyser}.json", rev)
    found = {}
    for n, result in body["keyups"].items():
        found[n] = load(folder, result["series_file"], rev) if result.get("series_file") else result
    return found, body.get("skipped", {})


def legacy_fsk4(root: Path, scene: str) -> Path:
    """An export fixture with scalar results and summary rows captured before the analyser split."""
    path = Path(__file__).parent / "fixtures" / "analysis" / "legacy-fsk4.json"
    captured = json.loads(path.read_text(encoding="utf-8"))[scene]
    folder = build_run(root, [], name=f"legacy-{scene}")
    directory = rev_dir(folder)
    directory.mkdir(parents=True)
    (directory / "fsk4.json").write_text(json.dumps(captured["fsk4"]), encoding="utf-8")
    (directory / "summary.json").write_text(json.dumps({"keyups": captured["keyups"]}), encoding="utf-8")
    return folder
