"""Tests for the Review tab in `ui_spa.py` (`BR-5`, `INV-7`, `CUJ-6`)."""
from __future__ import annotations

import http.client, json, re, shutil, subprocess, tempfile, threading, unittest
from pathlib import Path

from hivectl.store import SwarmStore
from hivectl.ui import create_ui_server
from hivectl.ui_spa import SPA_HTML


def _extract_script(html: str) -> str:
    m = re.search(r"<script>(.*)</script>", html, re.S)
    assert m is not None, "Expected inline <script> block in SPA_HTML"
    return m.group(1)


class TestReviewUISPA(unittest.TestCase):
    def test_js_syntax_valid_with_node(self) -> None:
        script = _extract_script(SPA_HTML)
        node = shutil.which("node")
        if node:
            proc = subprocess.run([node, "--check", "-"], input=script, text=True, capture_output=True)
            self.assertEqual(proc.returncode, 0, f"node --check failed:\n{proc.stderr}")
        self.assertGreater(len(script), 1000)

    def test_review_tab_markup_and_hive_branding(self) -> None:
        self.assertIn("<title>Hive UI</title>", SPA_HTML)
        self.assertIn('<span class="brand">Hive</span>', SPA_HTML)
        self.assertIn('<button class="tab" data-tab="review">Review</button>', SPA_HTML)
        self.assertIn('data-review-flagged-toggle', SPA_HTML)
        self.assertIn("Flagged Only: ON", SPA_HTML)
        self.assertIn("Flagged Only: OFF", SPA_HTML)
        # Preserve legacy localStorage fallbacks
        self.assertIn('localStorage.getItem("swarmctl_ui_layout_v3")', SPA_HTML)
        self.assertIn('localStorage.getItem("swarmctl_ui_theme_v3")', SPA_HTML)

    def test_zero_mutating_review_controls(self) -> None:
        # INV-7: no mutating/blocking review buttons or non-GET /api/reviews calls
        rev_section = SPA_HTML.split("function renderReviewTab()")[1].split("function render()")[0]
        for forbidden in ("Approve", "Reject", "Merge", "Resolve", "Push"):
            self.assertNotRegex(rev_section, rf"<button[^>]*>\s*{forbidden}", f"Found forbidden mutating button: {forbidden}")
        self.assertNotRegex(SPA_HTML, r'fetch\([^)]*/api/reviews[^)]*method\s*:\s*["\'](POST|PUT|PATCH|DELETE)', "Non-GET /api/reviews call found")

    def test_change_gated_diff_fetch_and_xss_safety(self) -> None:
        script = _extract_script(SPA_HTML)
        # poll() must NOT call /diff or fetchReviewDiffIfNeeded unconditionally
        poll_body = script.split("async function poll(){")[1].split("async function confirmDeleteSwarm()")[0]
        self.assertNotIn("/diff", poll_body)
        self.assertNotIn("fetchReviewDiffIfNeeded", poll_body)
        # fetchReviewDiffIfNeeded must gate on reviewDiffCache[key] and discard stale responses
        diff_fn = script.split("async function fetchReviewDiffIfNeeded(){")[1].split("function sevBadge(")[0]
        self.assertIn("if(S.reviewDiffCache[key]){", diff_fn)
        self.assertIn("if(seq !== reviewDiffReqSeq", diff_fn)
        self.assertIn("reviewDiffKey(S.swarmId, w.name, turn, S.reviewFlaggedOnly, reviewSnapSig(w), reviewFlagSig(w))", diff_fn)
        # fetchReviews must guard stale responses and avoid unconditional poll render
        rev_fn = script.split("async function fetchReviews(fromPoll = false){")[1].split("async function fetchReviewDiffIfNeeded()")[0]
        self.assertIn("if(seq !== reviewsReqSeq", rev_fn)
        self.assertIn("if(!fromPoll) render();", rev_fn)
        # XSS escaping on all user/repo-derived review fields & diff lines
        for marker in ("esc(ln", "esc(w.name)", "esc(w.task_summary)", "esc(fl.summary)", "esc(c.subject", "esc(f.path)"):
            self.assertIn(marker, SPA_HTML)

    def test_live_http_serves_review_spa_and_reviews_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / ".hive" / "demo"
            sdir.mkdir(parents=True, exist_ok=True)
            diff_dir = sdir / "reviews" / "alpha"
            diff_dir.mkdir(parents=True, exist_ok=True)
            (diff_dir / "turn-1.diff").write_text(
                "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n-old()\n+<script>alert(1)</script>\n",
                encoding="utf-8",
            )
            with SwarmStore(sdir / "board.db") as st:
                st.init_swarm("demo", tmp, title="Review SPA Test")
                st.add_worker("mgr-a", "Manage team", role="manager")
                st.add_worker("alpha", "Build widget", role="builder", parent_worker="mgr-a", workspace_mode="share", workspace_path=tmp, branch_name="hive/demo/alpha")
                st.record_review_snapshot(
                    "alpha", 1, base_sha="a" * 40, head_sha="b" * 40, branch_name="hive/demo/alpha",
                    commit_count=1, commits=[{"sha": "b" * 40, "subject": "feat: widget", "author_time": "2026-12-03T00:00:00Z"}],
                    files=[{"path": "app.py", "added": 1, "deleted": 1, "binary": False, "untracked": False, "truncated": False}],
                    diff_relpath="reviews/alpha/turn-1.diff", diff_bytes=92, truncated=False,
                )
                st.add_review_flag("alpha", "rev-1", severity="blocker", file_path="app.py", line_start=2, line_end=2, summary="XSS risk", turn_no=1)

            srv = create_ui_server(sdir)
            t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            t.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5.0)
                hdrs = {"Host": f"127.0.0.1:{srv.server_port}"}
                conn.request("GET", f"/?token={srv.ui_token}", headers=hdrs)
                r1 = conn.getresponse()
                html = r1.read().decode("utf-8")
                self.assertEqual(r1.status, 200)
                self.assertIn('data-tab="review"', html)
                self.assertIn("data-review-flagged-toggle", html)
                self.assertIn("default-src 'none'", r1.getheader("Content-Security-Policy") or "")

                conn.request("GET", f"/api/reviews?flagged_only=1&token={srv.ui_token}", headers=hdrs)
                r2 = conn.getresponse()
                rev = json.loads(r2.read().decode("utf-8"))
                self.assertEqual(r2.status, 200)
                self.assertEqual([w["name"] for w in rev["workers"]], ["alpha"])
                self.assertEqual(rev["workers"][0]["parent_worker"], "mgr-a")

                conn.request("GET", f"/api/reviews/alpha/diff?flagged_only=1&token={srv.ui_token}", headers=hdrs)
                r3 = conn.getresponse()
                diff_data = json.loads(r3.read().decode("utf-8"))
                self.assertEqual(r3.status, 200)
                self.assertIn("<script>alert(1)</script>", diff_data["diff"])
                conn.close()
            finally:
                srv.shutdown()
                srv.server_close()

    def test_widget_container_fill_and_worker_conveniences(self) -> None:
        # Declarative flex-fill layout rules so widgets always fill their grid containers cleanly
        for css_rule in (
            ".wgrid > .card{height:100%}",
            ".fill-col{display:flex;flex-direction:column;",
            ".scroll-fill{flex:1;min-height:0;overflow:auto;",
            ".ev-hdr{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px;flex-wrap:nowrap;",
        ):
            self.assertIn(css_rule, SPA_HTML)
        # Worker presentation, team grouping, priority selection, copy & cross-tab conveniences
        for marker in (
            "function rolePill(",
            "function groupWorkersByTeam(",
            "function priorityWorkers(",
            "function sortReviewWorkers(",
            "data-toggle-team",
            "data-role-filter",
            "data-copy=",
            "data-jump-review=",
            "data-review-diffs-toggle",
            "fmtRelTime",
            "renderEventBody",
            '<details class="ev-details">',
        ):
            self.assertIn(marker, SPA_HTML)


if __name__ == "__main__":
    unittest.main()
