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

EXTRA_SHARED_FILES = (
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


def _discover_shared_files(repo_root: Path = REPO_ROOT) -> tuple[str, ...]:
    bunny_root = repo_root / "roles" / "bunny_cdn"
    bunny_files = [
        path.relative_to(repo_root).as_posix()
        for path in bunny_root.rglob("*")
        if path.is_file()
    ]
    return tuple(sorted([*bunny_files, *EXTRA_SHARED_FILES]))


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
    for rel in _discover_shared_files():
        src = REPO_ROOT / rel
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    _run_git(target, "add", ".")
    _run_git(target, "commit", "-m", "Initial mirror")


class TestSyncProbableDoodle(unittest.TestCase):
    """Tests for sync-probable-doodle.sh check, list, and sync workflows."""

    def _run_script(
        self,
        *args: str,
        cwd: Path | None = None,
        script_path: Path = SCRIPT_PATH,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(script_path), *args],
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
            self.assertIn("--list", result.stdout)
            self.assertIn("--github-annotations=warning|error", result.stdout)
            self.assertEqual(result.stderr, "")

    def test_list_prints_dynamically_discovered_files(self) -> None:
        expected = list(_discover_shared_files())
        result = self._run_script("--list")
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout.splitlines(), expected)
        self.assertIn("roles/nginx/handlers/main.yml", expected)
        self.assertIn("roles/nginx/templates/vhost.conf", expected)
        self.assertTrue(
            any(path.startswith("roles/bunny_cdn/") for path in expected)
        )

    def test_dynamic_discovery_picks_up_new_bunny_cdn_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            synthetic_repo = Path(tmp) / "solid-octo-couscous"
            synthetic_repo.mkdir()
            synthetic_script = synthetic_repo / "sync-probable-doodle.sh"
            shutil.copy2(SCRIPT_PATH, synthetic_script)
            shutil.copytree(
                REPO_ROOT / "roles" / "bunny_cdn",
                synthetic_repo / "roles" / "bunny_cdn",
            )
            for rel in EXTRA_SHARED_FILES:
                dst = synthetic_repo / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(REPO_ROOT / rel, dst)

            new_rel = "roles/bunny_cdn/files/new-dynamic-file.conf"
            (synthetic_repo / new_rel).write_text(
                "# dynamically discovered\n", encoding="utf-8"
            )

            expected = list(_discover_shared_files(synthetic_repo))
            self.assertIn(new_rel, expected)

            result = self._run_script(
                "--list", cwd=synthetic_repo, script_path=synthetic_script
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            self.assertEqual(result.stdout.splitlines(), expected)

    def test_invalid_arguments_exit_two(self) -> None:
        bad_invocations = (
            ("--unknown",),
            ("--check", "--sync"),
            ("--check", "--list"),
            ("--sync", "--list"),
            ("--list", "--sync"),
            ("--list", "--force"),
            ("--list", "--target", "/tmp"),
            ("--list", "--github-annotations=warning"),
            ("--list", "--help"),
            ("--help", "--list"),
            ("--force",),
            ("--check", "--force"),
            ("--target",),
            ("--target=",),
            ("--target", "/tmp", "--help"),
            ("--github-annotations",),
            ("--github-annotations=",),
            ("--github-annotations=info",),
            ("--github-annotations", "notice"),
            ("--sync", "--github-annotations=warning"),
            ("--sync", "--github-annotations=error"),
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
        expected_count = len(_discover_shared_files())
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "probable-doodle"
            _init_target_repo(target)

            result = self._run_script("--target", str(target))
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            self.assertIn(
                f"All {expected_count} shared files match", result.stdout
            )

    def test_check_mode_reports_all_five_drifted_files(self) -> None:
        expected_count = len(_discover_shared_files())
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
            self.assertIn(
                f"Found {len(DRIFTED_SAMPLE)} drifted file(s) out of {expected_count}",
                result.stderr,
            )
            for rel in DRIFTED_SAMPLE:
                self.assertIn(rel, result.stderr)
                self.assertIn(f"--- solid-octo-couscous/{rel}", result.stdout)
                self.assertIn(f"+++ probable-doodle/{rel}", result.stdout)

    def test_check_mode_github_annotations_warning_and_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "probable-doodle"
            _init_target_repo(target)

            # Identical target should emit no annotations.
            clean = self._run_script(
                "--check",
                "--github-annotations=warning",
                "--target",
                str(target),
            )
            self.assertEqual(clean.returncode, 0, msg=clean.stderr)
            self.assertNotIn("::warning", clean.stdout)
            self.assertNotIn("::error", clean.stdout)

            drifted_rel = "roles/nginx/templates/vhost.conf"
            missing_rel = "roles/bunny_cdn/handlers/main.yml"
            extra_rel = "roles/bunny_cdn/files/unexpected.conf"
            (target / drifted_rel).write_text("# drifted\n", encoding="utf-8")
            (target / missing_rel).unlink()
            (target / extra_rel).write_text("# extra\n", encoding="utf-8")

            for level in ("warning", "error"):
                with self.subTest(level=level):
                    result = self._run_script(
                        "--check",
                        f"--github-annotations={level}",
                        "--target",
                        str(target),
                    )
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(
                        f"::{level} file={drifted_rel}::", result.stdout
                    )
                    self.assertIn(
                        f"::{level} file={missing_rel}::", result.stdout
                    )
                    self.assertIn(
                        f"::{level} file={extra_rel}::", result.stdout
                    )

    def test_check_mode_flags_extra_unexpected_bunny_cdn_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "probable-doodle"
            _init_target_repo(target)

            extra_files = (
                "roles/bunny_cdn/files/extra-one.conf",
                "roles/bunny_cdn/templates/extra-two.j2",
            )
            for rel in extra_files:
                extra_path = target / rel
                extra_path.parent.mkdir(parents=True, exist_ok=True)
                extra_path.write_text("# unexpected\n", encoding="utf-8")

            result = self._run_script("--check", "--target", str(target))
            self.assertEqual(result.returncode, 1)
            self.assertIn(
                f"Found {len(extra_files)} unexpected extra file(s)",
                result.stderr,
            )
            for rel in extra_files:
                self.assertIn(f"EXTRA in target: {rel}", result.stdout)
                self.assertIn(rel, result.stderr)

    def test_check_mode_handles_missing_target_bunny_cdn_directory(self) -> None:
        expected_files = _discover_shared_files()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "empty-probable-doodle"
            target.mkdir()
            (target / "README.md").write_text("# empty\n", encoding="utf-8")

            result = self._run_script("--check", "--target", str(target))
            self.assertEqual(result.returncode, 1)
            self.assertNotIn("find:", result.stderr)
            self.assertIn(
                f"Found {len(expected_files)} drifted file(s) out of {len(expected_files)}",
                result.stderr,
            )
            for rel in expected_files:
                self.assertIn(f"MISSING in target: {rel}", result.stdout)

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

    def test_sync_copies_all_shared_files_and_preserves_exec_mode(self) -> None:
        expected_files = _discover_shared_files()
        expected_count = len(expected_files)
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
            self.assertIn(
                f"Found {expected_count} drifted file(s) out of {expected_count}",
                check_before.stderr,
            )

            sync_res = self._run_script("--sync", "--target", str(target))
            self.assertEqual(sync_res.returncode, 0, msg=sync_res.stderr)
            self.assertIn(f"Synced {expected_count} file(s)", sync_res.stdout)

            for rel in expected_files:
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
