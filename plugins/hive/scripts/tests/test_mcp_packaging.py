from __future__ import annotations

import ast
import io
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hivectl import SwarmStore  # noqa: E402
from hivectl import mcp_server  # noqa: E402
from hivectl.adapters import RUNNER_TEMPLATES  # noqa: E402
from hivectl.mcp_server import serve_stdio  # noqa: E402

SCRIPTS = Path(__file__).resolve().parents[1]
LAUNCHER = SCRIPTS / "bin" / "hivectl"


def git_repo(tmp: Path) -> Path:
    repo = tmp / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", str(repo),
                    "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    return repo


def make_env(tmp: Path, **extra: str) -> dict[str, str]:
    fakebin = tmp / "fakebin"
    fakebin.mkdir(exist_ok=True)
    stub = fakebin / "claude"
    if not stub.exists():
        stub.write_text('#!/bin/sh\necho \'{"session_id":"sid-stub","result":"ok"}\'\nexit 0\n')
        stub.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SWARMCTL_", "HIVE_"))}
    env.update(HOME=str(tmp), PATH=f"{fakebin}{os.pathsep}{env.get('PATH', '')}")
    env.update(extra)
    return env


def kill_stray(tmp: Path) -> None:
    me = os.getpid()
    for p in Path("/proc").iterdir():
        if not p.name.isdigit() or int(p.name) == me:
            continue
        try:
            cmd = (p / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if str(tmp) in cmd:
            try:
                os.kill(int(p.name), signal.SIGKILL)
            except OSError:
                pass


def req(i: int, method: str, params: dict | None = None) -> dict:
    d: dict = {"jsonrpc": "2.0", "id": i, "method": method}
    if params is not None:
        d["params"] = params
    return d


def call(i: int, name: str, args: dict | None = None) -> dict:
    return req(i, "tools/call", {"name": name, "arguments": args or {}})


def run_direct(swarm_dir: Path, lines, role: str = "coordinator", agent: str | None = None, env: dict | None = None) -> list[dict]:
    """Run serve_stdio on injected streams; `lines` items are dicts or raw strings (or a generator)."""
    def gen():
        for item in lines:
            yield (item if isinstance(item, str) else json.dumps(item)) + "\n"
    out = io.StringIO()
    with mock.patch.dict(os.environ, env or {}, clear=False):
        for k in list(os.environ):
            if k.startswith(("SWARMCTL_", "HIVE_")) and k not in (env or {}):
                del os.environ[k]
        rc = serve_stdio(swarm_dir, agent, role, stdin=gen(), stdout=out)
    assert rc == 0
    return [json.loads(x) for x in out.getvalue().splitlines()]


def payload(resp: dict):
    return json.loads(resp["result"]["content"][0]["text"])


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name).resolve()
        self.repo = git_repo(self.tmp)
        self.sdir = self.repo / ".hive" / "default"
        self.procs: list[subprocess.Popen] = []
        self.env = make_env(self.tmp)
        self._env_patch = mock.patch.dict(os.environ, self.env, clear=True)
        self._env_patch.start()
        self.wake = mock.patch.object(mcp_server, "ensure_supervisor", return_value=None)
        self.wake_mock = self.wake.start()

    def tearDown(self) -> None:
        self.wake.stop()
        self._env_patch.stop()
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait(timeout=5)
            for s in (p.stdin, p.stdout, p.stderr):
                if s:
                    s.close()
        kill_stray(self.tmp)
        self._td.cleanup()

    def init_store(self) -> None:
        with SwarmStore(self.sdir / "board.db") as st:
            st.init_swarm("default", str(self.repo))


class TestMcpSubprocessCUJ5(_Base):
    def setUp(self) -> None:
        super().setUp()
        self.wake.stop()  # real supervisor wake, but with fake claude on PATH
        self.wake = mock.patch.object(mcp_server, "ensure_supervisor", return_value=None)
        self.env = make_env(self.tmp)

    def spawn(self, *args: str, env: dict | None = None) -> subprocess.Popen:
        p = subprocess.Popen([sys.executable, str(LAUNCHER), "--repo", str(self.repo), *args], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env or self.env)
        self.procs.append(p)
        return p

    def rpc(self, p: subprocess.Popen, obj: dict) -> dict:
        p.stdin.write(json.dumps(obj) + "\n")
        p.stdin.flush()
        timer = threading.Timer(15, p.kill)
        timer.start()
        try:
            line = p.stdout.readline()
        finally:
            timer.cancel()
        self.assertTrue(line, "no response line")
        self.lines.append(line)
        return json.loads(line)

    def test_initialize_ping_list_and_no_output_for_notification(self) -> None:
        self.lines: list[str] = []
        p = self.spawn("mcp")
        r = self.rpc(p, req(1, "initialize", {"protocolVersion": "2025-03-26"}))
        self.assertEqual(r["result"]["serverInfo"]["name"], "hive")
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        p.stdin.flush()
        self.assertEqual(self.rpc(p, req(2, "ping"))["result"], {})  # next line is ping => notification emitted nothing
        tools = self.rpc(p, req(3, "tools/list"))["result"]["tools"]
        self.assertEqual({t["name"] for t in tools}, {"swarm", "post_message", "read_board", "swarm_wait", "flag_review"})
        for t in tools:
            self.assertIs(t["inputSchema"]["additionalProperties"], False)
        p.stdin.close()
        self.assertEqual(p.wait(timeout=10), 0)

    def test_full_tool_flow_envelopes(self) -> None:
        self.lines = []
        p = self.spawn("mcp")
        def tool(i, name, args):
            r = self.rpc(p, call(i, name, args))
            self.assertEqual(r["jsonrpc"], "2.0")
            self.assertEqual(r["result"]["content"][0]["type"], "text")
            self.assertIs(r["result"]["isError"], False, r)
            return payload(r)
        self.assertEqual(tool(1, "swarm", {"action": "models"})["default_runner"], "claude")
        self.assertEqual(tool(2, "swarm", {"action": "title", "title": "T"})["title"], "T")
        w = tool(3, "swarm", {"action": "add", "name": "w1", "brief": "do thing"})
        self.assertEqual(w["name"], "w1")
        self.assertNotIn("worker_token", w)
        st = tool(4, "swarm", {"action": "status"})
        self.assertEqual([x["name"] for x in st["workers"]], ["w1"])
        # let the stub-backed worker finish its turn so `model` is permitted
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if tool(5, "swarm", {"action": "status"})["workers"][0]["state"] in ("waiting", "stopped"):
                break
            time.sleep(0.1)
        self.assertEqual(tool(6, "swarm", {"action": "model", "name": "w1", "model": "opus"})["model"], "opus")
        posted = tool(7, "post_message", {"text": "hello @w1"})
        self.assertEqual(posted["sender"], "coordinator")
        board = tool(8, "read_board", {})
        self.assertGreaterEqual(len(board["messages"]), 2)
        head = board["head_seq"]
        # swarm_wait wake <= 500ms after a mention is posted by another process
        done: dict = {}
        def poster() -> None:
            time.sleep(0.2)
            subprocess.run([sys.executable, str(LAUNCHER), "--repo", str(self.repo), "post", "--as", "human",
                            "--no-wake", "@coordinator hi"], env=self.env, check=True, capture_output=True, timeout=30)
            done["t"] = time.monotonic()
        th = threading.Thread(target=poster)
        th.start()
        res = tool(9, "swarm_wait", {"since": head, "timeout_sec": 20})
        t_resp = time.monotonic()
        th.join()
        self.assertFalse(res["timed_out"])
        self.assertLess(t_resp - done["t"], 0.7)
        killed = tool(10, "swarm", {"action": "kill", "name": "w1"})
        self.assertEqual(killed["state"], "killed")
        for line in self.lines:
            self.assertEqual(json.loads(line)["jsonrpc"], "2.0")
            self.assertNotIn("worker_token", line)
        p.stdin.close()
        self.assertEqual(p.wait(timeout=10), 0)

    def test_stdout_not_polluted_by_children(self) -> None:
        self.lines = []
        p = self.spawn("mcp")
        r = self.rpc(p, call(1, "swarm", {"action": "add", "name": "w2", "brief": "x", "workspace": "share"}))
        self.assertIs(r["result"]["isError"], False, r)
        p.stdin.close()
        out = p.stdout.read()
        self.assertEqual(p.wait(timeout=10), 0)
        for line in out.splitlines():
            json.loads(line)


class TestMcpProtocolEdge5(_Base):
    def one(self, obj, **kw) -> dict:
        return run_direct(self.sdir, [obj], **kw)[0]

    def test_parse_error_32700(self) -> None:
        r = self.one("{not json")
        self.assertEqual((r["error"]["code"], r["id"]), (-32700, None))

    def test_invalid_request_32600_variants(self) -> None:
        cases = ["[1]", '"x"', '{"jsonrpc":"1.0","id":1,"method":"ping"}', '{"jsonrpc":"2.0","id":1}',
                 '{"jsonrpc":"2.0","id":null,"method":"ping"}', '{"jsonrpc":"2.0","id":true,"method":"ping"}',
                 '{"jsonrpc":"2.0","id":[],"method":"ping"}', '{"jsonrpc":"2.0","id":1,"method":5}']
        out = run_direct(self.sdir, cases)
        self.assertEqual([o["error"]["code"] for o in out], [-32600] * len(cases))
        self.assertIsNone(out[4]["id"])
        self.assertEqual(out[3]["id"], 1)

    def test_unknown_method_32601(self) -> None:
        self.assertEqual(self.one(req(1, "nope"))["error"]["code"], -32601)

    def test_inbound_response_ignored(self) -> None:
        out = run_direct(self.sdir, [{"jsonrpc": "2.0", "id": 9, "result": {}}, {"jsonrpc": "2.0", "id": 9, "error": {"code": 1, "message": "x"}},
                                     "", "   ", req(1, "ping")])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["id"], 1)

    def test_unknown_tool_and_unknown_arg_32602(self) -> None:
        out = run_direct(self.sdir, [call(1, "bogus"), call(2, "read_board", {"nope": 1}), call(3, "swarm", {"action": "zzz"}),
                                     req(4, "tools/call", {"name": 5}), req(5, "tools/call", {"name": "swarm", "arguments": []})])
        self.assertEqual([o["error"]["code"] for o in out], [-32602] * 5)

    def test_bool_as_int_32602(self) -> None:
        out = run_direct(self.sdir, [call(1, "read_board", {"limit": True}), call(2, "swarm_wait", {"since": True}),
                                     call(3, "swarm_wait", {"since": 0, "timeout_sec": True}), call(4, "read_board", {"since": -1})])
        self.assertEqual([o["error"]["code"] for o in out], [-32602] * 4)

    def test_model_on_working_and_killed_32602(self) -> None:
        self.init_store()
        with SwarmStore(self.sdir / "board.db") as st:
            st.add_worker("a", "go")
            st.add_worker("b", "go")
        db = sqlite3.connect(self.sdir / "board.db")
        db.execute("UPDATE workers SET state='working' WHERE name='a'")
        db.execute("UPDATE workers SET state='killed' WHERE name='b'")
        db.commit()
        db.close()
        out = run_direct(self.sdir, [call(1, "swarm", {"action": "model", "name": "a", "model": "opus"}),
                                     call(2, "swarm", {"action": "model", "name": "b", "model": "opus"}),
                                     call(3, "swarm", {"action": "model", "name": "ghost", "model": "opus"})])
        self.assertEqual([o["error"]["code"] for o in out], [-32602] * 3)

    def test_swarm_wait_timeout_absent_db(self) -> None:
        self.wake_mock.reset_mock()
        r = self.one(call(1, "swarm_wait", {"since": 7, "timeout_sec": 0.2}))
        self.assertEqual(payload(r), {"messages": [], "timed_out": True, "head_seq": 7, "next_since": 7})
        self.assertFalse((self.repo / ".hive").exists())
        self.wake_mock.assert_not_called()

    def test_absent_db_status_and_read_do_not_create_swarm_dir(self) -> None:
        out = run_direct(self.sdir, [call(1, "swarm", {"action": "status"}), call(2, "read_board", {}), call(3, "read_board", {"status": True}),
                                     call(4, "swarm", {"action": "kill", "name": "x"})])
        st0 = payload(out[0])
        self.assertEqual({k: st0[k] for k in ("swarm_id", "title", "head_seq", "workers")},
                         {"swarm_id": "default", "title": "", "head_seq": 0, "workers": []})
        self.assertEqual(set(st0["capacity"]), {"min_concurrent", "max_concurrent", "recommended", "max_worktrees"})
        self.assertEqual(payload(out[1]), {"messages": [], "head_seq": 0, "next_since": 0})
        self.assertEqual(payload(out[2])["workers"], [])
        self.assertEqual(out[3]["error"]["code"], -32602)
        self.assertFalse((self.repo / ".hive").exists())

    def test_models_never_touches_disk(self) -> None:
        r = self.one(call(1, "swarm", {"action": "models"}))
        self.assertIn("claude", payload(r)["runners"])
        self.assertFalse((self.repo / ".hive").exists())

    def test_initialize_version_negotiation(self) -> None:
        out = run_direct(self.sdir, [req(1, "initialize", {"protocolVersion": "2025-03-26"}),
                                     req(2, "initialize", {"protocolVersion": "1999-01-01"}), req(3, "initialize")])
        self.assertEqual([o["result"]["protocolVersion"] for o in out], ["2025-03-26", "2024-11-05", "2024-11-05"])


class TestMcpWorkerRoleEdge6(_Base):
    def setUp(self) -> None:
        super().setUp()
        self.init_store()
        with SwarmStore(self.sdir / "board.db") as st:
            st.add_worker("w1", "work")
            self.token = st.get_worker("w1")["worker_token"]
        self.wenv = {"SWARMCTL_WORKER_TOKEN": self.token}

    def worker(self, lines, **kw):
        return run_direct(self.sdir, lines, role="worker", agent="w1", env=self.wenv, **kw)

    def test_worker_tools_list_only_post_and_read(self) -> None:
        tools = self.worker([req(1, "tools/list")])[0]["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["post_message", "read_board"])

    def test_worker_swarm_and_wait_and_status_and_spoof_32600(self) -> None:
        out = self.worker([call(1, "swarm", {"action": "status"}), call(2, "swarm_wait", {"since": 0}),
                           call(3, "read_board", {"status": True}), call(4, "post_message", {"text": "x", "sender": "coordinator"}),
                           call(5, "nonexistent")])
        self.assertEqual([o["error"]["code"] for o in out], [-32600, -32600, -32600, -32600, -32602])

    def test_worker_post_attributed_and_no_wake(self) -> None:
        out = self.worker([call(1, "post_message", {"text": "@coordinator done"}), call(2, "post_message", {"text": "again", "sender": "w1"})])
        self.assertEqual([payload(o)["sender"] for o in out], ["w1", "w1"])
        self.wake_mock.assert_not_called()

    def test_revoked_token_32600(self) -> None:
        def lines():
            yield call(1, "read_board", {})
            with SwarmStore(self.sdir / "board.db") as st:
                st.mark_killing("w1")
                st.mark_killed("w1")
            yield call(2, "read_board", {})
            yield call(3, "post_message", {"text": "x"})
        out = self.worker(lines())
        self.assertIs(out[0]["result"]["isError"], False)
        self.assertEqual([o["error"]["code"] for o in out[1:]], [-32600, -32600])

    def test_worker_env_forbids_coordinator_role(self) -> None:
        with self.assertRaises(PermissionError):
            run_direct(self.sdir, [], role="coordinator", env=self.wenv)
        with self.assertRaises(PermissionError):
            run_direct(self.sdir, [], role="coordinator", env={"SWARMCTL_ROLE": "worker"})

    def test_worker_requires_existing_db_and_token(self) -> None:
        with self.assertRaises(PermissionError):
            run_direct(self.sdir, [], role="worker", agent="w1")
        empty = self.tmp / "other" / ".hive" / "default"
        with self.assertRaises(FileNotFoundError):
            run_direct(empty, [], role="worker", agent="w1", env=self.wenv)
        self.assertFalse(empty.exists())
        with self.assertRaises(PermissionError):
            run_direct(self.sdir, [], role="worker", env={"SWARMCTL_WORKER_TOKEN": "bogus"})

    def test_agent_mismatch_permission_error(self) -> None:
        with self.assertRaises(PermissionError):
            run_direct(self.sdir, [], role="worker", agent="other", env=self.wenv)
        with self.assertRaises(PermissionError):
            run_direct(self.sdir, [], role="worker", agent="w1", env={**self.wenv, "SWARMCTL_AGENT": "other"})
        with self.assertRaises(PermissionError):
            run_direct(self.sdir, [], role="coordinator", agent="w1")  # collides with existing worker

    def test_bad_swarm_dir_valueerror(self) -> None:
        with self.assertRaises(ValueError):
            run_direct(self.tmp / "not-swarm" / "default", [])
        with self.assertRaises(ValueError):
            run_direct(self.repo / ".hive" / "bad id!", [])
        with self.assertRaises(ValueError):
            run_direct(self.sdir, [], role="admin")

    def test_worker_subprocess_cli_mcp(self) -> None:
        env = make_env(self.tmp, SWARMCTL_WORKER_TOKEN=self.token, SWARMCTL_ROLE="worker", SWARMCTL_AGENT="w1")
        p = subprocess.Popen([sys.executable, str(LAUNCHER), "--repo", str(self.repo), "mcp"], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        self.procs.append(p)
        out, _ = p.communicate(json.dumps(req(1, "tools/list")) + "\n" + json.dumps(call(2, "swarm", {"action": "status"})) + "\n", timeout=30)
        lines = [json.loads(x) for x in out.splitlines()]
        self.assertEqual([t["name"] for t in lines[0]["result"]["tools"]], ["post_message", "read_board"])
        self.assertEqual(lines[1]["error"]["code"], -32600)

    def test_unmapped_template_mode_without_unsafe_32600(self) -> None:
        runner = next((k for k, t in RUNNER_TEMPLATES.items() if t["permission_flags"]["readonly"] is None), None)
        if runner is None:
            self.skipTest("no runner with unmapped readonly mode")
        with mock.patch.dict(os.environ, {"SWARMCTL_CUSTOM_CMD": "echo hi"}):
            out = run_direct(self.sdir, [call(1, "swarm", {"action": "add", "name": "w9", "brief": "b", "runner": runner, "workspace": "inherit"})])
        self.assertEqual(out[0]["error"]["code"], -32600)
        with SwarmStore(self.sdir / "board.db") as st:
            self.assertIsNone(st.get_worker("w9"))

    def test_deny_unsafe_env_32600(self) -> None:
        out = run_direct(self.sdir, [call(1, "swarm", {"action": "add", "name": "w8", "brief": "b", "unsafe": True})],
                         env={"SWARMCTL_DENY_UNSAFE": "1"})
        self.assertEqual(out[0]["error"]["code"], -32600)

    def test_kill_dirty_share_isError_unless_force(self) -> None:
        out = run_direct(self.sdir, [call(1, "swarm", {"action": "add", "name": "sh", "brief": "b", "workspace": "share"})])
        w = payload(out[0])
        wt = Path(w["workspace_path"])
        self.assertTrue(wt.is_dir())
        (wt / "dirty.txt").write_text("x")
        out = run_direct(self.sdir, [call(1, "swarm", {"action": "kill", "name": "sh"})])
        self.assertIs(out[0]["result"]["isError"], True)
        self.assertIn("error", payload(out[0]))
        self.assertTrue(wt.exists())
        out = run_direct(self.sdir, [call(1, "swarm", {"action": "kill", "name": "sh", "force": True})])
        self.assertIs(out[0]["result"]["isError"], False, out)
        self.assertEqual(payload(out[0])["state"], "killed")
        self.assertFalse(wt.exists())


class TestMcpParity(_Base):
    def cli_models(self, *extra: str) -> dict:
        r = subprocess.run([sys.executable, str(LAUNCHER), "--repo", str(self.repo), "--json", "models", *extra],
                           capture_output=True, text=True, timeout=30, env=make_env(self.tmp))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_models_parity_with_cli(self) -> None:
        out = run_direct(self.sdir, [call(1, "swarm", {"action": "models"}), call(2, "swarm", {"action": "models", "all": True})])
        self.assertEqual(payload(out[0]), self.cli_models())
        self.assertEqual(payload(out[1]), self.cli_models("--all"))

    def test_no_cli_import_in_mcp_server(self) -> None:
        src = Path(mcp_server.__file__).read_text()
        self.assertNotIn("900.0", src)
        tree = ast.parse(src)
        allowed_rel = {"store", "worktree", "adapters", "supervisor", "config", "capacity"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    self.assertIn(a.name.split(".")[0], sys.stdlib_module_names, a.name)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    if node.module is None:
                        self.assertEqual({a.name for a in node.names}, {"__version__"})
                    else:
                        self.assertIn(node.module, allowed_rel)
                else:
                    self.assertIn((node.module or "").split(".")[0], sys.stdlib_module_names)

    def test_mcp_v2_parity_inspect_resume_add_kill_and_wait_probe(self) -> None:
        # 1. EDGE-1 & EDGE-2: unconfigured codex fails <2s pre-worktree (isError=True + hint); invalid args -> -32602
        t0 = time.monotonic()
        r_codex = run_direct(self.sdir, [call(1, "swarm", {
            "action": "add", "name": "wcodex", "brief": "b", "runner": "codex", "workspace": "share",
        })])[0]
        self.assertIs(r_codex["result"]["isError"], True)
        self.assertLess(time.monotonic() - t0, 2.0)
        self.assertIn("hivectl config", payload(r_codex)["error"])
        self.assertFalse((self.sdir / "worktrees" / "wcodex").exists())

        bad_calls = [
            call(1, "swarm", {"action": "add", "name": "w1", "brief": "b", "review_for": "claude", "runner": "claude"}),
            call(2, "swarm", {"action": "add", "name": "w1", "brief": "b", "allow_write": ["../escape.md"]}),
            call(3, "swarm", {"action": "add", "name": "w1", "brief": "b", "timeout_sec": 0}),
            call(4, "swarm", {"action": "add", "name": "w1", "brief": "b", "stall_timeout_sec": 0}),
            call(5, "swarm", {"action": "inspect", "name": "ghost"}),
        ]
        self.assertEqual([o["error"]["code"] for o in run_direct(self.sdir, bad_calls)], [-32602] * len(bad_calls))

        # 2. v2 add with role, review_for, allow_write, allow_subagents + inspect & resume (CUJ-3)
        out = run_direct(self.sdir, [
            call(1, "swarm", {
                "action": "add", "name": "wbld", "brief": "seed brief", "role": "builder",
                "allow_write": ["docs/a.md"], "allow_subagents": True,
            }),
            call(2, "swarm", {
                "action": "add", "name": "wrev", "brief": "review", "review_for": "claude", "fork": "wbld",
            }),
        ])
        wbld, wrev = payload(out[0]), payload(out[1])
        self.assertEqual((wbld["runner"], wbld["model"], wbld["timeout_sec"], wbld["allow_subagents"]),
                         ("claude", "sonnet", 2400.0, 1))
        self.assertEqual(json.loads(wbld["allow_write_json"]), ["docs/a.md"])
        self.assertEqual((wrev["runner"], wrev["model"], wrev["timeout_sec"]), ("claude", "sonnet", 1800.0))

        with SwarmStore(self.sdir / "board.db") as st:
            st.record_turn_usage("wrev", 1, model="sonnet", input_tokens=90, output_tokens=20, cost_usd=0.01, duration_ms=200)
            st.set_rate_limit("429 quota", "2026-12-01T00:00:00Z", worker_name="wbld")

        self.wake_mock.reset_mock()
        ir = run_direct(self.sdir, [
            call(1, "swarm", {"action": "inspect", "name": "wrev"}),
            call(2, "swarm", {"action": "resume"}),
        ])
        insp, resumed = payload(ir[0]), payload(ir[1])
        self.assertNotIn("worker_token", insp)
        self.assertIn("seed brief", insp["transcript_seed"])
        self.assertEqual(insp["usage_totals"]["input_tokens"], 90)
        self.assertEqual(resumed["rate_limited_at"], "")
        self.wake_mock.assert_called_once_with(self.sdir)

        # 3. branch_owned=0 preservation on rollback & kill, detached HEAD guard/rescue, and meta.worktree_root stickiness (EDGE-5, M2-M4)
        subprocess.run(["git", "-C", str(self.repo), "branch", "slice/keep"], check=True)
        r_roll = run_direct(self.sdir, [call(1, "swarm", {
            "action": "add", "name": "wroll", "brief": "b", "workspace": "share",
            "branch": "slice/keep", "fork": "nonexistent",
        })])[0]
        self.assertEqual(r_roll["error"]["code"], -32602)
        self.assertFalse((self.sdir / "worktrees" / "wroll").exists())
        wt_list = subprocess.run(["git", "-C", str(self.repo), "worktree", "list"], capture_output=True, text=True, check=True).stdout
        self.assertNotIn("wroll", wt_list)
        self.assertEqual(subprocess.run(["git", "-C", str(self.repo), "show-ref", "--verify", "refs/heads/slice/keep"]).returncode, 0)

        (self.repo / ".ai-plugins.json").write_text(json.dumps({"version": 1, "swarmctl": {"worktree_root": str(self.tmp / "ext_wt")}}))
        out_b = run_direct(self.sdir, [
            call(1, "swarm", {"action": "add", "name": "wbr", "brief": "b", "workspace": "share", "branch": "slice/mcp"}),
            call(2, "swarm", {"action": "kill", "name": "wbr"}),
            call(3, "swarm", {"action": "add", "name": "wdet", "brief": "b", "workspace": "share", "detach": True}),
        ])
        self.assertEqual(payload(out_b[0])["branch_owned"], 0)
        self.assertEqual(Path(payload(out_b[0])["workspace_path"]), self.sdir / "worktrees" / "wbr")
        self.assertEqual(payload(out_b[1])["state"], "killed")
        self.assertFalse((self.sdir / "worktrees" / "wbr").exists())
        self.assertEqual(subprocess.run(["git", "-C", str(self.repo), "show-ref", "--verify", "refs/heads/slice/mcp"]).returncode, 0)

        wt_det = Path(payload(out_b[2])["workspace_path"])
        (wt_det / "d.txt").write_text("x")
        subprocess.run(["git", "-C", str(wt_det), "add", "d.txt"], check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", str(wt_det), "commit", "-q", "-m", "det"], check=True)
        r_kdet = run_direct(self.sdir, [call(1, "swarm", {"action": "kill", "name": "wdet"})])[0]
        self.assertIs(r_kdet["result"]["isError"], True)
        self.assertTrue(wt_det.exists())
        with SwarmStore(self.sdir / "board.db") as st:
            self.assertEqual(st.get_worker("wdet")["state"], "waiting")
        r_fdet = run_direct(self.sdir, [call(1, "swarm", {"action": "kill", "name": "wdet", "force": True})])[0]
        self.assertIs(r_fdet["result"]["isError"], False)
        self.assertFalse(wt_det.exists())

        # 4. swarm_wait clientInfo/per-host default timeout & dead-supervisor probe (RISK-8, EDGE-3, H1, M1, M5)
        ctx = mcp_server._Ctx(self.sdir, "default", self.repo, "coordinator", "coordinator", None)
        self.assertEqual(mcp_server._resolve_wait_timeout(ctx, self.sdir / "board.db"), 300.0)
        with mock.patch.dict(os.environ, {"SWARMCTL_HOST": "codex"}):
            self.assertEqual(mcp_server._resolve_wait_timeout(ctx, self.sdir / "board.db"), 45.0)
        for c_name, exp_t in (("codex-cli", 45.0), ("claude-code", 300.0), ("unknown-60s-host", 45.0)):
            seen_t: list[float] = []
            def _spy_wait(c: mcp_server._Ctx, a: dict) -> dict:
                seen_t.append(mcp_server._resolve_wait_timeout(c, self.sdir / "board.db"))
                return {"messages": [], "timed_out": True, "head_seq": 0}
            with mock.patch.dict(mcp_server._HANDLERS, {"swarm_wait": _spy_wait}):
                run_direct(self.sdir, [
                    req(1, "initialize", {"protocolVersion": "2025-03-26", "clientInfo": {"name": c_name}}),
                    call(2, "swarm_wait", {"since": 0}),
                ])
            self.assertEqual(seen_t, [exp_t], c_name)

        # timeout_sec=0 and idle swarm (0 pending work) never probe ensure_supervisor (M1, M5)
        head = payload(run_direct(self.sdir, [call(1, "read_board", {"limit": 0})])[0])["head_seq"]
        self.wake_mock.reset_mock()
        run_direct(self.sdir, [call(1, "swarm_wait", {"since": head, "timeout_sec": 0})])
        self.wake_mock.assert_not_called()
        with SwarmStore(self.sdir / "board.db") as st:
            st.mark_killed("wbld")
            st.mark_killed("wrev")
        run_direct(self.sdir, [call(1, "swarm_wait", {"since": head, "timeout_sec": 0.15})])
        self.wake_mock.assert_not_called()

        # When pending work exists, swarm_wait probes ensure_supervisor and wakes on alert (EDGE-3)
        run_direct(self.sdir, [call(1, "swarm", {"action": "add", "name": "wpend", "brief": "pending"})])
        head2 = payload(run_direct(self.sdir, [call(1, "read_board", {"limit": 0})])[0])["head_seq"]

        def _fake_sup(sdir: Path) -> None:
            with SwarmStore(sdir / "board.db") as s_probe:
                s_probe.post_message("system", "[circuit-breaker] worker wpend halted: orphan PID 123 died @coordinator")

        with mock.patch.object(mcp_server, "ensure_supervisor", side_effect=_fake_sup) as m_sup:
            w_res = payload(run_direct(self.sdir, [call(2, "swarm_wait", {"since": head2, "timeout_sec": 1.0})])[0])
            self.assertFalse(w_res["timed_out"])
            self.assertIn("[circuit-breaker]", w_res["messages"][-1]["body"])
            m_sup.assert_called_once_with(self.sdir)

    def test_mcp_named_project_swarms_list_and_worker_isolation(self) -> None:
        # Coordinator creates and targets a project/feature-named swarm via `swarm` arg
        r_add = payload(run_direct(self.sdir, [call(1, "swarm", {
            "action": "add", "swarm": "props-loader", "title": "Props Loader Epic",
            "name": "w1", "brief": "build loader",
        })])[0])
        self.assertEqual(r_add["name"], "w1")
        r_st = payload(run_direct(self.sdir, [call(2, "swarm", {"action": "status", "swarm": "props-loader"})])[0])
        self.assertEqual((r_st["swarm_id"], r_st["title"]), ("props-loader", "Props Loader Epic"))
        run_direct(self.sdir, [call(3, "post_message", {"swarm": "props-loader", "text": "hello props"})])
        r_rd = payload(run_direct(self.sdir, [call(4, "read_board", {"swarm": "props-loader", "limit": 5})])[0])
        self.assertTrue(any("hello props" in m["body"] for m in r_rd["messages"]))
        r_ls = payload(run_direct(self.sdir, [call(5, "swarm", {"action": "list"})])[0])
        self.assertIn("props-loader", [s["swarm_id"] for s in r_ls["swarms"]])
        # Worker locked to props-loader cannot read or post to another swarm
        with SwarmStore(self.repo / ".hive" / "props-loader" / "board.db") as st:
            tok = st.get_worker("w1")["worker_token"]
        w_env = {"SWARMCTL_ROLE": "worker", "SWARMCTL_AGENT": "w1", "SWARMCTL_WORKER_TOKEN": tok}
        out = run_direct(self.repo / ".hive" / "props-loader", [
            call(6, "read_board", {"swarm": "default"}),
            call(7, "post_message", {"swarm": "default", "text": "escape"}),
        ], agent="w1", role="worker", env=w_env)
        for resp in out:
            self.assertEqual(resp["error"]["code"], -32600)
            self.assertIn("cannot target another swarm", resp["error"]["message"])


class TestMcpManagerAuthz(_Base):
    def _add_coord(self, name: str, role: str = "builder", workspace: str = "inherit") -> dict:
        out = run_direct(self.sdir, [call(1, "swarm", {
            "action": "add", "name": name, "brief": f"{name} task\nmore", "role": role, "workspace": workspace,
        })])
        self.assertIs(out[0]["result"]["isError"], False, out)
        return payload(out[0])

    def _worker_env(self, name: str, **extra: str) -> dict[str, str]:
        with SwarmStore(self.sdir / "board.db") as st:
            tok = st.get_worker(name)["worker_token"]
        return {"HIVE_WORKER_TOKEN": tok, **extra}

    def test_manager_cuj2_add_status_inspect_kill_and_base_sha(self) -> None:
        head_sha = subprocess.run(
            ["git", "-C", str(self.repo), "rev-parse", "--verify", "HEAD"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        self._add_coord("mgr-a", role="manager")
        self._add_coord("mgr-b", role="manager")
        cb = self._add_coord("coord-bld", role="builder", workspace="share")
        self.assertEqual(cb["role"], "builder")
        self.assertEqual(cb["base_sha"], head_sha)

        mgr_env = self._worker_env("mgr-a")
        tools = run_direct(self.sdir, [req(1, "tools/list")], role="worker", agent="mgr-a", env=mgr_env)[0]["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["swarm", "post_message", "read_board", "flag_review"])

        # Manager adds share child -> parent_worker, role, task_summary, base_sha populated
        r_add = run_direct(self.sdir, [call(1, "swarm", {
            "action": "add", "name": "bld-1", "brief": "build slice\ndetails", "role": "builder", "workspace": "share",
        })], role="worker", agent="mgr-a", env=mgr_env)
        bld = payload(r_add[0])
        self.assertEqual((bld["parent_worker"], bld["role"], bld["task_summary"], bld["base_sha"]),
                         ("mgr-a", "builder", "build slice", head_sha))

        # Other manager adds child
        mgr_b_env = self._worker_env("mgr-b")
        run_direct(self.sdir, [call(1, "swarm", {"action": "add", "name": "bld-2", "brief": "other"})],
                   role="worker", agent="mgr-b", env=mgr_b_env)

        # status & read_board(status=True) scoped strictly to self + own children
        st1 = payload(run_direct(self.sdir, [call(1, "swarm", {"action": "status"})], role="worker", agent="mgr-a", env=mgr_env)[0])
        st2 = payload(run_direct(self.sdir, [call(1, "read_board", {"status": True})], role="worker", agent="mgr-a", env=mgr_env)[0])
        self.assertEqual({w["name"] for w in st1["workers"]}, {"mgr-a", "bld-1"})
        self.assertEqual({w["name"] for w in st2["workers"]}, {"mgr-a", "bld-1"})

        # inspect & kill own child
        insp = payload(run_direct(self.sdir, [call(1, "swarm", {"action": "inspect", "name": "bld-1"})],
                                  role="worker", agent="mgr-a", env=mgr_env)[0])
        self.assertEqual(insp["name"], "bld-1")
        killed = payload(run_direct(self.sdir, [call(1, "swarm", {"action": "kill", "name": "bld-1"})],
                                    role="worker", agent="mgr-a", env=mgr_env)[0])
        self.assertEqual(killed["state"], "killed")

    def test_manager_edge1_authz_denials_and_killed_name_reuse(self) -> None:
        self._add_coord("mgr-a", role="manager")
        self._add_coord("mgr-b", role="manager")
        mgr_env = self._worker_env("mgr-a", HIVE_ROLE="coordinator", SWARMCTL_ROLE="coordinator")
        mgr_b_env = self._worker_env("mgr-b")
        run_direct(self.sdir, [call(1, "swarm", {"action": "add", "name": "bld-2", "brief": "other"})],
                   role="worker", agent="mgr-b", env=mgr_b_env)

        with self.assertRaises(PermissionError):
            run_direct(self.sdir, [], role="coordinator", env=mgr_env)

        denied = [
            call(1, "swarm", {"action": "add", "name": "sub-mgr", "brief": "b", "role": "manager"}),
            call(2, "swarm", {"action": "add", "name": "bad-orch", "brief": "b", "role": "orchestrator"}),
            call(3, "swarm", {"action": "add", "name": "fk", "brief": "b", "fork": "mgr-a"}),
            call(4, "swarm", {"action": "add", "name": "un", "brief": "b", "unsafe": True}),
            call(5, "swarm", {"action": "add", "name": "sa", "brief": "b", "allow_subagents": True}),
            call(6, "swarm_wait", {"since": 0}),
            call(7, "swarm", {"action": "resume"}),
            call(8, "swarm", {"action": "model", "name": "mgr-a", "model": "opus"}),
            call(9, "swarm", {"action": "title", "title": "hijack"}),
            call(10, "swarm", {"action": "list"}),
            call(11, "swarm", {"action": "models"}),
            call(12, "swarm", {"action": "inspect", "name": "bld-2"}),
            call(13, "swarm", {"action": "kill", "name": "bld-2"}),
            call(14, "swarm", {"action": "inspect", "name": "mgr-a"}),
            call(15, "swarm", {"action": "add", "name": "bld-t", "brief": "b", "title": "hijack"}),
        ]
        out = run_direct(self.sdir, denied, role="worker", agent="mgr-a", env=mgr_env)
        for resp in out:
            if resp["id"] == 2:
                self.assertEqual(resp["error"]["code"], -32602, resp)
            else:
                self.assertEqual(resp["error"]["code"], -32600, resp)

        # Killed-name reuse fails fast before worktree creation (T4)
        self._add_coord("dead-1", role="builder")
        run_direct(self.sdir, [call(1, "swarm", {"action": "kill", "name": "dead-1"})])
        with mock.patch.object(mcp_server.WorkspaceManager, "create_v2") as m_wt:
            reuse = run_direct(self.sdir, [call(1, "swarm", {"action": "add", "name": "dead-1", "brief": "reuse", "workspace": "share"})])
        self.assertEqual(reuse[0]["error"]["code"], -32602)
        m_wt.assert_not_called()

    def test_kill_cascade_inv3_edge2_and_live_supervisor(self) -> None:
        self._add_coord("mgr-a", role="manager")
        mgr_env = self._worker_env("mgr-a")
        run_direct(self.sdir, [call(1, "swarm", {"action": "add", "name": "bld-1", "brief": "b"})],
                   role="worker", agent="mgr-a", env=mgr_env)

        # Without cascade -> fails closed (isError=True)
        no_cas = run_direct(self.sdir, [call(1, "swarm", {"action": "kill", "name": "mgr-a"})])
        self.assertIs(no_cas[0]["result"]["isError"], True)
        self.assertIn("live children", payload(no_cas[0])["error"])

        # With cascade=True -> mark_killing(mgr-a) happens BEFORE list_live_children(mgr-a)
        events: list[str] = []
        orig_mk = SwarmStore.mark_killing
        orig_lc = SwarmStore.list_live_children

        def spy_mk(st_self, name: str, force: bool = False):
            events.append(f"mark_killing:{name}")
            return orig_mk(st_self, name, force=force)

        def spy_lc(st_self, parent_worker: str):
            events.append(f"list_live_children:{parent_worker}")
            return orig_lc(st_self, parent_worker)

        with mock.patch.object(SwarmStore, "mark_killing", spy_mk), mock.patch.object(SwarmStore, "list_live_children", spy_lc):
            cas = run_direct(self.sdir, [call(1, "swarm", {"action": "kill", "name": "mgr-a", "cascade": True})])
        self.assertIs(cas[0]["result"]["isError"], False, cas)
        self.assertEqual(payload(cas[0])["state"], "killed")
        self.assertLess(events.index("mark_killing:mgr-a"), events.index("list_live_children:mgr-a"))

        # Live supervisor reaps manager while children are killed -> returns cleanly
        self._add_coord("mgr-b", role="manager")
        mgr_b_env = self._worker_env("mgr-b")
        run_direct(self.sdir, [call(1, "swarm", {"action": "add", "name": "bld-2", "brief": "b"})],
                   role="worker", agent="mgr-b", env=mgr_b_env)
        orig_killed = SwarmStore.mark_killed

        def spy_killed(st_self, name: str):
            res = orig_killed(st_self, name)
            if name == "bld-2":
                orig_killed(st_self, "mgr-b")
            return res

        with mock.patch.object(SwarmStore, "mark_killed", spy_killed):
            sup_cas = run_direct(self.sdir, [call(1, "swarm", {"action": "kill", "name": "mgr-b", "cascade": True})])
        self.assertIs(sup_cas[0]["result"]["isError"], False, sup_cas)
        self.assertEqual(payload(sup_cas[0])["state"], "killed")

    def test_flag_review_cuj5_edge4_scoping(self) -> None:
        self._add_coord("mgr-a", role="manager")
        self._add_coord("mgr-b", role="manager")
        self._add_coord("coord-bld", role="builder")
        self._add_coord("coord-rev", role="reviewer")
        mgr_a_env = self._worker_env("mgr-a")
        mgr_b_env = self._worker_env("mgr-b")
        run_direct(self.sdir, [
            call(1, "swarm", {"action": "add", "name": "bld-1", "brief": "b", "role": "builder"}),
            call(2, "swarm", {"action": "add", "name": "rev-a", "brief": "r", "role": "reviewer"}),
        ], role="worker", agent="mgr-a", env=mgr_a_env)
        run_direct(self.sdir, [
            call(1, "swarm", {"action": "add", "name": "bld-2", "brief": "b", "role": "builder"}),
        ], role="worker", agent="mgr-b", env=mgr_b_env)

        rev_a_env = self._worker_env("rev-a")
        coord_rev_env = self._worker_env("coord-rev")
        bld_1_env = self._worker_env("bld-1")

        # tools/list visibility
        rev_tools = run_direct(self.sdir, [req(1, "tools/list")], role="worker", agent="rev-a", env=rev_a_env)[0]["result"]["tools"]
        bld_tools = run_direct(self.sdir, [req(1, "tools/list")], role="worker", agent="bld-1", env=bld_1_env)[0]["result"]["tools"]
        self.assertEqual([t["name"] for t in rev_tools], ["post_message", "read_board", "flag_review"])
        self.assertEqual([t["name"] for t in bld_tools], ["post_message", "read_board"])

        # rev-a flags own-team sibling bld-1 (CUJ-5)
        self.wake_mock.reset_mock()
        ok_rev = run_direct(self.sdir, [call(1, "flag_review", {
            "worker": "bld-1", "severity": "blocker", "summary": "null deref", "file": "a.py", "line_start": 5, "line_end": 9, "turn": 1,
        })], role="worker", agent="rev-a", env=rev_a_env)
        self.assertIs(ok_rev[0]["result"]["isError"], False, ok_rev)
        self.assertEqual(payload(ok_rev[0])["reviewer_name"], "rev-a")

        # mgr-a flags own child bld-1
        ok_mgr = run_direct(self.sdir, [call(1, "flag_review", {"worker": "bld-1", "severity": "warn", "summary": "check"})],
                            role="worker", agent="mgr-a", env=mgr_a_env)
        self.assertIs(ok_mgr[0]["result"]["isError"], False, ok_mgr)

        # coord-rev flags coord-bld (allowed), denied on mgr-a's bld-1
        ok_crev = run_direct(self.sdir, [call(1, "flag_review", {"worker": "coord-bld", "severity": "note", "summary": "nit"})],
                             role="worker", agent="coord-rev", env=coord_rev_env)
        self.assertIs(ok_crev[0]["result"]["isError"], False, ok_crev)
        bad_crev = run_direct(self.sdir, [call(1, "flag_review", {"worker": "bld-1", "severity": "note", "summary": "cross"})],
                              role="worker", agent="coord-rev", env=coord_rev_env)
        self.assertEqual(bad_crev[0]["error"]["code"], -32600)

        # Cross-team, self, parent, and builder denials (EDGE-4)
        for agent, env, target in [
            ("rev-a", rev_a_env, "bld-2"),
            ("rev-a", rev_a_env, "coord-bld"),
            ("rev-a", rev_a_env, "mgr-a"),
            ("rev-a", rev_a_env, "rev-a"),
            ("mgr-a", mgr_a_env, "bld-2"),
            ("bld-1", bld_1_env, "bld-1"),
        ]:
            resp = run_direct(self.sdir, [call(1, "flag_review", {"worker": target, "severity": "note", "summary": "x"})],
                              role="worker", agent=agent, env=env)
            self.assertEqual(resp[0]["error"]["code"], -32600, (agent, target, resp))

        self.wake_mock.assert_not_called()

        with SwarmStore(self.sdir / "board.db") as st:
            self.assertEqual(len(st.list_review_flags("bld-1")), 2)
            self.assertEqual(len(st.list_review_flags("coord-bld")), 1)


REPO_ROOT = Path(__file__).resolve().parents[4]


class TestPackagingCUJ6(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tmp = Path(self._td.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.bin = self.tmp / "bin"
        self.skills = self.tmp / "skills"
        self.launcher = REPO_ROOT / "plugins/hive/scripts/bin/hivectl"
        self.skill_src = REPO_ROOT / "plugins/hive/skills/hive"

    def run_install(self, *args):
        env = {**os.environ, "HOME": str(self.home)}
        return subprocess.run(["bash", "install.sh", *args], cwd=REPO_ROOT, env=env,
                              capture_output=True, text=True, timeout=60)

    def assert_home_clean(self):
        for d in (".claude", ".gemini"):
            self.assertFalse((self.home / d).exists(), d)

    # --- static packaging ---
    def test_plugin_json(self):
        import hivectl
        data = json.loads((REPO_ROOT / "plugins/hive/.claude-plugin/plugin.json").read_text())
        self.assertEqual(data["name"], "hive")
        self.assertEqual(data["version"], hivectl.__version__)
        srv = data["mcpServers"]["hive"]
        self.assertEqual(srv["command"], "${CLAUDE_PLUGIN_ROOT}/scripts/bin/hivectl")
        self.assertEqual(srv["args"], ["mcp"])
        self.assertTrue(self.launcher.is_file())
        self.assertTrue(os.access(self.launcher, os.X_OK))

    def test_marketplace_json(self):
        data = json.loads((REPO_ROOT / ".claude-plugin/marketplace.json").read_text())
        by_name = {p["name"]: p for p in data["plugins"]}
        self.assertEqual(by_name["hive"]["source"], "./plugins/hive")
        self.assertEqual(by_name["hive"]["category"], "development")
        for n in ("deep-review", "build-loop", "lean-runbook"):
            self.assertEqual(by_name[n]["source"], f"./plugins/{n}")
        self.assertNotIn("egm-runbook", by_name)

    def test_skill_frontmatter(self):
        text = (self.skill_src / "SKILL.md").read_text()
        self.assertTrue(text.startswith("---"))
        head = text.split("---", 2)[1]
        self.assertIn("name: hive", head)
        desc = [l for l in head.splitlines() if l.startswith("description:")]
        self.assertTrue(desc and desc[0][len("description:"):].strip())

    def test_gitignore_and_portability(self):
        lines = (REPO_ROOT / ".gitignore").read_text().splitlines()
        self.assertIn(".hive/", lines)
        self.assertIn("swarmctl", (REPO_ROOT / "docs/PORTABILITY.md").read_text())

    # --- hermetic installer ---
    def test_status_default_runs(self):
        r = self.run_install("--status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("hive", r.stdout)
        self.assert_home_clean()

    def test_skills_only_hive(self):
        r = self.run_install("--skills", str(self.skills), "--only", "hive")
        self.assertEqual(r.returncode, 0, r.stderr)
        link = self.skills / "hive"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), self.skill_src.resolve())
        self.assertIn("hivectl mcp", r.stdout)
        self.assertNotIn("swarmctl mcp", r.stdout)

    def test_deprecated_swarmctl_shim_warns_and_delegates(self):
        shim = SCRIPTS / "bin" / "swarmctl"
        r = subprocess.run([str(shim), "models", "--json"], capture_output=True, text=True, timeout=30,
                           env={**os.environ, "HOME": str(self.home)})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("deprecated", r.stderr)
        self.assertEqual(json.loads(r.stdout)["default_runner"], "claude")

    def test_unmigrated_swarm_dir_fails_closed_with_hint(self):  # EDGE-6
        repo = git_repo(self.tmp)
        (repo / ".swarm" / "default").mkdir(parents=True)
        (repo / ".swarm" / "default" / "board.db").write_text("")
        r = subprocess.run([sys.executable, str(self.launcher), "--repo", str(repo), "status"],
                           capture_output=True, text=True, timeout=30, env={**os.environ, "HOME": str(self.home)})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("mv .swarm .hive", r.stderr)

    def test_dual_hive_and_swarm_dirs_never_suggests_nesting_and_allows_hive(self):
        repo = git_repo(self.tmp)
        (repo / ".swarm" / "legacy").mkdir(parents=True)
        (repo / ".hive").mkdir(parents=True)
        r_legacy = subprocess.run([sys.executable, str(self.launcher), "--repo", str(repo), "--swarm", "legacy", "status"],
                                  capture_output=True, text=True, timeout=30, env={**os.environ, "HOME": str(self.home)})
        self.assertNotEqual(r_legacy.returncode, 0)
        self.assertNotIn("mv .swarm .hive", r_legacy.stderr)
        self.assertIn("remove .swarm/", r_legacy.stderr)
        r_init = subprocess.run([sys.executable, str(self.launcher), "--repo", str(repo), "--swarm", "fresh", "init"],
                                capture_output=True, text=True, timeout=30, env={**os.environ, "HOME": str(self.home)})
        self.assertEqual(r_init.returncode, 0, r_init.stderr)
        self.assertIn("legacy .swarm/", r_init.stderr)

    def test_config_set_swarmctl_persists_under_hive_and_hive_env_precedence(self):
        env = {**os.environ, "HOME": str(self.home)}
        r = subprocess.run([sys.executable, str(self.launcher), "config", "--set", "swarmctl.worktree_root=/tmp/wt", "--json"],
                           capture_output=True, text=True, timeout=30, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["hive"]["worktree_root"], "/tmp/wt")
        repo = git_repo(self.tmp)
        sdir = repo / ".hive" / "default"
        ctx = mcp_server._Ctx(sdir, "default", repo, "coordinator", "coordinator", None)
        with mock.patch.dict(os.environ, {"SWARMCTL_HOST": "claude", "HIVE_HOST": "codex"}):
            self.assertEqual(mcp_server._resolve_wait_timeout(ctx, sdir / "board.db"), 45.0)

    def test_bin_dir_only(self):
        r = self.run_install("--bin-dir", str(self.bin), "--only", "hive")
        self.assertEqual(r.returncode, 0, r.stderr)
        link = self.bin / "hivectl"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), self.launcher.resolve())
        out = subprocess.run([str(link), "models", "--json"], capture_output=True,
                             text=True, timeout=30, env={**os.environ, "HOME": str(self.home)})
        self.assertEqual(json.loads(out.stdout)["default_runner"], "claude")
        self.assert_home_clean()
        r2 = self.run_install("--bin-dir", str(self.bin), "--only", "hive")
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("already linked", r2.stdout)

    def test_bin_dir_backs_up_foreign_symlink_and_file(self):
        self.bin.mkdir()
        dst = self.bin / "hivectl"
        backups = self.home / ".cache/ai-plugins-backups"
        dst.symlink_to("/bin/true")
        r = self.run_install("--bin-dir", str(self.bin), "--only", "hive")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(dst.resolve(), self.launcher.resolve())
        self.assertEqual(len(list(backups.glob("hivectl.bak.*"))), 1)
        for b in backups.glob("hivectl.bak.*"):
            b.unlink()
        dst.unlink()
        dst.write_text("#!/bin/sh\n")
        r = self.run_install("--bin-dir", str(self.bin), "--only", "hive")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(dst.is_symlink())
        self.assertEqual(dst.resolve(), self.launcher.resolve())
        self.assertEqual(len(list(backups.glob("hivectl.bak.*"))), 1)

    def test_bin_dir_copy_mode_still_symlinks(self):
        r = self.run_install("--copy", "--bin-dir", str(self.bin), "--only", "hive")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.bin / "hivectl").is_symlink())

    def test_skills_plus_bin_dir_no_double_link(self):
        r = self.run_install("--skills", str(self.skills), "--bin-dir", str(self.bin),
                             "--only", "hive")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.skills / "hive").is_symlink())
        self.assertTrue((self.bin / "hivectl").is_symlink())
        self.assertEqual(r.stdout.count("Bin: linked"), 2)

    def test_bin_dir_no_match_exit_1(self):
        r = self.run_install("--bin-dir", str(self.bin), "--only", "nonexistent")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no binaries matched", r.stderr)

    def test_bin_dir_bad_values(self):
        for args in (["--bin-dir"], ["--bin-dir="], ["--bin-dir", "-x"]):
            r = self.run_install(*args)
            self.assertEqual(r.returncode, 1, args)

    def test_uninstall_clean(self):
        flags = ["--skills", str(self.skills), "--bin-dir", str(self.bin), "--only", "hive"]
        self.assertEqual(self.run_install(*flags).returncode, 0)
        r = self.run_install(*flags, "--uninstall")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.skills / "hive").exists())
        self.assertFalse((self.bin / "hivectl").is_symlink())
        # foreign file is left alone
        (self.bin / "hivectl").write_text("keep")
        r = self.run_install("--bin-dir", str(self.bin), "--only", "hive", "--uninstall")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.bin / "hivectl").read_text(), "keep")

    def test_status_bin_dir(self):
        args = ("--bin-dir", str(self.bin), "--only", "hive")
        r = self.run_install(*args, "--status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[missing]", r.stdout)
        self.assertFalse(self.bin.exists())
        self.assertEqual(self.run_install(*args).returncode, 0)
        r = self.run_install(*args, "--status")
        self.assertIn("[linked]", r.stdout)

    def test_bin_dir_does_not_touch_antigravity(self):
        r = self.run_install("--bin-dir", str(self.bin), "--only", "hive")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assert_home_clean()


class TestMcpAuditHardening(_Base):
    def test_readonly_store_opens_for_ro_mcp_operations(self) -> None:
        self.init_store()
        with SwarmStore(self.sdir / "board.db") as st:
            st.post_message("coordinator", "hello")
        seen_readonly: list[bool] = []
        orig_init = SwarmStore.__init__

        def spy_init(st_self, db_path, readonly=False, busy_timeout_ms=15000, **kw):
            seen_readonly.append(bool(readonly))
            return orig_init(st_self, db_path, readonly=readonly, busy_timeout_ms=busy_timeout_ms, **kw)

        with mock.patch.object(SwarmStore, "__init__", spy_init):
            out = run_direct(self.sdir, [
                call(1, "read_board", {}),
                call(2, "swarm", {"action": "status"}),
                call(3, "swarm_wait", {"since": 99, "timeout_sec": 0.05}),
            ])
        self.assertEqual([o["result"]["isError"] for o in out], [False, False, False])
        self.assertTrue(seen_readonly)
        self.assertTrue(all(seen_readonly), f"expected all readonly=True, got {seen_readonly}")

    def test_after_seq_next_since_and_mismatch_error(self) -> None:
        self.init_store()
        with SwarmStore(self.sdir / "board.db") as st:
            for i in range(1, 6):
                st.post_message("human", f"m{i}")
        out = run_direct(self.sdir, [
            call(1, "read_board", {"after_seq": 3}),
            call(2, "read_board", {"after_seq": 5}),
            call(3, "read_board", {}),
            call(4, "swarm_wait", {"after_seq": 3, "mentions_only": False, "timeout_sec": 0.2}),
            call(5, "read_board", {"since": 2, "after_seq": 4}),
            call(6, "swarm_wait", {"since": 2, "after_seq": 4, "timeout_sec": 0.1}),
            call(7, "swarm_wait", {"timeout_sec": 0.1}),
        ])
        r1, r2, r3, w4 = payload(out[0]), payload(out[1]), payload(out[2]), payload(out[3])
        self.assertEqual(([m["seq"] for m in r1["messages"]], r1["next_since"], r1["head_seq"]), ([4, 5], 5, 5))
        self.assertEqual((r2["messages"], r2["next_since"], r2["head_seq"]), ([], 5, 5))
        self.assertEqual((len(r3["messages"]), r3["next_since"], r3["head_seq"]), (5, 5, 5))
        self.assertEqual(([m["seq"] for m in w4["messages"]], w4["next_since"], w4["head_seq"]), ([4, 5], 5, 5))
        self.assertEqual([out[4]["error"]["code"], out[5]["error"]["code"], out[6]["error"]["code"]], [-32602, -32602, -32602])

    def test_inherit_branch_base_sha_and_role_max_turns(self) -> None:
        subprocess.run(["git", "-C", str(self.repo), "branch", "feat/x"], check=True)
        head_sha = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "--verify", "HEAD"],
                                  capture_output=True, text=True, check=True).stdout.strip()
        out = run_direct(self.sdir, [
            call(1, "swarm", {"action": "add", "name": "bld-inh", "brief": "work", "workspace": "inherit", "branch": "feat/x"}),
            call(2, "swarm", {"action": "add", "name": "mgr-1", "brief": "lead", "role": "manager"}),
        ])
        self.assertEqual([o["result"]["isError"] for o in out], [False, False], out)
        b_res, m_res = payload(out[0]), payload(out[1])
        self.assertEqual((b_res["branch_name"], b_res["base_sha"]), ("feat/x", head_sha))
        self.assertEqual(m_res["max_turns"], 100)

    def test_host_admission_refusal_warnings_and_force_capacity(self) -> None:
        from hivectl.capacity import AdmissionResult, CapacityProfile
        prof = CapacityProfile(cpu_count=4, avail_ram_gib=3.5, free_disk_gib=20.0,
                               min_concurrent=1, max_concurrent=1, recommended=1, max_worktrees=4)
        refused = AdmissionResult(allowed=False, warnings=("low available RAM: 3.50 GiB (< 4.0 GiB)",),
                                  reason="host active (1) + starting (1) exceeds cap (1) (pass --force-capacity to override)",
                                  profile=prof, host_active=1, host_max_concurrent=1, worktrees=0, max_worktrees=4)
        forced = AdmissionResult(allowed=True, warnings=("low available RAM: 3.50 GiB (< 4.0 GiB)",),
                                 reason="", profile=prof, host_active=1, host_max_concurrent=1, worktrees=0, max_worktrees=4)
        with mock.patch.object(mcp_server, "check_admission", side_effect=[refused, forced]):
            out = run_direct(self.sdir, [
                call(1, "swarm", {"action": "add", "name": "w-cap-1", "brief": "b"}),
                call(2, "swarm", {"action": "add", "name": "w-cap-2", "brief": "b", "force_capacity": True}),
            ])
        self.assertIs(out[0]["result"]["isError"], True)
        self.assertIn("force-capacity", payload(out[0])["error"])
        self.assertIs(out[1]["result"]["isError"], False, out[1])
        self.assertEqual(payload(out[1])["capacity_warnings"], ["low available RAM: 3.50 GiB (< 4.0 GiB)"])

    def test_single_lock_kill_force_delegates_to_reap_killing_once(self) -> None:
        out_add = run_direct(self.sdir, [call(1, "swarm", {"action": "add", "name": "sh-k", "brief": "b", "workspace": "share"})])
        wt = Path(payload(out_add[0])["workspace_path"])
        (wt / "dirty.txt").write_text("x")
        with mock.patch.object(mcp_server, "reap_killing_once", wraps=mcp_server.reap_killing_once) as reap_spy:
            out_kill = run_direct(self.sdir, [call(1, "swarm", {"action": "kill", "name": "sh-k", "force": True})])
        self.assertIs(out_kill[0]["result"]["isError"], False, out_kill)
        self.assertEqual(payload(out_kill[0])["state"], "killed")
        self.assertFalse(wt.exists())
        self.assertGreaterEqual(reap_spy.call_count, 1)


if __name__ == "__main__":
    unittest.main()
