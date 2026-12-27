"""Comprehensive automated test suite for PySentinel (Weeks 1–3).

Runs entirely offline using ``unittest`` and ``unittest.mock`` so no real
internet requests are made. Compatible with both ``python3 -m unittest`` and
``pytest``.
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

import checks
import config
import main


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
        rel_cfg = {"history_file": "h.json", "uptime_file": "u.csv"}
        self.assertEqual(config.resolve_history_path(rel_cfg), config.BASE_DIR / "h.json")
        self.assertEqual(config.resolve_uptime_path(rel_cfg), config.BASE_DIR / "u.csv")

        abs_h = Path("/tmp/custom_h.json")
        abs_u = Path("/tmp/custom_u.csv")
        abs_cfg = {"history_file": str(abs_h), "uptime_file": str(abs_u)}
        self.assertEqual(config.resolve_history_path(abs_cfg), abs_h)
        self.assertEqual(config.resolve_uptime_path(abs_cfg), abs_u)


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
            cfg_path.write_text(
                json.dumps(
                    {
                        "disk_path": "/",
                        "folders": [tmp],
                        "backup_folder": tmp,
                        "history_file": str(h_path),
                        "uptime_file": str(u_path),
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
            self.assertTrue(h_path.exists())
            self.assertTrue(u_path.exists())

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


if __name__ == "__main__":
    unittest.main()
