"""Configurable system health checks for PySentinel.

This module defines the base :class:`Check` interface, a lightweight registry
for automatic discovery, and built-in subclasses for disk capacity, folder
size, largest file size, and backup freshness.

Every check returns a normalized result dictionary::

    {"name": "<check name>", "status": "OK" | "WARN" | "FAIL", "detail": "<summary>"}

To add a new check without modifying ``main.py``, subclass ``Check``, decorate
it with ``@register_check``, and implement both ``run()`` and ``from_config()``.
"""

from __future__ import annotations

import os
import shutil
import time
from typing import Any

# Type alias and module-level registry populated by @register_check.
CheckClass = type["Check"]
CHECK_REGISTRY: list[CheckClass] = []

# Directories excluded during recursive scans so tooling/VCS metadata
# does not skew folder sizes, largest-file detection, or file-age checks.
IGNORED_DIRS = frozenset({"__pycache__", ".git"})

BYTES_PER_MB = 1024.0 * 1024.0
SECONDS_PER_DAY = 86400.0


# ---------------------------------------------------------------------------
# Registry & shared helpers
# ---------------------------------------------------------------------------


def register_check(cls: CheckClass) -> CheckClass:
    """Register a :class:`Check` subclass for automatic discovery.

    Args:
        cls: Concrete subclass of :class:`Check`.

    Returns:
        The same class unchanged, allowing use as a decorator.
    """
    if cls not in CHECK_REGISTRY:
        CHECK_REGISTRY.append(cls)
    return cls


def human_size(num_bytes: int | float) -> str:
    """Format a byte count using binary units (B, KB, MB, GB, TB).

    Args:
        num_bytes: Raw size in bytes.

    Returns:
        Human-readable size string (e.g., ``"5.0 MB"`` or ``"512 B"``).
    """
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(size) < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} TB"


def _format_mb_limit(limit_mb: float) -> str:
    """Format a megabyte threshold cleanly for human-readable output.

    Positive fractional limits (e.g., ``0.005`` MB) are rendered in KB via
    :func:`human_size` rather than rounding to ``"0.0 MB"``. Non-positive
    limits are displayed literally so invalid thresholds remain obvious.
    """
    if limit_mb <= 0:
        return f"{limit_mb:.1f} MB"
    return human_size(limit_mb * BYTES_PER_MB)


def _normalize_folders(value: Any) -> list[str]:
    """Normalize a config ``folders`` setting into a list of path strings.

    Prevents a common configuration mistake where a single string such as
    ``"~/Downloads"`` would otherwise be iterated character by character.
    """
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        return [str(item) for item in value if isinstance(item, str) and item.strip()]
    return []


def _expand(path: str) -> str:
    """Expand a leading ``~`` to the current user's home directory."""
    return os.path.expanduser(path)


def _walk_files(path: str) -> list[tuple[int, float, str]]:
    """Collect metadata for all regular, readable files beneath ``path``.

    Skips ignored directories (``__pycache__``, ``.git``), symbolic links
    (to avoid double-counting or broken-link failures), and entries that raise
    permission or OS errors on restricted system paths.

    Returns:
        List of ``(size_bytes, mtime_epoch, filepath)`` tuples.
    """
    files: list[tuple[int, float, str]] = []
    for root, dirs, names in os.walk(path):
        # Prune ignored directories in place so os.walk does not descend into them.
        dirs[:] = [d for d in dirs if d not in IGNORED_DIRS]
        for name in names:
            filepath = os.path.join(root, name)
            try:
                stat = os.stat(filepath)
                if not os.path.islink(filepath):
                    files.append((stat.st_size, stat.st_mtime, filepath))
            except (PermissionError, FileNotFoundError, OSError):
                # Inaccessible or transient files should not abort the entire scan.
                continue
    return files


# ---------------------------------------------------------------------------
# Base class
# ---------------------------------------------------------------------------


class Check:
    """Abstract base class defining the contract for all health checks.

    Attributes:
        name: Display name shown in terminal reports and history summaries.
    """

    def __init__(self, name: str) -> None:
        self.name = name

    def make_result(self, status: str, detail: str) -> dict[str, str]:
        """Build a standardized result payload.

        Args:
            status: Outcome severity (``"OK"``, ``"WARN"``, or ``"FAIL"``).
            detail: Human-readable explanation of the measured value and limit.

        Returns:
            Dictionary containing ``name``, ``status``, and ``detail`` keys.
        """
        return {
            "name": self.name,
            "status": status,
            "detail": detail,
        }

    def run(self) -> dict[str, str]:
        """Execute the health check.

        Raises:
            NotImplementedError: Subclasses must override this method.
        """
        raise NotImplementedError("Subclasses must implement run().")

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> list["Check"]:
        """Instantiate one or more checks from the loaded configuration dict.

        Raises:
            NotImplementedError: Subclasses must override this method.
        """
        raise NotImplementedError("Subclasses must implement from_config().")


# ---------------------------------------------------------------------------
# Built-in check subclasses
# ---------------------------------------------------------------------------


@register_check
class DiskSpaceCheck(Check):
    """Ensure free disk space remains above configured percentage thresholds."""

    def __init__(
        self,
        path: str = "/",
        min_free_percent: float = 10.0,
        warn_free_percent: float | None = None,
        name: str | None = None,
    ) -> None:
        """Initialize a disk space check.

        Args:
            path: Mount point or directory path whose filesystem is measured.
            min_free_percent: Free-space percentage below which the check fails.
            warn_free_percent: Warning threshold. Defaults to ``1.5x``
                ``min_free_percent`` when omitted.
            name: Optional custom label for reporting.
        """
        super().__init__(name or f"DiskSpace ({path})")
        self.path = path
        self.min_free_percent = float(min_free_percent)
        if warn_free_percent is None:
            self.warn_free_percent = self.min_free_percent * 1.5
        else:
            self.warn_free_percent = float(warn_free_percent)

    def run(self) -> dict[str, str]:
        """Measure free disk space percentage and evaluate thresholds."""
        target = _expand(self.path)
        if not os.path.exists(target):
            return self.make_result("FAIL", f"Path does not exist: {self.path}")

        try:
            usage = shutil.disk_usage(target)
        except (PermissionError, OSError) as exc:
            return self.make_result("FAIL", f"Could not read disk usage: {exc}")

        if usage.total == 0:
            return self.make_result("FAIL", f"Reported total disk size is 0 for {self.path}")

        free_pct = (usage.free / usage.total) * 100.0
        detail = (
            f"{free_pct:.1f}% free "
            f"({human_size(usage.free)} free / {human_size(usage.total)} total; "
            f"min {self.min_free_percent:.1f}%)"
        )

        # Explicitly fail when min_free_percent exceeds 100% (impossible threshold).
        if free_pct < self.min_free_percent or self.min_free_percent > 100.0:
            return self.make_result("FAIL", detail)
        if free_pct < self.warn_free_percent:
            return self.make_result("WARN", detail)
        return self.make_result("OK", detail)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> list[Check]:
        """Create a :class:`DiskSpaceCheck` from configuration settings."""
        path = config.get("disk_path", "/")
        min_free = config.get("min_free_percent", 10.0)
        warn_free = config.get("warn_free_percent")
        return [cls(path=path, min_free_percent=min_free, warn_free_percent=warn_free)]


@register_check
class FolderSizeCheck(Check):
    """Ensure the total size of a folder stays below a configured MB limit."""

    def __init__(
        self,
        path: str,
        max_folder_mb: float = 500.0,
        warn_folder_mb: float | None = None,
        name: str | None = None,
    ) -> None:
        """Initialize a folder size check.

        Args:
            path: Directory to scan recursively.
            max_folder_mb: Failure threshold in megabytes.
            warn_folder_mb: Warning threshold in megabytes. Defaults to ``80%``
                of ``max_folder_mb`` when omitted.
            name: Optional custom label for reporting.
        """
        super().__init__(name or f"FolderSize ({path})")
        self.path = path
        self.max_folder_mb = float(max_folder_mb)
        if warn_folder_mb is None:
            self.warn_folder_mb = self.max_folder_mb * 0.8
        else:
            self.warn_folder_mb = float(warn_folder_mb)

    def run(self) -> dict[str, str]:
        """Sum all readable file sizes under ``self.path`` and evaluate limits."""
        target = _expand(self.path)
        if not os.path.exists(target):
            return self.make_result("FAIL", f"Folder not found: {self.path}")
        if not os.path.isdir(target):
            return self.make_result("FAIL", f"Path is not a folder: {self.path}")

        files = _walk_files(target)
        total_bytes = sum(size for size, _, _ in files)
        total_mb = total_bytes / BYTES_PER_MB
        detail = (
            f"{human_size(total_bytes)} across {len(files)} file(s) "
            f"(limit {_format_mb_limit(self.max_folder_mb)})"
        )

        # Treat non-positive limits as an explicit failure even for empty folders.
        if self.max_folder_mb <= 0 or total_mb > self.max_folder_mb:
            return self.make_result("FAIL", detail)
        if total_mb > self.warn_folder_mb:
            return self.make_result("WARN", detail)
        return self.make_result("OK", detail)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> list[Check]:
        """Create one :class:`FolderSizeCheck` per configured watched folder."""
        folders = _normalize_folders(config.get("folders", ["."]))
        max_mb = config.get("max_folder_mb", 500.0)
        warn_mb = config.get("warn_folder_mb")
        return [
            cls(path=folder, max_folder_mb=max_mb, warn_folder_mb=warn_mb)
            for folder in folders
        ]


@register_check
class LargeFileCheck(Check):
    """Detect any single file inside a folder exceeding a configured MB limit."""

    def __init__(
        self,
        path: str,
        max_file_mb: float = 100.0,
        warn_file_mb: float | None = None,
        name: str | None = None,
    ) -> None:
        """Initialize a largest-file check.

        Args:
            path: Directory to scan recursively.
            max_file_mb: Failure threshold for the single largest file (MB).
            warn_file_mb: Warning threshold in MB. Defaults to ``75%`` of
                ``max_file_mb`` when omitted.
            name: Optional custom label for reporting.
        """
        super().__init__(name or f"LargeFile ({path})")
        self.path = path
        self.max_file_mb = float(max_file_mb)
        if warn_file_mb is None:
            self.warn_file_mb = self.max_file_mb * 0.75
        else:
            self.warn_file_mb = float(warn_file_mb)

    def run(self) -> dict[str, str]:
        """Locate the largest file under ``self.path`` and evaluate limits."""
        target = _expand(self.path)
        if not os.path.exists(target):
            return self.make_result("FAIL", f"Folder not found: {self.path}")
        if not os.path.isdir(target):
            return self.make_result("FAIL", f"Path is not a folder: {self.path}")

        files = _walk_files(target)
        if not files:
            if self.max_file_mb <= 0:
                return self.make_result(
                    "FAIL", f"Invalid limit {self.max_file_mb:.1f} MB (no files found)"
                )
            return self.make_result("OK", "No files found in folder")

        largest_size, _, largest_path = max(files, key=lambda item: item[0])
        largest_mb = largest_size / BYTES_PER_MB
        rel_name = os.path.relpath(largest_path, target)
        detail = (
            f"Largest: {rel_name} ({human_size(largest_size)}, "
            f"limit {_format_mb_limit(self.max_file_mb)})"
        )

        if self.max_file_mb <= 0 or largest_mb > self.max_file_mb:
            return self.make_result("FAIL", detail)
        if largest_mb > self.warn_file_mb:
            return self.make_result("WARN", detail)
        return self.make_result("OK", detail)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> list[Check]:
        """Create one :class:`LargeFileCheck` per configured watched folder."""
        folders = _normalize_folders(config.get("folders", ["."]))
        max_mb = config.get("max_file_mb", 100.0)
        warn_mb = config.get("warn_file_mb")
        return [
            cls(path=folder, max_file_mb=max_mb, warn_file_mb=warn_mb)
            for folder in folders
        ]


@register_check
class FileAgeCheck(Check):
    """Warn (or optionally fail) when a backup folder has no recent files."""

    def __init__(
        self,
        path: str,
        max_age_days: float = 7.0,
        fail_age_days: float | None = None,
        name: str | None = None,
    ) -> None:
        """Initialize a backup freshness check.

        Args:
            path: Backup directory to inspect.
            max_age_days: Maximum allowed age (in days) before emitting ``WARN``.
            fail_age_days: Optional age threshold (in days) that escalates to
                ``FAIL`` for severely stale backups.
            name: Optional custom label for reporting.
        """
        super().__init__(name or f"FileAge ({path})")
        self.path = path
        self.max_age_days = float(max_age_days)
        self.fail_age_days = None if fail_age_days is None else float(fail_age_days)

    def run(self) -> dict[str, str]:
        """Find the most recently modified file and check its age."""
        target = _expand(self.path)
        if not os.path.exists(target):
            return self.make_result("FAIL", f"Backup folder not found: {self.path}")
        if not os.path.isdir(target):
            return self.make_result("FAIL", f"Path is not a folder: {self.path}")

        files = _walk_files(target)
        if not files:
            return self.make_result("WARN", "No backup files found in folder")

        _, newest_mtime, newest_path = max(files, key=lambda item: item[1])
        # Clamp to 0 to guard against minor filesystem clock skew.
        age_seconds = max(0.0, time.time() - newest_mtime)
        age_days = age_seconds / SECONDS_PER_DAY
        rel_name = os.path.relpath(newest_path, target)

        if age_days < 1.0:
            age_label = f"{age_seconds / 3600.0:.1f}h ago"
        else:
            age_label = f"{age_days:.1f} day(s) ago"

        detail = (
            f"Newest file: {rel_name} ({age_label}, "
            f"max age {self.max_age_days:.1f} day(s))"
        )

        if self.fail_age_days is not None and (
            self.fail_age_days <= 0 or age_days > self.fail_age_days
        ):
            return self.make_result("FAIL", detail)
        if age_days > self.max_age_days:
            return self.make_result("WARN", detail)
        return self.make_result("OK", detail)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> list[Check]:
        """Create a :class:`FileAgeCheck` if ``backup_folder`` is configured."""
        backup_folder = config.get("backup_folder")
        if not backup_folder:
            return []
        max_age_days = config.get("max_age_days", 7.0)
        fail_age_days = config.get("fail_age_days")
        return [
            cls(
                path=backup_folder,
                max_age_days=max_age_days,
                fail_age_days=fail_age_days,
            )
        ]


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def build_checks(
    config: dict[str, Any],
    registry: list[CheckClass] | None = None,
) -> list[Check]:
    """Instantiate all registered checks from a configuration dictionary.

    Args:
        config: Loaded configuration mapping (see :mod:`config`).
        registry: Optional override list of check classes, useful for testing
            custom subclasses in isolation.

    Returns:
        Ordered list of ready-to-run :class:`Check` instances.
    """
    checks: list[Check] = []
    for check_cls in registry if registry is not None else CHECK_REGISTRY:
        checks.extend(check_cls.from_config(config))
    return checks
