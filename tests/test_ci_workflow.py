#!/usr/bin/env python3
"""Regression tests for .github/workflows/ci.yml."""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
CI_WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "ci.yml"
CLONE_HELPER_PATH = REPO_ROOT / ".github" / "scripts" / "clone-with-retry.sh"


def _load_ci_workflow() -> dict[object, object]:
    with CI_WORKFLOW_PATH.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    assert isinstance(data, dict)
    return data


class TestCiWorkflow(unittest.TestCase):
    """Tests for GitHub Actions CI triggers, concurrency, and job policies.

    Covers workflow triggers, concurrency, job timeouts, apt-get retries,
    potential-memory parity, and probable-doodle parity and permissions.
    """

    def test_push_trigger_is_restricted_to_main(self) -> None:
        workflow = _load_ci_workflow()
        # PyYAML (YAML 1.1) parses an unquoted `on:` key as boolean True.
        triggers = workflow["on"] if "on" in workflow else workflow[True]
        self.assertIsInstance(triggers, dict)
        assert isinstance(triggers, dict)

        self.assertIn("pull_request", triggers)
        self.assertIn("push", triggers)
        push_config = triggers["push"]
        self.assertIsInstance(push_config, dict)
        assert isinstance(push_config, dict)
        self.assertEqual(push_config.get("branches"), ["main"])

    def test_concurrency_cancels_only_pull_request_runs(self) -> None:
        workflow = _load_ci_workflow()
        self.assertIn("concurrency", workflow)
        concurrency = workflow["concurrency"]
        self.assertIsInstance(concurrency, dict)
        assert isinstance(concurrency, dict)

        self.assertEqual(
            concurrency.get("group"),
            "${{ github.workflow }}-"
            "${{ github.event.pull_request.number || github.ref }}",
        )
        self.assertEqual(
            concurrency.get("cancel-in-progress"),
            "${{ github.event_name == 'pull_request' }}",
        )

    def test_all_execution_jobs_declare_timeout_minutes(self) -> None:
        workflow = _load_ci_workflow()
        jobs = workflow.get("jobs")
        self.assertIsInstance(jobs, dict)
        assert isinstance(jobs, dict)

        exec_jobs = 0
        for job_id, job in jobs.items():
            self.assertIsInstance(job, dict)
            assert isinstance(job, dict)
            if "uses" in job:
                continue
            exec_jobs += 1
            timeout = job.get("timeout-minutes")
            self.assertIsInstance(
                timeout,
                int,
                msg=f"Job {job_id} must declare integer timeout-minutes",
            )
            self.assertNotIsInstance(timeout, bool)
            assert isinstance(timeout, int)
            self.assertGreater(timeout, 0)
            self.assertLessEqual(timeout, 60)
        self.assertGreater(exec_jobs, 0)

    def test_apt_steps_configure_retries_and_noninteractive(self) -> None:
        workflow = _load_ci_workflow()
        jobs = workflow.get("jobs")
        self.assertIsInstance(jobs, dict)
        assert isinstance(jobs, dict)

        required_tokens = (
            "Acquire::Retries=5",
            "Acquire::http::Timeout=30",
            "Acquire::https::Timeout=30",
            "DPkg::Lock::Timeout=60",
            "DEBIAN_FRONTEND=noninteractive",
        )
        apt_steps = 0
        for job_id, job in jobs.items():
            if not isinstance(job, dict):
                continue
            steps = job.get("steps", [])
            if not isinstance(steps, list):
                continue
            for step in steps:
                if not isinstance(step, dict):
                    continue
                run_cmd = step.get("run")
                if not isinstance(run_cmd, str) or "apt-get" not in run_cmd:
                    continue
                apt_steps += 1
                for token in required_tokens:
                    self.assertIn(
                        token,
                        run_cmd,
                        msg=(
                            f"Job {job_id} apt-get step must configure "
                            f"{token}"
                        ),
                    )
        self.assertGreater(apt_steps, 0)

    def test_ci_checks_shared_ansible_pull_parity(self) -> None:
        workflow = _load_ci_workflow()
        jobs = workflow.get("jobs")
        self.assertIsInstance(jobs, dict)
        assert isinstance(jobs, dict)

        ci_job = jobs.get("ci")
        self.assertIsInstance(ci_job, dict)
        assert isinstance(ci_job, dict)
        steps = ci_job.get("steps")
        self.assertIsInstance(steps, list)
        assert isinstance(steps, list)

        parity_steps = [
            step.get("run", "")
            for step in steps
            if isinstance(step, dict)
            and isinstance(step.get("run"), str)
            and "compact-orb/potential-memory" in step.get("run", "")
        ]
        self.assertEqual(
            len(parity_steps),
            1,
            msg="Expected a parity check step fetching potential-memory",
        )
        run_cmd = parity_steps[0]
        self.assertIn(".github/scripts/clone-with-retry.sh", run_cmd)
        self.assertIn("mktemp --directory", run_cmd)
        self.assertIn("trap 'rm --force --recursive -- \"${tmp_dir}\"' EXIT", run_cmd)
        self.assertNotIn("git clone", run_cmd)
        self.assertIn("diff -u", run_cmd)
        for shared_file in (
            "repo.asc",
            "github.asc",
            "ansible-pull-check.sh",
            "verified-ansible-pull",
        ):
            self.assertIn(shared_file, run_cmd)

    def test_ci_checks_shared_probable_doodle_parity(self) -> None:
        workflow = _load_ci_workflow()
        self.assertEqual(workflow.get("permissions"), {"contents": "read"})

        jobs = workflow.get("jobs")
        self.assertIsInstance(jobs, dict)
        assert isinstance(jobs, dict)

        ci_job = jobs.get("ci")
        self.assertIsInstance(ci_job, dict)
        assert isinstance(ci_job, dict)
        steps = ci_job.get("steps")
        self.assertIsInstance(steps, list)
        assert isinstance(steps, list)

        checkout_steps = [
            step
            for step in steps
            if isinstance(step, dict)
            and isinstance(step.get("uses"), str)
            and step["uses"].startswith("actions/checkout@")
        ]
        self.assertEqual(len(checkout_steps), 1)
        checkout_with = checkout_steps[0].get("with")
        self.assertIsInstance(checkout_with, dict)
        assert isinstance(checkout_with, dict)
        self.assertIs(checkout_with.get("persist-credentials"), False)

        parity_steps = [
            step
            for step in steps
            if isinstance(step, dict)
            and step.get("name") == "Check Shared probable-doodle Parity"
        ]
        self.assertEqual(
            len(parity_steps),
            1,
            msg="Expected a Check Shared probable-doodle Parity step",
        )
        run_cmd = parity_steps[0].get("run", "")
        self.assertIsInstance(run_cmd, str)
        assert isinstance(run_cmd, str)

        for token in (
            "STRICT_PARITY=0",
            "mktemp --directory",
            "trap 'rm --force --recursive -- \"${tmp_dir}\"' EXIT",
            ".github/scripts/clone-with-retry.sh",
            "https://github.com/compact-orb/probable-doodle.git",
            "./sync-probable-doodle.sh",
            "--check",
            "--github-annotations=\"${annotation_level}\"",
            "--target \"${clone_dir}\"",
            'annotation_level="warning"',
            'annotation_level="error"',
        ):
            self.assertIn(token, run_cmd)

        self.assertNotIn("git clone", run_cmd)
        self.assertNotIn("roles/bunny_cdn/", run_cmd)
        self.assertNotIn("roles/nginx/", run_cmd)


class TestCloneWithRetry(unittest.TestCase):
    """Offline tests for .github/scripts/clone-with-retry.sh."""

    def _run_helper(
        self, *args: str, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(CLONE_HELPER_PATH), *args],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_script_exists_and_is_executable(self) -> None:
        self.assertTrue(CLONE_HELPER_PATH.is_file())
        mode = stat.S_IMODE(CLONE_HELPER_PATH.stat().st_mode)
        self.assertTrue(
            mode & stat.S_IXUSR,
            msg=".github/scripts/clone-with-retry.sh must be executable",
        )

    def test_help_and_invalid_arguments(self) -> None:
        for flag in ("-h", "--help"):
            result = self._run_helper(flag)
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            self.assertIn("Usage: clone-with-retry.sh", result.stdout)
            self.assertEqual(result.stderr, "")

        bad_invocations = (
            (),
            ("https://example.invalid/repo.git",),
            ("a", "b", "c", "d"),
            ("", "/tmp/dest"),
            ("https://example.invalid/repo.git", ""),
            ("https://example.invalid/repo.git", "/tmp/dest", ""),
        )
        for args in bad_invocations:
            with self.subTest(args=args):
                result = self._run_helper(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("ERROR:", result.stderr)
                self.assertIn("Usage: clone-with-retry.sh", result.stderr)

    def test_clones_local_repository_on_first_attempt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source_repo = Path(tmp) / "source-repo"
            source_repo.mkdir()
            for git_args in (
                ("init", "--initial-branch=main"),
                ("config", "user.name", "Test User"),
                ("config", "user.email", "test@example.com"),
            ):
                subprocess.run(
                    ["git", "-C", str(source_repo), *git_args],
                    check=True,
                    capture_output=True,
                    text=True,
                )
            (source_repo / "sentinel.txt").write_text(
                "cloned-ok\n", encoding="utf-8"
            )
            subprocess.run(
                ["git", "-C", str(source_repo), "add", "sentinel.txt"],
                check=True,
                capture_output=True,
                text=True,
            )
            subprocess.run(
                ["git", "-C", str(source_repo), "commit", "-m", "Initial"],
                check=True,
                capture_output=True,
                text=True,
            )

            dest_dir = Path(tmp) / "dest-clone"
            result = self._run_helper(str(source_repo), str(dest_dir), "main")
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            self.assertEqual(
                (dest_dir / "sentinel.txt").read_text(encoding="utf-8"),
                "cloned-ok\n",
            )

    def test_retries_transient_failures_with_cleanup_and_linear_backoff(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_bin = tmp_path / "bin"
            fake_bin.mkdir()
            attempts_file = tmp_path / "attempts.txt"
            sleep_log = tmp_path / "sleep.txt"
            git_log = tmp_path / "git.txt"
            dest_dir = tmp_path / "dest-clone"

            fake_sleep = fake_bin / "sleep"
            fake_sleep.write_text(
                "#!/usr/bin/env bash\n"
                f"printf '%s\\n' \"$*\" >> {sleep_log}\n",
                encoding="utf-8",
            )
            fake_sleep.chmod(0o755)

            fake_git = fake_bin / "git"
            fake_git.write_text(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                f"count=0\n"
                f"if [[ -f {attempts_file} ]]; then count=$(cat {attempts_file}); fi\n"
                "count=$((count + 1))\n"
                f"printf '%s' \"${{count}}\" > {attempts_file}\n"
                f"printf 'attempt=%s prompt=%s args=%s\\n' \"${{count}}\" \"${{GIT_TERMINAL_PROMPT:-unset}}\" \"$*\" >> {git_log}\n"
                f"if [[ -e {dest_dir}/stale.tmp ]]; then\n"
                "  echo 'stale directory was not cleaned before retry' >&2\n"
                "  exit 99\n"
                "fi\n"
                f"mkdir -p {dest_dir}\n"
                "if (( count < 3 )); then\n"
                f"  printf 'partial' > {dest_dir}/stale.tmp\n"
                "  exit 128\n"
                "fi\n"
                f"printf 'ok\\n' > {dest_dir}/cloned.txt\n"
                "exit 0\n",
                encoding="utf-8",
            )
            fake_git.chmod(0o755)

            env = os.environ.copy()
            env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"

            result = self._run_helper(
                "https://example.invalid/repo.git",
                str(dest_dir),
                "main",
                env=env,
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            self.assertEqual(attempts_file.read_text(encoding="utf-8"), "3")
            self.assertEqual(
                sleep_log.read_text(encoding="utf-8").splitlines(),
                ["5", "10"],
            )
            self.assertEqual(
                (dest_dir / "cloned.txt").read_text(encoding="utf-8"),
                "ok\n",
            )
            git_lines = git_log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(git_lines), 3)
            for line in git_lines:
                self.assertIn("prompt=0", line)
                self.assertIn("-c http.lowSpeedLimit=1000", line)
                self.assertIn("-c http.lowSpeedTime=30", line)
                self.assertIn("--branch=main", line)
                self.assertIn("--depth=1", line)
                self.assertIn("--single-branch", line)

    def test_fails_after_three_attempts_with_linear_backoff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_bin = tmp_path / "bin"
            fake_bin.mkdir()
            attempts_file = tmp_path / "attempts.txt"
            sleep_log = tmp_path / "sleep.txt"
            dest_dir = tmp_path / "dest-clone"

            fake_sleep = fake_bin / "sleep"
            fake_sleep.write_text(
                "#!/usr/bin/env bash\n"
                f"printf '%s\\n' \"$*\" >> {sleep_log}\n",
                encoding="utf-8",
            )
            fake_sleep.chmod(0o755)

            fake_git = fake_bin / "git"
            fake_git.write_text(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "count=0\n"
                f"if [[ -f {attempts_file} ]]; then count=$(cat {attempts_file}); fi\n"
                "count=$((count + 1))\n"
                f"printf '%s' \"${{count}}\" > {attempts_file}\n"
                "exit 128\n",
                encoding="utf-8",
            )
            fake_git.chmod(0o755)

            env = os.environ.copy()
            env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"

            result = self._run_helper(
                "https://example.invalid/repo.git",
                str(dest_dir),
                "main",
                env=env,
            )
            self.assertEqual(result.returncode, 1)
            self.assertEqual(attempts_file.read_text(encoding="utf-8"), "3")
            self.assertEqual(
                sleep_log.read_text(encoding="utf-8").splitlines(),
                ["5", "10"],
            )
            self.assertIn("Failed to clone", result.stderr)
            self.assertIn("after 3 attempts", result.stderr)


if __name__ == "__main__":
    unittest.main()
