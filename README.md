# PySentinel — Week 4: Scheduled Monitoring, Alerts & Tests

**SkillMe Python Internship Project** · *PySentinel: Automated Web Intelligence & System Monitor*

[![Live Demo](https://img.shields.io/badge/Live%20Demo-GitHub%20Pages-38bdf8?style=for-the-badge)](https://tiwariadhyayan66-gif.github.io/PySentinel/)
[![Release v2.0.0](https://img.shields.io/badge/Release-v2.0.0-22c55e?style=for-the-badge)](https://github.com/tiwariadhyayan66-gif/PySentinel/releases/tag/v2.0.0)

> **Live Web App:** https://tiwariadhyayan66-gif.github.io/PySentinel/  
> **Download Archive (`PySentinel.zip`):** https://github.com/tiwariadhyayan66-gif/PySentinel/releases/tag/v2.0.0

PySentinel monitors local system health and website uptime with a plugin-style OOP architecture. Building on Weeks 1–3, **Week 4** turns PySentinel into a scheduled watcher with consecutive-failure alerting (`alerts.log` + `RECOVERED` notices), an auto-refreshing `status.html` dashboard, and a fully offline `pytest` suite (45 tests, mocked HTTP calls).

## Features

- **System & Website Health Checks** — `DiskSpaceCheck`, `FolderSizeCheck`, `LargeFileCheck`, `FileAgeCheck`, and `WebsiteCheck` (with optional `expected_text` validation and timeout/network error handling).
- **Scheduled `watch` Mode** — Runs checks in a loop (`python3 main.py watch --every 60`), reloads `config.json` between rounds so live edits take effect immediately, and exits cleanly on `Ctrl+C` (`KeyboardInterrupt`).
- **Consecutive-Failure Alerting (`alerts.py`)** — Tracks `{check_name: fail_count}` per check so a single blip does not alert; fires `[ALERT]` after `alert_threshold` (default: `2`) consecutive `FAIL`s without spamming duplicates, writes to `alerts.log`, and prints/logs `[RECOVERED]` when the check returns to `OK`.
- **Auto-Generated HTML Status Page (`status_page.py`)** — Writes a self-contained, auto-refreshing `status.html` (with `<meta http-equiv="refresh" content="60">`, summary counts, colour-coded status badges, last-checked timestamp, and recent alerts) after every round and opens it in your browser automatically during `watch` mode.
- **Historical Persistence & Reports** — Rolling 50-run `history.json` (`--summary`) and append-only `uptime.csv` (`--report`).
- **Offline `pytest` Test Suite** — 45 unit and CLI tests covering thresholds, alert counters/recovery, HTML escaping & status page rendering, watch mode scheduling/`Ctrl+C`, uptime report maths, and mocked `WebsiteCheck` failures with zero real internet requests.

## Live Interactive Web Dashboard

Try the browser-based Week 2 interactive demo at **[tiwariadhyayan66-gif.github.io/PySentinel](https://tiwariadhyayan66-gif.github.io/PySentinel/)**:

- Switch between scenario presets or edit `config.json` thresholds live
- Scan a **real local folder** 100% client-side (zero uploads)
- Inspect colour-coded check cards, ANSI-styled terminal output, rolling 50-run history, and the `--summary` failure breakdown

## Project Structure

```text
PySentinel/
├── alerts.py          # AlertManager (consecutive failures, recovery) & alerts.log helpers
├── checks.py          # Base Check class, system checks, WebsiteCheck, and registry
├── config.py          # JSON configuration loader, defaults, and path resolution
├── config.json        # Thresholds, watched folders, websites, watch & alert settings
├── main.py            # CLI runner, watch mode, ANSI output, --summary, --report
├── status_page.py     # Self-contained auto-refreshing status.html generator
├── tests/
│   └── test_pysentinel.py  # 45 offline pytest / unittest tests (mocked HTTP)
├── requirements.txt   # Python dependencies (requests, pytest)
├── history.json       # Rolling log of the last 50 runs
├── uptime.csv         # Append-only CSV log of website uptime checks
├── alerts.log         # Timestamped [ALERT] and [RECOVERED] event log
├── status.html        # Auto-generated HTML status page
├── docs/              # Interactive GitHub Pages web dashboard
├── screenshots/       # Project screenshots (code, terminal, status/web dashboard)
├── .gitignore
└── README.md
```

## Implemented Checks

All checks inherit from `Check` and return the same dictionary shape:
`{"name": ..., "status": "OK" | "WARN" | "FAIL", "detail": ...}`.

- **`DiskSpaceCheck`** — Reports free disk percentage and warns/fails below configured thresholds.
- **`FolderSizeCheck`** — Sums file sizes across watched folders and flags sizes above `warn_folder_mb` / `max_folder_mb`.
- **`LargeFileCheck`** — Finds the largest file in each watched folder and flags files above `warn_file_mb` / `max_file_mb`.
- **`FileAgeCheck`** *(Week 2 Stretch Goal)* — Warns if `backup_folder` has no files newer than `max_age_days` (default: `7`).
- **`WebsiteCheck`** *(Week 3 + Stretch Goal)* — Sends an HTTP `GET` request with a timeout, measures response time in ms, returns `OK` for fast `2xx`, `WARN` for slow `2xx` (`> slow_response_ms`), and `FAIL` for non-`2xx` status codes, timeouts, connection errors, request errors, or missing `expected_text`.

## How to Run

Install dependencies once and run from inside the `PySentinel` folder:

```bash
# Install dependencies
pip3 install -r requirements.txt

# Run all checks once (updates history.json, uptime.csv, and status.html)
python3 main.py

# Start scheduled watch mode (every 60s, opens status.html, alerts after 2 consecutive FAILs)
python3 main.py watch --every 60

# Watch mode options (optional)
python3 main.py watch --every 10 --rounds 3 --no-open
python3 main.py watch --every 60 --config path/to/custom_config.json --no-color

# View website uptime percentage and average response time per site
python3 main.py --report

# View failure, warning, and OK counts from history.json
python3 main.py --summary

# Disable ANSI colours
python3 main.py --no-color
```

Press `Ctrl+C` during `watch` mode to stop cleanly with a goodbye message.

## Running the Tests

All tests run offline using `unittest.mock.patch` to fake `requests.get` and `time.sleep` — no real internet requests are made:

```bash
python3 -m pytest -v
```

You can also run the same suite with the standard library runner:

```bash
python3 -m unittest discover -s tests -v
```

## Configuration (`config.json`)

Edit `config.json` to change thresholds, watched folders, websites, watch interval, or alert settings without modifying Python code:

```json
{
  "disk_path": "/",
  "min_free_percent": 10,
  "warn_free_percent": 20,
  "folders": ["."],
  "max_folder_mb": 500,
  "warn_folder_mb": 250,
  "max_file_mb": 100,
  "warn_file_mb": 50,
  "backup_folder": ".",
  "max_age_days": 7,
  "history_file": "history.json",
  "max_history_runs": 50,
  "request_timeout": 5,
  "slow_response_ms": 1500,
  "uptime_file": "uptime.csv",
  "watch_interval_seconds": 60,
  "alert_threshold": 2,
  "alerts_file": "alerts.log",
  "status_file": "status.html",
  "sites": [
    {
      "url": "https://example.com",
      "expected_text": "Example Domain"
    },
    {
      "url": "https://www.python.org",
      "expected_text": "Python"
    },
    "https://this-site-does-not-exist-pysentinel.invalid"
  ]
}
```

| Key | Default | Description |
| --- | --- | --- |
| `disk_path` | `"/"` | Filesystem path checked by `DiskSpaceCheck` |
| `min_free_percent` / `warn_free_percent` | `10` / `20` | Disk free-space `FAIL` / `WARN` thresholds |
| `folders` | `["."]` | Folders scanned by `FolderSizeCheck` and `LargeFileCheck` (`~` supported) |
| `max_folder_mb` / `warn_folder_mb` | `500` / `250` | Folder size `FAIL` / `WARN` limits in MB |
| `max_file_mb` / `warn_file_mb` | `100` / `50` | Largest single file `FAIL` / `WARN` limits in MB |
| `backup_folder` / `max_age_days` | `"."` / `7` | Backup freshness path and max age in days (`fail_age_days` optional) |
| `request_timeout` | `5` | Per-request HTTP timeout in seconds |
| `slow_response_ms` | `1500` | Latency threshold in ms above which a `2xx` site returns `WARN` |
| `watch_interval_seconds` | `60` | Default interval for `watch` mode and `status.html` meta refresh |
| `alert_threshold` | `2` | Consecutive `FAIL` rounds required before raising `[ALERT]` |
| `alerts_file` | `"alerts.log"` | Append-only log file for `[ALERT]` and `[RECOVERED]` events |
| `status_file` | `"status.html"` | Generated HTML status page path |
| `history_file` / `max_history_runs` | `"history.json"` / `50` | Rolling JSON history file and maximum retained runs |
| `uptime_file` | `"uptime.csv"` | Append-only CSV log (`timestamp,url,status_code,response_ms,status`) |

Entries in `sites` can be plain URL strings or objects with `url` plus optional `name`, `expected_text`, `timeout`, and `warn_ms`.

## Adding a New Check

Because `main.py` loads checks via `@register_check` and `build_checks(config)`, adding a new check only requires writing a new subclass in `checks.py` with `run()` and `from_config()` — no changes to the main loop are needed.

## Sample Output

Watch mode (`python3 main.py watch --every 2 --rounds 3 --no-open`):

```text
Starting PySentinel watch mode (every 2s, alert after 2 consecutive FAILs). Press Ctrl+C to stop.

=== Watch Round #1 ===
...
Totals: 9 OK, 0 WARN, 2 FAIL
Saved run to history.json (6/50 entries). Appended 7 row(s) to uptime.csv. Updated status.html.
Sleeping 2s until next round (Ctrl+C to stop)...

=== Watch Round #2 ===
...
Totals: 9 OK, 0 WARN, 2 FAIL
2026-12-29 21:16:17 [ALERT] Website (this-site-does-not-exist-...) — failed 2 consecutive time(s): Connection error: DNS lookup failed (host not found)
2026-12-29 21:16:17 [ALERT] Website (www.python.org/this-page-...) — failed 2 consecutive time(s): HTTP 404 Not Found (35 ms)
Saved run to history.json (7/50 entries). Appended 7 row(s) to uptime.csv. Logged 2 alert event(s) to alerts.log. Updated status.html.
Sleeping 2s until next round (Ctrl+C to stop)...

=== Watch Round #3 ===
...
Totals: 9 OK, 0 WARN, 2 FAIL
Saved run to history.json (8/50 entries). Appended 7 row(s) to uptime.csv. Updated status.html.

Completed 3 watch round(s). Goodbye!
```

Alert log (`alerts.log`):

```text
2026-12-29 21:16:17 [ALERT] Website (this-site-does-not-exist-...) — failed 2 consecutive time(s): Connection error: DNS lookup failed (host not found)
2026-12-29 21:16:17 [ALERT] Website (www.python.org/this-page-...) — failed 2 consecutive time(s): HTTP 404 Not Found (35 ms)
```

Website uptime report (`python3 main.py --report`):

```text
PySentinel Website Uptime Report  (35 check(s) in uptime.csv)
--------------------------------------------------------------------------------------
Site URL                                               Uptime   Up/Tot    Avg ms
--------------------------------------------------------------------------------------
https://this-site-does-not-exist-pysentinel.invalid      0.0%      0/5       N/A
https://www.python.org/this-page-does-not-exist-p...     0.0%      0/5  182.7 ms
https://example.com                                    100.0%      5/5   73.6 ms
https://github.com                                     100.0%      5/5  200.5 ms
https://requests.readthedocs.io/en/latest/             100.0%      5/5  168.9 ms
https://www.python.org                                 100.0%      5/5  216.0 ms
https://www.wikipedia.org                              100.0%      5/5  475.5 ms
--------------------------------------------------------------------------------------
```

## Screenshots

| OOP Code & Config | Terminal Demo & `--summary` | Live Web Dashboard |
| --- | --- | --- |
| ![Code Architecture](screenshots/01_code_architecture.png) | ![Terminal Demo](screenshots/02_terminal_demo.png) | ![Live Web Dashboard](screenshots/03_live_web_dashboard.png) |
| **`WebsiteCheck` Code** | **Week 3 Terminal Demo** | **`uptime.csv` & Tests** |
| ![WebsiteCheck Code](screenshots/04_week3_website_check_code.png) | ![Week 3 Terminal Demo](screenshots/05_week3_terminal_demo.png) | ![uptime.csv and Tests](screenshots/06_week3_uptime_csv_and_tests.png) |
