"""Read-only localhost HTTP observability server and single-file SPA (`ADR-4`, `BR-5`, `INV-8`)."""
from __future__ import annotations

import hmac, json, math, re, secrets, socket, sqlite3, sys, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qs, quote, unquote, urlsplit

from .store import _msg_from_row, _public_worker, validate_ident

LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost"})
_TURN_LOG_RE = re.compile(r"\Aturn-([1-9][0-9]*)\.jsonl\Z")
_MAX_INT, _INITIAL_MSG_LIMIT = (1 << 63) - 1, 200

_SPA_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>swarmctl ui (read-only)</title>
<style>body{font-family:monospace;background:#0d1117;color:#c9d1d9;margin:16px}.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.card{background:#161b22;border:1px solid #30363d;border-radius:6px;padding:10px}h1,h2{margin:0 0 8px;font-size:14px;color:#58a6ff}table{width:100%;border-collapse:collapse;font-size:12px}th,td{text-align:left;padding:4px;border-bottom:1px solid #21262d}pre{max-height:220px;overflow:auto;font-size:11px;margin:0;white-space:pre-wrap}.badge{padding:2px 6px;border-radius:4px;background:#21262d}</style></head><body>
<h1 id="hdr">swarmctl read-only dashboard</h1><div class="grid">
<div class="card"><h2>Workers Roster &amp; Activity</h2><table id="workers-panel"></table></div>
<div class="card"><h2>Token &amp; Cost Totals (worker_usage_totals)</h2><table id="usage-panel"></table></div>
<div class="card"><h2>Per-Turn JSONL Activity Stream</h2><pre id="activity-panel"></pre></div>
<div class="card"><h2>Inter-Agent Board Timeline &amp; Graph</h2><pre id="comm-graph"></pre><pre id="timeline-panel"></pre></div></div>
<script>
const token = new URLSearchParams(location.search).get("token") || "";
let since = 0, logOffset = 0, logOffsets = {}, edges = {};
const esc = s => String(s??"").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const appendCapped = (el, lines) => {
  const cur = el.textContent ? el.textContent.split("\\n").filter(Boolean) : [];
  el.textContent = cur.concat(lines).slice(-300).join("\\n") + "\\n";
};
async function poll(){
  const lo = encodeURIComponent(JSON.stringify(logOffsets));
  const r = await fetch(`/api/snapshot?since=${since}&log_offset=${logOffset}&log_offsets=${lo}&token=${encodeURIComponent(token)}`);
  if(!r.ok) return;
  const d = await r.json(); since = d.head_seq ?? since;
  const rl = d.meta?.rate_limited_at ? ` [RATE-LIMITED: ${d.meta.rate_limit_reason}]` : "";
  document.getElementById("hdr").textContent = `Swarm: ${d.meta?.swarm_id||""} ${d.meta?.title||""} (head_seq=${d.head_seq})${rl}`;
  document.getElementById("workers-panel").innerHTML = "<tr><th>Name</th><th>State</th><th>Model</th><th>Turns</th><th>Elapsed</th><th>Last Activity</th></tr>" + (d.workers||[]).map(w =>
    `<tr><td>${esc(w.name)}</td><td><span class="badge">${esc(w.state)}</span></td><td>${esc(w.runner)}/${esc(w.model)}</td><td>${Number(w.turn_count||0)}</td><td>${w.turn_started_at ? Math.max(0,Math.round((Date.now()-Date.parse(w.turn_started_at))/1000))+"s" : "-"}</td><td>${esc(w.last_activity_at)}</td></tr>`).join("");
  document.getElementById("usage-panel").innerHTML = "<tr><th>Worker</th><th>Turns</th><th>In</th><th>Out</th><th>Cache R/W</th><th>Cost ($)</th></tr>" + Object.values(d.usage_totals||{}).map(u =>
    `<tr><td>${esc(u.worker_name)}</td><td>${Number(u.turns||0)}</td><td>${Number(u.input_tokens||0)}</td><td>${Number(u.output_tokens||0)}</td><td>${Number(u.cache_read_tokens||0)}/${Number(u.cache_write_tokens||0)}</td><td>$${Number(u.cost_usd||0).toFixed(4)}</td></tr>`).join("");
  const actLines = [];
  for(const [w,t] of Object.entries(d.log_tails||{})){
    for(const e of (t.events||[])) actLines.push(`[${w}#T${t.turn} ${e.kind}] ${e.summary}`);
    if(typeof t.next_offset === "number"){ logOffsets[w] = {turn: t.turn||0, offset: t.next_offset}; logOffset = t.next_offset; }
  }
  if(actLines.length) appendCapped(document.getElementById("activity-panel"), actLines);
  if((d.messages||[]).length){
    const msgLines = [];
    for(const m of d.messages){ msgLines.push(`[#${m.seq}] ${m.sender}: ${m.body}`); for(const tg of (m.mentions||[])){ const k=`${m.sender} -> @${tg}`; edges[k]=(edges[k]||0)+1; } }
    appendCapped(document.getElementById("timeline-panel"), msgLines);
    document.getElementById("comm-graph").textContent = Object.entries(edges).map(([k,c])=>`${k} (${c})`).join(" | ");
  }
}
poll(); setInterval(poll, 500);
</script></body></html>"""


class SchemaVersionError(RuntimeError):
    def __init__(self, user_version: int, message: str = "") -> None:
        self.user_version = int(user_version)
        super().__init__(message or f"Unmigrated v1 database (user_version={self.user_version} < 2); run a write-capable swarmctl command to migrate.")


def _nonneg_int(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 0 or val > _MAX_INT:
        raise ValueError(f"{name} must be an integer in 0..{_MAX_INT}")
    return int(val)


def _pos_int(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 1 or val > _MAX_INT:
        raise ValueError(f"{name} must be an integer in 1..{_MAX_INT}")
    return int(val)


def open_readonly_db(swarm_dir: Path | str) -> sqlite3.Connection:
    db_path = Path(swarm_dir).resolve() / "board.db"
    if not db_path.is_file():
        raise FileNotFoundError(f"Swarm store not initialized at {db_path}")
    conn = sqlite3.connect(f"file:{quote(str(db_path), safe='/:')}?mode=ro", uri=True, timeout=5.0, check_same_thread=False)
    try:
        conn.row_factory = sqlite3.Row
        for p in ("PRAGMA busy_timeout=5000", "PRAGMA query_only=ON"):
            conn.execute(p)
        ver = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if ver < 2:
            raise SchemaVersionError(ver)
        try:
            meta = conn.execute("SELECT 1 FROM meta WHERE id = 1").fetchone()
        except sqlite3.OperationalError as exc:
            raise RuntimeError("Swarm is not initialized") from exc
        if meta is None:
            raise RuntimeError("Swarm is not initialized")
        return conn
    except BaseException:
        conn.close(); raise


def parse_jsonl_activity(line: str) -> dict[str, Any]:
    s = str(line).strip()
    try:
        obj = json.loads(s)
    except ValueError:
        return {"kind": "raw", "summary": s[:200]}
    if not isinstance(obj, dict):
        return {"kind": "raw", "summary": s[:200]}
    t, sub = str(obj.get("type") or ""), str(obj.get("subtype") or "")
    if (t == "system" and sub == "init") or t == "init":
        return {"kind": "init", "summary": f"init session={obj.get('session_id', '')}"}
    if t == "tool_use":
        return {"kind": "tool_use", "summary": f"tool_use {obj.get('name', '')}"}
    if t == "text":
        return {"kind": "text", "summary": str(obj.get("text", ""))[:200]}
    if t == "assistant" and isinstance(obj.get("message"), dict):
        for item in obj["message"].get("content") or ():
            if isinstance(item, dict) and item.get("type") == "tool_use":
                return {"kind": "tool_use", "summary": f"tool_use {item.get('name', '')}"}
            if isinstance(item, dict) and item.get("type") == "text" and item.get("text"):
                return {"kind": "text", "summary": str(item.get("text", ""))[:200]}
    if t == "result":
        raw_c = obj.get("cost_usd")
        try:
            cost = 0.0 if isinstance(raw_c, bool) or raw_c is None else float(raw_c)
            cost = cost if math.isfinite(cost) and cost >= 0.0 else 0.0
        except (TypeError, ValueError):
            cost = 0.0
        return {"kind": "result", "summary": f"result error={bool(obj.get('is_error'))} cost=${cost:.4f}"}
    return {"kind": t or "raw", "summary": s[:200]}


def read_worker_log_slice(swarm_dir: Path | str, worker_name: str, *, turn: int | None = None, offset: int = 0,
                          max_bytes: int = 65536, client_turn: int | None = None, tail: bool = False) -> dict[str, Any]:
    validate_ident(worker_name, "worker")
    off, cap = _nonneg_int(offset, "offset"), _pos_int(max_bytes, "max_bytes")
    if turn is not None: _pos_int(turn, "turn")
    if client_turn is not None: _nonneg_int(client_turn, "client_turn")
    sdir = Path(swarm_dir).resolve(); raw_logs = sdir / "logs"
    if raw_logs.is_symlink(): raise ValueError("Refusing to follow symlinked logs directory")
    logs_root = raw_logs.resolve(); logs_root.relative_to(sdir); raw_wdir = logs_root / worker_name
    if raw_wdir.is_symlink(): raise ValueError("Refusing to follow symlinked worker log directory")
    worker_dir = raw_wdir.resolve(); worker_dir.relative_to(logs_root)
    target_turn = int(turn) if turn is not None else 0
    if turn is None and worker_dir.is_dir():
        turns = [int(m.group(1)) for e in worker_dir.iterdir() if not e.is_symlink() and (m := _TURN_LOG_RE.fullmatch(e.name))]
        target_turn = max(turns) if turns else 0
    if target_turn == 0:
        return {"worker": worker_name, "turn": 0, "offset": 0, "next_offset": 0, "lines": [], "events": [], "exists": False}
    raw_lfile = worker_dir / f"turn-{target_turn}.jsonl"
    if raw_lfile.is_symlink(): raise ValueError("Refusing to follow symlinked turn log file")
    log_file = raw_lfile.resolve(); log_file.relative_to(worker_dir)
    if not log_file.is_file():
        return {"worker": worker_name, "turn": target_turn, "offset": off, "next_offset": off, "lines": [], "events": [], "exists": False}
    fsize = log_file.stat().st_size
    if turn is None and ((client_turn is not None and int(client_turn) != target_turn) or off > fsize):
        off = 0
    with open(log_file, "rb") as f:
        if tail and fsize > cap:
            seek_pos = fsize - cap
            f.seek(seek_pos); raw = f.read(cap); fnl = raw.find(b"\n")
            start_off, chunk = (seek_pos + fnl + 1, raw[fnl + 1 :]) if fnl != -1 else (seek_pos, raw)
        else:
            start_off = min(off, fsize)
            f.seek(start_off); chunk = f.read(cap)
        last_nl = chunk.rfind(b"\n")
        if last_nl == -1 and len(chunk) >= cap and start_off < fsize:
            pos = start_off + len(chunk)
            while pos < fsize and (more := f.read(cap)):
                if (nl := more.find(b"\n")) != -1:
                    pos += nl + 1; break
                pos += len(more)
            skipped = pos - start_off
            ev = {"kind": "truncated", "bytes": skipped, "summary": f"skipped oversized line ({skipped}B)"}
            return {"worker": worker_name, "turn": target_turn, "offset": start_off, "next_offset": pos, "lines": [], "events": [ev], "exists": True}
    complete = chunk[: last_nl + 1] if last_nl != -1 else b""
    lines = [ln for ln in complete.decode("utf-8", errors="replace").splitlines() if ln.strip()]
    return {"worker": worker_name, "turn": target_turn, "offset": start_off, "next_offset": start_off + len(complete),
            "lines": lines, "events": [parse_jsonl_activity(ln) for ln in lines], "exists": True}


def build_snapshot(swarm_dir: Path | str, *, since: int = 0, log_offset: int = 0, worker: str | None = None,
                   log_offsets: Mapping[str, Any] | None = None, tail: bool = False) -> dict[str, Any]:
    s_val, l_off = _nonneg_int(since, "since"), _nonneg_int(log_offset, "log_offset")
    if worker is not None: validate_ident(worker, "worker")
    parsed_offsets: dict[str, tuple[int, int | None]] = {}
    if log_offsets is not None:
        if not isinstance(log_offsets, Mapping): raise ValueError("log_offsets must be a mapping")
        for k, v in log_offsets.items():
            validate_ident(str(k), "worker")
            if isinstance(v, Mapping):
                parsed_offsets[str(k)] = (_nonneg_int(v.get("offset", 0), "offset"), _nonneg_int(v["turn"], "turn") if v.get("turn") is not None else None)
            else:
                parsed_offsets[str(k)] = (_nonneg_int(v, "offset"), None)
    conn = open_readonly_db(swarm_dir)
    try:
        meta = dict(conn.execute("SELECT * FROM meta WHERE id = 1").fetchone())
        head_seq = int(conn.execute("SELECT COALESCE(MAX(seq), 0) FROM messages").fetchone()[0])
        w_rows = (conn.execute("SELECT * FROM workers WHERE name = ? ORDER BY name ASC", (worker,)).fetchall()
                  if worker else conn.execute("SELECT * FROM workers ORDER BY name ASC").fetchall())
        workers = [_public_worker(r) for r in w_rows]
        if s_val == 0 and worker is None:
            m_rows = conn.execute(f"SELECT * FROM (SELECT * FROM messages ORDER BY seq DESC LIMIT {_INITIAL_MSG_LIMIT}) ORDER BY seq ASC").fetchall()
        else:
            m_rows = conn.execute("SELECT * FROM messages WHERE seq > ? ORDER BY seq ASC", (s_val,)).fetchall()
        messages = [_msg_from_row(r) for r in m_rows]
        if worker is not None:
            messages = [m for m in messages if m["sender"] == worker or worker in m["mentions"] or "all" in m["mentions"]]
            if s_val == 0: messages = messages[-_INITIAL_MSG_LIMIT:]
        usage_totals = {w["name"]: {"worker_name": w["name"], "turns": 0, "input_tokens": 0, "output_tokens": 0,
                                    "cache_read_tokens": 0, "cache_write_tokens": 0, "cost_usd": 0.0, "duration_ms": 0} for w in workers}
        for r in conn.execute("SELECT * FROM worker_usage_totals ORDER BY worker_name ASC").fetchall():
            if worker is None or str(r["worker_name"]) == worker:
                usage_totals[str(r["worker_name"])] = dict(r)
        log_tails: dict[str, dict[str, Any]] = {}
        for w in workers:
            wn, (w_off, w_cturn) = w["name"], parsed_offsets.get(w["name"], (l_off, None))
            try:
                log_tails[wn] = read_worker_log_slice(swarm_dir, wn, offset=w_off, client_turn=w_cturn, tail=tail)
            except (ValueError, OSError):
                log_tails[wn] = {"worker": wn, "turn": 0, "offset": 0, "next_offset": 0, "lines": [], "events": [], "exists": False, "error": "invalid_log_path"}
        return {"meta": meta, "head_seq": head_seq, "workers": workers, "messages": messages, "usage_totals": usage_totals, "log_tails": log_tails}
    finally:
        conn.close()


class _LoopbackHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    swarm_dir: Path
    ui_token: str
    ui_url: str


class SwarmUIRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None: return

    def __getattr__(self, name: str) -> Any:
        if name.startswith("do_"): return self._reject_405
        raise AttributeError(name)

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8",
              extra_headers: dict[str, str] | None = None, head_only: bool = False) -> None:
        self.send_response(code)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                     ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), *(extra_headers or {}).items()):
            self.send_header(k, v)
        self.end_headers()
        if not head_only: self.wfile.write(body)

    def _send_json(self, code: int, payload: dict[str, Any], *, head_only: bool = False, extra_headers: dict[str, str] | None = None) -> None:
        self._send(code, json.dumps(payload).encode("utf-8"), extra_headers=extra_headers, head_only=head_only)

    def _handle_read(self, head_only: bool) -> None:
        srv: _LoopbackHTTPServer = self.server  # type: ignore[assignment]
        port = srv.server_port
        if (self.headers.get("Host") or "").strip().lower() not in (f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"):
            return self._send_json(403, {"error": "invalid_host"}, head_only=head_only)
        parsed = urlsplit(self.path)
        q = parse_qs(parsed.query, keep_blank_values=True)
        cand = q.get("token", [""])[0] or self.headers.get("X-Swarm-Token") or ""
        if not cand or not hmac.compare_digest(cand.encode("utf-8"), srv.ui_token.encode("utf-8")):
            return self._send_json(403, {"error": "invalid_token"}, head_only=head_only)
        try:
            if parsed.path in ("/", "/index.html"):
                open_readonly_db(srv.swarm_dir).close()
                csp = {"Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'"}
                return self._send(200, _SPA_HTML.encode("utf-8"), "text/html; charset=utf-8", extra_headers=csp, head_only=head_only)
            if parsed.path == "/api/snapshot":
                since_s, off_s, worker_q = q.get("since", ["0"])[0], q.get("log_offset", ["0"])[0], q.get("worker", [None])[0]
                lo_raw = q.get("log_offsets", [None])[0]
                if not since_s.isdigit() or not off_s.isdigit():
                    return self._send_json(400, {"error": "invalid_query_param"}, head_only=head_only)
                lo_map = json.loads(lo_raw) if lo_raw is not None else None
                if lo_map is not None and not isinstance(lo_map, dict):
                    return self._send_json(400, {"error": "invalid_query_param"}, head_only=head_only)
                return self._send_json(200, build_snapshot(srv.swarm_dir, since=int(since_s), log_offset=int(off_s), worker=worker_q, log_offsets=lo_map), head_only=head_only)
            if parsed.path.startswith("/api/workers/") and parsed.path.endswith("/logs"):
                raw_mid = parsed.path[len("/api/workers/") : -len("/logs")]
                w_name = unquote(raw_mid)
                if any(ch in raw_mid or ch in w_name for ch in ("/", "\\", "..")):
                    return self._send_json(400, {"error": "invalid_worker_name"}, head_only=head_only)
                validate_ident(w_name, "worker")
                off_s, turn_s = q.get("offset", ["0"])[0], q.get("turn", [None])[0]
                if not off_s.isdigit() or (turn_s is not None and (not turn_s.isdigit() or int(turn_s) < 1)):
                    return self._send_json(400, {"error": "invalid_query_param"}, head_only=head_only)
                res = read_worker_log_slice(srv.swarm_dir, w_name, turn=int(turn_s) if turn_s else None, offset=int(off_s))
                conn = open_readonly_db(srv.swarm_dir)
                try:
                    w_exists = conn.execute("SELECT 1 FROM workers WHERE name = ?", (w_name,)).fetchone() is not None
                finally:
                    conn.close()
                if not w_exists and not res["exists"]:
                    return self._send_json(404, {"error": "worker_not_found"}, head_only=head_only)
                return self._send_json(200, res, head_only=head_only)
        except ValueError as exc:
            return self._send_json(400, {"error": "bad_request", "detail": str(exc)}, head_only=head_only)
        except SchemaVersionError as exc:
            return self._send_json(503, {"error": "unmigrated_v1_schema", "user_version": exc.user_version, "detail": str(exc)}, head_only=head_only)
        except (FileNotFoundError, RuntimeError, sqlite3.Error) as exc:
            return self._send_json(503, {"error": "store_unavailable", "detail": str(exc)}, head_only=head_only)
        self._send_json(404, {"error": "not_found"}, head_only=head_only)

    def do_GET(self) -> None: self._handle_read(False)
    def do_HEAD(self) -> None: self._handle_read(True)
    def _reject_405(self) -> None: self._send_json(405, {"error": "method_not_allowed"}, extra_headers={"Allow": "GET, HEAD"})
    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _reject_405


def create_ui_server(swarm_dir: Path | str, *, host: str = "127.0.0.1", port: int = 0, token: str | None = None) -> ThreadingHTTPServer:
    if not isinstance(host, str): raise ValueError(f"Refusing to bind non-loopback host: {host!r}")
    norm_host = host.strip().lower()
    if norm_host.startswith("[") and norm_host.endswith("]"): norm_host = norm_host[1:-1]
    if norm_host not in LOOPBACK_HOSTS: raise ValueError(f"Refusing to bind non-loopback host: {host!r}")
    if isinstance(port, bool) or not isinstance(port, int) or not (0 <= port <= 65535): raise ValueError(f"Invalid port: {port!r}")
    ui_tok = secrets.token_hex(16) if token is None else (token.strip() if isinstance(token, str) else "")
    if not ui_tok: raise ValueError("UI token must be a non-empty string")
    srv_cls = type("_IPv6LoopbackServer", (_LoopbackHTTPServer,), {"address_family": socket.AF_INET6}) if ":" in norm_host else _LoopbackHTTPServer
    srv: _LoopbackHTTPServer = srv_cls((norm_host, port), SwarmUIRequestHandler)
    srv.swarm_dir, srv.ui_token = Path(swarm_dir).resolve(), ui_tok
    srv.ui_url = f"http://{f'[{norm_host}]' if ':' in norm_host else norm_host}:{srv.server_port}/?token={ui_tok}"
    return srv


def serve_ui(swarm_dir: Path | str, *, host: str = "127.0.0.1", port: int = 0, token: str | None = None,
             open_browser: bool = False, out: Any = None, ready_event: threading.Event | None = None) -> str:
    srv: _LoopbackHTTPServer = create_ui_server(swarm_dir, host=host, port=port, token=token)  # type: ignore[assignment]
    print(f"Swarm UI listening on {srv.ui_url}", file=sys.stdout if out is None else out, flush=True)
    if open_browser:
        try: webbrowser.open(srv.ui_url)
        except Exception: pass
    if ready_event is not None: ready_event.set()
    try: srv.serve_forever(poll_interval=0.1)
    except KeyboardInterrupt: pass
    finally: srv.server_close()
    return srv.ui_url
