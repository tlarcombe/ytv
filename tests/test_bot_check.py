"""Tests for recognising YouTube's bot check in mpv's log (stdlib unittest only).

Run: python3 -m unittest discover -s tests
"""
import importlib.machinery
import importlib.util
import unittest
from pathlib import Path
from unittest import mock

_YTV = Path(__file__).resolve().parent.parent / "ytv"
_loader = importlib.machinery.SourceFileLoader("ytv_mod_bot", str(_YTV))
_spec = importlib.util.spec_from_loader("ytv_mod_bot", _loader)
ytv = importlib.util.module_from_spec(_spec)
_loader.exec_module(ytv)

BOT_LOG = (
    "[ytdl_hook] ERROR: [youtube] FCxQCO0Yekg: Sign in to confirm you’re not a bot. "
    "Use --cookies-from-browser or --cookies for the authentication.\n"
    "[ytdl_hook] youtube-dl failed: unexpected error occurred\n"
    "[ffmpeg] https: HTTP error 429 Too Many Requests\n"
    "Failed to open https://www.youtube.com/watch?v=FCxQCO0Yekg.\n"
)


class IsBotBlockedTest(unittest.TestCase):
    def test_detects_sign_in_bot_check(self):
        self.assertTrue(ytv._is_bot_blocked(BOT_LOG))

    def test_detects_ascii_apostrophe_variant(self):
        self.assertTrue(ytv._is_bot_blocked("Sign in to confirm you're not a bot."))

    def test_detects_bare_429(self):
        self.assertTrue(ytv._is_bot_blocked("[ffmpeg] https: HTTP error 429 Too Many Requests"))

    def test_ignores_unrelated_failure(self):
        self.assertFalse(ytv._is_bot_blocked(
            "[ytdl_hook] ERROR: [youtube] x: Requested format is not available"))

    def test_ignores_empty_log(self):
        self.assertFalse(ytv._is_bot_blocked(""))


class ReportPlaybackFailureTest(unittest.TestCase):
    def _report(self, log_text):
        with mock.patch.object(ytv, "_mpv_log_tail", return_value=log_text) as tail, \
             mock.patch.object(ytv, "warn") as warn, \
             mock.patch.object(ytv, "eprint") as eprint:
            ytv._report_playback_failure("mpv didn't start playback.")
        return tail, warn, eprint

    def test_bot_block_gets_plain_explanation_instead_of_log(self):
        _, warn, eprint = self._report(BOT_LOG)
        msg = " ".join(str(c.args[0]) for c in warn.call_args_list)
        self.assertIn("bot", msg.lower())
        self.assertIn("IPv6", msg)
        eprint.assert_not_called()

    def test_other_failure_shows_headline_and_log_tail(self):
        _, warn, eprint = self._report("Requested format is not available")
        warn.assert_called_once_with("mpv didn't start playback.")
        eprint.assert_called_once_with("Requested format is not available")

    def test_empty_log_shows_headline_only(self):
        _, warn, eprint = self._report("")
        warn.assert_called_once_with("mpv didn't start playback.")
        eprint.assert_not_called()


if __name__ == "__main__":
    unittest.main()
