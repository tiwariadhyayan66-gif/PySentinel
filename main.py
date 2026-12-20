"""Command-line interface for PySentinel.

Loads configuration from JSON, executes all registered health checks, renders
ANSI colour-coded status output, persists a rolling log of the most recent
runs in ``history.json``, and summarizes historical failures via ``--summary``.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from checks import build_checks
from config import DEFAULT_CONFIG_PATH, load_config, resolve_history_path

# ANSI SGR escape sequences for terminal styling.
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
CYAN = "\033[96m"

STATUS_COLOURS = {
    "OK": GREEN,
    "WARN": YELLOW,
    "FAIL": RED,
}

REPORT_WIDTH = 72


# ---------------------------------------------------------------------------
# Terminal formatting helpers
# ---------------------------------------------------------------------------


def enable_windows_ansi() -> None:
    """Enable virtual terminal processing on legacy Windows consoles.

    Calling ``os.system("")`` activates ANSI escape-sequence support in modern
    Windows Command Prompt hosts without affecting POSIX terminals.
    """
    if os.name == "nt":
        os.system("")


def colour_text(text: str, colour: str, use_colour: bool = True) -> str:
    """Wrap text in ANSI escape codes when colour output is enabled.

    Args:
        text: Plain text to style.
        colour: ANSI escape prefix (e.g., :data:`GREEN`).
        use_colour: When ``False``, returns ``text`` unchanged.

    Returns:
        Styled or plain string.
    """
    if not use_colour:
        return text
    return f"{colour}{text}{RESET}"


# ---------------------------------------------------------------------------
# History persistence
# ---------------------------------------------------------------------------


def load_history(history_path: Path) -> list[dict[str, Any]]:
    """Load recorded monitoring runs from ``history_path``.

    Returns an empty list if the file is missing, unreadable, or corrupted so
    a damaged history log never blocks new monitoring runs.
    """
    if not history_path.exists():
        return []
    try:
        with history_path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def save_run(
    results: list[dict[str, str]],
    history_path: Path,
    max_runs: int = 50,
    timestamp: str | None = None,
) -> list[dict[str, Any]]:
    """Append a completed run to ``history_path`` while enforcing a rolling cap.

    Args:
        results: List of standardized check result dictionaries.
        history_path: Destination JSON file path.
        max_runs: Maximum number of run entries to retain (minimum ``1``).
        timestamp: Optional ISO-like timestamp string; defaults to now.

    Returns:
        The updated, truncated list of history entries written to disk.
    """
    history = load_history(history_path)
    entry = {
        "timestamp": timestamp or datetime.now().isoformat(timespec="seconds"),
        "results": results,
    }
    history.append(entry)

    # Keep only the most recent `limit` entries to bound file growth.
    limit = max(1, int(max_runs))
    if len(history) > limit:
        history = history[-limit:]

    with history_path.open("w", encoding="utf-8") as handle:
        json.dump(history, handle, indent=2)

    return history


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def print_results(
    results: list[dict[str, str]],
    timestamp: str,
    use_colour: bool = True,
) -> None:
    """Render a colour-coded status table for a single monitoring run.

    Args:
        results: Check result dictionaries returned by :meth:`Check.run`.
        timestamp: Formatted run timestamp shown in the report header.
        use_colour: Whether to emit ANSI escape codes.
    """
    header = colour_text("PySentinel Health Report", f"{BOLD}{CYAN}", use_colour)
    stamp = colour_text(f"Run time: {timestamp}", DIM, use_colour)
    print(f"\n{header}  ({stamp})")
    print("-" * REPORT_WIDTH)

    counts = {"OK": 0, "WARN": 0, "FAIL": 0}
    for result in results:
        status = result["status"]
        counts[status] = counts.get(status, 0) + 1
        colour = STATUS_COLOURS.get(status, RESET)
        badge = colour_text(f"[{status:<4}]", f"{BOLD}{colour}", use_colour)
        print(f"{badge} {result['name']:<26} {result['detail']}")

    print("-" * REPORT_WIDTH)
    # Assign to locals to remain syntax-compatible with Python < 3.12 f-strings.
    ok_count = counts["OK"]
    warn_count = counts["WARN"]
    fail_count = counts["FAIL"]
    summary_line = (
        f"Totals: "
        f"{colour_text(f'{ok_count} OK', GREEN, use_colour)}, "
        f"{colour_text(f'{warn_count} WARN', YELLOW, use_colour)}, "
        f"{colour_text(f'{fail_count} FAIL', RED, use_colour)}"
    )
    print(f"{summary_line}\n")


def print_summary(history_path: Path, use_colour: bool = True) -> None:
    """Aggregate and display FAIL, WARN, and OK counts per check from history.

    Rows are sorted by failure count descending, then warning count descending,
    and finally alphabetically by check name.

    Args:
        history_path: Path to the JSON history log.
        use_colour: Whether to emit ANSI escape codes.
    """
    history = load_history(history_path)
    if not history:
        print(f"\nNo run history found at {history_path}. Run main.py first.\n")
        return

    stats: dict[str, dict[str, int]] = {}
    for entry in history:
        for result in entry.get("results", []):
            name = result.get("name", "Unknown")
            status = result.get("status", "UNKNOWN")
            counts = stats.setdefault(name, {"OK": 0, "WARN": 0, "FAIL": 0})
            counts[status] = counts.get(status, 0) + 1

    header = colour_text("PySentinel Failure Summary", f"{BOLD}{CYAN}", use_colour)
    print(f"\n{header}  ({len(history)} run(s) in {history_path.name})")
    print("-" * REPORT_WIDTH)
    print(f"{'Check Name':<30} {'FAIL':>6} {'WARN':>6} {'OK':>6}")
    print("-" * REPORT_WIDTH)

    sorted_items = sorted(
        stats.items(),
        key=lambda item: (-item[1].get("FAIL", 0), -item[1].get("WARN", 0), item[0]),
    )
    for name, counts in sorted_items:
        fails = counts.get("FAIL", 0)
        warns = counts.get("WARN", 0)
        oks = counts.get("OK", 0)

        fail_str = f"{fails:>6}"
        if fails > 0:
            fail_str = colour_text(fail_str, f"{BOLD}{RED}", use_colour)
        warn_str = f"{warns:>6}"
        if warns > 0:
            warn_str = colour_text(warn_str, YELLOW, use_colour)
        ok_str = colour_text(f"{oks:>6}", GREEN, use_colour)
        print(f"{name:<30} {fail_str} {warn_str} {ok_str}")

    print("-" * REPORT_WIDTH + "\n")


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments for PySentinel."""
    parser = argparse.ArgumentParser(
        description="PySentinel — Configurable system health monitor (Week 2)"
    )
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG_PATH),
        help="Path to a JSON config file (default: config.json)",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="Show failure counts per check from history.json",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI colour output",
    )
    return parser.parse_args()


def main() -> int:
    """Run the PySentinel CLI and return a process exit code."""
    enable_windows_ansi()
    args = parse_args()

    # Respect the standard NO_COLOR environment variable alongside --no-color.
    use_colour = not args.no_color and os.environ.get("NO_COLOR") is None

    try:
        config = load_config(args.config)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(colour_text(f"Config error: {exc}", RED, use_colour))
        return 1

    history_path = resolve_history_path(config)

    if args.summary:
        print_summary(history_path, use_colour=use_colour)
        return 0

    checks = build_checks(config)
    results = [check.run() for check in checks]
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    print_results(results, timestamp, use_colour=use_colour)
    max_runs = config.get("max_history_runs", 50)
    history = save_run(
        results,
        history_path=history_path,
        max_runs=max_runs,
        timestamp=timestamp,
    )
    print(
        colour_text(
            f"Saved run to {history_path.name} ({len(history)}/{max_runs} entries).",
            DIM,
            use_colour,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
