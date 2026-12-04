import base64
import hashlib
import json
import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.fsk4_helpers import analyse_to, whole
from tests.test_mesh_analysers import _manifest
from workbench.analysis import mesh_keys, worker
from workbench.mesh import meshtastic
from workbench.sdk import synthetic
from workbench.server.analysis_lane import AnalysisLane, Job


def test_load_key_encodings_and_notes():
    secret = os.urandom(16)
    block = {
        "meshtastic": [{"name": "home", "key_env": "MT"}, {"name": "missing", "key_env": "MISSING"}],
        "meshcore": [{"name": "club", "key_env": "MC"}, {"name": "bad", "key_env": "BAD"}],
    }
    for mt, mc in [
        (secret.hex(), base64.b64encode(secret).decode()),
        (base64.b64encode(secret).decode(), secret.hex()),
    ]:
        keys, notes = mesh_keys.load(block, {"MT": mt, "MC": mc, "BAD": "not-a-secret-value!"})
        assert keys["meshtastic"][0].secret == secret
        assert keys["meshcore"][0].secret == secret
        assert notes == {
            "meshtastic": ["your key missing: MISSING is not set"],
            "meshcore": ["your key bad: BAD is not a valid key"],
        }
        assert "not-a-secret-value!" not in json.dumps(notes)
    keys, _ = mesh_keys.load({"meshtastic": [{"name": "short", "key_env": "K"}]}, {"K": "AQ=="})
    assert keys["meshtastic"][0].secret == meshtastic.expand_psk(b"\x01")


@pytest.mark.parametrize("protocol,sync", [("meshtastic", 0x2B), ("meshcore", 0x12)])
def test_worker_private_key(tmp_path, monkeypatch, protocol, sync):
    secret = os.urandom(16)
    encoded = base64.b64encode(secret).decode()
    monkeypatch.setenv("TEST_MESH_KEY", encoded)
    block = {protocol: [{"name": "home", "key_env": "TEST_MESH_KEY"}]}
    payload = (
        synthetic.meshtastic_frame(key=secret)
        if protocol == "meshtastic"
        else synthetic.meshcore_group_text(key=secret)
    )
    iq = synthetic.lora_packet(payload, sync_word=sync)
    for name, keys, decrypt, expected in [
        ("private", block, "public", "your key home"),
        ("missing", {}, "public", None),
        ("off", block, "off", None),
    ]:
        run = analyse_to(
            tmp_path,
            iq,
            name=name,
            manifest=_manifest(8, 62500, **{protocol: {"mode": "expect", "options": {"decrypt": decrypt}}}),
            mesh_key_block=keys,
        )
        result = whole(run, analyser=protocol)[0]["1"]
        assert result["packets"][0]["decrypted_with"] == expected
        assert result["packets"][0]["encrypted"] is (expected is None)
        assert encoded not in json.dumps(result)
        if expected:
            assert "decrypted with your key home" in result["table"]["rows"][0][-1]


def test_hashtag_project_and_config(tmp_path):
    hashtag = "#scotland"
    secret = hashlib.sha256(hashtag.encode()).digest()[:16]
    iq = synthetic.lora_packet(synthetic.meshcore_group_text(key=secret), sync_word=0x12)
    for name, block, options, expected in [
        ("config", {"meshcore_hashtags": [hashtag]}, {}, "#scotland (hashtag)"),
        ("project", {}, {"hashtags": [hashtag]}, "#scotland (hashtag)"),
        ("absent", {}, {}, None),
        ("off", {}, {"hashtags": [hashtag], "decrypt": "off"}, None),
    ]:
        run = analyse_to(
            tmp_path,
            iq,
            name=name,
            manifest=_manifest(8, 62500, meshcore={"mode": "expect", "options": options}),
            mesh_key_block=block,
        )
        assert whole(run, analyser="meshcore")[0]["1"]["packets"][0]["decrypted_with"] == expected


def test_single_keyup_reanalysis_uses_owner_keys_and_hashtags(tmp_path, monkeypatch):
    secret = os.urandom(16)
    monkeypatch.setenv("TEST_MESH_KEY", base64.b64encode(secret).decode())
    hashtag_secret = hashlib.sha256(b"#scotland").digest()[:16]
    for name, key, block, expected in [
        ("key", secret, {"meshcore": [{"name": "home", "key_env": "TEST_MESH_KEY"}]}, "your key home"),
        ("hashtag", hashtag_secret, {"meshcore_hashtags": ["#scotland"]}, "#scotland (hashtag)"),
    ]:
        iq = synthetic.lora_packet(synthetic.meshcore_group_text(key=key), sync_word=0x12)
        run = analyse_to(tmp_path, iq, name=name, manifest=_manifest(8, 62500, meshcore={"mode": "expect"}))
        assert whole(run, analyser="meshcore")[0]["1"]["packets"][0]["decrypted_with"] is None
        worker.analyse_keyup(run, 2, base_rev=1, number=1, analyser="meshcore", mesh_key_block=block)
        assert whole(run, 2, analyser="meshcore")[0]["1"]["packets"][0]["decrypted_with"] == expected


def test_lane_passes_names_only(tmp_path, monkeypatch):
    secret = base64.b64encode(os.urandom(16)).decode()
    monkeypatch.setenv("TEST_MESH_KEY", secret)
    block = {"meshcore": [{"name": "home", "key_env": "TEST_MESH_KEY"}]}
    lane = AnalysisLane(SimpleNamespace(root=tmp_path), Mock(), mesh_keys=block)
    monkeypatch.setattr("workbench.server.analysis_lane.revs.next_rev", lambda _: 1)
    popen = Mock(side_effect=RuntimeError("stop"))
    monkeypatch.setattr("workbench.server.analysis_lane.subprocess.Popen", popen)
    with pytest.raises(RuntimeError, match="stop"):
        lane._run(Job(ref=SimpleNamespace(dir=tmp_path, project="demo", id="run")))
    argv = popen.call_args.args[0]
    assert json.loads(argv[argv.index("--mesh-keys") + 1]) == block
    assert secret not in json.dumps(argv)


def test_worker_reports_invalid_key_without_value(tmp_path, monkeypatch):
    secret = "invalid-owner-secret!"
    monkeypatch.setenv("BAD_KEY", secret)
    iq = synthetic.lora_packet(synthetic.meshcore_group_text(), sync_word=0x12)
    block = {"meshcore": [{"name": "club", "key_env": "BAD_KEY"}, {"name": "absent", "key_env": "UNSET_KEY"}]}
    monkeypatch.delenv("UNSET_KEY", raising=False)
    run = analyse_to(tmp_path, iq, manifest=_manifest(8, 62500, meshcore={"mode": "expect"}), mesh_key_block=block)
    result = whole(run, analyser="meshcore")[0]["1"]
    assert "your key club: BAD_KEY is not a valid key" in result["notes"]
    assert "your key absent: UNSET_KEY is not set" in result["notes"]
    assert secret not in json.dumps(result)
