#!/usr/bin/env python3
"""Unit tests for roles/nginx/tasks/main.yml validation gates."""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
NGINX_TASKS_PATH = REPO_ROOT / "roles" / "nginx" / "tasks" / "main.yml"
NGINX_CONF_PATH = "/etc/nginx/nginx.conf"


def _load_nginx_tasks() -> list[dict[object, object]]:
    with NGINX_TASKS_PATH.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    assert isinstance(data, list)
    for task in data:
        assert isinstance(task, dict)
    return data


def _when_conditions(task: dict[object, object]) -> list[object]:
    when_clause = task.get("when")
    if isinstance(when_clause, list):
        return when_clause
    if when_clause is None:
        return []
    return [when_clause]


def _iter_all_tasks(
    tasks: list[dict[object, object]],
) -> list[dict[object, object]]:
    result: list[dict[object, object]] = []
    for task in tasks:
        if not isinstance(task, dict):
            continue
        result.append(task)
        for key in ("block", "rescue", "always"):
            nested = task.get(key)
            if isinstance(nested, list):
                result.extend(_iter_all_tasks(nested))
    return result


def _is_nginx_t_command(task: dict[object, object]) -> bool:
    cmd_args = task.get("ansible.builtin.command")
    if isinstance(cmd_args, dict):
        if cmd_args.get("argv") == ["nginx", "-t"]:
            return True
        if cmd_args.get("cmd") == "nginx -t":
            return True
    elif cmd_args == "nginx -t":
        return True
    return False


def _extract_domain_regex(expr: str) -> str:
    match = re.search(r"domain_name\s+is\s+regex\((.*)\)\s*$", expr, re.DOTALL)
    assert match is not None, f"Could not extract regex from: {expr!r}"
    inner = match.group(1).strip()
    parts = [part.strip() for part in inner.split("~")]
    literals = [ast.literal_eval(part) for part in parts]
    assert all(isinstance(lit, str) for lit in literals)
    return "".join(literals)


class TestNginxRoleTasks(unittest.TestCase):
    """Verify domain_name and nginx -t validation gates in roles/nginx."""

    def test_nginx_conf_lineinfile_uses_validate(self) -> None:
        tasks = _load_nginx_tasks()
        lineinfile_tasks = [
            task
            for task in tasks
            if isinstance(task.get("ansible.builtin.lineinfile"), dict)
            and task["ansible.builtin.lineinfile"].get("path")
            == NGINX_CONF_PATH
        ]
        self.assertEqual(
            len(lineinfile_tasks),
            1,
            msg=f"Expected one lineinfile task for {NGINX_CONF_PATH}",
        )
        params = lineinfile_tasks[0]["ansible.builtin.lineinfile"]
        assert isinstance(params, dict)
        self.assertEqual(params.get("validate"), "nginx -t -c %s")

    def test_domain_name_assert_is_first_in_vhost_block(self) -> None:
        tasks = _load_nginx_tasks()
        vhost_blocks = [
            task
            for task in tasks
            if isinstance(task.get("block"), list)
            and "domain_name" in str(task.get("when", ""))
        ]
        self.assertEqual(
            len(vhost_blocks),
            1,
            msg="Expected one domain_name virtual host block",
        )
        block_tasks = vhost_blocks[0]["block"]
        assert isinstance(block_tasks, list)
        self.assertGreater(len(block_tasks), 0)

        first_task = block_tasks[0]
        self.assertIsInstance(first_task, dict)
        assert isinstance(first_task, dict)
        assert_params = first_task.get("ansible.builtin.assert")
        self.assertIsInstance(
            assert_params,
            dict,
            msg="First task in domain_name block must be ansible.builtin.assert",
        )
        assert isinstance(assert_params, dict)

        that = assert_params.get("that")
        self.assertIsInstance(that, list)
        assert isinstance(that, list)
        self.assertIn("domain_name is string", that)
        self.assertIn("domain_name | length <= 253", that)

        regex_checks = [
            item
            for item in that
            if isinstance(item, str) and "domain_name is regex(" in item
        ]
        self.assertEqual(
            len(regex_checks),
            1,
            msg="Expected one domain_name regex assertion",
        )
        pattern = re.compile(_extract_domain_regex(regex_checks[0]))

        valid_domains = (
            "gcm.example.com",
            "a.b",
            "sub-1.example-2.co.uk",
            "0.1.example.org",
            "A.Example.COM",
        )
        for domain in valid_domains:
            self.assertIsNotNone(
                pattern.search(domain),
                msg=f"Expected valid domain to match: {domain!r}",
            )

        invalid_domains = (
            "",
            "localhost",
            "gcm.example.com\n",
            "gcm.example.com ",
            " gcm.example.com",
            "gcm.example.com; return 200;",
            "gcm.example.com{",
            "gcm.example.com}",
            "../etc/nginx/nginx.conf",
            "gcm.example.com/foo",
            "gcm.example.com'foo",
            'gcm.example.com"foo',
            ".example.com",
            "example.com.",
            "a..example.com",
            "-bad.example.com",
            "bad-.example.com",
            "a" * 64 + ".example.com",
        )
        for domain in invalid_domains:
            self.assertIsNone(
                pattern.search(domain),
                msg=f"Expected invalid domain to be rejected: {domain!r}",
            )

    def test_acme_start_and_reload_are_idempotent_and_gated_by_nginx_t(
        self,
    ) -> None:
        tasks = _load_nginx_tasks()
        vhost_blocks = [
            task
            for task in tasks
            if isinstance(task.get("block"), list)
            and "domain_name" in str(task.get("when", ""))
        ]
        self.assertEqual(len(vhost_blocks), 1)
        block_tasks = vhost_blocks[0]["block"]
        assert isinstance(block_tasks, list)

        acme_template_indices = [
            idx
            for idx, task in enumerate(block_tasks)
            if isinstance(task, dict)
            and isinstance(task.get("ansible.builtin.template"), dict)
            and task["ansible.builtin.template"].get("src") == "vhost.conf"
            and "not _cert_stat.stat.exists" in _when_conditions(task)
        ]
        self.assertEqual(len(acme_template_indices), 1)
        template_idx = acme_template_indices[0]
        template_task = block_tasks[template_idx]
        assert isinstance(template_task, dict)
        template_register = template_task.get("register")
        self.assertIsInstance(
            template_register,
            str,
            msg="Initial ACME vhost.conf template task must register its result",
        )
        assert isinstance(template_register, str)
        self.assertNotEqual(template_register.strip(), "")

        acme_restart_indices = [
            idx
            for idx, task in enumerate(block_tasks)
            if isinstance(task, dict)
            and isinstance(task.get("ansible.builtin.systemd_service"), dict)
            and task["ansible.builtin.systemd_service"].get("state")
            == "restarted"
            and not any(
                "_nginx_gcm_group" in str(cond)
                for cond in _when_conditions(task)
            )
        ]
        self.assertEqual(
            len(acme_restart_indices),
            0,
            msg=(
                "domain_name block must not use state: restarted on "
                "nginx.service unless gated on _nginx_gcm_group"
            ),
        )

        acme_start_indices = [
            idx
            for idx, task in enumerate(block_tasks)
            if isinstance(task, dict)
            and isinstance(task.get("ansible.builtin.systemd_service"), dict)
            and task["ansible.builtin.systemd_service"].get("name")
            == "nginx.service"
            and task["ansible.builtin.systemd_service"].get("state")
            == "started"
        ]
        self.assertEqual(
            len(acme_start_indices),
            1,
            msg="Expected one idempotent nginx.service started task in domain_name block",
        )

        acme_reload_indices = [
            idx
            for idx, task in enumerate(block_tasks)
            if isinstance(task, dict)
            and isinstance(task.get("ansible.builtin.systemd_service"), dict)
            and task["ansible.builtin.systemd_service"].get("name")
            == "nginx.service"
            and task["ansible.builtin.systemd_service"].get("state")
            == "reloaded"
        ]
        self.assertEqual(
            len(acme_reload_indices),
            1,
            msg="Expected one change-gated nginx.service reloaded task in domain_name block",
        )

        nginx_t_indices = [
            idx
            for idx, task in enumerate(block_tasks)
            if isinstance(task, dict) and _is_nginx_t_command(task)
        ]
        self.assertEqual(
            len(nginx_t_indices),
            1,
            msg="Expected one nginx -t gate inside domain_name block",
        )

        certbot_indices = [
            idx
            for idx, task in enumerate(block_tasks)
            if isinstance(task, dict)
            and isinstance(task.get("ansible.builtin.command"), dict)
            and isinstance(task["ansible.builtin.command"].get("argv"), list)
            and task["ansible.builtin.command"]["argv"][:1] == ["certbot"]
        ]
        self.assertEqual(len(certbot_indices), 1)

        gate_idx = nginx_t_indices[0]
        start_idx = acme_start_indices[0]
        reload_idx = acme_reload_indices[0]
        certbot_idx = certbot_indices[0]
        self.assertLess(template_idx, gate_idx)
        self.assertLess(gate_idx, start_idx)
        self.assertLess(start_idx, reload_idx)
        self.assertLess(reload_idx, certbot_idx)

        gate_task = block_tasks[gate_idx]
        assert isinstance(gate_task, dict)
        self.assertIs(gate_task.get("changed_when"), False)
        self.assertNotIn("check_mode", gate_task)
        gate_when = _when_conditions(gate_task)
        self.assertIn("systemd_is_booted", gate_when)
        self.assertIn("not _cert_stat.stat.exists", gate_when)

        start_task = block_tasks[start_idx]
        assert isinstance(start_task, dict)
        start_register = start_task.get("register")
        self.assertIsInstance(
            start_register,
            str,
            msg="ACME nginx.service started task must register its result",
        )
        assert isinstance(start_register, str)
        self.assertNotEqual(start_register.strip(), "")
        start_when = _when_conditions(start_task)
        self.assertIn("systemd_is_booted", start_when)
        self.assertIn("not _cert_stat.stat.exists", start_when)

        reload_task = block_tasks[reload_idx]
        assert isinstance(reload_task, dict)
        reload_when = _when_conditions(reload_task)
        self.assertIn("systemd_is_booted", reload_when)
        self.assertIn("not _cert_stat.stat.exists", reload_when)
        self.assertIn(f"{template_register}.changed", reload_when)
        self.assertIn(f"not {start_register}.changed", reload_when)
        self.assertIn(
            "not (_nginx_gcm_group | default({})).changed | default(false)",
            reload_when,
        )

    def test_post_template_nginx_t_gate_precedes_service_start(self) -> None:
        tasks = _load_nginx_tasks()

        block_indices = [
            idx
            for idx, task in enumerate(tasks)
            if isinstance(task.get("block"), list)
            and "domain_name" in str(task.get("when", ""))
        ]
        self.assertEqual(len(block_indices), 1)

        start_indices = [
            idx
            for idx, task in enumerate(tasks)
            if isinstance(task.get("ansible.builtin.systemd_service"), dict)
            and task["ansible.builtin.systemd_service"].get("name")
            == "nginx.service"
            and task["ansible.builtin.systemd_service"].get("enabled") is True
        ]
        self.assertEqual(len(start_indices), 1)

        gate_indices = [
            idx for idx, task in enumerate(tasks) if _is_nginx_t_command(task)
        ]
        self.assertEqual(
            len(gate_indices),
            1,
            msg="Expected one top-level nginx -t gate after templates",
        )

        block_idx = block_indices[0]
        gate_idx = gate_indices[0]
        start_idx = start_indices[0]
        self.assertLess(block_idx, gate_idx)
        self.assertLess(gate_idx, start_idx)

        gate_task = tasks[gate_idx]
        self.assertIs(gate_task.get("changed_when"), False)
        self.assertNotIn("check_mode", gate_task)
        self.assertIn("systemd_is_booted", _when_conditions(gate_task))

    def test_pre_certbot_gcm_group_restart_and_flush_gates(self) -> None:
        tasks = _load_nginx_tasks()
        vhost_blocks = [
            task
            for task in tasks
            if isinstance(task.get("block"), list)
            and "domain_name" in str(task.get("when", ""))
        ]
        self.assertEqual(len(vhost_blocks), 1)
        block_tasks = vhost_blocks[0]["block"]
        assert isinstance(block_tasks, list)

        gate_indices = [
            idx
            for idx, task in enumerate(block_tasks)
            if isinstance(task, dict) and _is_nginx_t_command(task)
        ]
        start_indices = [
            idx
            for idx, task in enumerate(block_tasks)
            if isinstance(task, dict)
            and isinstance(task.get("ansible.builtin.systemd_service"), dict)
            and task["ansible.builtin.systemd_service"].get("name")
            == "nginx.service"
            and task["ansible.builtin.systemd_service"].get("state")
            == "started"
        ]
        certbot_indices = [
            idx
            for idx, task in enumerate(block_tasks)
            if isinstance(task, dict)
            and isinstance(task.get("ansible.builtin.command"), dict)
            and isinstance(task["ansible.builtin.command"].get("argv"), list)
            and task["ansible.builtin.command"]["argv"][:1] == ["certbot"]
        ]
        restart_indices = [
            idx
            for idx, task in enumerate(block_tasks)
            if isinstance(task, dict)
            and isinstance(task.get("ansible.builtin.systemd_service"), dict)
            and task["ansible.builtin.systemd_service"].get("name")
            == "nginx.service"
            and task["ansible.builtin.systemd_service"].get("state")
            == "restarted"
        ]
        flush_indices = [
            idx
            for idx, task in enumerate(block_tasks)
            if isinstance(task, dict)
            and task.get("ansible.builtin.meta") == "flush_handlers"
        ]

        self.assertEqual(len(gate_indices), 1)
        self.assertEqual(len(start_indices), 1)
        self.assertEqual(len(certbot_indices), 1)
        self.assertEqual(
            len(restart_indices),
            1,
            msg=(
                "Expected one direct nginx.service restart task inside "
                "domain_name block"
            ),
        )
        self.assertEqual(
            len(flush_indices),
            0,
            msg="domain_name block must not invoke meta: flush_handlers",
        )

        gate_idx = gate_indices[0]
        start_idx = start_indices[0]
        restart_idx = restart_indices[0]
        certbot_idx = certbot_indices[0]
        self.assertLess(gate_idx, start_idx)
        self.assertLess(start_idx, restart_idx)
        self.assertLess(restart_idx, certbot_idx)

        start_task = block_tasks[start_idx]
        assert isinstance(start_task, dict)
        start_register = start_task.get("register")
        assert isinstance(start_register, str)

        restart_task = block_tasks[restart_idx]
        assert isinstance(restart_task, dict)
        restart_register = restart_task.get("register")
        self.assertEqual(
            restart_register,
            "_acme_nginx_group_restart",
            msg=(
                "Pre-certbot nginx.service restart task must register "
                "_acme_nginx_group_restart"
            ),
        )

        restart_when = _when_conditions(restart_task)
        self.assertIn("systemd_is_booted", restart_when)
        self.assertIn("not _cert_stat.stat.exists", restart_when)
        self.assertIn(f"not {start_register}.changed", restart_when)
        self.assertTrue(
            any("_nginx_gcm_group" in str(cond) for cond in restart_when),
            msg="Pre-certbot restart must check _nginx_gcm_group.changed",
        )

        for task in _iter_all_tasks(tasks):
            if task.get("ansible.builtin.meta") == "flush_handlers":
                self.assertEqual(
                    _when_conditions(task),
                    [],
                    msg="meta: flush_handlers must not have a when clause",
                )

    def test_post_start_handlers_flush_before_certbot_timer(self) -> None:
        tasks = _load_nginx_tasks()

        gate_indices = [
            idx for idx, task in enumerate(tasks) if _is_nginx_t_command(task)
        ]
        start_indices = [
            idx
            for idx, task in enumerate(tasks)
            if isinstance(task.get("ansible.builtin.systemd_service"), dict)
            and task["ansible.builtin.systemd_service"].get("name")
            == "nginx.service"
            and task["ansible.builtin.systemd_service"].get("enabled") is True
        ]
        schedule_indices = [
            idx
            for idx, task in enumerate(tasks)
            if task.get("notify") == "Restart nginx"
        ]
        flush_indices = [
            idx
            for idx, task in enumerate(tasks)
            if task.get("ansible.builtin.meta") == "flush_handlers"
        ]
        timer_indices = [
            idx
            for idx, task in enumerate(tasks)
            if isinstance(task.get("ansible.builtin.systemd_service"), dict)
            and task["ansible.builtin.systemd_service"].get("name")
            == "certbot.timer"
        ]

        self.assertEqual(len(gate_indices), 1)
        self.assertEqual(len(start_indices), 1)
        self.assertEqual(len(schedule_indices), 1)
        self.assertEqual(
            len(flush_indices),
            1,
            msg="Expected one top-level flush_handlers task in roles/nginx",
        )
        self.assertEqual(len(timer_indices), 1)

        gate_idx = gate_indices[0]
        start_idx = start_indices[0]
        schedule_idx = schedule_indices[0]
        flush_idx = flush_indices[0]
        timer_idx = timer_indices[0]
        self.assertLess(gate_idx, start_idx)
        self.assertLess(start_idx, schedule_idx)
        self.assertLess(schedule_idx, flush_idx)
        self.assertLess(flush_idx, timer_idx)

        schedule_task = tasks[schedule_idx]
        schedule_when = _when_conditions(schedule_task)
        self.assertIn("systemd_is_booted", schedule_when)
        self.assertTrue(
            any("_nginx_gcm_group" in str(cond) for cond in schedule_when),
            msg="Post-start restart must check _nginx_gcm_group.changed",
        )
        self.assertIn(
            "not (_acme_nginx_start | default({})).changed | default(false)",
            schedule_when,
        )
        self.assertTrue(
            any(
                "_acme_nginx_group_restart" in str(cond)
                for cond in schedule_when
            ),
            msg="Post-start restart must skip when pre-certbot restart ran",
        )


if __name__ == "__main__":
    unittest.main()
