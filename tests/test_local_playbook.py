#!/usr/bin/env python3
"""Unit tests for local.yml playbook structure and secrets loading."""

from __future__ import annotations

import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCAL_PLAYBOOK_PATH = REPO_ROOT / "local.yml"
SECRETS_FILE_PATH = "/etc/ansible/secrets.d/solid-octo-couscous.yml"


def _load_local_playbook() -> list[dict[object, object]]:
    with LOCAL_PLAYBOOK_PATH.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    assert isinstance(data, list)
    for play in data:
        assert isinstance(play, dict)
    return data


class TestLocalPlaybook(unittest.TestCase):
    """Verify local.yml checks secrets file existence before loading vars."""

    def test_secrets_file_checked_before_include_vars(self) -> None:
        plays = _load_local_playbook()
        self.assertEqual(len(plays), 1)
        play = plays[0]

        pre_tasks = play.get("pre_tasks")
        self.assertIsInstance(pre_tasks, list)
        assert isinstance(pre_tasks, list)

        stat_indices = [
            idx
            for idx, task in enumerate(pre_tasks)
            if isinstance(task, dict)
            and isinstance(task.get("ansible.builtin.stat"), dict)
            and task["ansible.builtin.stat"].get("path") == SECRETS_FILE_PATH
        ]
        self.assertEqual(
            len(stat_indices),
            1,
            msg=f"Expected one stat task for {SECRETS_FILE_PATH}",
        )
        stat_idx = stat_indices[0]
        stat_task = pre_tasks[stat_idx]
        assert isinstance(stat_task, dict)

        register_var = stat_task.get("register")
        self.assertIsInstance(register_var, str)
        assert isinstance(register_var, str)
        self.assertTrue(register_var)

        include_indices = [
            idx
            for idx, task in enumerate(pre_tasks)
            if isinstance(task, dict)
            and isinstance(task.get("ansible.builtin.include_vars"), dict)
            and task["ansible.builtin.include_vars"].get("file")
            == SECRETS_FILE_PATH
        ]
        self.assertEqual(
            len(include_indices),
            1,
            msg=f"Expected one include_vars task for {SECRETS_FILE_PATH}",
        )
        include_idx = include_indices[0]
        include_task = pre_tasks[include_idx]
        assert isinstance(include_task, dict)

        self.assertLess(
            stat_idx,
            include_idx,
            msg="stat task must run before include_vars task",
        )

        expected_when = f"{register_var}.stat.exists"
        when_clause = include_task.get("when")
        if isinstance(when_clause, list):
            self.assertIn(expected_when, when_clause)
        else:
            self.assertEqual(when_clause, expected_when)

        self.assertIs(include_task.get("no_log"), True)
        self.assertNotIn(
            "failed_when",
            include_task,
            msg="include_vars must not suppress parse or read errors",
        )

    def test_force_handlers_is_not_enabled_globally(self) -> None:
        plays = _load_local_playbook()
        self.assertEqual(len(plays), 1)
        play = plays[0]
        self.assertFalse(
            bool(play.get("force_handlers", False)),
            msg="local.yml must not enable force_handlers globally",
        )


if __name__ == "__main__":
    unittest.main()
