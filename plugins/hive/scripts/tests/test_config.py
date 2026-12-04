from __future__ import annotations

import copy
import io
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

from hivectl import config as C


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
            self.assertIn("hivectl config", str(cm.exception))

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


def _enabled(cfg, *names):
    for n in names:
        cfg["runners"][n] = {"enabled": True, "default_model": n + "-m"}
    return cfg


class TestSeat(Base):
    def test_cross_vendor_picks_other_runner(self) -> None:
        cfg = _enabled(C.default_config(), "codex")
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "auth.json").write_text("{}")
        seat = C.resolve_review_seat(cfg, "reviewer", "claude", which=_which("claude", "codex"), home=self.home)
        self.assertEqual(seat, C.ReviewSeat("codex", "codex-m", False))

    def test_cross_vendor_falls_back_same_family_no_codex(self) -> None:  # CUJ-1
        seat = C.resolve_review_seat(C.default_config(), "reviewer", "claude", which=_which("claude", "codex"), home=self.home)
        self.assertEqual(seat, C.ReviewSeat("claude", "sonnet", True))

    def test_cross_vendor_skips_unauthenticated(self) -> None:
        cfg = _enabled(C.default_config(), "codex", "gemini")
        seat = C.resolve_review_seat(cfg, "reviewer", "claude", which=_which("claude", "codex", "gemini"), home=self.home)
        self.assertEqual(seat.runner, "gemini")

    def test_strict_raises_with_hint(self) -> None:  # EDGE-1
        cfg = C.default_config()
        cfg["review_policy"] = "strict-cross-vendor"
        with self.assertRaisesRegex(RuntimeError, "hivectl config"):
            C.resolve_review_seat(cfg, "reviewer", "claude", which=_which("claude"), home=self.home)

    def test_same_family_ok_uses_role(self) -> None:
        cfg = C.default_config()
        cfg["review_policy"] = "same-family-ok"
        self.assertEqual(C.resolve_review_seat(cfg, "reviewer", "codex", which=_which("claude")), C.ReviewSeat("claude", "sonnet", False))

    def test_validates_builder_role_and_preflights_seats(self) -> None:  # H1
        w = _which("claude")
        for builder, role in (("bogus", "reviewer"), ("claude", "bogus")):
            with self.assertRaises(C.ConfigError):
                C.resolve_review_seat(C.default_config(), role, builder, which=w, home=self.home)
        with self.assertRaises(C.PreflightError):  # fallback seat itself not installed
            C.resolve_review_seat(C.default_config(), "reviewer", "claude", which=_which(), home=self.home)
        cfg = C.default_config()
        cfg["review_policy"] = "same-family-ok"
        with self.assertRaises(C.PreflightError):
            C.resolve_review_seat(cfg, "reviewer", "claude", which=_which(), home=self.home)


class TestValidation(Base):
    def test_strict_types(self) -> None:  # H3
        bad = [
            {"version": True}, {"default_runner": "nope"},
            {"runners": {"codex": {"enabled": "false"}}}, {"runners": {"codex": 1}},
            {"roles": {"builder": "x"}}, {"roles": {"builder": {"timeout_sec": True}}},
            {"roles": {"builder": {"timeout_sec": -1}}}, {"roles": {"builder": {"runner": "zzz"}}},
            {"hive": {"stall_timeout_sec": 0}}, {"hive": {"wait_timeout_sec": {"claude": "x"}}},
            {"swarmctl": "not-an-object"},
        ]
        for patch in bad:
            with self.subTest(patch=patch):
                self.write_repo(patch)
                with self.assertRaisesRegex(C.ConfigError, r"\.ai-plugins\.json"):  # M2
                    C.load_config(self.repo, home=self.home)

    def test_cli_layer_error_and_mapping_save(self) -> None:
        with self.assertRaisesRegex(C.ConfigError, "<cli>"):
            C.load_config(self.repo, {"default_runner": "x"}, home=self.home)
        from types import MappingProxyType
        C.save_user_config(MappingProxyType(C.default_config()), home=self.home)  # M3

    def test_custom_cmd_shlex(self) -> None:  # M1
        cfg = C.default_config()
        cfg["runners"]["custom"] = {"enabled": True}
        with mock.patch.dict(os.environ, {"SWARMCTL_CUSTOM_CMD": "'my tool' --x"}):
            C.preflight_runner("custom", cfg, which=_which("my tool"), home=self.home)


class TestSetup(Base):
    def run_setup(self, text, which=None):
        out = io.StringIO()
        cfg = C.run_interactive_setup(io.StringIO(text), out, which=which or _which("claude"), home=self.home)
        return cfg, out.getvalue()

    def test_eof_saves_claude_only_defaults(self) -> None:  # CUJ-1
        cfg, out = self.run_setup("")
        self.assertEqual(cfg, C.default_config())
        self.assertEqual(C.load_config(self.repo, home=self.home), cfg)
        self.assertIn("saved", out)

    def test_enable_codex_warns_when_unavailable_but_saves(self) -> None:
        cfg, out = self.run_setup("y\nn\nn\nn\nstrict-cross-vendor\n")
        self.assertTrue(cfg["runners"]["codex"]["enabled"])
        self.assertEqual(cfg["review_policy"], "strict-cross-vendor")
        self.assertIn("warning: runner 'codex'", out)
        self.assertTrue(C.load_config(self.repo, home=self.home)["runners"]["codex"]["enabled"])

    def test_preserves_existing_customizations(self) -> None:  # H2
        existing = C.default_config()
        existing["roles"]["builder"]["model"] = "custom-m"
        existing["hive"]["worktree_root"] = "/tmp/wt"
        existing["runners"]["claude"]["default_model"] = "keepme"
        existing["runners"]["codex"] = {"enabled": True, "default_model": "gpt-x"}
        C.save_user_config(existing, home=self.home)
        cfg, _ = self.run_setup("\n\nn\nn\n\n")  # keep codex enabled, gemini n, opencode n, custom n
        self.assertEqual(cfg["roles"]["builder"]["model"], "custom-m")
        self.assertEqual(cfg["hive"]["worktree_root"], "/tmp/wt")
        self.assertEqual(cfg["runners"]["claude"]["default_model"], "keepme")
        self.assertEqual(cfg["runners"]["codex"], {"enabled": True, "default_model": "gpt-x"})

    def test_invalid_existing_config_falls_back_with_warning(self) -> None:
        p = C.user_config_path(self.home)
        p.parent.mkdir(parents=True)
        p.write_text("{bad")
        cfg, out = self.run_setup("")
        self.assertEqual(cfg, C.default_config())
        self.assertIn("ignoring invalid existing config", out)

    def test_bad_policy_keeps_default(self) -> None:
        cfg, out = self.run_setup("n\nn\nn\nn\nbogus\n")
        self.assertEqual(cfg["review_policy"], "cross-vendor-if-available")
        self.assertIn("unknown policy", out)


class TestRenameCompat(Base):
    def test_manager_role_registered(self) -> None:
        self.assertIn("manager", C.ROLES)
        self.assertIn("manager", C.default_config()["roles"])

    def test_per_layer_swarmctl_merge_repo_beats_user(self) -> None:  # CUJ-1
        self.write_user({"hive": {"worktree_root": "/user/wt", "stall_timeout_sec": 99}})
        self.write_repo({"swarmctl": {"worktree_root": "/repo/wt"}})
        cfg = C.load_config(self.repo, home=self.home)
        self.assertNotIn("swarmctl", cfg)
        self.assertEqual(cfg["hive"]["worktree_root"], "/repo/wt")
        self.assertEqual(cfg["hive"]["stall_timeout_sec"], 99)

    def test_within_layer_hive_beats_swarmctl(self) -> None:
        self.write_repo({"swarmctl": {"worktree_root": "/old", "stall_timeout_sec": 42}, "hive": {"worktree_root": "/new"}})
        cfg = C.load_config(self.repo, home=self.home)
        self.assertEqual(cfg["hive"]["worktree_root"], "/new")
        self.assertEqual(cfg["hive"]["stall_timeout_sec"], 42)

    def test_hive_custom_cmd_overrides_swarmctl_custom_cmd(self) -> None:
        cfg = C.default_config()
        cfg["runners"]["custom"] = {"enabled": True}
        with mock.patch.dict(os.environ, {"SWARMCTL_CUSTOM_CMD": "oldtool", "HIVE_CUSTOM_CMD": "newtool"}):
            C.preflight_runner("custom", cfg, which=_which("newtool"), home=self.home)


class TestHardeningConfig(Base):
    def test_defaults_and_valid_overrides(self) -> None:
        cfg = C.default_config()
        self.assertEqual(cfg["orchestration_tool"], "auto")
        self.assertEqual(cfg["hive"]["role_max_turns"], {"manager": 100})
        self.assertEqual(
            cfg["hive"]["capacity"],
            {"ram_per_worker_gib": 1.5, "disk_per_worker_gib": 1.5, "override": None},
        )
        self.write_repo({
            "orchestration_tool": "hivectl",
            "hive": {
                "role_max_turns": {"manager": 120, "builder": 40},
                "capacity": {"ram_per_worker_gib": 2.0, "disk_per_worker_gib": 1.0, "override": 3},
            },
        })
        loaded = C.load_config(self.repo, home=self.home)
        self.assertEqual(loaded["orchestration_tool"], "hivectl")
        self.assertEqual(loaded["hive"]["role_max_turns"], {"manager": 120, "builder": 40})
        self.assertEqual(loaded["hive"]["capacity"]["override"], 3)

    def test_invalid_hardening_fields_raise_config_error(self) -> None:
        bad = [
            {"orchestration_tool": "bogus"},
            {"orchestration_tool": None},
            {"hive": {"role_max_turns": []}},
            {"hive": {"role_max_turns": {"unknown_role": 10}}},
            {"hive": {"role_max_turns": {"manager": 0}}},
            {"hive": {"role_max_turns": {"manager": True}}},
            {"hive": {"role_max_turns": {"manager": 1.5}}},
            {"hive": {"capacity": "bad"}},
            {"hive": {"capacity": {"extra": 1}}},
            {"hive": {"capacity": {"ram_per_worker_gib": 0}}},
            {"hive": {"capacity": {"disk_per_worker_gib": -1}}},
            {"hive": {"capacity": {"ram_per_worker_gib": True}}},
            {"hive": {"capacity": {"override": 0}}},
            {"hive": {"capacity": {"override": True}}},
            {"hive": {"capacity": {"override": 2.5}}},
            {"hive": {"capacity": {"override": "4"}}},
        ]
        for patch in bad:
            with self.subTest(patch=patch):
                self.write_repo(patch)
                with self.assertRaises(C.ConfigError):
                    C.load_config(self.repo, home=self.home)
        for non_finite in (float("nan"), float("inf"), float("-inf")):
            cfg = C.default_config()
            cfg["hive"]["capacity"]["ram_per_worker_gib"] = non_finite
            with self.assertRaises(C.ConfigError):
                C.validate_config(cfg)

    def test_apply_preset_single_vendor_and_alias(self) -> None:
        base = C.default_config()
        base["default_runner"] = "codex"
        base["runners"]["codex"] = {"enabled": True}
        base["runners"]["gemini"] = {"enabled": True}
        sv = C.apply_preset(base, "single-vendor")
        self.assertEqual(sv["review_policy"], "same-family-ok")
        self.assertEqual(sv["default_runner"], "codex")
        self.assertTrue(sv["runners"]["codex"]["enabled"])
        self.assertFalse(sv["runners"]["claude"]["enabled"])
        self.assertFalse(sv["runners"]["gemini"]["enabled"])
        self.assertEqual(base["review_policy"], "cross-vendor-if-available")
        self.assertTrue(base["runners"]["claude"]["enabled"])

        co_base = copy.deepcopy(base)
        co_base["runners"].pop("claude")
        co = C.apply_preset(co_base, "claude-only")
        self.assertEqual(co["review_policy"], "same-family-ok")
        self.assertEqual(co["default_runner"], "claude")
        self.assertTrue(co["runners"]["claude"]["enabled"])
        self.assertFalse(co["runners"]["codex"]["enabled"])
        self.assertFalse(co["runners"]["gemini"]["enabled"])
        with self.assertRaises(C.ConfigError):
            C.apply_preset(C.default_config(), "unknown-preset")


if __name__ == "__main__":
    unittest.main()
