from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from swarmctl import config as C


def _which(*found):
    return lambda name: f"/bin/{name}" if name in found else None


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.repo = Path(self.tmp.name) / "repo"
        self.home.mkdir()
        self.repo.mkdir()

    def write_user(self, data) -> None:
        p = C.user_config_path(self.home)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data))

    def write_repo(self, data) -> None:
        (self.repo / ".ai-plugins.json").write_text(json.dumps(data))


class TestLoad(Base):
    def test_default_is_claude_only(self) -> None:
        cfg = C.load_config(self.repo, home=self.home)
        self.assertEqual(cfg, C.default_config())
        self.assertEqual(list(cfg["runners"]), ["claude"])

    def test_precedence_cli_repo_user_default(self) -> None:
        self.write_user({"default_runner": "codex", "review_policy": "same-family-ok"})
        self.assertEqual(C.load_config(self.repo, home=self.home)["default_runner"], "codex")
        self.write_repo({"default_runner": "gemini"})
        self.assertEqual(C.load_config(self.repo, home=self.home)["default_runner"], "gemini")
        cfg = C.load_config(self.repo, {"default_runner": "claude"}, home=self.home)
        self.assertEqual(cfg["default_runner"], "claude")
        self.assertEqual(cfg["review_policy"], "same-family-ok")

    def test_deep_merge_keeps_sibling_keys(self) -> None:
        self.write_repo({"roles": {"builder": {"model": "haiku"}}, "runners": {"codex": {"enabled": True}}})
        cfg = C.load_config(self.repo, home=self.home)
        self.assertEqual(cfg["roles"]["builder"], {"runner": "claude", "model": "haiku", "timeout_sec": 2400})
        self.assertTrue(cfg["runners"]["claude"]["enabled"])
        self.assertTrue(cfg["runners"]["codex"]["enabled"])

    def test_invalid_inputs_raise_config_error(self) -> None:
        (self.repo / ".ai-plugins.json").write_text("{nope")
        with self.assertRaisesRegex(C.ConfigError, r"\.ai-plugins\.json"):
            C.load_config(self.repo, home=self.home)
        self.write_repo([1])
        with self.assertRaises(C.ConfigError):
            C.load_config(self.repo, home=self.home)
        self.write_repo({"review_policy": "bogus"})
        with self.assertRaises(C.ConfigError):
            C.load_config(self.repo, home=self.home)
        self.write_repo({"version": 2})
        with self.assertRaises(C.ConfigError):
            C.load_config(self.repo, home=self.home)

    def test_load_returns_independent_copy(self) -> None:
        C.load_config(self.repo, home=self.home)["runners"]["claude"]["enabled"] = False
        self.assertTrue(C.load_config(self.repo, home=self.home)["runners"]["claude"]["enabled"])


class TestSave(Base):
    def test_roundtrip_and_mode(self) -> None:
        cfg = C.default_config()
        cfg["runners"]["codex"] = {"enabled": True}
        path = C.save_user_config(cfg, home=self.home)
        self.assertEqual(path, C.user_config_path(self.home))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(C.load_config(self.repo, home=self.home), cfg)
        self.assertEqual([p.name for p in path.parent.iterdir()], ["config.json"])

    def test_save_rejects_invalid(self) -> None:
        with self.assertRaises(C.ConfigError):
            C.save_user_config({"version": 1}, home=self.home)
        self.assertFalse(C.user_config_path(self.home).exists())


class TestPreflight(Base):
    def cfg(self, **runners):
        cfg = C.default_config()
        cfg["runners"].update(runners)
        return cfg

    def test_ok_claude(self) -> None:
        C.preflight_runner("claude", self.cfg(), which=_which("claude"), home=self.home)

    def test_unknown_disabled_and_missing_binary_hint(self) -> None:
        for runner, cfg, which in (
            ("nope", self.cfg(), _which()),
            ("codex", self.cfg(), _which("codex")),  # EDGE-1: unconfigured
            ("codex", self.cfg(codex={"enabled": False}), _which("codex")),
            ("claude", self.cfg(), _which()),
        ):
            with self.subTest(runner=runner), self.assertRaises(C.PreflightError) as cm:
                C.preflight_runner(runner, cfg, which=which, home=self.home)
            self.assertIn("swarmctl config", str(cm.exception))

    def test_codex_needs_local_auth_but_not_implicitly_enabled(self) -> None:
        cfg = self.cfg(codex={"enabled": True})
        with self.assertRaisesRegex(C.PreflightError, "not authenticated"):
            C.preflight_runner("codex", cfg, which=_which("codex"), home=self.home)
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "auth.json").write_text("{}")
        C.preflight_runner("codex", cfg, which=_which("codex"), home=self.home)
        with self.assertRaisesRegex(C.PreflightError, "not enabled"):
            C.preflight_runner("codex", self.cfg(), which=_which("codex"), home=self.home)

    def test_custom_uses_env_command(self) -> None:
        cfg = self.cfg(custom={"enabled": True})
        with mock.patch.dict(os.environ, {"SWARMCTL_CUSTOM_CMD": "mytool --x"}):
            C.preflight_runner("custom", cfg, which=_which("mytool"), home=self.home)
        with mock.patch.dict(os.environ, {"SWARMCTL_CUSTOM_CMD": ""}), self.assertRaises(C.PreflightError):
            C.preflight_runner("custom", cfg, which=_which("mytool"), home=self.home)

    def test_zero_network_zero_subprocess_and_budget(self) -> None:
        ticks = iter([0.0, 5.0])
        with self.assertRaisesRegex(C.PreflightError, "exceeded"):
            C.preflight_runner("claude", self.cfg(), which=_which("claude"), home=self.home, clock=lambda: next(ticks))
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("subprocess")):
            C.preflight_runner("claude", self.cfg(), which=_which("claude"), home=self.home)


if __name__ == "__main__":
    unittest.main()
