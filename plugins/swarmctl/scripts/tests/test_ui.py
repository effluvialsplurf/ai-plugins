"""Tests for read-only localhost UI (`ui.py`) and terminal status watcher (`watch.py`) (`BR-5`, `INV-8`, `CUJ-5`, `EDGE-6`)."""
from __future__ import annotations

import fcntl, http.client, io, json, sqlite3, tempfile, threading, unittest
from pathlib import Path
from typing import Any
from urllib.parse import quote

from swarmctl.store import SwarmStore
from swarmctl.ui import SchemaVersionError, SwarmBusyError, build_snapshot, create_ui_server, delete_swarm, list_swarms, open_readonly_db, read_worker_log_slice
from swarmctl.watch import run_watch


class TestReadonlyUIAndWatch(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.swarm_dir = Path(self._tmp.name) / ".swarm" / "default"
        self.swarm_dir.mkdir(parents=True, exist_ok=True)
        with SwarmStore(self.swarm_dir / "board.db") as st:
            st.init_swarm("default", self._tmp.name, title="UI Test Swarm")
            st.add_worker("alpha", "Implement parser", model="sonnet")
            st.add_worker("beta", "Review @alpha", model="opus", fork_from="coordinator")
            st.post_message("coordinator", "@alpha please start")
            st.update_worker_session("alpha", "sid-alpha", log_offset=42, last_activity_at="2026-11-30T14:00:00Z")
            st.record_turn_usage("alpha", 1, model="sonnet", input_tokens=1200, output_tokens=300,
                                 cache_read_tokens=500, cache_write_tokens=100, cost_usd=0.0125, duration_ms=4200)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _start_server(self, **kwargs: Any) -> tuple[Any, threading.Thread]:
        srv = create_ui_server(self.swarm_dir, **kwargs)
        t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        return srv, t

    def _request(self, port: int, method: str, path: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
        try:
            conn.request(method, path, headers={"Host": f"127.0.0.1:{port}", **(headers or {})})
            resp = conn.getresponse()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read()
        finally:
            conn.close()

    def test_loopback_bind_guard_rejects_non_loopback(self) -> None:
        for bad_host in ("0.0.0.0", "::", "192.168.1.10", "10.0.0.1", "example.com", ""):
            with self.assertRaises(ValueError):
                create_ui_server(self.swarm_dir, host=bad_host)
        create_ui_server(self.swarm_dir, host="localhost", port=0).server_close()

    def test_security_guards_host_token_methods_and_no_cors(self) -> None:
        srv, _ = self._start_server(token="sec-tok-123")
        try:
            port = srv.server_port
            for verb in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"):
                code, hdrs, _ = self._request(port, verb, "/api/snapshot?token=sec-tok-123")
                self.assertEqual((code, hdrs.get("allow")), (405, "GET, HEAD"))
                self.assertFalse(any(k.startswith("access-control-") for k in hdrs))
            for bad_host in ("evil.com", f"evil.com:{port}", "127.0.0.1", f"127.0.0.1:{port + 1}"):
                code, hdrs, _ = self._request(port, "GET", "/api/snapshot?token=sec-tok-123", {"Host": bad_host})
                self.assertEqual(code, 403)
                self.assertFalse(any(k.startswith("access-control-") for k in hdrs))
            self.assertEqual(self._request(port, "GET", "/api/snapshot")[0], 403)
            self.assertEqual(self._request(port, "GET", "/api/snapshot?token=wrong-token")[0], 403)
            self.assertEqual(self._request(port, "GET", "/api/snapshot", {"X-Swarm-Token": " sec-tok-123 "})[0], 403)
            code, hdrs, _ = self._request(port, "GET", "/api/snapshot", {"X-Swarm-Token": "sec-tok-123"})
            self.assertEqual(code, 200)
            self.assertFalse(any(k.startswith("access-control-") for k in hdrs))
        finally:
            srv.shutdown(); srv.server_close()

    def test_v1_unmigrated_database_returns_503_and_watch_raises(self) -> None:
        v1_dir = Path(self._tmp.name) / ".swarm" / "v1swarm"
        v1_dir.mkdir(parents=True, exist_ok=True)
        v1_db = v1_dir / "board.db"
        conn = sqlite3.connect(str(v1_db))
        conn.execute("CREATE TABLE meta (id INTEGER PRIMARY KEY, swarm_id TEXT, title TEXT, repo_root TEXT)")
        conn.execute("INSERT INTO meta VALUES (1, 'v1swarm', 'Legacy', '/tmp')")
        conn.execute("PRAGMA user_version = 1"); conn.commit(); conn.close()
        with self.assertRaises(SchemaVersionError):
            open_readonly_db(v1_dir)
        with self.assertRaises(SchemaVersionError):
            run_watch(v1_dir, once=True, out=io.StringIO())
        srv = create_ui_server(v1_dir, token="v1tok")
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        try:
            for path in ("/?token=v1tok", "/api/snapshot?token=v1tok", "/api/workers/alpha/logs?token=v1tok"):
                code, _, raw = self._request(srv.server_port, "GET", path)
                payload = json.loads(raw.decode("utf-8"))
                self.assertEqual((code, payload["error"], payload["user_version"]), (503, "unmigrated_v1_schema", 1))
            check_conn = sqlite3.connect(str(v1_db))
            self.assertEqual(int(check_conn.execute("PRAGMA user_version").fetchone()[0]), 1)
            check_conn.close()
        finally:
            srv.shutdown(); srv.server_close()

    def test_spa_snapshot_delta_and_worker_logs_endpoints(self) -> None:
        log_dir = self.swarm_dir / "logs" / "alpha"
        beta_dir = self.swarm_dir / "logs" / "beta"
        log_dir.mkdir(parents=True, exist_ok=True); beta_dir.mkdir(parents=True, exist_ok=True)
        line1 = json.dumps({"type": "system", "subtype": "init", "session_id": "sid-1"}) + "\n"
        line2 = json.dumps({"type": "tool_use", "name": "Read"}) + "\n"
        (log_dir / "turn-1.jsonl").write_text(line1 + line2 + '{"type": "text", "text": "incomplete', encoding="utf-8")
        b_line1 = json.dumps({"type": "text", "text": "short"}) + "\n"
        (beta_dir / "turn-1.jsonl").write_text(b_line1, encoding="utf-8")
        srv, _ = self._start_server(token="uitok")
        try:
            port = srv.server_port
            code, hdrs, html_bytes = self._request(port, "GET", "/?token=uitok")
            html = html_bytes.decode("utf-8")
            self.assertEqual(code, 200)
            self.assertIn("default-src 'none'", hdrs.get("content-security-policy", ""))
            self.assertTrue("/api/snapshot" in html and "500" in html and "http://" not in html and "https://" not in html)
            self.assertEqual(self._request(port, "HEAD", "/?token=uitok")[2], b"")
            code, _, snap_bytes = self._request(port, "GET", "/api/snapshot?since=0&log_offset=0&token=uitok")
            snap = json.loads(snap_bytes.decode("utf-8"))
            self.assertEqual((code, snap["meta"]["swarm_id"], len(snap["workers"])), (200, "default", 2))
            for w in snap["workers"]:
                self.assertTrue("worker_token" not in w and "transcript_seed" not in w)
            self.assertEqual((snap["usage_totals"]["alpha"]["input_tokens"], snap["usage_totals"]["beta"]["turns"]), (1200, 0))
            a_tail, b_tail = snap["log_tails"]["alpha"], snap["log_tails"]["beta"]
            self.assertEqual((a_tail["turn"], len(a_tail["lines"]), a_tail["next_offset"]), (1, 2, len((line1 + line2).encode("utf-8"))))
            lo_q = quote(json.dumps({"alpha": {"turn": 1, "offset": a_tail["next_offset"]}, "beta": {"turn": 1, "offset": b_tail["next_offset"]}}))
            _, _, delta_bytes = self._request(port, "GET", f"/api/snapshot?since={snap['head_seq']}&log_offsets={lo_q}&token=uitok")
            delta = json.loads(delta_bytes.decode("utf-8"))
            self.assertEqual((delta["messages"], delta["log_tails"]["alpha"]["lines"], delta["log_tails"]["beta"]["lines"]), ([], [], []))
            t2_text = (json.dumps({"type": "text", "text": "x" * 200}) + "\n") * 2
            (log_dir / "turn-2.jsonl").write_text(t2_text, encoding="utf-8")
            _, _, roll_bytes = self._request(port, "GET", f"/api/snapshot?since={snap['head_seq']}&log_offsets={lo_q}&token=uitok")
            r_tail = json.loads(roll_bytes.decode("utf-8"))["log_tails"]["alpha"]
            self.assertEqual((r_tail["turn"], r_tail["offset"], len(r_tail["lines"])), (2, 0, 2))
            code, _, log_bytes = self._request(port, "GET", "/api/workers/alpha/logs?turn=1&offset=0&token=uitok")
            self.assertEqual((code, len(json.loads(log_bytes.decode("utf-8"))["lines"])), (200, 2))
            huge = str(1 << 80)
            for bad_path in ("/api/workers/..%2Fetc/logs?token=uitok", "/api/workers/../logs?token=uitok",
                             "/api/workers/coordinator/logs?token=uitok", "/api/workers/alpha/logs?turn=0&token=uitok",
                             "/api/workers/alpha/logs?offset=-1&token=uitok", f"/api/snapshot?since={huge}&token=uitok",
                             f"/api/workers/alpha/logs?offset={huge}&token=uitok"):
                self.assertEqual(self._request(port, "GET", bad_path)[0], 400)
            self.assertEqual(self._request(port, "GET", "/api/workers/nonexistent/logs?token=uitok")[0], 404)
        finally:
            srv.shutdown(); srv.server_close()

    def test_oversized_jsonl_line_symlink_isolation_and_watch_tail(self) -> None:
        log_dir = self.swarm_dir / "logs" / "alpha"
        log_dir.mkdir(parents=True, exist_ok=True)
        big_line = json.dumps({"type": "text", "text": "A" * 70000}) + "\n"
        after_line = json.dumps({"type": "tool_use", "name": "Bash"}) + "\n"
        (log_dir / "turn-1.jsonl").write_text(big_line + after_line, encoding="utf-8")
        s1 = read_worker_log_slice(self.swarm_dir, "alpha", offset=0)
        self.assertEqual((s1["events"][0]["kind"], s1["next_offset"]), ("truncated", len(big_line.encode("utf-8"))))
        s2 = read_worker_log_slice(self.swarm_dir, "alpha", offset=s1["next_offset"])
        self.assertEqual(s2["events"][0]["summary"], "tool_use Bash")
        h_out = io.StringIO()
        self.assertEqual(run_watch(self.swarm_dir, worker="alpha", once=True, as_json=False, out=h_out), 0)
        self.assertIn("[alpha#T1 tool_use] tool_use Bash", h_out.getvalue())
        beta_log = self.swarm_dir / "logs" / "beta"
        beta_log.symlink_to("/tmp")
        snap = build_snapshot(self.swarm_dir)
        self.assertEqual(snap["log_tails"]["beta"].get("error"), "invalid_log_path")
        self.assertTrue(snap["log_tails"]["alpha"]["exists"])
        beta_log.unlink()
        with SwarmStore(self.swarm_dir / "board.db") as st:
            for i in range(205):
                st.post_message("coordinator", f"msg-{i}")
        capped = build_snapshot(self.swarm_dir, since=0)
        self.assertEqual((len(capped["messages"]), capped["messages"][-1]["seq"]), (200, capped["head_seq"]))

    def test_run_watch_once_json_human_filter_and_loop(self) -> None:
        log_dir = self.swarm_dir / "logs" / "alpha"
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "turn-1.jsonl").write_text(json.dumps({"type": "tool_use", "name": "Grep"}) + "\n", encoding="utf-8")
        j_out = io.StringIO()
        self.assertEqual(run_watch(self.swarm_dir, once=True, as_json=True, out=j_out), 0)
        j_data = json.loads(j_out.getvalue().strip())
        self.assertEqual((len(j_data["workers"]), j_data["usage_totals"]["alpha"]["cost_usd"]), (2, 0.0125))
        self.assertTrue("worker_token" not in j_data["workers"][0] and "transcript_seed" not in j_data["workers"][1])
        h_out = io.StringIO()
        self.assertEqual(run_watch(self.swarm_dir, worker="alpha", once=True, as_json=False, out=h_out), 0)
        text = h_out.getvalue()
        for expected in ("alpha: waiting", "2026-11-30T14:00:00Z", "in=1200 out=300", "cost=$0.0125", "[alpha#T1 tool_use] tool_use Grep"):
            self.assertIn(expected, text)
        self.assertNotIn("beta: waiting", text)
        ticks = 0
        def fake_sleep(sec: float) -> None:
            nonlocal ticks
            self.assertEqual(sec, 0.5); ticks += 1
            if ticks >= 2:
                raise KeyboardInterrupt()
        l_out = io.StringIO()
        self.assertEqual(run_watch(self.swarm_dir, interval=0.5, once=False, as_json=True, out=l_out, sleep=fake_sleep), 0)
        self.assertEqual(len(l_out.getvalue().strip().splitlines()), 2)
        for bad_iv in (0, -1.0, True, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                run_watch(self.swarm_dir, interval=bad_iv, once=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            run_watch(self.swarm_dir, worker="../bad", once=True)

    def test_repo_wide_swarms_multi_swarm_snapshot_and_safe_delete(self) -> None:
        swarm_root = Path(self._tmp.name) / ".swarm"
        # 1. Archived swarm (all killed, 2 turn logs)
        arch_dir = swarm_root / "archived-run"
        arch_dir.mkdir(parents=True, exist_ok=True)
        with SwarmStore(arch_dir / "board.db") as st:
            st.init_swarm("archived-run", self._tmp.name, title="Old Epic")
            st.add_worker("oldw", "Do work", model="haiku")
            st.record_turn_usage("oldw", 1, model="haiku", input_tokens=500, output_tokens=100, cost_usd=0.002, duration_ms=900)
            st.mark_killed("oldw")
        old_logs = arch_dir / "logs" / "oldw"
        old_logs.mkdir(parents=True, exist_ok=True)
        (old_logs / "turn-1.jsonl").write_text(json.dumps({"type": "tool_use", "name": "Read"}) + "\n", encoding="utf-8")
        (old_logs / "turn-2.jsonl").write_text(json.dumps({"type": "text", "text": "done"}) + "\n", encoding="utf-8")

        # 2. Active swarm (one working worker)
        act_dir = swarm_root / "active-run"
        act_dir.mkdir(parents=True, exist_ok=True)
        with SwarmStore(act_dir / "board.db") as st:
            st.init_swarm("active-run", self._tmp.name, title="Live Epic")
            st.add_worker("livew", "Running now", model="sonnet")
            st.claim_runnable_workers(1)

        # 3. Swarm with uncleaned worktree dir
        wt_swarm = swarm_root / "wt-dirty"
        wt_swarm.mkdir(parents=True, exist_ok=True)
        with SwarmStore(wt_swarm / "board.db") as st:
            st.init_swarm("wt-dirty", self._tmp.name, title="Has Worktree")
        (wt_swarm / "worktrees" / "w1").mkdir(parents=True, exist_ok=True)

        # 4. Swarm with held supervisor lock
        lock_swarm = swarm_root / "locked-run"
        lock_swarm.mkdir(parents=True, exist_ok=True)
        with SwarmStore(lock_swarm / "board.db") as st:
            st.init_swarm("locked-run", self._tmp.name, title="Locked Sup")
        lock_f = open(lock_swarm / "supervisor.lock", "wb")
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

        # 5. Symlinked swarm entry pointing outside .swarm
        outside = Path(self._tmp.name) / "outside-target"
        outside.mkdir()
        (swarm_root / "sym-swarm").symlink_to(outside)

        srv, _ = self._start_server(token="del-tok-99")
        try:
            port = srv.server_port
            # List swarms: active first, symlink skipped, delete flags accurate
            code, _, raw = self._request(port, "GET", "/api/swarms?token=del-tok-99")
            self.assertEqual(code, 200)
            data = json.loads(raw.decode("utf-8"))
            by_id = {s["swarm_id"]: s for s in data["swarms"]}
            self.assertNotIn("sym-swarm", by_id)
            self.assertEqual(by_id["active-run"]["status"], "active")
            self.assertFalse(by_id["active-run"]["can_delete"])
            self.assertEqual(by_id["archived-run"]["status"], "archived")
            self.assertTrue(by_id["archived-run"]["can_delete"])
            self.assertEqual(by_id["archived-run"]["log_files_count"], 2)
            self.assertFalse(by_id["wt-dirty"]["can_delete"])
            self.assertFalse(by_id["locked-run"]["can_delete"])

            # Multi-swarm snapshot includes turn_usage & available_turns
            code, _, snap_raw = self._request(port, "GET", "/api/snapshot?swarm=archived-run&token=del-tok-99")
            self.assertEqual(code, 200)
            snap = json.loads(snap_raw.decode("utf-8"))
            self.assertEqual(snap["meta"]["swarm_id"], "archived-run")
            self.assertEqual(snap["available_turns"]["oldw"], [1, 2])
            self.assertEqual(len(snap["turn_usage"]["oldw"]), 1)
            self.assertEqual(self._request(port, "GET", "/api/snapshot?swarm=..%2Fetc&token=del-tok-99")[0], 400)

            # Multi-swarm per-turn log slice
            code, _, log_raw = self._request(port, "GET", "/api/workers/oldw/logs?swarm=archived-run&turn=1&token=del-tok-99")
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(log_raw.decode("utf-8"))["events"][0]["tool"], "Read")

            # DELETE security guards: query-only token rejected, missing confirm rejected, bad Origin/Sec-Fetch-Site rejected
            self.assertEqual(self._request(port, "DELETE", "/api/swarms/archived-run?token=del-tok-99", {"X-Swarm-Confirm": "delete"})[0], 403)
            self.assertEqual(self._request(port, "DELETE", "/api/swarms/archived-run", {"X-Swarm-Token": "del-tok-99"})[0], 403)
            self.assertEqual(self._request(port, "DELETE", "/api/swarms/archived-run", {
                "X-Swarm-Token": "del-tok-99", "X-Swarm-Confirm": "delete", "Origin": "http://evil.com"})[0], 403)
            self.assertEqual(self._request(port, "DELETE", "/api/swarms/archived-run", {
                "X-Swarm-Token": "del-tok-99", "X-Swarm-Confirm": "delete", "Sec-Fetch-Site": "cross-site"})[0], 403)
            self.assertEqual(self._request(port, "POST", "/api/swarms/archived-run", {"X-Swarm-Token": "del-tok-99"})[0], 405)

            valid_del_hdrs = {
                "X-Swarm-Token": "del-tok-99", "X-Swarm-Confirm": "delete",
                "Origin": f"http://127.0.0.1:{port}", "Sec-Fetch-Site": "same-origin",
            }
            # Active, locked, and worktree-bearing swarms return 409 Conflict and remain on disk
            for sid, expected_err in (("active-run", "swarm_has_active_workers"),
                                      ("wt-dirty", "swarm_has_uncleaned_worktrees"),
                                      ("locked-run", "swarm_active_supervisor")):
                code, _, eraw = self._request(port, "DELETE", f"/api/swarms/{sid}", valid_del_hdrs)
                self.assertEqual((code, json.loads(eraw.decode("utf-8"))["error"]), (409, expected_err))
                self.assertTrue((swarm_root / sid).is_dir())

            # Traversal, symlink, and missing swarm rejected safely
            self.assertEqual(self._request(port, "DELETE", "/api/swarms/..%2Foutside-target", valid_del_hdrs)[0], 400)
            self.assertEqual(self._request(port, "DELETE", "/api/swarms/sym-swarm", valid_del_hdrs)[0], 400)
            self.assertTrue(outside.is_dir())
            self.assertEqual(self._request(port, "DELETE", "/api/swarms/does-not-exist", valid_del_hdrs)[0], 404)

            # Inactive, worktree-free swarm deletes cleanly
            code, hdrs, ok_raw = self._request(port, "DELETE", "/api/swarms/archived-run", valid_del_hdrs)
            self.assertEqual((code, json.loads(ok_raw.decode("utf-8"))["deleted"]), (200, "archived-run"))
            self.assertFalse(any(k.startswith("access-control-") for k in hdrs))
            self.assertFalse(arch_dir.exists())
        finally:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
            lock_f.close()
            srv.shutdown(); srv.server_close()

    def test_cli_ui_auto_discovers_named_swarm_and_reports_git_exclude(self) -> None:
        from unittest.mock import patch
        from swarmctl import cli
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            # Initialize a real git repo and a named swarm (no "default" swarm)
            import subprocess
            subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True)
            self.assertEqual(cli.main(["--repo", str(repo), "--swarm", "feat-x", "init", "--title", "Feature X"]), 0)
            # Local git hygiene keeps .swarm/ excluded in .git/info/exclude (not committed .gitignore)
            sw_info = list_swarms(repo / ".swarm")
            self.assertTrue(sw_info["git_excluded"])
            self.assertFalse((repo / ".gitignore").exists())
            self.assertEqual([s["swarm_id"] for s in sw_info["swarms"]], ["feat-x"])
            # `swarmctl ui` without --swarm auto-selects feat-x instead of failing on missing default
            with patch("swarmctl.cli.serve_ui", return_value="http://127.0.0.1:4321/?token=t") as mock_ui:
                self.assertEqual(cli.main(["--repo", str(repo), "ui", "--port", "4321"]), 0)
                mock_ui.assert_called_once_with((repo / ".swarm" / "feat-x").resolve(), host="127.0.0.1", port=4321, open_browser=False)

    def test_scroll_preservation_thinking_tokens_and_project_naming(self) -> None:
        from swarmctl.store import default_swarm_title, slugify_swarm_id
        from swarmctl.ui import _SPA_HTML, parse_jsonl_activity

        # 1. thinking_tokens system events render cleanly instead of raw JSON blobs
        ev = parse_jsonl_activity(json.dumps({
            "type": "system", "subtype": "thinking_tokens",
            "estimated_tokens": 150, "estimated_tokens_delta": 100, "session_id": "s1",
        }))
        self.assertEqual(ev, {"kind": "thinking", "summary": "thinking (~150 tokens (+100))"})

        # 2. Long text, multi-block assistant, tool_use input, tool_result, and result text are NOT truncated at 200 chars
        long_msg = "REVIEW props-admin: " + ("detailed finding sentence. " * 40)
        self.assertGreater(len(long_msg), 1000)
        ev_text = parse_jsonl_activity(json.dumps({"type": "text", "text": long_msg}))
        self.assertEqual((ev_text["kind"], ev_text["text"], len(ev_text["summary"])), ("text", long_msg, 200))
        ev_asst = parse_jsonl_activity(json.dumps({
            "type": "assistant",
            "message": {"content": [{"type": "text", "text": long_msg}, {"type": "text", "text": "Final verdict: PASS"}]},
        }))
        self.assertEqual(ev_asst["kind"], "text")
        self.assertIn(long_msg, ev_asst["text"])
        self.assertIn("Final verdict: PASS", ev_asst["text"])
        ev_tool = parse_jsonl_activity(json.dumps({
            "type": "assistant",
            "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "pytest -q"}}]},
        }))
        self.assertEqual((ev_tool["kind"], ev_tool["summary"], ev_tool["text"]), ("tool_use", "tool_use Bash", "Bash: pytest -q"))
        ev_tr = parse_jsonl_activity(json.dumps({
            "type": "user",
            "message": {"content": [{"type": "tool_result", "content": [{"type": "text", "text": long_msg}]}]},
        }))
        self.assertEqual((ev_tr["kind"], ev_tr["text"]), ("tool_result", long_msg))

        # 3. SPA preserves scroll positions, diffs poll snapshots, collapses thinking ticks, and renders full ev.text
        for marker in ("captureScrolls", "restoreScrolls", "computeDataSig", "userInteractingInRoot",
                       'data-scroll-id="stream:board:', 'data-scroll-id="stream:agent:', "collapseThinking",
                       "ev.text || ev.summary"):
            self.assertIn(marker, _SPA_HTML)

        # 3. Project-related swarm naming helpers + repo_name in list_swarms
        self.assertEqual(slugify_swarm_id("epic/Props Loader!"), "props-loader")
        self.assertEqual(default_swarm_title("/tmp/my-app", "props-loader"), "my-app: props-loader")
        sw_info = list_swarms(Path(self._tmp.name) / ".swarm")
        self.assertEqual(sw_info["repo_name"], Path(self._tmp.name).name)
        self.assertTrue(bool(sw_info["version"]))


if __name__ == "__main__":
    unittest.main()
