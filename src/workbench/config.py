import ipaddress
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from workbench import decoders
from workbench.paths import default_config_path, default_data_dir
from workbench.public_url import parse_cloudflare_team, parse_public_url
from workbench.reader import ENGINES

FREQUENCY_RANGE = (500_000.0, 1_700_000_000.0)
HF_UPPER_HZ = 24_000_000.0

ALLOWED_CLAUDE_MODELS = frozenset({"claude-sonnet-5-5", "claude-opus-5-5"})
_KEY_ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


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
    public_url: str | None = None  # the https address a reverse proxy serves this at, base path included
    auth: Literal["token", "cloudflare", "off"] = "token"  # how a request to public_url proves who it is
    cloudflare: dict = field(default_factory=dict)  # {"team", "aud"}: the Cloudflare Access app, for auth cloudflare
    cookie_days: int = 365  # lifetime of the pairing cookie
    data_dir: Path = field(default_factory=default_data_dir)
    disk_cap_bytes: int = 10 * 2**30
    recorder: Literal["librtlsdr", "rtl_sdr"] = "librtlsdr"
    dongle: DongleDefaults = field(default_factory=DongleDefaults)
    default_frequency_hz: float = 433_400_000.0
    projects: list[Path] = field(default_factory=list)
    plugin_memory_bytes: int = 2 * 2**30  # address-space limit of each project analyser's process
    screen_reader: dict = field(
        default_factory=dict
    )  # {"engine": "off" | "fake" | "anthropic", "delay_s"?}; empty: off, fake in --demo
    decoders: dict = field(
        default_factory=dict
    )  # {"dmr"|"p25"|"nxdn"|"dpmr": {"argv": [...], "timeout_s"?}}: the owner's own voice decoders (docs/guide/voice-decoder.md)
    mesh_keys: dict = field(default_factory=dict)  # Names and environment variable names, never key values.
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


def _validate_anthropic_block(anthropic: object, *, engine: str | None) -> dict:
    if anthropic is None:
        anthropic = {}
    if not isinstance(anthropic, dict):
        raise ConfigError("screen_reader.anthropic must be a JSON object")
    _object(anthropic, "screen_reader.anthropic", {"model": None, "key_env": None, "send_photos": None})
    model = anthropic.get("model", "claude-sonnet-5-5")
    if not isinstance(model, str):
        raise ConfigError("screen_reader.anthropic.model must be claude-sonnet-5-5 or claude-opus-5-5")
    if re.search(r"claude-haiku", model, re.IGNORECASE):
        raise ConfigError(
            "Haiku is not accurate enough to read radio screens: use claude-sonnet-5-5 or claude-opus-5-5"
        )
    if model not in ALLOWED_CLAUDE_MODELS:
        raise ConfigError("screen_reader.anthropic.model must be claude-sonnet-5-5 or claude-opus-5-5")
    key_env = anthropic.get("key_env", "ANTHROPIC_API_KEY")
    if not isinstance(key_env, str) or not _KEY_ENV_RE.fullmatch(key_env):
        raise ConfigError("screen_reader.anthropic.key_env must be an environment variable name")
    send_photos = anthropic.get("send_photos")
    if send_photos is None:
        send_photos = False
    if type(send_photos) is not bool:
        raise ConfigError("screen_reader.anthropic.send_photos must be true or false")
    if engine == "anthropic" and not send_photos:
        raise ConfigError(
            "The Claude reader sends photos to the Claude API: set screen_reader.anthropic.send_photos to true to allow it"
        )
    filled = dict(anthropic)
    filled.setdefault("model", model)
    filled.setdefault("key_env", key_env)
    filled["send_photos"] = send_photos
    return filled


def _validate_mesh_keys(block: object) -> dict:
    _object(block, "mesh_keys", {"meshtastic": None, "meshcore": None, "meshcore_hashtags": None})
    for protocol in ("meshtastic", "meshcore"):
        entries = block.get(protocol, [])
        if not isinstance(entries, list) or len(entries) > 8:
            raise ConfigError(f"mesh_keys.{protocol} must be a list of at most 8 keys")
        seen = set()
        for entry in entries:
            where = f"mesh_keys.{protocol}"
            fields = {"name": None, "key_env": None}
            if protocol == "meshtastic":
                fields["channel"] = None
            _object(entry, where, fields)
            name, env = entry.get("name"), entry.get("key_env")
            if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", name):
                raise ConfigError(f"{where}.name must be a lowercase key name")
            if name in seen:
                raise ConfigError(f"{where}.name must be unique")
            seen.add(name)
            if not isinstance(env, str) or not _KEY_ENV_RE.fullmatch(env):
                raise ConfigError(f"{where}.key_env must be an environment variable name")
            if "channel" in entry and (not isinstance(entry["channel"], str) or not entry["channel"]):
                raise ConfigError(f"{where}.channel must be a non-empty channel name")
    hashtags = block.get("meshcore_hashtags", [])
    if not isinstance(hashtags, list) or any(
        not isinstance(x, str) or len(x) < 2 or not x.startswith("#") for x in hashtags
    ):
        raise ConfigError("mesh_keys.meshcore_hashtags must be a list of names starting with #")
    return block


def _validate_auth(cfg: Config) -> None:
    if cfg.auth not in ("token", "cloudflare", "off"):
        raise ConfigError("auth must be token, cloudflare or off")
    if type(cfg.cookie_days) is not int or not 1 <= cfg.cookie_days <= 3650:
        raise ConfigError("cookie_days must be an integer from 1 to 3650")
    _object(cfg.cloudflare, "cloudflare", {"team": None, "aud": None})
    if cfg.auth != "token" and cfg.public_url is None:
        raise ConfigError(f"auth {cfg.auth} applies to the public address: set public_url, or set auth to token")
    if cfg.auth != "cloudflare":
        return
    team, aud = cfg.cloudflare.get("team"), cfg.cloudflare.get("aud")
    if not team or not aud:
        raise ConfigError(
            "auth cloudflare needs cloudflare.team (your <team>.cloudflareaccess.com name) and cloudflare.aud "
            "(the Access application's AUD tag)"
        )
    try:
        team = parse_cloudflare_team(team)
    except ValueError as exc:
        raise ConfigError(str(exc)) from None
    if not isinstance(aud, str) or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,256}", aud):
        raise ConfigError("cloudflare.aud must be the Access application's AUD tag")
    cfg.cloudflare = {"team": team, "aud": aud}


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
    if cfg.public_url is not None:
        try:
            cfg.public_url = parse_public_url(cfg.public_url).url
        except ValueError as exc:
            raise ConfigError(str(exc)) from None
    _validate_auth(cfg)
    cfg.mesh_keys = _validate_mesh_keys(cfg.mesh_keys)
    if type(cfg.disk_cap_bytes) is not int or cfg.disk_cap_bytes <= 0:
        raise ConfigError("disk_cap_bytes must be a positive integer")
    if type(cfg.plugin_memory_bytes) is not int or not 64 * 2**20 <= cfg.plugin_memory_bytes <= 64 * 2**30:
        raise ConfigError("plugin_memory_bytes must be an integer from 67108864 (64 MiB) to 68719476736 (64 GiB)")
    if cfg.recorder not in ("librtlsdr", "rtl_sdr"):
        raise ConfigError("recorder must be librtlsdr or rtl_sdr")

    if not isinstance(cfg.screen_reader, dict):
        raise ConfigError("screen_reader must be a JSON object")
    _object(cfg.screen_reader, "screen_reader", {"engine": None, "delay_s": None, "anthropic": None})
    engine = cfg.screen_reader.get("engine")
    if cfg.screen_reader and engine not in (None, *ENGINES):
        raise ConfigError("screen_reader.engine must be off, fake or anthropic")
    delay = cfg.screen_reader.get("delay_s", 0)
    if "delay_s" in cfg.screen_reader and engine is None:
        raise ConfigError("screen_reader.engine must be off, fake or anthropic")
    if "delay_s" in cfg.screen_reader and (engine != "fake" or type(delay) not in (int, float) or not 0 <= delay <= 30):
        raise ConfigError("screen_reader.delay_s is a number from 0 to 30, for the fake engine only")
    if "anthropic" in cfg.screen_reader:
        cfg.screen_reader["anthropic"] = _validate_anthropic_block(cfg.screen_reader["anthropic"], engine=engine)
    elif engine == "anthropic":
        cfg.screen_reader["anthropic"] = _validate_anthropic_block(None, engine=engine)

    if not isinstance(cfg.decoders, dict):
        raise ConfigError("decoders must be a JSON object")
    _object(cfg.decoders, "decoders", dict.fromkeys(decoders.MODES))
    for mode in decoders.MODES:
        if mode in cfg.decoders:
            try:
                cfg.decoders = {**cfg.decoders, mode: decoders.validate(mode, cfg.decoders[mode])}
            except ValueError as exc:
                raise ConfigError(f"decoders.{mode}: {exc}") from None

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
        if not FREQUENCY_RANGE[0] <= freq <= FREQUENCY_RANGE[1]:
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
    if not FREQUENCY_RANGE[0] <= value <= FREQUENCY_RANGE[1]:
        raise ValueError("frequency out of range")
    return value
