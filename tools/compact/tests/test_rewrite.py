"""Tests for conservative PreToolUse command rewriting."""

from __future__ import annotations

import os
import shlex
import unittest

from promptsuite_compact import rewrite
from promptsuite_compact.launcher import module_argv

W = shlex.join(module_argv("promptsuite_compact", "run", "--"))  # what the hook writes (no exe)


class TestRewrite(unittest.TestCase):
    def test_allowlisted_commands(self) -> None:
        cases = [
            ("git status", "git status", "git", W + " git status"),
            ("git -C repo diff --stat", "git diff", "git", W + " git -C repo diff --stat"),
            ("git --no-pager log -n 10", "git log", "git", W + " git --no-pager log -n 10"),
            ("pytest -q tests/", "pytest", "tests", W + " pytest -q tests/"),
            ("python3 -m pytest", "pytest", "tests", W + " python3 -m pytest"),
            ("python -m unittest discover", "unittest", "tests", W + " python -m unittest discover"),
            ("npm test", "npm test", "tests", W + " npm test"),
            ("pnpm run test", "pnpm test", "tests", W + " pnpm run test"),
            ("yarn build", "yarn build", "build", W + " yarn build"),
            ("npm run build", "npm build", "build", W + " npm run build"),
            ("npx vitest run", "vitest", "tests", W + " npx vitest run"),
            ("jest", "jest", "tests", W + " jest"),
            ("npx eslint src/", "eslint", "lint", W + " npx eslint src/"),
            ("npx tsc --noEmit", "tsc", "lint", W + " npx tsc --noEmit"),
            ("go test ./...", "go test", "tests", W + " go test ./..."),
            ("cargo test", "cargo test", "tests", W + " cargo test"),
            ("cargo clippy", "cargo clippy", "build", W + " cargo clippy"),
            ("rg foo src/", "rg", "search", W + " rg foo src/"),
            ("grep -rn foo src/", "grep", "search", W + " grep -rn foo src/"),
            ("ls -la", "ls", "search", W + " ls -la"),
            ("find src -name '*.py'", "find", "search", W + " find src -name '*.py'"),
            ("ruff check .", "ruff", "lint", W + " ruff check ."),
            ("mypy promptsuite_compact", "mypy", "lint", W + " mypy promptsuite_compact"),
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
        plan = rewrite.plan_rewrite("cd tools/compact && CI=1 FORCE_COLOR=0 pytest -q")
        assert plan is not None
        self.assertEqual(plan.command_key, "pytest")
        self.assertEqual(plan.rewritten, "cd tools/compact && CI=1 FORCE_COLOR=0 " + W + " pytest -q")

        plan2 = rewrite.plan_rewrite("CI=1 go test ./...")
        assert plan2 is not None
        self.assertEqual(plan2.rewritten, "CI=1 " + W + " go test ./...")

        plan3 = rewrite.plan_rewrite('FOO="a b" pytest -q')
        assert plan3 is not None
        self.assertEqual(plan3.rewritten, "FOO='a b' " + W + " pytest -q")

    def test_unsafe_or_disallowed_commands_not_rewritten(self) -> None:
        blocked = [
            "",
            "   ",
            W + " pytest",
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
            "pytest $FLAGS",
            'rg "$PAT" src/',
            "pytest tests/*.py",
            "ls ~/src",
            "pytest -q # note",
            "ls src/[a-z].py",
            "FOO=$BAR pytest",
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

    def test_quoted_operators(self) -> None:
        plan = rewrite.plan_rewrite('rg "a|b>c;d" src/foo.py')
        assert plan is not None
        self.assertEqual(plan.command_key, "rg")

        plan2 = rewrite.plan_rewrite("rg 'a && b' src/")
        assert plan2 is not None
        self.assertEqual(plan2.command_key, "rg")

    @unittest.skipIf(os.name == "nt", "backslash is a path separator on Windows; never rewritten there")
    def test_escaped_chars_posix(self) -> None:
        plan = rewrite.plan_rewrite(r"rg 'a|b' src/foo\ bar.py")
        assert plan is not None
        self.assertEqual(plan.command_key, "rg")

    @unittest.skipUnless(os.name == "nt", "Windows-only guard")
    def test_backslash_not_rewritten_on_windows(self) -> None:
        self.assertIsNone(rewrite.plan_rewrite(r"rg a src\foo.py"))

    def test_disabled_commands(self) -> None:
        self.assertIsNone(rewrite.plan_rewrite("git diff", disabled_commands=["git diff"]))
        self.assertIsNone(rewrite.plan_rewrite("git diff", disabled_commands=["git"]))
        self.assertIsNone(rewrite.plan_rewrite("pytest", disabled_commands=["tests"]))
        self.assertIsNotNone(rewrite.plan_rewrite("git status", disabled_commands=["git diff"]))

    def test_windows_backslash_commands_not_rewritten(self) -> None:
        from unittest import mock

        with mock.patch.object(rewrite.os, "name", "nt"):
            self.assertIsNone(rewrite.plan_rewrite(r"pytest tests\a.py"))


if __name__ == "__main__":
    unittest.main()
