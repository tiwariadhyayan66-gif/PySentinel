"""Configuration loading and path resolution for PySentinel.

Centralizes default settings and JSON parsing so thresholds and watched
directories can be adjusted in ``config.json`` without editing source code.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# Anchor default paths to the package directory so CLI invocations work
# consistently regardless of the caller's current working directory.
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = BASE_DIR / "config.json"

# Warning thresholds default to None so each check subclass derives a sensible
# threshold relative to its own fail limit when a partial config omits them.
DEFAULT_CONFIG: dict[str, Any] = {
    "disk_path": "/",
    "min_free_percent": 10.0,
    "warn_free_percent": None,
    "folders": ["."],
    "max_folder_mb": 500.0,
    "warn_folder_mb": None,
    "max_file_mb": 100.0,
    "warn_file_mb": None,
    "backup_folder": ".",
    "max_age_days": 7.0,
    "fail_age_days": None,
    "history_file": "history.json",
    "max_history_runs": 50,
}


def load_config(path: str | Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    """Read a JSON configuration file and merge it with safe defaults.

    Args:
        path: Path to the JSON configuration file.

    Returns:
        Merged configuration dictionary containing all default keys.

    Raises:
        FileNotFoundError: If ``path`` does not exist.
        json.JSONDecodeError: If the file contains invalid JSON.
        ValueError: If the top-level JSON value is not an object.
    """
    config_path = Path(path)
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with config_path.open("r", encoding="utf-8") as handle:
        user_config = json.load(handle)

    if not isinstance(user_config, dict):
        raise ValueError(f"Config file must contain a JSON object: {config_path}")

    merged = dict(DEFAULT_CONFIG)
    merged.update(user_config)
    return merged


def resolve_history_path(config: dict[str, Any]) -> Path:
    """Resolve the location of the run history file.

    Absolute paths are preserved as-is; relative paths are resolved against
    :data:`BASE_DIR` so history stays inside the project directory.

    Args:
        config: Loaded configuration dictionary.

    Returns:
        Resolved :class:`pathlib.Path` pointing to the history JSON file.
    """
    history_path = Path(config.get("history_file", "history.json"))
    if history_path.is_absolute():
        return history_path
    return BASE_DIR / history_path
