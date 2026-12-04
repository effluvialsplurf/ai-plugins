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

    def test_inherit_branch_fallback_ignores_unrelated_checked_out_branch(self) -> None:
        _git(self.repo, "checkout", "-b", "feat/x")
        (self.repo / "app.py").write_text("print('feat-1')\n", encoding="utf-8")
        _git(self.repo, "commit", "-am", "feat commit 1")
        (self.repo / "feat.py").write_text("x = 1\n", encoding="utf-8")
        _git(self.repo, "add", "feat.py")
        _git(self.repo, "commit", "-m", "feat commit 2")

        # Switch repo_root to main with unrelated commit + untracked file
        _git(self.repo, "checkout", "main")
        (self.repo / "unrelated.py").write_text("u = 99\n", encoding="utf-8")
        _git(self.repo, "add", "unrelated.py")
        _git(self.repo, "commit", "-m", "unrelated main commit")
        (self.repo / "scratch_untracked.txt").write_text("ignore me\n", encoding="utf-8")

        self.store.add_worker(
            "inh-br",
            "build feat/x",
            role="builder",
            workspace_mode="inherit",
            workspace_path=str(self.repo),
            branch_name="feat/x",
            base_sha=self.base_sha,
        )
        snap = capture_worker_review(self.store, self.repo, self.hive_dir, "inh-br", 1)
        self.assertIsNotNone(snap)
        assert snap is not None
        self.assertEqual(snap["capture_source"], "branch_fallback")
        self.assertEqual(snap["warning"], "")
        self.assertEqual(snap["commit_count"], 2)
        self.assertGreater(snap["diff_bytes"], 0)
        diff_text = (self.hive_dir / snap["diff_relpath"]).read_text(encoding="utf-8")
        self.assertIn("feat.py", diff_text)
        self.assertNotIn("unrelated.py", diff_text)
        self.assertNotIn("scratch_untracked.txt", diff_text)

    def test_share_empty_worktree_falls_back_to_repo_branch(self) -> None:
        wt = self._add_share_worker("bld-fb")
        # Worktree stays clean at base_sha; commit lands on feat/fb in repo_root
        _git(self.repo, "checkout", "-b", "feat/fb", self.base_sha)
        (self.repo / "app.py").write_text("print('from-repo')\n", encoding="utf-8")
        _git(self.repo, "commit", "-am", "repo branch commit")
        _git(self.repo, "checkout", "main")
        with self.store._write_tx() as conn:
            conn.execute("UPDATE workers SET branch_name = ? WHERE name = ?", ("feat/fb", "bld-fb"))
        self.assertEqual(_git(wt, "rev-parse", "HEAD"), self.base_sha)

        snap = capture_worker_review(self.store, self.repo, self.hive_dir, "bld-fb", 1)
        self.assertIsNotNone(snap)
        assert snap is not None
        self.assertEqual(snap["capture_source"], "branch_fallback")
        self.assertEqual(snap["commit_count"], 1)
        self.assertGreater(snap["diff_bytes"], 0)
        self.assertIn("fell back to branch", snap["warning"])
        msgs = self.store.read_board()["messages"]
        self.assertTrue(any("[review-warning]" in m["body"] and "@coordinator" in m["body"] for m in msgs))

    def test_zero_byte_builder_warning_and_board_post(self) -> None:
        # 1. inherit builder with dirty tracked edit in repo_root (no branch_name)
        (self.repo / "app.py").write_text("print('dirty')\n", encoding="utf-8")
        self.store.add_worker("bld-dirty", "edit", role="builder", workspace_mode="inherit", workspace_path=str(self.repo))
        snap = capture_worker_review(self.store, self.repo, self.hive_dir, "bld-dirty", 1)
        self.assertIsNotNone(snap)
        assert snap is not None
        self.assertEqual(snap["capture_source"], "none")
        self.assertEqual(snap["diff_bytes"], 0)
        self.assertIn("dirty tracked edits", snap["warning"])
        msgs = self.store.read_board()["messages"]
        self.assertTrue(any("[review-warning]" in m["body"] and "@coordinator" in m["body"] for m in msgs))

        # 2. reviewer role in inherit mode with dirty repo_root does not warn
        self.store.add_worker("rev-1", "review", role="reviewer", workspace_mode="inherit", workspace_path=str(self.repo))
        self.assertIsNone(capture_worker_review(self.store, self.repo, self.hive_dir, "rev-1", 1))

    def test_branch_arg_injection_rejected_and_missing_inherit_branch_none(self) -> None:
        # 1. Leading '-' branch_name rejected cleanly without executing git flags
        self.store.add_worker(
            "inh-inj",
            "inject",
            role="builder",
            workspace_mode="inherit",
            workspace_path=str(self.repo),
            branch_name="--upload-pack=evil",
            base_sha=self.base_sha,
        )
        snap1 = capture_worker_review(self.store, self.repo, self.hive_dir, "inh-inj", 1)
        self.assertIsNotNone(snap1)
        assert snap1 is not None
        self.assertEqual(snap1["capture_source"], "none")
        self.assertEqual(snap1["diff_bytes"], 0)
        self.assertEqual(snap1["warning"], "")

        # 2. Missing branch_name in inherit mode + dirty repo_root -> capture_source='none' + [review-warning]
        (self.repo / "app.py").write_text("print('dirty-missing-branch')\n", encoding="utf-8")
        self.store.add_worker(
            "inh-miss",
            "missing branch",
            role="builder",
            workspace_mode="inherit",
            workspace_path=str(self.repo),
            branch_name="feat/does-not-exist",
            base_sha=self.base_sha,
        )
        snap2 = capture_worker_review(self.store, self.repo, self.hive_dir, "inh-miss", 1)
        self.assertIsNotNone(snap2)
        assert snap2 is not None
        self.assertEqual(snap2["capture_source"], "none")
        self.assertIn("dirty tracked edits", snap2["warning"])
        msgs = self.store.read_board()["messages"]
        self.assertTrue(any("[review-warning]" in m["body"] and "inh-miss" in m["body"] and "@coordinator" in m["body"] for m in msgs))


if __name__ == "__main__":
    unittest.main()
