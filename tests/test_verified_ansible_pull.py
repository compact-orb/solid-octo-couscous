#!/usr/bin/env python3
"""Unit tests for roles/ansible_pull/files/verified-ansible-pull."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CHECK_SCRIPT_PATH = (
    REPO_ROOT / "roles" / "ansible_pull" / "files" / "ansible-pull-check.sh"
)
SCRIPT_PATH = (
    REPO_ROOT / "roles" / "ansible_pull" / "files" / "verified-ansible-pull"
)


def _generate_keypair(gnupg_dir: Path, uid: str) -> tuple[str, Path]:
    """Generate a test GPG keypair in gnupg_dir and export its public key."""
    gnupg_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    env = os.environ.copy()
    env["GNUPGHOME"] = str(gnupg_dir)
    subprocess.run(
        [
            "gpg",
            "--batch",
            "--passphrase",
            "",
            "--quick-generate-key",
            uid,
            "default",
            "default",
            "never",
        ],
        check=True,
        env=env,
        stderr=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    colons = subprocess.run(
        ["gpg", "--batch", "--list-keys", "--with-colons"],
        check=True,
        env=env,
        stderr=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout
    fpr = ""
    for line in colons.splitlines():
        if line.startswith("fpr:"):
            fpr = line.split(":")[9]
            break
    if not fpr:
        raise AssertionError("Failed to extract primary fingerprint")

    pub_file = gnupg_dir.parent / f"{gnupg_dir.name}.asc"
    pub_armored = subprocess.run(
        ["gpg", "--armor", "--batch", "--export", fpr],
        check=True,
        env=env,
        stderr=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout
    pub_file.write_text(pub_armored, encoding="utf-8")
    return fpr, pub_file


def _kill_gpg(gnupg_dir: Path) -> None:
    subprocess.run(
        ["gpgconf", "--homedir", str(gnupg_dir), "--kill", "all"],
        check=False,
        stderr=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )


def _create_git_repo(
    repo_dir: Path,
    sign_key: tuple[str, Path] | None = None,
) -> str:
    """Create a local git repo with an unsigned or GPG-signed HEAD commit."""
    repo_dir.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "GIT_AUTHOR_EMAIL": "author@example.test",
        "GIT_AUTHOR_NAME": "Test Author",
        "GIT_COMMITTER_EMAIL": "author@example.test",
        "GIT_COMMITTER_NAME": "Test Author",
    }
    if sign_key is not None:
        env["GNUPGHOME"] = str(sign_key[1])
    else:
        env.pop("GNUPGHOME", None)

    subprocess.run(
        ["git", "-C", str(repo_dir), "init", "--quiet"],
        check=True,
        env=env,
    )
    (repo_dir / "local.yml").write_text(
        "---\n- hosts: localhost\n  tasks: []\n",
        encoding="utf-8",
    )
    subprocess.run(
        ["git", "-C", str(repo_dir), "add", "local.yml"],
        check=True,
        env=env,
    )
    commit_cmd = [
        "git",
        "-C",
        str(repo_dir),
        "commit",
        "--message",
        "test commit",
        "--quiet",
    ]
    if sign_key is not None:
        commit_cmd.append(f"--gpg-sign={sign_key[0]}")
    else:
        commit_cmd.append("--no-gpg-sign")
    subprocess.run(commit_cmd, check=True, env=env)
    return subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
        capture_output=True,
        check=True,
        env=env,
        text=True,
    ).stdout.strip()


class TestVerifiedAnsiblePull(unittest.TestCase):
    """Tests for verified-ansible-pull commit verification and idempotency."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._cls_tmp = Path(tempfile.mkdtemp(prefix="vap-cls-"))
        cls.trusted_home = cls._cls_tmp / "trusted"
        cls.untrusted_home = cls._cls_tmp / "untrusted"
        cls.trusted_fpr, cls.trusted_pub = _generate_keypair(
            cls.trusted_home, "Trusted Signer <trusted@example.test>"
        )
        cls.untrusted_fpr, cls.untrusted_pub = _generate_keypair(
            cls.untrusted_home, "Untrusted Signer <untrusted@example.test>"
        )

    @classmethod
    def tearDownClass(cls) -> None:
        for gnupg_dir in (cls.trusted_home, cls.untrusted_home):
            _kill_gpg(gnupg_dir)
        shutil.rmtree(cls._cls_tmp, ignore_errors=True)

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="vap-test-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_pull(
        self,
        *args: str,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["TMPDIR"] = str(self.tmp)
        env.pop("GNUPGHOME", None)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [str(SCRIPT_PATH), *args],
            capture_output=True,
            check=False,
            env=env,
            text=True,
        )

    def _write_mock_ansible(self, log_file: Path) -> Path:
        mock = self.tmp / "mock-ansible-playbook"
        mock.write_text(
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            f'printf "%s\\n" "$*" >> "{log_file}"\n',
            encoding="utf-8",
        )
        mock.chmod(0o755)
        return mock

    def test_help_with_extra_arguments_exits_two(self) -> None:
        cases = (
            (("--help", "--extra"), "Unexpected argument: --extra"),
            (("-h", "extra"), "Unexpected argument: extra"),
            (
                ("--directory=/tmp/repo", "--help"),
                "Unexpected argument: --help",
            ),
        )
        for args, expected_err in cases:
            with self.subTest(args=args):
                res = self._run_pull(*args)
                self.assertEqual(res.returncode, 2)
                self.assertEqual(res.stdout, "")
                self.assertIn(expected_err, res.stderr)
                self.assertIn("Usage: verified-ansible-pull", res.stderr)

    def test_unknown_argument_exits_two(self) -> None:
        res = self._run_pull("--bogus=1")
        self.assertEqual(res.returncode, 2)
        self.assertEqual(res.stdout, "")
        self.assertIn("Unknown argument: --bogus=1", res.stderr)
        self.assertIn("Usage: verified-ansible-pull", res.stderr)

    def test_rejects_unsigned_commit(self) -> None:
        remote_dir = self.tmp / "unsigned-remote"
        _create_git_repo(remote_dir, sign_key=None)
        work_dir = self.tmp / "work"
        log_file = self.tmp / "ansible.log"
        mock_ansible = self._write_mock_ansible(log_file)

        res = self._run_pull(
            f"--ansible-playbook={mock_ansible}",
            f"--directory={work_dir}",
            f"--key-file={self.trusted_pub}",
            f"--url=file://{remote_dir}",
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertFalse(log_file.exists())
        self.assertEqual(list(self.tmp.glob("verified-ansible-pull-gpg.*")), [])

    def test_rejects_untrusted_signed_commit(self) -> None:
        remote_dir = self.tmp / "untrusted-remote"
        _create_git_repo(
            remote_dir, sign_key=(self.untrusted_fpr, self.untrusted_home)
        )
        work_dir = self.tmp / "work"
        log_file = self.tmp / "ansible.log"
        mock_ansible = self._write_mock_ansible(log_file)

        res = self._run_pull(
            f"--ansible-playbook={mock_ansible}",
            f"--directory={work_dir}",
            f"--key-file={self.trusted_pub}",
            f"--url=file://{remote_dir}",
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertFalse(log_file.exists())
        self.assertEqual(list(self.tmp.glob("verified-ansible-pull-gpg.*")), [])

    def test_accepts_trusted_signed_commit_and_skips_repeat_run(self) -> None:
        remote_dir = self.tmp / "signed-remote"
        expected_commit = _create_git_repo(
            remote_dir, sign_key=(self.trusted_fpr, self.trusted_home)
        )
        work_dir = self.tmp / "work"
        log_file = self.tmp / "ansible.log"
        mock_ansible = self._write_mock_ansible(log_file)

        args = (
            f"--ansible-playbook={mock_ansible}",
            f"--directory={work_dir}",
            f"--key-file={self.trusted_pub}",
            f"--url=file://{remote_dir}",
        )
        first = self._run_pull(*args)
        self.assertEqual(first.returncode, 0, msg=first.stderr)
        self.assertTrue(log_file.exists())
        runs = log_file.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(runs), 1)
        self.assertIn("-- local.yml", runs[0])
        self.assertEqual(list(self.tmp.glob("verified-ansible-pull-gpg.*")), [])

        stamp = (work_dir / ".git" / "verified-ansible-pull-applied").read_text(
            encoding="utf-8"
        ).strip()
        self.assertEqual(stamp, expected_commit)

        second = self._run_pull(*args)
        self.assertEqual(second.returncode, 0, msg=second.stderr)
        self.assertIn("skipping run", second.stdout)
        self.assertEqual(
            len(log_file.read_text(encoding="utf-8").splitlines()), 1
        )

    def test_rollback_timestamp_exits_one(self) -> None:
        remote_dir = self.tmp / "rollback-remote"
        _create_git_repo(
            remote_dir, sign_key=(self.trusted_fpr, self.trusted_home)
        )
        work_dir = self.tmp / "rollback-work"
        log_file = self.tmp / "ansible.log"
        mock_ansible = self._write_mock_ansible(log_file)

        args = (
            f"--ansible-playbook={mock_ansible}",
            f"--directory={work_dir}",
            f"--key-file={self.trusted_pub}",
            f"--url=file://{remote_dir}",
        )
        first = self._run_pull(*args)
        self.assertEqual(first.returncode, 0, msg=first.stderr)

        ts_stamp = work_dir / ".git" / "verified-ansible-pull-applied-ts"
        ts_stamp.write_text("9999999999\n", encoding="utf-8")

        second = self._run_pull(*args)
        self.assertEqual(second.returncode, 1)
        self.assertIn("Refusing signature timestamp rollback", second.stderr)

    def test_non_fast_forward_update_exits_one(self) -> None:
        remote_dir = self.tmp / "nff-remote"
        _create_git_repo(
            remote_dir, sign_key=(self.trusted_fpr, self.trusted_home)
        )
        work_dir = self.tmp / "nff-work"
        log_file = self.tmp / "ansible.log"
        mock_ansible = self._write_mock_ansible(log_file)

        args = (
            f"--ansible-playbook={mock_ansible}",
            f"--directory={work_dir}",
            f"--key-file={self.trusted_pub}",
            f"--url=file://{remote_dir}",
        )
        first = self._run_pull(*args)
        self.assertEqual(first.returncode, 0, msg=first.stderr)

        shutil.rmtree(remote_dir)
        _create_git_repo(
            remote_dir, sign_key=(self.trusted_fpr, self.trusted_home)
        )
        (remote_dir / "diverged.txt").write_text("diverged\n", encoding="utf-8")
        git_env = {
            **os.environ,
            "GIT_AUTHOR_EMAIL": "author@example.test",
            "GIT_AUTHOR_NAME": "Test Author",
            "GIT_COMMITTER_EMAIL": "author@example.test",
            "GIT_COMMITTER_NAME": "Test Author",
            "GNUPGHOME": str(self.trusted_home),
        }
        subprocess.run(
            ["git", "-C", str(remote_dir), "add", "diverged.txt"],
            check=True,
            env=git_env,
        )
        subprocess.run(
            [
                "git",
                "-C",
                str(remote_dir),
                "commit",
                "--amend",
                f"--gpg-sign={self.trusted_fpr}",
                "--message",
                "diverged history",
                "--quiet",
            ],
            check=True,
            env=git_env,
        )

        second = self._run_pull(*args)
        self.assertEqual(second.returncode, 1)
        self.assertIn("Refusing non-fast-forward update", second.stderr)

    def test_applied_stamp_contract_with_ansible_pull_check(self) -> None:
        remote_dir = self.tmp / "integration-remote"
        _create_git_repo(
            remote_dir, sign_key=(self.trusted_fpr, self.trusted_home)
        )
        work_dir = self.tmp / "integration-work"
        log_file = self.tmp / "ansible.log"
        mock_ansible = self._write_mock_ansible(log_file)

        pull_res = self._run_pull(
            f"--ansible-playbook={mock_ansible}",
            f"--directory={work_dir}",
            f"--key-file={self.trusted_pub}",
            f"--url=file://{remote_dir}",
        )
        self.assertEqual(pull_res.returncode, 0, msg=pull_res.stderr)
        self.assertEqual(
            len(log_file.read_text(encoding="utf-8").splitlines()), 1
        )

        check_cmd = [
            str(CHECK_SCRIPT_PATH),
            f"--directory={work_dir}",
            f"--url=file://{remote_dir}",
        ]
        skip_res = subprocess.run(
            check_cmd, capture_output=True, check=False, text=True
        )
        self.assertEqual(skip_res.returncode, 1, msg=skip_res.stderr)

        (remote_dir / "local.yml").write_text(
            "---\n- hosts: localhost\n  tasks: []\n# update\n",
            encoding="utf-8",
        )
        git_env = {
            **os.environ,
            "GIT_AUTHOR_EMAIL": "author@example.test",
            "GIT_AUTHOR_NAME": "Test Author",
            "GIT_COMMITTER_EMAIL": "author@example.test",
            "GIT_COMMITTER_NAME": "Test Author",
            "GNUPGHOME": str(self.trusted_home),
        }
        subprocess.run(
            ["git", "-C", str(remote_dir), "add", "local.yml"],
            check=True,
            env=git_env,
        )
        subprocess.run(
            [
                "git",
                "-C",
                str(remote_dir),
                "commit",
                f"--gpg-sign={self.trusted_fpr}",
                "--message",
                "second signed commit",
                "--quiet",
            ],
            check=True,
            env=git_env,
        )

        proceed_res = subprocess.run(
            check_cmd, capture_output=True, check=False, text=True
        )
        self.assertEqual(proceed_res.returncode, 0, msg=proceed_res.stderr)

    def test_unshallow_fetch_on_shallow_clone(self) -> None:
        remote_dir = self.tmp / "shallow-remote"
        _create_git_repo(
            remote_dir, sign_key=(self.trusted_fpr, self.trusted_home)
        )
        git_env = {
            **os.environ,
            "GIT_AUTHOR_EMAIL": "author@example.test",
            "GIT_AUTHOR_NAME": "Test Author",
            "GIT_COMMITTER_EMAIL": "author@example.test",
            "GIT_COMMITTER_NAME": "Test Author",
            "GNUPGHOME": str(self.trusted_home),
        }
        (remote_dir / "second.txt").write_text("second\n", encoding="utf-8")
        subprocess.run(
            ["git", "-C", str(remote_dir), "add", "second.txt"],
            check=True,
            env=git_env,
        )
        subprocess.run(
            [
                "git",
                "-C",
                str(remote_dir),
                "commit",
                f"--gpg-sign={self.trusted_fpr}",
                "--message",
                "second signed commit",
                "--quiet",
            ],
            check=True,
            env=git_env,
        )

        work_dir = self.tmp / "shallow-work"
        subprocess.run(
            [
                "git",
                "clone",
                "--depth=1",
                "--no-local",
                "--quiet",
                f"file://{remote_dir}",
                str(work_dir),
            ],
            check=True,
        )
        shallow_marker = work_dir / ".git" / "shallow"
        self.assertTrue(shallow_marker.exists())

        log_file = self.tmp / "ansible.log"
        mock_ansible = self._write_mock_ansible(log_file)
        res = self._run_pull(
            f"--ansible-playbook={mock_ansible}",
            f"--directory={work_dir}",
            f"--key-file={self.trusted_pub}",
            f"--url=file://{remote_dir}",
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertFalse(shallow_marker.exists())
        count = subprocess.run(
            ["git", "-C", str(work_dir), "rev-list", "--count", "HEAD"],
            capture_output=True,
            check=True,
            text=True,
        ).stdout.strip()
        self.assertEqual(count, "2")

    def test_invalid_ts_stamp_file_exits_one(self) -> None:
        remote_dir = self.tmp / "bad-ts-remote"
        _create_git_repo(
            remote_dir, sign_key=(self.trusted_fpr, self.trusted_home)
        )
        work_dir = self.tmp / "bad-ts-work"
        log_file = self.tmp / "ansible.log"
        mock_ansible = self._write_mock_ansible(log_file)

        args = (
            f"--ansible-playbook={mock_ansible}",
            f"--directory={work_dir}",
            f"--key-file={self.trusted_pub}",
            f"--url=file://{remote_dir}",
        )
        first = self._run_pull(*args)
        self.assertEqual(first.returncode, 0, msg=first.stderr)

        ts_stamp = work_dir / ".git" / "verified-ansible-pull-applied-ts"
        ts_stamp.write_text("corrupted-ts\n", encoding="utf-8")

        second = self._run_pull(*args)
        self.assertEqual(second.returncode, 1)
        self.assertIn("Invalid applied signature timestamp", second.stderr)
        self.assertEqual(
            len(log_file.read_text(encoding="utf-8").splitlines()), 1
        )

    def test_timestamp_stamp_backfill_on_unchanged_commit(self) -> None:
        remote_dir = self.tmp / "backfill-remote"
        _create_git_repo(
            remote_dir, sign_key=(self.trusted_fpr, self.trusted_home)
        )
        work_dir = self.tmp / "backfill-work"
        log_file = self.tmp / "ansible.log"
        mock_ansible = self._write_mock_ansible(log_file)

        args = (
            f"--ansible-playbook={mock_ansible}",
            f"--directory={work_dir}",
            f"--key-file={self.trusted_pub}",
            f"--url=file://{remote_dir}",
        )
        first = self._run_pull(*args)
        self.assertEqual(first.returncode, 0, msg=first.stderr)

        ts_stamp = work_dir / ".git" / "verified-ansible-pull-applied-ts"
        ts_stamp.unlink()
        self.assertFalse(ts_stamp.exists())

        second = self._run_pull(*args)
        self.assertEqual(second.returncode, 0, msg=second.stderr)
        self.assertIn("skipping run", second.stdout)
        self.assertTrue(ts_stamp.exists())
        self.assertRegex(
            ts_stamp.read_text(encoding="utf-8").strip(), r"^[0-9]+$"
        )
        self.assertEqual(
            len(log_file.read_text(encoding="utf-8").splitlines()), 1
        )

    def test_validate_inputs_rejects_invalid_args_before_git_or_gpg(
        self,
    ) -> None:
        log_file = self.tmp / "ansible.log"
        mock_ansible = self._write_mock_ansible(log_file)

        cases = [
            ("empty_dir", ["--directory="], 2),
            ("hyphen_dir", ["--directory=-bad"], 2),
            ("empty_url", ["--url="], 2),
            ("hyphen_url", ["--url=-bad"], 2),
            ("empty_ref", ["--ref="], 2),
            ("hyphen_ref", ["--ref=-bad"], 2),
            ("empty_playbook", ["--playbook="], 2),
            ("hyphen_playbook", ["--playbook=-bad"], 2),
            ("abs_playbook", ["--playbook=/etc/local.yml"], 2),
            ("parent_playbook", ["--playbook=../local.yml"], 2),
            ("empty_gh_key", ["--github-key-file="], 2),
            ("hyphen_gh_key", ["--github-key-file=-bad"], 2),
            ("empty_key_file", ["--key-file="], 2),
            ("hyphen_key_file", ["--key-file=-bad"], 2),
            ("missing_key_file", [f"--key-file={self.tmp}/missing.asc"], 1),
        ]
        for label, extra_args, expected_rc in cases:
            with self.subTest(case=label):
                work_dir = self.tmp / f"work-{label}"
                res = self._run_pull(
                    f"--ansible-playbook={mock_ansible}",
                    f"--directory={work_dir}",
                    f"--key-file={self.trusted_pub}",
                    "--url=file:///nonexistent-remote",
                    *extra_args,
                )
                self.assertEqual(res.returncode, expected_rc, msg=res.stderr)
                self.assertFalse(work_dir.exists())

    def test_playbook_failure_leaves_stamps_unchanged(self) -> None:
        remote_dir = self.tmp / "fail-pb-remote"
        first_commit = _create_git_repo(
            remote_dir, sign_key=(self.trusted_fpr, self.trusted_home)
        )
        work_dir = self.tmp / "fail-pb-work"
        fail_flag = self.tmp / "should-fail"
        log_file = self.tmp / "ansible.log"
        mock_ansible = self.tmp / "toggle-ansible"
        mock_ansible.write_text(
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            f'printf "%s\\n" "$*" >> "{log_file}"\n'
            f'if [[ -f "{fail_flag}" ]]; then exit 1; fi\n',
            encoding="utf-8",
        )
        mock_ansible.chmod(0o755)

        args = (
            f"--ansible-playbook={mock_ansible}",
            f"--directory={work_dir}",
            f"--key-file={self.trusted_pub}",
            f"--url=file://{remote_dir}",
        )

        # Initial run fails: neither stamp file should be written.
        fail_flag.write_text("1\n", encoding="utf-8")
        initial_fail = self._run_pull(*args)
        self.assertEqual(initial_fail.returncode, 1)
        stamp_file = work_dir / ".git" / "verified-ansible-pull-applied"
        ts_stamp_file = work_dir / ".git" / "verified-ansible-pull-applied-ts"
        self.assertFalse(stamp_file.exists())
        self.assertFalse(ts_stamp_file.exists())

        # Successful run records both stamps for first_commit.
        fail_flag.unlink()
        ok_run = self._run_pull(*args)
        self.assertEqual(ok_run.returncode, 0, msg=ok_run.stderr)
        initial_stamp = stamp_file.read_text(encoding="utf-8").strip()
        initial_ts = ts_stamp_file.read_text(encoding="utf-8").strip()
        self.assertEqual(initial_stamp, first_commit)
        self.assertRegex(initial_ts, r"^[0-9]+$")

        # New signed commit where playbook fails leaves both stamps unchanged.
        git_env = {
            **os.environ,
            "GIT_AUTHOR_EMAIL": "author@example.test",
            "GIT_AUTHOR_NAME": "Test Author",
            "GIT_COMMITTER_EMAIL": "author@example.test",
            "GIT_COMMITTER_NAME": "Test Author",
            "GNUPGHOME": str(self.trusted_home),
        }
        (remote_dir / "update.txt").write_text("update\n", encoding="utf-8")
        subprocess.run(
            ["git", "-C", str(remote_dir), "add", "update.txt"],
            check=True,
            env=git_env,
        )
        subprocess.run(
            [
                "git",
                "-C",
                str(remote_dir),
                "commit",
                f"--gpg-sign={self.trusted_fpr}",
                "--message",
                "second commit",
                "--quiet",
            ],
            check=True,
            env=git_env,
        )

        fail_flag.write_text("1\n", encoding="utf-8")
        update_fail = self._run_pull(*args)
        self.assertEqual(update_fail.returncode, 1)
        self.assertEqual(
            stamp_file.read_text(encoding="utf-8").strip(), initial_stamp
        )
        self.assertEqual(
            ts_stamp_file.read_text(encoding="utf-8").strip(), initial_ts
        )


if __name__ == "__main__":
    unittest.main()
