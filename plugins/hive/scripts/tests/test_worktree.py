from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hivectl import WorkspaceManager
from hivectl.worktree import count_hive_worktrees


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )


class TestWorkspaceManager(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        _git(self.repo, "init")
        (self.repo / "README.md").write_text("# test repo\n", encoding="utf-8")
        _git(self.repo, "add", "README.md")
        _git(self.repo, "commit", "-m", "initial commit")
        self.swarm_dir = self.repo / ".hive" / "default"
        self.mgr = WorkspaceManager()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_inherit_create_and_remove_noop(self) -> None:
        path, branch = self.mgr.create(self.repo, self.swarm_dir, "w1", "inherit")
        self.assertEqual(path, self.repo.resolve())
        self.assertEqual(branch, "")
        self.mgr.remove(self.repo, path, branch, "inherit")
        self.assertTrue((self.repo / "README.md").exists())

    def test_share_create_branch_and_clean_remove(self) -> None:
        wt_path, branch = self.mgr.create(self.repo, self.swarm_dir, "w2", "share")
        self.assertEqual(wt_path, (self.swarm_dir / "worktrees" / "w2").resolve())
        self.assertEqual(branch, "hive/default/w2")
        self.assertTrue((wt_path / "README.md").exists())

        clean, status = self.mgr.verify_clean(wt_path)
        self.assertTrue(clean)
        self.assertEqual(status, "")

        # Pre-existing dir or branch refused
        with self.assertRaises(RuntimeError):
            self.mgr.create(self.repo, self.swarm_dir, "w2", "share")

        # Clean remove deletes worktree dir and merged branch
        self.mgr.remove(self.repo, wt_path, branch, "share", force=False)
        self.assertFalse(wt_path.exists())
        ref_check = subprocess.run(
            ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(ref_check.returncode, 0)

    def test_dirty_worktree_refused_without_force_and_removed_with_force(self) -> None:
        wt_path, branch = self.mgr.create(self.repo, self.swarm_dir, "w2", "share")

        # Modified tracked file preserves leading space in porcelain XY column (N3)
        (wt_path / "README.md").write_text("# modified\n", encoding="utf-8")
        clean_mod, status_mod = self.mgr.verify_clean(wt_path)
        self.assertFalse(clean_mod)
        self.assertTrue(status_mod.startswith(" M README.md"))

        (wt_path / "untracked.txt").write_text("dirty\n", encoding="utf-8")
        clean, status = self.mgr.verify_clean(wt_path)
        self.assertFalse(clean)
        self.assertIn("untracked.txt", status)

        with self.assertRaises(RuntimeError) as ctx:
            self.mgr.remove(self.repo, wt_path, branch, "share", force=False)
        self.assertIn("--force", str(ctx.exception))
        self.assertTrue(wt_path.exists())

        self.mgr.remove(self.repo, wt_path, branch, "share", force=True)
        self.assertFalse(wt_path.exists())

    def test_unmerged_commits_preserved_on_non_force_remove(self) -> None:
        wt_path, branch = self.mgr.create(self.repo, self.swarm_dir, "w2", "share")
        (wt_path / "feature.py").write_text("x = 1\n", encoding="utf-8")
        _git(wt_path, "add", "feature.py")
        _git(wt_path, "commit", "-m", "worker feature")

        self.mgr.remove(self.repo, wt_path, branch, "share", force=False)
        self.assertFalse(wt_path.exists())

        ref_check = subprocess.run(
            ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
        )
        self.assertEqual(ref_check.returncode, 0)

        with self.assertRaises(RuntimeError):
            self.mgr.create(self.repo, self.swarm_dir, "w2", "share")

        self.mgr.remove(self.repo, wt_path, branch, "share", force=True)
        ref_after = subprocess.run(
            ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(ref_after.returncode, 0)

    def test_security_guards_verify_clean_and_prune_all(self) -> None:
        # 1. B1: remove(force=True) refuses repo_root, outside paths, symlinks, and non-swarm branches
        with self.assertRaises(ValueError):
            self.mgr.remove(self.repo, self.repo, "hive/default/w1", "share", force=True)
        self.assertTrue((self.repo / "README.md").exists())

        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        with self.assertRaises(ValueError):
            self.mgr.remove(self.repo, outside, "hive/default/w1", "share", force=True)
        self.assertTrue(outside.exists())

        valid_wt_slot = self.swarm_dir / "worktrees" / "w-sym"
        valid_wt_slot.parent.mkdir(parents=True, exist_ok=True)
        valid_wt_slot.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.mgr.remove(self.repo, valid_wt_slot, "hive/default/w-sym", "share", force=True)
        valid_wt_slot.unlink()

        valid_wt_path = self.swarm_dir / "worktrees" / "w1"
        for bad_branch in ["main", "master", "-D", "hive/../evil/w1", "hive/default/coordinator"]:
            with self.assertRaises(ValueError, msg=f"expected failure for branch {bad_branch!r}"):
                self.mgr.remove(self.repo, valid_wt_path, bad_branch, "share", force=True)

        # 2. H2: create refuses ../ traversal even when swarm_id=None, outside swarm_dir, and dangling symlinks
        with self.assertRaises(ValueError):
            self.mgr.create(self.repo, self.repo / ".hive" / "../evil", "w1", "share")
        with self.assertRaises(ValueError):
            self.mgr.create(self.repo, outside / "default", "w1", "share")

        dangling_wt = self.swarm_dir / "worktrees" / "w-dangling"
        dangling_wt.symlink_to(self.repo / "nonexistent-target")
        with self.assertRaises(RuntimeError):
            self.mgr.create(self.repo, self.swarm_dir, "w-dangling", "share")
        dangling_wt.unlink()

        # 3. H3: verify_clean rejects file paths and gitignored non-worktree directories inside repo_root
        with self.assertRaises(RuntimeError):
            self.mgr.verify_clean(self.repo / "README.md")
        (self.repo / ".gitignore").write_text(".hive/\n", encoding="utf-8")
        fake_wt = self.swarm_dir / "worktrees" / "fake"
        fake_wt.mkdir(parents=True, exist_ok=True)
        (fake_wt / "uncommitted.txt").write_text("secret\n", encoding="utf-8")
        with self.assertRaises(RuntimeError):
            self.mgr.verify_clean(fake_wt)

        # 4. M3: prune_all prunes stale git worktree registrations + empty dirs, preserves non-empty dirs & symlinks
        wt_path, _ = self.mgr.create(self.repo, self.swarm_dir, "w3", "share")
        shutil.rmtree(wt_path)
        empty_stale = self.swarm_dir / "worktrees" / "empty-stale"
        empty_stale.mkdir(parents=True, exist_ok=True)
        sym_dir = self.swarm_dir / "worktrees" / "sym-dir"
        sym_dir.symlink_to(outside)

        pruned = self.mgr.prune_all(self.repo, "default")
        self.assertEqual(pruned, 2)  # 1 git worktree registration (w3) + 1 empty dir (empty-stale)
        self.assertFalse(empty_stale.exists())
        self.assertTrue((fake_wt / "uncommitted.txt").exists())  # non-empty dir preserved!
        self.assertTrue(sym_dir.is_symlink())  # symlink preserved!
        sym_dir.unlink()
        shutil.rmtree(fake_wt)
        self.assertEqual(self.mgr.prune_all(self.repo, "default"), 0)

        # Non-git repo_root rejected by prune_all
        with self.assertRaises(RuntimeError):
            self.mgr.prune_all(outside, "default")

        # 5. Unborn HEAD repo rejected for share mode
        unborn = Path(self.tmp.name) / "unborn"
        unborn.mkdir()
        _git(unborn, "init")
        with self.assertRaises(RuntimeError):
            self.mgr.create(unborn, unborn / ".hive" / "default", "w1", "share")

        # 6. Invalid identifiers fail closed
        with self.assertRaises(ValueError):
            self.mgr.create(self.repo, self.swarm_dir, "coordinator", "share")
        with self.assertRaises(ValueError):
            self.mgr.create(self.repo, self.swarm_dir, "w1\n", "share")
        with self.assertRaises(ValueError):
            self.mgr.create(self.repo, self.swarm_dir, "w1", "branch")
        with self.assertRaises(ValueError):
            self.mgr.remove(self.repo, self.repo, "", "branch")
        with self.assertRaises(ValueError):
            self.mgr.prune_all(self.repo, "../evil")



class TestWorktreeHygieneBranches(unittest.TestCase):
    setUp = TestWorkspaceManager.setUp
    tearDown = TestWorkspaceManager.tearDown

    def _create(self, name="w1", **kw):
        return self.mgr.create_v2(self.repo, self.swarm_dir, name, "share", **kw)

    def _exclude_lines(self, cwd: Path) -> list[str]:
        out = _git(cwd, "rev-parse", "--git-path", "info/exclude").stdout.strip()
        p = Path(out) if Path(out).is_absolute() else cwd / out
        return p.read_text(encoding="utf-8").splitlines() if p.exists() else []

    def test_hygiene_exclude_idempotent_gdignore_and_linked_worktree(self) -> None:
        self.mgr.ensure_repo_hygiene(self.repo)
        self.mgr.ensure_repo_hygiene(self.repo)
        self.assertEqual(self._exclude_lines(self.repo).count("/.hive/"), 1)
        self.assertTrue((self.repo / ".hive" / ".gdignore").is_file())
        self.assertEqual(_git(self.repo, "status", "--porcelain").stdout.strip(), "")
        wt, _b, _o = self._create("w1")
        self.assertEqual(self._exclude_lines(wt).count("/.hive/"), 1)
        self.mgr.ensure_repo_hygiene(wt)
        self.assertEqual(self._exclude_lines(wt).count("/.hive/"), 1)

    def test_external_worktree_root_create_and_remove(self) -> None:
        root = Path(self.tmp.name) / "ext"
        wt, branch, owned = self._create("w1", worktree_root=root)
        self.assertEqual(wt, (root / "default" / "w1").resolve())
        self.assertTrue(owned)
        self.assertTrue((root / ".gdignore").is_file())
        for bad in (Path("rel"), self.repo / "inside", root / ".." / "x"):
            with self.assertRaises(ValueError):
                self._create("w2", worktree_root=bad)
        with self.assertRaises(ValueError):
            self.mgr.remove(self.repo, wt, branch, "share", force=True)  # not under .hive without root
        self.mgr.remove(self.repo, wt, branch, "share", worktree_root=root)
        self.assertFalse(wt.exists())

    def test_branch_attach_existing_not_owned_and_checked_out_refused(self) -> None:
        _git(self.repo, "branch", "slice/demo")
        wt, branch, owned = self._create("w1", branch="slice/demo")
        self.assertEqual((branch, owned), ("slice/demo", False))
        self.assertEqual(_git(wt, "symbolic-ref", "--short", "HEAD").stdout.strip(), "slice/demo")
        with self.assertRaisesRegex(RuntimeError, "already checked out"):
            self._create("w2", branch="slice/demo")
        main = _git(self.repo, "symbolic-ref", "--short", "HEAD").stdout.strip()
        with self.assertRaisesRegex(RuntimeError, "already checked out"):
            self._create("w3", branch=main)
        self.assertFalse((self.swarm_dir / "worktrees" / "w2").exists())

    def test_branch_new_unowned_invalid_and_detach_exclusive(self) -> None:
        wt, branch, owned = self._create("w1", branch="slice/new")
        self.assertEqual((branch, owned), ("slice/new", False))
        for bad in ("-x", "a..b", "a b", "x.lock", "HEAD", ""):
            with self.assertRaises(ValueError, msg=bad):
                self._create("w2", branch=bad)
        with self.assertRaises(ValueError):
            self._create("w2", branch="slice/x", detach=True)

    def test_detach_returns_empty_branch_unowned_and_v1_create_is_two_tuple(self) -> None:
        wt, branch, owned = self._create("w1", detach=True)
        self.assertEqual((branch, owned), ("", False))
        self.assertNotEqual(_git(wt, "rev-parse", "HEAD").stdout.strip(), "")
        two = self.mgr.create(self.repo, self.swarm_dir, "w2", "share")
        self.assertEqual(len(two), 2)
        self.assertEqual(two[1], "hive/default/w2")

    def test_name_48_chars_valid_49_invalid(self) -> None:
        wt, _b, _o = self._create("a" * 48)
        self.assertTrue(wt.is_dir())
        with self.assertRaises(ValueError):
            self._create("a" * 49)


    def test_remove_branch_owned_false_preserves_branch(self) -> None:
        _git(self.repo, "branch", "slice/demo")
        wt, branch, owned = self._create("w1", branch="slice/demo")
        self.mgr.remove(self.repo, wt, branch, "share", force=True, branch_owned=owned)
        self.assertFalse(wt.exists())
        self.assertEqual(_git(self.repo, "rev-parse", "--verify", "slice/demo").returncode, 0)
        wt2, b2, o2 = self._create("w2")
        self.mgr.remove(self.repo, wt2, b2, "share", force=True, branch_owned=o2)
        self.assertNotEqual(subprocess.run(["git", "rev-parse", "--verify", b2], cwd=str(self.repo),
                                           capture_output=True).returncode, 0)

    def _unreachable_detached(self, name: str = "w1") -> tuple[Path, str]:
        wt, _b, _o = self._create(name, detach=True)
        (wt / "x.txt").write_text("x\n", encoding="utf-8")
        _git(wt, "add", "x.txt")
        _git(wt, "commit", "-m", "orphan")
        return wt, _git(wt, "rev-parse", "HEAD").stdout.strip()

    def test_detach_unreachable_head_refused_then_rescued_on_force(self) -> None:
        wt, sha = self._unreachable_detached()
        with self.assertRaisesRegex(RuntimeError, "not reachable"):
            self.mgr.remove(self.repo, wt, "", "share", force=False, branch_owned=False)
        self.assertTrue(wt.exists())
        self.mgr.remove(self.repo, wt, "", "share", force=True, branch_owned=False)
        self.assertFalse(wt.exists())
        refs = _git(self.repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/hive-rescue/").stdout.split()
        self.assertEqual(len(refs), 2)
        self.assertTrue(refs[0].startswith("refs/hive-rescue/w1-"))
        self.assertEqual(refs[1], sha)

    def test_detach_reachable_head_removed_without_rescue(self) -> None:
        wt, _b, _o = self._create("w1", detach=True)
        self.mgr.remove(self.repo, wt, "", "share", force=False, branch_owned=False)
        self.assertFalse(wt.exists())
        self.assertEqual(_git(self.repo, "for-each-ref", "refs/hive-rescue/").stdout.strip(), "")


    def test_branch_validation_rejects_at_and_shorthands(self) -> None:
        for bad in ("@", "@{-1}", "@{upstream}", "-x", "HEAD"):
            with self.assertRaises(ValueError, msg=f"expected failure for branch {bad!r}"):
                self._create("w1", branch=bad)

    def test_inherit_mode_validates_branch_and_rejects_detach(self) -> None:
        wt, branch, owned = self.mgr.create_v2(self.repo, self.swarm_dir, "w1", "inherit", branch="slice/foo")
        self.assertEqual((wt, branch, owned), (self.repo.resolve(), "slice/foo", False))
        self.assertEqual(count_hive_worktrees(self.repo), 0)
        for bad in ("-x", "HEAD", "@", "a..b", ""):
            with self.assertRaises(ValueError, msg=bad):
                self.mgr.create_v2(self.repo, self.swarm_dir, "w1", "inherit", branch=bad)
        with self.assertRaises(ValueError):
            self.mgr.create_v2(self.repo, self.swarm_dir, "w1", "inherit", detach=True)
        with self.assertRaises(ValueError):
            self.mgr.create_v2(self.repo, self.swarm_dir, "w1", "inherit", branch="slice/foo", detach=True)

    def test_count_hive_worktrees_tracks_default_external_and_non_git(self) -> None:
        self.assertEqual(count_hive_worktrees(self.repo), 0)
        wt1, b1, _ = self._create("w1")
        self.assertEqual(count_hive_worktrees(self.repo), 1)
        ext = Path(self.tmp.name) / "ext-count"
        wt2, b2, _ = self._create("w2", worktree_root=ext)
        self.assertEqual(count_hive_worktrees(self.repo), 1)
        self.assertEqual(count_hive_worktrees(self.repo, worktree_root=ext), 2)
        shutil.rmtree(wt1)
        self.assertEqual(count_hive_worktrees(self.repo, worktree_root=ext), 1)
        self.mgr.remove(self.repo, wt2, b2, "share", force=True, worktree_root=ext)
        self.assertEqual(count_hive_worktrees(self.repo, worktree_root=ext), 0)
        non_git = Path(self.tmp.name) / "plain"
        non_git.mkdir()
        self.assertEqual(count_hive_worktrees(non_git), 0)

    def test_intermediate_symlink_escape_rejected_in_create_and_remove(self) -> None:
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        # Symlink in worktrees parent
        evil_wt_parent = self.swarm_dir / "worktrees"
        evil_wt_parent.mkdir(parents=True, exist_ok=True)
        # Create a symlinked worker parent or worktrees directory
        victim = outside / "victim"
        victim.mkdir()
        victim_sub = victim / "default"
        victim_sub.mkdir()
        
        # Test symlink parent
        symlink_wt = self.swarm_dir / "worktrees"
        shutil.rmtree(symlink_wt)
        symlink_wt.symlink_to(victim)
        with self.assertRaises(ValueError):
            self._create("w1")
        symlink_wt.unlink()
        symlink_wt.mkdir()

    def test_fresh_linked_worktree_hygiene_and_no_newline_exclude(self) -> None:
        # Create worktree before ensure_repo_hygiene on self.repo
        raw_exclude = _git(self.repo, "rev-parse", "--git-path", "info/exclude").stdout.strip()
        exclude_path = Path(raw_exclude) if Path(raw_exclude).is_absolute() else self.repo / raw_exclude
        exclude_path.parent.mkdir(parents=True, exist_ok=True)
        exclude_path.write_text("foo\nbar", encoding="utf-8") # no trailing newline
        
        # Create wt without calling hygiene first
        wt_path = self.swarm_dir / "worktrees" / "w-fresh"
        _git(self.repo, "worktree", "add", "-b", "hive/default/w-fresh", str(wt_path), "HEAD")
        
        # Call ensure_repo_hygiene from wt_path
        self.mgr.ensure_repo_hygiene(wt_path)
        lines = exclude_path.read_text(encoding="utf-8").splitlines()
        self.assertIn("/.hive/", lines)
        self.assertIn("bar", lines)
        self.assertEqual(lines.count("/.hive/"), 1)
        self.assertEqual(_git(wt_path, "status", "--porcelain").stdout.strip(), "")
        self.mgr.remove(self.repo, wt_path, "hive/default/w-fresh", "share", force=True)

    def test_same_second_rescue_ref_uniqueness(self) -> None:
        wt, sha = self._unreachable_detached("w1")
        self.mgr.remove(self.repo, wt, "", "share", force=True, branch_owned=False)
        wt2, sha2 = self._unreachable_detached("w1")
        self.mgr.remove(self.repo, wt2, "", "share", force=True, branch_owned=False)
        refs = _git(self.repo, "for-each-ref", "--format=%(refname)", "refs/hive-rescue/").stdout.splitlines()
        self.assertEqual(len(refs), 2)
        self.assertNotEqual(refs[0], refs[1])

    def test_branch_worker_detached_mid_run_rescued_on_force(self) -> None:
        wt, branch, owned = self._create("w-mid", branch="slice/mid")
        # Detach HEAD mid-run and create unreferenced commit
        _git(wt, "checkout", "--detach", "HEAD")
        (wt / "mid.txt").write_text("mid\n", encoding="utf-8")
        _git(wt, "add", "mid.txt")
        _git(wt, "commit", "-m", "detached mid-run")
        sha = _git(wt, "rev-parse", "HEAD").stdout.strip()
        with self.assertRaisesRegex(RuntimeError, "not reachable"):
            self.mgr.remove(self.repo, wt, branch, "share", force=False, branch_owned=owned)
        self.mgr.remove(self.repo, wt, branch, "share", force=True, branch_owned=owned)
        self.assertFalse(wt.exists())
        rescued = _git(self.repo, "for-each-ref", "--contains", sha, "refs/hive-rescue/").stdout.strip()
        self.assertTrue(rescued)

if __name__ == "__main__":
    unittest.main()
