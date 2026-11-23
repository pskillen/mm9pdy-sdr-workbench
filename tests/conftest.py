import json
from pathlib import Path

import numpy as np
import pytest

FIXTURES = Path(__file__).parent / "fixtures" / "iq"
# The example projects hold stub analyser tests (`*_test.py`) that pytest must not collect as this suite's own.
collect_ignore_glob = ["fixtures/projects/*"]


@pytest.fixture
def make_run(tmp_path):
    """Build a run folder from raw uint8 IQ (an array or a file path) and return its path."""

    def build(iq, *, sample_rate=240_000, offset_hz=50_000, gaps=(), name="run"):
        folder = tmp_path / name
        folder.mkdir()
        target = folder / "iq.u8"
        if isinstance(iq, str | Path):
            target.write_bytes(Path(iq).read_bytes())
        else:
            np.asarray(iq, np.uint8).tofile(target)
        record = {"dongle": {"sample_rate": sample_rate, "offset_hz": offset_hz}, "marks": []}
        (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
        if gaps:
            (folder / "rec.json").write_text(json.dumps({"gaps": list(gaps)}), encoding="utf-8")
        return folder

    return build


@pytest.fixture
def analyse(capsys):
    """Run the worker in-process and return (summary, levels, detector) as parsed JSON."""
    from workbench.analysis.worker import analyse_run

    def run(folder, rev=1, **kw):
        analyse_run(folder, rev, **kw)
        capsys.readouterr()
        root = folder / "analysis" / f"rev-{rev}"
        load = lambda name: json.loads((root / name).read_text(encoding="utf-8"))
        return load("summary.json"), load("levels.json")["keyups"], load("detector.json")

    return run
