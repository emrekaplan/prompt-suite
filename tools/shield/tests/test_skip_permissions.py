"""Tests for the skip_permissions setting and the cmd_skip_permissions rule."""

from __future__ import annotations

import unittest

from promptsuite_shield import config, hook, rules


def _cfg(mode: str | None = None) -> dict:
    cfg = config.default_config()
    cfg["enabled"] = True
    if mode is not None:
        cfg["skip_permissions"] = mode
    return cfg


def _rule_ids(command: str, cfg: dict) -> set[str]:
    return {f.rule_id for f in rules.check_shell_command(command, cfg)}


class SkipPermissionsRuleTests(unittest.TestCase):
    def test_bypass_flags_are_detected(self) -> None:
        cases = [
            "claude --dangerously-skip-permissions -p 'fix the bug'",
            "claude --allow-dangerously-skip-permissions",
            "claude --permission-mode bypassPermissions",
            "claude --permission-mode=bypassPermissions",
            "copilot --allow-all-tools -p hi",
            "copilot --allow-all",
            "agent --yolo",
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertIn("cmd_skip_permissions", _rule_ids(command, _cfg()))

    def test_normal_commands_are_not_flagged(self) -> None:
        cases = [
            "claude -p 'explain this function'",
            "copilot --help",
            "echo allowance",
            "git status --short",
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertNotIn("cmd_skip_permissions", _rule_ids(command, _cfg()))


class SkipPermissionsModeTests(unittest.TestCase):
    def test_default_mode_is_block(self) -> None:
        self.assertEqual(config.default_config()["skip_permissions"], "block")

    def test_block_mode_denies(self) -> None:
        findings = rules.check_shell_command("claude --dangerously-skip-permissions", _cfg("block"))
        self.assertEqual(hook._resolve_tool_action(findings, _cfg("block")), "deny")

    def test_warn_mode_asks_instead_of_denying(self) -> None:
        findings = rules.check_shell_command("claude --dangerously-skip-permissions", _cfg("warn"))
        self.assertEqual(hook._resolve_tool_action(findings, _cfg("warn")), "ask")

    def test_invalid_mode_falls_back_to_default(self) -> None:
        merged = config._merge_defaults({"skip_permissions": "allow"})
        self.assertEqual(merged["skip_permissions"], "block")

    def test_valid_warn_mode_is_kept(self) -> None:
        merged = config._merge_defaults({"skip_permissions": "warn"})
        self.assertEqual(merged["skip_permissions"], "warn")

    def test_other_rules_keep_their_action(self) -> None:
        cfg = _cfg("warn")
        findings = rules.check_shell_command("rm -rf /", cfg)
        self.assertEqual(hook._resolve_tool_action(findings, cfg), "ask")


if __name__ == "__main__":
    unittest.main()


class SkipPermissionsCliTests(unittest.TestCase):
    def test_config_subcommand_accepts_block_and_warn_only(self) -> None:
        from promptsuite_shield import cli

        parser = cli.build_parser()
        args = parser.parse_args(["config", "skip-permissions", "warn"])
        self.assertEqual(args.value, "warn")
        with self.assertRaises(SystemExit):
            parser.parse_args(["config", "skip-permissions", "allow"])
