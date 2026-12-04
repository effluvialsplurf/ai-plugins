from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import fcntl
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hivectl import SwarmStore, WorkspaceManager
from hivectl.cli import (
    CLAUDE_MODELS,
    CLAUDE_MODELS_ALL,
    build_parser,
    main,
    resolve_repo_root,
    resolve_swarm_dir,
)


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )


class TestCli(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = (Path(self.tmp.name) / "repo").resolve()
        self.repo.mkdir()
        _git(self.repo, "init")
        (self.repo / "README.md").write_text("# test repo\n", encoding="utf-8")
        _git(self.repo, "add", "README.md")
        _git(self.repo, "commit", "-m", "initial commit")
        self.swarm_dir = self.repo / ".hive" / "default"
        self.db_path = self.swarm_dir / "board.db"
        self.home = (Path(self.tmp.name) / "home").resolve()
        self.home.mkdir()
        self.fakebin = (Path(self.tmp.name) / "fakebin").resolve()
        self.fakebin.mkdir()
        stub_claude = self.fakebin / "claude"
        stub_claude.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        stub_claude.chmod(0o755)
        self._saved_env = dict(os.environ)
        os.environ["HOME"] = str(self.home)
        os.environ["PATH"] = f"{self.fakebin}{os.pathsep}{os.environ.get('PATH', '')}"
        for k in (
            "HIVE_SWARM", "HIVE_WORKER_TOKEN", "HIVE_ROLE", "HIVE_AGENT", "HIVE_HOST", "HIVE_CACHE_DIR", "XDG_CACHE_HOME",
            "SWARMCTL_SWARM", "SWARMCTL_WORKER_TOKEN", "SWARMCTL_ROLE", "SWARMCTL_AGENT", "SWARMCTL_HOST",
        ):
            os.environ.pop(k, None)

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._saved_env)
        self.tmp.cleanup()

    def _run_cli(
        self,
        argv: list[str],
        *,
        env: dict[str, str] | None = None,
        cwd: Path | None = None,
    ) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        old_cwd = Path.cwd()
        old_env = dict(os.environ)
        try:
            if env is not None:
                os.environ.update(env)
            if cwd is not None:
                os.chdir(cwd)
            with redirect_stdout(out), redirect_stderr(err):
                code = main(argv)
        finally:
            os.chdir(old_cwd)
            os.environ.clear()
            os.environ.update(old_env)
        return code, out.getvalue(), err.getvalue()

    def test_init_title_models_and_json_placement(self) -> None:
        parser = build_parser()
        self.assertIsNotNone(parser)

        # models works without initialized swarm or repo
        code, out, err = self._run_cli(["models", "--json"], cwd=Path(self.tmp.name))
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["default_runner"], "claude")
        self.assertEqual(tuple(data["claude_models"]), CLAUDE_MODELS)
        self.assertEqual(data["runners"]["claude"]["guardrails"], ["readonly", "edit", "unsafe"])
        self.assertEqual(data["runners"]["gemini"]["guardrails"], ["unsafe"])

        code, out, err = self._run_cli(["--json", "models", "--all"], cwd=Path(self.tmp.name))
        self.assertEqual(code, 0, err)
        data_all = json.loads(out)
        self.assertEqual(tuple(data_all["claude_models"]), CLAUDE_MODELS_ALL)

        # init with --json after subcommand
        code, out, err = self._run_cli(
            ["--repo", str(self.repo), "init", "--title", "Initial Swarm", "--model", "sonnet", "--json"]
        )
        self.assertEqual(code, 0, err)
        meta = json.loads(out)
        self.assertEqual(meta["swarm_id"], "default")
        self.assertEqual(meta["title"], "Initial Swarm")
        self.assertEqual(meta["default_model"], "sonnet")

        # title update with --json before subcommand
        code, out, err = self._run_cli(["--repo", str(self.repo), "--json", "title", "Updated Title"])
        self.assertEqual(code, 0, err)
        meta2 = json.loads(out)
        self.assertEqual(meta2["title"], "Updated Title")

        # status with --json before and after subcommand
        code1, out1, _ = self._run_cli(["--repo", str(self.repo), "--json", "status"])
        code2, out2, _ = self._run_cli(["--repo", str(self.repo), "status", "--json"])
        self.assertEqual(code1, 0)
        self.assertEqual(code2, 0)
        self.assertEqual(json.loads(out1), json.loads(out2))

    def test_edge1_fail_closed_on_invalid_swarm_uninitialized_db_and_invalid_worker_name(self) -> None:
        # Invalid --swarm ../evil must fail before touching filesystem
        code, out, err = self._run_cli(["--repo", str(self.repo), "--swarm", "../evil", "status"])
        self.assertEqual(code, 1)
        self.assertIn("swarm", err.lower())
        self.assertFalse((self.repo / ".hive").exists())

        with self.assertRaises(ValueError):
            resolve_swarm_dir(self.repo, "../evil")

        # Uninitialized swarm must not create .hive or board.db
        code, out, err = self._run_cli(["--repo", str(self.repo), "--swarm", "typo", "read"])
        self.assertEqual(code, 1)
        self.assertTrue(len(err.strip()) > 0)
        self.assertFalse((self.repo / ".hive" / "typo" / "board.db").exists())

        code, out, err = self._run_cli(["--repo", str(self.repo), "status"])
        self.assertEqual(code, 1)
        self.assertFalse(self.db_path.exists())

        # Invalid init --max-concurrent 0 must fail BEFORE creating board.db
        code, out, err = self._run_cli(["--repo", str(self.repo), "init", "--max-concurrent", "0"])
        self.assertEqual(code, 1)
        self.assertIn("max_concurrent", err)
        self.assertFalse(self.db_path.exists())

        # Init now, then try invalid worker name UPPER
        self._run_cli(["--repo", str(self.repo), "init"])
        code, out, err = self._run_cli(
            ["--repo", str(self.repo), "add", "UPPER", "--brief", "do work", "--no-wake"]
        )
        self.assertEqual(code, 1)
        self.assertIn("worker", err.lower())

        # Missing --repo directory fails closed
        code, out, err = self._run_cli(["--repo", str(self.repo / "nonexistent"), "models"])
        self.assertEqual(code, 1)

    def test_add_strips_token_prevalidates_guardrails_and_rolls_back_worktree_on_db_error(self) -> None:
        self._run_cli(["--repo", str(self.repo), "init"])

        # Add inherit worker (JSON & human output must never leak worker_token)
        code, out, err = self._run_cli(
            ["--repo", str(self.repo), "add", "w1", "--brief", "check repo", "--no-wake", "--json"]
        )
        self.assertEqual(code, 0, err)
        w1 = json.loads(out)
        self.assertEqual(w1["name"], "w1")
        self.assertEqual(w1["permission_mode"], "readonly")
        self.assertEqual(w1["brief_seq"], 1)
        self.assertNotIn("worker_token", w1)
        self.assertNotIn("worker_token", out)

        with SwarmStore(self.db_path) as store:
            raw_w1 = store.get_worker("w1")
            assert raw_w1 is not None
            token_val = raw_w1["worker_token"]
        self.assertNotIn(token_val, out)

        code_h, out_h, err_h = self._run_cli(
            ["--repo", str(self.repo), "add", "w2", "--brief", "human add", "--no-wake"]
        )
        self.assertEqual(code_h, 0, err_h)
        with SwarmStore(self.db_path) as store:
            raw_w2 = store.get_worker("w2")
            assert raw_w2 is not None
            self.assertNotIn(raw_w2["worker_token"], out_h)

        # Invalid runner or leading-dash model rejected before creating share worktree
        code, _, err = self._run_cli(
            [
                "--repo",
                str(self.repo),
                "add",
                "w3",
                "--brief",
                "x",
                "--runner",
                "invalid_runner",
                "--workspace",
                "share",
                "--no-wake",
            ]
        )
        self.assertEqual(code, 1)
        self.assertFalse((self.swarm_dir / "worktrees" / "w3").exists())

        code, _, err = self._run_cli(
            [
                "--repo",
                str(self.repo),
                "add",
                "w3",
                "--brief",
                "x",
                "--model=-malicious",
                "--workspace",
                "share",
                "--no-wake",
            ]
        )
        self.assertEqual(code, 1)
        self.assertFalse((self.swarm_dir / "worktrees" / "w3").exists())

        # Unsupported runner guardrail (gemini without --unsafe) rejected before creating share worktree
        code, _, err = self._run_cli(
            [
                "--repo",
                str(self.repo),
                "add",
                "w3",
                "--brief",
                "x",
                "--runner",
                "gemini",
                "--workspace",
                "share",
                "--no-wake",
            ]
        )
        self.assertEqual(code, 1)
        self.assertFalse((self.swarm_dir / "worktrees" / "w3").exists())

        # Rollback share worktree if store.add_worker fails (e.g. invalid --fork member)
        code, _, err = self._run_cli(
            [
                "--repo",
                str(self.repo),
                "add",
                "w3",
                "--brief",
                "x",
                "--workspace",
                "share",
                "--fork",
                "nonexistent_member",
                "--no-wake",
            ]
        )
        self.assertEqual(code, 1)
        self.assertFalse((self.swarm_dir / "worktrees" / "w3").exists())
        branch_res = subprocess.run(
            ["git", "show-ref", "--verify", "--quiet", "refs/heads/hive/default/w3"],
            cwd=str(self.repo),
        )
        self.assertNotEqual(branch_res.returncode, 0)

        # Duplicate add of an existing share worker must fail BEFORE touching or deleting its worktree
        code, _, err = self._run_cli(
            ["--repo", str(self.repo), "add", "wdup", "--brief", "first", "--workspace", "share", "--no-wake"]
        )
        self.assertEqual(code, 0, err)
        wt_dup = self.swarm_dir / "worktrees" / "wdup"
        (wt_dup / "preserve.txt").write_text("keep me\n", encoding="utf-8")
        code, _, err = self._run_cli(
            ["--repo", str(self.repo), "add", "wdup", "--brief", "second", "--workspace", "share", "--no-wake"]
        )
        self.assertEqual(code, 1)
        self.assertIn("already exists", err)
        self.assertTrue((wt_dup / "preserve.txt").is_file())

        # Killed worker with preserved dirty worktree + failing re-add preserves the dirty worktree
        with SwarmStore(self.db_path) as store:
            store.mark_killed("wdup")
        code, _, err = self._run_cli(
            ["--repo", str(self.repo), "add", "wdup", "--brief", "readd", "--workspace", "share", "--no-wake"]
        )
        self.assertEqual(code, 1)
        self.assertTrue((wt_dup / "preserve.txt").is_file())

    def test_status_and_read_filters_and_seqs_validation(self) -> None:
        self._run_cli(["--repo", str(self.repo), "init"])
        self._run_cli(["--repo", str(self.repo), "add", "w1", "--brief", "b1", "--no-wake"])
        self._run_cli(["--repo", str(self.repo), "post", "m2", "--no-wake"])
        self._run_cli(["--repo", str(self.repo), "post", "m3", "--no-wake"])

        # read --since 1 --limit 1
        code, out, err = self._run_cli(
            ["--repo", str(self.repo), "read", "--since", "1", "--limit", "1", "--json"]
        )
        self.assertEqual(code, 0, err)
        res = json.loads(out)
        self.assertEqual([m["seq"] for m in res["messages"]], [2])
        self.assertEqual(res["head_seq"], 3)

        # read --seqs 1,3 overrides --since and --limit
        code, out, err = self._run_cli(
            [
                "--repo",
                str(self.repo),
                "read",
                "--since",
                "2",
                "--limit",
                "1",
                "--seqs",
                "1,3",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        res_seqs = json.loads(out)
        self.assertEqual([m["seq"] for m in res_seqs["messages"]], [1, 3])

        # invalid --seqs 1,abc exits 1
        code, _, err = self._run_cli(["--repo", str(self.repo), "read", "--seqs", "1,abc"])
        self.assertEqual(code, 1)

        code, _, err = self._run_cli(["--repo", str(self.repo), "read", "--seqs", "1,"])
        self.assertEqual(code, 1)

        # read --status matches status without worker_token
        code_s, out_s, _ = self._run_cli(["--repo", str(self.repo), "status", "--json"])
        code_r, out_r, _ = self._run_cli(["--repo", str(self.repo), "read", "--status", "--json"])
        self.assertEqual(code_s, 0)
        self.assertEqual(code_r, 0)
        self.assertEqual(json.loads(out_s), json.loads(out_r))
        for w in json.loads(out_s)["workers"]:
            self.assertNotIn("worker_token", w)

    def test_edge5_model_switch_states_and_validation(self) -> None:
        self._run_cli(["--repo", str(self.repo), "init"])
        self._run_cli(["--repo", str(self.repo), "add", "w1", "--brief", "b1", "--no-wake"])

        # Valid switch on waiting worker
        code, out, err = self._run_cli(["--repo", str(self.repo), "model", "w1", "sonnet", "--json"])
        self.assertEqual(code, 0, err)
        w1 = json.loads(out)
        self.assertEqual(w1["model"], "sonnet")
        self.assertNotIn("worker_token", w1)

        # Leading-dash model rejected both with and without -- separator (returns int 1)
        code, _, err = self._run_cli(["--repo", str(self.repo), "model", "w1", "--bad"])
        self.assertEqual(code, 1)
        code, _, err = self._run_cli(["--repo", str(self.repo), "model", "w1", "--", "--bad"])
        self.assertEqual(code, 1)

        # Working state rejected
        with SwarmStore(self.db_path) as store:
            store.claim_runnable_workers()
        code, _, err = self._run_cli(["--repo", str(self.repo), "model", "w1", "opus"])
        self.assertEqual(code, 1)

        # Killed state rejected
        with SwarmStore(self.db_path) as store:
            store.mark_killed("w1")
        code, _, err = self._run_cli(["--repo", str(self.repo), "model", "w1", "opus"])
        self.assertEqual(code, 1)

    def test_edge4_kill_clean_dirty_force_locked_and_unlocked_pid_verification(self) -> None:
        self._run_cli(["--repo", str(self.repo), "init"])

        # 1. Clean share worktree kill removes worktree & branch and marks killed
        self._run_cli(
            ["--repo", str(self.repo), "add", "wclean", "--brief", "b", "--workspace", "share", "--no-wake"]
        )
        wt_clean = self.swarm_dir / "worktrees" / "wclean"
        self.assertTrue(wt_clean.is_dir())
        code, out, err = self._run_cli(["--repo", str(self.repo), "kill", "wclean", "--json"])
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["state"], "killed")
        self.assertNotIn("worker_token", data)
        self.assertFalse(wt_clean.exists())

        # Killing already-killed without --force fails closed
        code, _, err = self._run_cli(["--repo", str(self.repo), "kill", "wclean"])
        self.assertEqual(code, 1)

        # 2. Dirty share worktree without --force fails closed preserving worktree and state
        self._run_cli(
            ["--repo", str(self.repo), "add", "wdirty", "--brief", "b", "--workspace", "share", "--no-wake"]
        )
        wt_dirty = self.swarm_dir / "worktrees" / "wdirty"
        (wt_dirty / "dirty.txt").write_text("uncommitted\n", encoding="utf-8")
        code, _, err = self._run_cli(["--repo", str(self.repo), "kill", "wdirty"])
        self.assertEqual(code, 1)
        self.assertIn("--force", err)
        self.assertTrue(wt_dirty.exists())
        with SwarmStore(self.db_path) as store:
            w_row = store.get_worker("wdirty")
            assert w_row is not None
            self.assertEqual(w_row["state"], "waiting")

        # Dirty share worktree with --force removes worktree/branch and marks killed
        code, out, err = self._run_cli(["--repo", str(self.repo), "kill", "wdirty", "--force", "--json"])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["state"], "killed")
        self.assertFalse(wt_dirty.exists())

        # 3. Already-killed worker with leftover dirty worktree cleaned up by kill --force
        self._run_cli(
            ["--repo", str(self.repo), "add", "wleft", "--brief", "b", "--workspace", "share", "--no-wake"]
        )
        wt_left = self.swarm_dir / "worktrees" / "wleft"
        (wt_left / "untracked.txt").write_text("leftover\n", encoding="utf-8")
        with SwarmStore(self.db_path) as store:
            store.mark_killed("wleft")
        code, out, err = self._run_cli(["--repo", str(self.repo), "kill", "wleft", "--force", "--json"])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["state"], "killed")
        self.assertFalse(wt_left.exists())

        # 4. Locked supervisor path: timeout fails closed without force-removing worktree; active supervisor transitions to killed
        self._run_cli(
            ["--repo", str(self.repo), "add", "wlock", "--brief", "b", "--workspace", "share", "--no-wake"]
        )
        wt_lock = self.swarm_dir / "worktrees" / "wlock"
        lock_f = open(self.swarm_dir / "supervisor.lock", "a+", encoding="utf-8")
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with patch("hivectl.cli._safe_ensure_supervisor", return_value=None):
                code, _, err = self._run_cli(
                    ["--repo", str(self.repo), "kill", "wlock", "--force", "--timeout", "0.1"]
                )
            self.assertEqual(code, 1)
            self.assertTrue(wt_lock.exists())

            # Now simulate supervisor finishing the kill while locked
            def _bg_finish() -> None:
                time.sleep(0.08)
                with SwarmStore(self.db_path) as s2:
                    s2.mark_killed("wlock")

            t = threading.Thread(target=_bg_finish)
            t.start()
            with patch("hivectl.cli._safe_ensure_supervisor", return_value=None):
                code, out, err = self._run_cli(
                    ["--repo", str(self.repo), "kill", "wlock", "--force", "--timeout", "1.0", "--json"]
                )
            t.join()
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["state"], "killed")
            self.assertFalse(wt_lock.exists())
        finally:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
            lock_f.close()

        # 5. Unlocked path verifies /proc/<pid>/environ token before signaling
        self._run_cli(["--repo", str(self.repo), "add", "wpid", "--brief", "b", "--no-wake"])
        with SwarmStore(self.db_path) as store:
            w_pid_row = store.get_worker("wpid")
            assert w_pid_row is not None
            real_token = w_pid_row["worker_token"]

        # Spawn a dummy sleeper WITHOUT the worker token -> must refuse to kill recycled PID and NOT wake supervisor
        sleeper_bad = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            start_new_session=True,
        )
        try:
            with SwarmStore(self.db_path) as store:
                store.set_worker_pid("wpid", sleeper_bad.pid)
            with patch("hivectl.cli._wake_supervisor_best_effort") as mock_wake:
                code, _, err = self._run_cli(["--repo", str(self.repo), "kill", "wpid"])
                self.assertEqual(code, 1)
                self.assertIsNone(sleeper_bad.poll())
                mock_wake.assert_not_called()
        finally:
            os.killpg(sleeper_bad.pid, signal.SIGKILL)
            sleeper_bad.wait()

        # Spawn a sleeper WITH matching SWARMCTL_WORKER_TOKEN -> unlocked kill terminates it and marks killed
        env_good = {**os.environ, "SWARMCTL_WORKER_TOKEN": real_token}
        sleeper_good = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            env=env_good,
            start_new_session=True,
        )
        try:
            with SwarmStore(self.db_path) as store:
                store.set_worker_pid("wpid", sleeper_good.pid)
            with patch("hivectl.cli._wake_supervisor_best_effort") as mock_wake2:
                code, out, err = self._run_cli(["--repo", str(self.repo), "kill", "wpid", "--json"])
                self.assertEqual(code, 0, err)
                self.assertEqual(json.loads(out)["state"], "killed")
                sleeper_good.wait(timeout=2.0)
                mock_wake2.assert_not_called()
        finally:
            if sleeper_good.poll() is None:
                try:
                    os.killpg(sleeper_good.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                sleeper_good.wait()

    def test_edge6_post_and_worker_role_auth_and_worktree_repo_discovery(self) -> None:
        self._run_cli(["--repo", str(self.repo), "init"])
        self._run_cli(
            ["--repo", str(self.repo), "add", "w1", "--brief", "b1", "--workspace", "share", "--no-wake"]
        )
        with SwarmStore(self.db_path) as store:
            w1_row = store.get_worker("w1")
            assert w1_row is not None
            w1_token = w1_row["worker_token"]
            w1_wt = Path(w1_row["workspace_path"])

        # Coordinator post with leading-dash text via --
        code, out, err = self._run_cli(
            ["--repo", str(self.repo), "post", "--no-wake", "--json", "--", "-leading-dash message"]
        )
        self.assertEqual(code, 0, err)
        msg = json.loads(out)
        self.assertEqual(msg["sender"], "coordinator")
        self.assertEqual(msg["body"], "-leading-dash message")

        # Worker-mode repo discovery from inside a subdirectory of .hive/default/worktrees/w1
        sub_dir = w1_wt / "nested" / "dir"
        sub_dir.mkdir(parents=True)
        self.assertEqual(resolve_repo_root(None, cwd=sub_dir), self.repo)

        # Nested standalone git repo inside an initialized parent directory uses its own repo root
        nested_repo = self.repo / "subprojects" / "child_repo"
        nested_repo.mkdir(parents=True)
        _git(nested_repo, "init")
        self.assertEqual(resolve_repo_root(None, cwd=nested_repo), nested_repo.resolve())

        worker_env = {
            "SWARMCTL_ROLE": "worker",
            "SWARMCTL_AGENT": "w1",
            "SWARMCTL_WORKER_TOKEN": w1_token,
        }

        # Valid worker post from inside share worktree subdir succeeds and does NOT spawn supervisor
        with patch("hivectl.cli.ensure_supervisor") as mock_sup:
            code, out, err = self._run_cli(["post", "hello from w1", "--json"], env=worker_env, cwd=sub_dir)
            self.assertEqual(code, 0, err)
            w_msg = json.loads(out)
            self.assertEqual(w_msg["sender"], "w1")
            self.assertEqual(w_msg["body"], "hello from w1")
            mock_sup.assert_not_called()

        # Worker mode spoofing --as coordinator, tokenless post --as w1, invalid token, and SWARMCTL_AGENT mismatch fail closed
        code, _, err = self._run_cli(
            ["post", "--as", "coordinator", "spoof"], env=worker_env, cwd=sub_dir
        )
        self.assertEqual(code, 1)
        self.assertIn("Worker token belongs to 'w1'", err)

        code, _, err = self._run_cli(["--repo", str(self.repo), "post", "--as", "w1", "--no-wake", "spoof"])
        self.assertEqual(code, 1)
        self.assertIn("requires a valid worker token", err)

        code, _, err = self._run_cli(
            ["--repo", str(self.repo), "post", "--token", "bad-token", "--no-wake", "spoof"]
        )
        self.assertEqual(code, 1)
        self.assertIn("Invalid, revoked, or mismatched worker token", err)

        code, _, err = self._run_cli(
            ["post", "spoof"],
            env={"SWARMCTL_ROLE": "worker", "SWARMCTL_AGENT": "w2", "SWARMCTL_WORKER_TOKEN": w1_token},
            cwd=sub_dir,
        )
        self.assertEqual(code, 1)
        self.assertIn("Worker token belongs to 'w1'", err)

        # Worker mode missing token fails closed
        code, _, err = self._run_cli(
            ["post", "no token"],
            env={"SWARMCTL_ROLE": "worker", "SWARMCTL_AGENT": "w1"},
            cwd=sub_dir,
        )
        self.assertEqual(code, 1)

        # Forbidden coordinator subcommands & mcp impersonation in worker mode fail closed with specific errors
        for forbidden_argv, expected_err in (
            (["init"], "Worker role cannot execute"),
            (["add", "rogue", "--brief", "x"], "Worker role cannot execute"),
            (["model", "w1", "opus"], "Worker role cannot execute"),
            (["kill", "w1"], "Worker role cannot execute"),
            (["title", "hijack"], "Worker role cannot execute"),
            (["supervise", "--daemon"], "Worker role cannot execute"),
            (["mcp", "--role", "coordinator"], "Worker role cannot start MCP server with --role coordinator"),
            (["mcp", "--agent", "coordinator"], "Worker token belongs to 'w1'"),
            (["mcp", "--agent", "w2"], "Worker token belongs to 'w1'"),
        ):
            code, _, err = self._run_cli(forbidden_argv, env=worker_env, cwd=sub_dir)
            self.assertEqual(code, 1, f"Expected exit 1 for {forbidden_argv}")
            self.assertIn(expected_err, err)

        # Worker-mode mcp without SWARMCTL_WORKER_TOKEN fails closed
        code, _, err = self._run_cli(
            ["mcp"],
            env={"SWARMCTL_ROLE": "worker", "SWARMCTL_AGENT": "w1"},
            cwd=sub_dir,
        )
        self.assertEqual(code, 1)
        self.assertIn("requires HIVE_WORKER_TOKEN", err)

        # _safe_ensure_supervisor strips worker env vars before calling ensure_supervisor
        observed_env: dict[str, str | None] = {}

        def _capture_env(*_a: object, **_kw: object) -> int:
            for k in (
                "HIVE_WORKER_TOKEN", "HIVE_ROLE", "HIVE_AGENT",
                "SWARMCTL_WORKER_TOKEN", "SWARMCTL_ROLE", "SWARMCTL_AGENT",
            ):
                observed_env[k] = os.environ.get(k)
            return 9999

        with patch("hivectl.cli.ensure_supervisor", side_effect=_capture_env):
            code, _, err = self._run_cli(
                ["--repo", str(self.repo), "supervise", "--daemon", "--json"],
                env={"HIVE_AGENT": "leaked_hive", "SWARMCTL_AGENT": "leaked_agent"},
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(
                observed_env,
                {
                    "HIVE_WORKER_TOKEN": None, "HIVE_ROLE": None, "HIVE_AGENT": None,
                    "SWARMCTL_WORKER_TOKEN": None, "SWARMCTL_ROLE": None, "SWARMCTL_AGENT": None,
                },
            )

        # Human output sanitizes embedded newlines and ANSI escapes to prevent spoofing
        code, out_h, err = self._run_cli(
            [
                "--repo",
                str(self.repo),
                "post",
                "--no-wake",
                "line1\x1b[31mRED\x1b[0m\n[#99] coordinator: forged",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertNotIn("\x1b", out_h)
        self.assertIn("\n  [#99] coordinator: forged", out_h)

    def test_cuj4_and_edge5_wait_batched_wakeup_and_timeout(self) -> None:
        self._run_cli(["--repo", str(self.repo), "init"])
        self._run_cli(["--repo", str(self.repo), "add", "w1", "--brief", "b1", "--no-wake"])
        with SwarmStore(self.db_path) as store:
            w1_row = store.get_worker("w1")
            assert w1_row is not None
            w1_token = w1_row["worker_token"]

        # Idle timeout exits 0 with timed_out: true
        with patch("hivectl.cli._wake_supervisor_best_effort") as mock_probe:
            code, out, err = self._run_cli(
                [
                    "--repo",
                    str(self.repo),
                    "wait",
                    "--for",
                    "coordinator",
                    "--since",
                    "1",
                    "--timeout",
                    "0.15",
                    "--poll-sec",
                    "0.05",
                    "--json",
                ]
            )
            mock_probe.assert_called_with(self.swarm_dir)
        self.assertEqual(code, 0, err)
        res_to = json.loads(out)
        self.assertEqual(res_to, {"messages": [], "timed_out": True, "head_seq": 1, "next_since": 1})

        # timeout == 0 polls once and returns immediately
        code, out, err = self._run_cli(
            [
                "--repo",
                str(self.repo),
                "wait",
                "--for",
                "coordinator",
                "--since",
                "1",
                "--timeout",
                "0",
                "--json",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["timed_out"])

        # Reject --timeout nan / inf and leading-@ in --for
        code, _, err = self._run_cli(
            ["--repo", str(self.repo), "wait", "--for", "coordinator", "--since", "1", "--timeout", "nan"]
        )
        self.assertEqual(code, 1)
        self.assertIn("finite", err)

        code, _, err = self._run_cli(
            ["--repo", str(self.repo), "wait", "--for", "@coordinator", "--since", "1", "--timeout", "0"]
        )
        self.assertEqual(code, 1)

        # Self-sender ignored; @all wakes mentions-only wait; --no-mentions-only wakes on unmentioned peer message
        with SwarmStore(self.db_path) as s_self:
            s_self.post_message("coordinator", "@coordinator note to self")
        code, out, _ = self._run_cli(
            ["--repo", str(self.repo), "wait", "--for", "coordinator", "--since", "1", "--timeout", "0", "--json"]
        )
        self.assertTrue(json.loads(out)["timed_out"])

        with SwarmStore(self.db_path) as s_peer:
            s_peer.post_message("w1", "unmentioned broadcast", token=w1_token)
        code, out, _ = self._run_cli(
            [
                "--repo",
                str(self.repo),
                "wait",
                "--for",
                "coordinator",
                "--since",
                "2",
                "--no-mentions-only",
                "--timeout",
                "0",
                "--json",
            ]
        )
        self.assertFalse(json.loads(out)["timed_out"])

        with SwarmStore(self.db_path) as s_all:
            s_all.post_message("w1", "@all team sync", token=w1_token)
        code, out, _ = self._run_cli(
            ["--repo", str(self.repo), "wait", "--for", "coordinator", "--since", "3", "--timeout", "0", "--json"]
        )
        self.assertFalse(json.loads(out)["timed_out"])

        # Pre-post 205 messages + 1 @coordinator mention BEFORE calling wait and tail --since 0 to guarantee >200-row multi-batch drain
        base_head = json.loads(out)["head_seq"]
        with SwarmStore(self.db_path) as s2:
            for i in range(205):
                s2.post_message("w1", f"progress update {i}", token=w1_token)
            s2.post_message("w1", "@coordinator finished all 205 items", token=w1_token)

        t0 = time.monotonic()
        code, out, err = self._run_cli(
            [
                "--repo",
                str(self.repo),
                "wait",
                "--for",
                "coordinator",
                "--since",
                str(base_head),
                "--timeout",
                "2.0",
                "--poll-sec",
                "0.05",
                "--json",
            ]
        )
        elapsed = time.monotonic() - t0
        self.assertEqual(code, 0, err)
        self.assertLess(elapsed, 0.5)
        res_wake = json.loads(out)
        self.assertFalse(res_wake["timed_out"])
        self.assertEqual(len(res_wake["messages"]), 206)
        self.assertEqual(res_wake["head_seq"], base_head + 206)
        self.assertIn("@coordinator", res_wake["messages"][-1]["body"])

    def test_cuj4_tail_batched_follow_and_sigint_clean_exit(self) -> None:
        self._run_cli(["--repo", str(self.repo), "init"])
        with SwarmStore(self.db_path) as store:
            for i in range(205):
                store.post_message("coordinator", f"msg-{i + 1}")

        # Default tail without --since prints last 20 messages (seqs 186..205)
        code, out, err = self._run_cli(["--repo", str(self.repo), "tail"])
        self.assertEqual(code, 0, err)
        lines = [ln for ln in out.strip().splitlines() if ln.strip()]
        self.assertEqual(len(lines), 20)
        self.assertTrue(lines[0].startswith("[#186] coordinator: msg-186"))
        self.assertTrue(lines[-1].startswith("[#205] coordinator: msg-205"))

        # tail --since 0 drains all 205 messages across multiple 200-row batches
        code, out, err = self._run_cli(["--repo", str(self.repo), "tail", "--since", "0", "--json"])
        self.assertEqual(code, 0, err)
        objs = [json.loads(ln) for ln in out.strip().splitlines() if ln.strip()]
        self.assertEqual(len(objs), 205)
        self.assertEqual(objs[0]["seq"], 1)
        self.assertEqual(objs[-1]["seq"], 205)

        # tail --follow streams new message within <=500ms and exits 0 on SIGINT
        # Use --since 204 so seq 205 is emitted immediately as a deterministic startup ready marker
        scripts_root = str(Path(__file__).resolve().parents[1])
        proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import sys; from hivectl.cli import main; raise SystemExit(main())",
                "--repo",
                str(self.repo),
                "tail",
                "--since",
                "204",
                "--follow",
                "--poll-sec",
                "0.05",
                "--json",
            ],
            env={**os.environ, "PYTHONPATH": scripts_root},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            assert proc.stdout is not None
            ready_line = proc.stdout.readline()
            self.assertEqual(json.loads(ready_line)["seq"], 205)

            t0 = time.monotonic()
            with SwarmStore(self.db_path) as s2:
                s2.post_message("coordinator", "live streamed message")
            line = proc.stdout.readline()
            latency = time.monotonic() - t0
            self.assertLess(latency, 0.5)
            streamed = json.loads(line)
            self.assertEqual(streamed["seq"], 206)
            self.assertEqual(streamed["body"], "live streamed message")

            proc.send_signal(signal.SIGINT)
            rc = proc.wait(timeout=2.0)
            self.assertEqual(rc, 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    stream.close()

    def test_supervise_daemon_and_mcp_lazy_import_error(self) -> None:
        self._run_cli(["--repo", str(self.repo), "init"])

        with patch("hivectl.cli.ensure_supervisor", return_value=4242) as mock_ens:
            code, out, err = self._run_cli(
                ["--repo", str(self.repo), "supervise", "--daemon", "--json"]
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out), {"pid": 4242, "already_running": False})
            mock_ens.assert_called_once()

        with patch("hivectl.cli.ensure_supervisor", return_value=None):
            code, out, err = self._run_cli(
                ["--repo", str(self.repo), "supervise", "--daemon", "--json"]
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out), {"pid": None, "already_running": True})

        # mcp lazy-import failure exits 1 cleanly without Python traceback
        with patch.dict(sys.modules, {"hivectl.mcp_server": None}):
            code, out, err = self._run_cli(["--repo", str(self.repo), "mcp"])
        self.assertEqual(code, 1)
        self.assertIn("MCP server is not available yet", err)
        self.assertNotIn("Traceback", err)

    def test_module_entrypoint_and_symlinked_bin_launcher_without_pythonpath(self) -> None:
        scripts_root = Path(__file__).resolve().parents[1]
        bin_path = scripts_root / "bin" / "hivectl"

        # 1. python3 -m hivectl models --json succeeds with PYTHONPATH=plugins/hive/scripts
        mod_env = {**os.environ, "PYTHONPATH": str(scripts_root)}
        res_mod = subprocess.run(
            [sys.executable, "-m", "hivectl", "models", "--json"],
            env=mod_env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res_mod.returncode, 0, res_mod.stderr)
        self.assertEqual(json.loads(res_mod.stdout)["default_runner"], "claude")

        # 2. Executable bit check on bin/hivectl
        self.assertTrue(bin_path.is_file(), f"Missing {bin_path}")
        self.assertTrue(os.access(bin_path, os.X_OK), f"{bin_path} is not executable")

        # 3. Real symlink in temp dir -> bin/hivectl invoked without PYTHONPATH
        sym_dir = Path(self.tmp.name) / "usr_local_bin"
        sym_dir.mkdir()
        sym_bin = sym_dir / "hivectl"
        sym_bin.symlink_to(bin_path)

        clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}

        def _run_sym(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [str(sym_bin), "--repo", str(self.repo), *args],
                env=clean_env,
                cwd=str(sym_dir),
                capture_output=True,
                text=True,
            )

        r_models = _run_sym("models", "--json")
        self.assertEqual(r_models.returncode, 0, r_models.stderr)
        self.assertEqual(json.loads(r_models.stdout)["default_runner"], "claude")

        r_init = _run_sym("init", "--title", "Symlink Swarm", "--json")
        self.assertEqual(r_init.returncode, 0, r_init.stderr)
        self.assertEqual(json.loads(r_init.stdout)["title"], "Symlink Swarm")

        r_add = _run_sym("add", "wsym", "--brief", "symlink worker", "--no-wake", "--json")
        self.assertEqual(r_add.returncode, 0, r_add.stderr)
        w_sym = json.loads(r_add.stdout)
        self.assertEqual(w_sym["name"], "wsym")
        self.assertNotIn("worker_token", w_sym)

        r_post = _run_sym("post", "hello via symlink", "--no-wake", "--json")
        self.assertEqual(r_post.returncode, 0, r_post.stderr)
        self.assertEqual(json.loads(r_post.stdout)["body"], "hello via symlink")

        r_status = _run_sym("status", "--json")
        self.assertEqual(r_status.returncode, 0, r_status.stderr)
        st = json.loads(r_status.stdout)
        self.assertEqual(st["head_seq"], 2)
        self.assertEqual([w["name"] for w in st["workers"]], ["wsym"])

    def test_config_interactive_noninteractive_set_show_and_resolve_seat(self) -> None:
        # 1. --non-interactive writes default user config (0600) without initialized swarm
        code, out, err = self._run_cli(["config", "--non-interactive", "--json"], cwd=Path(self.tmp.name))
        self.assertEqual(code, 0, err)
        cfg = json.loads(out)
        self.assertEqual(cfg["default_runner"], "claude")
        self.assertEqual(cfg["review_policy"], "cross-vendor-if-available")
        cfg_file = self.home / ".config" / "ai-plugins" / "config.json"
        self.assertTrue(cfg_file.is_file())
        self.assertEqual(cfg_file.stat().st_mode & 0o777, 0o600)

        # 2. Interactive setup via stdin updates runners & review_policy
        with patch.object(sys, "stdin", io.StringIO("y\nn\nn\nn\nsame-family-ok\n")):
            code, out, err = self._run_cli(["config", "--json"], cwd=Path(self.tmp.name))
        self.assertEqual(code, 0, err)
        cfg2 = json.loads(out)
        self.assertTrue(cfg2["runners"]["codex"]["enabled"])
        self.assertEqual(cfg2["review_policy"], "same-family-ok")

        # 3. --set updates dotted keys & --show outputs merged 4-layer config
        code, out, err = self._run_cli([
            "--repo", str(self.repo), "config",
            "--set", "review_policy=cross-vendor-if-available",
            "--set", "runners.codex.enabled=false",
            "--show", "--json",
        ])
        self.assertEqual(code, 0, err)
        shown = json.loads(out)
        self.assertEqual(shown["review_policy"], "cross-vendor-if-available")
        self.assertFalse(shown["runners"]["codex"]["enabled"])

        # Invalid --set syntax, empty segment, non-finite float, or invalid config value exits 1 (M5)
        for bad_set in ("missing_equals", "roles..builder.model=sonnet", "roles.builder.timeout_sec=NaN",
                        "roles.builder.timeout_sec=Infinity", "roles.builder.timeout_sec=1e999", "review_policy=invalid_policy"):
            code, _, _ = self._run_cli(["config", "--set", bad_set])
            self.assertEqual(code, 1, f"Expected exit 1 for --set {bad_set}")
        self.assertEqual(self._run_cli(["config", "--review-for", "claude"])[0], 1)

        # 4. --resolve-seat falls back to same-family when codex is disabled, and fails under strict-cross-vendor (EDGE-1)
        code, out, err = self._run_cli(
            ["--repo", str(self.repo), "config", "--resolve-seat", "reviewer", "--review-for", "claude", "--json"]
        )
        self.assertEqual(code, 0, err)
        seat = json.loads(out)
        self.assertEqual((seat["runner"], seat["model"], seat["same_family_fallback"]), ("claude", "sonnet", True))

        self._run_cli(["config", "--set", "review_policy=strict-cross-vendor"])
        code, _, err = self._run_cli(
            ["--repo", str(self.repo), "config", "--resolve-seat", "reviewer", "--review-for", "claude"]
        )
        self.assertEqual(code, 1)
        self.assertIn("hivectl config", err)

        # 5. M2: --non-interactive fails closed on malformed existing user config instead of wiping it
        cfg_file.write_text("{corrupt json", encoding="utf-8")
        code, _, err = self._run_cli(["config", "--non-interactive"])
        self.assertEqual(code, 1)
        self.assertEqual(cfg_file.read_text(encoding="utf-8"), "{corrupt json")

    def test_inspect_resume_init_worktree_hygiene_and_no_900(self) -> None:
        # EDGE-9: zero hardcoded 900.0 in cli.py
        cli_src = (Path(__file__).resolve().parents[1] / "hivectl" / "cli.py").read_text(encoding="utf-8")
        self.assertNotIn("900.0", cli_src)

        ext_root = (Path(self.tmp.name) / "ext_wt").resolve()
        code, out, err = self._run_cli(
            ["--repo", str(self.repo), "init", "--worktree-root", str(ext_root), "--json"]
        )
        self.assertEqual(code, 0, err)
        meta = json.loads(out)
        self.assertEqual(meta["worktree_root"], str(ext_root))
        self.assertTrue((self.repo / ".hive" / ".gdignore").is_file())
        self.assertTrue((ext_root / ".gdignore").is_file())
        excl = _git(self.repo, "rev-parse", "--git-path", "info/exclude").stdout.strip()
        excl_path = Path(excl) if Path(excl).is_absolute() else (self.repo / excl)
        self.assertIn("/.hive/", excl_path.read_text(encoding="utf-8").splitlines())

        # Add w1 + forked w2 (with transcript_seed), record turn usage, then inspect
        self._run_cli(["--repo", str(self.repo), "add", "w1", "--brief", "seed brief", "--no-wake"])
        self._run_cli(["--repo", str(self.repo), "add", "w2", "--brief", "child", "--fork", "w1", "--no-wake"])
        with SwarmStore(self.db_path) as store:
            store.record_turn_usage("w2", 1, model="sonnet", input_tokens=120, output_tokens=30, cost_usd=0.015, duration_ms=500)
            w2_tok = str(store.get_worker("w2")["worker_token"])

        code, out, err = self._run_cli(["--repo", str(self.repo), "inspect", "w2", "--json"])
        self.assertEqual(code, 0, err)
        insp = json.loads(out)
        self.assertEqual(insp["name"], "w2")
        self.assertIn("seed brief", insp["transcript_seed"])
        self.assertNotIn("worker_token", insp)
        self.assertNotIn(w2_tok, out)
        self.assertEqual(insp["usage_totals"]["input_tokens"], 120)
        self.assertEqual(len(insp["turn_usage"]), 1)

        code_h, out_h, err_h = self._run_cli(["--repo", str(self.repo), "inspect", "w2"])
        self.assertEqual(code_h, 0, err_h)
        self.assertIn("Worker: w2", out_h)
        self.assertNotIn(w2_tok, out_h)

        # Unknown worker inspect exits 1
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "inspect", "ghost"])[0], 1)

        # Rate limit pause -> resume clears rate_limited_* and wakes supervisor
        with SwarmStore(self.db_path) as store:
            store.set_rate_limit("429 limit", "2026-12-01T00:00:00Z", worker_name="w1")
            self.assertEqual(store.claim_runnable_workers(), [])

        with patch("hivectl.cli._wake_supervisor_best_effort") as mock_wake:
            code, out, err = self._run_cli(["--repo", str(self.repo), "resume", "--json"])
            self.assertEqual(code, 0, err)
            resumed = json.loads(out)
            self.assertEqual(resumed["rate_limited_at"], "")
            self.assertEqual(resumed["rate_limit_reason"], "")
            mock_wake.assert_called_once_with(self.swarm_dir)

        # Worker mode blocks config, inspect, and resume
        w_env = {"SWARMCTL_ROLE": "worker", "SWARMCTL_AGENT": "w2", "SWARMCTL_WORKER_TOKEN": w2_tok}
        for sub_argv in (["config", "--show"], ["inspect", "w1"], ["resume"]):
            c_w, _, err_w = self._run_cli(["--repo", str(self.repo), *sub_argv], env=w_env)
            self.assertEqual(c_w, 1)
            self.assertIn("Worker role cannot execute", err_w)

    def test_add_role_preflight_timeouts_allow_write_subagents_and_review_for(self) -> None:
        self._run_cli(["--repo", str(self.repo), "init"])

        # EDGE-1: unconfigured codex fails <2s pre-worktree with swarmctl config hint
        t0 = time.monotonic()
        code, _, err = self._run_cli(
            ["--repo", str(self.repo), "add", "wcodex", "--brief", "b", "--runner", "codex", "--workspace", "share", "--no-wake"]
        )
        self.assertEqual(code, 1)
        self.assertLess(time.monotonic() - t0, 2.0)
        self.assertIn("hivectl config", err)
        self.assertFalse((self.swarm_dir / "worktrees" / "wcodex").exists())
        with SwarmStore(self.db_path) as st:
            self.assertIsNone(st.get_worker("wcodex"))

        # EDGE-2: invalid --allow-write ../escape.md rejected pre-worktree even in share mode
        code, _, err = self._run_cli(
            ["--repo", str(self.repo), "add", "wesc", "--brief", "b", "--allow-write", "../escape.md", "--workspace", "share", "--no-wake"]
        )
        self.assertEqual(code, 1)
        self.assertFalse((self.swarm_dir / "worktrees" / "wesc").exists())

        # Invalid --timeout / --stall-timeout rejected
        for bad_flags in (["--timeout", "0"], ["--timeout", "-5"], ["--stall-timeout", "0"]):
            code, _, _ = self._run_cli(["--repo", str(self.repo), "add", "wbad", "--brief", "b", *bad_flags, "--no-wake"])
            self.assertEqual(code, 1)

        # --role builder resolves runner=claude, model=sonnet, timeout_sec=2400.0; repeatable --allow-write & --allow-subagents persist
        code, out, err = self._run_cli([
            "--repo", str(self.repo), "add", "wbld", "--brief", "build it", "--role", "builder",
            "--allow-write", "docs/specs/a.md", "--allow-write", ".loop/a/plan.md",
            "--allow-subagents", "--no-wake", "--json",
        ])
        self.assertEqual(code, 0, err)
        wbld = json.loads(out)
        self.assertEqual((wbld["runner"], wbld["model"], wbld["timeout_sec"], wbld["stall_timeout_sec"]),
                         ("claude", "sonnet", 2400.0, 180.0))
        self.assertEqual(json.loads(wbld["allow_write_json"]), ["docs/specs/a.md", ".loop/a/plan.md"])
        self.assertEqual(wbld["allow_subagents"], 1)

        # Explicit --timeout > role timeout > default 1800.0
        code, out, err = self._run_cli([
            "--repo", str(self.repo), "add", "wovr", "--brief", "b", "--role", "builder",
            "--timeout", "3600", "--stall-timeout", "90", "--no-wake", "--json",
        ])
        self.assertEqual(code, 0, err)
        wovr = json.loads(out)
        self.assertEqual((wovr["timeout_sec"], wovr["stall_timeout_sec"]), (3600.0, 90.0))

        # M3 & M4: --review-for conflicts with --runner; --review-for without --role inherits roles.reviewer.timeout_sec
        code, _, err = self._run_cli(
            ["--repo", str(self.repo), "add", "wconflict", "--brief", "b", "--review-for", "claude", "--runner", "claude", "--no-wake"]
        )
        self.assertEqual(code, 1)
        self.assertIn("mutually exclusive", err)

        self._run_cli(["config", "--set", "roles.reviewer.timeout_sec=1500"])
        code, out, err = self._run_cli(
            ["--repo", str(self.repo), "add", "wrev", "--brief", "review", "--review-for", "claude", "--no-wake", "--json"]
        )
        self.assertEqual(code, 0, err)
        wrev = json.loads(out)
        self.assertEqual((wrev["runner"], wrev["model"], wrev["timeout_sec"]), ("claude", "sonnet", 1500.0))

        self._run_cli(["config", "--set", "review_policy=strict-cross-vendor"])
        code, _, err = self._run_cli(
            ["--repo", str(self.repo), "add", "wrev2", "--brief", "review", "--review-for", "claude", "--no-wake"]
        )
        self.assertEqual(code, 1)
        self.assertIn("hivectl config", err)

    def test_add_and_kill_branch_owned_detach_rescue_and_external_worktree_root(self) -> None:
        ext_root = (Path(self.tmp.name) / "wt_ext").resolve()
        self._run_cli(["--repo", str(self.repo), "init", "--worktree-root", str(ext_root)])

        # 1. 48-char worker name + --branch slice/demo creates branch_owned=0 worktree under external worktree_root (CUJ-4)
        w48 = "w" + "a" * 47
        code, out, err = self._run_cli([
            "--repo", str(self.repo), "add", w48, "--brief", "user branch work",
            "--workspace", "share", "--branch", "slice/demo", "--no-wake", "--json",
        ])
        self.assertEqual(code, 0, err)
        w_data = json.loads(out)
        self.assertEqual(w_data["branch_name"], "slice/demo")
        self.assertEqual(w_data["branch_owned"], 0)
        self.assertEqual(Path(w_data["workspace_path"]), ext_root / "default" / w48)

        # Split-brain checkout of slice/demo refused (EDGE-5)
        code, _, err = self._run_cli([
            "--repo", str(self.repo), "add", "wsplit", "--brief", "dup branch",
            "--workspace", "share", "--branch", "slice/demo", "--no-wake",
        ])
        self.assertEqual(code, 1)
        self.assertIn("already checked out", err)

        # Rollback on DB failure with --branch slice/keep removes worktree and preserves user branch slice/keep (L7)
        _git(self.repo, "branch", "slice/keep")
        code, _, _ = self._run_cli([
            "--repo", str(self.repo), "add", "wroll", "--brief", "rollback test",
            "--workspace", "share", "--branch", "slice/keep", "--fork", "nonexistent", "--no-wake",
        ])
        self.assertEqual(code, 1)
        self.assertFalse((ext_root / "default" / "wroll").exists())
        self.assertEqual(_git(self.repo, "show-ref", "--verify", "refs/heads/slice/keep").returncode, 0)

        # Non-force kill of clean worker on --branch slice/demo removes worktree and NEVER deletes slice/demo (EDGE-5)
        code, _, err = self._run_cli(["--repo", str(self.repo), "kill", w48, "--json"])
        self.assertEqual(code, 0, err)
        self.assertFalse((ext_root / "default" / w48).exists())
        self.assertEqual(_git(self.repo, "show-ref", "--verify", "refs/heads/slice/demo").returncode, 0)

        # H1: swarm initialized without worktree_root ignores post-init swarmctl.worktree_root config changes in add & kill
        self._run_cli(["--repo", str(self.repo), "--swarm", "noext", "init"])
        self._run_cli(["config", "--set", f"swarmctl.worktree_root={ext_root}"])
        code, out, err = self._run_cli([
            "--repo", str(self.repo), "--swarm", "noext", "add", "wnoext", "--brief", "b",
            "--workspace", "share", "--no-wake", "--json",
        ])
        self.assertEqual(code, 0, err)
        self.assertEqual(Path(json.loads(out)["workspace_path"]), self.repo / ".hive" / "noext" / "worktrees" / "wnoext")
        code, _, err = self._run_cli(["--repo", str(self.repo), "--swarm", "noext", "kill", "wnoext", "--json"])
        self.assertEqual(code, 0, err)
        self.assertFalse((self.repo / ".hive" / "noext" / "worktrees" / "wnoext").exists())

        # 2. --detach worktree with unreferenced commit: non-force kill refuses in waiting state; --force rescues ref (EDGE-5)
        code, out, err = self._run_cli([
            "--repo", str(self.repo), "add", "wdet", "--brief", "detached work",
            "--workspace", "share", "--detach", "--no-wake", "--json",
        ])
        self.assertEqual(code, 0, err)
        wt_det = Path(json.loads(out)["workspace_path"])
        (wt_det / "detached.txt").write_text("rescue me\n", encoding="utf-8")
        _git(wt_det, "add", "detached.txt")
        _git(wt_det, "commit", "-m", "detached commit")
        det_sha = _git(wt_det, "rev-parse", "HEAD").stdout.strip()

        code, _, err = self._run_cli(["--repo", str(self.repo), "kill", "wdet"])
        self.assertEqual(code, 1)
        self.assertIn("refs/hive-rescue/", err)
        self.assertTrue(wt_det.exists())
        with SwarmStore(self.db_path) as st:
            self.assertEqual(st.get_worker("wdet")["state"], "waiting")

        code, _, err = self._run_cli(["--repo", str(self.repo), "kill", "wdet", "--force", "--json"])
        self.assertEqual(code, 0, err)
        self.assertFalse(wt_det.exists())
        refs = _git(self.repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/hive-rescue/").stdout
        self.assertIn(det_sha, refs)

    def test_ui_watch_per_host_wait_timeout_and_supervisor_probe(self) -> None:
        from hivectl.cli import _resolve_wait_timeout
        from hivectl.ui import _SPA_HTML
        import sqlite3

        # 1. Discovery D4: SPA never overwrites global fallback logOffset with per-worker t.next_offset
        self.assertNotIn("logOffset = t.next_offset", _SPA_HTML)
        self.assertIn("logOffsets[w] =", _SPA_HTML)

        # 2. Uninitialized DB & unmigrated v1 DB fail closed on ui and watch without mutating user_version (INV-8)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "ui"])[0], 1)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "watch", "--once"])[0], 1)

        v1_dir = self.repo / ".hive" / "v1"
        v1_dir.mkdir(parents=True)
        v1_db = v1_dir / "board.db"
        conn = sqlite3.connect(str(v1_db))
        conn.execute("CREATE TABLE meta (id INTEGER PRIMARY KEY, swarm_id TEXT, title TEXT, repo_root TEXT)")
        conn.execute("INSERT INTO meta VALUES (1, 'v1', 'Legacy', ?)", (str(self.repo),))
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
        conn.close()
        for sub_argv in (["ui"], ["watch", "--once"]):
            code, _, err = self._run_cli(["--repo", str(self.repo), "--swarm", "v1", *sub_argv])
            self.assertEqual(code, 1)
            self.assertIn("user_version=1 < 4", err)
        conn = sqlite3.connect(str(v1_db))
        self.assertEqual(int(conn.execute("PRAGMA user_version").fetchone()[0]), 1)
        conn.close()

        # 3. Initialized swarm: watch --once (--json & human) and ui dispatch; worker role blocked
        self._run_cli(["--repo", str(self.repo), "init", "--title", "Watch Swarm"])
        self._run_cli(["--repo", str(self.repo), "add", "w1", "--brief", "do watch", "--no-wake"])
        with SwarmStore(self.db_path) as st:
            st.record_turn_usage("w1", 1, model="sonnet", input_tokens=50, output_tokens=10, cost_usd=0.005, duration_ms=100)
            w1_tok = str(st.get_worker("w1")["worker_token"])

        code, out, err = self._run_cli(["--repo", str(self.repo), "watch", "--once", "--json"])
        self.assertEqual(code, 0, err)
        snap = json.loads(out)
        self.assertEqual(snap["meta"]["title"], "Watch Swarm")
        self.assertEqual(snap["usage_totals"]["w1"]["input_tokens"], 50)

        code, out_h, err = self._run_cli(["--repo", str(self.repo), "watch", "--once", "--worker", "w1"])
        self.assertEqual(code, 0, err)
        self.assertIn("Watch Swarm", out_h)
        self.assertIn("w1:", out_h)

        with patch("hivectl.cli.serve_ui", return_value="http://127.0.0.1:4321/?token=t") as mock_ui:
            code, _, err = self._run_cli(["--repo", str(self.repo), "ui", "--host", "127.0.0.1", "--port", "4321", "--open"])
            self.assertEqual(code, 0, err)
            mock_ui.assert_called_once_with(self.swarm_dir, host="127.0.0.1", port=4321, open_browser=True)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "ui", "--host", "0.0.0.0"])[0], 1)

        w_env = {"SWARMCTL_ROLE": "worker", "SWARMCTL_AGENT": "w1", "SWARMCTL_WORKER_TOKEN": w1_tok}
        for sub_argv in (["ui"], ["watch", "--once"]):
            c_w, _, err_w = self._run_cli(["--repo", str(self.repo), *sub_argv], env=w_env)
            self.assertEqual(c_w, 1)
            self.assertIn("Worker role cannot execute", err_w)

        # 4. Per-host wait_timeout_sec default resolution & dead-supervisor probe (RISK-8, EDGE-3)
        self.assertEqual(_resolve_wait_timeout(self.repo), 300.0)
        with patch.dict(os.environ, {"SWARMCTL_HOST": "codex"}):
            self.assertEqual(_resolve_wait_timeout(self.repo), 45.0)
        self._run_cli(["config", "--set", "default_runner=codex"])
        self.assertEqual(_resolve_wait_timeout(self.repo), 45.0)
        self._run_cli(["config", "--set", "default_runner=claude", "--set", "roles.orchestrator.runner=codex"])
        self.assertEqual(_resolve_wait_timeout(self.repo), 45.0)

        def _fake_restart(sdir: Path) -> None:
            with SwarmStore(sdir / "board.db") as s_probe:
                s_probe.post_message("system", "[circuit-breaker] worker w1 halted: orphan PID 999 died @coordinator")

        with patch("hivectl.cli._wake_supervisor_best_effort") as mock_skip:
            # timeout=0 and worker_mode never probe ensure_supervisor (M5)
            self._run_cli(["--repo", str(self.repo), "wait", "--for", "coordinator", "--since", "1", "--timeout", "0", "--json"])
            self._run_cli(["--repo", str(self.repo), "wait", "--for", "w1", "--since", "1", "--timeout", "0.1", "--poll-sec", "0.02", "--json"], env=w_env)
            mock_skip.assert_not_called()

        with patch("hivectl.cli._wake_supervisor_best_effort", side_effect=_fake_restart) as mock_probe:
            code, out, err = self._run_cli([
                "--repo", str(self.repo), "wait", "--for", "coordinator", "--since", "1",
                "--timeout", "1.0", "--poll-sec", "0.02", "--json",
            ])
            self.assertEqual(code, 0, err)
            mock_probe.assert_called_once_with(self.swarm_dir)
            woke = json.loads(out)
            self.assertFalse(woke["timed_out"])
            self.assertIn("[circuit-breaker]", woke["messages"][-1]["body"])

        # Idle swarm (0 pending work) never probes ensure_supervisor during wait (M1)
        with SwarmStore(self.db_path) as st:
            st.mark_killed("w1")
        with patch("hivectl.cli._wake_supervisor_best_effort") as mock_idle:
            self._run_cli(["--repo", str(self.repo), "wait", "--for", "coordinator", "--since", "2", "--timeout", "0.1", "--poll-sec", "0.02", "--json"])
            mock_idle.assert_not_called()

    def test_manager_authz_team_scoping_and_base_sha(self) -> None:
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "init"])[0], 0)
        head_sha = _git(self.repo, "rev-parse", "HEAD").stdout.strip()
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "add", "mgr-a", "--role", "manager", "--brief", "Manage team A", "--no-wake"])[0], 0)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "add", "mgr-b", "--role", "manager", "--brief", "Manage team B", "--no-wake"])[0], 0)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "add", "coord-leaf", "--workspace", "share", "--brief", "Coord leaf", "--no-wake"])[0], 0)
        with SwarmStore(self.db_path) as st:
            mgr_a_tok = str(st.get_worker_internal("mgr-a")["worker_token"])
            coord_leaf = st.get_worker("coord-leaf")
            self.assertEqual(coord_leaf["base_sha"], head_sha)

        # Even with forged HIVE_ROLE=coordinator, DB-backed AuthZ enforces manager scope
        mgr_env = {"HIVE_WORKER_TOKEN": mgr_a_tok, "HIVE_ROLE": "coordinator", "HIVE_AGENT": "mgr-a"}
        code, out, err = self._run_cli(
            ["--repo", str(self.repo), "add", "bld-a1", "--workspace", "share", "--brief", "Build A1\nMore details", "--no-wake", "--json"],
            env=mgr_env,
        )
        self.assertEqual(code, 0, err)
        added = json.loads(out)
        self.assertEqual(added["parent_worker"], "mgr-a")
        self.assertEqual(added["role"], "builder")
        self.assertEqual(added["base_sha"], head_sha)

        self.assertEqual(
            self._run_cli(["--repo", str(self.repo), "add", "rev-a1", "--role", "reviewer", "--brief", "Review A", "--no-wake"], env=mgr_env)[0],
            0,
        )

        # Manager denied: --role manager, --fork, --unsafe, --allow-subagents, wait, resume, model, title
        for bad_args in (
            ["add", "sub-mgr", "--role", "manager", "--brief", "x", "--no-wake"],
            ["add", "forked", "--fork", "coord-leaf", "--brief", "x", "--no-wake"],
            ["add", "uns", "--unsafe", "--brief", "x", "--no-wake"],
            ["add", "subag", "--allow-subagents", "--brief", "x", "--no-wake"],
            ["wait", "--for", "mgr-a", "--since", "0"],
            ["resume"],
            ["model", "bld-a1", "opus"],
            ["title", "hijack"],
        ):
            c, _, _ = self._run_cli(["--repo", str(self.repo), *bad_args], env=mgr_env)
            self.assertEqual(c, 1, f"expected denial for {bad_args!r}")

        # Status scoped to own team + self only
        c, out_st, err_st = self._run_cli(["--repo", str(self.repo), "status", "--json"], env=mgr_env)
        self.assertEqual(c, 0, err_st)
        names = {w["name"] for w in json.loads(out_st)["workers"]}
        self.assertEqual(names, {"mgr-a", "bld-a1", "rev-a1"})

        # Inspect/kill allowed for own team, denied for coord-leaf and mgr-b
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "inspect", "bld-a1", "--json"], env=mgr_env)[0], 0)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "inspect", "coord-leaf"], env=mgr_env)[0], 1)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "kill", "coord-leaf", "--force"], env=mgr_env)[0], 1)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "kill", "mgr-b", "--force"], env=mgr_env)[0], 1)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "kill", "bld-a1", "--force"], env=mgr_env)[0], 0)

    def test_kill_cascade_order_and_guard(self) -> None:
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "init"])[0], 0)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "add", "mgr-a", "--role", "manager", "--brief", "M", "--no-wake"])[0], 0)
        with SwarmStore(self.db_path) as st:
            mgr_tok = str(st.get_worker_internal("mgr-a")["worker_token"])
        self.assertEqual(
            self._run_cli(["--repo", str(self.repo), "add", "bld-1", "--workspace", "share", "--brief", "B", "--no-wake"], env={"HIVE_WORKER_TOKEN": mgr_tok})[0],
            0,
        )

        # Without --cascade, kill fails closed
        code, _, err = self._run_cli(["--repo", str(self.repo), "kill", "mgr-a"])
        self.assertEqual(code, 1)
        self.assertIn("--cascade", err)

        # With --cascade, mgr-a is marked killing before bld-1 is killed
        events: list[tuple[str, str]] = []
        orig_mark_killing = SwarmStore.mark_killing
        orig_mark_killed = SwarmStore.mark_killed

        def _spy_killing(st_self: SwarmStore, name: str, force: bool = False) -> dict[str, object]:
            events.append(("killing", name))
            return orig_mark_killing(st_self, name, force=force)

        def _spy_killed(st_self: SwarmStore, name: str) -> dict[str, object]:
            events.append(("killed", name))
            return orig_mark_killed(st_self, name)

        with patch.object(SwarmStore, "mark_killing", _spy_killing), patch.object(SwarmStore, "mark_killed", _spy_killed):
            code, _, err = self._run_cli(["--repo", str(self.repo), "kill", "mgr-a", "--cascade", "--force"])
        self.assertEqual(code, 0, err)
        self.assertLess(events.index(("killing", "mgr-a")), events.index(("killed", "bld-1")))
        self.assertLess(events.index(("killed", "bld-1")), events.index(("killed", "mgr-a")))

    def test_flag_cli_role_and_team_scoping(self) -> None:
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "init"])[0], 0)
        for name in ("mgr-a", "mgr-b"):
            self.assertEqual(self._run_cli(["--repo", str(self.repo), "add", name, "--role", "manager", "--brief", name, "--no-wake"])[0], 0)
        with SwarmStore(self.db_path) as st:
            tok_a = str(st.get_worker_internal("mgr-a")["worker_token"])
            tok_b = str(st.get_worker_internal("mgr-b")["worker_token"])
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "add", "bld-a1", "--brief", "B1", "--no-wake"], env={"HIVE_WORKER_TOKEN": tok_a})[0], 0)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "add", "rev-a1", "--role", "reviewer", "--brief", "R1", "--no-wake"], env={"HIVE_WORKER_TOKEN": tok_a})[0], 0)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "add", "bld-b1", "--brief", "B2", "--no-wake"], env={"HIVE_WORKER_TOKEN": tok_b})[0], 0)
        with SwarmStore(self.db_path) as st:
            rev_tok = str(st.get_worker_internal("rev-a1")["worker_token"])
            bld_tok = str(st.get_worker_internal("bld-a1")["worker_token"])

        # Reviewer flags own-team sibling
        c, out, err = self._run_cli(
            [
                "--repo", str(self.repo), "flag", "bld-a1",
                "--severity", "blocker", "--file", "a.py", "--line-start", "5", "--line-end", "9",
                "--turn", "1", "--summary", "Missing guard", "--json",
            ],
            env={"HIVE_WORKER_TOKEN": rev_tok},
        )
        self.assertEqual(c, 0, err)
        self.assertEqual(json.loads(out)["severity"], "blocker")

        # Manager flags own child; denied on other team
        self.assertEqual(
            self._run_cli(["--repo", str(self.repo), "flag", "bld-a1", "--severity", "warn", "--summary", "Check"], env={"HIVE_WORKER_TOKEN": tok_a})[0],
            0,
        )
        self.assertEqual(
            self._run_cli(["--repo", str(self.repo), "flag", "bld-b1", "--severity", "warn", "--summary", "Cross"], env={"HIVE_WORKER_TOKEN": tok_a})[0],
            1,
        )

        # Reviewer denied on self and cross-team; builder denied even with forged HIVE_ROLE=reviewer (EDGE-4)
        self.assertEqual(
            self._run_cli(["--repo", str(self.repo), "flag", "rev-a1", "--severity", "note", "--summary", "Self"], env={"HIVE_WORKER_TOKEN": rev_tok})[0],
            1,
        )
        self.assertEqual(
            self._run_cli(["--repo", str(self.repo), "flag", "bld-b1", "--severity", "note", "--summary", "Cross"], env={"HIVE_WORKER_TOKEN": rev_tok})[0],
            1,
        )
        self.assertEqual(
            self._run_cli(["--repo", str(self.repo), "flag", "rev-a1", "--severity", "note", "--summary", "Leaf"], env={"HIVE_WORKER_TOKEN": bld_tok, "HIVE_ROLE": "reviewer"})[0],
            1,
        )

        # Coordinator can flag any worker
        self.assertEqual(
            self._run_cli(["--repo", str(self.repo), "flag", "bld-b1", "--severity", "note", "--summary", "Coord note"])[0],
            0,
        )

        # Coordinator-spawned reviewer (parent_worker=='') can flag coord-builder, NOT manager-owned builder
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "add", "coord-bld", "--brief", "CB", "--no-wake"])[0], 0)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "add", "coord-rev", "--role", "reviewer", "--brief", "CR", "--no-wake"])[0], 0)
        with SwarmStore(self.db_path) as st:
            crev_tok = str(st.get_worker_internal("coord-rev")["worker_token"])
        self.assertEqual(
            self._run_cli(["--repo", str(self.repo), "flag", "coord-bld", "--severity", "warn", "--summary", "Coord ok"], env={"HIVE_WORKER_TOKEN": crev_tok})[0],
            0,
        )
        self.assertEqual(
            self._run_cli(["--repo", str(self.repo), "flag", "bld-a1", "--severity", "warn", "--summary", "Mgr denied"], env={"HIVE_WORKER_TOKEN": crev_tok})[0],
            1,
        )

    def test_read_status_authz_and_live_supervisor_cascade_and_add_guards(self) -> None:
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "init"])[0], 0)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "add", "mgr-a", "--role", "manager", "--brief", "M", "--no-wake"])[0], 0)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "add", "other-w", "--brief", "O", "--no-wake"])[0], 0)
        with SwarmStore(self.db_path) as st:
            mgr_tok = str(st.get_worker_internal("mgr-a")["worker_token"])
            other_tok = str(st.get_worker_internal("other-w")["worker_token"])
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "add", "bld-a", "--brief", "B", "--no-wake"], env={"HIVE_WORKER_TOKEN": mgr_tok})[0], 0)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "add", "rev-a", "--role", "reviewer", "--brief", "R", "--no-wake"], env={"HIVE_WORKER_TOKEN": mgr_tok})[0], 0)
        with SwarmStore(self.db_path) as st:
            rev_tok = str(st.get_worker_internal("rev-a")["worker_token"])

        # read --status denied for leaf builder and reviewer; scoped for manager
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "read", "--status"], env={"HIVE_WORKER_TOKEN": other_tok})[0], 1)
        self.assertEqual(self._run_cli(["--repo", str(self.repo), "read", "--status"], env={"HIVE_WORKER_TOKEN": rev_tok})[0], 1)
        c, out, err = self._run_cli(["--repo", str(self.repo), "read", "--status", "--json"], env={"HIVE_WORKER_TOKEN": mgr_tok})
        self.assertEqual(c, 0, err)
        self.assertEqual({w["name"] for w in json.loads(out)["workers"]}, {"mgr-a", "bld-a", "rev-a"})

        # Symlink --allow-write into .hive fails closed before create_v2; killed-name reuse fails before create_v2
        (self.repo / "bad_link").symlink_to(self.repo / ".hive")
        with patch("hivectl.worktree.WorkspaceManager.create_v2") as mock_create:
            self.assertEqual(
                self._run_cli(["--repo", str(self.repo), "add", "sym-w", "--allow-write", "bad_link/x", "--brief", "S", "--no-wake"])[0],
                1,
            )
            mock_create.assert_not_called()
            self.assertEqual(self._run_cli(["--repo", str(self.repo), "kill", "other-w", "--force"])[0], 0)
            self.assertEqual(
                self._run_cli(["--repo", str(self.repo), "add", "other-w", "--workspace", "share", "--brief", "Reuse", "--no-wake"])[0],
                1,
            )
            mock_create.assert_not_called()

        # Live-supervisor --cascade: if mgr-a transitions to killed while children are killed, return cleanly
        orig_mark_killing = SwarmStore.mark_killing

        def _reap_mgr_during_cascade(st_self: SwarmStore, name: str, force: bool = False) -> dict[str, object]:
            res = orig_mark_killing(st_self, name, force=force)
            if name == "mgr-a":
                st_self.mark_killed("mgr-a")
            return res

        with patch.object(SwarmStore, "mark_killing", _reap_mgr_during_cascade):
            c, out, err = self._run_cli(["--repo", str(self.repo), "kill", "mgr-a", "--cascade", "--force", "--json"])
            self.assertEqual(c, 0, err)
            self.assertEqual(json.loads(out)["state"], "killed")

    def test_readonly_opens_dual_parent_parser_and_after_seq_cursor(self) -> None:
        # Post-subcommand --swarm / --repo / --json and subcommand precedence over root flags
        c, out, err = self._run_cli(["init", "--swarm", "demo", "--repo", str(self.repo), "--json"])
        self.assertEqual(c, 0, err)
        self.assertEqual(json.loads(out)["swarm_id"], "demo")
        self._run_cli(["add", "w1", "--brief", "hi", "--no-wake", "--swarm", "demo", "--repo", str(self.repo)])
        for i in range(2, 6):
            self._run_cli(["post", f"msg {i} @coordinator", "--no-wake", "--swarm", "demo", "--repo", str(self.repo)])

        # Subcommand --swarm wins over root --swarm
        c, out, err = self._run_cli(["--swarm", "wrong", "read", "--swarm", "demo", "--repo", str(self.repo), "--after-seq", "3", "--json"])
        self.assertEqual(c, 0, err)
        data = json.loads(out)
        self.assertEqual([m["seq"] for m in data["messages"]], [4, 5])
        self.assertEqual(data["next_since"], 5)
        self.assertEqual(data["head_seq"], 5)

        # Human read & wait print cursor footer; empty read preserves since
        c, out_h, err = self._run_cli(["read", "--swarm", "demo", "--repo", str(self.repo), "--after-seq", "3"])
        self.assertEqual(c, 0, err)
        self.assertIn("# cursor: next_since=5 head_seq=5", out_h)
        c, out_e, err = self._run_cli(["read", "--swarm", "demo", "--repo", str(self.repo), "--after-seq", "5", "--json"])
        self.assertEqual(c, 0, err)
        self.assertEqual(json.loads(out_e)["next_since"], 5)

        # Wait with --after-seq and mismatch/missing errors
        c, out_w, err = self._run_cli(["wait", "--swarm", "demo", "--repo", str(self.repo), "--for", "coordinator", "--after-seq", "5", "--timeout", "0"])
        self.assertEqual(c, 0, err)
        self.assertIn("# cursor: next_since=5 head_seq=5", out_w)
        self.assertEqual(self._run_cli(["read", "--swarm", "demo", "--repo", str(self.repo), "--since", "2", "--after-seq", "4"])[0], 1)
        self.assertEqual(self._run_cli(["wait", "--swarm", "demo", "--repo", str(self.repo), "--for", "coordinator", "--timeout", "0"])[0], 1)
        self.assertEqual(self._run_cli(["tail", "--swarm", "demo", "--repo", str(self.repo), "--since", "2", "--after-seq", "4"])[0], 1)

        # Read-only commands open SwarmStore(..., readonly=True)
        ro_calls: list[bool] = []
        orig_init = SwarmStore.__init__

        def _spy_init(st_self: SwarmStore, db_path: Path | str, readonly: bool = False, *a: object, **kw: object) -> None:
            ro_calls.append(bool(readonly))
            orig_init(st_self, db_path, readonly=readonly, *a, **kw)  # type: ignore[misc]

        with patch.object(SwarmStore, "__init__", _spy_init):
            for argv in (
                ["status", "--swarm", "demo", "--repo", str(self.repo), "--json"],
                ["read", "--swarm", "demo", "--repo", str(self.repo), "--after-seq", "4", "--json"],
                ["wait", "--swarm", "demo", "--repo", str(self.repo), "--for", "coordinator", "--after-seq", "5", "--timeout", "0", "--json"],
                ["tail", "--swarm", "demo", "--repo", str(self.repo), "--after-seq", "4"],
                ["inspect", "w1", "--swarm", "demo", "--repo", str(self.repo), "--json"],
            ):
                ro_calls.clear()
                c, _, err = self._run_cli(argv)
                self.assertEqual(c, 0, f"{argv}: {err}")
                self.assertTrue(ro_calls and all(ro_calls), f"Expected readonly=True for {argv}, got {ro_calls}")

    def test_migrate_db_subcommand_and_session_start_hook(self) -> None:
        import sqlite3

        # Absent .hive/ exits 0 cleanly (quiet stdout when non-JSON)
        c, out, err = self._run_cli(["migrate-db", "--cwd", str(self.repo)])
        self.assertEqual(c, 0, err)
        self.assertEqual(out.strip(), "")

        # Seed a v3 DB, a busy v3 DB, and a corrupt DB
        self._run_cli(["init", "--swarm", "s_ok", "--repo", str(self.repo)])
        self._run_cli(["init", "--swarm", "s_busy", "--repo", str(self.repo)])
        for sid in ("s_ok", "s_busy"):
            conn = sqlite3.connect(str(self.repo / ".hive" / sid / "board.db"))
            conn.execute("PRAGMA user_version = 3")
            conn.commit()
            conn.close()
        corrupt_dir = self.repo / ".hive" / "s_bad"
        corrupt_dir.mkdir(parents=True, exist_ok=True)
        (corrupt_dir / "board.db").write_bytes(b"not a sqlite database")

        # Hold write lock on s_busy so it is skipped_busy
        busy_conn = sqlite3.connect(str(self.repo / ".hive" / "s_busy" / "board.db"), isolation_level=None)
        busy_conn.execute("BEGIN EXCLUSIVE")
        try:
            c, out, err = self._run_cli(["migrate-db", "--cwd", str(self.repo), "--busy-timeout-ms", "50", "--json"])
            self.assertEqual(c, 1)
            res = json.loads(out)
            self.assertEqual(res["migrated"], ["s_ok"])
            self.assertEqual(res["skipped_busy"], ["s_busy"])
            self.assertEqual([f["swarm"] for f in res["failed"]], ["s_bad"])
            self.assertIn("s_bad", err)

            # --best-effort exits 0 even with corrupt DB (for SessionStart hook)
            c2, out2, err2 = self._run_cli(["migrate-db", "--cwd", str(self.repo), "--busy-timeout-ms", "50", "--best-effort", "--json"])
            self.assertEqual(c2, 0)
            self.assertEqual(json.loads(out2)["skipped_current"], ["s_ok"])
            self.assertIn("s_bad", err2)
        finally:
            busy_conn.execute("ROLLBACK")
            busy_conn.close()

        # Verify hooks.json structure & command
        hooks_path = Path(__file__).resolve().parents[2] / "hooks" / "hooks.json"
        hooks_data = json.loads(hooks_path.read_text(encoding="utf-8"))
        entries = hooks_data["hooks"]["SessionStart"][0]["hooks"]
        self.assertEqual(entries[0]["type"], "command")
        self.assertIn('hivectl" migrate-db --cwd "$PWD" --busy-timeout-ms 1500', entries[0]["command"])
        self.assertEqual(entries[0]["timeout"], 5)

        # --best-effort exits 0 cleanly even under invalid --repo/--cwd or HIVE_WORKER_TOKEN
        c_bad, _, _ = self._run_cli(["migrate-db", "--repo", str(self.repo / "no-such-dir"), "--best-effort"])
        self.assertEqual(c_bad, 0)
        c_wrk, _, _ = self._run_cli(
            ["migrate-db", "--cwd", str(self.repo), "--best-effort"],
            env={"HIVE_WORKER_TOKEN": "tok-dummy"},
        )
        self.assertEqual(c_wrk, 0)
        c_wrk_strict, _, _ = self._run_cli(
            ["migrate-db", "--cwd", str(self.repo)],
            env={"HIVE_WORKER_TOKEN": "tok-dummy"},
        )
        self.assertEqual(c_wrk_strict, 1)

    def test_preset_capacity_admission_inherit_branch_and_single_reaper_kill(self) -> None:
        from hivectl.capacity import AdmissionResult, CapacityProfile, list_known_swarm_dbs

        # 1. config --preset single-vendor / claude-only & host capacity in config --show + status
        self._run_cli(["config", "--set", "runners.codex.enabled=true"])
        c, out, err = self._run_cli(["config", "--preset", "claude-only", "--show", "--json", "--repo", str(self.repo)])
        self.assertEqual(c, 0, err)
        cfg_shown = json.loads(out)
        self.assertEqual(cfg_shown["review_policy"], "same-family-ok")
        self.assertEqual(cfg_shown["default_runner"], "claude")
        self.assertFalse(cfg_shown["runners"]["codex"]["enabled"])
        self.assertIn("host_capacity", cfg_shown)
        cfg_file = self.home / ".config" / "ai-plugins" / "config.json"
        self.assertEqual(cfg_file.stat().st_mode & 0o777, 0o600)

        c, out_h, err = self._run_cli(["config", "--show", "--repo", str(self.repo)])
        self.assertEqual(c, 0, err)
        self.assertIn("Host capacity:", out_h)

        # 2. init defaults --max-concurrent to profile.recommended and registers board.db
        fake_prof = CapacityProfile(8, 12.0, 40.0, 1, 4, 3, 12)
        with patch("hivectl.cli.profile_capacity", return_value=fake_prof):
            c, out, err = self._run_cli(["init", "--repo", str(self.repo), "--json"])
            self.assertEqual(c, 0, err)
            self.assertEqual(json.loads(out)["max_concurrent"], 3)
        self.assertIn(self.db_path.resolve(), list_known_swarm_dbs())

        c, out_st, err = self._run_cli(["status", "--repo", str(self.repo)])
        self.assertEqual(c, 0, err)
        self.assertIn("capacity: [1..", out_st)

        # 3. add: soft warning, hard refusal pre-WT with --force-capacity hint, override, role_max_turns, inherit --branch base_sha
        soft_adm = AdmissionResult(True, ("low available RAM: 3.50 GiB (< 4.0 GiB)",), "", fake_prof, 0, 4, 0, 12)
        with patch("hivectl.cli.check_admission", return_value=soft_adm):
            c, out, err = self._run_cli([
                "add", "mgr1", "--role", "manager", "--brief", "lead", "--workspace", "inherit",
                "--branch", "feat/demo", "--no-wake", "--repo", str(self.repo), "--json",
            ])
        self.assertEqual(c, 0, err)
        self.assertIn("low available RAM", err)
        w_mgr = json.loads(out)
        self.assertEqual(w_mgr["max_turns"], 100)
        self.assertEqual(w_mgr["branch_name"], "feat/demo")
        head_sha = _git(self.repo, "rev-parse", "HEAD").stdout.strip()
        self.assertEqual(w_mgr["base_sha"], head_sha)

        hard_adm = AdmissionResult(False, (), "available RAM 1.00 GiB < 2.0 GiB minimum (pass --force-capacity to override)", fake_prof, 0, 4, 0, 12)
        with patch("hivectl.cli.check_admission", return_value=hard_adm):
            c, _, err = self._run_cli(["add", "wblocked", "--brief", "b", "--workspace", "share", "--no-wake", "--repo", str(self.repo)])
        self.assertEqual(c, 1)
        self.assertIn("--force-capacity", err)
        self.assertFalse((self.swarm_dir / "worktrees" / "wblocked").exists())

        forced_adm = AdmissionResult(True, ("low available RAM: 1.00 GiB (< 4.0 GiB)",), "", fake_prof, 0, 4, 0, 12)
        with patch("hivectl.cli.check_admission", return_value=forced_adm):
            c, out, err = self._run_cli([
                "add", "wforced", "--brief", "b", "--workspace", "share", "--force-capacity",
                "--no-wake", "--repo", str(self.repo), "--json",
            ])
        self.assertEqual(c, 0, err)
        self.assertEqual(json.loads(out)["name"], "wforced")

        # 4. kill --force persists kill_force=1 when locked, and reaps dead killing row via reap_killing_once when unlocked
        lock_f = open(self.swarm_dir / "supervisor.lock", "a+", encoding="utf-8")
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with patch("hivectl.cli._safe_ensure_supervisor", return_value=None):
                c, _, err = self._run_cli(["kill", "wforced", "--force", "--timeout", "0.05", "--repo", str(self.repo)])
            self.assertEqual(c, 1)
            with SwarmStore(self.db_path, readonly=True) as st:
                w_row = st.get_worker("wforced")
                assert w_row is not None
                self.assertEqual(w_row["state"], "killing")
                self.assertEqual(w_row["kill_force"], 1)
        finally:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
            lock_f.close()

        # Supervisor exited leaving wforced in killing -> unlocked kill reaps cleanly via reap_killing_once
        c, out, err = self._run_cli(["kill", "wforced", "--force", "--repo", str(self.repo), "--json"])
        self.assertEqual(c, 0, err)
        self.assertEqual(json.loads(out)["state"], "killed")
        self.assertFalse((self.swarm_dir / "worktrees" / "wforced").exists())


if __name__ == "__main__":
    unittest.main()
