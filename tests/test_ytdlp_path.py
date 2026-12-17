"""Tests for choosing which yt-dlp binary ytv (and mpv's ytdl hook) runs.

Run: python3 -m unittest discover -s tests
"""
import importlib.machinery
import importlib.util
import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_YTV = Path(__file__).resolve().parent.parent / "ytv"
_loader = importlib.machinery.SourceFileLoader("ytv_ytdlp_mod", str(_YTV))
_spec = importlib.util.spec_from_loader("ytv_ytdlp_mod", _loader)
ytv = importlib.util.module_from_spec(_spec)
_loader.exec_module(ytv)


def _make_exe(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class FindYtdlpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.sys_bin = _make_exe(self.root / "usr" / "bin" / "yt-dlp")
        self.env = mock.patch.dict(os.environ, {"PATH": str(self.sys_bin.parent)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_falls_back_to_path(self):
        with mock.patch.object(ytv, "_USER_YTDLP", self.root / "missing"):
            self.assertEqual(ytv.find_ytdlp({}), str(self.sys_bin))

    def test_user_install_beats_path(self):
        # The distro package lags YouTube changes; a pipx install in
        # ~/.local/bin is newer even when ~/.local/bin is not on PATH.
        user = _make_exe(self.root / "home" / ".local" / "bin" / "yt-dlp")
        with mock.patch.object(ytv, "_USER_YTDLP", user):
            self.assertEqual(ytv.find_ytdlp({}), str(user))

    def test_config_override_wins(self):
        user = _make_exe(self.root / "home" / ".local" / "bin" / "yt-dlp")
        custom = _make_exe(self.root / "opt" / "yt-dlp")
        with mock.patch.object(ytv, "_USER_YTDLP", user):
            self.assertEqual(ytv.find_ytdlp({"ytdlp_path": str(custom)}), str(custom))

    def test_unusable_override_is_ignored(self):
        with mock.patch.object(ytv, "_USER_YTDLP", self.root / "missing"):
            got = ytv.find_ytdlp({"ytdlp_path": str(self.root / "nope")})
        self.assertEqual(got, str(self.sys_bin))

    def test_nothing_found_returns_bare_name(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.root / "empty")}), \
             mock.patch.object(ytv, "_USER_YTDLP", self.root / "missing"):
            self.assertEqual(ytv.find_ytdlp({}), "yt-dlp")


class UsesResolvedYtdlpTests(unittest.TestCase):
    def test_download_cmd_uses_resolved_binary(self):
        with mock.patch.object(ytv, "ytdlp_bin", return_value="/x/yt-dlp"):
            cmd = ytv.download_cmd(["u"], Path("/tmp"), {})
        self.assertEqual(cmd[0], "/x/yt-dlp")

    def test_mpv_hook_runs_ytv_shim(self):
        opt = ytv._ytdl_hook_opt()
        self.assertEqual(opt, f"--script-opts-append=ytdl_hook-ytdl_path={ytv.YTV_PATH}")

    def test_mpv_env_enables_shim(self):
        self.assertEqual(ytv._mpv_env({"PATH": "/bin"}),
                         {"PATH": "/bin", ytv._SHIM_ENV: "1"})


def _info(*available_at):
    return json.dumps({"requested_formats": [
        {"format_id": str(i), "available_at": a} for i, a in enumerate(available_at)
    ]}).encode()


class AvailableAtTests(unittest.TestCase):
    """YouTube's TV client 403s stream URLs until a server-side ad would have
    finished; yt-dlp reports when as available_at. mpv < 0.42 ignores it."""

    def test_waits_for_latest_requested_format(self):
        self.assertAlmostEqual(ytv._seconds_until_available(_info(102.0, 103.5), now=100.0), 3.5)

    def test_no_wait_when_already_available(self):
        self.assertEqual(ytv._seconds_until_available(_info(90.0), now=100.0), 0.0)

    def test_top_level_available_at(self):
        data = json.dumps({"available_at": 105}).encode()
        self.assertEqual(ytv._seconds_until_available(data, now=100.0), 5.0)

    def test_wait_is_capped(self):
        self.assertEqual(ytv._seconds_until_available(_info(1000.0), now=100.0),
                         ytv._MAX_AVAILABLE_WAIT)

    def test_garbage_means_no_wait(self):
        self.assertEqual(ytv._seconds_until_available(b"not json", now=100.0), 0.0)
        self.assertEqual(ytv._seconds_until_available(b"[1]", now=100.0), 0.0)


class ShimTests(unittest.TestCase):
    def _run(self, args, stdout, returncode=0):
        done = mock.Mock(stdout=stdout, returncode=returncode)
        out = io.BytesIO()
        with mock.patch.object(ytv, "ytdlp_bin", return_value="/x/yt-dlp"), \
             mock.patch.object(ytv.subprocess, "run", return_value=done) as run, \
             mock.patch.object(ytv.time, "sleep") as sleep, \
             mock.patch.object(ytv.time, "time", return_value=100.0), \
             mock.patch.object(ytv.sys, "stdout", mock.Mock(buffer=out)):
            rc = ytv.run_ytdl_shim(args)
        return rc, out.getvalue(), run, sleep

    def test_passes_through_and_waits(self):
        data = _info(103.0)
        rc, out, run, sleep = self._run(["--no-warnings", "-J", "--", "URL"], data)
        self.assertEqual(rc, 0)
        self.assertEqual(out, data)
        self.assertEqual(run.call_args[0][0], ["/x/yt-dlp", "--no-warnings", "-J", "--", "URL"])
        sleep.assert_called_once_with(3.0)

    def test_no_sleep_on_failure(self):
        rc, out, _, sleep = self._run(["-J", "URL"], b"", returncode=1)
        self.assertEqual(rc, 1)
        sleep.assert_not_called()

    def test_no_sleep_without_available_at(self):
        _, _, _, sleep = self._run(["-J", "URL"], b'{"id": "x"}')
        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
