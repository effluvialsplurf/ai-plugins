from __future__ import annotations

import fcntl
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hivectl import (
    ClaudeAdapter,
    SwarmStore,
    TemplateAdapter,
    TurnRequest,
    TurnResult,
    WorkspaceManager,
    ensure_supervisor,
    format_prompt_delta,
    get_adapter,
    run_supervisor_loop,
)
from hivectl.adapters import StreamEvent
from hivectl.capacity import CapacityProfile, register_swarm_db
from hivectl.supervisor import (
    _SecureRotatingFileHandler,
    _has_pending_work,
    _is_pgid_alive,
    _is_pid_alive,
    _is_semantic_event,
    _reap_pgid_step,
    logger as sup_logger,
    reap_killing_once,
)
from hivectl.watch import _format_human_watch


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )


class TestSupervisor(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.swarm_dir = self.root / ".hive" / "default"
        self.db_path = self.swarm_dir / "board.db"
        self.store = SwarmStore(self.db_path)

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def _make_stub(self, name: str, body: str) -> Path:
        p = self.root / name
        p.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
        p.chmod(0o755)
        return p

    def test_cuj2_mid_turn_message_preserved_template_adapter_and_max_concurrent_enforced(self) -> None:
        self.store.init_swarm("default", str(self.root), max_concurrent=1, max_turns=10)
        self.store.add_worker("w1", "task 1")
        # w2 uses TemplateAdapter ("custom") in unsafe mode to exercise TemplateAdapter via supervisor
        self.store.add_worker("w2", "task 2", runner="custom", permission_mode="unsafe")

        log_dir = self.root / "logs"
        log_dir.mkdir()
        flag_file = self.root / "w1_started"
        gate_file = self.root / "w1_release"

        stub = self._make_stub(
            "stub_cuj2.py",
            f"import json, os, sys, time\n"
            f"from pathlib import Path\n"
            f"agent = os.environ['SWARMCTL_AGENT']\n"
            f"delta = sys.stdin.read()\n"
            f"log_dir = Path({str(log_dir)!r})\n"
            f"idx = len(list(log_dir.glob(f'{{agent}}_*.txt')))\n"
            f"(log_dir / f'{{agent}}_{{idx}}.txt').write_text(delta, encoding='utf-8')\n"
            f"if agent == 'w1' and idx == 0:\n"
            f"    Path({str(flag_file)!r}).write_text('1', encoding='utf-8')\n"
            f"    deadline = time.monotonic() + 5.0\n"
            f"    while not Path({str(gate_file)!r}).exists() and time.monotonic() < deadline:\n"
            f"        time.sleep(0.01)\n"
            f"print(json.dumps({{'session_id': f'sid-{{agent}}-{{idx}}', 'result': 'done'}}))\n",
        )
        old_custom = os.environ.get("SWARMCTL_CUSTOM_CMD")
        os.environ["SWARMCTL_CUSTOM_CMD"] = str(stub)
        try:
            def factory(runner: str) -> object:
                if runner == "claude":
                    return ClaudeAdapter(binary=str(stub))
                return get_adapter(runner)

            mid_turn_obs: dict[str, object] = {}

            def injector() -> None:
                s2 = SwarmStore(self.db_path)
                try:
                    deadline = time.monotonic() + 5.0
                    while not flag_file.exists() and time.monotonic() < deadline:
                        time.sleep(0.01)
                    w1_mid = s2.get_worker("w1")
                    w2_mid = s2.get_worker("w2")
                    mid_turn_obs["w1_state"] = w1_mid["state"] if w1_mid else None
                    mid_turn_obs["w1_pid"] = w1_mid["pid"] if w1_mid else None
                    mid_turn_obs["w2_state"] = w2_mid["state"] if w2_mid else None
                    s2.post_message("coordinator", "@w1 follow-up #3 mid-turn")
                    gate_file.write_text("go", encoding="utf-8")
                finally:
                    s2.close()

            t = threading.Thread(target=injector)
            t.start()
            rc = run_supervisor_loop(
                self.swarm_dir,
                idle_timeout_sec=0.05,
                tick_sec=0.01,
                adapter_factory=factory,
            )
            t.join(timeout=5.0)
            self.assertEqual(rc, 0)
        finally:
            if old_custom is None:
                os.environ.pop("SWARMCTL_CUSTOM_CMD", None)
            else:
                os.environ["SWARMCTL_CUSTOM_CMD"] = old_custom

        self.assertEqual(mid_turn_obs.get("w1_state"), "working")
        self.assertIsNotNone(mid_turn_obs.get("w1_pid"))
        self.assertEqual(mid_turn_obs.get("w2_state"), "waiting")

        w1_turn0 = (log_dir / "w1_0.txt").read_text(encoding="utf-8")
        self.assertIn('seq="1"', w1_turn0)
        self.assertNotIn('seq="3"', w1_turn0)
        w1_turn1 = (log_dir / "w1_1.txt").read_text(encoding="utf-8")
        self.assertIn('seq="3"', w1_turn1)
        self.assertNotIn('seq="1"', w1_turn1)
        self.assertTrue((log_dir / "w2_0.txt").exists())

        w1_final = self.store.get_worker("w1")
        w2_final = self.store.get_worker("w2")
        assert w1_final is not None and w2_final is not None
        self.assertEqual(w1_final["state"], "waiting")
        self.assertIsNone(w1_final["pid"])
        self.assertEqual(w1_final["turn_count"], 2)
        self.assertGreaterEqual(w1_final["last_seen_seq"], 3)  # system turn-summaries may follow
        self.assertEqual(w1_final["session_id"], "sid-w1-1")
        self.assertEqual(w2_final["state"], "waiting")
        self.assertIsNone(w2_final["pid"])
        self.assertEqual(w2_final["turn_count"], 1)

    def test_cuj3_fork_session_cross_cwd_seed_and_switch_model_applied(self) -> None:
        self.store.init_swarm("default", str(self.root))
        self.store.add_worker("parent", "parent brief", model="sonnet")

        argv_log = self.root / "argv_log.jsonl"
        stub = self._make_stub(
            "stub_cuj3.py",
            f"import json, os, sys\n"
            f"from pathlib import Path\n"
            f"agent = os.environ['SWARMCTL_AGENT']\n"
            f"delta = sys.stdin.read()\n"
            f"with open({str(argv_log)!r}, 'a', encoding='utf-8') as f:\n"
            f"    f.write(json.dumps({{'agent': agent, 'argv': sys.argv[1:], 'has_seed': '<transcript_seed>\\n' in delta}}) + '\\n')\n"
            f"print(json.dumps({{'session_id': f'sid-{{agent}}', 'result': 'ok'}}))\n",
        )
        factory = lambda r: ClaudeAdapter(binary=str(stub))

        # Run parent turn 1 -> records session_id='sid-parent'
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.03, tick_sec=0.01, adapter_factory=factory)
        parent = self.store.get_worker("parent")
        assert parent is not None
        self.assertEqual(parent["session_id"], "sid-parent")

        # 1) Same-CWD fork -> uses --resume sid-parent --fork-session, no <transcript_seed>
        child = self.store.add_worker("child", "forked task", model="sonnet", fork_from="parent")
        self.assertEqual(child["fork_session_id"], "sid-parent")
        self.assertEqual(child["transcript_seed"], "")

        # 2) Cross-CWD share fork -> uses <transcript_seed>, no --fork-session, cleared after turn 1
        cross_dir = self.root / "share-cross"
        cross_dir.mkdir()
        child_cross = self.store.add_worker(
            "child-cross", "cross task", workspace_mode="share", workspace_path=str(cross_dir), fork_from="parent"
        )
        self.assertEqual(child_cross["fork_session_id"], "")
        self.assertTrue(child_cross["transcript_seed"])

        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.03, tick_sec=0.01, adapter_factory=factory)

        child_after1 = self.store.get_worker("child")
        cross_after1 = self.store.get_worker("child-cross")
        assert child_after1 is not None and cross_after1 is not None
        self.assertEqual(child_after1["fork_session_id"], "")
        self.assertEqual(child_after1["session_id"], "sid-child")
        self.assertEqual(cross_after1["transcript_seed"], "")

        # Switch model on child while waiting, then trigger turn 2
        self.store.switch_model("child", "opus")
        self.store.post_message("coordinator", "@child @child-cross run turn 2")
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.03, tick_sec=0.01, adapter_factory=factory)

        records = [json.loads(ln) for ln in argv_log.read_text(encoding="utf-8").splitlines() if ln.strip()]
        child_runs = [r for r in records if r["agent"] == "child"]
        cross_runs = [r for r in records if r["agent"] == "child-cross"]
        self.assertEqual(len(child_runs), 2)
        self.assertEqual(len(cross_runs), 2)

        # Same-CWD turn 1 vs turn 2
        self.assertIn("--fork-session", child_runs[0]["argv"])
        self.assertFalse(child_runs[0]["has_seed"])
        self.assertEqual(child_runs[0]["argv"][child_runs[0]["argv"].index("--model") + 1], "sonnet")
        self.assertNotIn("--fork-session", child_runs[1]["argv"])
        self.assertEqual(child_runs[1]["argv"][child_runs[1]["argv"].index("--model") + 1], "opus")

        # Cross-CWD turn 1 injected <transcript_seed>; turn 2 did not
        self.assertNotIn("--fork-session", cross_runs[0]["argv"])
        self.assertTrue(cross_runs[0]["has_seed"])
        self.assertFalse(cross_runs[1]["has_seed"])

    def test_edge2_killing_reaps_entire_pgid_orphan_killing_and_clean_vs_dirty_worktree(self) -> None:
        _git(self.root, "init")
        (self.root / "README.md").write_text("hello\n", encoding="utf-8")
        _git(self.root, "add", "README.md")
        _git(self.root, "commit", "-m", "initial")

        self.store.init_swarm("default", str(self.root), max_concurrent=4)
        wm = WorkspaceManager()

        wt_clean, br_clean = wm.create(self.root, self.swarm_dir, "w-clean", "share", swarm_id="default")
        wt_dirty, br_dirty = wm.create(self.root, self.swarm_dir, "w-dirty", "share", swarm_id="default")

        self.store.add_worker(
            "w-clean", "clean worktree worker", workspace_mode="share", workspace_path=str(wt_clean), branch_name=br_clean
        )
        self.store.add_worker(
            "w-dirty", "dirty worktree worker", workspace_mode="share", workspace_path=str(wt_dirty), branch_name=br_dirty
        )
        # Also test Step 1 orphan 'killing' worker (not in active, with a real detached PGID)
        orphan_proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            start_new_session=True,
        )
        self.store.add_worker("w-orphan-kill", "orphan killing worker")
        with self.store._write_tx() as conn:
            conn.execute(
                "UPDATE workers SET state = 'killing', pid = ? WHERE name = 'w-orphan-kill'",
                (orphan_proc.pid,),
            )

        pids_dir = self.root / "pids"
        pids_dir.mkdir()
        stub = self._make_stub(
            "stub_pgid_trap.py",
            f"import os, signal, subprocess, sys, time\n"
            f"from pathlib import Path\n"
            f"agent = os.environ['SWARMCTL_AGENT']\n"
            f"signal.signal(signal.SIGTERM, lambda *_: None)\n"
            f"if agent == 'w-dirty':\n"
            f"    (Path.cwd() / 'uncommitted.txt').write_text('dirty', encoding='utf-8')\n"
            f"child = subprocess.Popen(\n"
            f"    [sys.executable, '-c', 'import signal, time; signal.signal(signal.SIGTERM, lambda *_: None); '\n"
            f"                           '[(time.sleep(0.2)) for _ in range(300)]']\n"
            f")\n"
            f"(Path({str(pids_dir)!r}) / f'{{agent}}.pids').write_text(f'{{os.getpid()}},{{child.pid}}', encoding='utf-8')\n"
            f"for _ in range(300):\n"
            f"    time.sleep(0.2)\n",
        )
        factory = lambda r: ClaudeAdapter(binary=str(stub))

        def killer() -> None:
            s2 = SwarmStore(self.db_path)
            try:
                deadline = time.monotonic() + 5.0
                while (
                    not (pids_dir / "w-clean.pids").exists() or not (pids_dir / "w-dirty.pids").exists()
                ) and time.monotonic() < deadline:
                    time.sleep(0.01)
                s2.mark_killing("w-clean")
                s2.mark_killing("w-dirty")
            finally:
                s2.close()

        t = threading.Thread(target=killer)
        t.start()
        rc = run_supervisor_loop(
            self.swarm_dir,
            idle_timeout_sec=0.05,
            tick_sec=0.02,
            kill_grace_sec=0.1,
            adapter_factory=factory,
            workspace_manager=wm,
        )
        t.join(timeout=5.0)
        self.assertEqual(rc, 0)

        # Reap our local Popen handle for orphan_proc
        orphan_proc.poll()
        self.assertFalse(_is_pid_alive(orphan_proc.pid))
        w_ok = self.store.get_worker("w-orphan-kill")
        assert w_ok is not None
        self.assertEqual(w_ok["state"], "killed")
        self.assertIsNone(w_ok["pid"])

        for agent in ("w-clean", "w-dirty"):
            raw = (pids_dir / f"{agent}.pids").read_text(encoding="utf-8")
            parent_pid, child_pid = [int(x) for x in raw.split(",")]
            self.assertFalse(_is_pid_alive(parent_pid))
            self.assertFalse(_is_pid_alive(child_pid))
            w = self.store.get_worker(agent)
            assert w is not None
            self.assertEqual(w["state"], "killed")
            self.assertIsNone(w["pid"])

        self.assertFalse(wt_clean.exists())
        self.assertTrue(wt_dirty.exists())
        self.assertTrue((wt_dirty / "uncommitted.txt").exists())

        msgs = self.store.read_board(since=0, limit=50)["messages"]
        dirty_notices = [m for m in msgs if m["sender"] == "system" and "[dirty-worktree]" in m["body"]]
        self.assertEqual(len(dirty_notices), 1)
        self.assertIn("w-dirty", dirty_notices[0]["body"])
        self.assertEqual(dirty_notices[0]["mentions"], ["coordinator"])

    def test_edge2_crash_recovery_orphan_dead_pid_and_adapter_permission_error(self) -> None:
        self.store.init_swarm("default", str(self.root), max_concurrent=4)

        self.store.add_worker("w-crash", "will exit 2")
        self.store.add_worker("w-perm", "opencode readonly", runner="opencode", permission_mode="readonly")

        # Freshly exited subprocess PID instead of hardcoded 999999
        dead_proc = subprocess.Popen([sys.executable, "-c", "pass"])
        dead_proc.wait(timeout=5.0)
        dead_pid = dead_proc.pid

        self.store.add_worker("w-orphan", "orphan task")
        with self.store._write_tx() as conn:
            conn.execute(
                "UPDATE workers SET state = 'working', pid = ?, consecutive_crashes = 1 WHERE name = 'w-orphan'",
                (dead_pid,),
            )

        crash_stub = self._make_stub(
            "stub_crash.py",
            "import sys\nsys.stderr.write('fatal crash\\n')\nsys.exit(2)\n",
        )

        def factory(runner: str) -> object:
            if runner == "claude":
                return ClaudeAdapter(binary=str(crash_stub))
            return get_adapter(runner)

        rc = run_supervisor_loop(
            self.swarm_dir,
            idle_timeout_sec=0.05,
            tick_sec=0.01,
            adapter_factory=factory,
        )
        self.assertEqual(rc, 0)

        msgs = self.store.read_board(since=0, limit=50)["messages"]
        head_seq = max(m["seq"] for m in msgs if m["sender"] != "system")
        for name, expected_err_substr in [
            ("w-crash", "fatal crash"),
            ("w-perm", "does not support enforced 'readonly' guardrails"),
            ("w-orphan", f"Orphan worker PID {dead_pid} died unexpectedly"),
        ]:
            w = self.store.get_worker(name)
            assert w is not None
            self.assertEqual(w["state"], "stopped")
            self.assertIsNone(w["pid"])
            self.assertEqual(w["turn_count"], 1)
            self.assertGreaterEqual(w["last_seen_seq"], head_seq)  # alerts posted by system may precede a claim
            self.assertIn(expected_err_substr, w["last_error"])
        alerts = {(m["body"].split("]")[0] + "]", n) for m in msgs if m["sender"] == "system" and m["mentions"] == ["coordinator"]
                  for n in ("w-crash", "w-perm", "w-orphan") if f"worker {n} " in m["body"]}
        self.assertEqual(alerts, {("[worker-error]", "w-crash"), ("[circuit-breaker]", "w-perm"), ("[crash-loop]", "w-orphan")})

    def test_edge2_flock_exclusivity_ensure_supervisor_and_unlock_check_relock(self) -> None:
        self.store.init_swarm("default", str(self.root))
        lock_path = self.swarm_dir / "supervisor.lock"

        # 1) When lock is held exclusively, run_supervisor_loop returns 0 and ensure_supervisor returns None
        with open(lock_path, "a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.01, tick_sec=0.01), 0)
            self.assertIsNone(ensure_supervisor(self.swarm_dir, idle_timeout_sec=0.05, tick_sec=0.01))
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)

        # 2) Queue real work for a custom runner and verify ensure_supervisor's detached daemon processes it
        stub = self._make_stub(
            "stub_daemon.py",
            "import json, sys\n_ = sys.stdin.read()\nprint(json.dumps({'session_id': 's-daemon', 'result': 'ok'}))\n",
        )
        old_custom = os.environ.get("SWARMCTL_CUSTOM_CMD")
        os.environ["SWARMCTL_CUSTOM_CMD"] = str(stub)
        try:
            self.store.add_worker("w-daemon", "daemon task", runner="custom", permission_mode="unsafe")
            pid = ensure_supervisor(self.swarm_dir, idle_timeout_sec=0.05, tick_sec=0.01)
            self.assertIsNotNone(pid)
            assert pid is not None and pid > 0
            deadline = time.monotonic() + 5.0
            while _is_pid_alive(pid) and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertFalse(_is_pid_alive(pid))
            self.assertTrue(lock_path.exists())
            w_daemon = self.store.get_worker("w-daemon")
            assert w_daemon is not None
            self.assertEqual(w_daemon["turn_count"], 1)
            self.assertEqual(w_daemon["state"], "waiting")
        finally:
            if old_custom is None:
                os.environ.pop("SWARMCTL_CUSTOM_CMD", None)
            else:
                os.environ["SWARMCTL_CUSTOM_CMD"] = old_custom

        # 3) Verify `python3 -m hivectl.supervisor --help` emits zero runpy RuntimeWarnings on stderr (N10)
        scripts_root = str(Path(__file__).resolve().parents[1])
        env = {**os.environ, "PYTHONPATH": scripts_root}
        help_res = subprocess.run(
            [sys.executable, "-m", "hivectl.supervisor", "--help"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(help_res.stderr, "")

        # 4) Unlock-check-relock race hook
        self.store.add_worker("w1", "initial task")
        factory = lambda r: ClaudeAdapter(binary=str(stub))
        hook_fired = {"count": 0}

        def race_hook() -> None:
            if hook_fired["count"] == 0:
                hook_fired["count"] += 1
                self.store.post_message("coordinator", "@w1 arrived right after unlock")

        rc = run_supervisor_loop(
            self.swarm_dir,
            idle_timeout_sec=0.02,
            tick_sec=0.01,
            adapter_factory=factory,
            on_before_unlock_check=race_hook,
        )
        self.assertEqual(rc, 0)
        self.assertEqual(hook_fired["count"], 1)
        w1 = self.store.get_worker("w1")
        assert w1 is not None
        self.assertEqual(w1["turn_count"], 2)
        self.assertEqual(w1["state"], "waiting")

    def test_edge3_self_mention_ignored_timeout_and_max_turns_circuit_breakers(self) -> None:
        self.store.init_swarm("default", str(self.root), max_concurrent=4, max_turns=2)
        w_self = self.store.add_worker("w-self", "post self mention")
        self.store.add_worker("w-timeout", "will timeout", timeout_sec=0.1)
        self.store.add_worker("w-max", "will reach max_turns=2")

        stub = self._make_stub(
            "stub_edge3.py",
            "import json, os, sys, time\n"
            "_ = sys.stdin.read()\n"
            "agent = os.environ['SWARMCTL_AGENT']\n"
            "if agent == 'w-timeout':\n"
            "    time.sleep(30)\n"
            "print(json.dumps({'session_id': f'sid-{agent}', 'result': 'ok'}))\n",
        )
        factory = lambda r: ClaudeAdapter(binary=str(stub))

        rc = run_supervisor_loop(
            self.swarm_dir,
            idle_timeout_sec=0.05,
            tick_sec=0.02,
            kill_grace_sec=0.05,
            adapter_factory=factory,
        )
        self.assertEqual(rc, 0)

        self.store.post_message("w-self", "@w-self note to self", token=w_self["worker_token"])
        self.store.post_message("coordinator", "@w-max second turn to hit max_turns")

        rc2 = run_supervisor_loop(
            self.swarm_dir,
            idle_timeout_sec=0.05,
            tick_sec=0.02,
            kill_grace_sec=0.05,
            adapter_factory=factory,
        )
        self.assertEqual(rc2, 0)

        w_self_row = self.store.get_worker("w-self")
        assert w_self_row is not None
        self.assertEqual(w_self_row["turn_count"], 1)
        self.assertEqual(w_self_row["state"], "waiting")

        w_to_row = self.store.get_worker("w-timeout")
        assert w_to_row is not None
        self.assertEqual(w_to_row["state"], "stopped")
        self.assertIsNone(w_to_row["pid"])
        self.assertEqual(w_to_row["turn_count"], 1)
        self.assertIn("Turn exceeded timeout", w_to_row["last_error"])

        w_max_row = self.store.get_worker("w-max")
        assert w_max_row is not None
        self.assertEqual(w_max_row["state"], "stopped")
        self.assertIsNone(w_max_row["pid"])
        self.assertEqual(w_max_row["turn_count"], 2)
        self.assertIn("Reached max_turns (2)", w_max_row["last_error"])

        msgs = self.store.read_board(since=0, limit=50)["messages"]
        cb_msgs = [m for m in msgs if m["sender"] == "system" and "[circuit-breaker]" in m["body"]]
        self.assertEqual(len(cb_msgs), 2)
        bodies = "\n".join(m["body"] for m in cb_msgs)
        self.assertIn("worker w-timeout halted: turn exceeded timeout", bodies)
        self.assertIn("worker w-max halted: reached max_turns (2)", bodies)
        for m in cb_msgs:
            self.assertEqual(m["mentions"], ["coordinator"])

        # Also verify w-self posting @all does not wake w-self itself
        self.store.mark_killing("w-timeout")
        self.store.mark_killed("w-timeout")
        self.store.post_message("w-self", "@all broadcast from w-self", token=w_self["worker_token"])
        run_supervisor_loop(
            self.swarm_dir,
            idle_timeout_sec=0.03,
            tick_sec=0.01,
            adapter_factory=factory,
        )
        w_self_after_all = self.store.get_worker("w-self")
        assert w_self_after_all is not None
        self.assertEqual(w_self_after_all["turn_count"], 1)

    def test_regressions_pgid_nonleader_external_killed_and_poll_before_timeout(self) -> None:
        # H1: When proc is None and PID is a live non-leader process in our own PGID (so killpg(pid, 0)
        # raises ProcessLookupError while kill(pid, 0) succeeds), _is_pgid_alive returns False (no livelock).
        non_leader = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
        try:
            self.assertNotEqual(os.getpgid(non_leader.pid), non_leader.pid)
            self.assertFalse(_is_pgid_alive(non_leader.pid, None))
            dead, _ = _reap_pgid_step(non_leader.pid, None, None, time.monotonic(), 0.1)
            self.assertTrue(dead)
        finally:
            non_leader.terminate()
            non_leader.wait(timeout=5.0)

        # M4 & M5:
        # - w-fast exits 0 immediately even with turn_timeout_sec=0.001, and because proc.poll() is checked
        #   before timeout when tick runs, it completes cleanly (state='waiting') rather than timing out.
        # - w-ext-killed is marked 'killed' externally while active, and supervisor reaps it & exits cleanly.
        self.store.init_swarm("default", str(self.root), max_concurrent=4)
        self.store.add_worker("w-fast", "fast worker", timeout_sec=0.04)
        self.store.add_worker("w-ext-killed", "externally killed worker", timeout_sec=0.04)

        ext_flag = self.root / "ext_started"
        stub = self._make_stub(
            "stub_reg.py",
            f"import json, os, sys, time\n"
            f"from pathlib import Path\n"
            f"_ = sys.stdin.read()\n"
            f"agent = os.environ['SWARMCTL_AGENT']\n"
            f"if agent == 'w-ext-killed':\n"
            f"    Path({str(ext_flag)!r}).write_text('1', encoding='utf-8')\n"
            f"    time.sleep(30)\n"
            f"print(json.dumps({{'session_id': f'sid-{{agent}}', 'result': 'ok'}}))\n",
        )
        factory = lambda r: ClaudeAdapter(binary=str(stub))

        def ext_killer() -> None:
            s2 = SwarmStore(self.db_path)
            try:
                deadline = time.monotonic() + 5.0
                while not ext_flag.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                # Directly mark killed (skipping killing) to test M4 Step 3 external killed cleanup
                s2.mark_killed("w-ext-killed")
            finally:
                s2.close()

        t = threading.Thread(target=ext_killer)
        t.start()
        rc = run_supervisor_loop(
            self.swarm_dir,
            idle_timeout_sec=0.05,
            tick_sec=0.05,
            kill_grace_sec=0.02,
            adapter_factory=factory,
        )
        t.join(timeout=5.0)
        self.assertEqual(rc, 0)

        w_fast = self.store.get_worker("w-fast")
        w_ext = self.store.get_worker("w-ext-killed")
        assert w_fast is not None and w_ext is not None
        self.assertEqual(w_fast["state"], "waiting")
        self.assertEqual(w_fast["turn_count"], 1)
        self.assertEqual(w_ext["state"], "killed")


    # ---- SLICE-6: stream mirror, watchdogs, alerts, wiring ----
    _EV_INIT = {"type": "system", "subtype": "init", "session_id": "sid-1"}
    _EV_TEXT = {"type": "assistant", "message": {"content": [{"type": "text", "text": "x" * 600}]}}
    _EV_RES = {"type": "result", "result": "ok", "usage": {"input_tokens": 7, "output_tokens": 3}, "total_cost_usd": 0.5, "duration_ms": 9}

    def _stream_stub(self, body: str) -> object:
        pre = f"import json, os, sys, time\nfrom pathlib import Path\n_ = sys.stdin.read()\nagent = os.environ['SWARMCTL_AGENT']\n"
        pre += f"def emit(o):\n    sys.stdout.write(json.dumps(o) + '\\n'); sys.stdout.flush()\n"
        stub = self._make_stub("stub_stream.py", pre + body)
        return lambda r: ClaudeAdapter(binary=str(stub))

    def _alerts(self) -> list[dict]:
        return [m for m in self.store.read_board(since=0, limit=100)["messages"] if m["sender"] == "system"]

    def test_turn_log_mirror_and_prune(self) -> None:
        self.store.init_swarm("default", str(self.root))
        self.store.add_worker("w", "task")
        logs = self.swarm_dir / "logs" / "w"
        logs.mkdir(parents=True)
        for n in range(2, 27):
            (logs / f"turn-{n}.jsonl").write_text("old", encoding="utf-8")
        ino = (logs / "turn-26.jsonl").stat().st_ino
        evs = [self._EV_INIT, self._EV_TEXT, self._EV_RES]
        fac = self._stream_stub(f"for o in {evs!r}:\n    emit(o)\n")
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.03, tick_sec=0.01, adapter_factory=fac)
        want = "".join(json.dumps(o) + "\n" for o in evs).encode()
        self.assertEqual((logs / "turn-1.jsonl").read_bytes(), want)
        self.assertEqual(len(list(logs.glob("turn-*.jsonl"))), 20)
        self.assertFalse((logs / "turn-7.jsonl").exists())
        self.assertEqual((logs / "turn-8.jsonl").read_text(encoding="utf-8"), "old")
        self.assertEqual((logs / "turn-26.jsonl").stat().st_ino, ino)
        w = self.store.get_worker("w")
        assert w is not None
        self.assertEqual((w["log_offset"], w["session_id"], w["turn_count"]), (len(want), "sid-1", 1))

    def test_early_sid_split_chunk_init(self) -> None:
        self.store.init_swarm("default", str(self.root))
        self.store.add_worker("w", "task")
        g1, g2, half = (self.root / n for n in ("g1", "g2", "half"))
        line = json.dumps(self._EV_INIT | {"session_id": "sid-early"})
        fac = self._stream_stub(
            f"line = {line!r} + '\\n'\nsys.stdout.write(line[:20]); sys.stdout.flush()\nPath({str(half)!r}).write_text('1')\n"
            f"while not Path({str(g1)!r}).exists(): time.sleep(0.01)\nsys.stdout.write(line[20:]); sys.stdout.flush()\n"
            f"while not Path({str(g2)!r}).exists(): time.sleep(0.01)\nemit({self._EV_RES!r})\n")
        obs: dict = {}

        def poke() -> None:
            s2, end = SwarmStore(self.db_path), time.monotonic() + 5
            while not half.exists() and time.monotonic() < end:
                time.sleep(0.01)
            time.sleep(0.1)  # several ticks with only half an init line
            w = s2.get_worker("w")
            assert w is not None
            obs["half_sid"] = w["session_id"]
            g1.write_text("1")
            while time.monotonic() < end and not (s2.get_worker("w") or {}).get("session_id"):
                time.sleep(0.01)
            w = s2.get_worker("w")
            assert w is not None
            obs["mid"] = (w["state"], w["session_id"], w["log_offset"])
            g2.write_text("1")
            s2.close()

        t = threading.Thread(target=poke)
        t.start()
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.03, tick_sec=0.01, adapter_factory=fac)
        t.join(timeout=5)
        self.assertEqual(obs["half_sid"], "")
        self.assertEqual(obs["mid"], ("working", "sid-early", len(line) + 1))

    def _hang_run(self, **wkw: object) -> tuple[int, dict]:
        """Silent worker + fake clock (+1s per tick once the child is up): deterministic watchdog trigger."""
        self.store.init_swarm("default", str(self.root))
        self.store.add_worker("w", "task", **wkw)  # type: ignore[arg-type]
        pidf, now = self.root / "pid", [0.0]
        fac = self._stream_stub(f"Path({str(pidf)!r}).write_text(str(os.getpid()))\ntime.sleep(30)\n")

        def sleep(_: float) -> None:
            now[0] += 1.0 if pidf.exists() else 0.0
            time.sleep(0.02)

        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.5, tick_sec=0.01, kill_grace_sec=2.0,
                            adapter_factory=fac, clock=lambda: now[0], sleep=sleep)
        pid = int(pidf.read_text())
        w = self.store.get_worker("w")
        assert w is not None
        return pid, w

    def test_stall_watchdog_kills_pgid(self) -> None:
        pid, w = self._hang_run(stall_timeout_sec=3.0)
        self.assertFalse(_is_pid_alive(pid))
        self.assertEqual(w["state"], "stopped")
        alerts = self._alerts()
        self.assertEqual(len(alerts), 2)
        self.assertTrue(alerts[0]["body"].startswith("[stall-warning]"))
        self.assertEqual(alerts[0]["mentions"], ["coordinator"])
        self.assertTrue(alerts[1]["body"].startswith("[circuit-breaker]") and "stalled" in alerts[1]["body"])
        self.assertEqual(alerts[1]["mentions"], ["coordinator"])

    def test_per_worker_timeout_no_900(self) -> None:
        pid, w = self._hang_run(timeout_sec=2.0)
        self.assertFalse(_is_pid_alive(pid))
        self.assertIn("exceeded timeout (2.0s)", w["last_error"])
        self.assertNotIn("900.0", (Path(__file__).resolve().parents[1] / "hivectl" / "supervisor.py").read_text(encoding="utf-8"))

    def test_429_parks_without_turn_count(self) -> None:
        self.store.init_swarm("default", str(self.root))
        self.store.add_worker("w", "task")
        ok = self.root / "ok"
        limited = {"type": "result", "is_error": True, "api_error_status": 429, "result": "usage limit reached|1893456000"}
        fac = self._stream_stub(
            f"emit({self._EV_INIT!r})\nif Path({str(ok)!r}).exists():\n    emit({self._EV_RES!r})\n    sys.exit(0)\nemit({limited!r})\nsys.exit(1)\n")
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.03, tick_sec=0.01, adapter_factory=fac)
        w, until = self.store.get_worker("w"), datetime.fromtimestamp(1893456000, timezone.utc).isoformat(timespec="seconds")
        assert w is not None
        self.assertEqual((w["state"], w["turn_count"], w["session_id"]), ("waiting", 0, "sid-1"))
        self.assertTrue(self.store.get_meta()["rate_limited_at"])
        (a,) = self._alerts()
        self.assertTrue(a["body"].startswith("[rate-limited]") and until in a["body"] and a["mentions"] == ["coordinator"])
        self.store.post_message("coordinator", "@w more")
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.03, tick_sec=0.01, adapter_factory=fac)
        self.assertEqual(self.store.get_worker("w")["turn_count"], 0)  # type: ignore[index]
        self.store.clear_rate_limit()
        ok.write_text("1")
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.03, tick_sec=0.01, adapter_factory=fac)
        self.assertEqual(self.store.get_worker("w")["turn_count"], 1)  # type: ignore[index]

    def test_silent_exit0_turn_summary_and_usage(self) -> None:
        self.store.init_swarm("default", str(self.root))
        self.store.add_worker("quiet", "task")
        talk = self.store.add_worker("talk", "task")
        fac = self._stream_stub(
            f"sys.path.insert(0, {str(Path(__file__).resolve().parents[1])!r})\nfrom hivectl import SwarmStore\n"
            f"if agent == 'talk':\n    SwarmStore({str(self.db_path)!r}).post_message(agent, 'hi', token=os.environ['SWARMCTL_WORKER_TOKEN'])\n"
            f"for o in [{self._EV_INIT!r}, {self._EV_TEXT!r}, {self._EV_RES!r}]:\n    emit(o)\n")
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.03, tick_sec=0.01, adapter_factory=fac)
        sums = [m for m in self._alerts() if m["body"].startswith("[turn-summary]")]
        self.assertEqual(len(sums), 1)
        self.assertIn("quiet", sums[0]["body"])
        self.assertIn("x" * 400, sums[0]["body"])
        self.assertNotIn("x" * 401, sums[0]["body"])
        self.assertEqual(sums[0]["mentions"], ["coordinator"])
        for name in ("quiet", "talk"):
            ins = self.store.inspect_worker(name)
            self.assertEqual((ins["turn_usage"][0]["turn_no"], ins["turn_usage"][0]["input_tokens"]), (1, 7))
            self.assertEqual(ins["usage_totals"]["output_tokens"], 3)
        self.assertNotIn(talk["worker_token"], json.dumps(self._alerts()))

    def test_request_fields_and_remove_kwargs(self) -> None:
        wt = self.root / ".hive" / "wt"
        wt.mkdir(parents=True)
        self.store.init_swarm("default", str(self.root), worktree_root=str(self.root / "wtroot"))
        self.store.add_worker("w", "t", workspace_mode="share", workspace_path=str(wt), branch_name="b", branch_owned=0,
                              allow_write=["a/b"], allow_subagents=1)
        seen: dict = {}
        stub = self._make_stub("stub_ok.py", "import sys\n_ = sys.stdin.read()\n")

        class Spy(ClaudeAdapter):
            def start_turn(self, req: TurnRequest) -> subprocess.Popen:
                seen["req"] = req
                return super().start_turn(req)

        class SpyWM(WorkspaceManager):
            def remove(self, *a: object, **kw: object) -> None:
                seen["remove"] = kw

        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.03, tick_sec=0.01, adapter_factory=lambda r: Spy(binary=str(stub)))
        req = seen["req"]
        self.assertEqual((req.allow_write, req.allow_subagents, req.swarm_dir, req.timeout_sec), (("a/b",), True, str(self.swarm_dir), 1800.0))
        self.store.mark_killing("w")
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.03, tick_sec=0.01, workspace_manager=SpyWM())
        self.assertEqual(seen["remove"], {"force": False, "branch_owned": False, "worktree_root": str(self.root / "wtroot")})


    def test_v2_stamps_version(self) -> None:
        self.store.init_swarm("default", str(self.root), supervisor_version=1)
        (self.swarm_dir / "supervisor.lock").write_text("11111 v1\n", encoding="utf-8")
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.02, tick_sec=0.01)
        self.assertEqual(self.store.get_meta()["supervisor_version"], 2)
        self.assertEqual((self.swarm_dir / "supervisor.lock").read_text(encoding="utf-8"), f"{os.getpid()} v2\n")

    def test_stale_v1_restart(self) -> None:
        self.store.init_swarm("default", str(self.root), supervisor_version=1)
        self.store.add_worker("w", "task")
        lock = self.swarm_dir / "supervisor.lock"
        v1 = subprocess.Popen(
            [sys.executable, "-c", f"import fcntl, time; f = open({str(lock)!r}, 'a+'); fcntl.flock(f, fcntl.LOCK_EX); print(1, flush=True); time.sleep(60)",
             "-m", "hivectl.supervisor", f"--swarm-dir={self.swarm_dir}"], stdout=subprocess.PIPE, text=True)
        try:
            assert v1.stdout is not None and v1.stdout.readline().strip() == "1"
            with self.store._write_tx() as conn:  # busy v1: drain first, never orphan a turn
                conn.execute("UPDATE workers SET state = 'working', pid = ? WHERE name = 'w'", (v1.pid,))
            self.assertIsNone(ensure_supervisor(self.swarm_dir, idle_timeout_sec=0.05, tick_sec=0.01))
            self.assertIsNone(v1.poll())
            with self.store._write_tx() as conn:
                conn.execute("UPDATE workers SET state = 'waiting', pid = NULL WHERE name = 'w'")
            pid = ensure_supervisor(self.swarm_dir, idle_timeout_sec=0.05, tick_sec=0.01, kill_grace_sec=0.5)
            self.assertIsNotNone(pid)
            self.assertIsNotNone(v1.wait(timeout=5))
            end = time.monotonic() + 5
            while _is_pid_alive(pid) and time.monotonic() < end: time.sleep(0.02)
            self.assertEqual(self.store.get_meta()["supervisor_version"], 2)
        finally:
            v1.kill(); v1.wait()
            if v1.stdout is not None: v1.stdout.close()

    def test_stage5_critic_regressions(self) -> None:
        self.store.init_swarm("default", str(self.root), supervisor_version=1)
        # H1: lockfile PID 0 or decoy process (hivectl.supervisor without `-m`) never killed; empty pids returns fast
        lock = self.swarm_dir / "supervisor.lock"
        decoy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "hivectl.supervisor", f"--swarm-dir={self.swarm_dir}"])
        try:
            with open(lock, "w", encoding="utf-8") as lf:
                lf.write(f"0\n{decoy.pid}\n"); fcntl.flock(lf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                t0 = time.monotonic()
                self.assertIsNone(ensure_supervisor(self.swarm_dir, idle_timeout_sec=0.05, tick_sec=0.01, kill_grace_sec=3.0))
                self.assertLess(time.monotonic() - t0, 0.5); self.assertIsNone(decoy.poll())
        finally:
            decoy.kill(); decoy.wait()
        # H2/H5/H7/M8: token scrub + @defang (no re-wake loop), 429 on exit0+rate_limit & stderr, negative usage clamp, finish() SID
        w_tok = self.store.add_worker("w-err", "t")["worker_token"]
        for n in ("w-rl0", "w-rlerr", "w-neg"): self.store.add_worker(n, "t")
        fac = self._stream_stub(
            "tok = os.environ['SWARMCTL_WORKER_TOKEN']\n"
            "if agent == 'w-err': sys.stderr.write(f'boom @w-err @all {tok}\\n'); sys.exit(2)\n"
            "if agent == 'w-rl0':\n    emit({'type':'rate_limit_event','rate_limit_info':{'status':'rejected','resetsAt':1893456000}})\n"
            "    emit({'type':'result','is_error':True,'result':'generic err'}); sys.exit(0)\n"
            "if agent == 'w-rlerr': sys.stderr.write('HTTP 429 Too Many Requests | 1893456000\\n'); sys.exit(1)\n"
            "sys.stdout.write(json.dumps({'type':'system','subtype':'init','session_id':'sid-fin'}) + '\\n')\n"
            "sys.stdout.write(json.dumps({'type':'result','result':f'ok @w-neg @all {tok}','usage':{'input_tokens':-5,'output_tokens':4},'total_cost_usd':-1.0,'duration_ms':-9}))\n")
        for _ in range(3):
            run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.02, tick_sec=0.01, adapter_factory=fac)
            self.store.clear_rate_limit()
        self.assertEqual((self.store.get_worker("w-err")["turn_count"], self.store.get_worker("w-rl0")["turn_count"], self.store.get_worker("w-rlerr")["turn_count"]), (1, 0, 0))  # type: ignore[index]
        w_neg = self.store.inspect_worker("w-neg")
        self.assertEqual((w_neg["session_id"], w_neg["turn_count"], w_neg["turn_usage"][0]["input_tokens"]), ("sid-fin", 1, 0))
        for m in self._alerts():
            self.assertEqual(m["mentions"], ["coordinator"]); self.assertNotIn(w_tok, m["body"])
        # H3/H4: symlinked turn log rejected (0600 enforced on valid log) & corrupt/string allow_write_json isolated
        self.assertEqual((self.swarm_dir / "logs" / "w-neg" / "turn-1.jsonl").stat().st_mode & 0o777, 0o600)
        victim = self.root / "victim.txt"; victim.write_text("safe", encoding="utf-8")
        s_dir = self.swarm_dir / "logs" / "w-sym"; s_dir.mkdir(parents=True, mode=0o700)
        (s_dir / "turn-1.jsonl").symlink_to(victim)
        self.store.add_worker("w-sym", "t"); self.store.add_worker("w-badjson", "t")
        with self.store._write_tx() as conn:
            conn.execute("UPDATE workers SET allow_write_json = '\"not-a-list\"' WHERE name = 'w-badjson'")
            conn.execute("UPDATE workers SET state = 'killed' WHERE name IN ('w-rl0', 'w-rlerr')")
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.02, tick_sec=0.01, adapter_factory=fac)
        self.assertEqual((victim.read_text(encoding="utf-8"), self.store.get_worker("w-sym")["state"]), ("safe", "stopped"))  # type: ignore[index]
        self.assertIn("allow_write_json", self.store.get_worker("w-badjson")["last_error"])  # type: ignore[index]

    def test_auto_review_capture_turn_exit_and_inherit_exclusion(self) -> None:
        _git(self.root, "init", "-b", "main")
        (self.root / "base.txt").write_text("v1\n", encoding="utf-8")
        _git(self.root, "add", "base.txt")
        _git(self.root, "commit", "-m", "init")
        base_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(self.root), capture_output=True, text=True, check=True).stdout.strip()

        self.store.init_swarm("default", str(self.root), max_concurrent=2, max_turns=10)
        wm = WorkspaceManager()
        wt, branch, owned = wm.create_v2(self.root, self.swarm_dir, "bld-share", "share", swarm_id="default")
        self.store.add_worker(
            "bld-share", "edit base", workspace_mode="share", workspace_path=str(wt),
            branch_name=branch, branch_owned=int(owned),
        )
        self.store.add_worker("inh-read", "read only", workspace_mode="inherit", workspace_path=str(self.root))

        fac = self._stream_stub(
            "import subprocess\n"
            "if agent == 'bld-share':\n"
            "    wt = os.getcwd()\n"
            "    open(os.path.join(wt, 'base.txt'), 'w').write('v2\\n')\n"
            "    subprocess.run(['git', '-c', 'user.name=T', '-c', 'user.email=t@e.c', '-c', 'commit.gpgsign=false', 'commit', '-am', 'feat'], cwd=wt, check=True, stdout=subprocess.DEVNULL)\n"
            "emit({'type':'system','subtype':'init','session_id':f's-{agent}'})\n"
            "emit({'type':'result','result':'done'})\n"
        )
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.05, tick_sec=0.01, adapter_factory=fac)

        w_share = self.store.get_worker("bld-share")
        assert w_share is not None
        self.assertEqual(w_share["base_sha"], base_sha)
        snaps = self.store.list_review_snapshots("bld-share")
        self.assertEqual(len(snaps), 1)
        self.assertEqual(snaps[0]["turn_no"], 1)
        self.assertEqual(snaps[0]["commit_count"], 1)
        diff_path = self.swarm_dir / snaps[0]["diff_relpath"]
        self.assertTrue(diff_path.is_file())
        self.assertEqual(stat.S_IMODE(diff_path.stat().st_mode), 0o600)
        self.assertIn("v2", diff_path.read_text(encoding="utf-8"))
        self.assertEqual(self.store.list_review_snapshots("inh-read"), [])

    def test_auto_review_capture_post_reap_pre_remove_kill_and_resilience(self) -> None:
        _git(self.root, "init", "-b", "main")
        (self.root / "f.txt").write_text("0\n", encoding="utf-8")
        _git(self.root, "add", "f.txt")
        _git(self.root, "commit", "-m", "init")
        base_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(self.root), capture_output=True, text=True, check=True).stdout.strip()

        self.store.init_swarm("default", str(self.root), max_concurrent=2, max_turns=10)
        wm = WorkspaceManager()
        wt1, br1, own1 = wm.create_v2(self.root, self.swarm_dir, "w-kill1", "share", swarm_id="default")
        self.store.add_worker(
            "w-kill1", "task", workspace_mode="share", workspace_path=str(wt1),
            branch_name=br1, branch_owned=int(own1), base_sha=base_sha,
        )
        # Simulate turn 1 already captured, then worker edits again before kill
        (wt1 / "f.txt").write_text("1\n", encoding="utf-8")
        _git(wt1, "commit", "-am", "c1")
        self.store.record_review_snapshot("w-kill1", 1, base_sha=base_sha, head_sha=base_sha, branch_name=br1)
        with self.store._write_tx() as conn:
            conn.execute("UPDATE workers SET turn_count = 1 WHERE name = 'w-kill1'")
        (wt1 / "f.txt").write_text("2\n", encoding="utf-8")
        _git(wt1, "commit", "-am", "c2")
        self.store.mark_killing("w-kill1")

        # Worker killed at turn_count=0 with no prior snapshot -> turn_no=0
        wt0, br0, own0 = wm.create_v2(self.root, self.swarm_dir, "w-kill0", "share", swarm_id="default")
        self.store.add_worker(
            "w-kill0", "task0", workspace_mode="share", workspace_path=str(wt0),
            branch_name=br0, branch_owned=int(own0), base_sha=base_sha,
        )
        (wt0 / "f.txt").write_text("zero\n", encoding="utf-8")
        _git(wt0, "commit", "-am", "c0")
        self.store.mark_killing("w-kill0")

        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.05, tick_sec=0.01, workspace_manager=wm)

        self.assertEqual(self.store.get_worker("w-kill1")["state"], "killed")  # type: ignore[index]
        self.assertFalse(wt1.exists())
        snaps1 = self.store.list_review_snapshots("w-kill1")
        self.assertEqual([s["turn_no"] for s in snaps1], [1, 2])
        self.assertIn("+2", (self.swarm_dir / snaps1[1]["diff_relpath"]).read_text(encoding="utf-8"))

        self.assertEqual(self.store.get_worker("w-kill0")["state"], "killed")  # type: ignore[index]
        snaps0 = self.store.list_review_snapshots("w-kill0")
        self.assertEqual([s["turn_no"] for s in snaps0], [0])

        # Non-blocking resilience: capture failure never blocks _finish_turn or kill cleanup
        wt_err, br_err, own_err = wm.create_v2(self.root, self.swarm_dir, "w-giterr", "share", swarm_id="default")
        self.store.add_worker(
            "w-giterr", "err", workspace_mode="share", workspace_path=str(wt_err),
            branch_name=br_err, branch_owned=int(own_err), base_sha=base_sha,
        )
        self.store.mark_killing("w-giterr")
        with mock.patch("hivectl.supervisor.capture_worker_review", side_effect=RuntimeError("boom")):
            run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.05, tick_sec=0.01, workspace_manager=wm)
        self.assertEqual(self.store.get_worker("w-giterr")["state"], "killed")  # type: ignore[index]
        self.assertFalse(wt_err.exists())

    def test_auto_review_capture_on_max_turns_clean_exit(self) -> None:
        _git(self.root, "init", "-b", "main")
        (self.root / "m.txt").write_text("0\n", encoding="utf-8")
        _git(self.root, "add", "m.txt")
        _git(self.root, "commit", "-m", "init")

        self.store.init_swarm("default", str(self.root), max_concurrent=1, max_turns=1)
        wm = WorkspaceManager()
        wt, branch, owned = wm.create_v2(self.root, self.swarm_dir, "w-max1", "share", swarm_id="default")
        self.store.add_worker(
            "w-max1", "single turn", workspace_mode="share", workspace_path=str(wt),
            branch_name=branch, branch_owned=int(owned),
        )
        fac = self._stream_stub(
            "import subprocess\n"
            "wt = os.getcwd()\n"
            "open(os.path.join(wt, 'm.txt'), 'w').write('max1\\n')\n"
            "subprocess.run(['git', '-c', 'user.name=T', '-c', 'user.email=t@e.c', '-c', 'commit.gpgsign=false', 'commit', '-am', 'm1'], cwd=wt, check=True, stdout=subprocess.DEVNULL)\n"
            "emit({'type':'system','subtype':'init','session_id':'s-max1'})\n"
            "emit({'type':'result','result':'done'})\n"
        )
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.05, tick_sec=0.01, adapter_factory=fac)
        self.assertEqual(self.store.get_worker("w-max1")["state"], "stopped")  # type: ignore[index]
        snaps = self.store.list_review_snapshots("w-max1")
        self.assertEqual(len(snaps), 1)
        self.assertEqual(snaps[0]["turn_no"], 1)
        self.assertIn("max1", (self.swarm_dir / snaps[0]["diff_relpath"]).read_text(encoding="utf-8"))

    def test_resumed_cumulative_total_cost_usd_records_incremental_deltas(self) -> None:
        self.store.init_swarm("default", str(self.root), max_concurrent=2, max_turns=10)
        self.store.add_worker("w-cum", "turn 1")
        self.store.add_worker("w-per", "turn 1")
        cnt_dir = self.root / "cost_cnt"
        cnt_dir.mkdir()
        fac = self._stream_stub(
            f"cfile = Path({str(cnt_dir)!r}) / f'{{agent}}.n'\n"
            f"n = int(cfile.read_text()) + 1 if cfile.exists() else 1\n"
            f"cfile.write_text(str(n))\n"
            f"emit({{'type':'system','subtype':'init','session_id':f'sid-{{agent}}'}})\n"
            f"if agent == 'w-cum':\n"
            f"    totals = [1.25, 2.50, 4.25]\n"
            f"    emit({{'type':'result','result':'ok','usage':{{'input_tokens':10,'output_tokens':5}},'total_cost_usd':totals[n-1],'duration_ms':100}})\n"
            f"else:\n"
            f"    per = [1.00, 0.50]\n"
            f"    emit({{'type':'result','result':'ok','usage':{{'input_tokens':10,'output_tokens':5}},'cost_usd':per[n-1],'duration_ms':100}})\n"
        )
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.03, tick_sec=0.01, adapter_factory=fac)
        self.store.post_message("coordinator", "@w-cum @w-per turn 2")
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.03, tick_sec=0.01, adapter_factory=fac)
        self.store.post_message("coordinator", "@w-cum turn 3")
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.03, tick_sec=0.01, adapter_factory=fac)

        insp_cum = self.store.inspect_worker("w-cum")
        self.assertEqual([round(t["cost_usd"], 4) for t in insp_cum["turn_usage"]], [1.25, 1.25, 1.75])
        self.assertAlmostEqual(insp_cum["usage_totals"]["cost_usd"], 4.25, places=6)

        insp_per = self.store.inspect_worker("w-per")
        self.assertEqual([round(t["cost_usd"], 4) for t in insp_per["turn_usage"]], [1.00, 0.50])
        self.assertAlmostEqual(insp_per["usage_totals"]["cost_usd"], 1.50, places=6)

    def test_supervisor_log_0600_rotation_redaction_and_symlink_refusal(self) -> None:
        self.store.init_swarm("default", str(self.root))
        w = self.store.add_worker("w-tok", "task")
        tok = w["worker_token"]

        class FailAdapter(ClaudeAdapter):
            def start_turn(self, req: TurnRequest) -> subprocess.Popen:
                raise OSError(f"boom secret={tok}")

        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.02, tick_sec=0.01, adapter_factory=lambda r: FailAdapter())
        log_path = self.swarm_dir / "supervisor.log"
        self.assertTrue(log_path.is_file())
        self.assertEqual(stat.S_IMODE(log_path.stat().st_mode), 0o600)
        log_txt = log_path.read_text(encoding="utf-8")
        self.assertIn("supervisor started", log_txt)
        self.assertIn("[REDACTED]", log_txt)
        self.assertNotIn(tok, log_txt)

        # Rotation preserves 0600 on backups
        rot_log = self.root / "rot.log"
        h = _SecureRotatingFileHandler(str(rot_log), maxBytes=64, backupCount=2, encoding="utf-8")
        try:
            for i in range(6):
                h.emit(sup_logger.makeRecord("t", 20, "", 0, f"line-{i}-" + "x" * 40, (), None))
        finally:
            h.close()
        self.assertEqual(stat.S_IMODE(rot_log.stat().st_mode), 0o600)
        self.assertTrue((self.root / "rot.log.1").is_file())
        self.assertEqual(stat.S_IMODE((self.root / "rot.log.1").stat().st_mode), 0o600)

        # Symlinked supervisor.log refused in both ensure_supervisor and run_supervisor_loop
        victim = self.root / "victim.log"
        victim.write_text("safe", encoding="utf-8")
        log_path.unlink()
        log_path.symlink_to(victim)
        with self.assertRaises(PermissionError):
            ensure_supervisor(self.swarm_dir, idle_timeout_sec=0.02, tick_sec=0.01)
        with self.assertRaises(OSError):
            run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.02, tick_sec=0.01)
        self.assertEqual(victim.read_text(encoding="utf-8"), "safe")

    def test_cuj5_edge5_kill_force_reaper_inherit_protection_and_reap_killing_once(self) -> None:
        _git(self.root, "init", "-b", "main")
        (self.root / "a.txt").write_text("v1\n", encoding="utf-8")
        _git(self.root, "add", "a.txt")
        _git(self.root, "commit", "-m", "init")
        self.store.init_swarm("default", str(self.root), max_concurrent=4)
        wm = WorkspaceManager()

        wt_dirty, br_dirty, own_dirty = wm.create_v2(self.root, self.swarm_dir, "w-force", "share", swarm_id="default")
        (wt_dirty / "untracked.txt").write_text("dirty\n", encoding="utf-8")
        self.store.add_worker(
            "w-force", "dirty share", workspace_mode="share", workspace_path=str(wt_dirty),
            branch_name=br_dirty, branch_owned=int(own_dirty),
        )
        self.store.add_worker("w-inh", "inherit worker", workspace_mode="inherit", workspace_path=str(self.root))
        self.store.mark_killing("w-force", force=True)
        self.store.mark_killing("w-inh", force=True)

        remove_calls: list[tuple[str, bool]] = []
        orig_remove = wm.remove

        def spy_remove(*a: object, **kw: object) -> None:
            remove_calls.append((str(a[3]), bool(kw.get("force"))))
            orig_remove(*a, **kw)  # type: ignore[arg-type]

        with mock.patch.object(wm, "remove", side_effect=spy_remove):
            run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.02, tick_sec=0.01, workspace_manager=wm)

        self.assertFalse(wt_dirty.exists())
        self.assertEqual(self.store.get_worker("w-force")["state"], "killed")  # type: ignore[index]
        self.assertEqual(self.store.get_worker("w-inh")["state"], "killed")  # type: ignore[index]
        self.assertEqual(remove_calls, [("share", True)])

        # EDGE-5: dead PID in killing reaped once under supervisor.lock; skipped when lock held
        dead_p = subprocess.Popen([sys.executable, "-c", "pass"])
        dead_p.wait(timeout=5.0)
        wt_dead, br_dead, own_dead = wm.create_v2(self.root, self.swarm_dir, "w-dead", "share", swarm_id="default")
        self.store.add_worker(
            "w-dead", "dead pid", workspace_mode="share", workspace_path=str(wt_dead),
            branch_name=br_dead, branch_owned=int(own_dead),
        )
        with self.store._write_tx() as conn:
            conn.execute("UPDATE workers SET state = 'killing', pid = ?, kill_force = 1 WHERE name = 'w-dead'", (dead_p.pid,))
        with open(self.swarm_dir / "supervisor.lock", "a+", encoding="utf-8") as lf:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(reap_killing_once(self.swarm_dir, self.store, wm), [])
            self.assertEqual(self.store.get_worker("w-dead")["state"], "killing")  # type: ignore[index]
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
        self.assertEqual(reap_killing_once(self.swarm_dir, self.store, wm), ["w-dead"])
        self.assertEqual(self.store.get_worker("w-dead")["state"], "killed")  # type: ignore[index]
        self.assertFalse(wt_dead.exists())
        self.assertEqual(reap_killing_once(self.swarm_dir, self.store, wm), [])

    def test_edge6_role_max_turns_and_orphan_crash_loop_cap(self) -> None:
        self.store.init_swarm("default", str(self.root), max_concurrent=2, max_turns=2)
        self.store.add_worker("mgr", "manage epic", role="manager", max_turns=100)
        with self.store._write_tx() as conn:
            conn.execute("UPDATE workers SET turn_count = 25 WHERE name = 'mgr'")
        self.assertTrue(_has_pending_work(self.store))
        fac = self._stream_stub("emit({'type':'system','subtype':'init','session_id':'s-mgr'})\nemit({'type':'result','result':'ok'})\n")
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.02, tick_sec=0.01, adapter_factory=fac)
        mgr = self.store.get_worker("mgr")
        assert mgr is not None
        self.assertEqual((mgr["state"], mgr["turn_count"]), ("waiting", 26))

        dead_p = subprocess.Popen([sys.executable, "-c", "pass"])
        dead_p.wait(timeout=5.0)
        # Crash 1: unread msg survives orphan recovery and wakes mgr
        m1 = self.store.post_message("coordinator", "@mgr unread #1")
        with self.store._write_tx() as conn:
            conn.execute("UPDATE workers SET state = 'working', pid = ?, consecutive_crashes = 0 WHERE name = 'mgr'", (dead_p.pid,))
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.02, tick_sec=0.01, adapter_factory=fac)
        mgr1 = self.store.get_worker("mgr")
        assert mgr1 is not None
        self.assertEqual((mgr1["state"], mgr1["consecutive_crashes"]), ("waiting", 0))
        self.assertGreaterEqual(mgr1["last_seen_seq"], m1["seq"])
        self.assertEqual(mgr1["turn_count"], 28)  # +1 crash mark_stopped, +1 woken clean turn

        # Crash 2 (consecutive_crashes=1 -> 2): advances last_seen_seq to head_seq + posts [crash-loop]
        m2 = self.store.post_message("coordinator", "@mgr unread #2")
        with self.store._write_tx() as conn:
            conn.execute("UPDATE workers SET state = 'working', pid = ?, consecutive_crashes = 1 WHERE name = 'mgr'", (dead_p.pid,))
        run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.02, tick_sec=0.01, adapter_factory=fac)
        mgr2 = self.store.get_worker("mgr")
        assert mgr2 is not None
        self.assertEqual((mgr2["state"], mgr2["consecutive_crashes"]), ("stopped", 2))
        self.assertGreaterEqual(mgr2["last_seen_seq"], m2["seq"])
        cl = [m for m in self._alerts() if m["body"].startswith("[crash-loop]")]
        self.assertEqual(len(cl), 1)
        self.assertIn("halted after 2 consecutive crashes", cl[0]["body"])
        self.assertEqual(cl[0]["mentions"], ["coordinator"])

    def test_cuj7_host_locked_claim_cross_swarm_cap_and_deferral(self) -> None:
        cache_dir = self.root / "cache"
        prof = CapacityProfile(8, 8.0, 20.0, 1, 2, 2, 12)
        other_db = self.root / "repo_b" / ".hive" / "other" / "board.db"
        with SwarmStore(other_db) as s_other:
            s_other.init_swarm("other", str(self.root / "repo_b"), max_concurrent=4)
            s_other.add_worker("ext", "busy elsewhere")
            with s_other._write_tx() as conn:
                conn.execute("UPDATE workers SET state = 'working' WHERE name = 'ext'")
        register_swarm_db(other_db, cache_dir=cache_dir)

        self.store.init_swarm("default", str(self.root), max_concurrent=4)
        self.store.add_worker("w1", "task 1")
        self.store.add_worker("w2", "task 2")
        gate = self.root / "go"
        started = self.root / "started"
        fac = self._stream_stub(
            f"Path({str(started)!r}).write_text(agent)\n"
            f"while not Path({str(gate)!r}).exists(): time.sleep(0.01)\n"
            f"emit({{'type':'result','result':'ok'}})\n"
        )
        seen_states: dict[str, str] = {}

        def watcher() -> None:
            s2 = SwarmStore(self.db_path)
            try:
                end = time.monotonic() + 5.0
                while not started.exists() and time.monotonic() < end:
                    time.sleep(0.01)
                time.sleep(0.05)
                for n in ("w1", "w2"):
                    seen_states[n] = str((s2.get_worker(n) or {}).get("state"))
                with SwarmStore(other_db) as so:
                    with so._write_tx() as conn:
                        conn.execute("UPDATE workers SET state = 'waiting' WHERE name = 'ext'")
                gate.write_text("1")
            finally:
                s2.close()

        t = threading.Thread(target=watcher)
        t.start()
        run_supervisor_loop(
            self.swarm_dir, idle_timeout_sec=0.05, tick_sec=0.01,
            adapter_factory=fac, capacity_profile=prof, cache_dir=cache_dir,
        )
        t.join(timeout=5.0)
        self.assertEqual(sorted(seen_states.values()), ["waiting", "working"])
        self.assertEqual(self.store.get_worker("w1")["turn_count"], 1)  # type: ignore[index]
        self.assertEqual(self.store.get_worker("w2")["turn_count"], 1)  # type: ignore[index]

    def test_cuj6_semantic_stall_warning_throttle_fallback_and_watch_badge(self) -> None:
        # Semantic classifier: raw noise=False; init/text/tool_use/tool_result/result + raw user tool_result=True
        self.assertFalse(_is_semantic_event(StreamEvent("raw", {"type": "ping"})))
        self.assertTrue(_is_semantic_event(StreamEvent("tool_result", {})))
        self.assertTrue(_is_semantic_event(StreamEvent("raw", {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}})))

        # Stream worker emitting only raw noise hits 50% [stall-warning] once then 100% stall kill
        self.store.init_swarm("default", str(self.root))
        self.store.add_worker("w-noise", "noisy hang", stall_timeout_sec=4.0)
        pidf, now = self.root / "noise.pid", [10.0]
        fac = self._stream_stub(
            f"Path({str(pidf)!r}).write_text(str(os.getpid()))\n"
            f"for _ in range(200):\n    emit({{'type':'ping'}})\n    time.sleep(0.01)\n"
        )

        def sleep_tick(_: float) -> None:
            now[0] += 1.0 if pidf.exists() else 0.0
            time.sleep(0.02)

        run_supervisor_loop(
            self.swarm_dir, idle_timeout_sec=0.5, tick_sec=0.01, kill_grace_sec=1.0,
            adapter_factory=fac, clock=lambda: now[0], sleep=sleep_tick,
        )
        alerts = self._alerts()
        warns = [a for a in alerts if a["body"].startswith("[stall-warning]")]
        cbs = [a for a in alerts if a["body"].startswith("[circuit-breaker]") and "stalled" in a["body"]]
        self.assertEqual((len(warns), len(cbs)), (1, 1))
        self.assertEqual(warns[0]["mentions"], ["coordinator"])
        w_noise = self.store.get_worker("w-noise")
        assert w_noise is not None
        self.assertTrue(bool(w_noise["last_event_at"]))  # initialized at turn launch, never bumped by raw noise

        # Throttled last_event_at (~5s): 1 launch init + 1 semantic write across 3 rapid semantic events
        self.store.add_worker("w-sem", "semantic worker", stall_timeout_sec=60.0)
        fac_sem = self._stream_stub(
            "emit({'type':'system','subtype':'init','session_id':'s-sem'})\n"
            "emit({'type':'assistant','message':{'content':[{'type':'text','text':'hi'}]}})\n"
            "emit({'type':'result','result':'ok'})\n"
        )
        orig_update = SwarmStore.update_worker_session
        ev_writes: list[str] = []

        def spy_update(st_self: SwarmStore, name: str, *a: object, **kw: object) -> dict:
            if name == "w-sem" and kw.get("last_event_at"):
                ev_writes.append(str(kw["last_event_at"]))
            return orig_update(st_self, name, *a, **kw)  # type: ignore[arg-type]

        with mock.patch.object(SwarmStore, "update_worker_session", autospec=True, side_effect=spy_update):
            run_supervisor_loop(self.swarm_dir, idle_timeout_sec=0.02, tick_sec=0.01, adapter_factory=fac_sem)
        self.assertEqual(len(ev_writes), 2)
        self.assertTrue(bool(self.store.get_worker("w-sem")["last_event_at"]))  # type: ignore[index]

        # watch.py displays idle=<N>s and [STALLING] badge at >=50% stall_timeout_sec,
        # and ignores stale last_event_at older than turn_started_at (turn N+1 regression)
        base_now = datetime(2026, 12, 4, 12, 2, 0, tzinfo=timezone.utc)
        snap = {
            "meta": {"swarm_id": "default", "title": "demo", "rate_limited_at": ""},
            "head_seq": 1,
            "workers": [
                {"name": "w-ok", "state": "working", "runner": "claude", "model": "sonnet", "turn_count": 1,
                 "last_activity_at": "2026-12-04T12:01:50Z", "last_event_at": "2026-12-04T12:01:50Z",
                 "turn_started_at": "2026-12-04T12:00:00Z", "stall_timeout_sec": 180.0, "last_error": ""},
                {"name": "w-st", "state": "working", "runner": "claude", "model": "sonnet", "turn_count": 1,
                 "last_activity_at": "2026-12-04T12:01:55Z", "last_event_at": "2026-12-04T12:00:20Z",
                 "turn_started_at": "2026-12-04T12:00:00Z", "stall_timeout_sec": 180.0, "last_error": ""},
                {"name": "w-next", "state": "working", "runner": "claude", "model": "sonnet", "turn_count": 2,
                 "last_activity_at": "2026-12-04T12:01:50Z", "last_event_at": "2026-12-04T11:55:00Z",
                 "turn_started_at": "2026-12-04T12:01:50Z", "stall_timeout_sec": 180.0, "last_error": ""},
            ],
            "usage_totals": {}, "log_tails": {}, "messages": [],
        }
        rendered = _format_human_watch(snap, now=base_now)
        self.assertIn("w-ok: working (claude/sonnet) turns=1 last_activity=2026-12-04T12:01:50Z idle=10s", rendered)
        self.assertNotIn("w-ok: working (claude/sonnet) turns=1 last_activity=2026-12-04T12:01:50Z idle=10s [STALLING]", rendered)
        self.assertIn("w-st: working (claude/sonnet) turns=1 last_activity=2026-12-04T12:01:55Z idle=100s [STALLING]", rendered)
        self.assertIn("w-next: working (claude/sonnet) turns=2 last_activity=2026-12-04T12:01:50Z idle=10s", rendered)
        self.assertNotIn("w-next: working (claude/sonnet) turns=2 last_activity=2026-12-04T12:01:50Z idle=10s [STALLING]", rendered)


if __name__ == "__main__":
    unittest.main()
