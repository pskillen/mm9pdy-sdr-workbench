import json
import time
from base64 import b64decode

from fastapi.testclient import TestClient

from workbench.config import Config
from workbench.live import pack_wf
from workbench.server.app import create_app

_URL = "http://127.0.0.1:49152"
_WS = "ws://127.0.0.1:49152/api/ws"


def _client(tmp_path):
    return TestClient(
        create_app(Config(data_dir=tmp_path), demo=True), base_url=_URL, backend_options={"use_uvloop": True}
    )


def _bearer(client):
    return {"Authorization": f"Bearer {client.app.state.wb.tokens.current()}"}


def test_hello_carries_recent_rows_and_only_subscribed_client_is_thinned(tmp_path):
    frames = [pack_wf(seq, seq / 50, 10, -20, bytes(140)) for seq in range(1, 47)]
    with _client(tmp_path) as client:
        headers = _bearer(client)
        hub = client.app.state.wb.hub
        for frame in frames[:42]:
            hub.publish_binary(frame)
        with (
            client.websocket_connect(_WS, headers=headers) as desktop,
            client.websocket_connect(_WS, headers=headers) as phone,
        ):
            for socket in (desktop, phone):
                hello = socket.receive_json()
                assert hello["type"] == "hello"
                assert [b64decode(row) for row in hello["wf"]] == frames[2:42]
            phone.send_json({"type": "wf_every", "n": 2})
            phone.send_json({"type": "resume", "seq": {}})
            while (hello := phone.receive_json())["type"] != "hello":
                pass
            assert [b64decode(row) for row in hello["wf"]] == frames[3:42:2]
            for frame in frames[42:]:
                hub.publish_binary(frame)
            hub.publish("done", {})

            def receive_rows(socket):
                rows = []
                while True:
                    message = socket.receive()
                    if message.get("bytes") is not None:
                        rows.append(message["bytes"])
                    elif json.loads(message["text"])["type"] == "done":
                        return rows

            assert receive_rows(desktop) == frames[42:]
            assert receive_rows(phone) == frames[42::2]


def test_live_keyups_requires_token_and_tracks_the_current_run(tmp_path):
    path = "/api/runs/current/live-keyups"
    with _client(tmp_path) as client:
        headers = _bearer(client)
        assert client.get(path).status_code == 401
        assert client.get(path, headers=headers).json() == []
        assert client.post("/api/runs", json={"max_s": 4}, headers=headers).status_code == 200
        deadline = time.monotonic() + 8
        while not (keyups := client.get(path, headers=headers).json()) and time.monotonic() < deadline:
            time.sleep(0.05)
        [first] = keyups
        assert first["live_id"] == 1
        assert first["marker"] is None
        assert client.post("/api/runs/current/stop", headers=headers).status_code == 204
        assert client.get(path, headers=headers).json() == keyups
        assert client.post("/api/runs", json={"max_s": 1}, headers=headers).status_code == 200
        assert client.get(path, headers=headers).json() == []


def test_live_run_identity_fences_markers_and_matches_the_waterfall_reset(tmp_path):
    path = "/api/runs/current/markers"
    with _client(tmp_path) as client:
        headers = _bearer(client)
        with client.websocket_connect(_WS, headers=headers) as socket:
            hello = socket.receive_json()
            assert hello["live_run"] is None
            assert hello["state"]["project"]["value"]["markers"][0]["key"] == "1"
            first = client.post("/api/runs", headers=headers, json={"max_s": 10}).json()
            run = f"{first['project']}/{first['id']}"
            while (message := socket.receive())["type"] == "websocket.send":
                assert "bytes" not in message, "The reset must precede the first frame"
                event = json.loads(message["text"])
                if event["type"] == "wf_reset":
                    assert event["run"] == run
                    break
            else:
                raise AssertionError("Missing waterfall reset")
        with client.websocket_connect(_WS, headers=headers) as socket:
            assert socket.receive_json()["live_run"] == run

        deadline = time.monotonic() + 5
        while not (client.get("/api/runs/current", headers=headers).json()["rec"] or {}).get("first_buffer_unix"):
            assert time.monotonic() < deadline
            time.sleep(0.025)
        mark = {"nonce": "one-press", "key": "1", "run": run}
        saved = client.post(path, headers=headers, json=mark)
        assert saved.status_code == 200
        assert client.post(path, headers=headers, json=mark).json() == saved.json()
        assert client.post("/api/runs/current/stop", headers=headers).status_code == 204
        assert client.post("/api/runs", headers=headers, json={"max_s": 1}).status_code == 200
        assert client.post(path, headers=headers, json=mark).status_code == 409
        assert client.get("/api/runs/current", headers=headers).json()["marks"] == []
