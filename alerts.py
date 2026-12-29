"""Consecutive-failure alert tracking and log persistence for PySentinel.

Tracks consecutive ``FAIL`` outcomes per check in ``{check_name: fail_count}``
so transient single-round blips do not raise noise. An alert fires only once a
check reaches ``threshold`` failures in a row, and a ``RECOVERED`` event fires
when an alerted check returns to ``OK``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


def format_alert_line(event: dict[str, Any]) -> str:
    """Format an alert or recovery event as a single log line.

    Args:
        event: Event dictionary produced by :meth:`AlertManager.process_results`.

    Returns:
        Human-readable timestamped log entry without a trailing newline.
    """
    timestamp = event["timestamp"]
    kind = event["kind"]
    name = event["name"]
    count = event["consecutive_failures"]
    detail = event["detail"]

    if kind == "RECOVERED":
        return (
            f"{timestamp} [RECOVERED] {name} — back to OK "
            f"(recovered after {count} failure(s)): {detail}"
        )
    return (
        f"{timestamp} [ALERT] {name} — failed {count} consecutive time(s): {detail}"
    )


def write_alerts(events: list[dict[str, Any]], alerts_path: Path) -> int:
    """Append alert and recovery events to ``alerts_path``.

    Args:
        events: Alert/recovery event dictionaries to persist.
        alerts_path: Destination log file path (created if missing).

    Returns:
        Number of lines appended.
    """
    if not events:
        return 0

    alerts_path.parent.mkdir(parents=True, exist_ok=True)
    with alerts_path.open("a", encoding="utf-8") as handle:
        for event in events:
            handle.write(format_alert_line(event) + "\n")
    return len(events)


def read_recent_alerts(alerts_path: Path, limit: int = 10) -> list[str]:
    """Read the most recent non-empty lines from ``alerts_path``.

    Returns newest entries first so dashboards can highlight the latest events.
    """
    if not alerts_path.exists():
        return []
    try:
        lines = [
            line.strip()
            for line in alerts_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    except OSError:
        return []
    return list(reversed(lines[-max(1, limit) :]))


class AlertManager:
    """Track consecutive check failures and emit ALERT / RECOVERED events.

    Attributes:
        threshold: Consecutive ``FAIL`` count required before firing an alert.
        fail_counts: Mapping of ``{check_name: consecutive_fail_count}``.
        active_alerts: Set of check names currently in an alerted state.
    """

    def __init__(self, threshold: int = 2) -> None:
        self.threshold = max(1, int(threshold))
        self.fail_counts: dict[str, int] = {}
        self.active_alerts: set[str] = set()
        self._alerted_peak_counts: dict[str, int] = {}

    def process_results(
        self,
        results: list[dict[str, str]],
        timestamp: str,
    ) -> list[dict[str, Any]]:
        """Evaluate a round of check results and emit alert transitions.

        Args:
            results: Standardized check result dictionaries from a single round.
            timestamp: Formatted timestamp shared by all events in this round.

        Returns:
            List of ``ALERT`` and ``RECOVERED`` event dictionaries generated
            during this round.
        """
        events: list[dict[str, Any]] = []

        for result in results:
            name = result.get("name", "Unknown")
            status = (result.get("status") or "").upper()
            detail = result.get("detail", "")

            if status == "FAIL":
                count = self.fail_counts.get(name, 0) + 1
                self.fail_counts[name] = count

                if count >= self.threshold:
                    self._alerted_peak_counts[name] = count
                    if name not in self.active_alerts:
                        self.active_alerts.add(name)
                        events.append(
                            {
                                "timestamp": timestamp,
                                "kind": "ALERT",
                                "name": name,
                                "consecutive_failures": count,
                                "detail": detail,
                            }
                        )
            elif status == "OK":
                prior_failures = self._alerted_peak_counts.pop(
                    name, self.fail_counts.get(name, 0)
                )
                self.fail_counts[name] = 0
                if name in self.active_alerts:
                    self.active_alerts.remove(name)
                    events.append(
                        {
                            "timestamp": timestamp,
                            "kind": "RECOVERED",
                            "name": name,
                            "consecutive_failures": prior_failures,
                            "detail": detail,
                        }
                    )
            else:
                # Non-FAIL, non-OK (e.g. WARN) resets the consecutive failure
                # streak while keeping active alerts open until the check is OK.
                self.fail_counts[name] = 0

        return events
