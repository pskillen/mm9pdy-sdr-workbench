import io
import json
import os
import re
from pathlib import Path

from workbench.cli import main


def _args(tmp_path, *args):
    return ["--config", str(tmp_path / "config.json"), "--data", str(tmp_path), *args]


def test_token_and_rotation(tmp_path, capsys, monkeypatch):
    assert main(_args(tmp_path, "token")) == 0
    before = capsys.readouterr()
    assert re.fullmatch(r"[0-9a-f]{32}\n", before.out)
    assert before.err == ""

    monkeypatch.setattr("sys.stdin", io.StringIO("\n"))
    assert main(_args(tmp_path, "token", "--rotate")) == 0
    declined = capsys.readouterr()
    assert declined.out == ""
    assert "Every paired browser will be signed out. Rotate? [y/N]" in declined.err
    assert main(_args(tmp_path, "token")) == 0
    assert capsys.readouterr().out == before.out

    assert main(_args(tmp_path, "token", "--rotate", "--yes")) == 0
    after = capsys.readouterr()
    assert after.err == ""
    assert re.fullmatch(r"[0-9a-f]{32}\n", after.out)
    assert after.out != before.out


def test_pair_json_uses_live_address(tmp_path, capsys, monkeypatch):
    pid = os.getpid()
    (tmp_path / "server.json").write_text(
        json.dumps({"host": "192.168.1.20", "port": 9023, "pid": pid}),
        encoding="utf-8",
    )

    def read_cmdline(path):
        assert path == Path(f"/proc/{pid}/cmdline")
        return b"python\0-m\0workbench\0serve\0"

    monkeypatch.setattr(Path, "read_bytes", read_cmdline)
    assert main(_args(tmp_path, "pair", "--json")) == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    token = (tmp_path / "secret").read_text(encoding="ascii").strip()
    assert payload == {
        "host": "192.168.1.20",
        "port": 9023,
        "token": token,
        "url": f"http://192.168.1.20:9023/?t={token}",
        "auth": "token",
    }
    assert captured.err == ""


def test_pair_uses_config_when_live_pid_belongs_to_another_service(tmp_path, capsys, monkeypatch):
    pid = os.getpid()
    (tmp_path / "config.json").write_text('{"port": 9123}', encoding="utf-8")
    (tmp_path / "server.json").write_text(
        json.dumps({"host": "192.168.1.20", "port": 9023, "pid": pid}),
        encoding="utf-8",
    )

    def read_cmdline(path):
        assert path == Path(f"/proc/{pid}/cmdline")
        return b"python\0other-service.py\0"

    monkeypatch.setattr(Path, "read_bytes", read_cmdline)
    assert main(_args(tmp_path, "pair", "--no-qr")) == 0
    captured = capsys.readouterr()
    assert re.fullmatch(r"http://127\.0\.0\.1:9123/\?t=[0-9a-f]{32}\n", captured.out)
    assert "server not running: this is the address it will use" in captured.err


def test_pair_no_qr_uses_config_when_pid_has_exited(tmp_path, capsys, monkeypatch):
    (tmp_path / "config.json").write_text('{"port": 9123}', encoding="utf-8")
    (tmp_path / "server.json").write_text('{"host": "192.168.1.20", "port": 9023, "pid": 42}', encoding="utf-8")

    def missing_pid(pid, signal):
        assert (pid, signal) == (42, 0)
        raise ProcessLookupError

    monkeypatch.setattr(os, "kill", missing_pid)
    assert main(_args(tmp_path, "pair", "--no-qr")) == 0
    captured = capsys.readouterr()
    assert re.fullmatch(r"http://127\.0\.0\.1:9123/\?t=[0-9a-f]{32}\n", captured.out)
    assert "server not running: this is the address it will use" in captured.err
    assert "LAN is off" in captured.err


def test_pair_prints_terminal_qr_by_default(tmp_path, capsys):
    assert main(_args(tmp_path, "pair")) == 0
    url, *qr = capsys.readouterr().out.splitlines()
    assert re.fullmatch(r"http://127\.0\.0\.1:8766/\?t=[0-9a-f]{32}", url)
    assert any("█" in line or "▀" in line or "▄" in line for line in qr)
