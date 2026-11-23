import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from workbench.cli import main
from workbench.server.runtime import acquire_lock, live_address


def _args(tmp_path, *args):
    return ["--config", str(tmp_path / "config.json"), "--data", str(tmp_path), *args]


@pytest.mark.parametrize("address", ["0.0.0.0", "::", "*", "0:0:0:0:0:0:0:0"])
def test_wildcard_refused(tmp_path, capsys, address):
    assert main(_args(tmp_path, "serve", "--lan", address, "--port", "0")) == 2
    assert "Refusing to listen on every interface: name one LAN address" in capsys.readouterr().err


@pytest.mark.parametrize("address", ["8.8.8.8", "2606:4700:4700::1111", "224.0.0.1", "::ffff:8.8.8.8"])
def test_non_lan_address_refused(tmp_path, capsys, address):
    assert main(_args(tmp_path, "serve", "--lan", address, "--port", "0")) == 2
    assert address in capsys.readouterr().err
    assert not (tmp_path / "secret").exists()


def test_wildcard_in_config_refused(tmp_path, capsys):
    (tmp_path / "config.json").write_text('{"bind": "0.0.0.0"}', encoding="utf-8")
    assert main(_args(tmp_path, "serve", "--port", "0")) == 2
    assert "Refusing to listen on every interface" in capsys.readouterr().err


def test_second_server_on_same_data_dir_refused(tmp_path, capsys):
    with acquire_lock(tmp_path):
        assert main(_args(tmp_path, "serve", "--port", "0")) == 2
    assert f"Another workbench is already running on this data dir (pid {os.getpid()})" in capsys.readouterr().err


def test_open_uses_live_loopback_port(tmp_path, monkeypatch):
    state = {"host": "127.0.0.1", "port": 9123, "pid": os.getpid()}
    (tmp_path / "server.json").write_text(json.dumps(state), encoding="utf-8")

    def read_cmdline(path):
        assert path == Path(f"/proc/{state['pid']}/cmdline")
        return b"/venv/bin/python\0/venv/bin/sdr-workbench\0serve\0"

    monkeypatch.setattr(Path, "read_bytes", read_cmdline)
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    assert main(_args(tmp_path, "open")) == 0
    assert len(opened) == 1
    assert re.fullmatch(r"http://127\.0\.0\.1:9123/\?t=[a-f0-9]{32}", opened[0])


@pytest.mark.parametrize(
    "cmdline", [b"/venv/bin/python\0/venv/bin/sdr-workbench\0serve\0", b"python\0-m\0workbench\0serve\0"]
)
def test_live_address_recognizes_workbench_invocations(tmp_path, monkeypatch, capsys, cmdline):
    pid = os.getpid()
    (tmp_path / "server.json").write_text(json.dumps({"host": "127.0.0.1", "port": 9123, "pid": pid}))

    def read_cmdline(path):
        assert path == Path(f"/proc/{pid}/cmdline")
        return cmdline

    monkeypatch.setattr(Path, "read_bytes", read_cmdline)
    assert live_address(tmp_path) == ("127.0.0.1", 9123)
    assert main(_args(tmp_path, "pair", "--no-qr")) == 0
    paired = capsys.readouterr().out.strip()
    assert re.fullmatch(r"http://127\.0\.0\.1:9123/\?t=[a-f0-9]{32}", paired)
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    assert main(_args(tmp_path, "open")) == 0
    assert opened == [paired]


@pytest.mark.parametrize("has_record", [False, True])
def test_open_refuses_without_a_live_workbench(tmp_path, monkeypatch, capsys, has_record):
    if has_record:
        state = {"host": "127.0.0.1", "port": 9123, "pid": os.getpid()}
        (tmp_path / "server.json").write_text(json.dumps(state))
        monkeypatch.setattr(Path, "read_bytes", lambda _: b"python\0other-service.py\0--data\0/tmp/workbench\0")

    def unexpected_browser(url):
        pytest.fail("open should refuse to launch the browser")

    monkeypatch.setattr("webbrowser.open", unexpected_browser)
    assert main(_args(tmp_path, "open")) == 1
    assert capsys.readouterr().err == "No workbench is running on this data dir: start it with `sdr-workbench serve`\n"
    assert not (tmp_path / "secret").exists()


@pytest.mark.e2e
def test_live_server_writes_and_removes_server_json(tmp_path):
    """Requires a loopback TCP socket and a subprocess."""
    command = [sys.executable, "-m", "workbench", *_args(tmp_path, "serve", "--port", "0")]
    path = tmp_path / "server.json"
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as server:
        try:
            deadline = time.monotonic() + 10
            while not path.exists():
                if server.poll() is not None:
                    stdout, stderr = server.communicate(timeout=1)
                    pytest.fail(f"Server exited early ({server.returncode})\n{stdout}\n{stderr}")
                if time.monotonic() >= deadline:
                    pytest.fail("Timed out waiting for server.json")
                time.sleep(0.025)
            state = json.loads(path.read_text(encoding="utf-8"))
            assert set(state) == {"host", "port", "pid", "started"}
            assert state["pid"] == server.pid
            assert state["host"] == "127.0.0.1"
            assert 0 < state["port"] <= 65535
            token = (tmp_path / "secret").read_text(encoding="ascii").strip()
            base = f"http://127.0.0.1:{state['port']}"
            with httpx.Client(base_url=base, timeout=3, trust_env=False) as client:
                assert client.get("/api/health").status_code == 401
                response = client.get("/api/health", headers={"Authorization": f"Bearer {token}"})
                assert response.status_code == 200
                assert "version" in response.json()
        finally:
            if server.poll() is None:
                server.terminate()
            try:
                stdout, _ = server.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.communicate()
                pytest.fail("Timed out waiting for server shutdown")
        assert stdout.strip() == f"{base}/?t={token}"
        assert not path.exists()


def test_ctrl_c_ends_with_one_line_and_no_traceback(tmp_path):
    command = [sys.executable, "-m", "workbench", *_args(tmp_path, "serve", "--port", "0", "--demo")]
    path = tmp_path / "server.json"
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as server:
        try:
            # server.json appears once uvicorn is up and holds its signal handlers; under load that takes a while.
            deadline = time.monotonic() + 60
            while not path.exists() and server.poll() is None and time.monotonic() < deadline:
                time.sleep(0.025)
            assert path.exists(), "the server did not come up in time"
            server.send_signal(signal.SIGINT)
            stdout, stderr = server.communicate(timeout=30)
        finally:
            if server.poll() is None:
                server.kill()
    assert "Traceback" not in stderr and "KeyboardInterrupt" not in stderr, stderr
    assert stdout.strip().splitlines()[-1] == "Workbench stopped."
    assert not path.exists()
