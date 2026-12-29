"""Static HTML status page generator for PySentinel.

Writes a self-contained, auto-refreshing ``status.html`` page with no external
asset dependencies so it opens reliably from ``file://`` in any browser.
"""

from __future__ import annotations

import html
from pathlib import Path

STATUS_BADGE_STYLES: dict[str, tuple[str, str]] = {
    "OK": ("#15803d", "#dcfce7"),
    "WARN": ("#b45309", "#fef3c7"),
    "FAIL": ("#b91c1c", "#fee2e2"),
}


def render_status_html(
    results: list[dict[str, str]],
    timestamp: str,
    refresh_seconds: int = 60,
    active_alerts: set[str] | None = None,
    recent_alerts: list[str] | None = None,
    round_number: int | None = None,
) -> str:
    """Render a self-contained HTML status page for the latest check results.

    Args:
        results: Standardized check result dictionaries from the latest run.
        timestamp: Last-checked timestamp string.
        refresh_seconds: Auto-refresh interval used in the HTML meta refresh tag.
        active_alerts: Optional set of check names currently in an alerted state.
        recent_alerts: Optional list of recent log lines from ``alerts.log``.
        round_number: Optional watch-mode round counter.

    Returns:
        Complete HTML5 document string.
    """
    refresh = max(1, int(refresh_seconds))
    active = active_alerts or set()
    alerts_list = recent_alerts or []

    counts = {"OK": 0, "WARN": 0, "FAIL": 0}
    rows_html: list[str] = []

    for result in results:
        name = result.get("name", "Unknown")
        status = (result.get("status") or "FAIL").upper()
        detail = result.get("detail", "")
        counts[status] = counts.get(status, 0) + 1

        fg, bg = STATUS_BADGE_STYLES.get(status, ("#334155", "#e2e8f0"))
        alert_pill = (
            ' <span class="alert-pill">ALERTING</span>' if name in active else ""
        )
        rows_html.append(
            "<tr>"
            f'<td class="check-name">{html.escape(name)}{alert_pill}</td>'
            f'<td><span class="badge" style="color:{fg};background:{bg};">'
            f"{html.escape(status)}</span></td>"
            f'<td class="detail">{html.escape(detail)}</td>'
            f'<td class="checked-at">{html.escape(timestamp)}</td>'
            "</tr>"
        )

    if counts["FAIL"] > 0:
        overall_text = f"{counts['FAIL']} Check(s) Failing"
        overall_fg, overall_bg = STATUS_BADGE_STYLES["FAIL"]
    elif counts["WARN"] > 0:
        overall_text = f"{counts['WARN']} Warning(s)"
        overall_fg, overall_bg = STATUS_BADGE_STYLES["WARN"]
    else:
        overall_text = "All Systems Operational"
        overall_fg, overall_bg = STATUS_BADGE_STYLES["OK"]

    round_meta = (
        f" · Round #{round_number}" if round_number is not None else ""
    )

    if alerts_list:
        alert_items = "\n".join(
            f'<li class="{"alert-item-recovered" if "] [RECOVERED] " in line else "alert-item-fail"}">'
            f"{html.escape(line)}</li>"
            for line in alerts_list
        )
        alerts_section = (
            '<section class="card">'
            "<h2>Recent Alerts</h2>"
            f'<ul class="alert-log">{alert_items}</ul>'
            "</section>"
        )
    else:
        alerts_section = (
            '<section class="card">'
            "<h2>Recent Alerts</h2>"
            '<p class="muted">No alerts recorded yet.</p>'
            "</section>"
        )

    table_body = "\n".join(rows_html) if rows_html else (
        '<tr><td colspan="4" class="muted">No checks configured.</td></tr>'
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="refresh" content="{refresh}">
  <title>PySentinel Status Page</title>
  <style>
    :root {{
      --bg: #0f172a;
      --surface: #1e293b;
      --surface-alt: #0b1220;
      --border: #334155;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --accent: #38bdf8;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 2rem 1.25rem;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    .container {{
      max-width: 1080px;
      margin: 0 auto;
    }}
    header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 1rem;
      margin-bottom: 1.5rem;
    }}
    h1 {{
      margin: 0;
      font-size: 1.75rem;
      letter-spacing: -0.02em;
    }}
    .subtitle {{
      margin: 0.25rem 0 0;
      color: var(--muted);
      font-size: 0.92rem;
    }}
    .overall-pill {{
      padding: 0.45rem 0.95rem;
      border-radius: 999px;
      font-weight: 700;
      font-size: 0.9rem;
    }}
    .stats {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 0.9rem;
      margin-bottom: 1.5rem;
    }}
    .stat-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 0.95rem 1.1rem;
    }}
    .stat-label {{
      color: var(--muted);
      font-size: 0.8rem;
      text-transform: uppercase;
      letter-spacing: 0.05em;
    }}
    .stat-value {{
      font-size: 1.6rem;
      font-weight: 700;
      margin-top: 0.2rem;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 1.1rem 1.25rem;
      margin-bottom: 1.25rem;
      overflow-x: auto;
    }}
    .card h2 {{
      margin: 0 0 0.85rem;
      font-size: 1.1rem;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      min-width: 680px;
    }}
    th, td {{
      text-align: left;
      padding: 0.72rem 0.75rem;
      border-bottom: 1px solid var(--border);
      vertical-align: middle;
    }}
    th {{
      font-size: 0.78rem;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
    }}
    tr:last-child td {{ border-bottom: none; }}
    .check-name {{ font-weight: 600; }}
    .detail {{ color: #e2e8f0; font-size: 0.92rem; }}
    .checked-at {{
      color: var(--muted);
      font-size: 0.85rem;
      white-space: nowrap;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    }}
    .badge {{
      display: inline-block;
      min-width: 58px;
      text-align: center;
      padding: 0.2rem 0.55rem;
      border-radius: 999px;
      font-weight: 700;
      font-size: 0.78rem;
      letter-spacing: 0.03em;
    }}
    .alert-pill {{
      display: inline-block;
      margin-left: 0.45rem;
      padding: 0.12rem 0.45rem;
      border-radius: 6px;
      background: #7f1d1d;
      color: #fecaca;
      font-size: 0.7rem;
      font-weight: 700;
      vertical-align: middle;
    }}
    .alert-log {{
      list-style: none;
      margin: 0;
      padding: 0;
      display: grid;
      gap: 0.5rem;
    }}
    .alert-log li {{
      padding: 0.6rem 0.8rem;
      border-radius: 8px;
      background: var(--surface-alt);
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 0.82rem;
      border-left: 4px solid var(--border);
    }}
    .alert-item-fail {{ border-left-color: #ef4444 !important; color: #fecaca; }}
    .alert-item-recovered {{ border-left-color: #22c55e !important; color: #bbf7d0; }}
    .muted {{ color: var(--muted); margin: 0; }}
    footer {{
      text-align: center;
      color: var(--muted);
      font-size: 0.82rem;
      margin-top: 1.5rem;
    }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>PySentinel Status</h1>
        <p class="subtitle">Last checked: {html.escape(timestamp)}{html.escape(round_meta)} · Auto-refreshes every {refresh}s</p>
      </div>
      <span class="overall-pill" style="color:{overall_fg};background:{overall_bg};">{html.escape(overall_text)}</span>
    </header>

    <section class="stats">
      <div class="stat-card">
        <div class="stat-label">Total Checks</div>
        <div class="stat-value">{len(results)}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">OK</div>
        <div class="stat-value" style="color:#4ade80;">{counts["OK"]}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">WARN</div>
        <div class="stat-value" style="color:#fbbf24;">{counts["WARN"]}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">FAIL</div>
        <div class="stat-value" style="color:#f87171;">{counts["FAIL"]}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Active Alerts</div>
        <div class="stat-value" style="color:#38bdf8;">{len(active)}</div>
      </div>
    </section>

    <section class="card">
      <h2>Health Checks</h2>
      <table>
        <thead>
          <tr>
            <th>Check</th>
            <th>Status</th>
            <th>Detail</th>
            <th>Last Checked</th>
          </tr>
        </thead>
        <tbody>
          {table_body}
        </tbody>
      </table>
    </section>

    {alerts_section}

    <footer>
      Generated by PySentinel (Week 4 · Scheduled Monitoring, Alerts &amp; Tests)
    </footer>
  </div>
</body>
</html>
"""


def write_status_page(
    results: list[dict[str, str]],
    status_path: Path,
    timestamp: str,
    refresh_seconds: int = 60,
    active_alerts: set[str] | None = None,
    recent_alerts: list[str] | None = None,
    round_number: int | None = None,
) -> Path:
    """Write the generated HTML status page to ``status_path``.

    Returns:
        The path written.
    """
    status_path.parent.mkdir(parents=True, exist_ok=True)
    document = render_status_html(
        results=results,
        timestamp=timestamp,
        refresh_seconds=refresh_seconds,
        active_alerts=active_alerts,
        recent_alerts=recent_alerts,
        round_number=round_number,
    )
    status_path.write_text(document, encoding="utf-8")
    return status_path
