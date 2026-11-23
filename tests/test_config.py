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
        ({"default_frequency_hz": "10M"}, "default_frequency_hz"),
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


@pytest.mark.parametrize(
    ("setting", "message"),
    [
        ({"engine": "anthropic"}, "screen_reader.engine must be off or fake"),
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
        coerce_frequency("10M")


@pytest.mark.parametrize("text", ["433.4M", "433400kHz", " 433.4 ", "433400000"])
def test_parse_frequency(text):
    assert parse_frequency(text) == 433_400_000
