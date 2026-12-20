# PySentinel — Week 2: Configurable Checks with Classes

**SkillMe Python Internship Project** · *PySentinel: Automated Web Intelligence & System Monitor*

[![Live Demo](https://img.shields.io/badge/Live%20Demo-GitHub%20Pages-38bdf8?style=for-the-badge)](https://tiwariadhyayan66-gif.github.io/PySentinel/)
[![Release v2.0.0](https://img.shields.io/badge/Release-v2.0.0-22c55e?style=for-the-badge)](https://github.com/tiwariadhyayan66-gif/PySentinel/releases/tag/v2.0.0)

> **Live Web App:** https://tiwariadhyayan66-gif.github.io/PySentinel/  
> **Download Archive (`PySentinel.zip`):** https://github.com/tiwariadhyayan66-gif/PySentinel/releases/tag/v2.0.0

Week 2 refactors system health checks into reusable Python classes backed by a JSON configuration file, ANSI colour-coded terminal output, rolling run history (`history.json`), and a failure summary report. Uses only the Python standard library — no external packages required.

## Live Interactive Web Dashboard

Try PySentinel directly in your browser at **[tiwariadhyayan66-gif.github.io/PySentinel](https://tiwariadhyayan66-gif.github.io/PySentinel/)**:

- Switch between scenario presets (*Healthy*, *Warning*, *Critical Fail*, *Stale Backup*, *Impossible Limit*) or edit `config.json` thresholds live
- Scan a **real local folder** 100% client-side (zero uploads) for `FolderSizeCheck`, `LargeFileCheck`, and `FileAgeCheck`
- Inspect colour-coded check cards, ANSI-styled terminal output, rolling 50-run history, and the `--summary` failure breakdown

## Project Structure

```text
PySentinel/
├── checks.py      # Base Check class, subclasses, and check registry
├── config.py      # JSON configuration loader and defaults
├── config.json    # Thresholds, watched folders, and history settings
├── main.py        # CLI runner, ANSI output, history persistence, --summary
├── history.json   # Rolling log of the last 50 runs
├── docs/          # Interactive GitHub Pages web dashboard
├── screenshots/   # Project screenshots (code, terminal, web dashboard)
├── .gitignore
└── README.md
```

## Implemented Checks

All checks inherit from `Check` and return the same dictionary shape:
`{"name": ..., "status": "OK" | "WARN" | "FAIL", "detail": ...}`.

- **`DiskSpaceCheck`** — Reports free disk percentage and warns/fails below configured thresholds.
- **`FolderSizeCheck`** — Sums file sizes across watched folders and flags sizes above `warn_folder_mb` / `max_folder_mb`.
- **`LargeFileCheck`** — Finds the largest file in each watched folder and flags files above `warn_file_mb` / `max_file_mb`.
- **`FileAgeCheck`** *(Stretch Goal)* — Warns if the configured `backup_folder` has no files newer than `max_age_days` (default: `7`).

## How to Run

Run from inside the `PySentinel` folder:

```bash
# Run all checks and append results to history.json
python3 main.py

# View failure, warning, and OK counts from history.json
python3 main.py --summary

# Run using a custom configuration file
python3 main.py --config path/to/custom_config.json

# Disable ANSI colours
python3 main.py --no-color
```

## Configuration (`config.json`)

Edit `config.json` to change thresholds or watched folders without modifying Python code:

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
  "max_history_runs": 50
}
```

- Paths support `~` expansion (for example, `"~/Downloads"`).
- Optional `fail_age_days` can be added to make `FileAgeCheck` return `FAIL` for very stale backups.
- `history.json` automatically trims old entries so it never exceeds `max_history_runs` (default: `50`).

## Adding a New Check

Because `main.py` loads checks via `@register_check` and `build_checks(config)`, adding a new check only requires writing a new subclass in `checks.py` with `run()` and `from_config()` — no changes to the main loop are needed.

## Sample Output

Default run:

```text
PySentinel Health Report  (Run time: 2026-12-20 19:01:26)
------------------------------------------------------------------------
[OK  ] DiskSpace (/)              65.3% free (300.6 GB free / 460.4 GB total; min 10.0%)
[OK  ] FolderSize (.)             19.4 KB across 5 file(s) (limit 500.0 MB)
[OK  ] LargeFile (.)              Largest: checks.py (11.1 KB, limit 100.0 MB)
[OK  ] FileAge (.)                Newest file: checks.py (0.0h ago, max age 7.0 day(s))
------------------------------------------------------------------------
Totals: 4 OK, 0 WARN, 0 FAIL

Saved run to history.json (1/50 entries).
```

Failure summary (`python3 main.py --summary`):

```text
PySentinel Failure Summary  (3 run(s) in history.json)
------------------------------------------------------------------------
Check Name                       FAIL   WARN     OK
------------------------------------------------------------------------
DiskSpace (/)                       1      0      2
FolderSize (.)                      1      0      2
LargeFile (.)                       0      1      2
FileAge (.)                         0      0      3
------------------------------------------------------------------------
```

## Screenshots

| OOP Code & Config | Terminal Demo & `--summary` | Live Web Dashboard |
| --- | --- | --- |
| ![Code Architecture](screenshots/01_code_architecture.png) | ![Terminal Demo](screenshots/02_terminal_demo.png) | ![Live Web Dashboard](screenshots/03_live_web_dashboard.png) |
