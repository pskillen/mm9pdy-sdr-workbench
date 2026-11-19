from pathlib import Path


def default_config_path() -> Path:
    return Path.home() / ".config/sdr-workbench/config.json"


def default_data_dir() -> Path:
    return Path.home() / ".local/share/sdr-workbench"
