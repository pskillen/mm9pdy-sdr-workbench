import json
import os
import re
import signal
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from workbench.cli import main
from workbench.server.runtime import acquire_lock, live_address, live_tls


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
            assert set(state) == {"host", "port", "pid", "started", "tls", "public_url", "auth"}
            assert state["public_url"] is None
            assert state["tls"] is False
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
                server.communicate(timeout=10)  # a grandchild holding the pipes would block it for ever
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


def _wait_for(path, server, seconds=60):
    deadline = time.monotonic() + seconds
    while not path.exists():
        if server.poll() is not None:
            stdout, stderr = server.communicate(timeout=1)
            pytest.fail(f"Server exited early ({server.returncode})\n{stdout}\n{stderr}")
        if time.monotonic() >= deadline:
            pytest.fail("Timed out waiting for server.json")
        time.sleep(0.025)


@pytest.fixture
def tls_server(tmp_path):
    command = [
        sys.executable,
        "-m",
        "workbench",
        *_args(tmp_path, "serve", "--lan", "127.0.0.1", "--port", "0", "--tls"),
    ]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as server:
        try:
            _wait_for(tmp_path / "server.json", server)
            state = json.loads((tmp_path / "server.json").read_text(encoding="utf-8"))
            yield server, state, (tmp_path / "secret").read_text(encoding="ascii").strip()
        finally:
            if server.poll() is None:
                server.terminate()
            try:
                server.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.communicate(timeout=10)  # a grandchild holding the pipes would block it for ever


@pytest.mark.e2e
def test_live_tls_server(tmp_path, tls_server):
    server, state, token = tls_server
    assert state["tls"] is True
    assert live_tls(tmp_path) is True
    ca = tmp_path / "tls" / "ca.pem"
    base = f"https://127.0.0.1:{state['port']}"
    with httpx.Client(
        base_url=base, timeout=5, trust_env=False, verify=ssl.create_default_context(cafile=str(ca))
    ) as client:
        response = client.get("/api/health")
        assert response.status_code == 401
        assert response.json() == {"error": "Not paired: open the pairing link from `sdr-workbench pair`"}
        assert client.get("/api/health", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    with httpx.Client(timeout=5, trust_env=False) as client, pytest.raises(httpx.TransportError):
        client.get(f"http://127.0.0.1:{state['port']}/api/health")
    with httpx.Client(timeout=5, trust_env=False) as client, pytest.raises(httpx.ConnectError):
        client.get(f"{base}/api/health")  # not trusted without the CA
    server.terminate()
    stdout, stderr = server.communicate(timeout=10)
    assert stdout.strip() == f"{base}/?t={token}"
    assert "HTTPS on" in stderr and "sdr-workbench tls ca" in stderr


@pytest.mark.e2e
def test_an_idle_connection_does_not_stall_the_tls_listener(tmp_path, tls_server):
    """Chrome pre-opens idle connections: one that sends nothing must not hold up a real request."""
    _, state, _ = tls_server
    ca = tmp_path / "tls" / "ca.pem"
    with socket.create_connection(("127.0.0.1", state["port"]), timeout=5):
        started = time.monotonic()
        with httpx.Client(timeout=5, trust_env=False, verify=ssl.create_default_context(cafile=str(ca))) as client:
            assert client.get(f"https://127.0.0.1:{state['port']}/api/health").status_code == 401
        assert time.monotonic() - started < 3


@pytest.mark.e2e
def test_pair_and_open_follow_the_live_server_scheme(tmp_path, tls_server, capsys, monkeypatch):
    _, state, token = tls_server
    assert main(_args(tmp_path, "pair", "--json")) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["url"] == f"https://127.0.0.1:{state['port']}/?t={token}"
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    assert main(_args(tmp_path, "open")) == 0
    assert opened == [shown["url"]]


def test_a_lan_listener_serves_https_by_default(tmp_path, capsys, monkeypatch):
    from workbench.server.runtime import _HTTPS_ON_STDERR

    calls = []

    def stub_serve(*_a, **k):
        calls.append(k["tls"])
        if k["tls"]:
            print(_HTTPS_ON_STDERR, file=sys.stderr, flush=True)

    monkeypatch.setattr("workbench.server.runtime.serve", stub_serve)
    assert main(_args(tmp_path, "serve", "--lan", "192.168.1.20", "--port", "0")) == 0
    assert main(_args(tmp_path, "serve", "--lan", "192.168.1.20", "--port", "0", "--no-tls")) == 0
    assert main(_args(tmp_path, "serve", "--port", "0")) == 0
    assert main(_args(tmp_path, "serve", "--port", "0", "--tls")) == 0
    assert calls == [True, False, False, True]
    assert capsys.readouterr().err.count("HTTPS on") == 2


def test_pair_uses_the_configured_scheme_when_no_server_is_live(tmp_path, capsys):
    (tmp_path / "config.json").write_text('{"bind": "192.168.1.20", "port": 9000}', encoding="utf-8")
    assert main(_args(tmp_path, "pair", "--no-qr")) == 0
    assert capsys.readouterr().out.startswith("https://192.168.1.20:9000/?t=")
    (tmp_path / "config.json").write_text('{"bind": "192.168.1.20", "port": 9000, "tls": "off"}', encoding="utf-8")
    assert main(_args(tmp_path, "pair", "--no-qr")) == 0
    assert capsys.readouterr().out.startswith("http://192.168.1.20:9000/?t=")


def test_live_tls_reads_the_record(tmp_path, monkeypatch):
    state = {"host": "192.168.1.20", "port": 9123, "pid": os.getpid(), "tls": True}
    (tmp_path / "server.json").write_text(json.dumps(state), encoding="utf-8")
    monkeypatch.setattr(Path, "read_bytes", lambda _: b"python\0-m\0workbench\0serve\0")
    assert live_tls(tmp_path) is True
    (tmp_path / "server.json").write_text(json.dumps({**state, "tls": False}), encoding="utf-8")
    assert live_tls(tmp_path) is False
    (tmp_path / "server.json").write_text(json.dumps({"host": "192.168.1.20", "port": 9123, "pid": os.getpid()}))
    assert live_tls(tmp_path) is False  # an older record has no tls key
    (tmp_path / "server.json").unlink()
    assert live_tls(tmp_path) is None
