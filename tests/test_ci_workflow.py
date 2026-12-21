#!/usr/bin/env python3
"""Regression tests for .github/workflows/ci.yml."""

from __future__ import annotations

import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
CI_WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "ci.yml"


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
            "GIT_TERMINAL_PROMPT=0 git clone",
            "--branch=main",
            "--depth=1",
            "--single-branch",
            "https://github.com/compact-orb/probable-doodle.git",
            "diff -u",
            "::warning file=${file}::",
            "STRICT_PARITY=0",
        ):
            self.assertIn(token, run_cmd)

        for shared_file in (
            "roles/bunny_cdn/files/bunny_ips.conf",
            "roles/bunny_cdn/files/update-bunny-ips.service",
            "roles/bunny_cdn/files/update-bunny-ips.sh",
            "roles/bunny_cdn/files/update-bunny-ips.timer",
            "roles/bunny_cdn/handlers/main.yml",
            "roles/bunny_cdn/tasks/main.yml",
            "roles/nginx/handlers/main.yml",
            "roles/nginx/templates/vhost.conf",
        ):
            self.assertIn(shared_file, run_cmd)


if __name__ == "__main__":
    unittest.main()
