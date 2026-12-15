"""Tests for config, tokens, discover, and forecast."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from helpers import IsolatedCase

from promptsuite_estimate import config, discover, forecast, tokens


class ConfigTests(IsolatedCase):
    def test_paths_and_overrides(self) -> None:
        self.assertEqual(config.data_dir(), self.data)
        with mock.patch.dict(os.environ, {"PROMPTSUITE_ESTIMATE_HOME": ""}):
            with mock.patch.object(sys, "platform", "linux"):
                with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.root / "xdg")}):
                    self.assertEqual(config.data_dir(), self.root / "xdg" / "promptsuite-estimate")
                os.environ.pop("XDG_DATA_HOME", None)
                self.assertEqual(config.data_dir(), Path.home() / ".local" / "share" / "promptsuite-estimate")
            with mock.patch.object(sys, "platform", "win32"):
                with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "lad")}):
                    self.assertEqual(config.data_dir(), self.root / "lad" / "promptsuite-estimate")
                os.environ.pop("LOCALAPPDATA", None)
                self.assertEqual(
                    config.data_dir(), Path.home() / "AppData" / "Local" / "promptsuite-estimate"
                )

    def test_normalize_and_save_load(self) -> None:
        self.assertEqual(config.normalize("junk"), config.default_config())
        cfg = config.normalize(
            {
                "enabled": True,
                "preset": "strict",
                "advisory": "always",
                "context_window": 100000,
                "warn_pct": -5,
                "warn_turn": True,
                "repos": {
                    "r": {"preset": "relaxed", "enabled": False, "warn_input": 7, "bogus": 1},
                    "": {"preset": "strict"},
                    "empty": {"nothing": 1},
                    "bad": "x",
                },
            }
        )
        self.assertTrue(cfg["enabled"])
        self.assertEqual(cfg["preset"], "strict")
        self.assertIsNone(cfg["warn_pct"])
        self.assertIsNone(cfg["warn_turn"])
        self.assertEqual(cfg["repos"], {"r": {"preset": "relaxed", "enabled": False, "warn_input": 7}})
        path = config.save_config(cfg)
        self.assertEqual(config.load_config(), cfg)
        if sys.platform != "win32":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.data.stat().st_mode & 0o777, 0o700)
        path.write_text("{not json", encoding="utf-8")
        self.assertEqual(config.load_config(), config.default_config())
        self.assertEqual(config.load_config(self.root / "missing.json"), config.default_config())

    def test_atomic_write_cleans_up_on_failure(self) -> None:
        target = self.data / "x.txt"
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                config.atomic_write_text(target, "hi")
        self.assertEqual(list(self.data.glob(".promptsuite_estimate-*")), [])
        with mock.patch("os.replace", side_effect=OSError("boom")), mock.patch(
            "os.unlink", side_effect=OSError("again")
        ):
            with self.assertRaises(OSError):
                config.atomic_write_text(target, "hi")

    def test_detect_repo_and_env(self) -> None:
        (self.repo / "sub").mkdir()
        self.assertEqual(config.detect_repo(str(self.repo / "sub")), "myrepo")
        loose = self.root / "loose"
        loose.mkdir()
        self.assertEqual(config.detect_repo(str(loose)), "loose")
        with mock.patch.dict(os.environ, {"PROMPTSUITE_ESTIMATE": "0"}):
            self.assertIs(config.env_flag(), False)
        with mock.patch.dict(os.environ, {"PROMPTSUITE_ESTIMATE": "on"}):
            self.assertIs(config.env_flag(), True)
        with mock.patch.dict(os.environ, {"PROMPTSUITE_ESTIMATE": "maybe"}):
            self.assertIsNone(config.env_flag())

    def test_effective_config_presets_and_env(self) -> None:
        cfg = config.default_config()
        eff = config.effective_config(cfg)
        self.assertEqual(eff["thresholds"], {"fill": 70, "turn": 50_000, "fresh": 15_000})
        cfg["repos"]["r"] = {"preset": "strict", "warn_turn": 123, "advisory": "always"}
        eff = config.effective_config(cfg, repo="r")
        self.assertEqual(eff["thresholds"], {"fill": 55, "turn": 123, "fresh": 8_000})
        self.assertEqual(eff["advisory"], "always")
        with mock.patch.dict(os.environ, {"PROMPTSUITE_ESTIMATE": "1"}):
            self.assertTrue(config.effective_config(cfg)["enabled"])


class TokenTests(IsolatedCase):
    def test_estimates_by_content_type(self) -> None:
        self.assertEqual(tokens.estimate_tokens(""), 0)
        self.assertEqual(tokens.estimate_tokens("hello"), 1)
        self.assertGreater(tokens.estimate_tokens("你好世界"), 3)
        code = "def parse_user_id(self, rawValue):\n    return int(rawValue)  # 1,234.5\n"
        self.assertGreater(tokens.estimate_tokens(code), tokens.estimate_tokens("def parse"))
        self.assertGreater(tokens.estimate_tokens("a\n\nb"), tokens.estimate_tokens("a b"))
        self.assertGreater(tokens.estimate_tokens("a  b"), tokens.estimate_tokens("a\tb"))
        self.assertGreater(tokens.estimate_tokens('{"a":[1,2,{"b":null}]}'), 8)

    def test_calibration_factor_is_clamped(self) -> None:
        base = tokens.estimate_tokens("word " * 200)
        self.assertEqual(tokens.estimate_tokens("word " * 200, 10.0), round(base * 1.5))
        self.assertEqual(tokens.estimate_tokens("word " * 200, 0.01), round(base * 0.65))
        self.assertEqual(tokens.clamp_factor(1.2), 1.2)


class DiscoverTests(IsolatedCase):
    def test_repo_root_and_reads(self) -> None:
        sub = self.repo / "a" / "b"
        sub.mkdir(parents=True)
        self.assertEqual(discover.repo_root(sub), self.repo)
        loose = self.root / "loose"
        loose.mkdir()
        self.assertEqual(discover.repo_root(loose), loose)
        with mock.patch("os.getcwd", return_value=str(loose)):
            self.assertEqual(discover.repo_root(), loose)
        self.write("ok.txt", "hello world")
        self.write("bin.dat", "a\0b")
        self.write(".env", "SECRET=1")
        self.write(".env.local", "SECRET=1")
        self.write("k.pem", "key")
        self.assertEqual(discover.safe_read(self.repo, "ok.txt"), "hello world")
        self.assertEqual(discover.safe_read(self.repo, str(self.repo / "ok.txt")), "hello world")
        for bad in ("bin.dat", ".env", ".env.local", "k.pem", "missing", "../outside.txt", "."):
            self.assertIsNone(discover.safe_read(self.repo, bad), bad)
        self.assertIsNone(discover.read_capped(self.repo / "missing"))
        self.assertEqual(len(discover.read_capped(self.repo / "ok.txt", 4) or ""), 4)

    def test_symlink_escape_blocked(self) -> None:
        outside = self.root / "outside.txt"
        outside.write_text("secret", encoding="utf-8")
        link = self.repo / "link.txt"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        self.assertIsNone(discover.safe_read(self.repo, "link.txt"))
        pem = self.repo / "alias.txt"
        (self.root / "x.pem").write_text("k", encoding="utf-8")
        inside = self.write("real.pem", "k")
        pem.symlink_to(inside)
        self.assertIsNone(discover.safe_read(self.repo, "alias.txt"))

    def test_mentions_and_globs(self) -> None:
        text = "see @src/a.py, @src/a.py and email me@x.com or @b.md."
        self.assertEqual(discover.mentioned_paths(text), ["src/a.py", "b.md"])
        self.write("src/a.py", "x")
        self.write("src/b.py", "y")
        self.assertEqual(len(discover.glob_paths(self.repo, "src/*.py")), 2)
        self.assertEqual(discover.glob_paths(self.repo, "../*"), [])
        self.assertEqual(discover.glob_paths(self.repo, ""), [])
        self.assertEqual(discover.glob_paths(self.repo, str(self.repo / "*")), [])
        with mock.patch.object(discover, "MAX_GLOB_FILES", 1):
            self.assertEqual(len(discover.glob_paths(self.repo, "src/*.py")), 1)

    def test_file_tokens_budget(self) -> None:
        self.write("a.txt", "word " * 50)
        self.write("b.txt", "word " * 50)
        total, items = discover.file_tokens(self.repo, ["a.txt", "nope.txt", "b.txt"], 1.0)
        self.assertEqual(len(items), 2)
        self.assertEqual(total, sum(i["tokens"] for i in items))
        with mock.patch.object(discover, "MAX_TOTAL_BYTES", 10):
            total, items = discover.file_tokens(self.repo, ["a.txt", "b.txt"], 1.0)
            self.assertEqual(len(items), 1)

    def test_git_diff(self) -> None:
        git = subprocess.run(["git", "--version"], capture_output=True, check=False)
        if git.returncode != 0:
            self.skipTest("git unavailable")
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        self.write("f.txt", "one\n")
        subprocess.run(["git", "add", "f.txt"], cwd=self.repo, check=True)
        self.assertIn("+one", discover.git_diff(self.repo, staged=True))
        self.assertEqual(discover.git_diff(self.repo, staged=False), "")
        with mock.patch("subprocess.run", side_effect=OSError("no git")):
            self.assertEqual(discover.git_diff(self.repo, staged=True), "")

    def test_frontmatter(self) -> None:
        meta, body = discover.frontmatter("---\nname: 'x'\npaths:\n  - a/**\n  - b/*.py\n---\nbody\n")
        self.assertEqual(meta, {"name": "x", "paths": "a/**,b/*.py"})
        self.assertEqual(body, "body\n")
        self.assertEqual(discover.frontmatter("plain"), ({}, "plain"))
        self.assertEqual(discover.frontmatter("---\nnever closed"), ({}, "---\nnever closed"))
        self.assertEqual(discover.frontmatter("---\nk: v\n---"), ({"k": "v"}, ""))

    def test_claude_host_context(self) -> None:
        cdir = self.home / ".claude"
        self.write("CLAUDE.md", "project rules " * 10)
        self.write("CLAUDE.local.md", "local")
        self.write("sub/CLAUDE.md", "sub rules")
        self.write("CLAUDE.md", "global rules", base=cdir)
        self.write(".claude/rules/always.md", "always on rule")
        self.write(".claude/rules/py.md", "---\npaths:\n  - src/**/*.py\n---\npython only rule")
        self.write(".claude/rules/none.md", "---\npaths: [docs/**]\n---\nunused rule")
        self.write(".claude/skills/demo/SKILL.md", "---\nname: demo\ndescription: d\n---\nlong body " * 50)
        self.write("agents/a.md", "---\nname: ag\n---\nbody", base=cdir)
        self.write(".claude/agents/b.md", "---\nname: bg\n---\nbody")
        self.write(".claude/rules/bin.md", "a\0b")
        self.write(".mcp.json", json.dumps({"mcpServers": {"a": {}, "b": {}}}))
        self.write(".claude.json", json.dumps({"mcpServers": {"c": {}}}), base=self.home)
        sub = self.repo / "sub"
        items = discover.host_context("claude", self.repo, sub)
        names = [i["name"] for i in items]
        self.assertTrue(any(n.endswith("always.md") for n in names))
        self.assertFalse(any(n == "py.md" for n in names))
        self.assertFalse(any(n == "none.md" for n in names))
        self.assertIn("demo", names)
        mcp = [i for i in items if i["kind"] == "mcp"][0]
        self.assertEqual(mcp["tokens"], 3 * discover.MCP_SERVER_TOKENS)
        skill = [i for i in items if i["kind"] == "skill"][0]
        self.assertLess(skill["tokens"], 30)
        with_ref = discover.host_context("claude", self.repo, self.repo, referenced=["src/x/y.py"])
        self.assertTrue(any(i["name"] == "py.md" for i in with_ref))

    def test_copilot_host_context(self) -> None:
        self.write("AGENTS.md", "agents guide")
        self.write(".github/copilot-instructions.md", "copilot guide")
        self.write(".github/instructions/py.instructions.md", "---\napplyTo: '**/*.py'\n---\npy")
        self.write(".github/instructions/ts.instructions.md", "---\napplyTo: '**/*.ts'\n---\nts")
        self.write(".github/agents/x.md", "---\nname: x\n---\nbody")
        self.write("mcp-config.json", "{bad", base=self.home / ".copilot")
        items = discover.host_context("copilot", self.repo, self.repo, referenced=["a/b.py"])
        names = [Path(i["name"]).name for i in items]
        self.assertIn("py.instructions.md", names)
        self.assertNotIn("ts.instructions.md", names)
        self.assertIn("AGENTS.md", names)
        self.assertFalse(any(i["kind"] == "mcp" for i in items))
        self.write("mcp-config.json", json.dumps({"mcpServers": []}), base=self.home / ".copilot")
        self.assertFalse(any(i["kind"] == "mcp" for i in discover.host_context("copilot", self.repo, self.repo)))
        self.write("mcp-config.json", "[]", base=self.home / ".copilot")
        self.assertEqual(discover._count_mcp(self.home / ".copilot" / "mcp-config.json"), 0)


class ForecastTests(IsolatedCase):
    CAL = {"scope": "default", "n": 0, "token_factor": 1.0, "out_p20": 1.0, "out_p50": 1.0, "out_p80": 1.0}

    def test_classify(self) -> None:
        cases = {
            "why is the sky blue": "qa",
            "fix the crash": "debug",
            "please review this": "review",
            "refactor the module": "refactor",
            "plan the migration": "plan",
            "add a button": "edit",
        }
        for text, expected in cases.items():
            self.assertEqual(forecast.classify(text), expected, text)

    def test_output_range_effort_and_calibration(self) -> None:
        low = forecast.output_range("edit", "low", self.CAL)
        high = forecast.output_range("edit", "max", self.CAL)
        self.assertLess(low["mid"], high["mid"])
        self.assertLess(low["low"], low["mid"] + 1)
        cal = {**self.CAL, "n": 20, "out_p20": 0.8, "out_p50": 0.9, "out_p80": 0.7}
        r = forecast.output_range("qa", "medium", cal)
        self.assertLessEqual(r["low"], r["mid"] <= r["high"] and r["mid"])
        self.assertEqual(r["mid"], round(500 * 0.9))
        self.assertEqual(r["high"], r["mid"])

    def test_build_session_fill_vs_host_context(self) -> None:
        self.write("CLAUDE.md", "rules " * 20)
        self.write("src/a.py", "print('hi')\n" * 20)
        common = dict(host="claude", root=self.repo, cwd=self.repo, window=200_000, cal=self.CAL)
        rep = forecast.build("explain @src/a.py", **common)
        self.assertEqual(rep["input"]["cached_source"], "host-context")
        self.assertEqual(rep["input"]["cached"], rep["input"]["context"])
        self.assertGreater(rep["input"]["files"], 0)
        rep2 = forecast.build("fix it", session_fill=50_000, extra_text="diff " * 10, task="debug", effort="high", **common)
        self.assertEqual(rep2["input"]["cached"], 50_000)
        self.assertEqual(rep2["input"]["cached_source"], "session")
        self.assertGreater(rep2["input"]["diff"], 0)
        self.assertEqual(rep2["task"], "debug")
        self.assertEqual(rep2["turn"]["mid"], 50_000 + rep2["input"]["fresh"] + rep2["output"]["mid"])
        rep3 = forecast.build("see src/a.py", files=["src/a.py"], **common)
        self.assertGreater(rep3["input"]["files"], 0)

    def test_breaches_fmt_summary(self) -> None:
        common = dict(host="claude", root=self.repo, cwd=self.repo, window=1000, cal=self.CAL)
        rep = forecast.build("add a feature " * 5, session_fill=900, **common)
        found = forecast.breaches(rep, {"fill": 10, "turn": 10, "fresh": 10})
        self.assertEqual(len(found), 3)
        self.assertEqual(forecast.breaches(rep, {"fill": 10**6, "turn": 10**9, "fresh": 10**9}), [])
        self.assertEqual(forecast.fmt(12), "12")
        self.assertEqual(forecast.fmt(1500), "1.5K")
        self.assertEqual(forecast.fmt(2_500_000), "2.5M")
        self.assertIn("promptsuite-estimate: turn", forecast.summary(rep))

    def test_long_mention_and_oserror_do_not_crash_forecast(self) -> None:
        import tempfile
        from pathlib import Path
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            long_prompt = "check @" + ("a" * 400)
            rep = forecast.build(
                long_prompt,
                host="claude",
                root=root,
                cwd=root,
                window=config.DEFAULT_WINDOW,
                cal=self.CAL,
                mcp_tokens=discover.MCP_SERVER_TOKENS,
            )
            self.assertGreater(rep["input"]["prompt"], 0)
            with mock.patch.object(Path, "is_file", side_effect=OSError("boom")):
                self.assertEqual(forecast._resolve_mention(root, "normal.py"), "normal.py")
