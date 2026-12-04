from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hivectl import SwarmStore, parse_mentions, validate_ident
from hivectl.store import CURRENT_SCHEMA_VERSION, migrate_all


class TestSwarmStore(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db_path = self.root / ".hive" / "default" / "board.db"
        self.store = SwarmStore(self.db_path)

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_validate_ident_and_parse_mentions(self) -> None:
        self.assertEqual(validate_ident("default", "swarm"), "default")
        self.assertEqual(validate_ident("s_1-a", "swarm"), "s_1-a")
        self.assertEqual(validate_ident("worker-1", "worker"), "worker-1")
        self.assertEqual(validate_ident("a" * 48, "worker"), "a" * 48)

        for bad_swarm in ["", "../evil", "UPPER", "-start", "_start", "a" * 33, "bad/id", "default\n", "s1\r\n"]:
            with self.assertRaises(ValueError, msg=f"expected failure for {bad_swarm!r}"):
                validate_ident(bad_swarm, "swarm")

        for bad_worker in [
            "", "../evil", "UPPER", "-w", "a" * 49, "all", "coordinator", "system",
            "w1\n", "coordinator\n", "all\n", "system\n",
        ]:
            with self.assertRaises(ValueError, msg=f"expected failure for {bad_worker!r}"):
                validate_ident(bad_worker, "worker")

        with self.assertRaises(ValueError):
            validate_ident("valid", "unknown_kind")

        long_name = "w" + ("_x" * 23) + "9"  # 48 chars
        mentions = parse_mentions(f"hi @worker-1, @{long_name}, email user@example.com, @all and @worker-1 again (@UPPER @{'z'*49} ignored)")
        self.assertEqual(mentions, ["worker-1", long_name, "all"])

    def test_init_add_worker_and_read_board_modes(self) -> None:
        with self.assertRaises(RuntimeError):
            self.store.get_meta()

        with self.assertRaises(ValueError):
            self.store.init_swarm("default", str(self.root), max_concurrent=0)
        with self.assertRaises(ValueError):
            self.store.init_swarm("default", str(self.root), max_turns=0)

        meta = self.store.init_swarm("default", str(self.root), title="Test Swarm")
        self.assertEqual(meta["swarm_id"], "default")
        self.assertEqual(meta["title"], "Test Swarm")

        # Idempotent re-init on same swarm_id updates title/default_model
        meta2 = self.store.init_swarm("default", str(self.root), title="", default_model="sonnet")
        self.assertEqual(meta2["title"], "Test Swarm")
        self.assertEqual(meta2["default_model"], "sonnet")

        with self.assertRaises(ValueError):
            self.store.init_swarm("other", str(self.root))

        updated = self.store.set_title("Renamed Swarm")
        self.assertEqual(updated["title"], "Renamed Swarm")

        w1 = self.store.add_worker("w1", "do task")
        self.assertEqual(w1["name"], "w1")
        self.assertEqual(w1["state"], "waiting")
        self.assertEqual(w1["permission_mode"], "readonly")
        self.assertEqual(w1["workspace_mode"], "inherit")
        self.assertEqual(w1["workspace_path"], str(self.root))
        self.assertEqual(w1["brief_seq"], 1)
        self.assertTrue(w1["worker_token"])

        # share mode requires non-empty workspace_path; invalid sender or duplicate worker rolls back cleanly
        with self.assertRaises(ValueError):
            self.store.add_worker("w-share", "share task", workspace_mode="share", workspace_path="")
        with self.assertRaises(ValueError):
            self.store.add_worker("w-bad-sender", "task", sender="w-bad-sender")
        with self.assertRaises(ValueError):
            self.store.add_worker("w-bad-fork", "task", fork_from="nonexistent")
        with self.assertRaises(ValueError):
            self.store.add_worker("w1", "duplicate active worker")
        self.assertEqual(len(self.store.list_workers()), 1)
        self.assertEqual(self.store.read_board()["head_seq"], 1)

        p2 = self.store.post_message("coordinator", "@w1 follow up")
        p3 = self.store.post_message("human", "general note @all")
        self.assertEqual((p2["seq"], p3["seq"]), (2, 3))

        # Default read_board: newest limit in ascending seq order
        res_all = self.store.read_board(limit=2)
        self.assertEqual(res_all["head_seq"], 3)
        self.assertEqual([m["seq"] for m in res_all["messages"]], [2, 3])
        self.assertEqual(res_all["messages"][0]["mentions"], ["w1"])

        # since mode: oldest after since
        res_since = self.store.read_board(since=1, limit=1)
        self.assertEqual([m["seq"] for m in res_since["messages"]], [2])

        # seqs mode: accepts both lists and single-pass generators/iterators
        res_seqs = self.store.read_board(seqs=(s for s in [3, 1, 99]), since=2, limit=1)
        self.assertEqual([m["seq"] for m in res_seqs["messages"]], [1, 3])

        # status mode: never exposes worker_token
        res_status = self.store.read_board(status=True)
        self.assertEqual(res_status["swarm_id"], "default")
        self.assertEqual(res_status["title"], "Renamed Swarm")
        self.assertEqual(res_status["head_seq"], 3)
        self.assertEqual(len(res_status["workers"]), 1)
        self.assertNotIn("worker_token", res_status["workers"][0])
        self.assertNotIn("worker_token", self.store.list_workers()[0])

    def test_concurrent_16_threads_wal_writes_and_clean_close(self) -> None:
        self.store.init_swarm("default", str(self.root))
        w1 = self.store.add_worker("w1", "initial brief")
        token = w1["worker_token"]

        errors: list[Exception] = []
        barrier = threading.Barrier(16)

        def worker_fn(idx: int) -> None:
            try:
                barrier.wait(timeout=5.0)
                for j in range(5):
                    if idx % 2 == 0:
                        self.store.post_message("coordinator", f"coord-{idx}-{j} @w1")
                    else:
                        self.store.post_message("w1", f"w1-{idx}-{j} @coordinator", token=token)
                    snap = self.store.read_board(limit=5)
                    for m in snap["messages"]:
                        if m["seq"] > snap["head_seq"]:
                            raise AssertionError(f"Snapshot inversion: seq {m['seq']} > head {snap['head_seq']}")
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=worker_fn, args=(i,)) for i in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15.0)

        self.assertEqual(errors, [])
        board = self.store.read_board(since=0, limit=200)
        self.assertEqual(board["head_seq"], 81)
        self.assertEqual([m["seq"] for m in board["messages"]], list(range(1, 82)))

        # Verify all worker-thread connections were tracked and close cleanly from main thread (H1)
        tracked_conns = list(self.store._conns)
        self.assertGreaterEqual(len(tracked_conns), 17)
        self.store.close()
        for c in tracked_conns:
            with self.assertRaises(sqlite3.ProgrammingError):
                c.execute("SELECT 1")

    def test_token_auth_and_anti_spoofing(self) -> None:
        self.store.init_swarm("default", str(self.root))
        w1 = self.store.add_worker("w1", "task 1")
        w2 = self.store.add_worker("w2", "task 2")

        msg = self.store.post_message("w1", "hello @coordinator", token=w1["worker_token"])
        self.assertEqual(msg["sender"], "w1")

        with self.assertRaises(PermissionError):
            self.store.post_message("w2", "spoof w2", token=w1["worker_token"])
        with self.assertRaises(PermissionError):
            self.store.post_message("coordinator", "spoof coord", token=w1["worker_token"])
        with self.assertRaises(PermissionError):
            self.store.post_message("w1", "bad token", token="invalid-token")
        with self.assertRaises(PermissionError):
            self.store.post_message("w1", "no token", token=None)
        with self.assertRaises(ValueError):
            self.store.post_message("stranger", "hello", token=None)
        with self.assertRaises(ValueError):
            self.store.post_message("coordinator", "   ")

        k_ing = self.store.mark_killing("w2")
        k_ed = self.store.mark_killed("w2")
        self.assertNotIn("worker_token", k_ing)
        self.assertNotIn("worker_token", k_ed)
        with self.assertRaises(PermissionError):
            self.store.post_message("w2", "ghost post", token=w2["worker_token"])

    def test_claim_runnable_and_mid_turn_delivery(self) -> None:
        self.store.init_swarm("default", str(self.root), max_concurrent=1, max_turns=2)
        w1 = self.store.add_worker("w1", "brief 1")

        claimed = self.store.claim_runnable_workers()
        self.assertEqual(len(claimed), 1)
        self.assertEqual(claimed[0]["name"], "w1")
        self.assertEqual(claimed[0]["state"], "working")
        self.assertEqual(claimed[0]["delivered_max_seq"], 1)

        w2 = self.store.add_worker("w2", "brief 2")
        self.assertEqual(self.store.claim_runnable_workers(), [])

        # Mid-turn message #3 arrives for w1 while w1 is working on delivered_max_seq=1
        self.store.post_message("coordinator", "@w1 mid-turn update")
        self.store.post_message("w1", "@all @w1 my interim note", token=w1["worker_token"])

        done1 = self.store.complete_turn("w1", delivered_max_seq=1, session_id="sess-1")
        self.assertNotIn("worker_token", done1)
        self.assertEqual(done1["state"], "waiting")
        self.assertEqual(done1["last_seen_seq"], 1)
        self.assertEqual(done1["turn_count"], 1)
        self.assertEqual(done1["session_id"], "sess-1")

        delta = self.store.get_unread_delta("w1", up_to_seq=3)
        self.assertEqual([m["seq"] for m in delta], [2, 3])

        claimed2 = self.store.claim_runnable_workers()
        self.assertEqual([w["name"] for w in claimed2], ["w2"])
        self.assertEqual(claimed2[0]["delivered_max_seq"], 4)

        # Transitioning w2 to killing still counts against max_concurrent=1
        self.store.mark_killing("w2")
        self.assertEqual(self.store.claim_runnable_workers(), [])
        self.store.mark_killed("w2")

        # Now slot is free -> w1 claims up to seq 4
        claimed3 = self.store.claim_runnable_workers()
        self.assertEqual([w["name"] for w in claimed3], ["w1"])
        self.assertEqual(claimed3[0]["delivered_max_seq"], 4)
        self.store.complete_turn("w1", delivered_max_seq=4)

        # w1 now has turn_count == 2 == max_turns; new mention #5 must not claim w1
        self.store.post_message("coordinator", "@w1 after max turns")
        self.assertEqual(self.store.claim_runnable_workers(), [])

    def test_lifecycle_guards_and_hybrid_fork(self) -> None:
        self.store.init_swarm("default", str(self.root))
        parent = self.store.add_worker("parent", "investigate auth")
        self.store.set_worker_pid("parent", 12345)
        self.assertEqual(self.store.get_worker("parent")["pid"], 12345)

        c = self.store.claim_runnable_workers()
        self.assertEqual(len(c), 1)
        self.store.complete_turn("parent", delivered_max_seq=c[0]["delivered_max_seq"], session_id="claude-sid-99")

        # Same-CWD claude fork -> sets fork_session_id, empty transcript_seed
        child_same = self.store.add_worker("child-same", "continue auth", fork_from="parent")
        self.assertEqual(child_same["fork_session_id"], "claude-sid-99")
        self.assertEqual(child_same["transcript_seed"], "")

        c_child = self.store.claim_runnable_workers(limit=1)
        self.assertEqual(c_child[0]["name"], "child-same")
        after_turn = self.store.complete_turn("child-same", delivered_max_seq=c_child[0]["delivered_max_seq"])
        self.assertEqual(after_turn["fork_session_id"], "")

        # Cross-CWD fork + oversized multibyte message -> UTF-8 safe transcript_seed <= 4096B, cleared after turn 1
        big_body = "@parent " + ("é" * 3000)
        self.store.post_message("coordinator", big_body)
        other_dir = self.root / "worktree-child"
        other_dir.mkdir()
        child_cross = self.store.add_worker(
            "child-cross",
            "verify auth",
            workspace_mode="share",
            workspace_path=str(other_dir),
            fork_from="parent",
        )
        self.assertEqual(child_cross["fork_session_id"], "")
        seed_bytes = child_cross["transcript_seed"].encode("utf-8")
        self.assertGreater(len(seed_bytes), 0)
        self.assertLessEqual(len(seed_bytes), 4096)
        self.assertIn("=== Initial Brief ===", child_cross["transcript_seed"])
        self.assertEqual(self.store.get_transcript_seed("parent", max_bytes=-5), "")

        #Coordinator fork also populates transcript_seed; unknown fork_from fails
        child_coord = self.store.add_worker("child-coord", "help coord", fork_from="coordinator")
        self.assertTrue(child_coord["transcript_seed"].startswith("=== Initial Brief ==="))
        # EDGE-7: list_workers and read_board(status=True) strip transcript_seed; get_worker_internal keeps it
        for pub_w in self.store.list_workers():
            self.assertNotIn("transcript_seed", pub_w)
            self.assertNotIn("worker_token", pub_w)
        for pub_w in self.store.read_board(status=True)["workers"]:
            self.assertNotIn("transcript_seed", pub_w)
            self.assertNotIn("worker_token", pub_w)
        internal_cross = self.store.get_worker_internal("child-cross")
        assert internal_cross is not None
        self.assertIn("=== Initial Brief ===", internal_cross["transcript_seed"])
        self.assertTrue(internal_cross["worker_token"])

        with self.assertRaises(ValueError):
            self.store.add_worker("child-bad", "bad fork", fork_from="missing-worker")

        # Claim and complete turn 1 on child-cross -> clears transcript_seed
        claimed_cross = [w for w in self.store.claim_runnable_workers() if w["name"] == "child-cross"][0]
        done_cross = self.store.complete_turn("child-cross", delivered_max_seq=claimed_cross["delivered_max_seq"])
        self.assertNotIn("transcript_seed", done_cross)
        self.assertEqual(self.store.get_worker_internal("child-cross")["transcript_seed"], "")

        # Complete child-coord turn too so board is idle
        for w in list(self.store.list_workers()):
            if w["state"] == "working":
                self.store.complete_turn(w["name"], delivered_max_seq=99)

        # mark_stopped halts without crash-looping, then wakes on a newer post (INV-4)
        self.store.post_message("coordinator", "@child-same trigger crash turn")
        crashing = self.store.claim_runnable_workers()[0]
        self.assertEqual(crashing["name"], "child-same")
        stopped = self.store.mark_stopped("child-same", delivered_max_seq=crashing["delivered_max_seq"], error="boom")
        self.assertNotIn("worker_token", stopped)
        self.assertEqual(stopped["state"], "stopped")
        self.assertEqual(self.store.claim_runnable_workers(), [])

        # Newer post wakes stopped worker
        self.store.post_message("coordinator", "@child-same retry after fix")
        rewoken = self.store.claim_runnable_workers()
        self.assertEqual([w["name"] for w in rewoken], ["child-same"])

        # switch_model state guards (waiting/stopped allowed; working/killing/killed or empty model rejected)
        with self.assertRaises(ValueError):
            self.store.switch_model("child-same", "haiku")
        self.store.mark_stopped("child-same", delivered_max_seq=rewoken[0]["delivered_max_seq"], error="stop2")
        sw = self.store.switch_model("child-same", "sonnet")
        self.assertNotIn("worker_token", sw)
        self.assertEqual(sw["model"], "sonnet")
        with self.assertRaises(ValueError):
            self.store.switch_model("child-same", "   ")

        self.store.mark_killing("child-same")
        with self.assertRaises(ValueError):
            self.store.switch_model("child-same", "opus")
        self.assertEqual(self.store.complete_turn("child-same", delivered_max_seq=99)["state"], "killing")
        self.assertEqual(self.store.mark_stopped("child-same", delivered_max_seq=99, error="term")["state"], "killing")
        self.store.mark_killed("child-same")
        with self.assertRaises(ValueError):
            self.store.switch_model("child-same", "opus")
        with self.assertRaises(ValueError):
            self.store.mark_killing("child-same")

    def test_v1_to_v2_concurrent_migration_and_v2_worker_fields(self) -> None:
        v1_db = self.root / ".hive" / "legacy" / "board.db"
        v1_db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(v1_db))
        conn.executescript(
            """
            PRAGMA journal_mode=WAL;
            CREATE TABLE meta (id INTEGER PRIMARY KEY CHECK(id = 1), swarm_id TEXT NOT NULL,
              title TEXT DEFAULT '', repo_root TEXT NOT NULL, default_runner TEXT DEFAULT 'claude',
              default_model TEXT DEFAULT '', max_concurrent INTEGER DEFAULT 4, max_turns INTEGER DEFAULT 25);
            CREATE TABLE workers (name TEXT PRIMARY KEY, runner TEXT NOT NULL, model TEXT DEFAULT '',
              state TEXT NOT NULL CHECK(state IN ('waiting','working','killing','stopped','killed')),
              workspace_mode TEXT NOT NULL CHECK(workspace_mode IN ('inherit','share')),
              workspace_path TEXT NOT NULL, branch_name TEXT DEFAULT '',
              permission_mode TEXT NOT NULL CHECK(permission_mode IN ('readonly','edit','unsafe')),
              session_id TEXT DEFAULT '', fork_session_id TEXT DEFAULT '', transcript_seed TEXT DEFAULT '',
              worker_token TEXT NOT NULL, last_seen_seq INTEGER DEFAULT 0, turn_count INTEGER DEFAULT 0,
              pid INTEGER, last_error TEXT DEFAULT '', updated_at TEXT NOT NULL);
            CREATE TABLE messages (seq INTEGER PRIMARY KEY AUTOINCREMENT, sender TEXT NOT NULL,
              body TEXT NOT NULL, mentions_json TEXT NOT NULL, created_at TEXT NOT NULL);
            INSERT INTO meta VALUES (1, 'legacy', 'Old Title', '/tmp/repo', 'claude', 'sonnet', 4, 25);
            INSERT INTO workers VALUES ('old-w', 'claude', 'sonnet', 'waiting', 'inherit', '/tmp/repo', '',
              'readonly', 'sid-1', '', 'old-seed', 'tok-1', 1, 2, NULL, '', '2026-11-30T00:00:00Z');
            """
        )
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 0)
        conn.close()

        barrier = threading.Barrier(16)
        errors: list[Exception] = []

        def open_and_check(idx: int) -> None:
            try:
                barrier.wait(timeout=5.0)
                with SwarmStore(v1_db) as st:
                    m = st.get_meta()
                    w = st.get_worker_internal("old-w")
                    if m["supervisor_version"] != 1 or w is None or w["timeout_sec"] != 1800.0:
                        raise AssertionError(f"Unexpected migrated state: {m}, {w}")
                    st.record_turn_usage("old-w", idx + 1, input_tokens=10, output_tokens=5)
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=open_and_check, args=(i,)) for i in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15.0)
            self.assertFalse(t.is_alive())
        self.assertEqual(errors, [])

        with SwarmStore(v1_db) as st:
            ver = st._conn().execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(ver, CURRENT_SCHEMA_VERSION)
            self.assertEqual(st.get_meta()["supervisor_version"], 1)
            self.assertEqual(st.inspect_worker("old-w")["usage_totals"]["input_tokens"], 160)
            # Verify v1 CHECK constraints still enforced after additive migration
            with self.assertRaises(sqlite3.IntegrityError):
                with st._write_tx() as c:
                    c.execute("UPDATE workers SET state = 'bogus' WHERE name = 'old-w'")
            # Re-init without supervisor_version or worktree_root preserves existing values
            m_keep = st.init_swarm("legacy", "/tmp/repo", title="New Title")
            self.assertEqual(m_keep["supervisor_version"], 1)
            m2 = st.init_swarm("legacy", "/tmp/repo", worktree_root="/tmp/wt", supervisor_version=2)
            self.assertEqual(m2["worktree_root"], "/tmp/wt")
            self.assertEqual(m2["supervisor_version"], 2)
            m3 = st.init_swarm("legacy", "/tmp/repo")
            self.assertEqual(m3["worktree_root"], "/tmp/wt")
            self.assertEqual(m3["supervisor_version"], 2)
            for bad_sv in (0, -1, True):
                with self.assertRaises(ValueError):
                    st.init_swarm("legacy", "/tmp/repo", supervisor_version=bad_sv)  # type: ignore[arg-type]
            w48 = "w-" + ("a" * 46)
            added = st.add_worker(
                w48, "48-char worker", timeout_sec=2400.0, stall_timeout_sec=120.0,
                branch_owned=False, allow_write=["docs/a.md", "b.md"], allow_subagents=True,
            )
            self.assertEqual(added["timeout_sec"], 2400.0)
            self.assertEqual(added["stall_timeout_sec"], 120.0)
            self.assertEqual(added["branch_owned"], 0)
            self.assertEqual(added["allow_write_json"], '["docs/a.md", "b.md"]')
            self.assertEqual(added["allow_subagents"], 1)
            for bad_to in (0, -5, float("nan"), float("inf"), True):
                with self.assertRaises(ValueError):
                    st.add_worker("w-bad-to", "brief", timeout_sec=bad_to)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    st.add_worker("w-bad-stall", "brief", stall_timeout_sec=bad_to)  # type: ignore[arg-type]
            for bad_aw in ("bare-string.md", [""], ["   "], [123]):
                with self.assertRaises(ValueError):
                    st.add_worker("w-bad-aw", "brief", allow_write=bad_aw)  # type: ignore[arg-type]

    def test_turn_usage_view_inspect_session_update_and_rate_limit(self) -> None:
        self.store.init_swarm("default", str(self.root))
        self.store.add_worker("w1", "task 1")
        other_dir = self.root / "wt-w2"
        other_dir.mkdir()
        self.store.add_worker("w2", "task 2", workspace_mode="share", workspace_path=str(other_dir), fork_from="w1")

        # 0-turn inspect_worker keeps transcript_seed, strips worker_token, defaults usage_totals to 0
        insp0 = self.store.inspect_worker("w2")
        self.assertNotIn("worker_token", insp0)
        self.assertIn("=== Initial Brief ===", insp0["transcript_seed"])
        self.assertEqual(insp0["usage_totals"]["turns"], 0)
        self.assertEqual(insp0["usage_totals"]["input_tokens"], 0)
        self.assertEqual(insp0["usage_totals"]["cost_usd"], 0.0)
        self.assertEqual(insp0["turn_usage"], [])
        with self.assertRaises(ValueError):
            self.store.inspect_worker("nonexistent")

        # Claim w1 -> initializes turn_started_at, turn_start_seq, log_offset=0, last_activity_at
        claimed = self.store.claim_runnable_workers(limit=1)
        self.assertEqual(len(claimed), 1)
        c_w1 = claimed[0]
        self.assertEqual(c_w1["name"], "w1")
        self.assertTrue(c_w1["turn_started_at"])
        self.assertEqual(c_w1["turn_start_seq"], 2)
        self.assertEqual(c_w1["log_offset"], 0)
        self.assertTrue(c_w1["last_activity_at"])

        # update_worker_session commits early session_id and log_offset; empty/whitespace preserves existing session_id
        up1 = self.store.update_worker_session("w1", session_id="  sid-early-1  ", log_offset=512)
        self.assertNotIn("worker_token", up1)
        self.assertNotIn("transcript_seed", up1)
        self.assertEqual(up1["session_id"], "sid-early-1")
        self.assertEqual(up1["log_offset"], 512)
        up_keep = self.store.update_worker_session("w1", session_id="   ", log_offset=1024)
        self.assertEqual(up_keep["session_id"], "sid-early-1")
        self.assertEqual(up_keep["log_offset"], 1024)
        with self.assertRaises(ValueError):
            self.store.update_worker_session("w1", session_id=None)  # type: ignore[arg-type]
        for bad_off in (-1, True):
            with self.assertRaises(ValueError):
                self.store.update_worker_session("w1", log_offset=bad_off)  # type: ignore[arg-type]

        # 429 rate-limit pause: parks w1 in waiting without incrementing turn_count or last_seen_seq, blocks claims
        self.store.set_worker_pid("w1", 4242)
        rl_meta = self.store.set_rate_limit("429 Too Many Requests", until="2026-11-30T19:00:00Z", worker_name="w1")
        self.assertTrue(rl_meta["rate_limited_at"])
        self.assertEqual(rl_meta["rate_limited_until"], "2026-11-30T19:00:00Z")
        self.assertEqual(rl_meta["rate_limit_reason"], "429 Too Many Requests")
        w1_parked = self.store.get_worker_internal("w1")
        assert w1_parked is not None
        self.assertEqual(w1_parked["state"], "waiting")
        self.assertIsNone(w1_parked["pid"])
        self.assertEqual(w1_parked["turn_started_at"], "")
        self.assertEqual(w1_parked["turn_count"], 0)
        self.assertEqual(w1_parked["last_seen_seq"], 0)
        self.assertEqual(w1_parked["session_id"], "sid-early-1")
        self.assertEqual(self.store.claim_runnable_workers(), [])

        # set_rate_limit(until=None) stores "" (not "None") and preserves 'killing' state on a killing worker
        self.store.mark_killing("w2")
        rl_none = self.store.set_rate_limit("429 retry", until=None, worker_name="w2")
        self.assertEqual(rl_none["rate_limited_until"], "")
        self.assertEqual(self.store.get_worker_internal("w2")["state"], "killing")
        self.store.mark_killed("w2")
        self.assertEqual(self.store.get_worker_internal("w2")["turn_started_at"], "")
        with self.assertRaises(ValueError):
            self.store.add_worker("w2", "re-added w2")
        self.store.add_worker("w2-b", "fresh w2-b")

        # Clear rate limit -> w1 and w2-b claimable again, log_offset reset to 0 on re-claim
        cleared = self.store.clear_rate_limit()
        self.assertEqual(cleared["rate_limited_at"], "")
        self.assertEqual(cleared["rate_limited_until"], "")
        self.assertEqual(cleared["rate_limit_reason"], "")
        reclaimed = self.store.claim_runnable_workers()
        self.assertEqual([w["name"] for w in reclaimed], ["w1", "w2-b"])
        self.assertEqual(reclaimed[0]["log_offset"], 0)
        self.assertTrue(reclaimed[0]["turn_started_at"])

        # complete_turn and mark_stopped clear turn_started_at
        done_w1 = self.store.complete_turn("w1", delivered_max_seq=reclaimed[0]["delivered_max_seq"])
        self.assertEqual(done_w1["turn_started_at"], "")
        stop_w2 = self.store.mark_stopped("w2-b", delivered_max_seq=reclaimed[1]["delivered_max_seq"], error="err")
        self.assertEqual(stop_w2["turn_started_at"], "")

        # Record turn usage (with upsert on duplicate (worker_name, turn_no) and model=None safe default)
        self.store.record_turn_usage("w1", 1, model=None, input_tokens=500, output_tokens=100, cost_usd=0.005)
        u1 = self.store.record_turn_usage(
            "w1", 1, model="sonnet", input_tokens=1000, output_tokens=250,
            cache_read_tokens=500, cache_write_tokens=100, cost_usd=0.015, duration_ms=1200, exit_code=0,
        )
        u2 = self.store.record_turn_usage(
            "w1", 2, model="sonnet", input_tokens=2000, output_tokens=750,
            cache_read_tokens=1500, cache_write_tokens=300, cost_usd=0.035, duration_ms=2800, exit_code=0,
        )
        self.assertEqual((u1["turn_no"], u2["turn_no"]), (1, 2))
        insp1 = self.store.inspect_worker("w1")
        self.assertNotIn("worker_token", insp1)
        self.assertEqual(len(insp1["turn_usage"]), 2)
        tot = insp1["usage_totals"]
        self.assertEqual(tot["turns"], 2)
        self.assertEqual(tot["input_tokens"], 3000)
        self.assertEqual(tot["output_tokens"], 1000)
        self.assertEqual(tot["cache_read_tokens"], 2000)
        self.assertEqual(tot["cache_write_tokens"], 400)
        self.assertAlmostEqual(tot["cost_usd"], 0.050, places=6)
        self.assertEqual(tot["duration_ms"], 4000)

        # Killed worker name cannot be reused (T4)
        self.store.mark_killing("w1")
        self.store.mark_killed("w1")
        with self.assertRaises(ValueError):
            self.store.add_worker("w1", "fresh w1 after kill")

        with self.assertRaises(ValueError):
            self.store.set_rate_limit("   ")
        with self.assertRaises(ValueError):
            self.store.record_turn_usage("w1", -1)
        for bad_cost in (-0.1, float("nan"), float("inf"), True):
            with self.assertRaises(ValueError):
                self.store.record_turn_usage("w1", 1, cost_usd=bad_cost)  # type: ignore[arg-type]
        for bad_int in (-1, True):
            with self.assertRaises(ValueError):
                self.store.record_turn_usage("w1", 1, input_tokens=bad_int)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            self.store.record_turn_usage("w1", 1, exit_code=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            self.store.record_turn_usage("unknown", 1)

    def test_v2_to_v3_idempotent_migration_and_schema_shape(self) -> None:
        v2_db = self.root / ".hive" / "v2-legacy" / "board.db"
        v2_db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(v2_db))
        conn.executescript(
            """
            PRAGMA journal_mode=WAL;
            CREATE TABLE meta (id INTEGER PRIMARY KEY CHECK(id = 1), swarm_id TEXT NOT NULL,
              title TEXT DEFAULT '', repo_root TEXT NOT NULL, default_runner TEXT DEFAULT 'claude',
              default_model TEXT DEFAULT '', max_concurrent INTEGER DEFAULT 4, max_turns INTEGER DEFAULT 25,
              worktree_root TEXT DEFAULT '', supervisor_version INTEGER DEFAULT 2,
              rate_limited_at TEXT DEFAULT '', rate_limited_until TEXT DEFAULT '', rate_limit_reason TEXT DEFAULT '');
            CREATE TABLE workers (name TEXT PRIMARY KEY, runner TEXT NOT NULL, model TEXT DEFAULT '',
              state TEXT NOT NULL CHECK(state IN ('waiting','working','killing','stopped','killed')),
              workspace_mode TEXT NOT NULL CHECK(workspace_mode IN ('inherit','share')),
              workspace_path TEXT NOT NULL, branch_name TEXT DEFAULT '',
              permission_mode TEXT NOT NULL CHECK(permission_mode IN ('readonly','edit','unsafe')),
              session_id TEXT DEFAULT '', fork_session_id TEXT DEFAULT '', transcript_seed TEXT DEFAULT '',
              worker_token TEXT NOT NULL, last_seen_seq INTEGER DEFAULT 0, turn_count INTEGER DEFAULT 0,
              pid INTEGER, last_error TEXT DEFAULT '', updated_at TEXT NOT NULL,
              timeout_sec REAL DEFAULT 1800.0, stall_timeout_sec REAL DEFAULT 180.0, branch_owned INTEGER DEFAULT 1,
              allow_write_json TEXT DEFAULT '[]', allow_subagents INTEGER DEFAULT 0, turn_started_at TEXT DEFAULT '',
              turn_start_seq INTEGER DEFAULT 0, log_offset INTEGER DEFAULT 0, last_activity_at TEXT DEFAULT '');
            CREATE TABLE messages (seq INTEGER PRIMARY KEY AUTOINCREMENT, sender TEXT NOT NULL,
              body TEXT NOT NULL, mentions_json TEXT NOT NULL, created_at TEXT NOT NULL);
            INSERT INTO meta (id, swarm_id, title, repo_root) VALUES (1, 'v2-legacy', 'V2', '/tmp/repo');
            INSERT INTO workers (name, runner, state, workspace_mode, workspace_path, permission_mode, worker_token, updated_at)
              VALUES ('w-v2', 'claude', 'waiting', 'inherit', '/tmp/repo', 'readonly', 'tok-v2', '2026-12-01T00:00:00Z');
            PRAGMA user_version = 2;
            """
        )
        conn.close()

        barrier = threading.Barrier(8)
        errors: list[Exception] = []

        def open_v3() -> None:
            try:
                barrier.wait(timeout=5.0)
                with SwarmStore(v2_db) as st:
                    m = st.get_meta()
                    w = st.get_worker_internal("w-v2")
                    if m["rr_cursor"] != "" or w is None or w["role"] != "builder" or w["parent_worker"] != "":
                        raise AssertionError(f"Unexpected v3 migration state: {m}, {w}")
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=open_v3) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15.0)
        self.assertEqual(errors, [])

        with SwarmStore(v2_db) as st:
            c = st._conn()
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], CURRENT_SCHEMA_VERSION)
            w_cols = {r["name"] for r in c.execute("PRAGMA table_info(workers)").fetchall()}
            self.assertTrue({"parent_worker", "role", "task_summary", "base_sha"}.issubset(w_cols))
            self.assertNotIn("team_id", w_cols)
            f_cols = {r["name"] for r in c.execute("PRAGMA table_info(review_flags)").fetchall()}
            self.assertNotIn("status", f_cols)

    def test_hierarchy_guards_task_summary_and_team_helpers(self) -> None:
        self.store.init_swarm("default", str(self.root))
        long_first_line = "  " + ("x" * 160) + "\nsecond line ignored"
        mgr = self.store.add_worker("mgr-a", long_first_line, role="manager")
        self.assertEqual(mgr["role"], "manager")
        self.assertEqual(mgr["parent_worker"], "")
        self.assertEqual(mgr["task_summary"], "x" * 140)

        bld = self.store.add_worker("bld-1", "implement feature", parent_worker="mgr-a", role="builder", base_sha="deadbeef")
        self.assertEqual(bld["parent_worker"], "mgr-a")
        self.assertEqual(bld["role"], "builder")
        self.assertEqual(bld["base_sha"], "deadbeef")

        updated = self.store.set_worker_base_sha("bld-1", "cafebabe")
        self.assertEqual(updated["base_sha"], "cafebabe")
        self.assertEqual(updated["parent_worker"], "mgr-a")

        # Invalid role, depth>1 (manager under manager, or child under builder), unknown/killing/killed parent
        with self.assertRaises(ValueError):
            self.store.add_worker("bad-role", "task", role="invalid")
        with self.assertRaises(ValueError):
            self.store.add_worker("sub-mgr", "task", parent_worker="mgr-a", role="manager")
        with self.assertRaises(ValueError):
            self.store.add_worker("sub-leaf", "task", parent_worker="bld-1", role="builder")
        with self.assertRaises(ValueError):
            self.store.add_worker("no-parent", "task", parent_worker="missing-mgr", role="builder")

        rev = self.store.add_worker("rev-1", "review bld-1", parent_worker="mgr-a", role="reviewer")
        self.assertEqual([w["name"] for w in self.store.list_live_children("mgr-a")], ["bld-1", "rev-1"])
        self.store.mark_killing("bld-1")
        self.store.mark_killed("bld-1")
        self.assertEqual([w["name"] for w in self.store.list_live_children("mgr-a")], ["rev-1"])
        self.assertEqual([w["name"] for w in self.store.list_team_workers("mgr-a", include_killed=True)], ["bld-1", "rev-1"])
        self.assertEqual([w["name"] for w in self.store.list_team_workers("mgr-a", include_killed=False)], ["rev-1"])

        # Killing/killed parent rejects new children (INV-3)
        self.store.mark_killing("mgr-a")
        with self.assertRaises(ValueError):
            self.store.add_worker("bld-2", "late child", parent_worker="mgr-a", role="builder")
        self.store.mark_killed("mgr-a")
        with self.assertRaises(ValueError):
            self.store.add_worker("bld-3", "dead parent", parent_worker="mgr-a", role="builder")
        self.assertEqual(rev["role"], "reviewer")

    def test_rr_fairness_claim_across_coordinator_and_managers(self) -> None:
        self.store.init_swarm("default", str(self.root), max_concurrent=2)
        self.store.add_worker("mgr-a", "manage a", role="manager")
        self.store.add_worker("mgr-b", "manage b", role="manager")
        # Mark managers at max_turns or complete their brief turn so only leaves are runnable
        for m in self.store.claim_runnable_workers():
            self.store.complete_turn(m["name"], delivered_max_seq=m["delivered_max_seq"])

        # 2 coordinator leaves (''), 2 mgr-a leaves, 2 mgr-b leaves
        self.store.add_worker("c-1", "coord leaf 1")
        self.store.add_worker("c-2", "coord leaf 2")
        self.store.add_worker("a-1", "mgr-a leaf 1", parent_worker="mgr-a")
        self.store.add_worker("a-2", "mgr-a leaf 2", parent_worker="mgr-a")
        self.store.add_worker("b-1", "mgr-b leaf 1", parent_worker="mgr-b")
        self.store.add_worker("b-2", "mgr-b leaf 2", parent_worker="mgr-b")

        # Tick 1 (rr_cursor='' -> starts after '' -> mgr-a, mgr-b)
        t1 = self.store.claim_runnable_workers()
        self.assertEqual([w["name"] for w in t1], ["a-1", "b-1"])
        self.assertEqual(self.store.get_meta()["rr_cursor"], "mgr-b")

        # Complete t1 -> Tick 2 (rr_cursor='mgr-b' -> wraps to '', then mgr-a)
        for w in t1:
            self.store.complete_turn(w["name"], delivered_max_seq=w["delivered_max_seq"])
        t2 = self.store.claim_runnable_workers()
        self.assertEqual([w["name"] for w in t2], ["c-1", "a-2"])
        self.assertEqual(self.store.get_meta()["rr_cursor"], "mgr-a")

        # Rate limit halts all teams (INV-4)
        self.store.set_rate_limit("429 limit")
        self.assertEqual(self.store.claim_runnable_workers(), [])
        self.store.clear_rate_limit()
        for w in t2:
            self.store.complete_turn(w["name"], delivered_max_seq=w["delivered_max_seq"])
        t3 = self.store.claim_runnable_workers()
        self.assertEqual([w["name"] for w in t3], ["b-2", "c-2"])

    def test_review_snapshots_and_flags_crud(self) -> None:
        self.store.init_swarm("default", str(self.root))
        self.store.add_worker("bld-1", "build")
        s1 = self.store.record_review_snapshot(
            "bld-1", 1, base_sha="aaa", head_sha="bbb", branch_name="hive/default/bld-1",
            commit_count=1, commits=[{"sha": "bbb", "subject": "init", "author_time": "2026-12-03T00:00:00Z"}],
            files=[{"path": "a.py", "added": 5, "deleted": 1, "binary": False, "untracked": False, "truncated": False}],
            diff_relpath="reviews/bld-1/turn-1.diff", diff_bytes=120, truncated=False,
        )
        self.assertEqual((s1["worker_name"], s1["turn_no"], s1["diff_bytes"]), ("bld-1", 1, 120))
        # Upsert same (worker_name, turn_no)
        s1_up = self.store.record_review_snapshot("bld-1", 1, base_sha="aaa", head_sha="ccc", diff_bytes=200, truncated=True)
        self.assertEqual((s1_up["head_sha"], s1_up["truncated"]), ("ccc", 1))
        self.assertEqual(len(self.store.list_review_snapshots("bld-1")), 1)
        self.assertEqual(len(self.store.list_review_snapshots()), 1)

        f1 = self.store.add_review_flag("bld-1", "rev-1", "blocker", "Missing null check", turn_no=1, file_path="a.py", line_start=5, line_end=9)
        f2 = self.store.add_review_flag("bld-1", "rev-1", "note", "Looks clean overall")
        self.assertEqual((f1["severity"], f2["severity"]), ("blocker", "note"))
        self.assertEqual(len(self.store.list_review_flags("bld-1")), 2)
        self.assertEqual([f["id"] for f in self.store.list_review_flags("bld-1", severity="blocker")], [f1["id"]])

        with self.assertRaises(ValueError):
            self.store.add_review_flag("bld-1", "rev-1", "critical", "bad sev")
        with self.assertRaises(ValueError):
            self.store.add_review_flag("bld-1", "rev-1", "warn", "bad range", line_start=10, line_end=5)
        with self.assertRaises(ValueError):
            self.store.add_review_flag("unknown-w", "rev-1", "warn", "missing worker")

    def test_v4_schema_fields_max_turns_kill_force_crash_and_snapshot_meta(self) -> None:
        self.assertEqual(CURRENT_SCHEMA_VERSION, 4)
        self.store.init_swarm("default", str(self.root), max_turns=2)
        mgr = self.store.add_worker("mgr-1", "manage epic", role="manager", max_turns=4)
        bld = self.store.add_worker("bld-1", "build slice", max_turns=0)
        self.assertEqual((mgr["max_turns"], bld["max_turns"]), (4, 0))
        self.assertEqual((mgr["kill_force"], mgr["consecutive_crashes"], mgr["last_event_at"]), (0, 0, ""))
        with self.assertRaises(ValueError):
            self.store.add_worker("bad-mt", "task", max_turns=-1)
        with self.assertRaises(ValueError):
            self.store.add_worker("bad-mt-bool", "task", max_turns=True)  # type: ignore[arg-type]

        # Per-worker max_turns=4 overrides meta.max_turns=2; max_turns=0 falls back to meta.max_turns=2
        for turn in range(1, 5):
            if turn > 1:
                self.store.post_message("coordinator", f"@mgr-1 @bld-1 turn {turn}")
            claimed = {w["name"]: w for w in self.store.claim_runnable_workers()}
            if turn <= 2:
                self.assertEqual(set(claimed), {"mgr-1", "bld-1"})
            else:
                self.assertEqual(set(claimed), {"mgr-1"})
            for wn, cw in claimed.items():
                self.store.complete_turn(wn, delivered_max_seq=cw["delivered_max_seq"])
        self.store.post_message("coordinator", "@mgr-1 @bld-1 after caps")
        self.assertEqual(self.store.claim_runnable_workers(), [])

        # mark_stopped(preserve_seq, inc_crash) + complete_turn resets consecutive_crashes
        w_cr = self.store.add_worker("crash-w", "may crash")
        c1 = [w for w in self.store.claim_runnable_workers() if w["name"] == "crash-w"][0]
        s1 = self.store.mark_stopped("crash-w", delivered_max_seq=c1["delivered_max_seq"], error="die1", preserve_seq=True, inc_crash=True)
        self.assertEqual((s1["last_seen_seq"], s1["consecutive_crashes"]), (0, 1))
        c2 = [w for w in self.store.claim_runnable_workers() if w["name"] == "crash-w"][0]
        done = self.store.complete_turn("crash-w", delivered_max_seq=c2["delivered_max_seq"])
        self.assertEqual(done["consecutive_crashes"], 0)
        up = self.store.update_worker_session("crash-w", last_event_at="2026-12-04T12:00:00Z")
        self.assertEqual(up["last_event_at"], "2026-12-04T12:00:00Z")

        # kill_force is sticky (0 -> 1 -> stays 1 even if called with force=False)
        self.assertEqual(self.store.mark_killing("crash-w", force=False)["kill_force"], 0)
        self.assertEqual(self.store.mark_killing("crash-w", force=True)["kill_force"], 1)
        self.assertEqual(self.store.mark_killing("crash-w", force=False)["kill_force"], 1)

        # record_review_snapshot capture_source + warning validation
        snap = self.store.record_review_snapshot("bld-1", 1, capture_source="branch_fallback", warning="0-byte diff")
        self.assertEqual((snap["capture_source"], snap["warning"]), ("branch_fallback", "0-byte diff"))
        with self.assertRaises(ValueError):
            self.store.record_review_snapshot("bld-1", 2, capture_source="invalid_src")

    def test_readonly_mode_closed_wal_v3_upgrade_and_ro_fs_degradation(self) -> None:
        # 1. Fresh v4 DB: write-open skips _migrate; RO mode runs 0 write-tx and rejects writes
        self.store.init_swarm("default", str(self.root), title="RO Test")
        self.store.add_worker("w1", "task")
        self.store.close()
        from unittest.mock import patch
        with patch.object(SwarmStore, "_migrate", side_effect=AssertionError("should skip _migrate on v4")):
            with SwarmStore(self.db_path, readonly=False) as rw_v4:
                self.assertEqual(rw_v4.get_meta()["title"], "RO Test")
        # Simulate closed WAL (no -shm / -wal files) -> RO open must succeed without CANTOPEN
        for ext in ("-shm", "-wal"):
            p = Path(f"{self.db_path}{ext}")
            if p.exists():
                p.unlink()
        with SwarmStore(self.db_path, readonly=True) as ro:
            self.assertEqual(ro.get_meta()["title"], "RO Test")
            self.assertEqual(ro.read_board()["head_seq"], 1)
            with self.assertRaises(sqlite3.OperationalError):
                ro.post_message("coordinator", "blocked write")

        # 2. v3 DB opened readonly=True auto-upgrades when writable
        v3_db = self.root / ".hive" / "v3auto" / "board.db"
        v3_db.parent.mkdir(parents=True, exist_ok=True)
        with SwarmStore(v3_db) as st:
            st.init_swarm("v3auto", str(self.root))
            st.add_worker("w-v3", "task")
        c = sqlite3.connect(str(v3_db))
        c.execute("PRAGMA user_version = 3"); c.commit(); c.close()
        with SwarmStore(v3_db, readonly=True) as ro_v3:
            self.assertEqual(ro_v3._conn().execute("PRAGMA user_version").fetchone()[0], CURRENT_SCHEMA_VERSION)
            self.assertEqual(ro_v3.list_workers()[0]["name"], "w-v3")

        # 3. v3 DB on read-only file/dir degrades gracefully on readonly=True without crashing
        ro_dir = self.root / ".hive" / "v3rofs"
        ro_dir.mkdir(parents=True, exist_ok=True)
        ro_db = ro_dir / "board.db"
        c2 = sqlite3.connect(str(ro_db))
        c2.executescript(
            """
            CREATE TABLE meta (id INTEGER PRIMARY KEY, swarm_id TEXT NOT NULL, title TEXT DEFAULT '', repo_root TEXT NOT NULL);
            CREATE TABLE workers (name TEXT PRIMARY KEY, runner TEXT NOT NULL, state TEXT NOT NULL,
              workspace_mode TEXT NOT NULL, workspace_path TEXT NOT NULL, permission_mode TEXT NOT NULL,
              worker_token TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE messages (seq INTEGER PRIMARY KEY AUTOINCREMENT, sender TEXT NOT NULL,
              body TEXT NOT NULL, mentions_json TEXT NOT NULL, created_at TEXT NOT NULL);
            INSERT INTO meta VALUES (1, 'v3rofs', 'ROFS', '/tmp');
            INSERT INTO workers VALUES ('w-ro', 'claude', 'waiting', 'inherit', '/tmp', 'readonly', 'tok', '2026-12-04T00:00:00Z');
            PRAGMA user_version = 3;
            """
        )
        c2.close()
        os.chmod(ro_db, 0o444)
        os.chmod(ro_dir, 0o555)
        try:
            with SwarmStore(ro_db, readonly=True) as ro_fs:
                self.assertEqual(ro_fs.get_meta()["swarm_id"], "v3rofs")
                self.assertEqual(ro_fs.list_workers()[0]["name"], "w-ro")
        finally:
            os.chmod(ro_dir, 0o755)
            os.chmod(ro_db, 0o644)

    def test_write_tx_jittered_retry_under_held_lock(self) -> None:
        self.store.init_swarm("default", str(self.root))
        blocker = sqlite3.connect(str(self.db_path), isolation_level=None, check_same_thread=False)
        blocker.execute("BEGIN IMMEDIATE")
        def release_soon() -> None:
            time.sleep(0.18)
            blocker.execute("COMMIT")
            blocker.close()
        t = threading.Thread(target=release_soon)
        t.start()
        try:
            with SwarmStore(self.db_path, busy_timeout_ms=10) as st:
                msg = st.post_message("coordinator", "retried post")
                self.assertEqual(msg["body"], "retried post")
        finally:
            t.join(timeout=5.0)

    def test_15_concurrent_processes_read_write_zero_lock_errors(self) -> None:
        self.store.init_swarm("default", str(self.root))
        self.store.add_worker("w1", "stress brief")
        self.store.close()
        pkg_parent = str(Path(__file__).resolve().parents[1])
        script = (
            "import sys; sys.path.insert(0, sys.argv[1]); "
            "from hivectl.store import SwarmStore; "
            "db, idx = sys.argv[2], int(sys.argv[3]); "
            "ro = (idx % 3 != 0)\n"
            "with SwarmStore(db, readonly=ro) as st:\n"
            "  for j in range(3):\n"
            "    if ro:\n"
            "      b = st.read_board(limit=5)\n"
            "      assert b['head_seq'] >= 1\n"
            "    else:\n"
            "      st.post_message('coordinator', f'p{idx}-{j}')\n"
        )
        procs = [
            subprocess.Popen([sys.executable, "-c", script, pkg_parent, str(self.db_path), str(i)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for i in range(15)
        ]
        failures = []
        for p in procs:
            _, err = p.communicate(timeout=30)
            if p.returncode != 0:
                failures.append((p.returncode, err))
        self.assertEqual(failures, [])
        with SwarmStore(self.db_path, readonly=True) as ro:
            # 1 brief + 5 writer processes * 3 messages = 16
            self.assertEqual(ro.read_board()["head_seq"], 16)

    def test_migrate_all_valid_v4_busy_and_corrupt_isolation(self) -> None:
        hive_root = self.root / ".hive-mig"
        # 1. Valid v3 DB
        d_v3 = hive_root / "s-v3"
        d_v3.mkdir(parents=True)
        with SwarmStore(d_v3 / "board.db") as st:
            st.init_swarm("s-v3", str(self.root))
        c = sqlite3.connect(str(d_v3 / "board.db"))
        c.execute("PRAGMA user_version = 3"); c.commit(); c.close()

        # 2. Already v4 DB
        d_v4 = hive_root / "s-v4"
        d_v4.mkdir(parents=True)
        with SwarmStore(d_v4 / "board.db") as st:
            st.init_swarm("s-v4", str(self.root))

        # 3. Busy v3 DB (held exclusive write lock)
        d_busy = hive_root / "s-busy"
        d_busy.mkdir(parents=True)
        with SwarmStore(d_busy / "board.db") as st:
            st.init_swarm("s-busy", str(self.root))
        cb = sqlite3.connect(str(d_busy / "board.db"), isolation_level=None)
        cb.execute("PRAGMA user_version = 3")
        cb.execute("BEGIN IMMEDIATE")

        # 4. Corrupt DB
        d_bad = hive_root / "s-bad"
        d_bad.mkdir(parents=True)
        (d_bad / "board.db").write_bytes(b"not a valid sqlite database file!!!")

        try:
            res = migrate_all(hive_root, busy_timeout_ms=50)
            self.assertEqual(res["migrated"], ["s-v3"])
            self.assertEqual(res["skipped_current"], ["s-v4"])
            self.assertEqual(res["skipped_busy"], ["s-busy"])
            self.assertEqual([f["swarm"] for f in res["failed"]], ["s-bad"])
        finally:
            cb.execute("COMMIT")
            cb.close()

        # Repeat run on migrated s-v3 + s-v4 skips both fast (<50ms)
        t0 = time.monotonic()
        res2 = migrate_all(hive_root, busy_timeout_ms=50)
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        self.assertIn("s-v3", res2["skipped_current"])
        self.assertIn("s-v4", res2["skipped_current"])
        self.assertEqual(res2["migrated"], ["s-busy"])
        t1 = time.monotonic()
        res3 = migrate_all(hive_root, busy_timeout_ms=50)
        skip_ms = (time.monotonic() - t1) * 1000.0
        self.assertEqual(res3["migrated"], [])
        self.assertLess(skip_ms, 500.0)  # generous CI bound; locally <5ms


if __name__ == "__main__":
    unittest.main()
