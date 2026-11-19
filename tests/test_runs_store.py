from pathlib import Path

import pytest

from workbench.store.disk import DiskCapError, ensure_room, predict, usage_by_project
from workbench.store.paths import PathError, inside
from workbench.store.runs import RunStore


def test_inside_rejects_escaping_and_in_root_symlinks(tmp_path):
    (tmp_path / "target").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "target")
    assert inside(tmp_path, Path("target/capture")) == tmp_path / "target/capture"
    for path in ("link", "link/capture", "link/../target", "../escape"):
        with pytest.raises(PathError):
            inside(tmp_path, Path(path))


def test_disk_prediction_and_usage(tmp_path):
    project = tmp_path / "default" / "run"
    project.mkdir(parents=True)
    iq = project / "iq.u8"
    iq.write_bytes(bytes(1200))
    (project / "link").symlink_to(iq)
    assert usage_by_project(tmp_path) == {"default": 1200}
    assert predict(240000, 1) == 2480000
    ensure_room(500, cap=1700, used=1200, free_bytes=500)
    with pytest.raises(DiskCapError, match="disk cap"):
        ensure_room(501, cap=1700, used=1200)
    with pytest.raises(DiskCapError, match="free disk"):
        ensure_room(500, cap=1700, used=1200, free_bytes=499)


def test_run_lifecycle(tmp_path):
    store = RunStore(tmp_path, 10000000)
    first = store.create("default", "free", {"dongle": {"sample_rate": 240000}})
    second = store.create("default", "free", {"label": "Second"})
    assert first.id != second.id
    assert (first.dir / "results").is_dir()
    assert first.dir == tmp_path / "runs" / "default" / first.id
    assert len(store.list("default")) == 2
    assert store.list("absent") == []
    store.discard(second)
    assert not second.dir.exists()

    mark = {"t": 1, "key": "1", "nonce": "one", "label": "Voice"}
    assert store.add_mark(first, mark) == mark
    assert store.add_mark(first, {**mark, "t": 5}) == mark
    iq = first.dir / "iq.u8"
    iq.write_bytes(b"\x00\xff")
    store.recover()
    record = store.read(first)
    assert record["state"] == "interrupted"
    assert record["bytes"] == 2
    assert record["marks"] == [mark]
    assert iq.stat().st_mode & 0o777 == 0o444
    store.recover()
    assert store.read(first) == record
