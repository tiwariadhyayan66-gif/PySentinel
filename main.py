"""Command-line interface for PySentinel.

Loads configuration from JSON, executes all registered system and website
health checks, renders ANSI colour-coded status output, persists a rolling log
in ``history.json``, appends website results to ``uptime.csv``, and reports
historical summaries via ``--summary`` and ``--report``.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any

from alerts import AlertManager, format_alert_line, read_recent_alerts, write_alerts
from checks import build_checks
from config import (
    DEFAULT_CONFIG_PATH,
    load_config,
    resolve_alerts_path,
    resolve_history_path,
    resolve_status_path,
    resolve_uptime_path,
)
from status_page import write_status_page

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

REPORT_WIDTH = 86
UPTIME_CSV_HEADERS = ["timestamp", "url", "status_code", "response_ms", "status"]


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
# Website uptime CSV logging & reporting
# ---------------------------------------------------------------------------


def append_uptime_rows(
    records: list[dict[str, Any]],
    uptime_path: Path,
    timestamp: str,
) -> int:
    """Append website check records to ``uptime_path`` as CSV rows.

    Writes the header row only when creating a new or empty CSV file.

    Args:
        records: List of dicts with ``url``, ``status_code``, ``response_ms``,
            and ``status`` keys.
        uptime_path: Destination CSV path.
        timestamp: Run timestamp string shared by all rows in this run.

    Returns:
        Number of data rows appended.
    """
    if not records:
        return 0

    uptime_path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not uptime_path.exists() or uptime_path.stat().st_size == 0

    with uptime_path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        if write_header:
            writer.writerow(UPTIME_CSV_HEADERS)
        for rec in records:
            code = "" if rec.get("status_code") is None else rec["status_code"]
            response_ms = rec.get("response_ms")
            ms_str = "" if response_ms is None else f"{float(response_ms):.1f}"
            writer.writerow([timestamp, rec.get("url", ""), code, ms_str, rec.get("status", "FAIL")])

    return len(records)


def print_uptime_report(uptime_path: Path, use_colour: bool = True) -> None:
    """Read ``uptime.csv`` and print uptime % and average response time per site.

    A site counts as UP when its recorded status is ``OK`` or ``WARN`` (2xx HTTP
    response). Average response time is computed over rows that returned an HTTP
    status code so instant DNS/connection errors do not skew latency metrics.
    """
    if not uptime_path.exists():
        print(f"\nNo uptime log found at {uptime_path}. Run main.py first.\n")
        return

    stats: dict[str, dict[str, Any]] = {}
    total_rows = 0

    try:
        with uptime_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                url = (row.get("url") or "").strip()
                if not url:
                    continue
                total_rows += 1
                entry = stats.setdefault(
                    url,
                    {"total": 0, "up": 0, "fail": 0, "response_times": []},
                )
                entry["total"] += 1
                status = (row.get("status") or "").strip().upper()
                if status in ("OK", "WARN"):
                    entry["up"] += 1
                else:
                    entry["fail"] += 1

                raw_code = (row.get("status_code") or "").strip()
                raw_ms = (row.get("response_ms") or "").strip()
                if raw_code.isdigit() and raw_ms:
                    try:
                        entry["response_times"].append(float(raw_ms))
                    except ValueError:
                        pass
    except OSError as exc:
        print(colour_text(f"\nCould not read uptime log {uptime_path}: {exc}\n", RED, use_colour))
        return

    if not stats:
        print(f"\nNo website rows found in {uptime_path}.\n")
        return

    header = colour_text("PySentinel Website Uptime Report", f"{BOLD}{CYAN}", use_colour)
    print(f"\n{header}  ({total_rows} check(s) in {uptime_path.name})")
    print("-" * REPORT_WIDTH)
    url_col = max(36, min(52, max(len(url) for url in stats)))
    print(f"{'Site URL':<{url_col}} {'Uptime':>8} {'Up/Tot':>8} {'Avg ms':>9}")
    print("-" * REPORT_WIDTH)

    # Sort lowest uptime first so problem sites surface immediately.
    sorted_sites = sorted(
        stats.items(),
        key=lambda item: (item[1]["up"] / item[1]["total"], item[0]),
    )
    for url, data in sorted_sites:
        up = data["up"]
        total = data["total"]
        uptime_pct = (up / total) * 100.0 if total else 0.0
        times = data["response_times"]
        avg_str = f"{sum(times) / len(times):.1f} ms" if times else "N/A"

        display_url = url if len(url) <= url_col else url[: url_col - 3] + "..."
        pct_str = f"{uptime_pct:>7.1f}%"
        if uptime_pct == 100.0:
            pct_str = colour_text(pct_str, GREEN, use_colour)
        elif uptime_pct >= 50.0:
            pct_str = colour_text(pct_str, YELLOW, use_colour)
        else:
            pct_str = colour_text(pct_str, f"{BOLD}{RED}", use_colour)

        counts_str = f"{up}/{total}"
        print(f"{display_url:<{url_col}} {pct_str} {counts_str:>8} {avg_str:>9}")

    print("-" * REPORT_WIDTH + "\n")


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
    name_col = max(26, min(40, max((len(r["name"]) for r in results), default=26)))
    for result in results:
        status = result["status"]
        counts[status] = counts.get(status, 0) + 1
        colour = STATUS_COLOURS.get(status, RESET)
        badge = colour_text(f"[{status:<4}]", f"{BOLD}{colour}", use_colour)
        print(f"{badge} {result['name']:<{name_col}} {result['detail']}")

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
    name_col = max(30, min(42, max(len(name) for name in stats)))
    print(f"{'Check Name':<{name_col}} {'FAIL':>6} {'WARN':>6} {'OK':>6}")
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
        print(f"{name:<{name_col}} {fail_str} {warn_str} {ok_str}")

    print("-" * REPORT_WIDTH + "\n")


# ---------------------------------------------------------------------------
# Single run & watch-mode helpers
# ---------------------------------------------------------------------------


def print_alerts(events: list[dict[str, Any]], use_colour: bool = True) -> None:
    """Print ALERT and RECOVERED events to the terminal with colour coding."""
    for event in events:
        line = format_alert_line(event)
        colour = f"{BOLD}{RED}" if event["kind"] == "ALERT" else f"{BOLD}{GREEN}"
        print(colour_text(line, colour, use_colour))


def execute_round(
    config: dict[str, Any],
    use_colour: bool = True,
    alert_manager: AlertManager | None = None,
    refresh_seconds: int = 60,
    round_number: int | None = None,
) -> tuple[list[dict[str, str]], list[dict[str, Any]], Path]:
    """Execute one complete monitoring round and persist all outputs.

    Runs every registered check, prints the report, updates ``history.json``
    and ``uptime.csv``, processes consecutive-failure alerts (when an
    :class:`AlertManager` is supplied), and writes ``status.html``.

    Returns:
        Tuple of ``(results, alert_events, status_html_path)``.
    """
    history_path = resolve_history_path(config)
    uptime_path = resolve_uptime_path(config)
    alerts_path = resolve_alerts_path(config)
    status_path = resolve_status_path(config)

    checks = build_checks(config)
    results: list[dict[str, str]] = []
    uptime_records: list[dict[str, Any]] = []
    for check in checks:
        results.append(check.run())
        record = getattr(check, "last_uptime_record", None)
        if record is not None:
            uptime_records.append(record)

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if round_number is not None:
        banner = colour_text(f"=== Watch Round #{round_number} ===", f"{BOLD}{CYAN}", use_colour)
        print(f"\n{banner}")
    print_results(results, timestamp, use_colour=use_colour)

    alert_events: list[dict[str, Any]] = []
    active_alerts: set[str] = set()
    if alert_manager is not None:
        alert_events = alert_manager.process_results(results, timestamp)
        active_alerts = set(alert_manager.active_alerts)
        if alert_events:
            print_alerts(alert_events, use_colour=use_colour)
            write_alerts(alert_events, alerts_path)

    max_runs = config.get("max_history_runs", 50)
    history = save_run(
        results,
        history_path=history_path,
        max_runs=max_runs,
        timestamp=timestamp,
    )
    appended = append_uptime_rows(uptime_records, uptime_path, timestamp)
    recent_alerts = read_recent_alerts(alerts_path, limit=10)
    write_status_page(
        results=results,
        status_path=status_path,
        timestamp=timestamp,
        refresh_seconds=refresh_seconds,
        active_alerts=active_alerts,
        recent_alerts=recent_alerts,
        round_number=round_number,
    )

    notes = [f"Saved run to {history_path.name} ({len(history)}/{max_runs} entries)."]
    if appended:
        notes.append(f"Appended {appended} row(s) to {uptime_path.name}.")
    if alert_events:
        notes.append(f"Logged {len(alert_events)} alert event(s) to {alerts_path.name}.")
    notes.append(f"Updated {status_path.name}.")
    print(colour_text(" ".join(notes), DIM, use_colour))

    return results, alert_events, status_path


def run_watch(
    config_path: str | Path,
    initial_config: dict[str, Any],
    interval_seconds: float,
    use_colour: bool = True,
    max_rounds: int | None = None,
    open_browser: bool = True,
) -> int:
    """Run checks on a repeating schedule until Ctrl+C or ``max_rounds``.

    Reloads ``config_path`` before subsequent rounds so live edits (such as
    adding a broken site during a demo) take effect without restarting.
    """
    if interval_seconds < 0:
        print(colour_text("Watch error: --every must be 0 or greater.", RED, use_colour))
        return 1
    if max_rounds is not None and max_rounds < 1:
        print(colour_text("Watch error: --rounds must be at least 1.", RED, use_colour))
        return 1

    current_config = initial_config
    try:
        threshold = max(1, int(current_config.get("alert_threshold", 2)))
    except (TypeError, ValueError):
        print(
            colour_text(
                "Config error: alert_threshold must be a positive integer.",
                RED,
                use_colour,
            )
        )
        return 1
    alert_manager = AlertManager(threshold=threshold)
    refresh_seconds = max(1, int(round(interval_seconds))) if interval_seconds > 0 else 60
    interval_label = (
        f"{int(interval_seconds)}s"
        if float(interval_seconds).is_integer()
        else f"{interval_seconds:.1f}s"
    )
    opened = False
    round_number = 0

    print(
        colour_text(
            f"Starting PySentinel watch mode (every {interval_label}, "
            f"alert after {alert_manager.threshold} consecutive FAILs). "
            "Press Ctrl+C to stop.",
            f"{BOLD}{CYAN}",
            use_colour,
        )
    )

    try:
        while True:
            round_number += 1
            if round_number > 1:
                try:
                    new_config = load_config(config_path)
                    new_threshold = max(
                        1, int(new_config.get("alert_threshold", 2))
                    )
                    current_config = new_config
                    alert_manager.threshold = new_threshold
                except (FileNotFoundError, TypeError, ValueError, json.JSONDecodeError) as exc:
                    print(
                        colour_text(
                            f"Warning: could not reload {config_path} ({exc}); "
                            "using previous config.",
                            YELLOW,
                            use_colour,
                        )
                    )

            _, _, status_path = execute_round(
                config=current_config,
                use_colour=use_colour,
                alert_manager=alert_manager,
                refresh_seconds=refresh_seconds,
                round_number=round_number,
            )

            if open_browser and not opened:
                try:
                    webbrowser.open(status_path.resolve().as_uri())
                except OSError:
                    pass
                opened = True

            if max_rounds is not None and round_number >= max_rounds:
                print(
                    colour_text(
                        f"\nCompleted {round_number} watch round(s). Goodbye!",
                        DIM,
                        use_colour,
                    )
                )
                return 0

            print(
                colour_text(
                    f"Sleeping {interval_label} until next round (Ctrl+C to stop)...",
                    DIM,
                    use_colour,
                )
            )
            time.sleep(interval_seconds)
    except KeyboardInterrupt:
        print(
            colour_text(
                f"\nStopping PySentinel watch mode after {round_number} round(s). Goodbye!",
                CYAN,
                use_colour,
            )
        )
        return 0


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments for PySentinel."""
    parser = argparse.ArgumentParser(
        description="PySentinel — Scheduled system health & website uptime monitor (Week 4)"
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
        "--report",
        action="store_true",
        help="Show uptime percentage and average response time from uptime.csv",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI colour output",
    )

    subparsers = parser.add_subparsers(dest="command")
    watch_parser = subparsers.add_parser(
        "watch",
        help="Run all checks repeatedly on a schedule with alerts and status.html",
    )
    watch_parser.add_argument(
        "--every",
        type=float,
        default=None,
        help="Seconds to sleep between rounds (default: config watch_interval_seconds or 60)",
    )
    watch_parser.add_argument(
        "--rounds",
        type=int,
        default=None,
        help="Optional maximum number of rounds to run before exiting",
    )
    watch_parser.add_argument(
        "--no-open",
        action="store_true",
        help="Do not automatically open status.html in the default browser",
    )
    # Allow --config and --no-color after the `watch` subcommand as well.
    watch_parser.add_argument(
        "--config",
        default=argparse.SUPPRESS,
        help="Path to a JSON config file (default: config.json)",
    )
    watch_parser.add_argument(
        "--no-color",
        action="store_true",
        default=argparse.SUPPRESS,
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
    uptime_path = resolve_uptime_path(config)

    if args.command == "watch":
        if args.every is not None:
            interval = args.every
        else:
            try:
                interval = float(config.get("watch_interval_seconds", 60))
            except (TypeError, ValueError):
                print(
                    colour_text(
                        "Config error: watch_interval_seconds must be a number.",
                        RED,
                        use_colour,
                    )
                )
                return 1
        return run_watch(
            config_path=args.config,
            initial_config=config,
            interval_seconds=interval,
            use_colour=use_colour,
            max_rounds=args.rounds,
            open_browser=not args.no_open,
        )

    if args.summary:
        print_summary(history_path, use_colour=use_colour)
        return 0

    if args.report:
        print_uptime_report(uptime_path, use_colour=use_colour)
        return 0

    try:
        refresh_seconds = max(
            1, int(round(float(config.get("watch_interval_seconds", 60))))
        )
    except (TypeError, ValueError):
        print(
            colour_text(
                "Config error: watch_interval_seconds must be a number.",
                RED,
                use_colour,
            )
        )
        return 1
    execute_round(
        config=config,
        use_colour=use_colour,
        alert_manager=None,
        refresh_seconds=refresh_seconds,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
