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
    "sites": [],
    "request_timeout": 5.0,
    "slow_response_ms": 1500.0,
    "uptime_file": "uptime.csv",
    "watch_interval_seconds": 60,
    "alert_threshold": 2,
    "alerts_file": "alerts.log",
    "status_file": "status.html",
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


def _resolve_project_path(config: dict[str, Any], key: str, default: str) -> Path:
    """Resolve a configured file path against :data:`BASE_DIR` if relative."""
    file_path = Path(config.get(key, default))
    if file_path.is_absolute():
        return file_path
    return BASE_DIR / file_path


def resolve_history_path(config: dict[str, Any]) -> Path:
    """Resolve the location of the run history file.

    Absolute paths are preserved as-is; relative paths are resolved against
    :data:`BASE_DIR` so history stays inside the project directory.

    Args:
        config: Loaded configuration dictionary.

    Returns:
        Resolved :class:`pathlib.Path` pointing to the history JSON file.
    """
    return _resolve_project_path(config, "history_file", "history.json")


def resolve_uptime_path(config: dict[str, Any]) -> Path:
    """Resolve the location of the website uptime CSV log.

    Absolute paths are preserved as-is; relative paths are resolved against
    :data:`BASE_DIR` so uptime logs stay inside the project directory.

    Args:
        config: Loaded configuration dictionary.

    Returns:
        Resolved :class:`pathlib.Path` pointing to the uptime CSV file.
    """
    return _resolve_project_path(config, "uptime_file", "uptime.csv")


def resolve_alerts_path(config: dict[str, Any]) -> Path:
    """Resolve the location of the alert log file (``alerts.log``)."""
    return _resolve_project_path(config, "alerts_file", "alerts.log")


def resolve_status_path(config: dict[str, Any]) -> Path:
    """Resolve the location of the generated HTML status page (``status.html``)."""
    return _resolve_project_path(config, "status_file", "status.html")
