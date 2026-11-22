"""Helpers for the plug-in tests: a project folder holding chosen plug-ins, a run that uses it, a direct harness call."""

import json
import shutil
from pathlib import Path

from project_helpers import UV5R, copy_project, edit_manifest

from workbench.analysis import plugins
from workbench.analysis.stream import detect
from workbench.analysis.worker import _plugin_keyup
from workbench.project.loader import load_project, snapshot

PLUGINS = Path(__file__).parent / "fixtures" / "plugins"
IQ = Path(__file__).parent / "fixtures" / "iq" / "uv5r-131941.u8"


def make_project(folder: Path, settings: dict[str, dict], *, keep_stub: bool = False) -> Path:
    """A copy of the UV-5R example project whose analysers are the fixture plug-ins named in `settings` (name ->
    the `analysers.<name>` block of project.json)."""
    copy_project(UV5R, folder)
    if not keep_stub:
        for stale in (folder / "analysers").glob("*"):
            stale.unlink()
    for name in settings:
        for suffix in (".py", ".md"):
            shutil.copyfile(PLUGINS / f"{name}{suffix}", folder / "analysers" / f"{name}{suffix}")

    def change(manifest):
        if not keep_stub:
            manifest["analysers"] = {}
        manifest["analysers"].update(settings)

    edit_manifest(folder, change)
    return folder


def with_project(run_dir: Path, project: Path) -> None:
    """Make the run belong to the project, the way a run started under it would."""
    record = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    record["project_snapshot"] = snapshot(load_project(project))
    record["frequency_hz"] = 433_400_000.0
    (run_dir / "run.json").write_text(json.dumps(record), encoding="utf-8")


_DET = []


def detection():
    if not _DET:
        _DET.append(detect(IQ, 240_000, 50_000))
    return _DET[0]


def run_direct(project: Path, name: str, rev_dir: Path, settings: dict | None = None, *, timeout_s=None, limits=None):
    """Run one plug-in over the fixture's key-ups straight through `plugins.run_plugin`, no worker."""
    det = detection()
    block = plugins.read_block(project, name, settings or {})
    records = [_plugin_keyup(k, det, {}, []) for k in det.keyups]
    ctx = {
        "sample_rate": det.sample_rate,
        "offset_hz": det.offset_hz,
        "channel_hz": 433_400_000.0,
        "bandwidth_hz": 12_500.0,
        "run_dir": str(rev_dir),
        "project_dir": str(project),
    }
    capture = None
    if block.scope == "capture":
        capture = {"keyups": records, "iq_path": str(IQ), "total_samples": det.total_samples, "values": {}}
    return plugins.run_plugin(
        block,
        rev_dir,
        rev_dir,
        records if block.scope == "keyup" else [],
        ctx,
        timeout_s or block.timeout_s,
        limits or plugins.Limits(),
        iq_path=IQ,
        total_samples=det.total_samples,
        capture=capture,
        context={"rev": 1, "profiles": ["bk4819-2fsk@1"]},
        project_dir=project,
    )
