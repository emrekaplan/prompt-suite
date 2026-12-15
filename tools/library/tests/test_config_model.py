"""Tests for config paths, atomic writes, and template frontmatter parsing/serialization."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from promptsuite_library import config, model


class TestConfigAndModel(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(
            os.environ,
            {"PROMPTSUITE_LIBRARY_HOME": os.path.join(self.tmp.name, "data")},
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_paths_and_config_roundtrip(self) -> None:
        with mock.patch.dict(os.environ, {"PROMPTSUITE_LIBRARY_HOME": ""}, clear=False):
            with mock.patch.object(sys, "platform", "linux"), mock.patch.dict(
                os.environ, {"XDG_DATA_HOME": self.tmp.name}, clear=False
            ):
                self.assertEqual(config.data_dir(), Path(self.tmp.name) / "promptsuite-library")
            with mock.patch.object(sys, "platform", "win32"), mock.patch.dict(
                os.environ, {"LOCALAPPDATA": self.tmp.name}, clear=False
            ):
                self.assertEqual(config.data_dir(), Path(self.tmp.name) / "promptsuite-library")

        # Project discovery stops at git root
        repo = Path(self.tmp.name) / "repo"
        sub = repo / "src" / "pkg"
        sub.mkdir(parents=True)
        (repo / ".git").mkdir()
        self.assertIsNone(config.find_project_dir(str(sub)))
        self.assertEqual(config.project_root(str(sub)), repo.resolve())
        (repo / ".promptsuite-library").mkdir()
        self.assertEqual(config.find_project_dir(str(sub)), (repo / ".promptsuite-library").resolve())

        no_git = Path(self.tmp.name) / "plain"
        no_git.mkdir()
        self.assertIsNone(config.find_project_dir(str(no_git)))
        self.assertEqual(config.project_root(str(no_git)), no_git.resolve())
        self.assertEqual(config.claude_skills_dir("project", str(sub)), repo.resolve() / ".claude" / "skills")
        self.assertEqual(config.copilot_prompts_dir("project", str(sub)), repo.resolve() / ".github" / "prompts")

        # Config load/save & invalid JSON fallback
        self.assertEqual(config.load_config()["prefix"], "pl-")
        cfg = {"prefix": "my-", "include_builtins": False, "default_max_tokens": 500}
        config.save_config(cfg)
        loaded = config.load_config()
        self.assertEqual(loaded["prefix"], "my-")
        self.assertFalse(loaded["include_builtins"])
        self.assertEqual(loaded["default_max_tokens"], 500)
        config.config_path().write_text("{broken", encoding="utf-8")
        self.assertEqual(config.load_config()["prefix"], "pl-")
        config.config_path().write_text("{}", encoding="utf-8")
        self.assertEqual(config.load_config()["prefix"], "pl-")
        config.config_path().write_text("[]", encoding="utf-8")
        self.assertEqual(config.load_config()["prefix"], "pl-")

        # atomic_write_text cleanup on failure + mode chmod
        p = Path(self.tmp.name) / "mode.txt"
        config.atomic_write_text(p, "hi", mode=0o600)
        self.assertEqual(p.read_text(encoding="utf-8"), "hi")
        with mock.patch("os.replace", side_effect=OSError("fail")):
            with self.assertRaises(OSError):
                config.atomic_write_text(Path(self.tmp.name) / "bad.txt", "x")

    def test_frontmatter_parse_serialize_and_errors(self) -> None:
        raw = (
            "---\n"
            "# top-level comment\n"
            "\n"
            "id: demo-tpl\n"
            'title: "Demo: A \\"Quoted\\" Title"\n'
            "description: 'Single quoted desc'\n"
            "tags:\n"
            "  - review\n"
            "  - security\n"
            "version: 2\n"
            "vars:\n"
            "  # comment inside vars\n"
            '  simple: "default val"\n'
            "  detailed:\n"
            "    # comment inside detail\n"
            "    required: true\n"
            "    default: fallback\n"
            '    description: "Needs: quoting"\n'
            "  after_detailed: next\n"
            "---\n"
            "\n"
            "Hello {{simple}} {{detailed}} {{after_detailed}}\n"
        )
        tpl = model.parse_template(raw, scope="user", source="demo.md")
        self.assertEqual(tpl.id, "demo-tpl")
        self.assertEqual(tpl.title, 'Demo: A "Quoted" Title')
        self.assertEqual(tpl.description, "Single quoted desc")
        self.assertEqual(tpl.tags, ("review", "security"))
        self.assertEqual(tpl.version, 2)
        self.assertEqual(tpl.vars["simple"].default, "default val")
        self.assertTrue(tpl.vars["detailed"].required)
        self.assertEqual(len(tpl.content_hash), 16)

        # Round-trip serialization
        serialized = model.serialize_template(tpl)
        reparsed = model.parse_template(serialized, scope="user", source="demo.md")
        self.assertEqual(reparsed.id, tpl.id)
        self.assertEqual(reparsed.title, tpl.title)
        self.assertEqual(reparsed.vars["detailed"].description, tpl.vars["detailed"].description)

        # Single tag scalar, empty inline list, empty string quoting
        single_tag = model.parse_template("---\nid: t1\ntags: solo\n---\nbody\n", scope="user", source="t1.md")
        self.assertEqual(single_tag.tags, ("solo",))
        empty_tag = model.parse_template("---\nid: t2\ntags: []\n---\nbody\n", scope="user", source="t2.md")
        self.assertEqual(empty_tag.tags, ())
        self.assertIn('description: ""', model.serialize_template(empty_tag))

        # Parse errors
        bad_cases = [
            "no frontmatter",
            "---\nid: a\nmissing close",
            "---\n  bad_indent: 1\n---\nbody",
            "---\nno_colon_here\n---\nbody",
            "---\nid: a\nvars: bad\n---\nbody",
            "---\nid: a\nvars:\n    deep: 1\n---\nbody",
            "---\nid: a\nvars:\n  no_colon\n---\nbody",
            "---\nid: a\nvars:\n  x:\n    bad_sub\n---\nbody",
            "---\nid: BAD ID!\n---\nbody",
            "---\nid: a\nversion: abc\n---\nbody",
            "---\nid: a\nversion: 0\n---\nbody",
            "---\nid: a\nvars:\n  123bad: x\n---\nbody",
        ]
        for bad in bad_cases:
            with self.subTest(bad=bad[:30]):
                with self.assertRaises(model.TemplateParseError):
                    model.parse_template(bad, scope="user", source="bad.md")

    def test_prefix_validation_and_normalization(self) -> None:
        from promptsuite_library import config

        self.assertEqual(config.validate_prefix(" pl- "), "pl-")
        self.assertEqual(config.validate_prefix("a"), "a")
        for bad in ("../evil", "/abs", "UPPER", "", "a" * 17, "bad prefix"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    config.validate_prefix(bad)
        self.assertEqual(config._normalize_config({"prefix": "../../evil"})["prefix"], config.DEFAULT_PREFIX)


if __name__ == "__main__":
    unittest.main()
