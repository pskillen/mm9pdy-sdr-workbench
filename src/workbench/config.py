import ipaddress
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from workbench.paths import default_config_path, default_data_dir


class ConfigError(ValueError):
    pass


@dataclass
class DongleDefaults:
    gain_db: float | Literal["auto"] = "auto"
    digital_agc: bool = False
    ppm: int = 0
    sample_rate: int = 240_000
    offset_hz: int = 50_000


@dataclass
class Config:
    bind: str = "127.0.0.1"
    port: int = 8766
    tls: Literal["auto", "on", "off"] = "auto"  # auto: HTTPS on a LAN bind, plain HTTP on loopback
    data_dir: Path = field(default_factory=default_data_dir)
    disk_cap_bytes: int = 10 * 2**30
    recorder: Literal["librtlsdr", "rtl_sdr"] = "librtlsdr"
    dongle: DongleDefaults = field(default_factory=DongleDefaults)
    default_frequency_hz: float = 433_400_000.0
    projects: list[Path] = field(default_factory=list)
    plugin_memory_bytes: int = 2 * 2**30  # address-space limit of each project analyser's process
    screen_reader: dict = field(
        default_factory=dict
    )  # {"engine": "off" | "fake", "delay_s"?}; empty: off, fake in --demo
    config_path: Path | None = None  # where this was read from (not a config key); a running server re-reads it


def _object(value, key: str, fields: dict) -> dict:
    if not isinstance(value, dict):
        raise ConfigError(f"{key} must be a JSON object")
    for name in value:
        if name not in fields:
            raise ConfigError(f"Unknown {key} key: {name}")
    return value


def _path(value, key: str, parent: Path) -> Path:
    if not isinstance(value, str) or not value or "\0" in value:
        raise ConfigError(f"{key} must be a non-empty path")
    return parent / Path(value).expanduser()


def load_config(path: Path | None = None, *, data: Path | None = None) -> Config:
    path = (path if path is not None else default_config_path()).expanduser()
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        values = {}
    except (OSError, ValueError) as exc:
        raise ConfigError(f"Could not read config {path}: {exc}") from exc

    _object(values, "config", {name: None for name in Config.__dataclass_fields__ if name != "config_path"})
    cfg = Config(**values)
    cfg.config_path = path
    if not isinstance(cfg.bind, str) or not cfg.bind:
        raise ConfigError("bind must be a non-empty address")
    if type(cfg.port) is not int or not 0 <= cfg.port <= 65535:
        raise ConfigError("port must be an integer from 0 to 65535")
    if cfg.tls not in ("auto", "on", "off"):
        raise ConfigError("tls must be auto, on or off")
    if type(cfg.disk_cap_bytes) is not int or cfg.disk_cap_bytes <= 0:
        raise ConfigError("disk_cap_bytes must be a positive integer")
    if type(cfg.plugin_memory_bytes) is not int or not 64 * 2**20 <= cfg.plugin_memory_bytes <= 64 * 2**30:
        raise ConfigError("plugin_memory_bytes must be an integer from 67108864 (64 MiB) to 68719476736 (64 GiB)")
    if cfg.recorder not in ("librtlsdr", "rtl_sdr"):
        raise ConfigError("recorder must be librtlsdr or rtl_sdr")

    if not isinstance(cfg.screen_reader, dict):
        raise ConfigError("screen_reader must be a JSON object")
    _object(cfg.screen_reader, "screen_reader", {"engine": None, "delay_s": None})
    if cfg.screen_reader and cfg.screen_reader.get("engine") not in ("off", "fake"):
        raise ConfigError("screen_reader.engine must be off or fake")
    delay = cfg.screen_reader.get("delay_s", 0)
    if "delay_s" in cfg.screen_reader and (
        cfg.screen_reader["engine"] != "fake" or type(delay) not in (int, float) or not 0 <= delay <= 30
    ):
        raise ConfigError("screen_reader.delay_s is a number from 0 to 30, for the fake engine only")

    dongle = DongleDefaults(**_object(values.get("dongle", {}), "dongle", DongleDefaults.__dataclass_fields__))
    if dongle.gain_db != "auto" and (type(dongle.gain_db) not in (int, float) or not math.isfinite(dongle.gain_db)):
        raise ConfigError("dongle.gain_db must be a finite number or auto")
    if type(dongle.digital_agc) is not bool:
        raise ConfigError("dongle.digital_agc must be true or false")
    for key in ("ppm", "sample_rate", "offset_hz"):
        if type(getattr(dongle, key)) is not int:
            raise ConfigError(f"dongle.{key} must be an integer")
    if dongle.sample_rate <= 0:
        raise ConfigError("dongle.sample_rate must be positive")
    cfg.dongle = dongle

    try:
        cfg.default_frequency_hz = coerce_frequency(cfg.default_frequency_hz)
    except (ValueError, OverflowError) as exc:
        raise ConfigError(f"default_frequency_hz: {exc}") from exc
    if not isinstance(cfg.projects, list):
        raise ConfigError("projects must be a list of paths")
    cfg.projects = [_path(project, "projects", path.parent) for project in cfg.projects]
    if data is not None:
        cfg.data_dir = data.expanduser()
    elif "data_dir" in values:
        cfg.data_dir = _path(values["data_dir"], "data_dir", path.parent)
    return cfg


def resolve_tls(setting: str, bind: str) -> bool:
    """Whether a listener on `bind` serves HTTPS: `auto` is on for a LAN address and off for loopback."""
    if setting != "auto":
        return setting == "on"
    try:
        return not ipaddress.ip_address(bind).is_loopback
    except ValueError:
        return False


def coerce_frequency(value) -> float:
    """A number below 10 kHz is megahertz (`433.4`); everything else is hertz or a suffixed string."""
    if isinstance(value, bool) or value is None:
        raise ValueError("empty frequency")
    if isinstance(value, (int, float)):
        freq = float(value)
        if freq < 10_000:
            freq *= 1e6
        if not 24e6 < freq < 1.7e9:
            raise ValueError("frequency out of range")
        return freq
    return parse_frequency(str(value))


def parse_frequency(text: str) -> float:
    """Accept `433.4M`, `433400k`, `433.4` (MHz when the number is small) or hertz."""
    s = str(text).strip().upper().replace("HZ", "")
    if not s:
        raise ValueError("empty frequency")
    mul = 1.0
    if s.endswith("M"):
        mul, s = 1e6, s[:-1]
    elif s.endswith("K"):
        mul, s = 1e3, s[:-1]
    value = float(s) * mul
    if mul == 1.0 and value < 10_000:
        value *= 1e6
    if not 24e6 < value < 1.7e9:
        raise ValueError("frequency out of range")
    return value
