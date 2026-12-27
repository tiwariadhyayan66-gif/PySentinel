# PySentinel — Week 3: Website Uptime Checks with `requests`

**SkillMe Python Internship Project** · *PySentinel: Automated Web Intelligence & System Monitor*

[![Live Demo](https://img.shields.io/badge/Live%20Demo-GitHub%20Pages-38bdf8?style=for-the-badge)](https://tiwariadhyayan66-gif.github.io/PySentinel/)
[![Release v2.0.0](https://img.shields.io/badge/Release-v2.0.0-22c55e?style=for-the-badge)](https://github.com/tiwariadhyayan66-gif/PySentinel/releases/tag/v2.0.0)

> **Live Web App:** https://tiwariadhyayan66-gif.github.io/PySentinel/  
> **Download Archive (`PySentinel.zip`):** https://github.com/tiwariadhyayan66-gif/PySentinel/releases/tag/v2.0.0

Building on Week 2's class-based system monitor, Week 3 adds HTTP website uptime monitoring using `requests`. Every site check runs with a timeout, handles `Timeout`, `ConnectionError`, and `RequestException` gracefully without crashing, supports optional expected page text validation (stretch goal), logs results to `uptime.csv`, and generates per-site uptime and average latency reports via `--report`.

## Live Interactive Web Dashboard

Try PySentinel directly in your browser at **[tiwariadhyayan66-gif.github.io/PySentinel](https://tiwariadhyayan66-gif.github.io/PySentinel/)**:

- Switch between scenario presets (*Healthy*, *Warning*, *Critical Fail*, *Stale Backup*, *Impossible Limit*) or edit `config.json` thresholds live
- Scan a **real local folder** 100% client-side (zero uploads) for `FolderSizeCheck`, `LargeFileCheck`, and `FileAgeCheck`
- Inspect colour-coded check cards, ANSI-styled terminal output, rolling 50-run history, and the `--summary` failure breakdown

## Project Structure

```text
PySentinel/
├── checks.py          # Base Check class, system checks, WebsiteCheck, and registry
├── config.py          # JSON configuration loader, defaults, and path resolution
├── config.json        # Thresholds, watched folders, websites, and log settings
├── main.py            # CLI runner, ANSI output, history.json, uptime.csv, --summary, --report
├── requirements.txt   # Python dependency list (requests)
├── history.json       # Rolling log of the last 50 runs
├── uptime.csv         # Append-only CSV log of website uptime checks
├── docs/              # Interactive GitHub Pages web dashboard
├── screenshots/       # Project screenshots (code, terminal, web dashboard)
├── .gitignore
└── README.md
```

## Implemented Checks

All checks inherit from `Check` and return the same dictionary shape:
`{"name": ..., "status": "OK" | "WARN" | "FAIL", "detail": ...}`.

- **`DiskSpaceCheck`** — Reports free disk percentage and warns/fails below configured thresholds.
- **`FolderSizeCheck`** — Sums file sizes across watched folders and flags sizes above `warn_folder_mb` / `max_folder_mb`.
- **`LargeFileCheck`** — Finds the largest file in each watched folder and flags files above `warn_file_mb` / `max_file_mb`.
- **`FileAgeCheck`** *(Week 2 Stretch Goal)* — Warns if the configured `backup_folder` has no files newer than `max_age_days` (default: `7`).
- **`WebsiteCheck`** *(Week 3 + Stretch Goal)* — Sends an HTTP `GET` request with a timeout, measures response time in ms, returns `OK` for fast `2xx`, `WARN` for slow `2xx` (`> slow_response_ms`), and `FAIL` for non-`2xx` status codes, timeouts, connection errors, request errors, or missing `expected_text`.

## How to Run

Install dependencies once and run from inside the `PySentinel` folder:

```bash
# Install dependencies
pip3 install -r requirements.txt

# Run all system and website checks (updates history.json and uptime.csv)
python3 main.py

# View website uptime percentage and average response time per site
python3 main.py --report

# View failure, warning, and OK counts from history.json
python3 main.py --summary

# Run using a custom configuration file
python3 main.py --config path/to/custom_config.json

# Disable ANSI colours
python3 main.py --no-color
```

## Configuration (`config.json`)

Edit `config.json` to change thresholds, watched folders, or monitored URLs without modifying Python code:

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

- Paths support `~` expansion (for example, `"~/Downloads"`).
- Entries in `sites` can be plain URL strings or objects with `url` plus optional `name`, `expected_text`, `timeout`, and `warn_ms`.
- Optional `fail_age_days` can be added to make `FileAgeCheck` return `FAIL` for very stale backups.
- `history.json` automatically trims old entries so it never exceeds `max_history_runs` (default: `50`).
- `uptime.csv` appends rows with columns: `timestamp,url,status_code,response_ms,status`.

## Adding a New Check

Because `main.py` loads checks via `@register_check` and `build_checks(config)`, adding a new check only requires writing a new subclass in `checks.py` with `run()` and `from_config()` — no changes to the main loop are needed.

## Sample Output

Default run (`python3 main.py`):

```text
PySentinel Health Report  (Run time: 2026-12-21 12:06:41)
--------------------------------------------------------------------------------------
[OK  ] DiskSpace (/)                          64.9% free (298.9 GB free / 460.4 GB total; min 10.0%)
[OK  ] FolderSize (.)                         2.1 MB across 15 file(s) (limit 500.0 MB)
[OK  ] LargeFile (.)                          Largest: screenshots/01_code_architecture.png (871.5 KB, limit 100.0 MB)
[OK  ] FileAge (.)                            Newest file: uptime.csv (0.0h ago, max age 7.0 day(s))
[OK  ] Website (example.com)                  HTTP 200 (75 ms; matched 'Example Domain')
[OK  ] Website (www.python.org)               HTTP 200 (110 ms; matched 'Python')
[OK  ] Website (github.com)                   HTTP 200 (190 ms; matched 'GitHub')
[OK  ] Website (requests.readthedocs.io/e...) HTTP 200 (69 ms; matched 'Requests')
[OK  ] Website (www.wikipedia.org)            HTTP 200 (293 ms; matched 'Wikipedia')
[FAIL] Website (this-site-does-not-exist-...) Connection error: DNS lookup failed (host not found)
[FAIL] Website (www.python.org/this-page-...) HTTP 404 Not Found (106 ms)
--------------------------------------------------------------------------------------
Totals: 9 OK, 0 WARN, 2 FAIL

Saved run to history.json (5/50 entries). Appended 7 row(s) to uptime.csv.
```

Website uptime report (`python3 main.py --report`):

```text
PySentinel Website Uptime Report  (14 check(s) in uptime.csv)
--------------------------------------------------------------------------------------
Site URL                                               Uptime   Up/Tot    Avg ms
--------------------------------------------------------------------------------------
https://this-site-does-not-exist-pysentinel.invalid      0.0%      0/2       N/A
https://www.python.org/this-page-does-not-exist-p...     0.0%      0/2  247.2 ms
https://example.com                                    100.0%      2/2   85.8 ms
https://github.com                                     100.0%      2/2  257.1 ms
https://requests.readthedocs.io/en/latest/             100.0%      2/2  180.2 ms
https://www.python.org                                 100.0%      2/2  464.2 ms
https://www.wikipedia.org                              100.0%      2/2  678.6 ms
--------------------------------------------------------------------------------------
```

Failure summary (`python3 main.py --summary`):

```text
PySentinel Failure Summary  (5 run(s) in history.json)
--------------------------------------------------------------------------------------
Check Name                               FAIL   WARN     OK
--------------------------------------------------------------------------------------
Website (this-site-does-not-exist-...)      2      0      0
Website (www.python.org/this-page-...)      2      0      0
DiskSpace (/)                               1      0      4
FolderSize (.)                              1      0      4
LargeFile (.)                               0      1      4
FileAge (.)                                 0      0      5
Website (example.com)                       0      0      2
Website (github.com)                        0      0      2
Website (requests.readthedocs.io/e...)      0      0      2
Website (www.python.org)                    0      0      2
Website (www.wikipedia.org)                 0      0      2
--------------------------------------------------------------------------------------
```

## Screenshots

| OOP Code & Config | Terminal Demo & `--summary` | Live Web Dashboard |
| --- | --- | --- |
| ![Code Architecture](screenshots/01_code_architecture.png) | ![Terminal Demo](screenshots/02_terminal_demo.png) | ![Live Web Dashboard](screenshots/03_live_web_dashboard.png) |
