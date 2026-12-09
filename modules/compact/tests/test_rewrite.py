"""Tests for conservative PreToolUse command rewriting."""

from __future__ import annotations

import unittest

from prompt_compact import rewrite


class TestRewrite(unittest.TestCase):
    def test_allowlisted_commands(self) -> None:
        cases = [
            ("git status", "git status", "git", "prompt-compact run -- git status"),
            ("git -C repo diff --stat", "git diff", "git", "prompt-compact run -- git -C repo diff --stat"),
            ("git --no-pager log -n 10", "git log", "git", "prompt-compact run -- git --no-pager log -n 10"),
            ("pytest -q tests/", "pytest", "tests", "prompt-compact run -- pytest -q tests/"),
            ("python3 -m pytest", "pytest", "tests", "prompt-compact run -- python3 -m pytest"),
            ("python -m unittest discover", "unittest", "tests", "prompt-compact run -- python -m unittest discover"),
            ("npm test", "npm test", "tests", "prompt-compact run -- npm test"),
            ("pnpm run test", "pnpm test", "tests", "prompt-compact run -- pnpm run test"),
            ("yarn build", "yarn build", "build", "prompt-compact run -- yarn build"),
            ("npm run build", "npm build", "build", "prompt-compact run -- npm run build"),
            ("npx vitest run", "vitest", "tests", "prompt-compact run -- npx vitest run"),
            ("jest", "jest", "tests", "prompt-compact run -- jest"),
            ("npx eslint src/", "eslint", "lint", "prompt-compact run -- npx eslint src/"),
            ("npx tsc --noEmit", "tsc", "lint", "prompt-compact run -- npx tsc --noEmit"),
            ("go test ./...", "go test", "tests", "prompt-compact run -- go test ./..."),
            ("cargo test", "cargo test", "tests", "prompt-compact run -- cargo test"),
            ("cargo clippy", "cargo clippy", "build", "prompt-compact run -- cargo clippy"),
            ("rg foo src/", "rg", "search", "prompt-compact run -- rg foo src/"),
            ("grep -rn foo src/", "grep", "search", "prompt-compact run -- grep -rn foo src/"),
            ("ls -la", "ls", "search", "prompt-compact run -- ls -la"),
            ("find src -name '*.py'", "find", "search", "prompt-compact run -- find src -name '*.py'"),
            ("ruff check .", "ruff", "lint", "prompt-compact run -- ruff check ."),
            ("mypy prompt_compact", "mypy", "lint", "prompt-compact run -- mypy prompt_compact"),
        ]
        for cmd, key, fam, expected in cases:
            with self.subTest(cmd=cmd):
                plan = rewrite.plan_rewrite(cmd)
                self.assertIsNotNone(plan)
                assert plan is not None
                self.assertEqual(plan.command_key, key)
                self.assertEqual(plan.family, fam)
                self.assertEqual(plan.rewritten, expected)

    def test_safe_cd_and_env_prefixes(self) -> None:
        plan = rewrite.plan_rewrite("cd modules/compact && CI=1 FORCE_COLOR=0 pytest -q")
        assert plan is not None
        self.assertEqual(plan.command_key, "pytest")
        self.assertEqual(plan.rewritten, "cd modules/compact && CI=1 FORCE_COLOR=0 prompt-compact run -- pytest -q")

        plan2 = rewrite.plan_rewrite("CI=1 go test ./...")
        assert plan2 is not None
        self.assertEqual(plan2.rewritten, "CI=1 prompt-compact run -- go test ./...")

    def test_unsafe_or_disallowed_commands_not_rewritten(self) -> None:
        blocked = [
            "",
            "   ",
            "prompt-compact run -- pytest",
            "git commit -m 'hi'",
            "git diff -p",
            "git",
            "python -m http.server",
            "npx prettier --write .",
            "npm install lodash",
            "cargo publish",
            "find . -name '*.tmp' -delete",
            "find . -exec rm {} +",
            "echo hello",
            "pytest | head -n 20",
            "git diff > out.patch",
            "git log < /dev/null",
            "pytest; echo done",
            "pytest || true",
            "pytest &",
            "pytest $(echo -q)",
            'pytest "$(echo -q)"',
            "pytest `echo -q`",
            "git status\necho hi",
            "cd a && cd b && pytest",
            "echo hi && pytest",
            "cd a b c && pytest",
            'pytest "unterminated',
            "&& pytest",
            "CI=1",
        ]
        for cmd in blocked:
            with self.subTest(cmd=cmd):
                self.assertIsNone(rewrite.plan_rewrite(cmd))

    def test_quoted_operators_and_escaped_chars(self) -> None:
        plan = rewrite.plan_rewrite(r'rg "a|b>c;d" src/foo\ bar.py')
        assert plan is not None
        self.assertEqual(plan.command_key, "rg")

        plan2 = rewrite.plan_rewrite("rg 'a && b' src/")
        assert plan2 is not None
        self.assertEqual(plan2.command_key, "rg")

    def test_disabled_commands(self) -> None:
        self.assertIsNone(rewrite.plan_rewrite("git diff", disabled_commands=["git diff"]))
        self.assertIsNone(rewrite.plan_rewrite("git diff", disabled_commands=["git"]))
        self.assertIsNone(rewrite.plan_rewrite("pytest", disabled_commands=["tests"]))
        self.assertIsNotNone(rewrite.plan_rewrite("git status", disabled_commands=["git diff"]))


if __name__ == "__main__":
    unittest.main()
