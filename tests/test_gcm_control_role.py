#!/usr/bin/env python3
"""Unit tests for roles/gcm_control/tasks/main.yml handler boundaries."""

from __future__ import annotations

import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
GCM_CONTROL_TASKS_PATH = (
    REPO_ROOT / "roles" / "gcm_control" / "tasks" / "main.yml"
)


def _load_gcm_control_tasks() -> list[dict[object, object]]:
    with GCM_CONTROL_TASKS_PATH.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    assert isinstance(data, list)
    for task in data:
        assert isinstance(task, dict)
    return data


def _notified_handlers(task: dict[object, object]) -> list[str]:
    notify = task.get("notify")
    if isinstance(notify, str):
        return [notify]
    if isinstance(notify, list):
        return [item for item in notify if isinstance(item, str)]
    return []


class TestGcmControlRoleTasks(unittest.TestCase):
    """Verify gcm_control role flushes handlers at the end of the role."""

    def test_role_ends_with_flush_handlers_after_service_start(self) -> None:
        tasks = _load_gcm_control_tasks()
        self.assertGreater(len(tasks), 0)

        service_indices = [
            idx
            for idx, task in enumerate(tasks)
            if isinstance(task.get("ansible.builtin.systemd_service"), dict)
            and task["ansible.builtin.systemd_service"].get("name")
            == "gcm-control.service"
        ]
        self.assertEqual(
            len(service_indices),
            1,
            msg="Expected one gcm-control.service systemd_service task",
        )

        flush_indices = [
            idx
            for idx, task in enumerate(tasks)
            if task.get("ansible.builtin.meta") == "flush_handlers"
        ]
        self.assertEqual(
            len(flush_indices),
            1,
            msg="Expected one ansible.builtin.meta: flush_handlers task",
        )

        service_idx = service_indices[0]
        flush_idx = flush_indices[0]
        self.assertLess(
            service_idx,
            flush_idx,
            msg="flush_handlers must run after gcm-control.service start task",
        )
        self.assertEqual(
            flush_idx,
            len(tasks) - 1,
            msg="roles/gcm_control/tasks/main.yml must end with flush_handlers",
        )

    def test_restart_and_reload_notifications_precede_flush_handlers(
        self,
    ) -> None:
        tasks = _load_gcm_control_tasks()
        flush_idx = len(tasks) - 1
        self.assertEqual(
            tasks[flush_idx].get("ansible.builtin.meta"),
            "flush_handlers",
        )

        restart_notifiers = [
            idx
            for idx, task in enumerate(tasks)
            if "Restart gcm-control" in _notified_handlers(task)
        ]
        reload_notifiers = [
            idx
            for idx, task in enumerate(tasks)
            if "Reload systemd manager" in _notified_handlers(task)
        ]
        self.assertGreater(
            len(restart_notifiers),
            0,
            msg="Expected at least one task notifying Restart gcm-control",
        )
        self.assertGreater(
            len(reload_notifiers),
            0,
            msg="Expected at least one task notifying Reload systemd manager",
        )
        for idx in restart_notifiers + reload_notifiers:
            self.assertLess(idx, flush_idx)


if __name__ == "__main__":
    unittest.main()
