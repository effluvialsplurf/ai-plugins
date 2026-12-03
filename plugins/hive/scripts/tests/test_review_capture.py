from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hivectl import SwarmStore, WorkspaceManager
from hivectl.review_capture import MAX_FILE_BYTES, MAX_SNAPSHOT_BYTES, capture_worker_review


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


class TestReviewCapture(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-b", "main")
        (self.repo / "app.py").write_text("print('v1')\n", encoding="utf-8")
        _git(self.repo, "add", "app.py")
        _git(self.repo, "commit", "-m", "initial commit")
        self.base_sha = _git(self.repo, "rev-parse", "HEAD")

        self.hive_dir = self.repo / ".hive" / "default"
        self.store = SwarmStore(self.hive_dir / "board.db")
        self.store.init_swarm("default", str(self.repo), max_concurrent=2, max_turns=10)
        self.wm = WorkspaceManager()

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def _add_share_worker(self, name: str = "bld-1") -> Path:
        wt_path, branch, owned = self.wm.create_v2(self.repo, self.hive_dir, name, "share", swarm_id="default")
        self.store.add_worker(
            name,
            "implement feature",
            workspace_mode="share",
            workspace_path=str(wt_path),
            branch_name=branch,
            branch_owned=int(owned),
            base_sha=self.base_sha,
        )
        return wt_path

    def test_inherit_worker_skipped_cleanly(self) -> None:
        self.store.add_worker("inh-1", "read only", workspace_mode="inherit", workspace_path=str(self.repo))
        snap = capture_worker_review(self.store, self.repo, self.hive_dir, "inh-1", 1)
        self.assertIsNone(snap)
        self.assertEqual(self.store.list_review_snapshots("inh-1"), [])
        self.assertFalse((self.hive_dir / "reviews").exists())

    def test_share_capture_commits_tracked_untracked_and_0600_perms(self) -> None:
        wt = self._add_share_worker("bld-1")
        (wt / "app.py").write_text("print('v2')\n", encoding="utf-8")
        _git(wt, "add", "app.py")
        _git(wt, "commit", "-m", "update app")
        (wt / "notes.txt").write_text("line1\nline2\n", encoding="utf-8")

        snap = capture_worker_review(self.store, self.repo, self.hive_dir, "bld-1", 1)
        self.assertIsNotNone(snap)
        assert snap is not None
        self.assertEqual(snap["turn_no"], 1)
        self.assertEqual(snap["base_sha"], self.base_sha)
        self.assertEqual(snap["commit_count"], 1)
        self.assertEqual(snap["truncated"], 0)
        self.assertEqual(snap["diff_relpath"], "reviews/bld-1/turn-1.diff")

        commits = json.loads(snap["commits_json"])
        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0]["subject"], "update app")
        self.assertIn("author_time", commits[0])

        files = json.loads(snap["files_json"])
        by_path = {f["path"]: f for f in files}
        self.assertIn("app.py", by_path)
        self.assertFalse(by_path["app.py"]["untracked"])
        self.assertEqual(by_path["app.py"]["added"], 1)
        self.assertEqual(by_path["app.py"]["deleted"], 1)
        self.assertIn("notes.txt", by_path)
        self.assertTrue(by_path["notes.txt"]["untracked"])
        self.assertEqual(by_path["notes.txt"]["added"], 2)

        diff_file = self.hive_dir / snap["diff_relpath"]
        self.assertTrue(diff_file.is_file())
        self.assertEqual(stat.S_IMODE(diff_file.stat().st_mode), 0o600)
        self.assertEqual(diff_file.stat().st_size, snap["diff_bytes"])
        text = diff_file.read_text(encoding="utf-8")
        self.assertIn("print('v2')", text)
        self.assertIn("+line1", text)

    def test_oversized_file_and_binary_caps_pre_read(self) -> None:
        wt = self._add_share_worker("bld-2")
        (wt / "big.txt").write_bytes(b"a" * (MAX_FILE_BYTES + 4096))
        (wt / "img.bin").write_bytes(b"\x00\x01\x02\x03binary")
        _git(wt, "add", "img.bin")
        _git(wt, "commit", "-m", "add binary")

        snap = capture_worker_review(self.store, self.repo, self.hive_dir, "bld-2", 1)
        self.assertIsNotNone(snap)
        assert snap is not None
        self.assertEqual(snap["truncated"], 1)
        files = {f["path"]: f for f in json.loads(snap["files_json"])}
        self.assertTrue(files["big.txt"]["truncated"])
        self.assertTrue(files["big.txt"]["untracked"])
        self.assertTrue(files["img.bin"]["binary"])
        self.assertEqual(files["img.bin"]["added"], 0)

        diff_text = (self.hive_dir / snap["diff_relpath"]).read_text(encoding="utf-8")
        self.assertIn("exceeds 512 KB cap", diff_text)
        self.assertNotIn("0102", diff_text)

    def test_snapshot_total_cap_2mb(self) -> None:
        wt = self._add_share_worker("bld-3")
        chunk = ("x" * 99 + "\n") * 4500  # ~450 KB per file (< 512 KB)
        for i in range(6):
            (wt / f"f{i}.txt").write_text(chunk, encoding="utf-8")

        snap = capture_worker_review(self.store, self.repo, self.hive_dir, "bld-3", 1)
        self.assertIsNotNone(snap)
        assert snap is not None
        self.assertEqual(snap["truncated"], 1)
        self.assertLessEqual(snap["diff_bytes"], MAX_SNAPSHOT_BYTES)
        files = json.loads(snap["files_json"])
        self.assertTrue(any(f["truncated"] for f in files))

    def test_git_error_and_timeout_non_blocking(self) -> None:
        self._add_share_worker("bld-4")
        with mock.patch("hivectl.review_capture._run_git", side_effect=subprocess.TimeoutExpired(["git"], 5.0)):
            snap = capture_worker_review(self.store, self.repo, self.hive_dir, "bld-4", 1)
        self.assertIsNone(snap)
        self.assertEqual(self.store.list_review_snapshots("bld-4"), [])

    def test_tracked_oversize_shrunk_base_budget_zero_newline_and_symlink(self) -> None:
        # 1. Tracked >512 KB base file shrunk to 10 bytes: base_sha blob size checked unconditionally
        (self.repo / "0_huge_base.txt").write_bytes((b"z" * 100 + b"\n") * 6000)
        _git(self.repo, "add", "0_huge_base.txt")
        _git(self.repo, "commit", "-m", "huge base")
        self.base_sha = _git(self.repo, "rev-parse", "HEAD")

        wt = self._add_share_worker("bld-5")
        (wt / "0_huge_base.txt").write_text("shrunk\n", encoding="utf-8")
        _git(wt, "commit", "-am", "shrink")

        # Also add a file that is truncated by MAX_SNAPSHOT_BYTES + following files when budget == 0
        from hivectl import review_capture as rc
        (wt / "first.txt").write_text(("a" * 50 + "\n") * 20, encoding="utf-8")
        (wt / "second.txt").write_text("b1\nb2\n", encoding="utf-8")
        (wt / "untracked_after.txt").write_text("u1\n", encoding="utf-8")
        _git(wt, "add", "first.txt", "second.txt")
        _git(wt, "commit", "-m", "more files")

        with mock.patch.object(rc, "MAX_SNAPSHOT_BYTES", 350):
            snap = capture_worker_review(self.store, self.repo, self.hive_dir, "bld-5", 1)
        self.assertIsNotNone(snap)
        assert snap is not None
        self.assertEqual(snap["truncated"], 1)
        files = {f["path"]: f for f in json.loads(snap["files_json"])}
        self.assertTrue(files["0_huge_base.txt"]["truncated"])
        self.assertTrue(files["second.txt"]["truncated"])
        self.assertTrue(files["untracked_after.txt"]["truncated"])
        diff_text = (self.hive_dir / snap["diff_relpath"]).read_text(encoding="utf-8")
        self.assertIn("exceeds 512 KB cap", diff_text)
        # Newline-safe truncation: every 'diff --git ' starts at line start
        for idx in range(1, len(diff_text)):
            if diff_text.startswith("diff --git ", idx):
                self.assertEqual(diff_text[idx - 1], "\n")

        # 2. Symlinked reviews/ directory rejected cleanly
        wt6 = self._add_share_worker("bld-sym")
        (wt6 / "app.py").write_text("print('v3')\n", encoding="utf-8")
        import shutil
        shutil.rmtree(self.hive_dir / "reviews")
        target = self.root / "outside"
        target.mkdir()
        (self.hive_dir / "reviews").symlink_to(target)
        self.assertIsNone(capture_worker_review(self.store, self.repo, self.hive_dir, "bld-sym", 1))
        self.assertEqual(list(target.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
