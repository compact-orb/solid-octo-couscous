#!/usr/bin/env python3
"""Offline CLI argument tests for lint.sh."""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "lint.sh"


class TestLintCli(unittest.TestCase):
    """Tests for lint.sh help output and invalid argument handling."""

    def _run_script(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(SCRIPT_PATH), *args],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )

    def test_help_flags_exit_zero_with_usage(self) -> None:
        for flag in ("-h", "--help"):
            with self.subTest(flag=flag):
                result = self._run_script(flag)
                self.assertEqual(result.returncode, 0, msg=result.stderr)
                self.assertIn("Usage: lint.sh", result.stdout)
                self.assertEqual(result.stderr, "")

    def test_invalid_arguments_exit_two_with_error_and_usage(self) -> None:
        bad_invocations = (
            ("--unknown",),
            ("extra",),
            ("",),
            ("-h", "--lint-only"),
            ("--help", "--tests-only"),
            ("--help", "extra"),
            ("--lint-only", "--tests-only"),
            ("--tests-only", "--lint-only"),
            ("--lint-only", "--lint-only"),
            ("--lint-only", "-h"),
            ("--tests-only", "--help"),
            ("--lint-only", "extra"),
        )
        for args in bad_invocations:
            with self.subTest(args=args):
                result = self._run_script(*args)
                self.assertEqual(
                    result.returncode,
                    2,
                    msg=f"Expected exit 2 for {args}, got {result.returncode}",
                )
                self.assertEqual(result.stdout, "")
                self.assertIn("ERROR:", result.stderr)
                self.assertIn("Usage: lint.sh", result.stderr)
                self.assertLess(
                    result.stderr.index("ERROR:"),
                    result.stderr.index("Usage: lint.sh"),
                )


if __name__ == "__main__":
    unittest.main()
