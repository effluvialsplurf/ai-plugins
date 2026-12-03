"""Tests for tools/bump_version.py and plugin version parity / --version wiring."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import bump_version  # noqa: E402


class TestBumpVersion(unittest.TestCase):
    def _make_repo(self, root: Path, *, dual_manifest: bool = True, git_init: bool = False) -> None:
        (root / ".claude-plugin").mkdir(parents=True)
        (root / ".claude-plugin/marketplace.json").write_text(json.dumps({
            "name": "test-mkt",
            "plugins": [{"name": "demo", "version": "1.2.3", "source": "./plugins/demo"}],
        }, indent=2) + "\n")
        (root / "plugins/demo/.claude-plugin").mkdir(parents=True)
        (root / "plugins/demo/.claude-plugin/plugin.json").write_text(json.dumps({
            "name": "demo", "version": "1.2.3",
        }, indent=2) + "\n")
        if dual_manifest:
            (root / "plugins/demo/plugin.json").write_text(json.dumps({
                "name": "demo", "version": "1.2.3",
            }, indent=2) + "\n")
        (root / "plugins/demo/code.py").write_text("x = 1\n")
        if git_init:
            for args in (
                ["git", "init", "-q", "-b", "main"],
                ["git", "config", "user.email", "test@example.com"],
                ["git", "config", "user.name", "Test"],
                ["git", "add", "."],
                ["git", "commit", "-q", "-m", "init"],
                ["git", "update-ref", "refs/remotes/origin/main", "HEAD"],
            ):
                subprocess.run(args, cwd=str(root), check=True)

    def test_bump_updates_all_manifests_and_marketplace(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._make_repo(root, dual_manifest=True)
            old, new, updated = bump_version.bump_plugin(root, "demo", "patch")
            self.assertEqual((old, new, len(updated)), ("1.2.3", "1.2.4", 3))
            self.assertEqual(bump_version.check_manifest_parity(root), [])
            _, new2, _ = bump_version.bump_plugin(root, "demo", "minor")
            self.assertEqual(new2, "1.3.0")
            _, new3, _ = bump_version.bump_plugin(root, "demo", "major")
            self.assertEqual(new3, "2.0.0")
            _, new4, _ = bump_version.bump_plugin(root, "demo", "2.5.1")
            self.assertEqual(new4, "2.5.1")
            for rel in (
                "plugins/demo/.claude-plugin/plugin.json",
                "plugins/demo/plugin.json",
            ):
                self.assertEqual(json.loads((root / rel).read_text())["version"], "2.5.1")
            mkt = json.loads((root / ".claude-plugin/marketplace.json").read_text())
            self.assertEqual(mkt["plugins"][0]["version"], "2.5.1")

    def test_parity_fails_on_drift_or_missing_marketplace_version(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._make_repo(root, dual_manifest=True)
            (root / "plugins/demo/plugin.json").write_text('{"name": "demo", "version": "1.2.9"}\n')
            errs = bump_version.check_manifest_parity(root)
            self.assertTrue(any("version mismatch" in e for e in errs), errs)

            (root / "plugins/demo/plugin.json").write_text('{"name": "demo", "version": "1.2.3"}\n')
            (root / ".claude-plugin/marketplace.json").write_text(json.dumps({
                "plugins": [{"name": "demo", "source": "./plugins/demo"}],
            }))
            errs2 = bump_version.check_manifest_parity(root)
            self.assertTrue(any("missing 'version'" in e for e in errs2), errs2)

    def test_changed_plugin_requires_bump_vs_base(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._make_repo(root, dual_manifest=True, git_init=True)
            self.assertEqual(bump_version.check_changed_plugins_bumped(root, base="origin/main"), [])
            # Modify plugin file without bumping version -> must fail
            (root / "plugins/demo/code.py").write_text("x = 2\n")
            errs = bump_version.check_changed_plugins_bumped(root, base="origin/main")
            self.assertEqual(len(errs), 1)
            self.assertIn("without bumping version", errs[0])
            # Bump version -> passes
            bump_version.bump_plugin(root, "demo", "patch")
            self.assertEqual(bump_version.check_changed_plugins_bumped(root, base="origin/main"), [])

    def test_renamed_or_removed_plugin_dir_is_skipped_vs_base(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._make_repo(root, dual_manifest=True, git_init=True)
            shutil.rmtree(root / "plugins/demo")
            self.assertEqual(bump_version.check_changed_plugins_bumped(root, base="origin/main"), [])

    def test_hivectl_cli_version_matches_plugin_manifest(self) -> None:
        manifest_ver = json.loads((ROOT / "plugins/hive/.claude-plugin/plugin.json").read_text())["version"]
        res = subprocess.run(
            [str(ROOT / "plugins/hive/scripts/bin/hivectl"), "--version"],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(res.stdout.strip(), f"hivectl {manifest_ver}")


if __name__ == "__main__":
    unittest.main()
