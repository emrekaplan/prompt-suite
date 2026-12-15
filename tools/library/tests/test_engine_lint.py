"""Tests for declarative template rendering, variable analysis, and linting."""

from __future__ import annotations

import unittest

from promptsuite_library import engine, model


class TestEngineAndLint(unittest.TestCase):
    def test_render_defaults_conditionals_and_missing(self) -> None:
        tpl = model.parse_template(
            "---\n"
            "id: sample\n"
            "title: Sample\n"
            "description: Demo\n"
            "vars:\n"
            "  target:\n"
            "    required: true\n"
            "  tone: concise\n"
            "  extra:\n"
            "    description: Optional\n"
            "---\n"
            "Inspect {{target}} in {{tone}} style ({{lang|Python}}).\n"
            "\n"
            "{{#if extra}}\n"
            "Extra: {{extra}}\n"
            "{{/if}}\n",
            scope="user",
            source="sample.md",
        )
        self.assertEqual(engine.required_variables(tpl), ["target"])
        self.assertEqual(engine.estimate_tokens(""), 0)
        self.assertGreater(engine.estimate_tokens(tpl.body), 0)

        out1 = engine.render_template(tpl, {"target": "app.py"})
        self.assertIn("Inspect app.py in concise style (Python).", out1)
        self.assertNotIn("Extra:", out1)

        out2 = engine.render_template(tpl, {"target": "app.py", "extra": "watch concurrency", "lang": "Go"})
        self.assertIn("Inspect app.py in concise style (Go).", out2)
        self.assertIn("Extra: watch concurrency", out2)

        with self.assertRaises(engine.RenderError) as ctx:
            engine.render_template(tpl, {})
        self.assertIn("target", str(ctx.exception))

        # Implicit required var (not declared in frontmatter, not guarded by #if)
        imp = model.parse_template("---\nid: imp\n---\nFix {{file}} now.\n", scope="user", source="imp.md")
        self.assertEqual(engine.required_variables(imp), ["file"])
        with self.assertRaises(engine.RenderError):
            engine.render_template(imp, {})

    def test_syntax_errors_and_lint(self) -> None:
        # Unbalanced / invalid tokens in render
        for bad_body in (
            "{{/if}}",
            "{{#if x}}open",
            "{{#if 123}}x{{/if}}",
            "{{bad name}}",
            "{{123|def}}",
        ):
            t = model.Template(id="bad", title="Bad", description="", body=bad_body, scope="user", source="bad.md")
            with self.assertRaises(engine.RenderError):
                engine.render_template(t, {"x": "1"})
            issues = engine.lint_template(t)
            self.assertTrue(any(i.severity == "error" for i in issues))
            # required_variables ignores broken expressions cleanly
            self.assertIsInstance(engine.required_variables(t), list)

        # Empty body, missing description, undeclared var, unused var, token budget
        noisy = model.Template(
            id="noisy",
            title="Noisy",
            description="",
            body="Use {{undeclared}} " + ("word " * 80),
            scope="user",
            vars={"unused": model.VarSpec(name="unused")},
            source="noisy.md",
        )
        codes = {i.code for i in engine.lint_template(noisy, max_tokens=20)}
        self.assertEqual(codes, {"missing-description", "undeclared-var", "unused-var", "token-budget"})

        empty = model.Template(id="empty", title="Empty", description="ok", body="   ", scope="user", source="e.md")
        self.assertIn("empty-body", {i.code for i in engine.lint_template(empty)})
        ok = model.Template(id="ok", title="Ok", description="ok", body="short text\n", scope="user", source="ok.md")
        self.assertEqual(engine.lint_template(ok, max_tokens=500), [])


if __name__ == "__main__":
    unittest.main()
