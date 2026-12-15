"""Tests for deterministic command-output compactors."""

from __future__ import annotations

import unittest

from promptsuite_compact import filters


class TestFilters(unittest.TestCase):
    def test_empty_and_generic(self) -> None:
        self.assertEqual(filters.compact_command_output("").text, "")
        raw = "\x1b[32mhello\x1b[0m\r\nprogress 10%\rprogress 100%\r\ndup\ndup\ndup\ndup\n\n\n\nend\n"
        res = filters.compact_command_output(raw, "generic", max_lines=50)
        self.assertNotIn("\x1b[", res.text)
        self.assertIn("progress 100%", res.text)
        self.assertNotIn("progress 10%", res.text)
        self.assertIn("dup  (x4)", res.text)
        self.assertTrue(res.text.endswith("\n"))

        # Head+tail truncation (both normal and small max_lines <= 4)
        many = "\n".join(f"line {i}" for i in range(40))
        res_small = filters.compact_command_output(many, "generic", max_lines=10)
        self.assertIn("lines omitted", res_small.text)
        res_tiny = filters.compact_command_output(many, "generic", max_lines=3)
        self.assertEqual(len(res_tiny.text.splitlines()), 3)

        # Bare CR empty line edge case
        self.assertEqual(filters.collapse_carriage_returns("\r\r"), "")

    def test_git_status_diff_log(self) -> None:
        status_raw = (
            "On branch main\n"
            "Changes not staged for commit:\n"
            '  (use "git add <file>..." to update what will be committed)\n'
            '  (use "git restore <file>..." to discard changes in working directory)\n'
            "\tmodified:   src/app.py\n"
            "Untracked files:\n"
            '  (use "git add <file>..." to include in what will be committed)\n'
            "\tnotes.txt\n"
            "no changes added to commit (use \"git add\" and/or \"git commit -a\")\n"
        )
        res = filters.compact_command_output(status_raw, "git status")
        self.assertNotIn('(use "git ', res.text)
        self.assertIn("modified:   src/app.py", res.text)
        self.assertIn("notes.txt", res.text)

        diff_raw = (
            "diff --git a/package-lock.json b/package-lock.json\n"
            "index 111..222 100644\n"
            "+huge lockfile line\n"
            "diff --git a/app.py b/app.py\n"
            "--- a/app.py\n"
            "+++ b/app.py\n"
            "@@ -1,6 +1,6 @@\n"
            " ctx1\n"
            " ctx2\n"
            " ctx3\n"
            " ctx4\n"
            "-old\n"
            "+" + ("x" * 350) + "\n"
        )
        dres = filters.compact_command_output(diff_raw, "git diff")
        self.assertIn("lockfile diff omitted", dres.text)
        self.assertNotIn("huge lockfile line", dres.text)
        self.assertNotIn("ctx4", dres.text)
        self.assertIn("chars)", dres.text)

        log_raw = (
            "commit abcdef1234567890\n"
            "Merge: 111 222\n"
            "Author: Jane Doe <jane@example.com>\n"
            "Date:   Tue Dec 9 10:00:00 2026 -0800\n"
            "\n"
            "    feat: add compact module\n"
            "    extra body line\n"
            "\n"
            "commit 9876543210abcdef\n"
            "Author: Jane\n"
            "Date:   Mon Dec 8 09:00:00 2026 -0800\n"
            "\n"
            "    fix: edge case\n"
        )
        lres = filters.compact_command_output(log_raw, "git log")
        self.assertIn("abcdef12", lres.text)
        self.assertIn("feat: add compact module", lres.text)
        self.assertNotIn("extra body line", lres.text)
        # Oneline log falls back to generic
        oneline = filters.compact_command_output("abc123 feat: hi\ndef456 fix: bye\n", "git log")
        self.assertIn("abc123 feat: hi", oneline.text)

    def test_test_runners(self) -> None:
        pytest_raw = (
            "platform linux -- Python 3.13\n"
            "rootdir: /repo\n"
            "collecting ... collected 5 items\n"
            "test_a.py::test_1 PASSED [ 20%]\n"
            ".... [ 80%]\n"
            "=== FAILURES ===\n"
            "def test_bad(): assert 1 == 2\n"
            "1 failed, 4 passed in 0.2s\n"
        )
        pres = filters.compact_command_output(pytest_raw, "pytest")
        self.assertNotIn("platform linux", pres.text)
        self.assertIn("passing output lines collapsed", pres.text)
        self.assertIn("assert 1 == 2", pres.text)

        ut_raw = "test_a (T) ... ok\n...\nFAILED (failures=1)\n"
        ures = filters.compact_command_output(ut_raw, "unittest")
        self.assertIn("passing test lines collapsed", ures.text)
        self.assertIn("FAILED", ures.text)

        js_raw = "> pkg@1.0.0 test\nRUN  v2.0\nPASS src/a.test.ts\n✓ works\nFAIL src/b.test.ts\n"
        jres = filters.compact_command_output(js_raw, "npm test")
        self.assertIn("passing test lines collapsed", jres.text)
        self.assertIn("FAIL src/b.test.ts", jres.text)

        go_raw = "=== RUN   TestA\n--- PASS: TestA (0.00s)\n--- FAIL: TestB (0.01s)\nFAIL\tpkg\n"
        gres = filters.compact_command_output(go_raw, "go test")
        self.assertIn("passing go tests collapsed", gres.text)
        self.assertIn("--- FAIL: TestB", gres.text)

        cargo_raw = "Compiling foo v0.1\ntest a ... ok\ntest b ... FAILED\n"
        cres = filters.compact_command_output(cargo_raw, "cargo test")
        self.assertNotIn("Compiling foo", cres.text)
        self.assertIn("passing cargo tests collapsed", cres.text)
        self.assertIn("test b ... FAILED", cres.text)

    def test_search_listing_lint_build(self) -> None:
        rg_lines = [f"src/a.py:{i}:match text " + ("z" * 200 if i == 1 else str(i)) for i in range(1, 20)]
        rg_lines.append("src/b.py:2:single hit")
        rg_lines.append("summary note")
        rres = filters.compact_command_output("\n".join(rg_lines), "rg")
        self.assertIn("src/a.py (19 matches):", rres.text)
        self.assertIn("src/b.py (1 matches):", rres.text)
        self.assertIn("(+4 more matches)", rres.text)
        self.assertIn("...", rres.text)
        # Non-matching format falls back to generic; trailing blank lines stripped
        self.assertEqual(filters.compact_command_output("plain output\n\n\n", "grep").text, "plain output\n")

        ls_raw = (
            "total 24\n"
            "drwxr-xr-x 2 user staff 64 Dec 9 10:00 docs\n"
            "lrwxr-xr-x 1 user staff 10 Dec 9 10:00 link -> docs\n"
            "-rw-r--r-- 1 user staff 512 Dec 9 10:00 README.md\n"
            "plain_entry\n"
        )
        lsres = filters.compact_command_output(ls_raw, "ls")
        self.assertNotIn("total 24", lsres.text)
        self.assertIn("d      64 docs", lsres.text)
        self.assertIn("l      10 link -> docs", lsres.text)
        self.assertIn("-     512 README.md", lsres.text)
        self.assertIn("plain_entry", lsres.text)

        lint_raw = (
            "src/a.py:10: F401 unused\n"
            "\n"
            "src/a.py:10: F401 unused\n"
            "help: Remove unused import\n"
            "See https://docs.astral.sh/ruff\n"
            "Found 1 error.\n"
        )
        lires = filters.compact_command_output(lint_raw, "ruff")
        self.assertEqual(lires.text.count("F401 unused"), 1)
        self.assertNotIn("help:", lires.text)

        build_raw = "Downloading crate\nCompiling a\nCompiling b\nerror[E0308]: mismatch\n"
        bres = filters.compact_command_output(build_raw, "cargo build")
        self.assertIn("3 build progress lines collapsed", bres.text)
        self.assertIn("error[E0308]", bres.text)


if __name__ == "__main__":
    unittest.main()
