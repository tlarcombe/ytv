"""Tests for keeping the mpv window on all workspaces (sticky_window).

Run: python3 -m unittest discover -s tests
"""
import importlib.machinery
import importlib.util
import threading
import unittest
from pathlib import Path
from unittest import mock

_YTV = Path(__file__).resolve().parent.parent / "ytv"
_loader = importlib.machinery.SourceFileLoader("ytv_sticky_mod", str(_YTV))
_spec = importlib.util.spec_from_loader("ytv_sticky_mod", _loader)
ytv = importlib.util.module_from_spec(_spec)
_loader.exec_module(ytv)


class ApplyStickyTests(unittest.TestCase):
    def _run(self, window_ids, sticky_states, polls):
        """window_ids: successive window-id replies; the socket lives for `polls` sleeps."""
        ids = iter(window_ids)
        states = iter(sticky_states)
        alive = {"n": polls}

        def sleep(_):
            alive["n"] -= 1

        def exists(_self):
            return alive["n"] > 0

        xprop = lambda *a, **k: mock.Mock(stdout=next(states, ""))
        with mock.patch.object(ytv, "_ipc_get", side_effect=lambda _: next(ids, 42)), \
             mock.patch.object(ytv.time, "sleep", side_effect=sleep), \
             mock.patch.object(ytv.Path, "exists", exists), \
             mock.patch.object(ytv.subprocess, "run", side_effect=xprop), \
             mock.patch.object(ytv, "_set_sticky") as set_sticky:
            ytv._apply_sticky()
        return set_sticky

    def test_window_that_appears_late_is_made_sticky(self):
        # yt-dlp extraction plus the available_at wait takes ~8 s before mpv
        # opens its window; the old 5 s deadline gave up before that.
        set_sticky = self._run([None] * 80 + [42], [""], polls=120)
        set_sticky.assert_called_with(42)

    def test_already_sticky_is_left_alone(self):
        set_sticky = self._run([42], ["_NET_WM_STATE_STICKY"] * 5, polls=5)
        set_sticky.assert_not_called()

    def test_reapplied_when_cleared(self):
        set_sticky = self._run([42], ["_NET_WM_STATE_STICKY", "", "_NET_WM_STATE_STICKY"], polls=3)
        set_sticky.assert_called_once_with(42)

    def test_exits_when_mpv_quits_before_window(self):
        set_sticky = self._run([None] * 100, [], polls=3)
        set_sticky.assert_not_called()


class StartStickyTests(unittest.TestCase):
    def test_only_one_watcher_runs(self):
        started = []
        release = threading.Event()

        def fake_apply():
            started.append(1)
            release.wait(2)

        with mock.patch.object(ytv, "_apply_sticky", side_effect=fake_apply):
            ytv._start_sticky()
            ytv._start_sticky()
            release.set()
            ytv._sticky_thread.join(2)
        self.assertEqual(len(started), 1)

    def test_restarts_after_previous_watcher_ended(self):
        with mock.patch.object(ytv, "_apply_sticky") as apply:
            ytv._start_sticky()
            ytv._sticky_thread.join(2)
            ytv._start_sticky()
            ytv._sticky_thread.join(2)
        self.assertEqual(apply.call_count, 2)


if __name__ == "__main__":
    unittest.main()
