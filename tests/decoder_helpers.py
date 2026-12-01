"""Fixtures for the DMR voice decoder tests: a runnable fake decoder and a way to put it in a config."""

import json
import stat
import sys
from pathlib import Path

FAKE = Path(__file__).with_name("fake_dmr_decoder.py")


def fake_decoder(folder: Path, mode: str = "ok", name: str | None = None, record: int = 10) -> Path:
    """An executable script in `folder` that runs the fake decoder in `mode`: `<script> {frames} {wav}`."""
    script = folder / (name or f"fake-dmr-{mode}")
    script.write_text(
        f"#!{sys.executable}\nimport sys\nsys.path.insert(0, {str(FAKE.parent)!r})\n"
        f"import fake_dmr_decoder\nsys.exit(fake_dmr_decoder.main([sys.argv[0], {mode!r}, *sys.argv[1:]], {record}))\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def setting(script: Path, timeout_s: float | None = None) -> dict:
    """A `decoders.dmr` setting for `script`."""
    found: dict = {"argv": [str(script), "{frames}", "{wav}"]}
    if timeout_s is not None:
        found["timeout_s"] = timeout_s
    return found


def frames_file(path: Path, statuses: str, record: int = 10) -> Path:
    """A frames file with one record per character of `statuses`: `.` received (payload filled with its number), `x`
    an erasure."""
    out = bytearray()
    for index, char in enumerate(statuses):
        out += b"\x01" + bytes(record - 1) if char == "x" else b"\x00" + bytes([index % 256]) * (record - 1)
    path.write_bytes(bytes(out))
    return path


def write_config(path: Path, **values) -> Path:
    path.write_text(json.dumps(values), encoding="utf-8")
    return path
