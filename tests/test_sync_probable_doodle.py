#!/usr/bin/env python3
"""Offline regression tests for sync-probable-doodle.sh."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "sync-probable-doodle.sh"

SHARED_FILES = (
    "roles/bunny_cdn/files/bunny_ips.conf",
    "roles/bunny_cdn/files/update-bunny-ips.service",
    "roles/bunny_cdn/files/update-bunny-ips.sh",
    "roles/bunny_cdn/files/update-bunny-ips.timer",
    "roles/bunny_cdn/handlers/main.yml",
    "roles/bunny_cdn/tasks/main.yml",
    "roles/nginx/handlers/main.yml",
    "roles/nginx/templates/vhost.conf",
)

DRIFTED_SAMPLE = (
    "roles/bunny_cdn/files/update-bunny-ips.service",
    "roles/bunny_cdn/files/update-bunny-ips.sh",
    "roles/bunny_cdn/files/update-bunny-ips.timer",
    "roles/bunny_cdn/tasks/main.yml",
    "roles/nginx/templates/vhost.conf",
)


def _run_git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )


def _init_target_repo(target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    _run_git(target, "init", "--initial-branch=main")
    _run_git(target, "config", "user.name", "Test User")
    _run_git(target, "config", "user.email", "test@example.com")
    for rel in SHARED_FILES:
        src = REPO_ROOT / rel
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    _run_git(target, "add", ".")
    _run_git(target, "commit", "-m", "Initial mirror")


class TestSyncProbableDoodle(unittest.TestCase):
    """Tests for sync-probable-doodle.sh check and sync workflows."""

    def _run_script(
        self, *args: str, cwd: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(SCRIPT_PATH), *args],
            cwd=str(cwd or REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )

    def test_help_flags_exit_zero_with_usage(self) -> None:
        for flag in ("-h", "--help"):
            result = self._run_script(flag)
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            self.assertIn("Usage: sync-probable-doodle.sh", result.stdout)
            self.assertEqual(result.stderr, "")

    def test_invalid_arguments_exit_two(self) -> None:
        bad_invocations = (
            ("--unknown",),
            ("--check", "--sync"),
            ("--force",),
            ("--check", "--force"),
            ("--target",),
            ("--target=",),
            ("--help", "--sync"),
            ("-h", "--check"),
            ("--sync", "--help"),
            ("--force", "-h"),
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
                self.assertIn("Usage: sync-probable-doodle.sh", result.stderr)
                self.assertLess(
                    result.stderr.index("ERROR:"),
                    result.stderr.index("Usage: sync-probable-doodle.sh"),
                )

    def test_missing_target_directory_exits_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does-not-exist"
            result = self._run_script("--target", str(missing))
            self.assertEqual(result.returncode, 1)
            self.assertIn("Target directory does not exist", result.stderr)

    def test_check_mode_passes_when_identical(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "probable-doodle"
            _init_target_repo(target)

            result = self._run_script("--target", str(target))
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            self.assertIn("All 8 shared files match", result.stdout)

    def test_check_mode_reports_all_five_drifted_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "probable-doodle"
            _init_target_repo(target)
            for rel in DRIFTED_SAMPLE:
                path = target / rel
                path.write_text("# drifted content\n", encoding="utf-8")
            _run_git(target, "add", ".")
            _run_git(target, "commit", "-m", "Simulate drift")

            result = self._run_script("--check", f"--target={target}")
            self.assertEqual(result.returncode, 1)
            self.assertIn("Found 5 drifted file(s) out of 8", result.stderr)
            for rel in DRIFTED_SAMPLE:
                self.assertIn(rel, result.stderr)
                self.assertIn(f"--- solid-octo-couscous/{rel}", result.stdout)
                self.assertIn(f"+++ probable-doodle/{rel}", result.stdout)

    def test_sync_refuses_dirty_git_tree_without_force(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "probable-doodle"
            _init_target_repo(target)

            drifted_file = target / "roles/nginx/templates/vhost.conf"
            sentinel = "# uncommitted local edit\n"
            drifted_file.write_text(sentinel, encoding="utf-8")

            result = self._run_script("--sync", "--target", str(target))
            self.assertEqual(result.returncode, 1)
            self.assertIn("working tree is dirty", result.stderr)
            self.assertEqual(drifted_file.read_text(encoding="utf-8"), sentinel)

            # Untracked file also counts as dirty.
            _run_git(target, "checkout", "--", ".")
            (target / "untracked.txt").write_text("temp\n", encoding="utf-8")
            result_untracked = self._run_script(
                "--sync", "--target", str(target)
            )
            self.assertEqual(result_untracked.returncode, 1)
            self.assertIn("working tree is dirty", result_untracked.stderr)

    def test_sync_with_force_overwrites_dirty_git_tree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "probable-doodle"
            _init_target_repo(target)

            drifted_file = target / "roles/nginx/templates/vhost.conf"
            drifted_file.write_text("# dirty edit\n", encoding="utf-8")

            result = self._run_script(
                "--sync", "--force", "--target", str(target)
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            self.assertIn("Synced 1 file(s)", result.stdout)

            check = self._run_script("--check", "--target", str(target))
            self.assertEqual(check.returncode, 0, msg=check.stderr)

    def test_sync_copies_all_eight_files_and_preserves_exec_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "probable-doodle"
            target.mkdir()
            _run_git(target, "init", "--initial-branch=main")
            _run_git(target, "config", "user.name", "Test User")
            _run_git(target, "config", "user.email", "test@example.com")
            (target / "README.md").write_text("# empty\n", encoding="utf-8")
            _run_git(target, "add", "README.md")
            _run_git(target, "commit", "-m", "Empty repo")

            check_before = self._run_script("--target", str(target))
            self.assertEqual(check_before.returncode, 1)
            self.assertIn("Found 8 drifted file(s) out of 8", check_before.stderr)

            sync_res = self._run_script("--sync", "--target", str(target))
            self.assertEqual(sync_res.returncode, 0, msg=sync_res.stderr)
            self.assertIn("Synced 8 file(s)", sync_res.stdout)

            for rel in SHARED_FILES:
                self.assertEqual(
                    (REPO_ROOT / rel).read_bytes(),
                    (target / rel).read_bytes(),
                    msg=f"File content mismatch after sync: {rel}",
                )

            updater_mode = stat.S_IMODE(
                os.stat(target / "roles/bunny_cdn/files/update-bunny-ips.sh").st_mode
            )
            self.assertTrue(
                updater_mode & stat.S_IXUSR,
                msg="Expected update-bunny-ips.sh to retain executable bit",
            )

            check_after = self._run_script("--target", str(target))
            self.assertEqual(check_after.returncode, 0, msg=check_after.stderr)

            # Second sync is a clean no-op when already identical.
            sync_again = self._run_script(
                "--sync", "--force", "--target", str(target)
            )
            self.assertEqual(sync_again.returncode, 0, msg=sync_again.stderr)
            self.assertIn("already identical", sync_again.stdout)


if __name__ == "__main__":
    unittest.main()
