"""Tests for deterministic user prompt and pasted-blob compaction."""

from __future__ import annotations

import json
import unittest

from promptsuite_compact import text as text_mod


class TestTextCompaction(unittest.TestCase):
    def test_empty_and_invalid_preset(self) -> None:
        self.assertEqual(text_mod.compact_text("").text, "")
        with self.assertRaises(ValueError):
            text_mod.compact_text("hi", preset="turbo")

    def test_safe_vs_balanced_vs_aggressive_prose_and_protection(self) -> None:
        prompt = (
            "Hi there, could you please take a look at `src/app.py` and ./config/main.yaml "
            "using --dry-run in order to fix \"in order to\" and https://example.com/in-order-to? "
            "Basically, I think that thank you so much!"
        )
        safe = text_mod.compact_text(prompt, preset="safe")
        self.assertIn("Hi there, could you please", safe.text)

        bal = text_mod.compact_text(prompt, preset="balanced")
        self.assertNotIn("Hi there, could you please", bal.text)
        self.assertIn("Inspect `src/app.py`", bal.text)
        self.assertIn("./config/main.yaml", bal.text)
        self.assertIn("--dry-run", bal.text)
        # Quoted string and URL must remain untouched!
        self.assertIn('"in order to"', bal.text)
        self.assertIn("https://example.com/in-order-to?", bal.text)
        # Outside quotes, phrase shortened
        self.assertIn("to fix", bal.text)

        agg = text_mod.compact_text(prompt, preset="aggressive")
        self.assertNotIn("Basically", agg.text)
        self.assertNotIn("thank you", agg.text.lower())
        self.assertIn('"in order to"', agg.text)

    def test_source_code_fence_preserved_verbatim(self) -> None:
        code = "```python\ndef foo():\n    # in order to test\n    return 'could you please'\n```"
        prompt = f"Could you please check this:\n\n{code}\n"
        res = text_mod.compact_text(prompt, preset="aggressive")
        self.assertIn(code, res.text)

    def test_pasted_stack_trace_log_diff_and_json(self) -> None:
        trace = "\n".join(
            [
                "Traceback (most recent call last):",
                '  File "/app/main.py", line 10, in run',
                '  File "/usr/lib/python3.13/site-packages/a.py", line 1, in x',
                '  File "/usr/lib/python3.13/site-packages/b.py", line 2, in y',
                '  File "/usr/lib/python3.13/site-packages/c.py", line 3, in z',
                '  File "/usr/lib/python3.13/site-packages/d.py", line 4, in w',
                '  File "/app/handler.py", line 42, in handle',
                "ValueError: boom",
            ]
        )
        tres = text_mod.compact_text(f"Fix this crash:\n\n{trace}", preset="safe")
        self.assertIn("library/runtime frames omitted", tres.text)
        self.assertIn("/app/handler.py", tres.text)
        self.assertIn("ValueError: boom", tres.text)

        # Also test small library run (<3 frames kept intact)
        short_trace = "\n".join(
            [
                "Traceback (most recent call last):",
                '  File "/app/a.py", line 1, in a',
                '  File "/usr/lib/python3.13/site-packages/x.py", line 2, in x',
                '  File "/app/b.py", line 3, in b',
                "KeyError: k",
            ]
        )
        self.assertIn("site-packages/x.py", text_mod.compact_text(short_trace, preset="safe").text)

        # Log dump inside a ```log``` fence
        log_lines = [
            f"2026-12-09T10:00:0{i}Z INFO starting worker" for i in range(5)
        ] + [
            "2026-12-09T10:00:06Z DEBUG noisy detail",
            "2026-12-09T10:00:07Z ERROR connection refused",
        ]
        fenced_log = "```log\n" + "\n".join(log_lines) + "\n```"
        lres = text_mod.compact_text(fenced_log, preset="aggressive")
        self.assertIn("(x5)", lres.text)
        self.assertNotIn("DEBUG noisy detail", lres.text)
        self.assertIn("ERROR connection refused", lres.text)

        # Unified diff blob
        diff_blob = "\n".join(
            [
                "diff --git a/x.py b/x.py",
                "--- a/x.py",
                "+++ b/x.py",
                "@@ -1,6 +1,6 @@",
                " ctx1",
                " ctx2",
                " ctx3",
                " ctx4",
                "-old",
                "+new",
            ]
        )
        dres = text_mod.compact_text(diff_blob, preset="safe")
        self.assertNotIn("ctx4", dres.text)
        self.assertIn("+new", dres.text)

        # Large JSON blob (with both long and short arrays) + long invalid JSON fallback
        big_json = json.dumps({"items": list(range(20)), "small": [1, 2], "note": "a" * 300}, indent=2)
        jres = text_mod.compact_text(big_json, preset="balanced")
        self.assertIn("more items", jres.text)
        self.assertIn('"small":[1,2]', jres.text)
        self.assertIn("chars)", jres.text)
        self.assertLess(len(jres.text), len(big_json))
        bad_json = "{" + ("not valid json " * 15) + "}"
        self.assertIn("not valid json", text_mod.compact_text(bad_json, preset="safe").text)

        # Multiline prose with list items preserved
        ml = "- keep bullet item in order to stay clean\nCould you please inspect this file."
        mres = text_mod.compact_text(ml, preset="balanced")
        self.assertIn("- keep bullet item in order to stay clean", mres.text)
        self.assertIn("Inspect this file.", mres.text)

        # Filler-only paragraph falls back instead of becoming empty
        self.assertTrue(text_mod.compact_text("Please thanks!", preset="aggressive").text.strip())


if __name__ == "__main__":
    unittest.main()
