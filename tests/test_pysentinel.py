"""Comprehensive automated test suite for PySentinel (Weeks 1–4).

Runs entirely offline using ``unittest`` and ``unittest.mock`` so no real
internet requests are made. Compatible with both ``pytest`` and
``python3 -m unittest``.
"""

from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import alerts
import checks
import config
import main
import status_page


def _mock_response(
    status_code: int = 200,
    reason: str = "OK",
    text: str = "Example Domain",
) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.reason = reason
    resp.text = text
    return resp


class TestConfig(unittest.TestCase):
    def test_load_config_merges_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "cfg.json"
            cfg_path.write_text(json.dumps({"min_free_percent": 25}), encoding="utf-8")

            loaded = config.load_config(cfg_path)
            self.assertEqual(loaded["min_free_percent"], 25)
            self.assertEqual(loaded["request_timeout"], 5.0)
            self.assertEqual(loaded["uptime_file"], "uptime.csv")
            self.assertEqual(loaded["sites"], [])

    def test_load_config_missing_file_raises(self) -> None:
        with self.assertRaises(FileNotFoundError):
            config.load_config("/nonexistent/path/config.json")

    def test_load_config_invalid_json_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "bad.json"
            cfg_path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                config.load_config(cfg_path)

    def test_load_config_non_object_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "list.json"
            cfg_path.write_text(json.dumps(["a", "b"]), encoding="utf-8")
            with self.assertRaises(ValueError):
                config.load_config(cfg_path)

    def test_resolve_paths_relative_and_absolute(self) -> None:
        rel_cfg = {
            "history_file": "h.json",
            "uptime_file": "u.csv",
            "alerts_file": "a.log",
            "status_file": "s.html",
        }
        self.assertEqual(config.resolve_history_path(rel_cfg), config.BASE_DIR / "h.json")
        self.assertEqual(config.resolve_uptime_path(rel_cfg), config.BASE_DIR / "u.csv")
        self.assertEqual(config.resolve_alerts_path(rel_cfg), config.BASE_DIR / "a.log")
        self.assertEqual(config.resolve_status_path(rel_cfg), config.BASE_DIR / "s.html")

        abs_h = Path("/tmp/custom_h.json")
        abs_u = Path("/tmp/custom_u.csv")
        abs_a = Path("/tmp/custom_a.log")
        abs_s = Path("/tmp/custom_s.html")
        abs_cfg = {
            "history_file": str(abs_h),
            "uptime_file": str(abs_u),
            "alerts_file": str(abs_a),
            "status_file": str(abs_s),
        }
        self.assertEqual(config.resolve_history_path(abs_cfg), abs_h)
        self.assertEqual(config.resolve_uptime_path(abs_cfg), abs_u)
        self.assertEqual(config.resolve_alerts_path(abs_cfg), abs_a)
        self.assertEqual(config.resolve_status_path(abs_cfg), abs_s)


class TestHelpers(unittest.TestCase):
    def test_human_size(self) -> None:
        self.assertEqual(checks.human_size(512), "512 B")
        self.assertEqual(checks.human_size(1024), "1.0 KB")
        self.assertEqual(checks.human_size(5242880), "5.0 MB")
        self.assertEqual(checks.human_size(2 * 1024**3), "2.0 GB")
        self.assertEqual(checks.human_size(1024**4), "1.0 TB")

    def test_format_mb_limit(self) -> None:
        self.assertEqual(checks._format_mb_limit(0), "0.0 MB")
        self.assertEqual(checks._format_mb_limit(-5), "-5.0 MB")
        self.assertEqual(checks._format_mb_limit(0.005), checks.human_size(0.005 * checks.BYTES_PER_MB))

    def test_normalize_folders(self) -> None:
        self.assertEqual(checks._normalize_folders("~/Downloads"), ["~/Downloads"])
        self.assertEqual(checks._normalize_folders("   "), [])
        self.assertEqual(checks._normalize_folders(["a", "", "b", 123]), ["a", "b"])
        self.assertEqual(checks._normalize_folders(None), [])

    def test_normalize_sites(self) -> None:
        raw = [
            "https://example.com",
            "   ",
            {"url": " https://python.org ", "expected_text": "Python"},
            {"url": ""},
            {"no_url": True},
            42,
        ]
        normalized = checks._normalize_sites(raw)
        self.assertEqual(
            normalized,
            [
                {"url": "https://example.com"},
                {"url": "https://python.org", "expected_text": "Python"},
            ],
        )
        self.assertEqual(checks._normalize_sites("not-a-list"), [])

    def test_short_url_label(self) -> None:
        self.assertEqual(checks._short_url_label("https://example.com"), "example.com")
        self.assertEqual(checks._short_url_label("https://example.com/"), "example.com")
        long_url = "https://very-long-domain-name-example.com/with/a/deep/path"
        label = checks._short_url_label(long_url, max_len=28)
        self.assertEqual(len(label), 28)
        self.assertTrue(label.endswith("..."))

    def test_clean_request_error(self) -> None:
        dns = requests.exceptions.ConnectionError("NameResolutionError: failed to resolve 'bad.invalid'")
        self.assertIn("DNS lookup failed", checks._clean_request_error(dns))

        refused = requests.exceptions.ConnectionError("Connection refused")
        self.assertEqual(checks._clean_request_error(refused), "Connection refused")

        ssl_err = requests.exceptions.SSLError("SSL certificate verify failed")
        self.assertEqual(checks._clean_request_error(ssl_err), "SSL/TLS certificate error")

        unreach = requests.exceptions.ConnectionError("Network is unreachable")
        self.assertEqual(checks._clean_request_error(unreach), "Network unreachable")

        reset = requests.exceptions.ConnectionError("Connection reset by peer")
        self.assertEqual(checks._clean_request_error(reset), "Connection reset by peer")


class TestSystemChecks(unittest.TestCase):
    def _assert_result_shape(self, result: dict[str, str]) -> None:
        self.assertEqual(set(result.keys()), {"name", "status", "detail"})
        self.assertIn(result["status"], {"OK", "WARN", "FAIL"})
        self.assertIsInstance(result["name"], str)
        self.assertIsInstance(result["detail"], str)

    def test_disk_space_thresholds(self) -> None:
        fake_usage = MagicMock(total=1000, free=200)  # 20% free
        with patch("checks.shutil.disk_usage", return_value=fake_usage):
            ok = checks.DiskSpaceCheck("/", min_free_percent=10, warn_free_percent=15).run()
            self._assert_result_shape(ok)
            self.assertEqual(ok["status"], "OK")

            warn = checks.DiskSpaceCheck("/", min_free_percent=10, warn_free_percent=25).run()
            self.assertEqual(warn["status"], "WARN")

            fail = checks.DiskSpaceCheck("/", min_free_percent=30).run()
            self.assertEqual(fail["status"], "FAIL")

            impossible = checks.DiskSpaceCheck("/", min_free_percent=150).run()
            self.assertEqual(impossible["status"], "FAIL")

    def test_disk_space_nonexistent_path(self) -> None:
        res = checks.DiskSpaceCheck("/definitely/missing/path").run()
        self._assert_result_shape(res)
        self.assertEqual(res["status"], "FAIL")

    def test_folder_size_and_ignored_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data.bin").write_bytes(b"x" * 1024)  # 1 KB
            git_dir = root / ".git"
            git_dir.mkdir()
            (git_dir / "big.pack").write_bytes(b"y" * (1024 * 1024))  # ignored
            cache_dir = root / "__pycache__"
            cache_dir.mkdir()
            (cache_dir / "mod.pyc").write_bytes(b"z" * (1024 * 1024))  # ignored

            ok = checks.FolderSizeCheck(tmp, max_folder_mb=1.0).run()
            self._assert_result_shape(ok)
            self.assertEqual(ok["status"], "OK")
            self.assertIn("1 file(s)", ok["detail"])

            warn = checks.FolderSizeCheck(tmp, max_folder_mb=0.0011, warn_folder_mb=0.0005).run()
            self.assertEqual(warn["status"], "WARN")

            fail = checks.FolderSizeCheck(tmp, max_folder_mb=0.0005).run()
            self.assertEqual(fail["status"], "FAIL")

            zero_limit = checks.FolderSizeCheck(tmp, max_folder_mb=0).run()
            self.assertEqual(zero_limit["status"], "FAIL")

    def test_folder_size_invalid_paths(self) -> None:
        self.assertEqual(checks.FolderSizeCheck("/no/such/folder").run()["status"], "FAIL")
        with tempfile.NamedTemporaryFile() as fh:
            self.assertEqual(checks.FolderSizeCheck(fh.name).run()["status"], "FAIL")

    def test_large_file_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty = checks.LargeFileCheck(tmp, max_file_mb=1.0).run()
            self._assert_result_shape(empty)
            self.assertEqual(empty["status"], "OK")

            empty_zero = checks.LargeFileCheck(tmp, max_file_mb=0).run()
            self.assertEqual(empty_zero["status"], "FAIL")

            (Path(tmp) / "small.txt").write_bytes(b"a" * 100)
            (Path(tmp) / "big.bin").write_bytes(b"b" * 2048)

            ok = checks.LargeFileCheck(tmp, max_file_mb=1.0).run()
            self.assertEqual(ok["status"], "OK")
            self.assertIn("big.bin", ok["detail"])

            warn = checks.LargeFileCheck(tmp, max_file_mb=0.0022, warn_file_mb=0.001).run()
            self.assertEqual(warn["status"], "WARN")

            fail = checks.LargeFileCheck(tmp, max_file_mb=0.001).run()
            self.assertEqual(fail["status"], "FAIL")

    def test_file_age_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty = checks.FileAgeCheck(tmp, max_age_days=7).run()
            self._assert_result_shape(empty)
            self.assertEqual(empty["status"], "WARN")

            f = Path(tmp) / "backup.tar"
            f.write_text("ok", encoding="utf-8")

            fresh = checks.FileAgeCheck(tmp, max_age_days=7).run()
            self.assertEqual(fresh["status"], "OK")

            # Set mtime to 10 days ago
            old_ts = time.time() - (10 * checks.SECONDS_PER_DAY)
            os.utime(f, (old_ts, old_ts))

            warn = checks.FileAgeCheck(tmp, max_age_days=7).run()
            self.assertEqual(warn["status"], "WARN")

            fail = checks.FileAgeCheck(tmp, max_age_days=7, fail_age_days=9).run()
            self.assertEqual(fail["status"], "FAIL")

        self.assertEqual(checks.FileAgeCheck.from_config({"backup_folder": ""}), [])

    def test_build_checks_includes_all_registered_subclasses(self) -> None:
        cfg = {
            "disk_path": "/",
            "folders": ["."],
            "backup_folder": ".",
            "sites": ["https://example.com", {"url": "https://python.org", "expected_text": "Python"}],
        }
        built = checks.build_checks(cfg)
        types = [type(c).__name__ for c in built]
        self.assertEqual(
            types,
            [
                "DiskSpaceCheck",
                "FolderSizeCheck",
                "LargeFileCheck",
                "FileAgeCheck",
                "WebsiteCheck",
                "WebsiteCheck",
            ],
        )


class TestWebsiteCheck(unittest.TestCase):
    def test_200_ok_and_timeout_passed(self) -> None:
        with patch("checks.requests.get", return_value=_mock_response(200, "OK", "hello")) as mock_get:
            chk = checks.WebsiteCheck("https://example.com", timeout=3.5, warn_ms=5000)
            res = chk.run()

        self.assertEqual(set(res.keys()), {"name", "status", "detail"})
        self.assertEqual(res["status"], "OK")
        self.assertIn("HTTP 200", res["detail"])
        self.assertEqual(chk.last_uptime_record["url"], "https://example.com")
        self.assertEqual(chk.last_uptime_record["status_code"], 200)
        self.assertEqual(chk.last_uptime_record["status"], "OK")
        _, kwargs = mock_get.call_args
        self.assertEqual(kwargs["timeout"], 3.5)

    def test_timeout_clamped_positive(self) -> None:
        chk = checks.WebsiteCheck("https://example.com", timeout=0)
        self.assertGreaterEqual(chk.timeout, 0.1)

    def test_slow_200_returns_warn(self) -> None:
        with patch("checks.requests.get", return_value=_mock_response(200, "OK", "Example Domain")):
            chk = checks.WebsiteCheck("https://example.com", warn_ms=-1, expected_text="example domain")
            res = chk.run()
        self.assertEqual(res["status"], "WARN")
        self.assertIn("slow", res["detail"])
        self.assertIn("matched", res["detail"])
        self.assertEqual(chk.last_uptime_record["status"], "WARN")

    def test_expected_text_case_insensitive_match_and_mismatch(self) -> None:
        with patch("checks.requests.get", return_value=_mock_response(200, "OK", "Welcome to EXAMPLE DOMAIN")):
            ok = checks.WebsiteCheck("https://example.com", expected_text="example domain").run()
            self.assertEqual(ok["status"], "OK")

            bad = checks.WebsiteCheck("https://example.com", expected_text="Maintenance Mode").run()
            self.assertEqual(bad["status"], "FAIL")
            self.assertIn("missing text", bad["detail"])

    def test_non_2xx_returns_fail(self) -> None:
        for code, reason in ((404, "Not Found"), (500, "Internal Server Error"), (301, "Moved Permanently")):
            with patch("checks.requests.get", return_value=_mock_response(code, reason, "")):
                chk = checks.WebsiteCheck("https://example.com/test")
                res = chk.run()
            self.assertEqual(res["status"], "FAIL")
            self.assertIn(f"HTTP {code}", res["detail"])
            self.assertEqual(chk.last_uptime_record["status_code"], code)

    def test_timeout_connection_and_request_exceptions(self) -> None:
        with patch("checks.requests.get", side_effect=requests.exceptions.Timeout("timed out")):
            chk = checks.WebsiteCheck("https://slow.invalid", timeout=2.0)
            res = chk.run()
            self.assertEqual(res["status"], "FAIL")
            self.assertIn("Timeout after 2.0s", res["detail"])
            self.assertIsNone(chk.last_uptime_record["status_code"])

        with patch("checks.requests.get", side_effect=requests.exceptions.ConnectionError("NameResolutionError")):
            chk = checks.WebsiteCheck("https://bad.invalid")
            res = chk.run()
            self.assertEqual(res["status"], "FAIL")
            self.assertIn("DNS lookup failed", res["detail"])
            self.assertIsNone(chk.last_uptime_record["status_code"])

        with patch("checks.requests.get", side_effect=requests.exceptions.TooManyRedirects("loop")):
            chk = checks.WebsiteCheck("https://loop.invalid")
            res = chk.run()
            self.assertEqual(res["status"], "FAIL")
            self.assertIn("Request error", res["detail"])
            self.assertIsNone(chk.last_uptime_record["status_code"])

    def test_from_config_overrides(self) -> None:
        cfg = {
            "request_timeout": 4,
            "slow_response_ms": 1200,
            "sites": [
                "https://plain.example",
                {
                    "url": "https://custom.example",
                    "name": "Custom",
                    "timeout": 9,
                    "warn_ms": 300,
                    "expected_text": "OK",
                },
            ],
        }
        built = checks.WebsiteCheck.from_config(cfg)
        self.assertEqual(len(built), 2)
        self.assertEqual(built[0].timeout, 4.0)
        self.assertEqual(built[0].warn_ms, 1200.0)
        self.assertIsNone(built[0].expected_text)
        self.assertEqual(built[1].name, "Custom")
        self.assertEqual(built[1].timeout, 9.0)
        self.assertEqual(built[1].warn_ms, 300.0)
        self.assertEqual(built[1].expected_text, "OK")


class TestPersistenceAndReports(unittest.TestCase):
    def test_load_history_edge_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.json"
            self.assertEqual(main.load_history(missing), [])

            corrupt = Path(tmp) / "corrupt.json"
            corrupt.write_text("{bad", encoding="utf-8")
            self.assertEqual(main.load_history(corrupt), [])

            non_list = Path(tmp) / "dict.json"
            non_list.write_text(json.dumps({"a": 1}), encoding="utf-8")
            self.assertEqual(main.load_history(non_list), [])

    def test_save_run_enforces_rolling_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hpath = Path(tmp) / "history.json"
            for i in range(55):
                history = main.save_run(
                    [{"name": "CheckA", "status": "OK", "detail": f"run {i}"}],
                    hpath,
                    max_runs=50,
                    timestamp=f"2026-12-21 12:00:{i:02d}",
                )
            self.assertEqual(len(history), 50)
            self.assertEqual(history[0]["results"][0]["detail"], "run 5")
            self.assertEqual(history[-1]["results"][0]["detail"], "run 54")

    def test_append_uptime_rows_header_once_and_empty_noop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            upath = Path(tmp) / "uptime.csv"
            self.assertEqual(main.append_uptime_rows([], upath, "t1"), 0)
            self.assertFalse(upath.exists())

            recs1 = [
                {"url": "https://a.test", "status_code": 200, "response_ms": 100.24, "status": "OK"},
                {"url": "https://b.test", "status_code": None, "response_ms": 5.0, "status": "FAIL"},
            ]
            self.assertEqual(main.append_uptime_rows(recs1, upath, "2026-12-21 12:00:00"), 2)
            self.assertEqual(main.append_uptime_rows(recs1[:1], upath, "2026-12-21 12:01:00"), 1)

            with upath.open("r", encoding="utf-8", newline="") as handle:
                raw_rows = list(csv.reader(handle))
            self.assertEqual(raw_rows[0], main.UPTIME_CSV_HEADERS)
            self.assertEqual(len(raw_rows), 4)  # 1 header + 3 data rows
            self.assertEqual(raw_rows[2][2], "")  # blank status code for None

    def test_print_uptime_report_math_and_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "none.csv"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                main.print_uptime_report(missing, use_colour=False)
            self.assertIn("No uptime log found", buf.getvalue())

            upath = Path(tmp) / "uptime.csv"
            main.append_uptime_rows(
                [
                    {"url": "https://mix.test", "status_code": 200, "response_ms": 100.0, "status": "OK"},
                    {"url": "https://mix.test", "status_code": 200, "response_ms": 300.0, "status": "WARN"},
                    {"url": "https://mix.test", "status_code": 500, "response_ms": 200.0, "status": "FAIL"},
                    {"url": "https://mix.test", "status_code": None, "response_ms": 5000.0, "status": "FAIL"},
                    {"url": "https://down.test", "status_code": None, "response_ms": 4.0, "status": "FAIL"},
                ],
                upath,
                "2026-12-21 12:00:00",
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                main.print_uptime_report(upath, use_colour=False)
            out = buf.getvalue()
            # mix.test: 2 up (OK + WARN) out of 4 = 50.0%, avg of 100, 300, 200 = 200.0 ms
            self.assertIn("50.0%", out)
            self.assertIn("2/4", out)
            self.assertIn("200.0 ms", out)
            # down.test: 0/1 = 0.0%, N/A avg ms
            self.assertIn("0.0%", out)
            self.assertIn("0/1", out)
            self.assertIn("N/A", out)

    def test_print_uptime_report_ansi_alignment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            upath = Path(tmp) / "uptime.csv"
            main.append_uptime_rows(
                [
                    {"url": "https://up.test", "status_code": 200, "response_ms": 100.0, "status": "OK"},
                    {"url": "https://down.test", "status_code": 404, "response_ms": 80.0, "status": "FAIL"},
                ],
                upath,
                "2026-12-21 12:00:00",
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                main.print_uptime_report(upath, use_colour=True)
            out = buf.getvalue()
            self.assertIn("\033[", out)
            # Verify ANSI-wrapped percentage keeps 8-char visible width (e.g. "  100.0%" / "    0.0%")
            self.assertIn(f"{main.GREEN}  100.0%{main.RESET}", out)
            self.assertIn(f"{main.BOLD}{main.RED}    0.0%{main.RESET}", out)

    def test_print_summary_counts_and_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hpath = Path(tmp) / "history.json"
            main.save_run(
                [
                    {"name": "Alpha", "status": "OK", "detail": ""},
                    {"name": "Beta", "status": "FAIL", "detail": ""},
                    {"name": "Gamma", "status": "WARN", "detail": ""},
                ],
                hpath,
            )
            main.save_run(
                [
                    {"name": "Alpha", "status": "OK", "detail": ""},
                    {"name": "Beta", "status": "FAIL", "detail": ""},
                    {"name": "Gamma", "status": "OK", "detail": ""},
                ],
                hpath,
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                main.print_summary(hpath, use_colour=False)
            out = buf.getvalue()
            self.assertLess(out.index("Beta"), out.index("Gamma"))
            self.assertLess(out.index("Gamma"), out.index("Alpha"))
            self.assertIn("2 run(s)", out)


class TestCLI(unittest.TestCase):
    def test_cli_missing_config_returns_1(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(ROOT_DIR / "main.py"), "--config", "/no/such/cfg.json", "--no-color"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("Config error", proc.stdout)

    def test_cli_invalid_json_config_returns_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("{oops", encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(ROOT_DIR / "main.py"), "--config", str(bad), "--no-color"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 1)
            self.assertIn("Config error", proc.stdout)

    def test_cli_full_flow_mocked_and_no_color_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cfg_path = tmp_dir / "cfg.json"
            h_path = tmp_dir / "h.json"
            u_path = tmp_dir / "u.csv"
            a_path = tmp_dir / "a.log"
            s_path = tmp_dir / "s.html"
            cfg_path.write_text(
                json.dumps(
                    {
                        "disk_path": "/",
                        "folders": [tmp],
                        "backup_folder": tmp,
                        "history_file": str(h_path),
                        "uptime_file": str(u_path),
                        "alerts_file": str(a_path),
                        "status_file": str(s_path),
                        "sites": [
                            {"url": "https://ok.test", "expected_text": "Hello"},
                            "https://fail.test",
                        ],
                    }
                ),
                encoding="utf-8",
            )

            def fake_get(url: str, timeout: float, headers: dict[str, str]):
                if "ok.test" in url:
                    return _mock_response(200, "OK", "Hello World")
                raise requests.exceptions.ConnectionError("Connection refused")

            buf = io.StringIO()
            with (
                patch("checks.requests.get", side_effect=fake_get),
                patch.dict(os.environ, {"NO_COLOR": "1"}),
                patch.object(sys, "argv", ["main.py", "--config", str(cfg_path)]),
                contextlib.redirect_stdout(buf),
            ):
                rc = main.main()

            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertNotIn("\033[", out)
            self.assertIn("Appended 2 row(s)", out)
            self.assertIn("Updated s.html.", out)
            self.assertTrue(h_path.exists())
            self.assertTrue(u_path.exists())
            self.assertTrue(s_path.exists())

            rep_proc = subprocess.run(
                [sys.executable, str(ROOT_DIR / "main.py"), "--config", str(cfg_path), "--report", "--no-color"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(rep_proc.returncode, 0)
            self.assertIn("100.0%", rep_proc.stdout)
            self.assertIn("0.0%", rep_proc.stdout)

            sum_proc = subprocess.run(
                [sys.executable, str(ROOT_DIR / "main.py"), "--config", str(cfg_path), "--summary", "--no-color"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(sum_proc.returncode, 0)
            self.assertIn("1 run(s)", sum_proc.stdout)

    def test_cli_watch_flag_ordering(self) -> None:
        with patch.object(sys, "argv", ["main.py", "watch", "--every", "15", "--config", "a.json", "--no-color"]):
            args = main.parse_args()
        self.assertEqual(args.command, "watch")
        self.assertEqual(args.every, 15.0)
        self.assertEqual(args.config, "a.json")
        self.assertTrue(args.no_color)

        with patch.object(sys, "argv", ["main.py", "--config", "b.json", "--no-color", "watch", "--every", "30"]):
            args = main.parse_args()
        self.assertEqual(args.command, "watch")
        self.assertEqual(args.every, 30.0)
        self.assertEqual(args.config, "b.json")
        self.assertTrue(args.no_color)


class TestAlerts(unittest.TestCase):
    def test_single_failure_does_not_alert_but_two_in_a_row_do(self) -> None:
        mgr = alerts.AlertManager(threshold=2)
        failing = [{"name": "Website (bad.test)", "status": "FAIL", "detail": "Timeout after 5.0s"}]

        # First failure: counter increments to 1, no alert yet.
        ev1 = mgr.process_results(failing, "2026-12-29 10:00:00")
        self.assertEqual(ev1, [])
        self.assertEqual(mgr.fail_counts["Website (bad.test)"], 1)
        self.assertNotIn("Website (bad.test)", mgr.active_alerts)

        # Second consecutive failure: ALERT fires!
        ev2 = mgr.process_results(failing, "2026-12-29 10:01:00")
        self.assertEqual(len(ev2), 1)
        self.assertEqual(ev2[0]["kind"], "ALERT")
        self.assertEqual(ev2[0]["consecutive_failures"], 2)
        self.assertIn("Website (bad.test)", mgr.active_alerts)

        # Third consecutive failure: stays active without spamming duplicate ALERT.
        ev3 = mgr.process_results(failing, "2026-12-29 10:02:00")
        self.assertEqual(ev3, [])
        self.assertEqual(mgr.fail_counts["Website (bad.test)"], 3)

        # Returns to OK: RECOVERED event fires and counter resets.
        ok = [{"name": "Website (bad.test)", "status": "OK", "detail": "HTTP 200 (85 ms)"}]
        ev4 = mgr.process_results(ok, "2026-12-29 10:03:00")
        self.assertEqual(len(ev4), 1)
        self.assertEqual(ev4[0]["kind"], "RECOVERED")
        self.assertEqual(ev4[0]["consecutive_failures"], 3)
        self.assertEqual(mgr.fail_counts["Website (bad.test)"], 0)
        self.assertNotIn("Website (bad.test)", mgr.active_alerts)

    def test_intermittent_failure_and_ok_resets_without_alert(self) -> None:
        mgr = alerts.AlertManager(threshold=2)
        fail = [{"name": "Flaky", "status": "FAIL", "detail": "HTTP 503"}]
        ok = [{"name": "Flaky", "status": "OK", "detail": "HTTP 200"}]

        self.assertEqual(mgr.process_results(fail, "t1"), [])
        self.assertEqual(mgr.process_results(ok, "t2"), [])
        self.assertEqual(mgr.fail_counts["Flaky"], 0)
        self.assertEqual(mgr.process_results(fail, "t3"), [])

    def test_warn_breaks_fail_streak_and_recovery_waits_for_ok(self) -> None:
        mgr = alerts.AlertManager(threshold=2)
        fail = [{"name": "Slow", "status": "FAIL", "detail": "down"}]
        warn = [{"name": "Slow", "status": "WARN", "detail": "slow 200"}]
        ok = [{"name": "Slow", "status": "OK", "detail": "fast 200"}]

        mgr.process_results(fail, "t1")
        ev = mgr.process_results(fail, "t2")
        self.assertEqual(ev[0]["kind"], "ALERT")

        # WARN clears the streak but keeps the alert active until status is OK.
        self.assertEqual(mgr.process_results(warn, "t3"), [])
        self.assertEqual(mgr.fail_counts["Slow"], 0)
        self.assertIn("Slow", mgr.active_alerts)

        ev_rec = mgr.process_results(ok, "t4")
        self.assertEqual(len(ev_rec), 1)
        self.assertEqual(ev_rec[0]["kind"], "RECOVERED")
        self.assertNotIn("Slow", mgr.active_alerts)

    def test_write_and_read_alerts_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "logs" / "alerts.log"
            self.assertEqual(alerts.write_alerts([], log_path), 0)
            self.assertFalse(log_path.exists())
            self.assertEqual(alerts.read_recent_alerts(log_path), [])

            events = [
                {
                    "timestamp": "2026-12-29 10:01:00",
                    "kind": "ALERT",
                    "name": "SiteA",
                    "consecutive_failures": 2,
                    "detail": "Timeout",
                },
                {
                    "timestamp": "2026-12-29 10:02:00",
                    "kind": "RECOVERED",
                    "name": "SiteA",
                    "consecutive_failures": 2,
                    "detail": "HTTP 200",
                },
            ]
            self.assertEqual(alerts.write_alerts(events, log_path), 2)
            recent = alerts.read_recent_alerts(log_path, limit=5)
            self.assertEqual(len(recent), 2)
            self.assertIn("[RECOVERED]", recent[0])
            self.assertIn("[ALERT]", recent[1])


class TestStatusPage(unittest.TestCase):
    def test_render_status_html_contains_refresh_table_colours_and_escaping(self) -> None:
        results = [
            {"name": "DiskSpace (/)", "status": "OK", "detail": "65% free"},
            {"name": "SlowSite", "status": "WARN", "detail": "HTTP 200 (slow)"},
            {"name": "Bad<Site>", "status": "FAIL", "detail": "Error <script>alert(1)</script>"},
        ]
        html_doc = status_page.render_status_html(
            results=results,
            timestamp="2026-12-29 21:00:00",
            refresh_seconds=60,
            active_alerts={"Bad<Site>"},
            recent_alerts=["2026-12-29 21:00:00 [ALERT] Bad<Site> — failed 2 consecutive time(s)"],
            round_number=3,
        )
        self.assertIn('<meta http-equiv="refresh" content="60">', html_doc)
        self.assertIn("2026-12-29 21:00:00", html_doc)
        self.assertIn("Round #3", html_doc)
        self.assertIn("DiskSpace (/)", html_doc)
        self.assertIn("#15803d", html_doc)  # OK green
        self.assertIn("#b45309", html_doc)  # WARN amber
        self.assertIn("#b91c1c", html_doc)  # FAIL red
        self.assertIn("ALERTING", html_doc)
        self.assertIn("Bad&lt;Site&gt;", html_doc)
        self.assertNotIn("<script>alert(1)</script>", html_doc)

    def test_write_status_page_creates_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "nested" / "status.html"
            written = status_page.write_status_page(
                results=[{"name": "Check1", "status": "OK", "detail": "all good"}],
                status_path=out_path,
                timestamp="2026-12-29 21:05:00",
                refresh_seconds=30,
            )
            self.assertEqual(written, out_path)
            content = out_path.read_text(encoding="utf-8")
            self.assertIn('content="30"', content)
            self.assertIn("Check1", content)


class TestWatchMode(unittest.TestCase):
    def test_watch_runs_three_rounds_alerts_recovers_and_reloads_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cfg_path = tmp_dir / "cfg.json"
            h_path = tmp_dir / "history.json"
            u_path = tmp_dir / "uptime.csv"
            a_path = tmp_dir / "alerts.log"
            s_path = tmp_dir / "status.html"

            base_cfg = {
                "disk_path": "/",
                "folders": [tmp],
                "backup_folder": tmp,
                "history_file": str(h_path),
                "uptime_file": str(u_path),
                "alerts_file": str(a_path),
                "status_file": str(s_path),
                "alert_threshold": 2,
                "sites": ["https://flaky.test"],
            }
            cfg_path.write_text(json.dumps(base_cfg), encoding="utf-8")

            # Round 1: FAIL (no alert), Round 2: FAIL (ALERT!), Round 3: OK (RECOVERED!)
            responses = [
                requests.exceptions.Timeout("timed out"),
                requests.exceptions.Timeout("timed out"),
                _mock_response(200, "OK", "back online"),
            ]
            # Reload test: inject a new site into config after round 1
            extra_site_added = {"done": False}

            def fake_sleep(seconds: float) -> None:
                self.assertEqual(seconds, 60)
                if not extra_site_added["done"]:
                    extra_site_added["done"] = True
                    updated = dict(base_cfg)
                    updated["sites"] = ["https://flaky.test", "https://added.test"]
                    cfg_path.write_text(json.dumps(updated), encoding="utf-8")

            def fake_get(url: str, timeout: float, headers: dict[str, str]):
                if "added.test" in url:
                    return _mock_response(200, "OK", "new site")
                outcome = responses.pop(0)
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome

            buf = io.StringIO()
            with (
                patch("checks.requests.get", side_effect=fake_get),
                patch("main.time.sleep", side_effect=fake_sleep) as mock_sleep,
                contextlib.redirect_stdout(buf),
            ):
                rc = main.run_watch(
                    config_path=cfg_path,
                    initial_config=config.load_config(cfg_path),
                    interval_seconds=60,
                    use_colour=False,
                    max_rounds=3,
                    open_browser=False,
                )

            self.assertEqual(rc, 0)
            self.assertEqual(mock_sleep.call_count, 2)  # sleeps between rounds 1-2 and 2-3
            out = buf.getvalue()
            self.assertIn("Watch Round #1", out)
            self.assertIn("Watch Round #2", out)
            self.assertIn("Watch Round #3", out)
            self.assertIn("[ALERT] Website (flaky.test)", out)
            self.assertIn("[RECOVERED] Website (flaky.test)", out)
            self.assertIn("Website (added.test)", out)

            log_text = a_path.read_text(encoding="utf-8")
            self.assertIn("[ALERT]", log_text)
            self.assertIn("[RECOVERED]", log_text)

            html_text = s_path.read_text(encoding="utf-8")
            self.assertIn('<meta http-equiv="refresh" content="60">', html_text)
            self.assertIn("Website (flaky.test)", html_text)
            self.assertIn("Website (added.test)", html_text)

    def test_watch_handles_keyboard_interrupt_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cfg_path = tmp_dir / "cfg.json"
            cfg_data = {
                "disk_path": "/",
                "folders": [tmp],
                "backup_folder": tmp,
                "history_file": str(tmp_dir / "h.json"),
                "uptime_file": str(tmp_dir / "u.csv"),
                "alerts_file": str(tmp_dir / "a.log"),
                "status_file": str(tmp_dir / "s.html"),
                "sites": ["https://ok.test"],
            }
            cfg_path.write_text(json.dumps(cfg_data), encoding="utf-8")

            buf = io.StringIO()
            with (
                patch("checks.requests.get", return_value=_mock_response(200, "OK", "ok")),
                patch("main.time.sleep", side_effect=KeyboardInterrupt),
                contextlib.redirect_stdout(buf),
            ):
                rc = main.run_watch(
                    config_path=cfg_path,
                    initial_config=config.load_config(cfg_path),
                    interval_seconds=60,
                    use_colour=False,
                    open_browser=False,
                )

            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertIn("Stopping PySentinel watch mode", out)
            self.assertIn("Goodbye!", out)

    def test_watch_rejects_negative_interval(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main.run_watch(
                config_path="config.json",
                initial_config={},
                interval_seconds=-5,
                use_colour=False,
                open_browser=False,
            )
        self.assertEqual(rc, 1)
        self.assertIn("Watch error", buf.getvalue())

    def test_watch_rejects_invalid_numeric_config_without_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            bad_thresh = t / "bad_thresh.json"
            bad_thresh.write_text(json.dumps({"alert_threshold": "two"}), encoding="utf-8")
            p1 = subprocess.run(
                [sys.executable, str(ROOT_DIR / "main.py"), "watch", "--every", "1", "--rounds", "1", "--no-open", "--no-color", "--config", str(bad_thresh)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(p1.returncode, 1)
            self.assertIn("Config error", p1.stdout)
            self.assertNotIn("Traceback", p1.stderr)

            bad_interval = t / "bad_interval.json"
            bad_interval.write_text(json.dumps({"watch_interval_seconds": "sixty"}), encoding="utf-8")
            p2 = subprocess.run(
                [sys.executable, str(ROOT_DIR / "main.py"), "watch", "--no-open", "--no-color", "--config", str(bad_interval)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(p2.returncode, 1)
            self.assertIn("Config error", p2.stdout)
            self.assertNotIn("Traceback", p2.stderr)


if __name__ == "__main__":
    unittest.main()
