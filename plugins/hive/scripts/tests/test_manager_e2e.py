"""End-to-end tests for Manager-Led Parallel Teams, D4 role wiring, non-supervisor pre-kill capture, and --cascade ordering."""
from __future__ import annotations

import http.client
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hivectl import cli, mcp_server
from hivectl.adapters import BaseAdapter, TurnRequest, TurnResult
from hivectl.store import SwarmStore
from hivectl.supervisor import run_supervisor_loop
from hivectl.ui import create_ui_server
from hivectl.worktree import WorkspaceManager


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _init_repo(root: Path) -> None:
    _git(root, "init", "-b", "main")
    (root / "README.md").write_text("init\n", encoding="utf-8")
    _git(root, "add", "README.md")
    _git(root, "commit", "-m", "init")


def _run_cli(argv: list[str], *, env_extra: dict[str, str] | None = None) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, env_extra or {}, clear=False):
        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            try:
                rc = cli.main(argv)
            except SystemExit as exc:
                rc = int(exc.code) if isinstance(exc.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


class _DummyProc:
    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.stdout = io.BytesIO(b"")
        self.stderr = io.BytesIO(b"")

    def poll(self) -> int:
        return 0


class _E2EAdapter(BaseAdapter):
    """Fake adapter recording TurnRequest.role and driving real git/CLI actions per worker."""

    def __init__(self, repo_root: Path, recorded_roles: dict[str, list[str]], actions: dict[str, Any]) -> None:
        self.repo_root = repo_root
        self.recorded_roles = recorded_roles
        self.actions = actions
        self._next_pid = 90000

    def build_command(self, req: TurnRequest) -> list[str]:
        return ["echo", req.worker_name]

    def start_turn(self, req: TurnRequest) -> Any:
        self.recorded_roles.setdefault(req.worker_name, []).append(req.role)
        fn = self.actions.get(req.worker_name)
        if fn is not None:
            fn(req)
        self._next_pid += 1
        return _DummyProc(self._next_pid)

    def parse_stream_line(self, line: str) -> list[Any]:
        return []

    def collect_turn(self, proc: Any, req: TurnRequest, *, timed_out: bool = False) -> TurnResult:
        return TurnResult(exit_code=0, session_id=f"sid-{req.worker_name}", output_text="ok", error_text="", timed_out=False)

    def cleanup_turn(self, proc: Any) -> None:
        return None


class TestManagerE2E(unittest.TestCase):
    def setUp(self) -> None:
        self._env_patch = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": "/dev/null"})
        self._env_patch.start()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        _init_repo(self.root)
        self.swarm_dir = self.root / ".hive" / "default"
        self.db_path = self.swarm_dir / "board.db"
        self.store = SwarmStore(self.db_path)
        self.store.init_swarm("default", str(self.root), max_concurrent=2, max_turns=10)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()
        self._env_patch.stop()

    def _ui_get(self, port: int, path: str) -> tuple[int, dict[str, Any]]:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
        try:
            conn.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode("utf-8"))
        finally:
            conn.close()

    def test_manager_led_team_role_wiring_flag_capture_and_ui_review(self) -> None:
        """CUJ-2, BR-1..BR-4, D4, T1: manager spawns builder+reviewer, D4 passes role, flag+capture+UI work."""
        with mock.patch("hivectl.cli.preflight_runner"), mock.patch("hivectl.cli._wake_supervisor_best_effort"):
            rc, _, err = _run_cli([
                "--repo", str(self.root), "--swarm", "default", "--json",
                "add", "mgr-a", "--brief", "Lead team A", "--role", "manager", "--workspace", "inherit",
            ])
            self.assertEqual(rc, 0, err)

            recorded_roles: dict[str, list[str]] = {}
            mgr_done = {"ran": False}

            def mgr_action(req: TurnRequest) -> None:
                if mgr_done["ran"]:
                    return
                mgr_done["ran"] = True
                env = {"HIVE_WORKER_TOKEN": req.worker_token, "HIVE_AGENT": req.worker_name}
                rc1, _, e1 = _run_cli([
                    "--repo", str(self.root), "--swarm", "default", "--json",
                    "add", "bld-1", "--brief", "Implement app.py", "--role", "builder", "--workspace", "share",
                ], env_extra=env)
                self.assertEqual(rc1, 0, e1)
                rc2, _, e2 = _run_cli([
                    "--repo", str(self.root), "--swarm", "default", "--json",
                    "add", "rev-1", "--brief", "Review bld-1", "--role", "reviewer", "--workspace", "inherit",
                ], env_extra=env)
                self.assertEqual(rc2, 0, e2)

            def bld_action(req: TurnRequest) -> None:
                wt = Path(req.workspace_path)
                (wt / "app.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
                _git(wt, "add", "app.py")
                _git(wt, "commit", "-m", "add app.py")

            def rev_action(req: TurnRequest) -> None:
                env = {"HIVE_WORKER_TOKEN": req.worker_token, "HIVE_AGENT": req.worker_name}
                rc_f, _, e_f = _run_cli([
                    "--repo", str(self.root), "--swarm", "default", "--json",
                    "flag", "bld-1", "--severity", "blocker", "--file", "app.py",
                    "--line-start", "1", "--line-end", "2", "--summary", "Needs docstring",
                ], env_extra=env)
                self.assertEqual(rc_f, 0, e_f)

            adapter = _E2EAdapter(self.root, recorded_roles, {"mgr-a": mgr_action, "bld-1": bld_action, "rev-1": rev_action})
            with mock.patch("hivectl.supervisor._signal_pgid"), mock.patch("hivectl.supervisor._reap_zombie_pid"):
                run_supervisor_loop(
                    self.swarm_dir,
                    adapter_factory=lambda _runner: adapter,
                    tick_sec=0.01,
                    idle_timeout_sec=0.1,
                )

        self.assertEqual(recorded_roles.get("mgr-a"), ["manager"])
        self.assertEqual(recorded_roles.get("bld-1"), ["builder"])
        self.assertEqual(recorded_roles.get("rev-1"), ["reviewer"])
        self.assertEqual(self.store.get_worker("bld-1")["parent_worker"], "mgr-a")
        self.assertEqual(self.store.get_worker("rev-1")["parent_worker"], "mgr-a")

        self.assertEqual(self.store.list_review_snapshots("rev-1"), [])
        snaps = self.store.list_review_snapshots("bld-1")
        self.assertEqual(len(snaps), 1)
        diff_file = self.swarm_dir / snaps[0]["diff_relpath"]
        self.assertTrue(diff_file.is_file())
        self.assertEqual(stat.S_IMODE(diff_file.stat().st_mode), 0o600)

        srv = create_ui_server(self.swarm_dir, token="tok-e2e")
        t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        try:
            st1, body1 = self._ui_get(srv.server_port, "/api/reviews?flagged_only=1&token=tok-e2e")
            self.assertEqual(st1, 200)
            self.assertEqual([w["name"] for w in body1["workers"]], ["bld-1"])
            self.assertEqual(body1["workers"][0]["parent_worker"], "mgr-a")
            self.assertEqual(body1["workers"][0]["flag_counts"]["blocker"], 1)

            st2, body2 = self._ui_get(srv.server_port, "/api/reviews/bld-1/diff?flagged_only=1&token=tok-e2e")
            self.assertEqual(st2, 200)
            self.assertIn("app.py", body2["diff"])
            self.assertIn("def greet", body2["diff"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_nonsupervisor_prekill_capture_cli_and_mcp(self) -> None:
        """RISK-2, INV-5, CUJ-4: non-supervisor CLI & MCP kill capture share diff before wm.remove()."""
        wm = WorkspaceManager()
        created: list[tuple[str, Path, str]] = []
        for wname, fname in (("bld-cli", "cli_feat.py"), ("bld-mcp", "mcp_feat.py")):
            wt, branch, b_owned = wm.create_v2(self.root, self.swarm_dir, wname, "share", swarm_id="default")
            base_sha = _git(wt, "rev-parse", "--verify", "HEAD")
            self.store.add_worker(
                wname, f"Build {fname}", workspace_mode="share", workspace_path=str(wt),
                branch_name=branch, branch_owned=int(b_owned), base_sha=base_sha,
            )
            (wt / fname).write_text(f"# {wname}\nx = 1\n", encoding="utf-8")
            _git(wt, "add", fname)
            _git(wt, "commit", "-m", f"add {fname}")
            created.append((wname, wt, branch))

        rc, _, err = _run_cli(["--repo", str(self.root), "--swarm", "default", "--json", "kill", "bld-cli", "--force"])
        self.assertEqual(rc, 0, err)

        ctx = mcp_server._Ctx(repo_root=self.root, swarm_id="default", swarm_dir=self.swarm_dir, role="coordinator", agent="coordinator", token="")
        res_mcp = mcp_server._kill_worker(ctx, self.store, "bld-mcp", force=True, timeout=5.0, cascade=False)
        self.assertEqual(res_mcp["state"], "killed")

        for wname, wt, branch in created:
            self.assertFalse(wt.exists(), f"worktree {wt} should be removed after kill")
            self.assertEqual(self.store.get_worker(wname)["state"], "killed")
            snaps = self.store.list_review_snapshots(wname)
            self.assertEqual(len(snaps), 1)
            diff_file = self.swarm_dir / snaps[0]["diff_relpath"]
            self.assertTrue(diff_file.is_file())
            self.assertEqual(stat.S_IMODE(diff_file.stat().st_mode), 0o600)
            branches = _git(self.root, "branch", "--list", branch)
            self.assertEqual(branches, "")

        srv = create_ui_server(self.swarm_dir, token="tok-prekill")
        t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        try:
            st, reviews = self._ui_get(srv.server_port, "/api/reviews?token=tok-prekill")
            self.assertEqual(st, 200)
            self.assertEqual({w["name"] for w in reviews["workers"]}, {"bld-cli", "bld-mcp"})
            for wname, expected_file in (("bld-cli", "cli_feat.py"), ("bld-mcp", "mcp_feat.py")):
                st_d, diff_body = self._ui_get(srv.server_port, f"/api/reviews/{wname}/diff?token=tok-prekill")
                self.assertEqual(st_d, 200)
                self.assertIn(expected_file, diff_body["diff"])
        finally:
            srv.shutdown()
            srv.server_close()

        # Best-effort: git/capture failure must not block kill
        wt_err, br_err, bo_err = wm.create_v2(self.root, self.swarm_dir, "bld-err", "share", swarm_id="default")
        self.store.add_worker(
            "bld-err", "Fail capture", workspace_mode="share", workspace_path=str(wt_err),
            branch_name=br_err, branch_owned=int(bo_err), base_sha=_git(wt_err, "rev-parse", "HEAD"),
        )
        with mock.patch("hivectl.supervisor.capture_worker_review", side_effect=OSError("git boom")):
            rc_e, _, err_e = _run_cli(["--repo", str(self.root), "--swarm", "default", "--json", "kill", "bld-err", "--force"])
        self.assertEqual(rc_e, 0, err_e)
        self.assertEqual(self.store.get_worker("bld-err")["state"], "killed")

    def test_cascade_kill_ordering_and_concurrent_add_race(self) -> None:
        """INV-3, EDGE-2: --cascade marks mgr-a killing first (blocking concurrent add), captures child before removal."""
        self.store.add_worker("mgr-a", "Manager A", role="manager", workspace_mode="inherit", workspace_path=str(self.root))
        wm = WorkspaceManager()
        wt, branch, b_owned = wm.create_v2(self.root, self.swarm_dir, "bld-1", "share", swarm_id="default")
        self.store.add_worker(
            "bld-1", "Child builder", parent_worker="mgr-a", role="builder",
            workspace_mode="share", workspace_path=str(wt), branch_name=branch,
            branch_owned=int(b_owned), base_sha=_git(wt, "rev-parse", "HEAD"),
        )
        (wt / "child.py").write_text("val = 42\n", encoding="utf-8")
        _git(wt, "add", "child.py")
        _git(wt, "commit", "-m", "child commit")

        with self.assertRaises(RuntimeError):
            cli._handle_kill(self.store, self.swarm_dir, "mgr-a", force=True, timeout=5.0, cascade=False)

        events: list[str] = []
        orig_capture = cli._capture_review_best_effort

        def spy_capture(st: SwarmStore, repo_root: Path | str, hive_dir: Path | str, name: str, turn_no: int) -> None:
            mgr_state = st.get_worker("mgr-a")["state"]
            events.append(f"capture:{name}:mgr={mgr_state}")
            # Concurrent add under killing mgr-a must fail closed (INV-3)
            with self.assertRaises(ValueError):
                st.add_worker("bld-race", "Should fail", parent_worker="mgr-a", role="builder")
            orig_capture(st, repo_root, hive_dir, name, turn_no)

        with mock.patch.object(cli, "_capture_review_best_effort", side_effect=spy_capture):
            res = cli._handle_kill(self.store, self.swarm_dir, "mgr-a", force=True, timeout=5.0, cascade=True)

        self.assertEqual(res["state"], "killed")
        self.assertEqual(self.store.get_worker("bld-1")["state"], "killed")
        self.assertEqual(events, ["capture:bld-1:mgr=killing"])
        self.assertFalse(wt.exists())
        snaps = self.store.list_review_snapshots("bld-1")
        self.assertEqual(len(snaps), 1)
        self.assertIn("child.py", (self.swarm_dir / snaps[0]["diff_relpath"]).read_text(encoding="utf-8"))

    def test_diff_mnemonic_prefix_global_config_regression(self) -> None:
        """diff.mnemonicPrefix=true in host git config must not break a/b headers or flagged_only=1 UI filtering."""
        wm = WorkspaceManager()
        wt, branch, b_owned = wm.create_v2(self.root, self.swarm_dir, "bld-mp", "share", swarm_id="default")
        self.store.add_worker(
            "bld-mp", "Mnemonic prefix test", role="builder", workspace_mode="share",
            workspace_path=str(wt), branch_name=branch, branch_owned=int(b_owned),
            base_sha=_git(wt, "rev-parse", "HEAD"),
        )
        (wt / "mp.py").write_text("x = 1\n", encoding="utf-8")
        _git(wt, "add", "mp.py")
        _git(wt, "commit", "-m", "add mp.py")
        self.store.add_review_flag("bld-mp", "coordinator", severity="warn", file_path="mp.py", line_start=1, line_end=1, summary="check")

        env_override = {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "diff.mnemonicPrefix",
            "GIT_CONFIG_VALUE_0": "true",
        }
        with mock.patch.dict(os.environ, env_override, clear=False):
            os.environ.pop("GIT_CONFIG_GLOBAL", None)
            rc, _, err = _run_cli(["--repo", str(self.root), "--swarm", "default", "--json", "kill", "bld-mp", "--force"])
        self.assertEqual(rc, 0, err)

        snaps = self.store.list_review_snapshots("bld-mp")
        self.assertEqual(len(snaps), 1)
        raw_diff = (self.swarm_dir / snaps[0]["diff_relpath"]).read_text(encoding="utf-8")
        self.assertTrue(raw_diff.startswith("diff --git a/mp.py b/mp.py"), raw_diff)

        srv = create_ui_server(self.swarm_dir, token="tok-mp")
        t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        try:
            st, body = self._ui_get(srv.server_port, "/api/reviews/bld-mp/diff?flagged_only=1&token=tok-mp")
            self.assertEqual(st, 200)
            self.assertIn("mp.py", body["diff"])
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
