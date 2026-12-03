import json

import pytest

from workbench.config import ConfigError, DongleDefaults, coerce_frequency, load_config, parse_frequency
from workbench.paths import default_config_path, default_data_dir


def test_defaults(tmp_path):
    cfg = load_config(tmp_path / "missing.json")
    assert default_config_path().as_posix().endswith("/.config/sdr-workbench/config.json")
    assert cfg.data_dir == default_data_dir()
    assert cfg.bind == "127.0.0.1"
    assert cfg.port == 8766
    assert cfg.disk_cap_bytes == 10 * 2**30
    assert cfg.recorder == "librtlsdr"
    assert cfg.dongle == DongleDefaults("auto", False, 0, 240_000, 50_000)
    assert cfg.default_frequency_hz == 433_400_000.0
    assert cfg.projects == []


def test_config_and_data_override(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "bind": "192.168.1.20",
                "port": 9000,
                "data_dir": "bench",
                "disk_cap_bytes": 1024,
                "recorder": "rtl_sdr",
                "dongle": {"gain_db": 18.5, "ppm": -3},
                "default_frequency_hz": "145.5M",
                "projects": ["projects/example"],
            }
        ),
        encoding="utf-8",
    )
    cfg = load_config(path)
    assert (cfg.bind, cfg.port) == ("192.168.1.20", 9000)
    assert cfg.data_dir == tmp_path / "bench"
    assert cfg.disk_cap_bytes == 1024
    assert cfg.recorder == "rtl_sdr"
    assert cfg.dongle == DongleDefaults(gain_db=18.5, ppm=-3)
    assert cfg.default_frequency_hz == 145_500_000.0
    assert cfg.projects == [tmp_path / "projects/example"]
    assert load_config(path, data=tmp_path / "override").data_dir == tmp_path / "override"


@pytest.mark.parametrize(
    ("values", "key"),
    [
        ({"porrt": 9000}, "porrt"),
        ({"dongle": {"gain": 18}}, "gain"),
        ({"port": True}, "port"),
        ({"recorder": "other"}, "recorder"),
        ({"default_frequency_hz": "400k"}, "default_frequency_hz"),
    ],
)
def test_invalid_config_names_key(tmp_path, values, key):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(values), encoding="utf-8")
    with pytest.raises(ConfigError, match=key):
        load_config(path)


def test_screen_reader_defaults_to_empty_and_accepts_off_and_fake(tmp_path):
    path = tmp_path / "config.json"
    assert load_config(tmp_path / "missing.json").screen_reader == {}
    for setting in ({"engine": "off"}, {"engine": "fake"}, {"engine": "fake", "delay_s": 0.5}):
        path.write_text(json.dumps({"screen_reader": setting}), encoding="utf-8")
        assert load_config(path).screen_reader == setting


def test_anthropic_defaults_and_refusals(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "screen_reader": {
                    "engine": "anthropic",
                    "anthropic": {"send_photos": True},
                }
            }
        ),
        encoding="utf-8",
    )
    loaded = load_config(path).screen_reader
    assert loaded["anthropic"]["model"] == "claude-sonnet-5-5"
    assert loaded["anthropic"]["key_env"] == "ANTHROPIC_API_KEY"

    path.write_text(
        json.dumps({"screen_reader": {"engine": "anthropic", "anthropic": {"model": "claude-sonnet-5-5"}}}),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="send_photos"):
        load_config(path)

    path.write_text(
        json.dumps(
            {"screen_reader": {"engine": "anthropic", "anthropic": {"send_photos": True, "model": "bad model"}}}
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="model"):
        load_config(path)

    path.write_text(
        json.dumps(
            {
                "screen_reader": {
                    "engine": "anthropic",
                    "anthropic": {"send_photos": True, "model": "claude-haiku-5-5"},
                }
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="Haiku is not accurate enough"):
        load_config(path)

    path.write_text(
        json.dumps(
            {
                "screen_reader": {
                    "engine": "anthropic",
                    "anthropic": {"send_photos": True, "model": "claude-sonnet-5-5-20260101"},
                }
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="claude-sonnet-5-5 or claude-opus-5-5"):
        load_config(path)

    path.write_text(
        json.dumps(
            {
                "screen_reader": {
                    "engine": "off",
                    "anthropic": {"send_photos": "yes", "model": "claude-sonnet-5-5"},
                }
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="send_photos"):
        load_config(path)


@pytest.mark.parametrize("key_env", ["1KEY", "É", "A-B"])
def test_a_bad_anthropic_key_env_name_is_refused(tmp_path, key_env):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "screen_reader": {
                    "engine": "anthropic",
                    "anthropic": {"send_photos": True, "key_env": key_env},
                }
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="key_env"):
        load_config(path)


def test_anthropic_key_env_accepts_a_valid_name(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "screen_reader": {
                    "engine": "anthropic",
                    "anthropic": {"send_photos": True, "key_env": "MY_KEY"},
                }
            }
        ),
        encoding="utf-8",
    )
    assert load_config(path).screen_reader["anthropic"]["key_env"] == "MY_KEY"


@pytest.mark.parametrize(
    ("setting", "message"),
    [
        ({"engine": 3}, "screen_reader.engine"),
        ({"delay_s": 1}, "screen_reader.engine"),
        ({"engine": "fake", "key": "x"}, "Unknown screen_reader key: key"),
        ({"engine": "fake", "delay_s": -1}, "screen_reader.delay_s"),
        ({"engine": "off", "delay_s": 1}, "screen_reader.delay_s"),
        ("fake", "screen_reader must be a JSON object"),
    ],
)
def test_a_bad_screen_reader_is_refused(tmp_path, setting, message):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"screen_reader": setting}), encoding="utf-8")
    with pytest.raises(ConfigError, match=message):
        load_config(path)


def test_coerce_frequency():
    assert coerce_frequency("433.4M") == 433.4e6
    assert coerce_frequency(433.4) == 433.4e6
    assert coerce_frequency(433_400_000) == 433_400_000
    with pytest.raises(ValueError):
        coerce_frequency("400k")


@pytest.mark.parametrize("text", ["433.4M", "433400kHz", " 433.4 ", "433400000"])
def test_parse_frequency(text):
    assert parse_frequency(text) == 433_400_000


@pytest.mark.parametrize("value", ["auto", "on", "off"])
def test_tls_accepts_its_three_values(tmp_path, value):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"tls": value}), encoding="utf-8")
    assert load_config(path).tls == value


@pytest.mark.parametrize("value", ["yes", True, "", None, 1])
def test_tls_refuses_anything_else(tmp_path, value):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"tls": value}), encoding="utf-8")
    with pytest.raises(ConfigError, match="tls must be auto, on or off"):
        load_config(path)


def test_tls_defaults_to_auto(tmp_path):
    assert load_config(tmp_path / "missing.json").tls == "auto"


@pytest.mark.parametrize(
    ("setting", "bind", "expected"),
    [
        ("auto", "127.0.0.1", False),
        ("auto", "::1", False),
        ("auto", "192.168.1.20", True),
        ("auto", "fd00::5", True),
        ("on", "127.0.0.1", True),
        ("off", "192.168.1.20", False),
    ],
)
def test_resolve_tls(setting, bind, expected):
    from workbench.config import resolve_tls

    assert resolve_tls(setting, bind) is expected


def test_mesh_keys_config(tmp_path):
    block = {
        "meshtastic": [{"name": "home", "key_env": "MT_HOME", "channel": "Home"}],
        "meshcore": [{"name": "club", "key_env": "MC_CLUB"}],
        "meshcore_hashtags": ["#scotland"],
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"mesh_keys": block}))
    assert load_config(path).mesh_keys == block


@pytest.mark.parametrize(
    "block",
    [
        [],
        {"other": []},
        {"meshtastic": {}},
        {"meshtastic": [{}]},
        {"meshtastic": [{"name": "Bad", "key_env": "OK"}]},
        {"meshtastic": [{"name": "ok", "key_env": "bad-var"}]},
        {"meshtastic": [{"name": "ok", "key_env": "OK", "channel": ""}]},
        {"meshcore": [{"name": "ok", "key_env": "OK", "channel": "x"}]},
        {"meshcore": [{"name": "ok", "key_env": "OK"}] * 2},
        {"meshcore": [{"name": str(i), "key_env": "OK"} for i in range(9)]},
        {"meshcore_hashtags": ["scotland"]},
    ],
)
def test_bad_mesh_keys_config(tmp_path, block):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"mesh_keys": block}))
    with pytest.raises(ConfigError, match="mesh_keys"):
        load_config(path)


@pytest.mark.parametrize("value", [7.15, "7.15", "7.15M", "7150k", 7_150_000])
def test_hf_frequency_coercion(value):
    assert coerce_frequency(value) == 7_150_000


@pytest.mark.parametrize("value", ["7.15", "7.15M", "7150k", "7150000"])
def test_hf_frequency_parsing(value):
    assert parse_frequency(value) == 7_150_000


def test_frequency_limits():
    assert coerce_frequency("10M") == 10e6
    assert coerce_frequency("500k") == 500_000
    assert coerce_frequency("1700M") == 1.7e9
    for value in ("400k", "1800M", 10_000):
        with pytest.raises(ValueError):
            coerce_frequency(value)
