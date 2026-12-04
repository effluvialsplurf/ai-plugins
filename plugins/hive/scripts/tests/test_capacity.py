from __future__ import annotations

import os, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hivectl import capacity as cap
from hivectl.store import SwarmStore
from hivectl.worktree import WorkspaceManager


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@e.com", "-c", "commit.gpgsign=false", *args],
        cwd=str(cwd), capture_output=True, text=True, check=True,
    )


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init")
    (path / "README.md").write_text("hi\n", encoding="utf-8")
    _git(path, "add", "README.md")
    _git(path, "commit", "-m", "init")
    return path


def _seed_swarm(repo: Path, swarm_id: str, states: list[tuple[str, str]]) -> Path:
    db = repo / ".hive" / swarm_id / "board.db"
    with SwarmStore(db) as store:
        store.init_swarm(swarm_id, str(repo))
        for name, state in states:
            store.add_worker(name, f"task {name}", workspace_mode="inherit", workspace_path=str(repo))
            if state == "working":
                store.claim_runnable_workers(10)
            elif state == "killing":
                store.mark_killing(name)
            elif state == "stopped":
                store.mark_stopped(name, 0, "err")
            elif state == "killed":
                store.mark_killed(name)
    return db


class TestCapacityProfile(unittest.TestCase):
    def test_profile_formula_mid_high_low(self) -> None:
        mid = cap.profile_capacity(".", cpu_count=8, avail_ram_gib=8.0, free_disk_gib=20.0)
        self.assertEqual((mid.min_concurrent, mid.max_concurrent, mid.recommended, mid.max_worktrees), (1, 4, 4, 12))
        high = cap.profile_capacity(".", cpu_count=32, avail_ram_gib=64.0, free_disk_gib=100.0)
        self.assertEqual((high.max_concurrent, high.recommended, high.max_worktrees), (8, 4, 12))
        low = cap.profile_capacity(".", cpu_count=1, avail_ram_gib=1.0, free_disk_gib=1.0)
        self.assertEqual((low.min_concurrent, low.max_concurrent, low.recommended, low.max_worktrees), (1, 1, 1, 2))
        with self.assertRaises(ValueError):
            cap.profile_capacity(".", ram_per_worker_gib=0)
        for bad_kw in (
            {"cpu_count": 0}, {"cpu_count": True}, {"avail_ram_gib": -1.0},
            {"avail_ram_gib": float("nan")}, {"free_disk_gib": float("inf")}, {"free_disk_gib": True},
        ):
            with self.subTest(bad_kw=bad_kw), self.assertRaises(ValueError):
                cap.profile_capacity(".", **bad_kw)
        with mock.patch("shutil.disk_usage", side_effect=OSError("bad mount")):
            fail_closed = cap.profile_capacity("/nonexistent", cpu_count=8, avail_ram_gib=16.0)
            self.assertEqual(fail_closed.free_disk_gib, 0.0)

    def test_meminfo_parsing_prefers_available_and_falls_back_to_free(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "meminfo"
            p.write_text("MemTotal: 16777216 kB\nMemFree: 2097152 kB\nMemAvailable: 8388608 kB\n", encoding="utf-8")
            self.assertAlmostEqual(cap._read_meminfo_gib(p), 8.0, places=3)
            p.write_text("MemTotal: 16777216 kB\nMemFree: 3145728 kB\n", encoding="utf-8")
            self.assertAlmostEqual(cap._read_meminfo_gib(p), 3.0, places=3)
            self.assertIsNone(cap._read_meminfo_gib(Path(td) / "missing"))


class TestKnownSwarmsAndLock(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache = Path(self.tmp.name) / "cache"

    def test_register_prune_permissions_corrupt_and_env(self) -> None:
        db1, db2 = Path(self.tmp.name) / "a.db", Path(self.tmp.name) / "b.db"
        db1.write_text("", encoding="utf-8")
        db2.write_text("", encoding="utf-8")
        cap.register_swarm_db(db1, cache_dir=self.cache)
        cap.register_swarm_db(db2, cache_dir=self.cache)
        reg = self.cache / "known-swarms.json"
        self.assertEqual(os.stat(reg).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(self.cache).st_mode & 0o777, 0o700)
        self.assertEqual(len(cap.list_known_swarm_dbs(cache_dir=self.cache)), 2)
        db1.unlink()
        before_text = reg.read_text(encoding="utf-8")
        self.assertEqual(cap.list_known_swarm_dbs(cache_dir=self.cache), [db2.resolve()])
        self.assertEqual(reg.read_text(encoding="utf-8"), before_text)  # B2: default read is side-effect-free
        self.assertEqual(cap.list_known_swarm_dbs(cache_dir=self.cache, prune=True), [db2.resolve()])
        self.assertNotEqual(reg.read_text(encoding="utf-8"), before_text)
        reg.write_text("{corrupt", encoding="utf-8")
        self.assertEqual(cap.list_known_swarm_dbs(cache_dir=self.cache), [])
        with mock.patch.dict(os.environ, {"HIVE_CACHE_DIR": "/tmp/hc", "XDG_CACHE_HOME": "/tmp/xdg"}, clear=False):
            self.assertEqual(cap.default_cache_dir(), Path("/tmp/hc"))
        with mock.patch.dict(os.environ, {"HIVE_CACHE_DIR": "", "XDG_CACHE_HOME": "/tmp/xdg"}, clear=False):
            self.assertEqual(cap.default_cache_dir(), Path("/tmp/xdg/ai-plugins"))

    def test_symlink_safety_and_reentrant_lock(self) -> None:  # B1, B2
        real_dir = Path(self.tmp.name) / "real"
        real_dir.mkdir()
        sym_dir = Path(self.tmp.name) / "sym-cache"
        sym_dir.symlink_to(real_dir)
        with self.assertRaises(OSError):
            with cap.admission_lock(cache_dir=sym_dir):
                pass
        self.cache.mkdir(mode=0o700)
        victim = Path(self.tmp.name) / "victim"
        victim.write_text("x", encoding="utf-8")
        (self.cache / "hive-admission.lock").symlink_to(victim)
        with self.assertRaises(OSError):
            with cap.admission_lock(cache_dir=self.cache):
                pass
        (self.cache / "hive-admission.lock").unlink()
        (self.cache / "known-swarms.json").symlink_to(victim)
        with self.assertRaises(OSError):
            cap.list_known_swarm_dbs(cache_dir=self.cache)
        with self.assertRaises(OSError):
            cap.register_swarm_db(victim, cache_dir=self.cache)
        (self.cache / "known-swarms.json").unlink()
        with cap.admission_lock(cache_dir=self.cache):
            with cap.admission_lock(cache_dir=self.cache):
                cap.register_swarm_db(victim, cache_dir=self.cache)

    def test_admission_lock_serializes_concurrent_callers(self) -> None:
        order: list[str] = []
        entered = threading.Event()
        def holder() -> None:
            with cap.admission_lock(cache_dir=self.cache):
                order.append("t1-enter"); entered.set(); time.sleep(0.15); order.append("t1-exit")
        t = threading.Thread(target=holder)
        t.start()
        self.assertTrue(entered.wait(2.0))
        with cap.admission_lock(cache_dir=self.cache):
            order.append("t2-enter")
        t.join(2.0)
        self.assertEqual(order, ["t1-enter", "t1-exit", "t2-enter"])


class TestCheckAdmission(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cache = self.root / "cache"
        self.repo_a, self.repo_b = _init_repo(self.root / "repo-a"), _init_repo(self.root / "repo-b")

    def test_cross_repo_active_count_cap_and_override(self) -> None:  # CUJ-7
        db_a = _seed_swarm(self.repo_a, "s1", [("w1", "working"), ("w2", "killing"), ("w3", "waiting"), ("w4", "killed")])
        db_b = _seed_swarm(self.repo_b, "s2", [("w5", "working"), ("w6", "stopped")])
        cap.register_swarm_db(db_a, cache_dir=self.cache)
        cap.register_swarm_db(db_b, cache_dir=self.cache)
        prof = cap.profile_capacity(self.repo_a, cpu_count=8, avail_ram_gib=8.0, free_disk_gib=20.0)
        ok = cap.check_admission(self.repo_a, starting=1, profile=prof, cache_dir=self.cache)
        self.assertTrue(ok.allowed)
        self.assertEqual(ok.host_active, 3)
        self.assertTrue(any("80%" in w for w in ok.warnings))
        denied = cap.check_admission(self.repo_a, starting=2, profile=prof, cache_dir=self.cache)
        self.assertFalse(denied.allowed)
        self.assertIn("--force-capacity", denied.reason)
        over = cap.check_admission(self.repo_a, starting=2, profile=prof, cache_dir=self.cache, cfg={"hive": {"capacity": {"override": 6}}})
        self.assertTrue(over.allowed)
        self.assertEqual(over.host_max_concurrent, 6)
        for bad_over in (0, -2, True, "4"):
            with self.assertRaises(ValueError):
                cap.check_admission(self.repo_a, profile=prof, cache_dir=self.cache, cfg={"hive": {"capacity": {"override": bad_over}}})

    def test_low_ram_disk_thresholds_and_force_capacity(self) -> None:  # EDGE-7
        r1 = cap.check_admission(self.repo_a, profile=cap.profile_capacity(self.repo_a, cpu_count=8, avail_ram_gib=3.5, free_disk_gib=20.0), cache_dir=self.cache)
        self.assertTrue(r1.allowed and any("RAM" in w for w in r1.warnings))
        r2 = cap.check_admission(self.repo_a, profile=cap.profile_capacity(self.repo_a, cpu_count=8, avail_ram_gib=16.0, free_disk_gib=3.5), cache_dir=self.cache)
        self.assertTrue(r2.allowed and any("disk" in w for w in r2.warnings))
        for bad in (
            cap.profile_capacity(self.repo_a, cpu_count=8, avail_ram_gib=1.5, free_disk_gib=20.0),
            cap.profile_capacity(self.repo_a, cpu_count=8, avail_ram_gib=16.0, free_disk_gib=1.5),
        ):
            refused = cap.check_admission(self.repo_a, profile=bad, cache_dir=self.cache)
            self.assertFalse(refused.allowed)
            self.assertIn("--force-capacity", refused.reason)
            forced = cap.check_admission(self.repo_a, profile=bad, force_capacity=True, cache_dir=self.cache)
            self.assertTrue(forced.allowed and not forced.reason and forced.warnings)

    def test_share_worktree_cap_enforced(self) -> None:
        wm, sdir = WorkspaceManager(), self.repo_a / ".hive" / "s1"
        wm.create_v2(self.repo_a, sdir, "w1", "share", swarm_id="s1")
        wm.create_v2(self.repo_a, sdir, "w2", "share", swarm_id="s1")
        prof = cap.profile_capacity(self.repo_a, cpu_count=8, avail_ram_gib=16.0, free_disk_gib=2.5)
        refused = cap.check_admission(self.repo_a, workspace_mode="share", profile=prof, cache_dir=self.cache)
        self.assertFalse(refused.allowed)
        self.assertIn("max_worktrees", refused.reason)
        self.assertIn("--force-capacity", refused.reason)
        self.assertTrue(cap.check_admission(self.repo_a, workspace_mode="inherit", profile=prof, cache_dir=self.cache).allowed)
        self.assertTrue(cap.check_admission(self.repo_a, workspace_mode="share", starting=0, profile=prof, cache_dir=self.cache).allowed)


if __name__ == "__main__":
    unittest.main()
