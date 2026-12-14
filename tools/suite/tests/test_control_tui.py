"""Tests for the Mission Control TUI state machine and its two front ends."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from _helpers import FakeProc, wait_idle

from prompt_suite.control import jobs, tui

PAYLOAD = {
    "default_days": 7,
    "tools": {
        "router": {"installed": True, "version": "1", "enabled": None},
        "shield": {"installed": False, "version": None, "enabled": False},
        "compact": {"installed": True, "version": "1", "enabled": True},
    },
    "windows": {
        "7": {
            "days": 7,
            "kpis": {"tokens_used": 1, "tokens_saved": 2, "prompts": 3, "shield_events": 4, "estimates": 5},
        }
    },
}
FEED = {
    "in_flight": [{"tool": "telemetry", "id": "abc", "client": "claude", "since": "t", "model": "m", "tokens": 1}],
    "feed": [{"ts": "t", "tool": "shield", "kind": "block", "detail": "secret", "tokens": 0}],
}


def make(started: list | None = None) -> tui.Tui:
    runner = jobs.JobRunner(popen=lambda argv, **k: (started.append(argv), FakeProc(["ok"]))[1] if started is not None else FakeProc(["ok"]))
    return tui.Tui(runner, loader=lambda days: PAYLOAD, feed=lambda: FEED)


class TestTui(unittest.TestCase):
    def test_screens_render(self) -> None:
        t = make()
        self.assertIn("(press r to load)", "\n".join(t.render(80, 20)))
        t.refresh()
        text = "\n".join(t.render(80, 20))
        self.assertIn("router", text)
        self.assertIn("used=1", text)
        for key, needle in (("2", "In flight"), ("3", "install"), ("4", "compact.preset"), ("5", "No job has run")):
            t.handle_key(key)
            self.assertIn(needle, "\n".join(t.render(100, 40)))
        t.handle_key("TAB")
        self.assertEqual(t.screen, 0)
        self.assertEqual(len(t.render(20, 5)), 5)

    def test_refresh_failure_and_empty_activity(self) -> None:
        def bad(days: int) -> dict:
            raise OSError("disk")

        t = tui.Tui(jobs.JobRunner(), loader=bad, feed=lambda: {"in_flight": [], "feed": []})
        t.refresh()
        self.assertIn("refresh failed", t.message)
        t.handle_key("2")
        self.assertIn("(none)", "\n".join(t.render()))

    def test_navigation_help_cancel_refresh(self) -> None:
        t = make()
        t.handle_key("3")
        t.handle_key("j")
        t.handle_key("DOWN")
        self.assertEqual(t.cursor, 2)
        t.handle_key("k")
        t.handle_key("UP")
        t.handle_key("UP")
        self.assertEqual(t.cursor, 0)
        t.handle_key("?")
        self.assertIn("quit", "\n".join(t.render(200, 40)))
        t.handle_key("r")
        self.assertEqual(t.message, "refreshed")
        t.handle_key("c")
        self.assertEqual(t.message, "no job is running")
        t.handle_key("x")  # unknown key is ignored
        t.handle_key("ENTER")  # screen 3 -> actions; enter runs install
        self.assertTrue(t.handle_key("2"))
        t.handle_key("ENTER")
        self.assertEqual(t.message, "nothing to run here")
        self.assertFalse(t.handle_key("q"))

    def test_actions_run_preview_and_confirm(self) -> None:
        started: list[list[str]] = []
        t = make(started)
        t.handle_key("3")
        t.handle_key("p")
        self.assertIn("--dry-run", started[-1])
        self.assertEqual(SCREENS_JOB, tui.SCREENS[t.screen])
        self._wait(t)
        t.handle_key("3")
        t.cursor = 4  # on
        t.handle_key("p")
        self.assertEqual(t.message, "this action has no dry-run preview")
        t.handle_key("ENTER")
        self._wait(t)
        t.handle_key("1")
        t.handle_key("p")
        self.assertIn("Actions screen", t.message)

        t.handle_key("3")
        t.cursor = 6  # uninstall
        t.handle_key("ENTER")
        self.assertIsNotNone(t.prompt)
        t.handle_key("n")
        t.handle_key("BACKSPACE")
        t.handle_key("n")
        t.handle_key("ENTER")
        self.assertEqual(t.message, "uninstall cancelled")
        t.handle_key("ENTER")
        t.handle_key("y")
        t.handle_key("ENTER")
        self.assertIn("uninstall", started[-1])
        self._wait(t)

        t.handle_key("3")
        t.cursor = 7  # purge
        t.handle_key("ENTER")
        for ch in "DELETE":
            t.handle_key(ch)
        t.handle_key("ENTER")
        self.assertIn("--purge", started[-1])
        self._wait(t)
        t.handle_key("3")
        t.cursor = 7
        t.handle_key("ENTER")
        t.handle_key("ESC")
        self.assertEqual(t.message, "cancelled")
        t.handle_key("ENTER")
        t.handle_key("\t")  # ignored (not a printable single char handled as text)
        t.handle_key("ESC")
        t.handle_key("ENTER")
        t.handle_key("x")
        t.handle_key("ENTER")  # wrong purge confirmation -> ActionError message
        self.assertIn("DELETE", t.message)

    def _wait(self, t: tui.Tui) -> None:
        wait_idle(t.runner)

    def test_config_screen(self) -> None:
        started: list[list[str]] = []
        t = make(started)
        t.handle_key("4")
        with mock.patch("shutil.which", side_effect=lambda n: f"/bin/{n}"):
            t.handle_key("ENTER")  # compact.preset -> first option
            self._wait(t)
            t.handle_key("4")
            t.handle_key("ENTER")  # cycles
            self._wait(t)
            self.assertEqual(started[-1][-1], "balanced")
            t.handle_key("4")
            t.cursor = t.config_keys.index("estimate.warn_pct")
            t.handle_key("ENTER")
            t.handle_key("9")
            t.handle_key("0")
            t.handle_key("ENTER")
            self._wait(t)
            self.assertEqual(started[-1][-2:], ["warn-pct", "90"])
            t.handle_key("4")
            t.cursor = t.config_keys.index("library.sync_apply")
            t.handle_key("ENTER")
            self._wait(t)
            self.assertEqual(started[-1][-2:], ["sync", "--apply"])
        t.handle_key("4")
        with mock.patch("shutil.which", return_value=None):
            t.handle_key("ENTER")
        self.assertIn("not installed", t.message)

    def test_busy_job_message(self) -> None:
        runner = jobs.JobRunner(popen=lambda *a, **k: FakeProc([], block=True))
        t = tui.Tui(runner, loader=lambda d: PAYLOAD, feed=lambda: FEED)
        t.handle_key("3")
        t.handle_key("ENTER")
        t.handle_key("3")
        t.handle_key("ENTER")
        self.assertIn("already running", t.message)
        t.handle_key("c")
        self.assertEqual(t.message, "cancelling job")
        self._wait(t)


SCREENS_JOB = "Job"


class FakeScreen:
    def __init__(self, keys: list[int]) -> None:
        self.keys = list(keys)
        self.drawn: list[str] = []
        self.timeout_ms = 0

    def timeout(self, ms: int) -> None:
        self.timeout_ms = ms

    def getmaxyx(self) -> tuple[int, int]:
        return (24, 80)

    def erase(self) -> None:
        pass

    def addstr(self, row: int, col: int, text: str) -> None:
        self.drawn.append(text)

    def refresh(self) -> None:
        pass

    def getch(self) -> int:
        return self.keys.pop(0)


class TestFrontEnds(unittest.TestCase):
    def test_curses_loop_with_fake_screen(self) -> None:
        curses_mod = SimpleNamespace(KEY_UP=259, KEY_DOWN=258, KEY_BACKSPACE=263)
        keys = [-1] * 10 + [ord("3"), 258, 259, 9, 10, 27, 127, 1, ord("q")]
        scr = FakeScreen(keys)
        t = make()
        self.assertEqual(tui.curses_loop(scr, curses_mod, t), 0)
        self.assertEqual(scr.timeout_ms, 500)
        self.assertTrue(any("Mission Control" in line for line in scr.drawn))
        self.assertEqual(tui._curses_key(ord("x"), curses_mod), "x")
        self.assertEqual(tui._curses_key(1, curses_mod), "")

    def test_plain_loop(self) -> None:
        t = make()
        answers = iter(["3", "down", "up", "tab", "", "esc", "?", "bogus", "q"])
        out: list[str] = []
        rc = tui.plain_loop(t, read=lambda p: next(answers), write=out.append)
        self.assertEqual(rc, 0)
        self.assertTrue(out)

    def test_plain_loop_prompt_and_eof(self) -> None:
        t = make()
        answers = iter(["3", "down", "down", "down", "down", "down", "down", "", "y"])
        # reach uninstall (index 6) then confirm with "y" typed as a line
        out: list[str] = []

        def read(prompt: str) -> str:
            try:
                return next(answers)
            except StopIteration:
                raise EOFError from None

        rc = tui.plain_loop(t, read=read, write=out.append)
        self.assertEqual(rc, 0)
        self.assertEqual(t.message.split(":")[0], "started")

    def test_run_tui_selects_front_end(self) -> None:
        with (
            mock.patch("sys.stdin.isatty", return_value=False),
            mock.patch.object(tui, "plain_loop", return_value=0) as plain,
        ):
            self.assertEqual(tui.run_tui(days=3), 0)
            plain.assert_called_once()
        with (
            mock.patch("sys.stdin.isatty", return_value=True),
            mock.patch("sys.stdout.isatty", return_value=True),
            mock.patch.dict("sys.modules", {"curses": None}),
            mock.patch.object(tui, "plain_loop", return_value=0) as plain2,
        ):
            self.assertEqual(tui.run_tui(), 0)
            plain2.assert_called_once()


if __name__ == "__main__":
    unittest.main()
