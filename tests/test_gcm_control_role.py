#!/usr/bin/env python3
"""Unit tests for roles/gcm_control/tasks/main.yml."""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
GCM_CONTROL_TASKS_PATH = (
    REPO_ROOT / "roles" / "gcm_control" / "tasks" / "main.yml"
)
VARS_MAIN_PATH = REPO_ROOT / "vars" / "main.yml"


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


def _load_default_vars() -> dict[object, object]:
    with VARS_MAIN_PATH.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    assert isinstance(data, dict)
    return data


def _eval_jinja_string_concat(expr: str) -> str:
    parts = [part.strip() for part in expr.split("~")]
    literals = [ast.literal_eval(part) for part in parts]
    assert all(isinstance(lit, str) for lit in literals)
    return "".join(literals)


def _extract_regex(expr: str, pattern: str) -> re.Pattern[str]:
    match = re.search(pattern, expr, re.DOTALL)
    assert match is not None, f"Could not extract regex from: {expr!r}"
    return re.compile(_eval_jinja_string_concat(match.group(1).strip()))


def _is_valid_p2p_port(value: object, port_regex: re.Pattern[str]) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str) and port_regex.search(value) is not None:
        parsed = int(value)
    else:
        return False
    return 0 <= parsed <= 65535


def _is_valid_dns_domain(
    value: object,
    domain_regex: re.Pattern[str],
    local_suffix_regex: re.Pattern[str],
) -> bool:
    if not isinstance(value, str):
        return False
    if len(value) == 0 or len(value) > 253:
        return False
    if local_suffix_regex.search(value) is not None:
        return False
    return domain_regex.search(value) is not None


def _is_valid_dns_upstreams(
    value: object,
    upstream_regex: re.Pattern[str],
) -> bool:
    if isinstance(value, (str, bytes, dict)) or not isinstance(
        value, (list, tuple)
    ):
        return False
    if len(value) == 0:
        return False
    if not all(isinstance(item, str) for item in value):
        return False
    if max(len(item) for item in value) > 256:
        return False
    return all(upstream_regex.search(item) is not None for item in value)


class TestGcmControlRoleTasks(unittest.TestCase):
    """Verify gcm_control validation gates and handler-flush boundaries."""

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

    def _get_assert_that(self) -> list[str]:
        tasks = _load_gcm_control_tasks()
        assert_indices = [
            idx
            for idx, task in enumerate(tasks)
            if isinstance(task.get("ansible.builtin.assert"), dict)
        ]
        self.assertEqual(
            len(assert_indices),
            1,
            msg="Expected one ansible.builtin.assert task in gcm_control role",
        )
        template_indices = [
            idx
            for idx, task in enumerate(tasks)
            if isinstance(task.get("ansible.builtin.template"), dict)
            and task["ansible.builtin.template"].get("src") == "config.env"
        ]
        self.assertEqual(
            len(template_indices),
            1,
            msg="Expected one config.env template task in gcm_control role",
        )
        assert_idx = assert_indices[0]
        template_idx = template_indices[0]
        self.assertLess(
            assert_idx,
            template_idx,
            msg=(
                "Config validation assert must run before "
                "Template gcm-control configuration"
            ),
        )

        assert_params = tasks[assert_idx]["ansible.builtin.assert"]
        assert isinstance(assert_params, dict)
        self.assertIs(assert_params.get("quiet"), True)
        fail_msg = assert_params.get("fail_msg")
        self.assertIsInstance(fail_msg, str)
        assert isinstance(fail_msg, str)
        self.assertNotEqual(fail_msg.strip(), "")

        that = assert_params.get("that")
        self.assertIsInstance(that, list)
        assert isinstance(that, list)
        self.assertTrue(all(isinstance(item, str) for item in that))
        return [str(item) for item in that]

    def test_assert_precedes_config_env_template_and_checks_structure(
        self,
    ) -> None:
        that = self._get_assert_that()
        self.assertIn("gcm_p2p_port is not boolean", that)
        self.assertIn("(gcm_p2p_port | int) >= 0", that)
        self.assertIn("(gcm_p2p_port | int) <= 65535", that)
        self.assertIn("gcm_dns_domain is string", that)
        self.assertIn("gcm_dns_domain | length > 0", that)
        self.assertIn("gcm_dns_domain | length <= 253", that)
        self.assertIn("gcm_dns_upstreams is sequence", that)
        self.assertIn("gcm_dns_upstreams is not string", that)
        self.assertIn("gcm_dns_upstreams is not mapping", that)
        self.assertIn("gcm_dns_upstreams | length > 0", that)
        self.assertIn("gcm_dns_upstreams | map('length') | max <= 256", that)

    def test_p2p_port_validation_rules(self) -> None:
        that = self._get_assert_that()
        port_checks = [
            item for item in that if "gcm_p2p_port is regex(" in item
        ]
        self.assertEqual(len(port_checks), 1)
        port_regex = _extract_regex(
            port_checks[0], r"gcm_p2p_port\s+is\s+regex\(([^)]+)\)"
        )

        valid_ports: tuple[object, ...] = (
            0,
            "0",
            1,
            "1",
            41234,
            "41234",
            65535,
            "65535",
        )
        for port in valid_ports:
            self.assertTrue(
                _is_valid_p2p_port(port, port_regex),
                msg=f"Expected valid gcm_p2p_port to pass: {port!r}",
            )

        invalid_ports: tuple[object, ...] = (
            True,
            False,
            -1,
            "-1",
            65536,
            "65536",
            "41234a",
            "abc",
            "",
            " ",
            " 41234",
            "41234 ",
            "41234\n",
            "+41234",
            "41234.0",
            12.5,
            None,
            [],
            {},
        )
        for port in invalid_ports:
            self.assertFalse(
                _is_valid_p2p_port(port, port_regex),
                msg=f"Expected invalid gcm_p2p_port to fail: {port!r}",
            )

    def test_dns_domain_validation_rules(self) -> None:
        that = self._get_assert_that()
        domain_checks = [
            item for item in that if "gcm_dns_domain is regex(" in item
        ]
        self.assertEqual(len(domain_checks), 1)
        domain_regex = _extract_regex(
            domain_checks[0], r"gcm_dns_domain\s+is\s+regex\((.*)\)\s*$"
        )

        local_checks = [
            item for item in that if "gcm_dns_domain is not regex(" in item
        ]
        self.assertEqual(len(local_checks), 1)
        local_suffix_regex = _extract_regex(
            local_checks[0], r"gcm_dns_domain\s+is\s+not\s+regex\((.*)\)\s*$"
        )

        defaults = _load_default_vars()
        self.assertTrue(
            _is_valid_dns_domain(
                defaults["gcm_dns_domain"], domain_regex, local_suffix_regex
            ),
            msg="Default gcm_dns_domain in vars/main.yml must be valid",
        )

        valid_domains = (
            "gcm.internal",
            "internal",
            "a",
            "0",
            "a.b",
            "sub-1.gcm-2.internal",
            "local.internal",
            "notlocal",
            "my-local",
            "foo.notlocal",
            ("a" * 63 + ".") * 3 + "a" * 61,  # 253 chars
        )
        for domain in valid_domains:
            self.assertTrue(
                _is_valid_dns_domain(domain, domain_regex, local_suffix_regex),
                msg=f"Expected valid gcm_dns_domain to pass: {domain!r}",
            )

        invalid_domains: tuple[object, ...] = (
            "",
            "local",
            "gcm.local",
            "a.b.local",
            "GCM.internal",
            "gcm.Internal",
            "gcm.internal\n",
            "gcm.internal ",
            " gcm.internal",
            "gcm .internal",
            "gcm.internal\t",
            ".gcm.internal",
            "gcm.internal.",
            "gcm..internal",
            "-bad.internal",
            "bad-.internal",
            "a" * 64 + ".internal",
            ("a" * 63 + ".") * 3 + "a" * 62,  # 254 chars
            "gcm_internal",
            "gcm.internal,extra",
            123,
            None,
            True,
        )
        for domain in invalid_domains:
            self.assertFalse(
                _is_valid_dns_domain(domain, domain_regex, local_suffix_regex),
                msg=f"Expected invalid gcm_dns_domain to fail: {domain!r}",
            )

    def test_dns_upstreams_validation_rules(self) -> None:
        that = self._get_assert_that()
        upstream_checks = [
            item
            for item in that
            if "gcm_dns_upstreams | select(" in item and "'regex'" in item
        ]
        self.assertEqual(len(upstream_checks), 1)
        upstream_regex = _extract_regex(
            upstream_checks[0],
            r"select\(\s*'regex'\s*,(.*)\)\s*\|\s*list",
        )

        defaults = _load_default_vars()
        self.assertTrue(
            _is_valid_dns_upstreams(
                defaults["gcm_dns_upstreams"], upstream_regex
            ),
            msg="Default gcm_dns_upstreams in vars/main.yml must be valid",
        )

        valid_upstreams: tuple[object, ...] = (
            ["1.1.1.1@853#cloudflare-dns.com"],
            ["162.159.36.5@1#a.example.com"],
            ["162.159.36.5@65535#a.example.com"],
            ["2606:4700:54::a29f:2407@853#uzy7bzhftf.cloudflare-gateway.com"],
            ["[2606:4700:54::a29f:2407]@853#cloudflare-gateway.com"],
            [
                "162.159.36.5@853#uzy7bzhftf.cloudflare-gateway.com",
                "2606:4700:5c::a29f:2e07@853#uzy7bzhftf.cloudflare-gateway.com",
            ],
        )
        for upstreams in valid_upstreams:
            self.assertTrue(
                _is_valid_dns_upstreams(upstreams, upstream_regex),
                msg=f"Expected valid gcm_dns_upstreams to pass: {upstreams!r}",
            )

        invalid_upstreams: tuple[object, ...] = (
            [],
            "",
            "162.159.36.5@853#example.com",
            {},
            None,
            [123],
            [True],
            [""],
            [" "],
            ["162.159.36.5@853#example.com\n"],
            ["162.159.36.5@853#example.com "],
            [" 162.159.36.5@853#example.com"],
            ["162.159.36.5 @853#example.com"],
            ["162.159.36.5@853#a.com,1.1.1.1@853#b.com"],
            ["162.159.36.5"],
            ["162.159.36.5@853"],
            ["162.159.36.5#example.com"],
            ["@853#example.com"],
            ["162.159.36.5@0#example.com"],
            ["162.159.36.5@65536#example.com"],
            ["162.159.36.5@0853#example.com"],
            ["162.159.36.5@853#"],
            ["162.159.36.5@853#-bad.example.com"],
            ["162.159.36.5@853#example.com."],
            ["162.159.36.5@853#" + "a" * 250],  # > 256 chars
            [
                "162.159.36.5@853#example.com",
                "bad upstream",
            ],
        )
        for upstreams in invalid_upstreams:
            self.assertFalse(
                _is_valid_dns_upstreams(upstreams, upstream_regex),
                msg=(
                    f"Expected invalid gcm_dns_upstreams to fail: "
                    f"{upstreams!r}"
                ),
            )


if __name__ == "__main__":
    unittest.main()
