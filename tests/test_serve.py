import json
import os
import re
import subprocess
import sys
import time

import httpx
import pytest

from workbench.cli import main
from workbench.server.runtime import acquire_lock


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
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    assert main(_args(tmp_path, "open")) == 0
    assert len(opened) == 1
    assert re.fullmatch(r"http://127\.0\.0\.1:9123/\?t=[a-f0-9]{32}", opened[0])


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
